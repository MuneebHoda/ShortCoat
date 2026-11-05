"""Pin the SDK retry boundary with synthetic failures, including emitted audio."""

import asyncio
from typing import cast

import pytest
from livekit.agents import APIConnectionError, APIConnectOptions, stt, tts
from livekit.agents.tts.tts import AudioEmitter
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN, NotGivenOr
from livekit.agents.utils import AudioBuffer
from matchwise_agent.privacy import sdk_log_guard


class SyntheticTTS(tts.TTS[None]):
    def __init__(self, *, partial: bool) -> None:
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=True), sample_rate=24000, num_channels=1
        )
        self.partial = partial
        self.attempts = 0

    def synthesize(
        self, text: str, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS
    ) -> tts.ChunkedStream:
        return self._synthesize_with_stream(text, conn_options=conn_options)

    def stream(
        self, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS
    ) -> "SyntheticStream":
        return SyntheticStream(tts=self, conn_options=conn_options)


class SyntheticStream(tts.SynthesizeStream):
    async def _run(self, output_emitter: AudioEmitter) -> None:
        owner = cast(SyntheticTTS, self._tts)
        owner.attempts += 1
        output_emitter.initialize(
            request_id=f"attempt-{owner.attempts}",
            sample_rate=24000,
            num_channels=1,
            mime_type="audio/pcm",
        )
        if owner.partial:
            output_emitter.push(b"\x01\x00" * 4800)
            output_emitter.end_input()
            await output_emitter.join()
        raise APIConnectionError("Synthetic provider failure")


@pytest.mark.parametrize("partial", [False, True])
def test_sdk_stream_retries_only_before_audio_is_emitted(partial: bool) -> None:
    async def scenario() -> None:
        provider = SyntheticTTS(partial=partial)
        events: list[bool] = []
        provider.on("error", lambda error: events.append(error.recoverable))
        options = APIConnectOptions(max_retry=2, retry_interval=0.0, timeout=0.1)
        with sdk_log_guard():
            async with provider.stream(conn_options=options) as stream:
                stream.push_text("Synthetic question.")
                stream.end_input()
                with pytest.raises(APIConnectionError):
                    async for _ in stream:
                        pass
        assert provider.attempts == (1 if partial else 3)
        assert events == ([False] if partial else [True, True, False])
        await provider.aclose()

    asyncio.run(scenario())


class SyntheticSTT(stt.STT[None]):
    def __init__(self) -> None:
        super().__init__(capabilities=stt.STTCapabilities(streaming=True, interim_results=True))
        self.attempts = 0

    async def _recognize_impl(
        self,
        buffer: AudioBuffer,
        *,
        language: NotGivenOr[str] = NOT_GIVEN,
        conn_options: APIConnectOptions,
    ) -> stt.SpeechEvent:
        raise NotImplementedError


class SyntheticRecognition(stt.RecognizeStream):
    async def _run(self) -> None:
        owner = cast(SyntheticSTT, self._stt)
        owner.attempts += 1
        raise APIConnectionError("Synthetic provider failure")


def test_sdk_stt_has_three_attempts_and_only_last_failure_is_terminal() -> None:
    async def scenario() -> None:
        provider = SyntheticSTT()
        events: list[bool] = []
        provider.on("error", lambda error: events.append(error.recoverable))
        options = APIConnectOptions(max_retry=2, retry_interval=0.0, timeout=0.1)
        with sdk_log_guard():
            async with SyntheticRecognition(stt=provider, conn_options=options) as stream:
                with pytest.raises(APIConnectionError):
                    async for _ in stream:
                        pass
        assert provider.attempts == 3
        assert events == [True, True, False]
        await provider.aclose()

    asyncio.run(scenario())
