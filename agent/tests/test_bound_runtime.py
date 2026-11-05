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
from matchwise_agent import bound_runtime
from matchwise_agent.config import AgentSettings
from matchwise_agent.runtime import AudioRuntimeError
from matchwise_agent.web_client import AgentWebClient
from matchwise_core.interview_contracts import ContextDispatch
from pydantic import SecretStr
from test_audio_runtime import ENV
from test_room_controls import context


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
            pending.cancel()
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
