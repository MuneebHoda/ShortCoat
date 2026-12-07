"""Authenticated-context startup failure cleanup with explicit synthetic HTTP settings."""

import asyncio
import json
import random
from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import httpx2
import pytest
from interview_fakes import FakeModel, FakeSpeech
from live_fixtures import make_instructions
from livekit.agents import AgentSession, JobContext
from livekit.agents.voice.events import SessionUsageUpdatedEvent, UserInputTranscribedEvent
from matchwise_agent import bound_runtime, room_controls
from matchwise_agent.config import AgentSettings
from matchwise_agent.controls import ControlError, InterviewRuntime, LifecycleSink
from matchwise_agent.interview import InterviewCoordinator
from matchwise_agent.report_pipeline import LiveReportStep
from matchwise_agent.runtime import AudioRuntimeError
from matchwise_agent.web_client import AgentWebClient
from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import (
    PRIVATE_HANDOFF_MAX_BYTES,
    ContextDispatch,
    ContextEnvelope,
    ContractError,
)
from pydantic import SecretStr
from state_fixtures import FakeClock
from test_audio_runtime import ENV
from test_controls import Lifecycle, Transport, make_runtime, ready, request
from test_interview import harness, reach
from test_production_runtime import PRODUCTION_ENV
from test_room_controls import context
from test_usage import sdk_usage


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_transcripts_suppress_silent_nudges_and_only_v2_plans(
    tmp_path: Path,
    version: str,
) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2" if version == "v2" else "v1")
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, "PROF-1" if version == "v2" else value.plan.open[0].id)
        callbacks: dict[str, Any] = {}
        removed: list[str] = []

        class Session:
            def on(self, name: str, callback: Any) -> None:
                assert name not in callbacks
                callbacks[name] = callback

            def off(self, name: str, callback: Any) -> None:
                assert callbacks.pop(name) is callback
                removed.append(name)

        session = cast(AgentSession[None], Session())
        runtime = cast(InterviewRuntime, SimpleNamespace(coordinator=coordinator))
        async with AsyncExitStack() as resources:
            resources.callback(bound_runtime._bind_student_transcripts(session, runtime))
            receive = callbacks["user_input_transcribed"]
            receive(UserInputTranscribedEvent(transcript="First segment.", is_final=True))
            if version == "v2":
                receive(UserInputTranscribedEvent(transcript="Old hypothesis.", is_final=False))
                receive(UserInputTranscribedEvent(transcript="Corrected segment.", is_final=False))
                stamp = coordinator.current_director_stamp
                assert stamp is not None
                assert stamp.captured_answer == "First segment. Corrected segment."
                assert coordinator.state.stage == "answering"
                assert not value.model.requests
            else:
                assert coordinator.current_director_stamp is None
                value.clock.advance(21)
                await coordinator.tick()
                assert coordinator.state.nudge_count == 0
        assert not callbacks
        assert removed == ["user_input_transcribed"]
        await coordinator.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("lost_context", [False, True])
def test_bound_start_failure_posts_trusted_end_and_never_replays_context(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lost_context: bool,
) -> None:
    async def scenario() -> None:
        envelope = context(tmp_path / "envelope", uuid4())
        instructions = make_instructions(tmp_path / "instructions")
        dispatch = ContextDispatch(interview_id=envelope.interview_id, ticket="a" * 43)
        calls: list[tuple[str, bytes]] = []
        built: list[bool] = []
        cleared: list[bool] = []

        def http(request: httpx2.Request) -> httpx2.Response:
            calls.append((request.url.path, request.content))
            if request.url.path == "/internal/interview-context":
                if lost_context:
                    raise httpx2.ReadError("SYNTHETIC_PRIVATE_PROVIDER_DETAIL")
                return httpx2.Response(200, content=envelope.model_dump_json(by_alias=True))
            return httpx2.Response(200, json={"schemaVersion": 1, "accepted": True})

        def build(
            settings: AgentSettings, resources: AsyncExitStack, *, provider_recovery: bool = False
        ) -> AgentSession[None]:
            assert provider_recovery
            built.append(True)
            resources.callback(cleared.append, True)
            raise RuntimeError("SYNTHETIC_PRIVATE_PROVIDER_DETAIL")

        monkeypatch.setattr(bound_runtime, "_build_audio_session", build)
        monkeypatch.setattr(bound_runtime, "configure_sdk_privacy", lambda: None)
        recordings: list[dict[str, bool]] = []
        ctx: Any = SimpleNamespace(
            job=SimpleNamespace(
                id=envelope.job_id,
                room=SimpleNamespace(name=envelope.room_name),
                metadata=dispatch.model_dump_json(by_alias=True),
            ),
            init_recording=recordings.append,
        )
        client = AgentWebClient(
            "https://synthetic.test",
            SecretStr("synthetic-service"),
            transport=httpx2.MockTransport(http),
        )
        with pytest.raises(AudioRuntimeError, match="bound_session_failed") as captured:
            await bound_runtime.run_bound_session(
                cast(JobContext, ctx), AgentSettings.from_environment(ENV), instructions, client
            )
        assert "SYNTHETIC_PRIVATE" not in str(captured.value)
        assert captured.value.__context__ is None
        assert recordings == [{"audio": False, "transcript": False, "logs": False, "traces": False}]
        assert len([path for path, _ in calls if path == "/internal/interview-context"]) == 1
        endings = [payload for path, payload in calls if path.endswith("/end")]
        assert len(endings) == 1
        assert (b"context_lost" if lost_context else b"technical_failure") in endings[0]
        assert built == ([] if lost_context else [True])
        assert cleared == built
        assert client._client.is_closed

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "failed_progress,cleanup_timeout,engine,hosted",
    [
        (False, False, None, False),
        (True, False, "v1", False),
        (False, True, None, False),
        (False, False, "v2", False),
        (False, False, "v1", True),
        (False, False, "v2", True),
    ],
)
def test_shutdown_waits_for_final_progress_and_end_before_closing_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failed_progress: bool,
    cleanup_timeout: bool,
    engine: str | None,
    hosted: bool,
) -> None:
    env = PRODUCTION_ENV if hosted else ENV
    settings = AgentSettings.from_environment(
        env if engine is None else env | {"CONVERSATION_ENGINE": engine}
    )

    async def scenario() -> None:
        h = make_runtime(tmp_path / "runtime")
        envelope = context(tmp_path / "envelope", h.runtime.interview_id)
        instructions = make_instructions(tmp_path / "instructions")
        dispatch = ContextDispatch(interview_id=envelope.interview_id, ticket="a" * 43)
        events: dict[str, Any] = {}
        observed: list[str] = []

        class Session:
            llm = object()
            tts = object()

            def on(self, name: str, callback: Any = None) -> Any:
                def register(handler: Any) -> Any:
                    events[name] = handler
                    return handler

                return register(callback) if callback is not None else register

            def off(self, name: str, callback: Any) -> None:
                assert events.pop(name) is callback

        class ShutdownAsyncio:
            def __getattr__(self, name: str) -> Any:
                return getattr(asyncio, name)

            def timeout(self, seconds: float) -> asyncio.Timeout:
                # Scale only the caller's cleanup deadline; lifecycle budgets are real.
                return asyncio.timeout(seconds / 100)

        def build(
            settings: AgentSettings, resources: AsyncExitStack, *, provider_recovery: bool = False
        ) -> AgentSession[None]:
            async def flush() -> None:
                observed.append("sdk_close")
                final = sdk_usage(130)
                final.model_usage[1] = final.model_usage[1].model_copy(
                    update={"audio_duration": 17.5}
                )
                events["session_usage_updated"](SessionUsageUpdatedEvent(usage=final))

            resources.push_async_callback(flush)
            return cast(AgentSession[None], Session())

        def runtime(*args: Any, **kwargs: Any) -> InterviewRuntime:
            lifecycle = cast(LifecycleSink, kwargs["lifecycle"])
            # #115: the development and production paths both pass the report step.
            assert isinstance(kwargs["report_consumer"], LiveReportStep)
            # #174: only the worker setting picks the engine; a missing one is v1.
            assert kwargs["conversation_version"] == (engine or "v1")

            class SlowFinalProgress:
                async def progress(self, event: Any, elapsed: float) -> None:
                    if event == "progress":
                        observed.append("final_progress")
                        await asyncio.sleep(0.8 if cleanup_timeout else 0.4)
                        if failed_progress:
                            raise RuntimeError("SYNTHETIC_PRIVATE_FAILURE")
                    await lifecycle.progress(event, elapsed)

                async def end(self, reason: Any, error_code: str | None) -> None:
                    assert not client._client.is_closed
                    observed.append("end")
                    await lifecycle.end(reason, error_code)

                async def aclose(self) -> None:
                    await lifecycle.aclose()

            h.runtime.lifecycle = SlowFinalProgress()
            return h.runtime

        async def start(*args: Any) -> None:
            events["session_usage_updated"](SessionUsageUpdatedEvent(usage=sdk_usage()))
            await ready(h)
            h.clock.advance(300.001)
            await h.runtime.control(
                "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
            )
            events["close"](SimpleNamespace())

        async def noop(**kwargs: Any) -> None:
            pass

        def http(message: httpx2.Request) -> httpx2.Response:
            if message.url.path == "/internal/interview-context":
                return httpx2.Response(200, content=envelope.model_dump_json(by_alias=True))
            if message.url.path.endswith("/end"):
                observed.append("end_accepted")
            if message.url.path.endswith("/usage"):
                from matchwise_core.interview_contracts import UsageRequest

                value = UsageRequest.from_json(message.content)
                assert value.stt_seconds == 17.5 and value.tts_seconds == 3.25
                assert value.setup_tokens is None and value.report_tokens is None
                assert value.live_tokens is not None and value.live_tokens.input_tokens == 80
                assert value.live_provider == "anthropic"
                assert value.live_model == "claude-haiku-5-5"
                assert b"SYNTHETIC_PRIVATE_PROVIDER_CONTENT" not in message.content
                assert not client._client.is_closed
                observed.append("usage")
            return httpx2.Response(200, json={"schemaVersion": 1, "accepted": True})

        monkeypatch.setattr(bound_runtime, "asyncio", ShutdownAsyncio())
        monkeypatch.setattr(bound_runtime, "_build_audio_session", build)
        monkeypatch.setattr(bound_runtime, "configure_sdk_privacy", lambda: None)
        monkeypatch.setattr(bound_runtime, "create_bound_runtime", runtime)
        monkeypatch.setattr(bound_runtime, "start_bound_session", start)
        monkeypatch.setattr(bound_runtime, "_bind_adaptive_failure", lambda *args: None)
        ctx: Any = SimpleNamespace(
            job=SimpleNamespace(
                id=envelope.job_id,
                room=SimpleNamespace(name=envelope.room_name),
                metadata=dispatch.model_dump_json(by_alias=True),
            ),
            room=SimpleNamespace(
                name=envelope.room_name,
                local_participant=SimpleNamespace(identity=envelope.agent_identity),
            ),
            init_recording=lambda value: None,
            connect=noop,
            wait_for_participant=noop,
            add_shutdown_callback=lambda callback: None,
        )
        client = AgentWebClient(
            "https://synthetic.test",
            SecretStr("synthetic-service"),
            transport=httpx2.MockTransport(http),
        )
        close_client = client.aclose

        async def close() -> None:
            if not client._client.is_closed:
                observed.append("client_close")
            await close_client()

        monkeypatch.setattr(client, "aclose", close)
        if cleanup_timeout:
            with pytest.raises(AudioRuntimeError, match="cleanup_failed"):
                await bound_runtime.run_bound_session(
                    cast(JobContext, ctx), settings, instructions, client
                )
        else:
            await bound_runtime.run_bound_session(
                cast(JobContext, ctx), settings, instructions, client
            )
        # The harness runtime is v1; the indicator reports the engine actually built.
        output = capsys.readouterr().out.splitlines()
        assert '{"conversationEngine": "v1", "event": "engine"}' in output
        assert [json.loads(line) for line in output if "reply_stage_timing" in line] == [
            {
                "event": "reply_stage_timing",
                "measured_turns": 0,
                "stage_turns": 0,
                "median_speech_end_to_commit_seconds": None,
                "median_commit_to_reply_ready_seconds": None,
                "median_reply_ready_to_audio_seconds": None,
            }
        ]
        assert observed == [
            "final_progress",
            "end",
            "end_accepted",
            "sdk_close",
            "usage",
            "client_close",
        ]
        assert client._client.is_closed and h.runtime.coordinator.closed

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["raises", "cancelled", "caller_cancel"])
def test_bound_cleanup_reaches_providers_and_client_after_runtime_close_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    async def scenario() -> None:
        envelope = context(tmp_path / "envelope", uuid4())
        instructions = make_instructions(tmp_path / "instructions")
        dispatch = ContextDispatch(interview_id=envelope.interview_id, ticket="a" * 43)
        entered, release = asyncio.Event(), asyncio.Event()
        events: dict[str, Any] = {}
        closed: list[str] = []
        fatal_events: list[bool] = []

        class Session:
            llm = object()
            tts = object()

            def on(self, name: str, callback: Any = None) -> Any:
                def register(handler: Any) -> Any:
                    events[name] = handler
                    return handler

                return register(callback) if callback is not None else register

            def off(self, name: str, callback: Any) -> None:
                assert events.pop(name) is callback

        class Runtime:
            student_identity = envelope.student_identity

            async def provider_failure(self) -> None:
                fatal_events.append(True)

            async def aclose(self) -> None:
                entered.set()
                if failure == "caller_cancel":
                    await release.wait()
                    return
                if failure == "cancelled":
                    raise asyncio.CancelledError("SYNTHETIC_PRIVATE_CLOSE_ERROR")
                raise RuntimeError("SYNTHETIC_PRIVATE_CLOSE_ERROR")

        def build(
            settings: AgentSettings, resources: AsyncExitStack, *, provider_recovery: bool = False
        ) -> AgentSession[None]:
            assert provider_recovery
            resources.callback(closed.append, "providers")
            return cast(AgentSession[None], Session())

        async def start(*args: Any) -> None:
            for source, recoverable in (
                (object(), True),
                (Session.llm, False),
                (Session.tts, False),
            ):
                events["error"](
                    SimpleNamespace(source=source, error=SimpleNamespace(recoverable=recoverable))
                )
            await asyncio.sleep(0)
            assert not fatal_events
            events["error"](
                SimpleNamespace(source=object(), error=SimpleNamespace(recoverable=False))
            )
            await asyncio.sleep(0)
            assert fatal_events == [True]
            events["close"](SimpleNamespace())

        async def connect(**kwargs: Any) -> None:
            pass

        async def participant(**kwargs: Any) -> None:
            pass

        def http(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, content=envelope.model_dump_json(by_alias=True))

        monkeypatch.setattr(bound_runtime, "_build_audio_session", build)
        monkeypatch.setattr(bound_runtime, "configure_sdk_privacy", lambda: None)
        monkeypatch.setattr(
            bound_runtime, "create_bound_runtime", lambda *args, **kwargs: Runtime()
        )
        monkeypatch.setattr(bound_runtime, "start_bound_session", start)
        monkeypatch.setattr(bound_runtime, "_bind_adaptive_failure", lambda *args: None)
        ctx: Any = SimpleNamespace(
            job=SimpleNamespace(
                id=envelope.job_id,
                room=SimpleNamespace(name=envelope.room_name),
                metadata=dispatch.model_dump_json(by_alias=True),
            ),
            room=SimpleNamespace(
                name=envelope.room_name,
                local_participant=SimpleNamespace(identity=envelope.agent_identity),
            ),
            init_recording=lambda value: None,
            connect=connect,
            wait_for_participant=participant,
            add_shutdown_callback=lambda callback: None,
        )
        client = AgentWebClient(
            "https://synthetic.test",
            SecretStr("synthetic-service"),
            transport=httpx2.MockTransport(http),
        )
        pending = asyncio.create_task(
            bound_runtime.run_bound_session(
                cast(JobContext, ctx), AgentSettings.from_environment(ENV), instructions, client
            )
        )
        await entered.wait()
        if failure == "caller_cancel":
            for _ in range(3):
                pending.cancel()
                await asyncio.sleep(0)
                assert not pending.done()
            release.set()
            with pytest.raises(asyncio.CancelledError) as cancelled:
                await pending
            assert "SYNTHETIC_PRIVATE" not in str(cancelled.value)
        else:
            with pytest.raises(AudioRuntimeError, match="cleanup_failed") as error:
                await pending
            assert "SYNTHETIC_PRIVATE" not in str(error.value)
        assert closed == ["providers"] and client._client.is_closed

    asyncio.run(scenario())


def _engine_runtime(
    monkeypatch: pytest.MonkeyPatch,
    envelope: ContextEnvelope,
    instructions: InstructionSets,
    model: FakeModel,
    borrowed: list[str],
    **kwargs: Any,
) -> InterviewRuntime:
    def borrow(
        session: object, bundle: InstructionSets, selection: Any, **values: Any
    ) -> InterviewCoordinator:
        borrowed.append(values["conversation_version"])
        return InterviewCoordinator(bundle, selection, model=model, speech=FakeSpeech(), **values)

    class BoundTransport(Transport):
        def __init__(self, *args: object) -> None:
            super().__init__()

        def bind(self, runtime: object) -> None:
            pass

    monkeypatch.setattr(room_controls, "coordinator_from_session", borrow)
    monkeypatch.setattr(room_controls, "LiveKitControlTransport", BoundTransport)
    return room_controls.create_bound_runtime(
        envelope,
        instructions,
        room=cast(Any, object()),
        session=cast(Any, object()),
        clock=FakeClock(),
        rng=random.Random(7),
        lifecycle=Lifecycle(),
        **kwargs,
    )


@pytest.mark.parametrize("version", [None, "v1", "v2"])
def test_engine_selection_builds_one_coordinator_and_keeps_it_across_reconnect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str | None
) -> None:
    async def scenario() -> None:
        instructions = make_instructions(tmp_path / "instructions")
        envelope = context(tmp_path / "envelope", uuid4())
        model, borrowed = FakeModel(), list[str]()
        runtime = _engine_runtime(
            monkeypatch,
            envelope,
            instructions,
            model,
            borrowed,
            **({} if version is None else {"conversation_version": version}),
        )
        expected = version or "v1"
        assert borrowed == [expected]
        state = runtime.coordinator.state
        assert state.conversation_version == expected
        if expected == "v1":
            assert state.shortlist_domains == () and runtime.coordinator._shortlists is None
        else:
            domains = dict(state.shortlist_domains)
            assert tuple(domains) == ("PROF", "TEAM", "SELF")
            # No prior-interview history in v2 (2026-11-23): repeats are acceptable.
            assert len(domains["PROF"]) >= 2
        assert not model.requests
        before = runtime.coordinator.state.shortlist_domains
        await runtime.coordinator.prepare()
        await runtime.respond()
        await runtime.participant_disconnected(runtime.student_identity)
        await runtime.participant_connected(runtime.student_identity)
        assert runtime.coordinator.state.conversation_version == expected
        assert runtime.coordinator.state.shortlist_domains == before
        assert borrowed == [expected]
        await runtime.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("version", ["v2", "v3"])
def test_invalid_v2_prerequisites_start_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    # The synthetic bank lacks enough REAS/LEAD items for 30-minute v2 shortlists.
    instructions = make_instructions(tmp_path / "instructions")
    envelope = context(tmp_path / "envelope", uuid4()).model_copy(update={"target_minutes": 30})
    model, borrowed = FakeModel(), list[str]()
    with pytest.raises(ControlError, match="invalid_message") as caught:
        _engine_runtime(
            monkeypatch, envelope, instructions, model, borrowed, conversation_version=version
        )
    assert borrowed == [] and not model.requests
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    traceback = caught.value.__traceback__
    while traceback is not None:
        if traceback.tb_frame.f_code.co_name == "create_bound_runtime":
            assert traceback.tb_frame.f_locals["shortlists"] is None
        traceback = traceback.tb_next


def test_untrusted_metadata_cannot_carry_an_engine(tmp_path: Path) -> None:
    envelope = context(tmp_path, uuid4())
    for name in ("conversationVersion", "conversationEngine"):
        raw = json.loads(envelope.model_dump_json(by_alias=True)) | {name: "v2"}
        with pytest.raises(ContractError):
            ContextEnvelope.from_json(json.dumps(raw), max_bytes=PRIVATE_HANDOFF_MAX_BYTES)
        dispatch = json.loads(
            ContextDispatch(interview_id=envelope.interview_id, ticket="a" * 43).model_dump_json(
                by_alias=True
            )
        ) | {name: "v2"}
        with pytest.raises(ContractError):
            ContextDispatch.from_json(json.dumps(dispatch))
