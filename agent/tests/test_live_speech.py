"""Synthetic public-SDK speech contracts; no room, provider or media recording."""

import asyncio
import inspect
import logging
import traceback
from collections.abc import AsyncIterable, AsyncIterator, Callable
from dataclasses import FrozenInstanceError
from types import TracebackType
from typing import cast

import pytest
from livekit import rtc
from livekit.agents import AgentSession, llm, tts
from livekit.agents.types import APIConnectOptions
from livekit.agents.voice.events import AgentStateChangedEvent
from livekit.agents.voice.speech_handle import SpeechHandle
from matchwise_agent.speech import LiveKitSpeech, PlaybackResult, SpeechError

PRIVATE = "SYNTHETIC_PRIVATE_SPEECH_CANARY"
TEXT = "Synthetic approved question wording."


def frame() -> rtc.AudioFrame:
    return rtc.AudioFrame(bytearray(b"\x01\x00\x02\x00"), 24000, 1, 2)


class FakeStream:
    def __init__(self, owner: "FakeTTS") -> None:
        self.owner = owner
        self.closed = False

    async def __aenter__(self) -> "FakeStream":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.closed = True
        if self.owner.close_failure:
            raise RuntimeError(PRIVATE)

    def __aiter__(self) -> AsyncIterator[tts.SynthesizedAudio]:
        return self.events()

    async def events(self) -> AsyncIterator[tts.SynthesizedAudio]:
        self.owner.entered.set()
        if self.owner.block:
            await self.owner.release.wait()
        if self.owner.failure:
            raise RuntimeError(PRIVATE)
        for value in self.owner.frames:
            yield tts.SynthesizedAudio(frame=value, request_id="synthetic", is_final=True)


class FakeTTS:
    def __init__(self) -> None:
        self.calls: list[tuple[str, APIConnectOptions]] = []
        self.frames = [frame()]
        self.streams: list[FakeStream] = []
        self.failure = False
        self.close_failure = False
        self.block = False
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    def synthesize(self, text: str, *, conn_options: APIConnectOptions) -> FakeStream:
        self.calls.append((text, conn_options))
        logging.getLogger("livekit.fake_speech").error(PRIVATE)
        stream = FakeStream(self)
        self.streams.append(stream)
        return stream


class FakeOutput:
    audio: object | None = object()
    audio_enabled = True


class FakeHandle:
    def __init__(self, session: "FakeSession") -> None:
        self.session = session
        self.interrupted = False
        self.started = False
        self.done_event = asyncio.Event()
        self.chat_items: list[llm.ChatItem] = []
        self.failure: BaseException | None = None
        self.force_interrupts: list[bool] = []
        self.interrupt_failure = False

    def done(self) -> bool:
        return self.done_event.is_set()

    async def wait_for_playout(self) -> None:
        await self.done_event.wait()

    def exception(self) -> BaseException | None:
        assert self.done()
        return self.failure

    def interrupt(self, *, force: bool = False) -> "FakeHandle":
        self.force_interrupts.append(force)
        if self.interrupt_failure:
            raise RuntimeError(PRIVATE)
        self.interrupted = True
        self.finish(self.session.partial_text if self.started else "")
        return self

    def finish(self, spoken: str) -> None:
        if spoken:
            metrics: llm.MetricsReport = {"started_speaking_at": 1.0} if self.started else {}
            self.chat_items.append(
                llm.ChatMessage(role="assistant", content=[spoken], metrics=metrics)
            )
            self.session.captions.append(spoken)
        self.session.agent_state = "listening"
        self.done_event.set()


class FakeSession:
    def __init__(self) -> None:
        self.tts: FakeTTS | None = FakeTTS()
        self.output = FakeOutput()
        self.current_speech: FakeHandle | None = None
        self.agent_state = "listening"
        self.callbacks: list[Callable[[AgentStateChangedEvent], None]] = []
        self.created = asyncio.Event()
        self.handle: FakeHandle | None = None
        self.audio: AsyncIterable[rtc.AudioFrame] | None = None
        self.text = ""
        self.partial_text = "Synthetic approved"
        self.audio_packets: list[bytes] = []
        self.captions: list[str] = []
        self.say_calls = 0
        self.flags: tuple[bool, bool] | None = None
        self.say_failure = False

    def on(self, event: str, callback: Callable[[AgentStateChangedEvent], None]) -> None:
        assert event == "agent_state_changed"
        self.callbacks.append(callback)

    def off(self, event: str, callback: Callable[[AgentStateChangedEvent], None]) -> None:
        assert event == "agent_state_changed"
        self.callbacks.remove(callback)

    def say(
        self,
        text: str,
        *,
        audio: AsyncIterable[rtc.AudioFrame] | None = None,
        allow_interruptions: bool,
        add_to_chat_ctx: bool,
    ) -> FakeHandle:
        if self.say_failure:
            raise RuntimeError(PRIVATE)
        self.say_calls += 1
        self.text, self.audio = text, audio
        self.flags = (allow_interruptions, add_to_chat_ctx)
        self.handle = FakeHandle(self)
        self.created.set()
        return self.handle

    async def start(self, *, emit_event: bool = True) -> None:
        assert self.handle is not None
        if self.audio is not None:
            async for audio in self.audio:
                self.audio_packets.append(bytes(audio.data))
                audio.data[0] = 999
        self.handle.started = True
        self.current_speech = self.handle
        self.agent_state = "speaking"
        if emit_event:
            for callback in tuple(self.callbacks):
                callback(AgentStateChangedEvent(old_state="listening", new_state="speaking"))


def port(session: FakeSession) -> LiveKitSpeech:
    return LiveKitSpeech(cast(AgentSession[None], session))


def assert_private_error(error: BaseException) -> None:
    assert PRIVATE not in "".join(traceback.format_exception(error))
    assert PRIVATE not in str(error)
    assert PRIVATE not in repr(error)
    assert error.__cause__ is None
    assert error.__context__ is None


def test_public_sdk_signature_contract_is_the_inspected_pinned_shape() -> None:
    say = inspect.signature(AgentSession.say).parameters
    assert {"text", "audio", "allow_interruptions", "add_to_chat_ctx"} <= say.keys()
    assert inspect.iscoroutinefunction(SpeechHandle.wait_for_playout)
    assert {"force", "source"} <= inspect.signature(SpeechHandle.interrupt).parameters.keys()
    assert {"text", "conn_options"} <= inspect.signature(tts.TTS.synthesize).parameters.keys()
    assert isinstance(AgentSession.current_speech, property)
    assert isinstance(AgentSession.tts, property)


def test_prepared_audio_is_reused_exactly_with_fresh_mutable_replay_frames() -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)
        await speech.prepare("PROF-1:stem", TEXT)
        await speech.prepare("PROF-1:stem", TEXT)
        assert session.tts is not None
        assert len(session.tts.calls) == 1
        assert session.tts.calls[0][1].max_retry == 0
        assert session.tts.streams[0].closed
        original = b"\x01\x00\x02\x00"
        session.tts.frames[0].data[0] = 777
        for _ in range(2):
            session.created.clear()
            heard = asyncio.Event()

            async def started(event: asyncio.Event = heard) -> None:
                event.set()

            delivery = asyncio.create_task(
                speech.play(TEXT, asset_key="PROF-1:stem", on_started=started)
            )
            await session.created.wait()
            assert not heard.is_set()
            assert session.handle is not None
            await session.start()
            await heard.wait()
            session.handle.finish(TEXT)
            result = await delivery
            assert result == PlaybackResult(True, True, TEXT)
        assert session.audio_packets == [original, original]
        assert session.captions == [TEXT, TEXT]
        assert session.flags == (True, True)
        assert speech.prepared_keys == ("PROF-1:stem",)
        assert speech.prepared_audio_bytes == 4
        await speech.aclose()
        assert len(speech.prepared_keys) == 0
        assert speech.prepared_audio_bytes == 0
        assert session.tts is not None

    asyncio.run(scenario())


@pytest.mark.parametrize("started_first", [False, True])
def test_interruption_reports_only_actual_started_and_sdk_spoken_text(started_first: bool) -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)
        callback = asyncio.Event()

        async def started() -> None:
            callback.set()

        delivery = asyncio.create_task(speech.play(TEXT, on_started=started))
        await session.created.wait()
        if started_first:
            await session.start()
            await callback.wait()
        await speech.cancel()
        result = await delivery
        assert result.started is started_first
        assert not result.completed
        assert result.spoken_text == (session.partial_text if started_first else "")
        assert callback.is_set() is started_first
        assert session.callbacks == []
        assert session.handle is not None and session.handle.force_interrupts == [True]
        assert session.captions == ([session.partial_text] if started_first else [])

    asyncio.run(scenario())


def test_natural_speech_uses_session_tts_path_not_the_prepared_bank_cache() -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)
        calls = 0

        async def started() -> None:
            nonlocal calls
            calls += 1

        delivery = asyncio.create_task(speech.play(TEXT, on_started=started))
        await session.created.wait()
        await session.start(emit_event=False)
        assert session.handle is not None
        session.handle.finish(TEXT)
        result = await delivery
        assert (
            calls == 1
        )  # The public chat-item audio metric confirms an event missed by a consumer.
        assert result.completed and result.spoken_text == TEXT
        assert session.audio is None
        assert session.tts is not None and not session.tts.calls
        assert speech.prepared_keys == ()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "text", ["", "<<action=close>>", "Safe [smile]", "<expression>smile</expression>"]
)
def test_control_or_expression_text_never_reaches_tts_or_captions(text: str) -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)

        async def started() -> None:
            raise AssertionError("No output should start")

        for operation in (speech.prepare("stem", text), speech.play(text, on_started=started)):
            with pytest.raises(SpeechError) as error:
                await operation
            assert error.value.code == "invalid_text"
        assert session.tts is not None and session.tts.calls == []
        assert session.say_calls == 0 and session.captions == []

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["provider", "cleanup", "empty"])
def test_failed_preparation_installs_no_partial_asset_and_redacts_errors(
    failure: str, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        session = FakeSession()
        assert session.tts is not None
        session.tts.failure = failure == "provider"
        session.tts.close_failure = failure == "cleanup"
        if failure == "empty":
            session.tts.frames = []
        speech = port(session)
        with pytest.raises(SpeechError) as error:
            await speech.prepare("stem", TEXT)
        assert error.value.code == ("invalid_audio" if failure == "empty" else "prepare_failed")
        assert_private_error(error.value)
        assert speech.prepared_keys == () and speech.prepared_audio_bytes == 0
        assert session.tts.streams[0].closed

    asyncio.run(scenario())
    assert PRIVATE not in caplog.text


def test_asset_identity_and_missing_assets_fail_closed_before_speech() -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)
        await speech.prepare("stem", TEXT)

        async def started() -> None:
            raise AssertionError("No output should start")

        for operation, code in (
            (speech.prepare("stem", "Different synthetic wording."), "asset_conflict"),
            (
                speech.play("Different synthetic wording.", asset_key="stem", on_started=started),
                "asset_conflict",
            ),
            (speech.play(TEXT, asset_key="absent", on_started=started), "asset_missing"),
            (speech.prepare("../file", TEXT), "invalid_key"),
        ):
            with pytest.raises(SpeechError) as error:
                await operation
            assert error.value.code == code
        assert session.say_calls == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["enqueue", "provider", "callback"])
def test_playback_failures_are_safe_and_release_listener_and_handle(failure: str) -> None:
    async def scenario() -> None:
        session = FakeSession()
        session.say_failure = failure == "enqueue"
        speech = port(session)

        async def started() -> None:
            if failure == "callback":
                raise RuntimeError(PRIVATE)

        delivery = asyncio.create_task(speech.play(TEXT, on_started=started))
        if failure != "enqueue":
            await session.created.wait()
            await session.start()
            assert session.handle is not None
            if failure == "provider":
                session.handle.failure = RuntimeError(PRIVATE)
                session.handle.finish("")
        with pytest.raises(SpeechError) as error:
            await delivery
        assert error.value.code == "playback_failed"
        assert_private_error(error.value)
        assert not session.callbacks
        assert session.handle is None or session.handle.done()

    asyncio.run(scenario())


def test_canceling_the_play_task_stops_queued_speech_without_a_fake_start() -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)

        async def started() -> None:
            raise AssertionError("No output should start")

        delivery = asyncio.create_task(speech.play(TEXT, on_started=started))
        await session.created.wait()
        delivery.cancel(PRIVATE)
        with pytest.raises(asyncio.CancelledError) as error:
            await delivery
        assert_private_error(error.value)
        assert session.handle is not None and session.handle.interrupted
        assert session.callbacks == [] and session.captions == []

    asyncio.run(scenario())


def test_close_cancels_pending_synthesis_and_drops_all_prepared_audio() -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)
        assert session.tts is not None
        session.tts.block = True
        preparation = asyncio.create_task(speech.prepare("stem", TEXT))
        await session.tts.entered.wait()
        await speech.aclose()
        with pytest.raises(asyncio.CancelledError):
            await preparation
        assert session.tts.streams[0].closed
        assert speech.prepared_keys == () and speech.prepared_audio_bytes == 0
        session.tts.release.set()
        with pytest.raises(SpeechError, match="closed"):
            await speech.prepare("late", TEXT)

    asyncio.run(scenario())


def test_close_releases_playback_even_when_start_observer_is_pending() -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)
        await speech.prepare("stem", TEXT)
        observer_entered = asyncio.Event()
        observer_release = asyncio.Event()

        async def started() -> None:
            observer_entered.set()
            await observer_release.wait()

        delivery = asyncio.create_task(speech.play(TEXT, asset_key="stem", on_started=started))
        await session.created.wait()
        await session.start()
        await observer_entered.wait()
        await speech.aclose()
        assert delivery.done()
        with pytest.raises(asyncio.CancelledError):
            await delivery
        assert session.callbacks == []
        assert speech.prepared_audio_bytes == 0
        assert not speech.prepared_keys

    asyncio.run(scenario())


def test_failed_stop_still_releases_owned_play_task_and_reports_safe_cleanup_error() -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)
        observed = asyncio.Event()
        pending = asyncio.Event()

        async def started() -> None:
            observed.set()
            await pending.wait()

        delivery = asyncio.create_task(speech.play(TEXT, on_started=started))
        await session.created.wait()
        await session.start()
        await observed.wait()
        assert session.handle is not None
        session.handle.interrupt_failure = True
        with pytest.raises(SpeechError) as error:
            await speech.aclose()
        assert error.value.code == "cleanup_failed"
        assert_private_error(error.value)
        assert delivery.done()
        with pytest.raises(asyncio.CancelledError):
            await delivery
        assert session.callbacks == []
        assert speech.prepared_audio_bytes == 0

    asyncio.run(scenario())


def test_concurrent_play_and_competing_sdk_speech_are_not_misattributed() -> None:
    async def scenario() -> None:
        session = FakeSession()
        speech = port(session)
        callback = asyncio.Event()

        async def started() -> None:
            callback.set()

        delivery = asyncio.create_task(speech.play(TEXT, on_started=started))
        await session.created.wait()
        with pytest.raises(SpeechError, match="playback_busy"):
            await speech.play(TEXT, on_started=started)
        other = FakeHandle(session)
        session.current_speech = other
        for listener in tuple(session.callbacks):
            listener(AgentStateChangedEvent(old_state="listening", new_state="speaking"))
        await speech.cancel()
        result = await delivery
        assert not result.started and not callback.is_set()
        session.current_speech = other
        with pytest.raises(SpeechError, match="playback_busy"):
            await speech.play(TEXT, on_started=started)

    asyncio.run(scenario())


@pytest.mark.parametrize("unavailable", ["missing", "disabled"])
def test_text_only_or_disabled_audio_cannot_report_audio_delivery(unavailable: str) -> None:
    async def scenario() -> None:
        session = FakeSession()
        if unavailable == "missing":
            session.output.audio = None
        else:
            session.output.audio_enabled = False
        speech = port(session)

        async def started() -> None:
            raise AssertionError("No output should start")

        with pytest.raises(SpeechError, match="audio_unavailable"):
            await speech.play(TEXT, on_started=started)
        assert session.say_calls == 0

    asyncio.run(scenario())


def test_result_repr_hides_content_and_is_immutable() -> None:
    result = PlaybackResult(True, False, PRIVATE)
    assert PRIVATE not in repr(result)
    attribute = "spoken_text"
    with pytest.raises(FrozenInstanceError):
        setattr(result, attribute, "changed")


def test_prevoice_recovery_discards_frames_from_superseded_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def events(self: FakeStream) -> AsyncIterator[tts.SynthesizedAudio]:
        yield tts.SynthesizedAudio(frame=frame(), request_id="failed-attempt", is_final=False)
        replacement = rtc.AudioFrame(bytearray(b"\x03\x00\x04\x00"), 24000, 1, 2)
        yield tts.SynthesizedAudio(
            frame=replacement, request_id="successful-attempt", is_final=True
        )

    async def scenario() -> None:
        session = FakeSession()
        speech = LiveKitSpeech(cast(AgentSession[None], session), provider_recovery=True)
        await speech.prepare("PROF-1:stem", TEXT)
        assert session.tts is not None and session.tts.calls[0][1].max_retry == 2
        assert speech.prepared_audio_bytes == 4
        heard = asyncio.Event()

        async def started() -> None:
            heard.set()

        pending = asyncio.create_task(
            speech.play(TEXT, asset_key="PROF-1:stem", on_started=started)
        )
        await session.created.wait()
        await session.start()
        await heard.wait()
        assert session.handle is not None
        session.handle.finish(TEXT)
        assert (await pending).completed
        assert session.audio_packets == [b"\x03\x00\x04\x00"]
        await speech.aclose()

    monkeypatch.setattr(FakeStream, "events", events)
    asyncio.run(scenario())
