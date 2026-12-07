"""Opening and recovery share one synthetic TTS stream per room."""

import asyncio
from pathlib import Path

from interview_fakes import FakeSpeech
from matchwise_agent.speech import PlaybackResult, StartedCallback
from test_interview import bounded, harness


class RecoverySpeech(FakeSpeech):
    def __init__(self, *, stubborn: bool = False) -> None:
        super().__init__()
        self.stubborn = stubborn
        self.preparing = asyncio.Event()
        self.finish_preparation = asyncio.Event()
        self.cancelled_preparation = asyncio.Event()
        self.tts_down = False
        self.requests = self.streams = self.peak_streams = 0

    def open_stream(self) -> None:
        self.requests += 1
        if self.tts_down:
            raise RuntimeError("Synthetic TTS outage")
        self.streams += 1
        self.peak_streams = max(self.streams, self.peak_streams)

    async def prepare(self, key: str, text: str) -> None:
        assert key == "line:technical_trouble"
        self.open_stream()
        try:
            self.preparing.set()
            try:
                await self.finish_preparation.wait()
            except asyncio.CancelledError:
                self.cancelled_preparation.set()
                if not self.stubborn:
                    raise
                await self.finish_preparation.wait()
            await super().prepare(key, text)
        finally:
            self.streams -= 1

    async def play(
        self, text: str, *, asset_key: str | None = None, on_started: StartedCallback
    ) -> PlaybackResult:
        if asset_key is None:
            self.open_stream()
        try:
            return await super().play(text, asset_key=asset_key, on_started=on_started)
        finally:
            if asset_key is None:
                self.streams -= 1

    async def aclose(self) -> None:
        self.finish_preparation.set()
        await super().aclose()


def test_opening_first_and_foreground_preempts_idle_preparation(tmp_path: Path) -> None:
    async def scenario() -> None:
        speech = RecoverySpeech()
        value = harness(tmp_path, conversation_version="v2", speech=speech, provider_recovery=True)
        coordinator = value.coordinator
        await bounded(coordinator.prepare())
        assert not speech.preparing.is_set() and not speech.prepared_keys
        speech.block_after_start = True
        opening = asyncio.create_task(coordinator.respond())
        await bounded(speech.started.wait())
        assert coordinator.state.block == "open" and not speech.preparing.is_set()
        assert speech.streams == 1
        speech.block_after_start = False
        speech.release.set()
        assert (await bounded(opening)).delivered
        await bounded(speech.preparing.wait())
        assert (await coordinator.record_answer("Synthetic first answer.")).accepted
        assert (await bounded(coordinator.respond())).delivered
        assert speech.cancelled_preparation.is_set()
        assert not speech.prepared_keys and speech.peak_streams == 1
        await coordinator.aclose()
        assert speech.streams == 0

    asyncio.run(scenario())


def test_prepared_recovery_remains_audible_without_tts_after_an_outage(tmp_path: Path) -> None:
    async def scenario() -> None:
        speech = RecoverySpeech()
        speech.finish_preparation.set()
        value = harness(tmp_path, conversation_version="v2", speech=speech, provider_recovery=True)
        coordinator = value.coordinator
        await coordinator.prepare()
        assert (await coordinator.respond()).delivered
        await bounded(speech.preparing.wait())
        assert speech.prepared_keys == ("line:technical_trouble",)
        speech.tts_down = True
        await bounded(coordinator.provider_failure())
        assert speech.calls[-1].asset_key == "line:technical_trouble"
        assert coordinator.state.error_code == "technical_failure"
        assert speech.peak_streams == 1 and speech.streams == 0
        assert not speech.prepared_keys and coordinator.closed

    asyncio.run(scenario())


def test_stalled_cancel_cannot_start_another_provider_stream(tmp_path: Path) -> None:
    async def scenario() -> None:
        speech = RecoverySpeech(stubborn=True)
        value = harness(tmp_path, conversation_version="v2", speech=speech, provider_recovery=True)
        coordinator = value.coordinator
        await coordinator.prepare()
        assert (await coordinator.respond()).delivered
        await bounded(speech.preparing.wait())
        assert (await coordinator.record_answer("Synthetic answer.")).accepted
        result = await bounded(coordinator.respond())
        assert result.code == "provider_failed" and coordinator.closed
        assert coordinator.state.error_code == "technical_failure"
        assert speech.cancelled_preparation.is_set() and speech.peak_streams == 1
        assert speech.streams == 0 and not speech.prepared_keys

    asyncio.run(scenario())


def test_outage_before_first_audio_uses_existing_technical_ending(tmp_path: Path) -> None:
    async def scenario() -> None:
        speech = RecoverySpeech()
        speech.tts_down = True
        value = harness(tmp_path, conversation_version="v2", speech=speech, provider_recovery=True)
        coordinator = value.coordinator
        await coordinator.prepare()
        result = await bounded(coordinator.respond())
        assert result.code == "provider_failed" and coordinator.closed
        assert coordinator.state.error_code == "technical_failure"
        assert speech.requests == 1 and not speech.preparing.is_set()

    asyncio.run(scenario())
