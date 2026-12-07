"""Real default composition and PostgreSQL journey; only vendor transports are fake."""

import asyncio
import builtins
import io
import json
import logging
import os
import stat
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx2
import pytest
from cv_document_fixtures import make_docx, make_pdf
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from live_fixtures import make_instructions
from livekit import api
from livekit.protocol import agent, agent_dispatch
from matchwise_agent.web_client import AgentWebClient, BoundLifecycleClient, WebClientError
from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import ContextRequest, StartResponse
from matchwise_core.llm import AnthropicProvider, Gateway, ModelConfig, ModelSpec
from matchwise_core.llm.setup import SetupPlanner
from matchwise_web.allowance.service import AllowanceService
from matchwise_web.allowance.store import AllowanceStore
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.cookies import SESSION_COOKIE
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.cv.service import CvService, OwnedSetup
from matchwise_web.cv.store import SetupStore
from matchwise_web.db.auth_schema import auth_sessions
from matchwise_web.db.schema import interviews, metadata
from matchwise_web.interview.service import InterviewService
from matchwise_web.main import create_app
from privacy_fakes import accepted_privacy
from pydantic import SecretStr
from setup_gateway_fixtures import SOURCE, SOURCE_CANARY, wire_data
from sqlalchemy import Connection, Engine, RowMapping, event, select, update
from starlette.types import Message
from start_fakes import start_request
from test_web_development_audio import FakeLiveKitClient

pytest_plugins = ["postgres_fixtures"]

ORIGIN = "https://shortcoat.test"
EMAIL = "student@example.invalid"
ENV = {
    "MOCK_MODE": "true",
    "SESSION_SECRET": "synthetic-session-secret",
    "EMAIL_HASH_SECRET": "synthetic-email-hash-secret",
    "PILOT_CODE_SECRET": "synthetic-pilot-secret",
    "PILOT_ALLOWED_EMAILS": EMAIL + ",other@example.invalid",
    "AGENT_SHARED_SECRET": "synthetic-agent-service-secret",
    "LIVEKIT_URL": "wss://synthetic.livekit.invalid",
    "LIVEKIT_API_KEY": "synthetic-livekit-key",
    "LIVEKIT_API_SECRET": "synthetic-livekit-service-secret-for-tests",
}
CONFIGURATION = {
    "specialty": "internal-medicine",
    "targetMinutes": 15,
    "styles": ["traditional"],
    "applicantType": "us_md",
    "programType": "community",
}


@dataclass
class Clock:
    wall: datetime = datetime(2026, 11, 5, tzinfo=UTC)
    elapsed: float = 0.0

    def now(self) -> float:
        return self.elapsed


class Rooms(FakeLiveKitClient):
    async def create_dispatch(
        self, request: api.CreateAgentDispatchRequest, /
    ) -> api.AgentDispatch:
        self.dispatches.append(request)
        self._call("create_dispatch")
        return api.AgentDispatch(id=f"dispatch-{request.room}")

    async def get_dispatch(self, dispatch_id: str, room_name: str) -> api.AgentDispatch:
        assert any(value.room == room_name for value in self.dispatches)
        identifier = room_name.removeprefix("mw-")
        return api.AgentDispatch(
            id=dispatch_id,
            room=room_name,
            agent_name="matchwise-interviewer",
            state=agent_dispatch.AgentDispatchState(
                jobs=[
                    # Hosted lookups put the room name only on the dispatch.
                    agent.Job(
                        id=f"job-{identifier}",
                        dispatch_id=dispatch_id,
                        agent_name="matchwise-interviewer",
                        state=agent.JobState(participant_identity=f"agent-{identifier}"),
                    )
                ]
            ),
        )


class PlannerWire:
    def __init__(self, instructions: InstructionSets) -> None:
        self.instructions = instructions
        self.calls = 0
        self.independent_questions = False
        self.thin = False

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.calls += 1
        body = json.loads(request.content)
        assert body["model"] == "claude-haiku-5-5"
        value = wire_data()
        if self.independent_questions:
            value["cvProfile"]["talkingPoints"][1]["whyAt"] = (
                "/cvProfile/experiences/1/highlights/0"
            )
        if self.thin:
            value["outcome"] = "insufficientEvidence"
            value["cvProfile"]["talkingPoints"] = value["cvProfile"]["talkingPoints"][:2]
            value["cvQuestions"] = value["cvQuestions"][:1]
        return httpx2.Response(
            200,
            json={
                "id": "msg_synthetic",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [{"type": "text", "text": json.dumps(value)}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 20},
            },
        )


@dataclass(repr=False)
class Harness:
    client: TestClient
    app: FastAPI
    engine: Engine
    clock: Clock
    rooms: Rooms
    cv: CvService
    wire: PlannerWire

    @property
    def service(self) -> InterviewService:
        result = self.app.state.interview_service
        assert isinstance(result, InterviewService)
        return result

    def login(self, email: str = EMAIL) -> str:
        code = derive_code(email, SecretStr(ENV["PILOT_CODE_SECRET"]), 1)
        result = self.client.post(
            "/api/auth/code", headers={"Origin": ORIGIN}, json={"email": email, "code": code}
        )
        assert result.status_code == 200
        cookie = self.client.cookies.get(SESSION_COOKIE)
        assert isinstance(cookie, str)
        return cookie

    def promote(self) -> None:
        settings = WebSettings.from_environment({**ENV, "ADMIN_EMAILS": EMAIL})
        self.app.state.auth_service.policy = AuthPolicy(lambda: settings)

    def upload(self, mode: str = "pasted") -> UUID:
        if mode in {"pasted", "neither"}:
            body: dict[str, Any] = {"configuration": CONFIGURATION}
            if mode == "pasted":
                body["personalStatementText"] = SOURCE
            result = self.client.post("/api/cv/parse", headers={"Origin": ORIGIN}, json=body)
        else:
            files: dict[str, Any] = {
                "configuration": (None, json.dumps(CONFIGURATION), "application/json")
            }
            if mode in {"cv", "both"}:
                files["cv"] = ("synthetic.pdf", make_pdf(SOURCE), "application/pdf")
            if mode in {"statement", "both"}:
                files["personalStatement"] = (
                    "synthetic.docx",
                    make_docx(SOURCE),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            result = self.client.post("/api/cv/parse", headers={"Origin": ORIGIN}, files=files)
        assert result.status_code == 200, result.json().get("code")
        assert SOURCE_CANARY not in result.text
        return UUID(result.json()["setupId"])

    def start(self, setup_id: UUID | None) -> StartResponse:
        body = start_request().model_dump(mode="json", by_alias=True)
        body.update(CONFIGURATION)
        body["setupId"] = str(setup_id) if setup_id is not None else None
        result = self.client.post("/api/interview/start", headers={"Origin": ORIGIN}, json=body)
        assert result.status_code == 200, result.json()
        assert SOURCE_CANARY not in result.text
        return StartResponse.from_json(result.content)

    def context_request(self, started: StartResponse) -> ContextRequest:
        dispatch = next(
            value for value in self.rooms.dispatches if value.room == f"mw-{started.interview_id}"
        )
        values = json.loads(dispatch.metadata)
        assert set(values) == {"interviewId", "ticket"}
        return ContextRequest(
            schema_version=2,
            interview_id=started.interview_id,
            ticket=values["ticket"],
            job_id=f"job-{started.interview_id}",
            instruction_version=self.app.state.instructions.instruction_version,
        )

    def agent_client(self, *, lose_context: bool = False) -> AgentWebClient:
        async def transport(request: httpx2.Request) -> httpx2.Response:
            result = await asyncio.to_thread(
                self.client.post,
                request.url.path,
                content=request.content,
                headers=dict(request.headers),
            )
            if (
                lose_context
                and request.url.path == "/internal/interview-context"
                and result.status_code == 200
            ):
                raise httpx2.ReadError("Synthetic lost response")
            return httpx2.Response(
                result.status_code, content=result.content, headers=dict(result.headers)
            )

        return AgentWebClient(
            ORIGIN, SecretStr(ENV["AGENT_SHARED_SECRET"]), transport=httpx2.MockTransport(transport)
        )

    def row(self, identifier: UUID) -> RowMapping:
        with self.engine.connect() as connection:
            return (
                connection.execute(select(interviews).where(interviews.c.id == identifier))
                .mappings()
                .one()
            )

    def request(self, cookie: str) -> Request:
        return Request(
            {
                "type": "http",
                "method": "POST",
                "scheme": "https",
                "server": ("shortcoat.test", 443),
                "path": "/api/cv/parse",
                "query_string": b"",
                "headers": [
                    (b"host", b"shortcoat.test"),
                    (b"origin", ORIGIN.encode()),
                    (b"cookie", f"{SESSION_COOKIE}={cookie}".encode()),
                ],
                "app": self.app,
            }
        )


@pytest.fixture
def composed(postgres_engine: Engine, tmp_path: Path) -> Iterator[Harness]:
    clock, rooms = Clock(), Rooms()
    instructions = make_instructions(tmp_path)
    wire = PlannerWire(instructions)
    planner = SetupPlanner(
        Gateway(
            providers={
                "anthropic": AnthropicProvider(
                    api_key="synthetic-provider", transport=httpx2.MockTransport(wire)
                )
            },
            models=ModelConfig(
                ModelSpec("anthropic", "claude-haiku-5-5"),
                ModelSpec("anthropic", "claude-sonnet-5-5"),
            ),
        ),
        instructions,
    )
    cv = CvService(planner, store=SetupStore[OwnedSetup](clock.now))
    settings = WebSettings.from_environment(ENV)
    auth = AuthService(
        AuthPolicy(lambda: settings),
        AuthStore(postgres_engine, lambda: clock.wall),
        clock=lambda: clock.wall,
    )
    allowance = AllowanceService(AllowanceStore(postgres_engine, lambda: clock.wall))
    app = create_app(
        privacy_store_factory=accepted_privacy,
        environ=ENV,
        instruction_root=tmp_path / "pack",
        auth_service_factory=lambda settings: auth,
        allowance_service_factory=lambda settings: allowance,
        cv_service_factory=lambda settings: cv,
        interview_client_factory=lambda settings: rooms,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        harness = Harness(client, app, postgres_engine, clock, rooms, cv, wire)
        harness.service._tickets._clock = clock.now
        yield harness
    asyncio.run(planner.aclose())


@pytest.mark.parametrize("mode", ["neither", "pasted", "cv", "statement", "both"])
def test_default_composition_full_authenticated_journey(
    composed: Harness, mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    h = composed
    h.login()
    setup_id = h.upload(mode)
    started = h.start(setup_id)
    assert h.wire.calls == (0 if mode == "neither" else 1)
    assert not h.cv.store._entries and not h.cv.store._leases
    claims = api.TokenVerifier(ENV["LIVEKIT_API_KEY"], ENV["LIVEKIT_API_SECRET"]).verify(
        started.participant_token
    )
    assert claims.metadata == "" and claims.attributes == {}
    assert claims.video is not None and claims.video.can_publish_sources == ["microphone"]

    async def journey() -> None:
        client = h.agent_client()
        try:
            context = await client.consume(h.context_request(started))
            assert (
                context.application_items == ()
                if mode == "neither"
                else len(context.application_items) == 2
            )
            assert context.evaluator_inputs is not None
            if mode != "neither":
                assert SOURCE_CANARY in (context.evaluator_inputs.cv_text or "") + (
                    context.evaluator_inputs.personal_statement_text or ""
                )
            assert SOURCE_CANARY not in context.context.model_dump_json()
            assert context.context.personal_statement == ""
            assert (
                list(context.selection.random_item_ids)
                == h.row(started.interview_id)["drawn_item_ids"]
            )
            lifecycle = BoundLifecycleClient(client, context)
            await lifecycle.progress("started", 0)
            await lifecycle.progress("progress", 300)
            assert not h.row(started.interview_id)["counted"]
            await lifecycle.progress("progress", 301)
            assert h.row(started.interview_id)["counted"]
            await lifecycle.end("completed", None)
            await lifecycle.progress("progress", 999)
            assert h.row(started.interview_id)["status"] == "completed"
            with pytest.raises(WebClientError):
                await client.consume(h.context_request(started))
        finally:
            await client.aclose()

    asyncio.run(journey())
    assert h.row(started.interview_id)["counted"]
    assert h.service._tickets.clear() == ()
    assert SOURCE_CANARY not in caplog.text
    with h.engine.connect() as connection:
        assert all(
            SOURCE_CANARY not in repr(connection.execute(select(table)).all())
            for table in metadata.sorted_tables
        )


def test_new_login_cannot_inherit_private_setup(composed: Harness) -> None:
    h = composed
    h.login()
    setup_id = h.upload()
    h.login()
    body = start_request().model_dump(mode="json", by_alias=True)
    body.update(CONFIGURATION)
    body["setupId"] = str(setup_id)
    result = h.client.post("/api/interview/start", headers={"Origin": ORIGIN}, json=body)
    assert result.status_code != 200 and not h.rooms.dispatches
    with h.engine.connect() as connection:
        assert connection.execute(select(interviews)).all() == []


def test_lost_destructive_response_refunds_and_cannot_replay(composed: Harness) -> None:
    h = composed
    h.login()
    started = h.start(h.upload())

    async def scenario() -> None:
        client = h.agent_client(lose_context=True)
        try:
            with pytest.raises(WebClientError):
                await client.consume(h.context_request(started))
        finally:
            await client.aclose()

    asyncio.run(scenario())
    row = h.row(started.interview_id)
    assert row["status"] == "failed" and row["end_reason"] == "error" and not row["counted"]
    assert row["grant_id"] is None and h.service._tickets.clear() == ()
    assert h.client.get("/api/allowance").json()["canStart"]
    assert h.rooms.deleted_rooms == [f"mw-{started.interview_id}"]


@pytest.mark.parametrize("ending", ["logout", "expired", "revoked", "ticket_expired", "promoted"])
def test_private_ticket_cannot_outlive_login_or_ticket(composed: Harness, ending: str) -> None:
    h = composed
    h.login()
    started = h.start(h.upload())
    if ending == "logout":
        assert (
            h.client.post("/api/auth/logout", headers={"Origin": ORIGIN}, json={}).status_code
            == 200
        )
        assert not h.service._tickets._entries
    elif ending == "promoted":
        h.promote()
    elif ending == "ticket_expired":
        h.clock.elapsed = 600
    else:
        if ending == "expired":
            h.clock.wall += timedelta(seconds=1)
        with h.engine.begin() as connection:
            connection.execute(
                update(auth_sessions).values(
                    **{
                        "expires_at" if ending == "expired" else "revoked_at": h.clock.wall,
                    }
                )
            )

    async def scenario() -> None:
        client = h.agent_client()
        try:
            with pytest.raises(WebClientError):
                await client.consume(h.context_request(started))
        finally:
            await client.aclose()

    asyncio.run(scenario())
    assert not h.service._tickets._entries
    assert not h.row(started.interview_id)["counted"]


def test_removal_uses_final_live_projection_but_keeps_evaluator_originals(
    composed: Harness,
) -> None:
    h = composed
    cookie = h.login()
    setup_id = h.upload()
    request = h.request(cookie)

    async def remove() -> None:
        result = await h.cv.remove(request, setup_id, ("exp_0",))
        removed = result["removedFactIds"]
        assert isinstance(removed, list) and "exp_0" in removed

    assert h.client.portal is not None
    h.client.portal.call(remove)
    response = h.client.post(
        "/api/cv/review", headers={"Origin": ORIGIN}, json={"setupId": str(setup_id)}
    )
    assert response.status_code == 200
    assert response.json()["processingOutcome"] == "PARTIAL"
    assert "Synthetic service" not in response.text
    assert h.client.portal is not None

    async def check_originals() -> None:
        from matchwise_web.cv.auth import authenticate

        owned = h.cv.store.read(await authenticate(request), setup_id)
        assert not owned.live().cv_questions and not owned.live().inferred_context
        assert SOURCE_CANARY in (owned.documents.personal_statement_text or "")

    h.client.portal.call(check_originals)
    assert_start_denied(h, setup_id)


def test_failed_server_context_delivery_aborts_and_releases_capacity(composed: Harness) -> None:
    h = composed
    h.login()
    started = h.start(h.upload())
    context_request = h.context_request(started)
    body = context_request.model_dump_json(by_alias=True).encode()

    async def scenario() -> None:
        sent = False

        async def receive() -> Message:
            nonlocal sent
            if sent:
                return {"type": "http.disconnect"}
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.body":
                assert SOURCE_CANARY.encode() in message["body"]
                raise RuntimeError("Synthetic failed ASGI delivery")

        with pytest.raises(RuntimeError, match="response_delivery_failed"):
            await h.app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0"},
                    "http_version": "1.1",
                    "method": "POST",
                    "scheme": "https",
                    "path": "/internal/interview-context",
                    "raw_path": b"/internal/interview-context",
                    "query_string": b"",
                    "server": ("shortcoat.test", 443),
                    "client": ("127.0.0.1", 50000),
                    "headers": [
                        (b"host", b"shortcoat.test"),
                        (b"content-type", b"application/json"),
                        (b"authorization", f"Bearer {ENV['AGENT_SHARED_SECRET']}".encode()),
                    ],
                },
                receive,
                send,
            )

    assert h.client.portal is not None
    h.client.portal.call(scenario)
    assert h.row(started.interview_id)["status"] == "failed"
    assert not h.row(started.interview_id)["counted"]
    assert h.service._tickets.clear() == ()
    assert h.client.get("/api/allowance").json()["canStart"]


def test_composed_start_handoff_has_no_content_writes_or_logs(
    composed: Harness,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    h = composed
    h.login()
    setup_id = h.upload()
    caplog.set_level(logging.DEBUG)
    failures: list[bool] = []
    sql_calls: list[str] = []

    def reject(*args: Any, **kwargs: Any) -> Any:
        failures.append(True)
        raise AssertionError("Private handoff attempted filesystem persistence")

    original_open, original_os_open, original_write = builtins.open, os.open, os.write
    null_device = os.stat(os.devnull)

    def nonpersistent(descriptor: int) -> bool:
        details = os.fstat(descriptor)
        return stat.S_ISFIFO(details.st_mode) or (
            stat.S_ISCHR(details.st_mode)
            and (details.st_dev, details.st_ino) == (null_device.st_dev, null_device.st_ino)
        )

    def readonly(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if any(flag in mode for flag in "wax+") and not (type(file) is int and nonpersistent(file)):
            return reject()
        return original_open(file, mode, *args, **kwargs)

    def open_descriptor(file: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        writing = flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
        if writing and os.fspath(file) not in {os.devnull, os.fsencode(os.devnull)}:
            reject()
        descriptor = original_os_open(file, flags, *args, **kwargs)
        if writing and not nonpersistent(descriptor):
            os.close(descriptor)
            reject()
        return descriptor

    def write_descriptor(descriptor: int, data: Any) -> int:
        if not nonpersistent(descriptor):
            reject()
        return original_write(descriptor, data)

    def sql(
        _connection: Connection,
        _cursor: Any,
        statement: str,
        parameters: Any,
        _context: Any,
        _many: bool,
    ) -> None:
        sql_calls.append(statement.split(maxsplit=1)[0].upper())
        for marker in (
            SOURCE_CANARY,
            "Synthetic service",
            "Synthetic role transition",
            "Tell me about",
        ):
            assert marker not in repr(parameters)

    event.listen(h.engine, "before_cursor_execute", sql)
    try:
        with monkeypatch.context() as patches:
            patches.setattr(builtins, "open", readonly)
            patches.setattr(io, "open", readonly)
            patches.setattr(os, "open", open_descriptor)
            patches.setattr(os, "write", write_descriptor)
            for name in ("SpooledTemporaryFile", "NamedTemporaryFile", "TemporaryFile", "mkstemp"):
                patches.setattr(tempfile, name, reject)
            started = h.start(setup_id)

            async def scenario() -> None:
                client = h.agent_client()
                try:
                    context = await client.consume(h.context_request(started))
                    assert context.evaluator_inputs is not None
                    assert SOURCE_CANARY in (context.evaluator_inputs.personal_statement_text or "")
                    lifecycle = BoundLifecycleClient(client, context)
                    await lifecycle.progress("started", 0)
                    await lifecycle.end("user_ended", None)
                finally:
                    await client.aclose()

            asyncio.run(scenario())
            assert not failures
            with pytest.raises(AssertionError, match="filesystem persistence"):
                tempfile.mkstemp()
    finally:
        event.remove(h.engine, "before_cursor_execute", sql)
    assert failures == [True]
    assert "INSERT" in sql_calls and "UPDATE" in sql_calls
    assert SOURCE_CANARY not in caplog.text
    assert "Synthetic role transition" not in caplog.text
    assert ENV["AGENT_SHARED_SECRET"] not in caplog.text


def test_old_private_handoff_version_is_rejected_before_ticket_consumption(
    composed: Harness,
) -> None:
    h = composed
    h.login()
    started = h.start(h.upload())
    request = h.context_request(started)
    old = request.model_dump(mode="json", by_alias=True)
    old["schemaVersion"] = 1
    result = h.client.post(
        "/internal/interview-context",
        headers={"Authorization": f"Bearer {ENV['AGENT_SHARED_SECRET']}"},
        json=old,
    )
    assert result.status_code == 400
    assert h.service._tickets.valid(started.interview_id, request.ticket)
    assert h.row(started.interview_id)["status"] == "pending"

    async def scenario() -> None:
        client = h.agent_client()
        try:
            context = await client.consume(request)
            assert context.schema_version == 2
            await BoundLifecycleClient(client, context).end("error", "technical_failure")
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_failed_browser_start_response_aborts_created_room_and_reservation(
    composed: Harness,
) -> None:
    h = composed
    cookie = h.login()
    setup_id = h.upload()
    body = start_request().model_dump(mode="json", by_alias=True)
    body.update(CONFIGURATION)
    body["setupId"] = str(setup_id)
    encoded = json.dumps(body).encode()

    async def scenario() -> None:
        sent = False

        async def receive() -> Message:
            nonlocal sent
            if sent:
                return {"type": "http.disconnect"}
            sent = True
            return {"type": "http.request", "body": encoded, "more_body": False}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.body":
                assert b"participantToken" in message["body"]
                raise RuntimeError("Synthetic lost start response")

        with pytest.raises(RuntimeError, match="response_delivery_failed"):
            await h.app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0"},
                    "http_version": "1.1",
                    "method": "POST",
                    "scheme": "https",
                    "path": "/api/interview/start",
                    "raw_path": b"/api/interview/start",
                    "query_string": b"",
                    "server": ("shortcoat.test", 443),
                    "client": ("127.0.0.1", 50000),
                    "headers": [
                        (b"host", b"shortcoat.test"),
                        (b"content-type", b"application/json"),
                        (b"origin", ORIGIN.encode()),
                        (b"cookie", f"{SESSION_COOKIE}={cookie}".encode()),
                    ],
                },
                receive,
                send,
            )

    assert h.client.portal is not None
    h.client.portal.call(scenario)
    with h.engine.connect() as connection:
        rows = connection.execute(select(interviews)).mappings().all()
    assert len(rows) == 1 and rows[0]["status"] == "failed" and not rows[0]["counted"]
    assert not h.service._tickets._entries and not h.cv.store._leases
    assert len(h.rooms.deleted_rooms) == 1
    assert h.client.get("/api/allowance").json()["canStart"]


def test_concurrent_composed_starts_claim_setup_and_reserve_only_once(composed: Harness) -> None:
    h = composed
    h.login()
    setup_id = h.upload()
    body = start_request().model_dump(mode="json", by_alias=True)
    body.update(CONFIGURATION)
    body["setupId"] = str(setup_id)

    async def scenario() -> None:
        results = await asyncio.gather(
            *(
                asyncio.to_thread(
                    h.client.post, "/api/interview/start", headers={"Origin": ORIGIN}, json=body
                )
                for _ in range(2)
            )
        )
        assert sorted(result.status_code == 200 for result in results) == [False, True]
        assert len(h.rooms.dispatches) == len(h.rooms.rooms) == 1
        with h.engine.connect() as connection:
            rows = connection.execute(select(interviews)).mappings().all()
        assert len(rows) == 1 and not rows[0]["counted"] and rows[0]["grant_id"] is None
        started = StartResponse.from_json(
            next(result.content for result in results if result.status_code == 200)
        )
        client = h.agent_client()
        try:
            context = await client.consume(h.context_request(started))
            await BoundLifecycleClient(client, context).end("error", "technical_failure")
        finally:
            await client.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("promoted", [False, True])
def test_loss_of_student_access_during_job_binding_prevents_private_delivery(
    composed: Harness,
    monkeypatch: pytest.MonkeyPatch,
    promoted: bool,
) -> None:
    h = composed
    h.login()
    started = h.start(h.upload())
    allowance = h.app.state.allowance_service
    original_bind = allowance.bind_job

    async def revoked_binding(identifier: UUID, job_id: str) -> None:
        await original_bind(identifier, job_id)
        if promoted:
            h.promote()
            return
        with h.engine.begin() as connection:
            connection.execute(update(auth_sessions).values(revoked_at=h.clock.wall))

    monkeypatch.setattr(allowance, "bind_job", revoked_binding)

    async def scenario() -> None:
        client = h.agent_client()
        try:
            with pytest.raises(WebClientError):
                await client.consume(h.context_request(started))
        finally:
            await client.aclose()

    asyncio.run(scenario())
    assert h.service._tickets.clear() == ()
    assert h.row(started.interview_id)["status"] == "failed"
    assert not h.row(started.interview_id)["counted"]


@pytest.mark.parametrize("phase", ["selected", "dispatched"])
def test_promotion_during_admission_releases_capacity_and_withholds_token(
    composed: Harness, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    h = composed
    h.login()
    setup_id = h.upload()
    allowance = h.app.state.allowance_service
    original = getattr(allowance, phase)

    async def promote_after(identifier: UUID, value: object) -> None:
        await original(identifier, value)
        h.promote()

    monkeypatch.setattr(allowance, phase, promote_after)
    body = start_request().model_dump(mode="json", by_alias=True)
    body.update(CONFIGURATION, setupId=str(setup_id))
    response = h.client.post("/api/interview/start", headers={"Origin": ORIGIN}, json=body)
    assert response.status_code == 403
    assert "participantToken" not in response.json()
    with h.engine.connect() as connection:
        row = connection.execute(select(interviews)).mappings().one()
    assert row["status"] == "failed" and not row["counted"]
    assert not h.service._tickets._entries and not h.cv.store._leases
    if phase == "selected":
        assert not h.rooms.dispatches and not h.rooms.rooms
    else:
        assert h.rooms.deleted_rooms == [f"mw-{row['id']}"]


def assert_start_denied(h: Harness, setup_id: UUID) -> None:
    body = start_request().model_dump(mode="json", by_alias=True)
    body.update(CONFIGURATION)
    body["setupId"] = str(setup_id)
    before = h.client.get("/api/allowance").json()
    result = h.client.post("/api/interview/start", headers={"Origin": ORIGIN}, json=body)
    assert result.status_code != 200 and result.json()["code"] == "unavailable"
    assert not h.rooms.dispatches and not h.rooms.rooms and not h.cv.store._leases
    assert h.client.get("/api/allowance").json() == before
    assert h.wire.calls == 1


def test_one_remaining_question_denies_start_without_regeneration(composed: Harness) -> None:
    h = composed
    cookie = h.login()
    h.wire.independent_questions = True
    setup_id = h.upload()

    async def removed() -> None:
        result = await h.cv.remove(h.request(cookie), setup_id, ("exp_0",))
        assert result["processingOutcome"] == "PARTIAL" and not result["interviewReady"]

    assert h.client.portal is not None
    h.client.portal.call(removed)
    assert_start_denied(h, setup_id)


def test_initial_partial_profile_is_reviewable_but_cannot_start(composed: Harness) -> None:
    h = composed
    h.login()
    h.wire.thin = True
    setup_id = h.upload()
    reviewed = h.client.post(
        "/api/cv/review", headers={"Origin": ORIGIN}, json={"setupId": str(setup_id)}
    )
    assert reviewed.status_code == 200
    value = reviewed.json()
    assert value["processingOutcome"] == "PARTIAL" and not value["interviewReady"]
    assert len(value["cvProfile"]["talkingPoints"]) == 2
    assert value["cvProfile"]["experiences"]
    assert_start_denied(h, setup_id)
    removed = h.client.post(
        "/api/cv/remove",
        headers={"Origin": ORIGIN},
        json={"setupId": str(setup_id), "factIds": ["skill_0"]},
    )
    assert removed.status_code == 200 and "Spanish" not in removed.text
    assert_start_denied(h, setup_id)
