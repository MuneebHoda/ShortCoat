"""Memory-only prepared speech using the pinned Agents public playback interface.

Callers must apply the output guard before preparing or playing text. This port
borrows the #28 session/providers; their construction and lifetime stay there.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from math import isfinite
from re import fullmatch
from typing import Literal, NoReturn, Protocol

from livekit import rtc
from livekit.agents import AgentSession, llm
from livekit.agents.types import APIConnectOptions
from livekit.agents.voice.events import AgentStateChangedEvent
from livekit.agents.voice.io import PlaybackFinishedEvent
from livekit.agents.voice.speech_handle import SpeechHandle

from .latency import observe_guarded_audio
from .privacy import sdk_log_guard

StartedCallback = Callable[[], Awaitable[None]]
PlaybackEvidence = Literal["sdk_complete", "sdk_partial", "unknown", "not_started"]
SpeechCode = Literal[
    "closed",
    "invalid_text",
    "invalid_key",
    "asset_conflict",
    "asset_missing",
    "invalid_audio",
    "tts_unavailable",
    "audio_unavailable",
    "playback_busy",
    "prepare_failed",
    "playback_failed",
    "cleanup_failed",
]
_CONNECTION = APIConnectOptions(max_retry=0, timeout=10.0)
_CLEANUP_SECONDS = 5.0


class SpeechError(RuntimeError):
    def __init__(self, code: SpeechCode) -> None:
        self.code = code
        super().__init__(f"interview_speech: {code}")


def _raise_clean(error: BaseException) -> NoReturn:
    try:
        raise error from None
    except BaseException:
        error.__cause__ = error.__context__ = None
        raise


def _valid_text(text: str) -> None:
    if (
        not isinstance(text, str)
        or not text.strip()
        or any(marker in text for marker in ("<", ">", "[", "]", "\x00"))
    ):
        raise SpeechError("invalid_text")


@dataclass(frozen=True, slots=True, repr=False)
class PlaybackResult:
    started: bool
    completed: bool
    spoken_text: str = ""
    # SDK sink observations, not browser audibility or exact interrupted words.
    evidence: PlaybackEvidence = "unknown"


class SpeechPort(Protocol):
    @property
    def prepared_keys(self) -> tuple[str, ...]: ...

    async def prepare(self, key: str, text: str) -> None: ...

    async def play(
        self, text: str, *, asset_key: str | None = None, on_started: StartedCallback
    ) -> PlaybackResult: ...

    async def cancel(self) -> None: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True, slots=True, repr=False)
class _Frame:
    data: bytes
    sample_rate: int
    num_channels: int
    samples_per_channel: int

    @classmethod
    def copy(cls, frame: rtc.AudioFrame) -> "_Frame":
        if (
            not isinstance(frame, rtc.AudioFrame)
            or frame.sample_rate <= 0
            or frame.num_channels <= 0
            or frame.samples_per_channel <= 0
        ):
            raise SpeechError("invalid_audio")
        data = bytes(frame.data)
        if len(data) != frame.num_channels * frame.samples_per_channel * 2:
            raise SpeechError("invalid_audio")
        return cls(data, frame.sample_rate, frame.num_channels, frame.samples_per_channel)

    def replay(self) -> rtc.AudioFrame:
        return rtc.AudioFrame(
            bytearray(self.data), self.sample_rate, self.num_channels, self.samples_per_channel
        )


@dataclass(frozen=True, slots=True, repr=False)
class _Asset:
    text: str
    frames: tuple[_Frame, ...]


def _heard(handle: SpeechHandle) -> tuple[bool, str]:
    messages = [item for item in handle.chat_items if isinstance(item, llm.ChatMessage)]
    started = False
    text: list[str] = []
    for message in messages:
        if message.role != "assistant":
            continue
        timestamp = message.metrics.get("started_speaking_at")
        if (
            isinstance(timestamp, (int, float))
            and not isinstance(timestamp, bool)
            and isfinite(timestamp)
            and timestamp >= 0
        ):
            started = True
        if message.text_content:
            text.append(message.text_content)
    return started, "".join(text)


def _playout_evidence(handle: SpeechHandle, text: str, interrupted: bool) -> PlaybackEvidence:
    """Classify an already correlated positive sink event; never infer a prefix."""
    if not handle.done() or handle.exception() is not None:
        return "unknown"
    if interrupted:
        return "sdk_partial" if handle.interrupted else "unknown"
    if handle.interrupted or len(handle.chat_items) != 1:
        return "unknown"
    message = handle.chat_items[0]
    if (
        not isinstance(message, llm.ChatMessage)
        or message.role != "assistant"
        or message.interrupted
        or message.text_content != text
    ):
        return "unknown"
    start, stop = (message.metrics.get(k) for k in ("started_speaking_at", "stopped_speaking_at"))
    if (
        not isinstance(start, (int, float))
        or isinstance(start, bool)
        or not isinstance(stop, (int, float))
        or isinstance(stop, bool)
        or not isfinite(start)
        or not isfinite(stop)
        or not 0 <= start <= stop
    ):
        return "unknown"
    return "sdk_complete"


class LiveKitSpeech:
    """Serial, guarded-by-caller speech with isolated replay buffers.

    Agents emits speaking at first captured audio, not at queue creation. Match
    the public current_speech handle so unrelated session output cannot confirm
    this delivery. Captions use the SDK's approved text/audio path; interrupted
    transcript alignment remains best-effort with the pinned Soniox adapter.
    """

    def __init__(self, session: AgentSession[None], *, provider_recovery: bool = False) -> None:
        self._session = session
        self._connection = (
            APIConnectOptions(max_retry=2, timeout=10.0) if provider_recovery else _CONNECTION
        )
        self._assets: dict[str, _Asset] = {}
        self._prepare_lock = asyncio.Lock()
        self._prepare_task: asyncio.Task[object] | None = None
        self._active: SpeechHandle | None = None
        self._play_task: asyncio.Task[object] | None = None
        self._playing = False
        self._closed = False
        self._generation = 0

    @property
    def prepared_keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._assets))

    @property
    def prepared_audio_bytes(self) -> int:
        return sum(len(frame.data) for asset in self._assets.values() for frame in asset.frames)

    async def prepare(self, key: str, text: str) -> None:
        if self._closed:
            raise SpeechError("closed")
        if not isinstance(key, str) or not fullmatch(r"[A-Za-z0-9_:-]{1,128}", key):
            raise SpeechError("invalid_key")
        _valid_text(text)
        async with self._prepare_lock:
            if self._closed:
                raise SpeechError("closed")
            if asset := self._assets.get(key):
                if asset.text != text:
                    raise SpeechError("asset_conflict")
                return
            tts = self._session.tts
            if tts is None:
                raise SpeechError("tts_unavailable")
            epoch = self._generation
            self._prepare_task = asyncio.current_task()
            frames: list[_Frame] = []
            failed = cancelled = False
            invalid_audio = False
            request_id: str | None = None
            with sdk_log_guard():
                try:
                    async with tts.synthesize(text, conn_options=self._connection) as stream:
                        async for event in stream:
                            # ChunkedStream retries before publication, changing
                            # request_id to invalidate audio from the failed try.
                            if request_id != event.request_id:
                                frames.clear()
                                request_id = event.request_id
                            frames.append(_Frame.copy(event.frame))
                    if not frames:
                        raise SpeechError("invalid_audio")
                except asyncio.CancelledError:
                    cancelled = True
                except Exception as error:
                    invalid_audio = isinstance(error, SpeechError) and error.code == "invalid_audio"
                    failed = True
                finally:
                    self._prepare_task = None
            if cancelled:
                _raise_clean(asyncio.CancelledError("Interview speech preparation cancelled."))
            if failed:
                _raise_clean(SpeechError("invalid_audio" if invalid_audio else "prepare_failed"))
            if self._closed or epoch != self._generation:
                raise SpeechError("closed")
            self._assets[key] = _Asset(text, tuple(frames))

    async def play(
        self, text: str, *, asset_key: str | None = None, on_started: StartedCallback
    ) -> PlaybackResult:
        if self._closed:
            raise SpeechError("closed")
        _valid_text(text)
        if self._playing:
            raise SpeechError("playback_busy")
        current = self._session.current_speech
        if current is not None and not current.done():
            raise SpeechError("playback_busy")
        if self._session.agent_state == "speaking":
            raise SpeechError("playback_busy")
        if self._session.output.audio is None or not self._session.output.audio_enabled:
            raise SpeechError("audio_unavailable")
        asset: _Asset | None = None
        if asset_key is not None:
            asset = self._assets.get(asset_key)
            if asset is None:
                raise SpeechError("asset_missing")
            if asset.text != text:
                raise SpeechError("asset_conflict")

        async def audio() -> AsyncIterator[rtc.AudioFrame]:
            assert asset is not None
            for frame in asset.frames:
                yield frame.replay()

        started_signal = asyncio.get_running_loop().create_future()
        sink = self._session.output.audio
        segment_before = sink.captured_playout_segments
        quiet = False
        event_count = 0
        correlated = True
        finished: bool | None = None

        async def check_quiet() -> None:
            nonlocal quiet
            if sink.captured_playout_segments == segment_before:
                await sink.wait_for_playout()
                quiet = sink.captured_playout_segments == segment_before

        def on_finished(event: PlaybackFinishedEvent) -> None:
            nonlocal event_count, correlated, finished
            event_count += 1
            correlated = correlated and (
                quiet
                and self._active is not None
                and self._session.current_speech is self._active
                and self._session.output.audio is sink
                and self._session.output.audio_enabled
                and sink.captured_playout_segments == segment_before + 1
                and isinstance(event, PlaybackFinishedEvent)
                and type(event.playback_position) in (int, float)
                and isfinite(event.playback_position)
                and event.playback_position > 0
                and type(event.interrupted) is bool
            )
            if correlated:
                finished = event.interrupted

        def on_state(event: AgentStateChangedEvent) -> None:
            if (
                event.new_state == "speaking"
                and self._active is not None
                and self._session.current_speech is self._active
                and not started_signal.done()
            ):
                started_signal.set_result(None)

        self._playing = True
        self._play_task = asyncio.current_task()
        handle: SpeechHandle | None = None
        waiter: asyncio.Task[None] | None = None
        started = failed = cancelled = False
        result: PlaybackResult | None = None
        baseline: asyncio.Task[None] | None = None
        with sdk_log_guard():
            self._session.on("agent_state_changed", on_state)
            sink.on("playback_finished", on_finished)
            try:
                # No extra wait before speech. If the public drain probe cannot
                # establish an empty sink before capture, evidence stays unknown.
                baseline = asyncio.create_task(check_quiet())
                if asset is None:
                    handle = self._session.say(text, allow_interruptions=True, add_to_chat_ctx=True)
                else:
                    handle = self._session.say(
                        text, audio=audio(), allow_interruptions=True, add_to_chat_ctx=True
                    )
                self._active = handle
                waiter = asyncio.create_task(handle.wait_for_playout())
                await asyncio.wait((waiter, started_signal), return_when=asyncio.FIRST_COMPLETED)
                if started_signal.done():
                    started = True
                    await on_started()
                await waiter
                if handle.exception() is not None:
                    raise SpeechError("playback_failed")
                metric_started, spoken = _heard(handle)
                if not started and metric_started:
                    started = True
                    await on_started()
                complete = started and not handle.interrupted
                # SDK message text may be truncated by interruption. Never substitute
                # the requested whole stem when playback stopped partway through.
                evidence: PlaybackEvidence = "unknown"
                if (
                    quiet
                    and self._session.output.audio is sink
                    and self._session.output.audio_enabled
                ):
                    segments = sink.captured_playout_segments - segment_before
                    if not started and event_count == segments == 0:
                        evidence = "not_started"
                    elif (
                        started
                        and correlated
                        and event_count == segments == 1
                        and finished is not None
                    ):
                        evidence = _playout_evidence(handle, text, finished)
                if not handle.interrupted and evidence != "not_started":
                    # A text-only or ambiguous SDK handle cannot establish first audio.
                    message = handle.chat_items[0] if evidence == "sdk_complete" else None
                    observe_guarded_audio(
                        message.metrics if isinstance(message, llm.ChatMessage) else None
                    )
                result = PlaybackResult(started, complete, spoken if started else "", evidence)
            except asyncio.CancelledError:
                cancelled = True
            except Exception:
                failed = True
            finally:
                if handle is not None and not handle.done():
                    stopped, stop_cancelled = await self._stop(handle)
                    cancelled = cancelled or stop_cancelled
                    if not stopped:
                        failed = True
                if waiter is not None and not waiter.done():
                    waiter.cancel()
                    await asyncio.gather(waiter, return_exceptions=True)
                if not started_signal.done():
                    started_signal.cancel()
                self._session.off("agent_state_changed", on_state)
                sink.off("playback_finished", on_finished)
                self._active = None
                self._play_task = None
                self._playing = False
                if baseline is not None:
                    if not baseline.done():
                        baseline.cancel()
                    await asyncio.gather(baseline, return_exceptions=True)
        if cancelled:
            _raise_clean(asyncio.CancelledError("Interview speech playback cancelled."))
        if failed:
            _raise_clean(SpeechError("playback_failed"))
        assert result is not None
        return result

    async def _stop(self, handle: SpeechHandle) -> tuple[bool, bool]:
        try:
            handle.interrupt(force=True)
            await asyncio.wait_for(handle.wait_for_playout(), timeout=_CLEANUP_SECONDS)
        except asyncio.CancelledError:
            return False, True
        except Exception:
            return False, False
        return True, False

    async def cancel(self) -> None:
        with sdk_log_guard():
            if self._active is not None:
                stopped, cancelled = await self._stop(self._active)
                if cancelled:
                    _raise_clean(
                        asyncio.CancelledError("Interview speech cancellation interrupted.")
                    )
                if not stopped:
                    _raise_clean(SpeechError("cleanup_failed"))

    async def aclose(self) -> None:
        self._closed = True
        self._generation += 1
        self._assets.clear()
        task = self._prepare_task
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        try:
            await self.cancel()
        finally:
            playing = self._play_task
            if playing is not None and playing is not asyncio.current_task() and not playing.done():
                playing.cancel()
                await asyncio.gather(playing, return_exceptions=True)
