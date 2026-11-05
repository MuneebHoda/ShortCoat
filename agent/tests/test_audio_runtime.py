"""Exercise development runtime boundaries with synthetic SDK events and clients."""

import asyncio
import logging
import os
import pickle
import signal
import sys
from collections.abc import Awaitable, Callable, Generator
from types import SimpleNamespace
from typing import Any, cast

import pytest
from livekit import rtc
from livekit.agents import (
    Agent,
    AgentSession,
    APIConnectOptions,
    AutoSubscribe,
    JobContext,
    JobProcess,
    inference,
    llm,
)
from livekit.agents import job as sdk_job
from livekit.agents.testing import fake_job_context
from livekit.agents.types import NOT_GIVEN, NotGivenOr
from livekit.plugins import soniox
from matchwise_agent import main, runtime
from matchwise_agent.config import AgentSettings
from matchwise_agent.latency import LatencyCollector
from matchwise_core.development_audio import DevelopmentDispatch

PRIVATE = "SYNTHETIC_PROVIDER_CONTENT_NEVER_LOG"
ENV = {
    "APP_ENV": "development",
    "DEV_AUDIO_ENABLED": "true",
    "MOCK_MODE": "false",
    "AVATAR_MODE": "none",
    "LIVEKIT_URL": "wss://synthetic.livekit.cloud",
    "LIVEKIT_API_KEY": "synthetic-api-key",
    "LIVEKIT_API_SECRET": "synthetic-" * 4,
    "SONIOX_API_KEY": "synthetic-soniox-key",
    "SONIOX_TTS_VOICE": "Adrian",
    "ANTHROPIC_API_KEY": "synthetic-anthropic-key",
}
SYNTHETIC_CONNECTION_OPTIONS = APIConnectOptions(max_retry=0)


class FakeProvider:
    def __init__(self, options: dict[str, Any]) -> None:
        self.options = options
        self.closed = 0
        self.fail_close = False

    async def aclose(self) -> None:
        self.closed += 1
        if self.fail_close:
            raise RuntimeError(PRIVATE)


class FakeSpeech:
    def __init__(self, error: Exception | None = None, *, pending: bool = False) -> None:
        self.error = error
        self.pending = pending
        self.started = asyncio.Event()
        self.cancelled = False

    def __await__(self) -> Generator[Any, None, None]:
        async def complete() -> None:
            self.started.set()
            if self.pending:
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise

        return complete().__await__()

    def exception(self) -> Exception | None:
        return self.error


class FakeSession(rtc.EventEmitter[str]):
    def __init__(self, **options: Any) -> None:
        super().__init__()
        self.options = options
        self.start_options: dict[str, Any] = {}
        self.reply_options: dict[str, Any] = {}
        self.started = asyncio.Event()
        self.closed = 0
        self.auto_close = True
        self.start_error = False
        self.reply_error = False
        self.reply_pending = False
        self.close_error = False
        self.detector = inference.AdaptiveInterruptionDetector(
            api_key=ENV["LIVEKIT_API_KEY"], api_secret=ENV["LIVEKIT_API_SECRET"]
        )
        self._activity = SimpleNamespace(
            _interruption_detection_enabled=True, _interruption_detector=self.detector
        )

    async def start(self, **options: Any) -> None:
        self.start_options = options
        self.started.set()
        if self.start_error:
            raise RuntimeError(PRIVATE)

    def generate_reply(self, **options: Any) -> FakeSpeech:
        self.reply_options = options
        if self.auto_close:
            asyncio.get_running_loop().call_soon(self.emit, "close", SimpleNamespace(error=None))
        self.greeting = FakeSpeech(
            RuntimeError(PRIVATE) if self.reply_error else None, pending=self.reply_pending
        )
        return self.greeting

    async def aclose(self) -> None:
        self.closed += 1
        self.emit("close", SimpleNamespace(error=None))
        if self.close_error:
            raise RuntimeError(PRIVATE)


class FakeJob:
    def __init__(self, dispatch: DevelopmentDispatch) -> None:
        self.job = SimpleNamespace(
            metadata=dispatch.model_dump_json(by_alias=True),
            room=SimpleNamespace(name=dispatch.room_name),
        )
        self.room = SimpleNamespace(name=dispatch.room_name)
        self.connected: list[AutoSubscribe] = []
        self.participants: list[str] = []
        self.callbacks: list[Callable[[], Awaitable[None]]] = []
        self.connect_error = False
        self.join_error = False
        self.join_hangs = False
        self.recording_options: dict[str, bool] = {}

    def init_recording(self, options: dict[str, bool]) -> None:
        self.recording_options = options

    async def connect(self, *, auto_subscribe: AutoSubscribe) -> None:
        self.connected.append(auto_subscribe)
        if self.connect_error:
            raise RuntimeError(PRIVATE)

    async def wait_for_participant(self, *, identity: str) -> SimpleNamespace:
        self.participants.append(identity)
        if self.join_error:
            raise RuntimeError(PRIVATE)
        if self.join_hangs:
            await asyncio.Event().wait()
        return SimpleNamespace(identity=identity)

    def add_shutdown_callback(self, callback: Callable[[], Awaitable[None]]) -> None:
        self.callbacks.append(callback)


@pytest.fixture
def settings() -> AgentSettings:
    return AgentSettings.from_environment(ENV)


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    state = SimpleNamespace(
        providers={}, sessions=[], fail_at=None, configure_calls=0, session_options={}
    )

    def configure() -> None:
        state.configure_calls += 1

    def provider(name: str, options: dict[str, Any]) -> FakeProvider:
        if state.fail_at == name:
            raise RuntimeError(PRIVATE)
        value = FakeProvider(options)
        state.providers[name] = value
        return value

    def session(**options: Any) -> FakeSession:
        if state.fail_at == "session":
            raise RuntimeError(PRIVATE)
        value = FakeSession(**options)
        for name, option in state.session_options.items():
            setattr(value, name, option)
        state.sessions.append(value)
        return value

    monkeypatch.setattr(runtime, "configure_sdk_privacy", configure)
    monkeypatch.setattr(soniox, "STT", lambda **options: provider("stt", options))
    monkeypatch.setattr(runtime, "build_live_llm", lambda value: provider("llm", {}))
    monkeypatch.setattr(soniox, "TTS", lambda **options: provider("tts", options))
    monkeypatch.setattr(runtime, "_load_vad", lambda: provider("vad", {}))
    monkeypatch.setattr(inference, "TurnDetector", lambda **options: options)
    monkeypatch.setattr(runtime, "AgentSession", session)
    return state


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_structured_agent_factory_skips_unstructured_greeting_and_preserves_cleanup(
    settings: AgentSettings, harness: SimpleNamespace, cleanup_fails: bool
) -> None:
    dispatch = DevelopmentDispatch.create()
    job = FakeJob(dispatch)
    supplied = Agent(instructions="Synthetic guarded host.", llm=None)

    def factory(session: AgentSession[None]) -> Agent:
        fake = cast(FakeSession, session)
        fake.close_error = cleanup_fails
        asyncio.get_running_loop().call_soon(fake.emit, "close", SimpleNamespace(error=None))
        return supplied

    if cleanup_fails:
        with pytest.raises(runtime.AudioRuntimeError, match="cleanup_failed"):
            asyncio.run(
                runtime.run_development_session(
                    cast(JobContext, job), settings, agent_factory=factory
                )
            )
    else:
        asyncio.run(
            runtime.run_development_session(cast(JobContext, job), settings, agent_factory=factory)
        )
    session = harness.sessions[0]
    assert session.start_options["agent"] is supplied
    assert session.reply_options == {}
    assert session.closed == 1
    assert all(
        provider.closed == 1
        for provider in harness.providers.values()
        if provider is not harness.providers["vad"]
    )
    assert job.recording_options == {
        "audio": False,
        "transcript": False,
        "logs": False,
        "traces": False,
    }


def test_runtime_builds_audio_providers_and_binds_the_intended_student(
    settings: AgentSettings, harness: SimpleNamespace
) -> None:
    dispatch = DevelopmentDispatch.create()
    job = FakeJob(dispatch)
    collector = asyncio.run(runtime.run_development_session(cast(JobContext, job), settings))
    session = harness.sessions[0]
    assert harness.configure_calls == 1
    assert job.connected == [AutoSubscribe.AUDIO_ONLY]
    assert job.recording_options == {
        "audio": False,
        "transcript": False,
        "logs": False,
        "traces": False,
    }
    assert job.participants == [dispatch.participant_identity]
    assert session.start_options["record"] is False
    assert session.start_options["session_host"] is False
    assert session.start_options["room"] is job.room
    agent = session.start_options["agent"]
    assert agent.instructions == runtime.DEVELOPMENT_PROMPT
    assert agent.tools == []
    options = session.start_options["room_options"]
    assert options.participant_identity == dispatch.participant_identity
    assert options.video_input is False
    assert options.audio_input is True
    assert options.audio_output is True
    assert options.text_input is False
    assert options.text_output is True
    assert "first practice question" in session.reply_options["instructions"]
    assert session.closed == 1
    assert all(harness.providers[name].closed == 1 for name in ("stt", "llm", "tts"))
    assert collector.summary()["turns"] == 0


def test_verified_provider_and_turn_options_are_explicit(
    settings: AgentSettings, harness: SimpleNamespace
) -> None:
    asyncio.run(
        runtime.run_development_session(
            cast(JobContext, FakeJob(DevelopmentDispatch.create())), settings
        )
    )
    stt = harness.providers["stt"].options
    assert stt["params"].model == "stt-rt-v6"
    assert stt["params"].language_hints == ["en"]
    assert stt["params"].max_endpoint_delay_ms == 500
    assert harness.providers["tts"].options == {
        "api_key": ENV["SONIOX_API_KEY"],
        "model": "tts-rt-v2",
        "voice": "Adrian",
        "language": "en",
        "audio_format": "pcm_s16le",
        "sample_rate": 24000,
    }
    session = harness.sessions[0]
    turn = session.options["turn_handling"]
    assert turn["turn_detection"]["version"] == "v1"
    assert turn["turn_detection"]["local_fallback"] is False
    assert turn["turn_detection"]["conn_options"].max_retry == 0
    assert turn["endpointing"] == {"mode": "dynamic", "min_delay": 0.6, "max_delay": 10.0}
    assert turn["interruption"] == {
        "mode": "adaptive",
        "min_duration": 0.5,
        "false_interruption_timeout": 2.0,
        "resume_false_interruption": True,
    }
    assert turn["preemptive_generation"] == {
        "enabled": True,
        "preemptive_tts": False,
        "max_speech_duration": 240.0,
        "max_retries": 3,
    }
    assert turn["user_turn_limit"] == {"max_duration": 420.0, "max_words": None}
    assert session.options["user_away_timeout"] == 20
    connection = session.options["conn_options"]
    assert connection.stt_conn_options.max_retry == 0
    assert connection.llm_conn_options.max_retry == 0
    assert connection.tts_conn_options.max_retry == 0
    assert connection.max_unrecoverable_errors == 1


def test_bound_interview_provider_budget_keeps_llm_retries_in_the_coordinator(
    settings: AgentSettings, harness: SimpleNamespace
) -> None:
    async def scenario() -> None:
        from contextlib import AsyncExitStack

        async with AsyncExitStack() as resources:
            runtime._build_audio_session(settings, resources, provider_recovery=True)
            connection = harness.sessions[0].options["conn_options"]
            assert connection.stt_conn_options.max_retry == 2
            assert connection.tts_conn_options.max_retry == 2
            assert connection.llm_conn_options.max_retry == 0
            assert connection.max_unrecoverable_errors == 3

    asyncio.run(scenario())


@pytest.mark.parametrize("component", ["stt", "llm", "tts", "vad", "session"])
def test_construction_failure_closes_already_created_providers_without_content(
    settings: AgentSettings, harness: SimpleNamespace, component: str
) -> None:
    harness.fail_at = component
    with pytest.raises(
        runtime.AudioRuntimeError, match="provider_initialization_failed"
    ) as captured:
        asyncio.run(
            runtime.run_development_session(
                cast(JobContext, FakeJob(DevelopmentDispatch.create())), settings
            )
        )
    for name, provider in harness.providers.items():
        if name != "vad":
            assert provider.closed == 1
    assert PRIVATE not in str(captured.value)
    assert captured.value.__context__ is None
    assert captured.value.__cause__ is None


@pytest.mark.parametrize("failure", ["connect", "join", "timeout", "start", "reply"])
def test_runtime_failure_paths_are_safe_and_close_resources(
    settings: AgentSettings,
    harness: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    job = FakeJob(DevelopmentDispatch.create())
    if failure == "connect":
        job.connect_error = True
    elif failure == "join":
        job.join_error = True
    elif failure == "timeout":
        job.join_hangs = True
        monkeypatch.setattr(runtime, "PARTICIPANT_JOIN_TIMEOUT_SECONDS", 0.01)
    elif failure == "start":
        harness.session_options = {"start_error": True}
    else:
        harness.session_options = {"reply_error": True}
    with pytest.raises(runtime.AudioRuntimeError) as captured:
        asyncio.run(runtime.run_development_session(cast(JobContext, job), settings))
    assert PRIVATE not in str(captured.value)
    assert captured.value.__context__ is None
    assert captured.value.__cause__ is None
    assert harness.sessions[0].closed == 1
    assert all(harness.providers[name].closed == 1 for name in ("stt", "llm", "tts"))


@pytest.mark.parametrize("bad", ["metadata", "room", "connected_room"])
def test_untrusted_dispatch_never_selects_an_arbitrary_room_or_participant(
    settings: AgentSettings, harness: SimpleNamespace, bad: str
) -> None:
    job = FakeJob(DevelopmentDispatch.create())
    if bad == "metadata":
        job.job.metadata = '{"private":"' + PRIVATE + '"}'
    elif bad == "room":
        job.job.room.name = PRIVATE
    else:
        job.room.name = PRIVATE
    with pytest.raises(runtime.AudioRuntimeError, match="invalid_dispatch") as captured:
        asyncio.run(runtime.run_development_session(cast(JobContext, job), settings))
    assert PRIVATE not in str(captured.value)
    assert captured.value.__context__ is None
    assert job.participants == []
    if bad != "connected_room":
        assert job.connected == []
        assert harness.providers == {}


def test_session_stays_alive_until_close_and_shutdown_cleanup_is_idempotent(
    settings: AgentSettings, harness: SimpleNamespace
) -> None:
    harness.session_options = {"auto_close": False}

    async def scenario() -> None:
        job = FakeJob(DevelopmentDispatch.create())
        task = asyncio.create_task(runtime.run_development_session(cast(JobContext, job), settings))
        while not harness.sessions or not harness.sessions[0].reply_options:
            await asyncio.sleep(0)
        assert not task.done()
        await asyncio.gather(job.callbacks[0](), job.callbacks[0]())
        await asyncio.wait_for(task, timeout=1)
        assert harness.sessions[0].closed == 1
        assert all(harness.providers[name].closed == 1 for name in ("stt", "llm", "tts"))

    asyncio.run(scenario())


def test_provider_error_event_stops_the_runtime_without_exposing_the_error(
    settings: AgentSettings, harness: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    harness.session_options = {"auto_close": False}

    async def scenario() -> None:
        task = asyncio.create_task(
            runtime.run_development_session(
                cast(JobContext, FakeJob(DevelopmentDispatch.create())), settings
            )
        )
        while not harness.sessions or not harness.sessions[0].reply_options:
            await asyncio.sleep(0)
        harness.sessions[0].emit("error", SimpleNamespace(error=RuntimeError(PRIVATE)))
        with pytest.raises(runtime.AudioRuntimeError, match="provider_failed"):
            await task
        assert harness.sessions[0].closed == 1

    asyncio.run(scenario())
    assert PRIVATE not in caplog.text


@pytest.mark.parametrize("state", ["missing", "wrong_detector", "degraded"])
def test_adaptive_detection_cannot_silently_start_with_a_fallback(
    settings: AgentSettings, harness: SimpleNamespace, state: str
) -> None:
    activity = (
        None
        if state == "missing"
        else SimpleNamespace(
            _interruption_detection_enabled=state != "degraded",
            _interruption_detector=object(),
        )
    )
    harness.session_options = {"_activity": activity}
    with pytest.raises(runtime.AudioRuntimeError, match="adaptive_detection_unavailable"):
        asyncio.run(
            runtime.run_development_session(
                cast(JobContext, FakeJob(DevelopmentDispatch.create())), settings
            )
        )
    assert harness.sessions[0].reply_options == {}
    assert harness.sessions[0].closed == 1


def test_actual_sdk_adaptive_error_emitter_ends_the_session_and_removes_the_hook(
    settings: AgentSettings, harness: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    harness.session_options = {"auto_close": False}

    async def scenario() -> None:
        task = asyncio.create_task(
            runtime.run_development_session(
                cast(JobContext, FakeJob(DevelopmentDispatch.create())), settings
            )
        )
        while not harness.sessions or not harness.sessions[0].reply_options:
            await asyncio.sleep(0)
        session = harness.sessions[0]
        assert isinstance(session.detector, inference.AdaptiveInterruptionDetector)
        session.detector.emit(
            "error",
            inference.InterruptionDetectionError(
                label="synthetic-detector", error=RuntimeError(PRIVATE), recoverable=False
            ),
        )
        with pytest.raises(runtime.AudioRuntimeError, match="provider_failed"):
            await task
        assert session.closed == 1
        # Re-emitting after teardown has no runtime callback and cannot retain the session.
        assert not session.detector._events.get("error")

    asyncio.run(scenario())
    assert PRIVATE not in caplog.text


@pytest.mark.parametrize("event", ["adaptive_error", "provider_error", "normal_close"])
def test_close_or_failure_interrupts_a_pending_greeting_without_leaking_waiters(
    settings: AgentSettings, harness: SimpleNamespace, event: str
) -> None:
    harness.session_options = {"auto_close": False, "reply_pending": True}

    async def scenario() -> None:
        task = asyncio.create_task(
            runtime.run_development_session(
                cast(JobContext, FakeJob(DevelopmentDispatch.create())), settings
            )
        )
        while not harness.sessions or not harness.sessions[0].reply_options:
            await asyncio.sleep(0)
        session = harness.sessions[0]
        await session.greeting.started.wait()
        if event == "adaptive_error":
            session.detector.emit(
                "error",
                inference.InterruptionDetectionError(
                    label="synthetic-detector", error=RuntimeError(PRIVATE), recoverable=False
                ),
            )
        elif event == "provider_error":
            session.emit("error", SimpleNamespace(error=RuntimeError(PRIVATE)))
        else:
            session.emit("close", SimpleNamespace(error=None))
        if event == "normal_close":
            collector = await asyncio.wait_for(task, timeout=1)
            assert collector.summary()["turns"] == 0
        else:
            with pytest.raises(runtime.AudioRuntimeError, match="provider_failed"):
                await asyncio.wait_for(task, timeout=1)
        assert session.greeting.cancelled
        assert session.closed == 1
        assert all(harness.providers[name].closed == 1 for name in ("stt", "llm", "tts"))
        await asyncio.sleep(0)
        assert not [item for item in asyncio.all_tasks() if item is not asyncio.current_task()]

    asyncio.run(scenario())


def test_cancellation_closes_resources_and_is_not_treated_as_success(
    settings: AgentSettings, harness: SimpleNamespace
) -> None:
    harness.session_options = {"auto_close": False}

    async def scenario() -> None:
        task = asyncio.create_task(
            runtime.run_development_session(
                cast(JobContext, FakeJob(DevelopmentDispatch.create())), settings
            )
        )
        while not harness.sessions or not harness.sessions[0].reply_options:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert harness.sessions[0].closed == 1
        assert all(harness.providers[name].closed == 1 for name in ("stt", "llm", "tts"))

    asyncio.run(scenario())


def test_cleanup_failures_propagate_and_other_resources_still_close(
    settings: AgentSettings, harness: SimpleNamespace
) -> None:
    harness.session_options = {"close_error": True}
    with pytest.raises(runtime.AudioRuntimeError, match="cleanup_failed") as captured:
        asyncio.run(
            runtime.run_development_session(
                cast(JobContext, FakeJob(DevelopmentDispatch.create())), settings
            )
        )
    assert PRIVATE not in str(captured.value)
    assert captured.value.__context__ is None
    assert all(harness.providers[name].closed == 1 for name in ("stt", "llm", "tts"))


@pytest.mark.parametrize(
    "changes",
    [
        {"dev_audio_enabled": False},
        {"app_env": "production"},
        {"mock_mode": True},
        {"avatar_mode": "boston_health_ai"},
    ],
)
def test_runtime_refuses_non_development_or_mock_settings_before_provider_construction(
    settings: AgentSettings, harness: SimpleNamespace, changes: dict[str, object]
) -> None:
    invalid = settings.model_copy(update=changes)
    with pytest.raises(runtime.AudioRuntimeError, match="disabled"):
        asyncio.run(
            runtime.run_development_session(
                cast(JobContext, FakeJob(DevelopmentDispatch.create())), invalid
            )
        )
    assert harness.providers == {}


def test_sdk_environment_uses_validated_values_and_restores_hostile_overrides(
    settings: AgentSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    overrides = {
        "LIVEKIT_INFERENCE_URL": "https://synthetic.invalid/unused",
        "LIVEKIT_INFERENCE_API_KEY": PRIVATE,
        "LIVEKIT_AGENT_NAME_OVERRIDE": "production-agent",
        "LIVEKIT_WORKER_TOKEN": PRIVATE,
        "LIVEKIT_AGENT_DEPLOYMENT": "production",
    }
    for key, value in overrides.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("LIVEKIT_INFERENCE_API_SECRET", raising=False)
    with runtime.sdk_environment(settings):
        assert os.environ["LIVEKIT_INFERENCE_URL"] == "https://agent-gateway.livekit.cloud/v1"
        assert os.environ["LIVEKIT_INFERENCE_API_KEY"] == ENV["LIVEKIT_API_KEY"]
        assert os.environ["LIVEKIT_INFERENCE_API_SECRET"] == ENV["LIVEKIT_API_SECRET"]
        assert os.environ["LIVEKIT_AGENT_DEPLOYMENT"] == "shortcoat-dev"
        assert os.environ["LIVEKIT_AGENT_NAME_OVERRIDE"] == "matchwise-interviewer"
        assert os.environ["LIVEKIT_WORKER_TOKEN"] == ""
        assert os.environ["LIVEKIT_AGENTS_PRELOAD_LOCAL_INFERENCE"] == "0"
    assert all(os.environ[key] == value for key, value in overrides.items())
    assert "LIVEKIT_INFERENCE_API_SECRET" not in os.environ


def test_worker_registration_is_development_scoped_and_spawn_pickleable(
    settings: AgentSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "configure_sdk_privacy", lambda: None)
    monkeypatch.setenv("LIVEKIT_AGENT_NAME_OVERRIDE", "production-agent")
    monkeypatch.setenv("HTTPS_PROXY", "https://synthetic-unapproved-proxy.invalid")
    server = main.create_server(settings)
    assert server._agent_name == "matchwise-interviewer"
    assert server._deployment == "shortcoat-dev"
    assert server._max_retry == 0
    assert server._host == "127.0.0.1"
    assert server._http_proxy is None
    assert server._permissions.can_publish_sources == [2]
    assert server._entrypoint_fnc is not None
    assert pickle.loads(pickle.dumps(server._entrypoint_fnc)) is not None
    assert os.environ["LIVEKIT_AGENT_NAME_OVERRIDE"] == "production-agent"


def test_process_guard_survives_job_teardown_and_setup_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "configure_sdk_privacy", lambda: None)
    process = SimpleNamespace(userdata={})
    logger = logging.getLogger("livekit.agents")
    previous = logger.handlers[:], logger.propagate, logger.level
    try:
        main._setup_process(cast(JobProcess, process))
        guard = process.userdata["shortcoat_sdk_log_guard"]
        main._setup_process(cast(JobProcess, process))
        assert process.userdata["shortcoat_sdk_log_guard"] is guard
        assert logger.level > logging.CRITICAL
    finally:
        process.userdata["shortcoat_sdk_log_guard"].__exit__(None, None, None)
    assert (logger.handlers, logger.propagate, logger.level) == previous


class FakeServer:
    def __init__(self, *, failure: str | None = None, wait: bool = False) -> None:
        self.failure = failure
        self.wait = wait
        self.closed = 0
        self.started = asyncio.Event()
        self.stop = asyncio.Event()
        self.devmode: bool | None = None

    async def run(self, *, devmode: bool) -> None:
        self.devmode = devmode
        self.started.set()
        if self.failure == "run":
            raise RuntimeError(PRIVATE)
        if self.wait:
            await self.stop.wait()

    async def aclose(self) -> None:
        self.closed += 1
        self.stop.set()
        if self.failure == "close":
            raise RuntimeError(PRIVATE)


@pytest.mark.parametrize("failure", [None, "create", "run", "close"])
def test_worker_lifecycle_and_failures_close_cleanly_without_raw_errors(
    settings: AgentSettings, monkeypatch: pytest.MonkeyPatch, failure: str | None
) -> None:
    async def scenario() -> None:
        server = FakeServer(failure=failure)

        def create(_settings: AgentSettings) -> Any:
            if failure == "create":
                raise RuntimeError(PRIVATE)
            return server

        monkeypatch.setattr(main, "create_server", create)
        previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
        if failure is None:
            await main.serve(settings)
        else:
            with pytest.raises(runtime.AudioRuntimeError) as captured:
                await main.serve(settings)
            assert PRIVATE not in str(captured.value)
            assert captured.value.__context__ is None
            assert captured.value.__cause__ is None
        if failure != "create":
            assert server.closed == 1
            assert server.devmode is True
        assert all(signal.getsignal(sig) == handler for sig, handler in previous.items())

    asyncio.run(scenario())


@pytest.mark.parametrize("cancel", [False, True])
def test_worker_signal_and_cancellation_shutdown_have_no_background_tasks(
    settings: AgentSettings, monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    async def scenario() -> None:
        server = FakeServer(wait=True)
        monkeypatch.setattr(main, "create_server", lambda _: server)
        loop = asyncio.get_running_loop()
        callbacks: dict[int, Callable[[], None]] = {}

        def register(sig: int, callback: Callable[[], None]) -> None:
            callbacks[sig] = callback

        monkeypatch.setattr(loop, "add_signal_handler", register)
        monkeypatch.setattr(loop, "remove_signal_handler", lambda _: True)
        task = asyncio.create_task(main.serve(settings))
        await server.started.wait()
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            callbacks[signal.SIGTERM]()
            await asyncio.wait_for(task, timeout=1)
        assert server.closed == 1
        assert server.stop.is_set()

    asyncio.run(scenario())


def test_job_entrypoint_emits_only_the_numeric_collector(
    settings: AgentSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    collector = LatencyCollector()
    reported: list[LatencyCollector] = []
    job = cast(JobContext, FakeJob(DevelopmentDispatch.create()))

    async def run(ctx: JobContext, value: AgentSettings) -> LatencyCollector:
        assert ctx is job
        assert value is settings
        return collector

    monkeypatch.setattr(main, "run_development_session", run)
    monkeypatch.setattr(main, "emit_latency_report", reported.append)
    asyncio.run(main._entrypoint(job, settings=settings))
    assert reported == [collector]


def test_real_sdk_job_cleanup_cannot_enable_crash_upload_after_startup_failure(
    settings: AgentSettings, harness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    exporter_calls: list[bool] = []

    def forbid_cloud_setup(**_options: Any) -> None:
        exporter_calls.append(True)
        raise AssertionError("No cloud telemetry may be initialized")

    monkeypatch.setattr(sdk_job, "_setup_cloud_tracer", forbid_cloud_setup)
    harness.fail_at = "stt"

    async def scenario() -> None:
        dispatch = DevelopmentDispatch.create()
        with fake_job_context(job_metadata=dispatch.model_dump_json(by_alias=True)) as ctx:
            ctx._info.fake_job = False
            ctx._info.url = ENV["LIVEKIT_URL"]
            ctx.job.enable_recording = True
            ctx.job.room.name = dispatch.room_name
            ctx._start_log_buffering()
            assert ctx._early_log_handler is not None
            with pytest.raises(runtime.AudioRuntimeError, match="provider_initialization_failed"):
                await runtime.run_development_session(ctx, settings)
            assert ctx._recording_initialized is True
            assert ctx._early_log_handler is None
            assert ctx._telemetry_state is None
            await ctx._on_cleanup()
            assert ctx._telemetry_state is None
            assert exporter_calls == []

    asyncio.run(scenario())


@pytest.mark.parametrize("arguments", [["console"], ["--record"], ["start"], ["dev"]])
def test_entrypoint_cannot_enable_sdk_console_recording(
    arguments: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["matchwise_agent.main", *arguments])
    with pytest.raises(runtime.AudioRuntimeError, match="unsupported_command"):
        main.main()


class SyntheticLLM(llm.LLM[str]):
    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool] | None = None,
        conn_options: APIConnectOptions = SYNTHETIC_CONNECTION_OPTIONS,
        parallel_tool_calls: NotGivenOr[bool] = NOT_GIVEN,
        tool_choice: NotGivenOr[llm.ToolChoice] = NOT_GIVEN,
        extra_kwargs: NotGivenOr[dict[str, Any]] = NOT_GIVEN,
    ) -> llm.LLMStream:
        return SyntheticStream(self, chat_ctx=chat_ctx, tools=[], conn_options=conn_options)


class SyntheticStream(llm.LLMStream):
    async def _run(self) -> None:
        self._event_ch.send_nowait(
            llm.ChatChunk(
                id="synthetic-reply",
                delta=llm.ChoiceDelta(role="assistant", content="What would you like to practice?"),
            )
        )


class BlockedLLM(SyntheticLLM):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.cancelled = asyncio.Event()

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool] | None = None,
        conn_options: APIConnectOptions = SYNTHETIC_CONNECTION_OPTIONS,
        parallel_tool_calls: NotGivenOr[bool] = NOT_GIVEN,
        tool_choice: NotGivenOr[llm.ToolChoice] = NOT_GIVEN,
        extra_kwargs: NotGivenOr[dict[str, Any]] = NOT_GIVEN,
    ) -> llm.LLMStream:
        return BlockedStream(self, chat_ctx=chat_ctx, tools=[], conn_options=conn_options)


class BlockedStream(llm.LLMStream):
    async def _run(self) -> None:
        provider = cast(BlockedLLM, self._llm)
        provider.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            provider.cancelled.set()
            raise


def test_real_sdk_non_draining_close_cancels_a_blocked_generation() -> None:
    async def scenario() -> None:
        provider = BlockedLLM()
        session: AgentSession[None] = AgentSession(
            llm=provider,
            turn_handling={"turn_detection": "manual", "interruption": {"enabled": False}},
        )
        try:
            await session.start(agent=Agent(instructions=runtime.DEVELOPMENT_PROMPT), record=False)
            greeting = session.generate_reply(user_input="A synthetic request awaiting a reply.")
            await asyncio.wait_for(provider.started.wait(), timeout=1)
            # Public aclose uses drain=False and force-interrupts pending speech in 1.8.10.
            await asyncio.wait_for(session.aclose(), timeout=1)
            assert provider.cancelled.is_set()
            assert greeting.done()
        finally:
            await session.aclose()
            await provider.aclose()

    asyncio.run(scenario())


def test_real_sdk_session_starts_and_answers_a_synthetic_typed_turn() -> None:
    async def scenario() -> None:
        # This exercises the actual AgentSession pipeline, not a mocked constructor.
        session: AgentSession[None] = AgentSession(
            llm=SyntheticLLM(),
            turn_handling={"turn_detection": "manual", "interruption": {"enabled": False}},
        )
        try:
            await session.start(agent=Agent(instructions=runtime.DEVELOPMENT_PROMPT), record=False)
            handle = session.generate_reply(user_input="I am practicing a synthetic interview.")
            await asyncio.wait_for(handle, timeout=5)
            assert handle.exception() is None
            replies = [
                item
                for item in session.history.items
                if isinstance(item, llm.ChatMessage) and item.role == "assistant"
            ]
            assert replies[-1].text_content == "What would you like to practice?"
        finally:
            await session.aclose()

    asyncio.run(scenario())
