"""Explicit development audio transport, independent of the faculty interview brain."""

import asyncio
import os
from collections.abc import Callable, Iterator
from contextlib import AsyncExitStack, contextmanager
from typing import Literal

from livekit.agents import (
    Agent,
    AgentSession,
    APIConnectOptions,
    AutoSubscribe,
    JobContext,
    SessionConnectOptions,
    inference,
    room_io,
    vad,
)
from livekit.agents.voice.events import CloseEvent, ErrorEvent
from livekit.plugins import soniox
from matchwise_core.development_audio import DevelopmentDispatch
from pydantic import SecretStr

from .config import AgentSettings
from .latency import LatencyCollector, attach_latency
from .live_llm import build_live_llm
from .privacy import configure_sdk_privacy, sdk_log_guard

DEVELOPMENT_PROMPT = (
    "You are Dr. Morgan, a friendly practice interviewer. Ask one question at a time."
)
PARTICIPANT_JOIN_TIMEOUT_SECONDS = 60.0
_INFERENCE_URL = "https://agent-gateway.livekit.cloud/v1"
RunMode = Literal["development", "production"]


class AudioRuntimeError(RuntimeError):
    """A fixed failure code; never retain provider errors or session content."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"development_audio: {code}")


def require_development_audio(settings: AgentSettings) -> None:
    if (
        settings.agent_run_mode != "development"
        or not settings.dev_audio_enabled
        or settings.app_env != "development"
        or settings.mock_mode
        or settings.avatar_mode != "none"
    ):
        raise AudioRuntimeError("disabled")


def require_runtime(settings: AgentSettings) -> RunMode:
    """Return the explicitly selected, validated run mode or fail closed.

    Development is the existing #28 contract. Production (#106) is the LiveKit
    Cloud hosted worker: explicit AGENT_RUN_MODE=production, APP_ENV=production,
    no mock or development audio, audio only. Anything else is refused.
    """
    if settings.agent_run_mode == "production":
        if (
            settings.app_env != "production"
            or settings.mock_mode
            or settings.dev_audio_enabled
            or settings.avatar_mode != "none"
        ):
            raise AudioRuntimeError("disabled")
        return "production"
    require_development_audio(settings)
    return "development"


def _secret(value: SecretStr | None) -> str:
    if value is None:
        raise AudioRuntimeError("invalid_configuration")
    return value.get_secret_value()


@contextmanager
def sdk_environment(settings: AgentSettings) -> Iterator[None]:
    """Bridge SDK-only environment reads to validated settings.

    Development pins the deployment, name override and worker token so a local
    worker can never register as a hosted one. Production leaves the variables
    LiveKit Cloud injects into hosted containers untouched: the documented
    LIVEKIT_AGENT_DEPLOYMENT (empty for the production deployment), and the
    LIVEKIT_WORKER_TOKEN / LIVEKIT_AGENT_NAME_OVERRIDE the SDK reads for hosted
    agents. The agent name still comes from the validated rtc_session argument.
    """
    mode = require_runtime(settings)
    values = {
        "LIVEKIT_URL": _secret(settings.livekit_url),
        "LIVEKIT_API_KEY": _secret(settings.livekit_api_key),
        "LIVEKIT_API_SECRET": _secret(settings.livekit_api_secret),
        "LIVEKIT_INFERENCE_URL": _INFERENCE_URL,
        "LIVEKIT_INFERENCE_API_KEY": _secret(settings.livekit_api_key),
        "LIVEKIT_INFERENCE_API_SECRET": _secret(settings.livekit_api_secret),
        # The selected detector is cloud v1; do not preload the unused mini model.
        "LIVEKIT_AGENTS_PRELOAD_LOCAL_INFERENCE": "0",
    }
    if mode == "development":
        values.update(
            {
                "LIVEKIT_AGENT_DEPLOYMENT": settings.livekit_agent_deployment,
                "LIVEKIT_AGENT_NAME_OVERRIDE": settings.livekit_agent_name,
                "LIVEKIT_WORKER_TOKEN": "",
            }
        )
    previous = {key: os.environ.get(key) for key in values}
    try:
        os.environ.update(values)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _load_vad() -> vad.VAD:
    # Keep native model initialization behind the explicit development guard.
    from livekit.plugins import silero

    return silero.VAD.load(max_buffered_speech=420.0)


def _build_audio_session(
    settings: AgentSettings, resources: AsyncExitStack, *, provider_recovery: bool = False
) -> AgentSession[None]:
    stt = soniox.STT(
        api_key=_secret(settings.soniox_api_key),
        params=soniox.STTOptions(
            model=settings.soniox_stt_model,
            language_hints=["en"],
            max_endpoint_delay_ms=500,
        ),
    )
    resources.push_async_callback(stt.aclose)
    live_llm = build_live_llm(settings)
    resources.push_async_callback(live_llm.aclose)
    tts = soniox.TTS(
        api_key=_secret(settings.soniox_api_key),
        model=settings.soniox_tts_model,
        voice=_secret(settings.soniox_tts_voice),
        language="en",
        audio_format="pcm_s16le",
        sample_rate=24000,
    )
    resources.push_async_callback(tts.aclose)
    session: AgentSession[None] = AgentSession(
        stt=stt,
        llm=live_llm,
        tts=tts,
        vad=_load_vad(),
        turn_handling={
            "turn_detection": inference.TurnDetector(
                version="v1",
                local_fallback=False,
                base_url=_INFERENCE_URL,
                api_key=_secret(settings.livekit_api_key),
                api_secret=_secret(settings.livekit_api_secret),
                conn_options=APIConnectOptions(max_retry=0),
            ),
            "endpointing": {
                "mode": settings.endpointing_mode,
                "min_delay": settings.endpointing_min_delay,
                "max_delay": settings.endpointing_max_delay,
            },
            "interruption": {
                "mode": "adaptive",
                "min_duration": 0.5,
                "false_interruption_timeout": 2.0,
                "resume_false_interruption": True,
            },
            "preemptive_generation": {
                "enabled": True,
                "preemptive_tts": False,
                "max_speech_duration": 240.0,
                "max_retries": 3,
            },
            "user_turn_limit": {"max_duration": 420.0, "max_words": None},
        },
        user_away_timeout=settings.no_answer_nudge_seconds,
        conn_options=SessionConnectOptions(
            stt_conn_options=APIConnectOptions(max_retry=2 if provider_recovery else 0),
            llm_conn_options=APIConnectOptions(max_retry=0),
            tts_conn_options=APIConnectOptions(max_retry=2 if provider_recovery else 0),
            # The structured coordinator owns the three-attempt LLM budget.
            max_unrecoverable_errors=3 if provider_recovery else 1,
        ),
    )
    resources.push_async_callback(session.aclose)
    return session


def _bind_adaptive_failure(
    session: AgentSession[None], resources: AsyncExitStack, failed: Callable[[], None]
) -> None:
    # Agents 1.8.10 hides adaptive failures from session.error; fail closed on upgrades/drift.
    activity = session._activity
    if activity is None or not activity._interruption_detection_enabled:
        raise AudioRuntimeError("adaptive_detection_unavailable")
    detector = activity._interruption_detector
    if not isinstance(detector, inference.AdaptiveInterruptionDetector):
        raise AudioRuntimeError("adaptive_detection_unavailable")

    def on_error(_event: inference.InterruptionDetectionError) -> None:
        failed()

    detector.on("error", on_error)
    resources.callback(detector.off, "error", on_error)


async def run_development_session(
    ctx: JobContext,
    settings: AgentSettings,
    *,
    agent_factory: Callable[[AgentSession[None]], Agent] | None = None,
) -> LatencyCollector:
    """Run only an opaque, explicitly dispatched development room until it closes."""
    require_development_audio(settings)
    resources = AsyncExitStack()
    cleanup_lock = asyncio.Lock()
    closed = asyncio.Event()
    phase = "invalid_dispatch"
    failure: AudioRuntimeError | None = None
    collector: LatencyCollector | None = None

    async def close_resources() -> None:
        async with cleanup_lock:
            await resources.aclose()

    with sdk_environment(settings), sdk_log_guard():
        try:
            # Disable the SDK's pre-session crash-log upload path as well as session recording.
            ctx.init_recording(
                {"audio": False, "transcript": False, "logs": False, "traces": False}
            )
            dispatch = DevelopmentDispatch.from_json(ctx.job.metadata)
            if ctx.job.room.name != dispatch.room_name:
                raise AudioRuntimeError("invalid_dispatch")
            configure_sdk_privacy()
            phase = "provider_initialization_failed"
            session = _build_audio_session(settings, resources)
            collector = attach_latency(session)
            provider_failed = False

            @session.on("close")
            def on_close(event: CloseEvent) -> None:
                nonlocal provider_failed
                provider_failed = provider_failed or event.error is not None
                closed.set()

            @session.on("error")
            def on_error(_event: ErrorEvent) -> None:
                nonlocal provider_failed
                provider_failed = True
                closed.set()

            def on_adaptive_failure() -> None:
                nonlocal provider_failed
                provider_failed = True
                closed.set()

            ctx.add_shutdown_callback(close_resources)
            phase = "room_connection_failed"
            await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
            if ctx.room.name != dispatch.room_name:
                raise AudioRuntimeError("invalid_dispatch")
            await asyncio.wait_for(
                ctx.wait_for_participant(identity=dispatch.participant_identity),
                timeout=PARTICIPANT_JOIN_TIMEOUT_SECONDS,
            )
            phase = "session_start_failed"
            await session.start(
                agent=agent_factory(session)
                if agent_factory
                else Agent(instructions=DEVELOPMENT_PROMPT),
                room=ctx.room,
                room_options=room_io.RoomOptions(
                    participant_identity=dispatch.participant_identity,
                    video_input=False,
                    audio_input=True,
                    audio_output=True,
                    text_input=False,
                    text_output=True,
                ),
                record=False,
                session_host=False,
            )
            _bind_adaptive_failure(session, resources, on_adaptive_failure)
            phase = "provider_failed"
            if agent_factory is not None:
                # A structured agent owns its guarded greeting and turn hooks.
                # Never also start the old unstructured automatic greeting.
                await closed.wait()
                if provider_failed:
                    raise AudioRuntimeError("provider_failed")
            else:
                greeting = session.generate_reply(
                    instructions="Greet the student and ask your first practice question."
                )
                greeting_wait = asyncio.ensure_future(greeting)
                close_wait = asyncio.create_task(closed.wait())
                try:
                    # A provider can fail while greeting is pending; closing must win that race.
                    await asyncio.wait(
                        (greeting_wait, close_wait), return_when=asyncio.FIRST_COMPLETED
                    )
                    if greeting_wait.done():
                        await greeting_wait
                        if greeting.exception() is not None:
                            raise AudioRuntimeError("provider_failed")
                    if not closed.is_set():
                        await close_wait
                    if provider_failed:
                        raise AudioRuntimeError("provider_failed")
                finally:
                    for waiter in (greeting_wait, close_wait):
                        if not waiter.done():
                            waiter.cancel()
                    await asyncio.gather(greeting_wait, close_wait, return_exceptions=True)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            failure = AudioRuntimeError(
                error.code if isinstance(error, AudioRuntimeError) else phase
            )
        finally:
            try:
                await close_resources()
            except Exception:
                failure = AudioRuntimeError("cleanup_failed")
    if failure is not None:
        raise failure
    assert collector is not None
    return collector
