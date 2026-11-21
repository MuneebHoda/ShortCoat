"""Authenticated-context startup failure cleanup with explicit synthetic HTTP settings."""

import asyncio
from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import httpx2
import pytest
from live_fixtures import make_instructions
from livekit.agents import AgentSession, JobContext
from livekit.agents.voice.events import SessionUsageUpdatedEvent, UserInputTranscribedEvent
from matchwise_agent import bound_runtime
from matchwise_agent.config import AgentSettings
from matchwise_agent.controls import InterviewRuntime, LifecycleSink
from matchwise_agent.report_pipeline import LiveReportStep
from matchwise_agent.runtime import AudioRuntimeError
from matchwise_agent.web_client import AgentWebClient
from matchwise_core.interview_contracts import ContextDispatch
from pydantic import SecretStr
from test_audio_runtime import ENV
from test_controls import make_runtime, ready, request
from test_interview import harness, reach
from test_room_controls import context
from test_usage import sdk_usage


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_director_listener_is_v2_only_and_owned_cleanup_removes_it(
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
            resources.callback(bound_runtime._bind_director_input(session, runtime))
            if version == "v2":
                receive = callbacks["user_input_transcribed"]
                receive(UserInputTranscribedEvent(transcript="First segment.", is_final=True))
                receive(UserInputTranscribedEvent(transcript="Old hypothesis.", is_final=False))
                receive(UserInputTranscribedEvent(transcript="Corrected segment.", is_final=False))
                stamp = coordinator.current_director_stamp
                assert stamp is not None
                assert stamp.captured_answer == "First segment. Corrected segment."
                assert coordinator.state.stage == "answering"
                assert not value.model.requests
            else:
                assert not callbacks and coordinator.state.stage == "waiting"
        assert not callbacks
        assert removed == (["user_input_transcribed"] if version == "v2" else [])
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
    "failed_progress,cleanup_timeout", [(False, False), (True, False), (False, True)]
)
def test_shutdown_waits_for_final_progress_and_end_before_closing_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failed_progress: bool,
    cleanup_timeout: bool,
) -> None:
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

            def on(self, name: str) -> Any:
                def register(callback: Any) -> Any:
                    events[name] = callback
                    return callback

                return register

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
                    cast(JobContext, ctx), AgentSettings.from_environment(ENV), instructions, client
                )
        else:
            await bound_runtime.run_bound_session(
                cast(JobContext, ctx), AgentSettings.from_environment(ENV), instructions, client
            )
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

            def on(self, name: str) -> Any:
                def register(callback: Any) -> Any:
                    events[name] = callback
                    return callback

                return register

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
