"""Private originals and configured worker composition use only synthetic content."""

import asyncio
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import httpx2
import pytest
from interview_fakes import ConstantRandom, FakeModel, FakeSpeech
from live_fixtures import make_instructions
from livekit.agents import JobContext
from matchwise_agent import main, room_controls
from matchwise_agent.config import AgentSettings
from matchwise_agent.controls import ControlError
from matchwise_agent.room_controls import coordinator_from_context
from matchwise_agent.runtime import AudioRuntimeError
from matchwise_agent.web_client import AgentWebClient, WebClientError
from matchwise_core.interview_contracts import (
    CONTEXT_MAX_BYTES,
    ContextDispatch,
    ContextEnvelope,
    ContextRequest,
    EvaluatorInputs,
)
from matchwise_core.selection import NaturalItem
from pydantic import SecretStr
from state_fixtures import FakeClock
from test_audio_runtime import ENV
from test_controls import Consumer, Lifecycle, make_runtime, ready, request
from test_room_controls import context

PRIVATE = "SYNTHETIC_EVALUATOR_ORIGINAL_ONLY"


@pytest.mark.parametrize("consumer_enabled", [False, True])
def test_originals_never_enter_live_prompts_and_move_only_to_terminal_lease(
    tmp_path: Path,
    consumer_enabled: bool,
) -> None:
    async def scenario() -> None:
        consumer = Consumer() if consumer_enabled else None
        originals = EvaluatorInputs(cv_text=PRIVATE, personal_statement_text=PRIVATE)
        h = make_runtime(tmp_path, consumer, evaluator_inputs=originals)
        await ready(h)
        assert h.runtime.coordinator._context is not None
        assert PRIVATE not in repr(asdict(h.runtime.coordinator._context))
        assert all(PRIVATE not in repr(asdict(prompt)) for prompt in h.model.requests)
        await h.runtime.control(
            "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
        )
        assert h.runtime._evaluator_inputs is None
        if consumer is None:
            assert h.runtime.lease is not None and h.runtime.lease.snapshot is None
        else:
            await consumer.entered.wait()
            assert consumer.lease is not None and consumer.lease.snapshot is not None
            snapshot = consumer.lease.snapshot
            assert snapshot.evaluator_inputs is originals
            assert PRIVATE not in repr(asdict(snapshot.context))
            assert PRIVATE not in repr(snapshot.history)
            assert PRIVATE not in repr(snapshot)
            del snapshot
            consumer.lease.begin_delivery()
            h.clock.advance(180)
            await h.runtime.poll_once()
            assert consumer.lease.closed and consumer.lease.snapshot is None
        await h.runtime.aclose()
        assert h.runtime._evaluator_inputs is None and h.runtime.closed

    asyncio.run(scenario())


def test_client_accepts_bounded_originals_without_expanding_live_context(tmp_path: Path) -> None:
    async def scenario() -> None:
        original = PRIVATE + "a" * CONTEXT_MAX_BYTES
        envelope = context(tmp_path, uuid4()).model_copy(
            update={"evaluator_inputs": EvaluatorInputs(cv_text=original)}
        )
        assert len(envelope.model_dump_json().encode()) > CONTEXT_MAX_BYTES

        def http(message: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, content=envelope.model_dump_json(by_alias=True))

        client = AgentWebClient(
            "https://synthetic.test",
            SecretStr("synthetic-service"),
            transport=httpx2.MockTransport(http),
        )
        result = await client.consume(
            ContextRequest(
                schema_version=2,
                interview_id=envelope.interview_id,
                ticket="a" * 43,
                job_id=envelope.job_id,
                instruction_version=envelope.instruction_version,
            )
        )
        assert result.evaluator_inputs is not None
        assert result.evaluator_inputs.cv_text == original
        assert PRIVATE not in result.context.model_dump_json()
        await client.aclose()

    asyncio.run(scenario())


def test_repeated_cancellation_joins_one_lost_context_notification(tmp_path: Path) -> None:
    async def scenario() -> None:
        envelope = context(tmp_path, uuid4())
        received, notifying, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        paths: list[str] = []

        async def http(message: httpx2.Request) -> httpx2.Response:
            paths.append(message.url.path)
            if message.url.path == "/internal/interview-context":
                received.set()
                await asyncio.Future[None]()
            notifying.set()
            await release.wait()
            return httpx2.Response(200, json={"schemaVersion": 1, "accepted": True})

        client = AgentWebClient(
            "https://synthetic.test",
            SecretStr("synthetic-service"),
            transport=httpx2.MockTransport(http),
        )
        pending = asyncio.create_task(
            client.consume(
                ContextRequest(
                    schema_version=2,
                    interview_id=envelope.interview_id,
                    ticket="a" * 43,
                    job_id=envelope.job_id,
                    instruction_version=envelope.instruction_version,
                )
            )
        )
        await received.wait()
        pending.cancel()
        await notifying.wait()
        for _ in range(3):
            pending.cancel()
            await asyncio.sleep(0)
            assert not pending.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert paths == [
            "/internal/interview-context",
            f"/internal/interviews/{envelope.interview_id}/end",
        ]
        await client.aclose()
        assert client._client.is_closed

    asyncio.run(scenario())


def test_failed_private_handoff_releases_owned_response_and_model_frames(tmp_path: Path) -> None:
    async def scenario() -> None:
        envelope = context(tmp_path, uuid4()).model_copy(
            update={"evaluator_inputs": EvaluatorInputs(cv_text=PRIVATE), "job_id": "wrong-job"}
        )

        def http(message: httpx2.Request) -> httpx2.Response:
            if message.url.path == "/internal/interview-context":
                return httpx2.Response(200, content=envelope.model_dump_json(by_alias=True))
            return httpx2.Response(200, json={"schemaVersion": 1, "accepted": True})

        client = AgentWebClient(
            "https://synthetic.test",
            SecretStr("synthetic-service"),
            transport=httpx2.MockTransport(http),
        )
        with pytest.raises(WebClientError, match="context_lost") as caught:
            await client.consume(
                ContextRequest(
                    schema_version=2,
                    interview_id=envelope.interview_id,
                    ticket="a" * 43,
                    job_id="actual-job",
                    instruction_version=envelope.instruction_version,
                )
            )
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        traceback = caught.value.__traceback__
        while traceback is not None:
            frame = traceback.tb_frame
            if frame.f_code.co_filename.endswith("matchwise_agent/web_client.py"):
                if frame.f_code.co_name == "consume":
                    assert frame.f_locals["raw"] == b"" and frame.f_locals["result"] is None
                if frame.f_code.co_name == "_post":
                    assert not frame.f_locals["result"] and frame.f_locals["response"] is None
                assert PRIVATE not in repr(frame.f_locals)
            traceback = traceback.tb_next
        await client.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("field", ["WEB_API_BASE_URL", "AGENT_SHARED_SECRET"])
def test_partial_bound_worker_configuration_fails_before_registration(field: str) -> None:
    value = "https://synthetic.test" if field == "WEB_API_BASE_URL" else "synthetic-service"
    settings = AgentSettings.from_environment(ENV | {field: value})
    with pytest.raises(AudioRuntimeError, match="invalid_configuration"):
        main.create_server(settings)


def test_ticket_job_without_service_configuration_never_runs_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Authenticated context cannot fall back to the development probe")

    monkeypatch.setattr(main, "run_development_session", forbidden)
    dispatch = ContextDispatch(interview_id=uuid4(), ticket="a" * 43)
    job = cast(
        JobContext, SimpleNamespace(job=SimpleNamespace(metadata=dispatch.model_dump_json()))
    )
    with pytest.raises(AudioRuntimeError, match="invalid_dispatch"):
        asyncio.run(main._entrypoint(job, settings=AgentSettings.from_environment(ENV)))


@pytest.mark.parametrize("fails", [False, True])
def test_configured_default_worker_uses_actual_service_client_and_bound_entrypoint(
    fails: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    envelope = context(tmp_path / "context", uuid4())
    instructions = make_instructions(tmp_path / "instructions")
    settings = AgentSettings.from_environment(
        ENV
        | {"WEB_API_BASE_URL": "https://synthetic.test", "AGENT_SHARED_SECRET": "synthetic-service"}
    )
    clients: list[AgentWebClient] = []
    received: list[ContextEnvelope] = []

    def client(base: str, secret: SecretStr) -> AgentWebClient:
        def http(message: httpx2.Request) -> httpx2.Response:
            assert message.headers["authorization"] == "Bearer synthetic-service"
            return httpx2.Response(200, content=envelope.model_dump_json(by_alias=True))

        result = AgentWebClient(base, secret, transport=httpx2.MockTransport(http))
        clients.append(result)
        return result

    async def run(ctx: JobContext, config: AgentSettings, pack: Any, web: AgentWebClient) -> None:
        assert config is settings and pack is instructions
        if fails:
            raise AudioRuntimeError("bound_session_failed")
        received.append(
            await web.consume(
                ContextRequest(
                    schema_version=2,
                    interview_id=envelope.interview_id,
                    ticket="a" * 43,
                    job_id=envelope.job_id,
                    instruction_version=envelope.instruction_version,
                )
            )
        )

    monkeypatch.setattr(main, "AgentWebClient", client)
    monkeypatch.setattr(main, "load_instruction_sets", lambda *args, **kwargs: instructions)
    monkeypatch.setattr(main, "run_bound_session", run)
    monkeypatch.setattr(main, "configure_sdk_privacy", lambda: None)
    shutdowns: list[str] = []

    def shutdown(reason: str) -> None:
        assert received == [envelope] and clients[0]._client.is_closed
        shutdowns.append(reason)

    job = cast(JobContext, SimpleNamespace(shutdown=shutdown))
    if fails:
        with pytest.raises(AudioRuntimeError):
            asyncio.run(main._entrypoint(job, settings=settings))
        assert clients[0]._client.is_closed and not shutdowns
    else:
        asyncio.run(main._entrypoint(job, settings=settings))
        assert shutdowns == ["interview finished"]
    server = main.create_server(settings)
    assert server._request_fnc is not None


def test_reviewed_red_flag_wording_preserves_the_validated_type_without_regeneration(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        instructions = make_instructions(tmp_path / "instructions")
        red_flag_id = instructions.core.cv_question_templates.red_flag_protocol.types[0].id
        wording = "Synthetic reviewed neutral transition question."
        envelope = context(tmp_path / "envelope", uuid4()).model_copy(
            update={"red_flag_id": red_flag_id, "red_flag_wording": wording}
        )
        coordinator = coordinator_from_context(
            envelope,
            instructions,
            clock=FakeClock(),
            rng=ConstantRandom(),
            model=FakeModel(),
            speech=FakeSpeech(),
        )
        item = coordinator._items[red_flag_id]
        assert isinstance(item, NaturalItem)
        assert item.intent == item.suggested_wording == wording
        assert coordinator.state.red_flag_id == red_flag_id
        await coordinator.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("stage", ["constructor", "bind"])
def test_failed_runtime_binding_drops_originals_from_partial_runtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
) -> None:
    instructions = make_instructions(tmp_path / "instructions")
    envelope = context(tmp_path / "envelope", uuid4()).model_copy(
        update={"evaluator_inputs": EvaluatorInputs(cv_text=PRIVATE)}
    )
    coordinator = coordinator_from_context(
        envelope,
        instructions,
        clock=FakeClock(),
        rng=ConstantRandom(),
        model=FakeModel(),
        speech=FakeSpeech(),
    )

    class FailingTransport:
        def __init__(self, *args: Any) -> None:
            assert args[2].evaluator_inputs is None
            if stage == "constructor":
                raise RuntimeError(PRIVATE)

        def bind(self, runtime: Any) -> None:
            assert runtime._evaluator_inputs is not None
            raise ControlError("invalid_message")

    monkeypatch.setattr(
        room_controls, "coordinator_from_session", lambda *args, **kwargs: coordinator
    )
    monkeypatch.setattr(room_controls, "LiveKitControlTransport", FailingTransport)
    with pytest.raises(ControlError) as caught:
        room_controls.create_bound_runtime(
            envelope,
            instructions,
            room=cast(Any, object()),
            session=cast(Any, object()),
            clock=FakeClock(),
            rng=ConstantRandom(),
            lifecycle=Lifecycle(),
        )
    assert coordinator._closed and coordinator._context is None and not coordinator._items
    assert PRIVATE not in str(caught.value)
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    traceback = caught.value.__traceback__
    while traceback is not None:
        frame = traceback.tb_frame
        if frame.f_code.co_name == "create_bound_runtime":
            assert "context" not in frame.f_locals
            partial = frame.f_locals["runtime"]
            assert partial is None or partial._evaluator_inputs is None
        traceback = traceback.tb_next
    asyncio.run(coordinator.aclose())
