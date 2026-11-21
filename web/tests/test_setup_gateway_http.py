"""Real authenticated #11 intake through the setup planner and mocked SDK transport."""

import asyncio
import builtins
import io
import json
import logging
import os
import stat
import tempfile
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx2
import pytest
import python_multipart.multipart as multipart_library
import starlette.formparsers
from cv_document_fixtures import make_docx, make_pdf
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from live_fixtures import make_instructions
from matchwise_core.llm import AnthropicProvider, Gateway, ModelConfig, ModelSpec
from matchwise_core.llm.cv_wire_schema import CompactPlannerOutput
from matchwise_core.llm.setup import SetupPlanner
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.cookies import SESSION_COOKIE
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.cv.errors import CvError
from matchwise_web.cv.service import CvService, OwnedSetup
from matchwise_web.cv.store import SetupStore
from matchwise_web.db.auth_schema import auth_sessions
from matchwise_web.db.schema import metadata
from matchwise_web.main import create_app
from privacy_fakes import accepted_privacy
from pydantic import SecretStr
from setup_gateway_fixtures import (
    HOSTILE_TEXT,
    SOURCE,
    SOURCE_CANARY,
    output_json,
    wire_data,
    wire_json,
)
from sqlalchemy import Connection, Engine, event, select, update
from starlette.datastructures import UploadFile
from starlette.types import Message, Scope

pytest_plugins = ["postgres_fixtures"]

_ORIGIN = "https://shortcoat.test"
_EMAIL = "student@example.invalid"
_ENV = {
    "MOCK_MODE": "true",
    "SESSION_SECRET": "synthetic-session-signing-key-for-tests",
    "EMAIL_HASH_SECRET": "synthetic-email-hashing-key-for-tests",
    "PILOT_CODE_SECRET": "synthetic-pilot-secret-for-tests",
    "PILOT_ALLOWED_EMAILS": _EMAIL,
}
_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@dataclass(repr=False)
class Wire:
    """The SDK still serializes requests and parses the complete provider response."""

    replies: list[str | int] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    on_call: Callable[[int], Awaitable[None]] | None = None
    timeout: bool = False
    cancelled: int = 0

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://api.anthropic.com/v1/messages"
        body = json.loads(request.content)
        assert body["output_config"] == {"effort": "low"}
        assert body["system"][-1] == {
            "type": "text",
            "text": "Return only one JSON object matching this response schema. "
            "Do not include Markdown fences or commentary.\n"
            + json.dumps(CompactPlannerOutput.model_json_schema(by_alias=True), ensure_ascii=False),
            "cache_control": {"type": "ephemeral", "ttl": "1h"},
        }
        assert "output_format" not in body and "tools" not in body
        self.calls.append(body)
        try:
            if self.on_call is not None:
                await self.on_call(len(self.calls))
            if self.timeout:
                raise httpx2.ReadTimeout(SOURCE_CANARY, request=request)
            reply = self.replies.pop(0) if self.replies else wire_json()
            if isinstance(reply, int):
                return httpx2.Response(
                    reply,
                    json={
                        "type": "error",
                        "error": {"type": "api_error", "message": SOURCE_CANARY},
                    },
                )
            return httpx2.Response(
                200,
                json={
                    "id": "msg_synthetic",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-haiku-5-5",
                    "content": [{"type": "text", "text": reply}],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {"input_tokens": 10, "output_tokens": 20},
                },
            )
        except asyncio.CancelledError:
            self.cancelled += 1
            raise


@dataclass(repr=False)
class Clock:
    monotonic: float = 0.0
    wall: datetime = datetime(2026, 11, 5, tzinfo=UTC)

    def now(self) -> float:
        return self.monotonic


@dataclass(repr=False)
class Harness:
    client: TestClient
    app: FastAPI
    service: CvService
    planner: SetupPlanner
    wire: Wire
    engine: Engine
    clock: Clock

    def login(self) -> str:
        code = derive_code(_EMAIL, SecretStr(_ENV["PILOT_CODE_SECRET"]), 1)
        response = self.client.post(
            "/api/auth/code", headers={"Origin": _ORIGIN}, json={"email": _EMAIL, "code": code}
        )
        assert response.status_code == 200
        cookie = self.client.cookies.get(SESSION_COOKIE)
        assert isinstance(cookie, str)
        return cookie

    def request(self, cookie: str, text: str = SOURCE) -> Request:
        body = json.dumps({"personalStatementText": text}).encode()
        sent = False

        async def receive() -> Message:
            nonlocal sent
            if sent:
                return {"type": "http.disconnect"}
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        scope: Scope = {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "server": ("shortcoat.test", 443),
            "path": "/api/cv/parse",
            "query_string": b"",
            "headers": [
                (b"host", b"shortcoat.test"),
                (b"origin", _ORIGIN.encode()),
                (b"cookie", f"{SESSION_COOKIE}={cookie}".encode()),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
            "app": self.app,
        }
        return Request(scope, receive)

    def upload(self, mode: str = "pasted", text: str = SOURCE) -> Any:
        if mode in {"pasted", "neither"}:
            return self.client.post(
                "/api/cv/parse",
                headers={"Origin": _ORIGIN},
                json={} if mode == "neither" else {"personalStatementText": text},
            )
        files = {}
        if mode in {"cv", "both"}:
            files["cv"] = ("synthetic.pdf", make_pdf(text), "application/pdf")
        if mode in {"statement", "both"}:
            files["personalStatement"] = ("synthetic.docx", make_docx(text), _DOCX)
        return self.client.post("/api/cv/parse", headers={"Origin": _ORIGIN}, files=files)

    def empty(self) -> None:
        assert not self.service.store._entries
        assert not self.service.store._current
        assert not self.service.store._active
        assert not self.service._active


@pytest.fixture
def integrated_gateway(postgres_engine: Engine, tmp_path: Path) -> Iterator[Harness]:
    clock, wire = Clock(), Wire()
    instructions = make_instructions(tmp_path)
    gateway = Gateway(
        providers={
            "anthropic": AnthropicProvider(
                api_key="synthetic-provider-key", transport=httpx2.MockTransport(wire)
            )
        },
        models=ModelConfig(
            setup=ModelSpec("anthropic", "claude-haiku-5-5"),
            report=ModelSpec("anthropic", "claude-sonnet-5-5"),
        ),
    )
    planner = SetupPlanner(gateway, instructions)
    service = CvService(planner, store=SetupStore[OwnedSetup](clock.now))
    settings = WebSettings.from_environment(_ENV)
    auth = AuthService(
        AuthPolicy(lambda: settings),
        AuthStore(postgres_engine, lambda: clock.wall),
        clock=lambda: clock.wall,
    )
    app = create_app(
        privacy_store_factory=accepted_privacy,
        environ=_ENV,
        instruction_root=tmp_path / "pack",
        auth_service_factory=lambda _settings: auth,
        cv_service_factory=lambda _settings: service,
    )
    with TestClient(app, base_url=_ORIGIN) as client:
        yield Harness(client, app, service, planner, wire, postgres_engine, clock)
    asyncio.run(planner.aclose())


@pytest.mark.parametrize("mode", ["cv", "statement", "both", "pasted", "neither"])
def test_real_optional_document_intake_reaches_sdk_and_preserves_review_contract(
    integrated_gateway: Harness, mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    h = integrated_gateway
    h.login()
    response = h.upload(mode, SOURCE + HOSTILE_TEXT)
    assert response.status_code == 200, response.json().get("code")
    value = response.json()
    assert set(value) == {
        "setupId",
        "cvProfile",
        "facts",
        "removedFactIds",
        "extraction",
        "processingOutcome",
        "interviewReady",
        "notices",
    }
    assert (value["cvProfile"] is None) is (mode == "neither")
    assert len(h.wire.calls) == (0 if mode == "neither" else 1)
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache" and response.headers["vary"] == "Cookie"
    assert SOURCE_CANARY not in response.text and HOSTILE_TEXT not in response.text
    if mode != "neither":
        call = h.wire.calls[0]
        assert call["model"] == "claude-haiku-5-5"
        assert SOURCE_CANARY not in json.dumps(call["system"])
        assert HOSTILE_TEXT not in json.dumps(call["system"])
        assert SOURCE_CANARY in json.dumps(call["messages"])
        assert len(call["messages"]) == 1 and call["messages"][0]["role"] == "user"
        data = json.loads(call["messages"][0]["content"])
        assert set(data) == {"cvText", "personalStatementText"}
        assert (data["cvText"] is not None) is (mode in {"cv", "both"})
        assert (data["personalStatementText"] is not None) is (
            mode in {"statement", "both", "pasted"}
        )
        assert HOSTILE_TEXT in (data["cvText"] or data["personalStatementText"])
        assert "tools" not in call
    assert SOURCE_CANARY not in caplog.text


@pytest.mark.parametrize(
    "bad_response",
    [
        "{not valid JSON " + SOURCE_CANARY,
        "```json\n" + wire_json() + "\n```",
        wire_json().replace('"cvProfile":', '"cvProfile": null, "cvProfile":', 1),
        wire_json() + wire_json(),
        json.dumps([wire_data()]),
        output_json(),
    ],
    ids=["malformed", "fenced", "duplicate_keys", "multiple_objects", "array", "historical_full"],
)
def test_http_invalid_first_response_fails_without_repair(
    integrated_gateway: Harness,
    bad_response: str,
) -> None:
    h = integrated_gateway
    h.login()
    h.wire.replies = [bad_response, wire_json()]
    response = h.upload()
    assert response.status_code == 422 and response.json()["code"] == "invalid_profile"
    assert len(h.wire.calls) == 1 and len(h.wire.replies) == 1
    assert SOURCE_CANARY not in response.text
    h.empty()


@pytest.mark.parametrize(
    "failure",
    [
        "missing_provenance",
        "unknown_reference",
        "unsupported_claim",
        "missing_identifier_inventory",
        "cyclic_provenance",
        "contact_identifier",
    ],
)
def test_http_isolates_unsafe_content_or_rejects_unreliable_privacy_without_private_errors(
    integrated_gateway: Harness, failure: str, caplog: pytest.LogCaptureFixture
) -> None:
    h = integrated_gateway
    h.login()
    output = wire_data()
    if failure == "missing_provenance":
        del output["cvProfile"]["talkingPoints"][0]["whyAt"]
    elif failure == "unknown_reference":
        output["cvQuestions"][0]["evidence"] = ["not_a_source_fact"]
    elif failure == "missing_identifier_inventory":
        del output["excludedIdentifiers"]
    elif failure == "cyclic_provenance":
        output["cvProfile"]["talkingPoints"][0]["whyAt"] = "/cvProfile/talkingPoints/1/text"
    elif failure == "contact_identifier":
        output["cvProfile"]["experiences"][0]["title"] = _EMAIL
    else:
        output["cvProfile"]["experiences"][0]["title"] = "Invented transplant surgery achievement"
    h.wire.replies = [json.dumps(output)]
    response = h.upload()
    if failure == "missing_identifier_inventory":
        assert response.status_code == 422 and response.json()["code"] == "invalid_profile"
        assert response.json()["processingOutcome"] == "INVALID"
        h.empty()
    else:
        assert response.status_code == 200
        review = response.json()
        assert review["processingOutcome"] == "PARTIAL" and not review["interviewReady"]
        assert review["cvProfile"]["skillsAndLanguages"] == ["Spanish", "Statistics"]
        assert review["notices"]
        assert _EMAIL not in response.text
        reviewed = h.client.post(
            "/api/cv/review", headers={"Origin": _ORIGIN}, json={"setupId": review["setupId"]}
        )
        assert reviewed.status_code == 200 and reviewed.json() == review
        removed = h.client.post(
            "/api/cv/remove",
            headers={"Origin": _ORIGIN},
            json={"setupId": review["setupId"], "factIds": ["skill_0"]},
        )
        assert removed.status_code == 200 and "Spanish" not in removed.text
    assert len(h.wire.calls) == 1
    assert SOURCE_CANARY not in response.text and SOURCE_CANARY not in caplog.text
    assert "Invented transplant" not in response.text


def test_http_semantically_redacts_known_name_before_review(integrated_gateway: Harness) -> None:
    h = integrated_gateway
    h.login()
    output = wire_data()
    output["excludedIdentifiers"] = ["Jordan Vale"]
    output["cvProfile"]["interests"] = ["Jordan Vale Hiking"]
    h.wire.replies = [json.dumps(output)]
    response = h.upload(text="Applicant: Jordan Vale\nJordan Vale Hiking. " + SOURCE)
    assert response.status_code == 200
    assert len(h.wire.calls) == 1
    assert "Jordan" not in response.text and "Vale" not in response.text
    assert response.json()["cvProfile"]["interests"] == ["[redacted] Hiking"]


@pytest.mark.parametrize("failure", ["timeout", "rate_limit", "outage"])
def test_sdk_transport_failures_fail_closed_without_retry_or_content(
    integrated_gateway: Harness, failure: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    h = integrated_gateway
    h.login()
    h.wire.timeout = failure == "timeout"
    if failure != "timeout":
        h.wire.replies = [429 if failure == "rate_limit" else 503]
    response = h.upload()
    assert response.status_code == 503
    assert response.json()["code"] == (
        "planner_timeout" if failure == "timeout" else "planner_failed"
    )
    assert len(h.wire.calls) == 1
    assert SOURCE_CANARY not in response.text and SOURCE_CANARY not in caplog.text
    assert "synthetic-provider-key" not in caplog.text
    h.empty()


def test_gateway_profile_removals_are_transitive_and_preserve_evaluator_originals(
    integrated_gateway: Harness,
) -> None:
    h = integrated_gateway
    cookie = h.login()
    response = h.upload("both")
    assert response.status_code == 200
    identifier = UUID(response.json()["setupId"])

    async def scenario() -> None:
        # Removal works directly after parsing, then remains effective after review.
        first = await h.service.remove(h.request(cookie), identifier, ("exp_0",))
        profile = first["cvProfile"]
        assert isinstance(profile, dict)
        assert [point["id"] for point in profile["talkingPoints"]] == ["hook_2"]
        await h.service.review(h.request(cookie), identifier)
        reviewed = await h.service.remove(h.request(cookie), identifier, ("skill_0", "gap_0"))
        assert reviewed["removedFactIds"] == ["exp_0", "gap_0", "skill_0"]
        async with h.service.claim(h.request(cookie), identifier) as lease:
            owned = lease.value
            projection = owned.live()
            assert projection.cv_questions == () and projection.inferred_context == ()
            assert projection.red_flag is None
            assert owned.output.cv_profile is not None
            assert len(owned.output.cv_profile.talking_points) == 3
            assert owned.output.cv_questions and owned.output.inferred_context
            assert owned.cv is not None and SOURCE_CANARY in owned.cv.text
            assert (
                owned.personal_statement is not None
                and SOURCE_CANARY in owned.personal_statement.text
            )
            assert owned.documents.cv is not None and owned.documents.personal_statement is not None
            assert SOURCE_CANARY not in projection.model_dump_json()
        assert lease.closed
        with pytest.raises(CvError, match="not_found"):
            await h.service.review(h.request(cookie), identifier)

    asyncio.run(scenario())
    assert len(h.wire.calls) == 1


@pytest.mark.parametrize("failure", ["expired", "revoked"])
def test_expired_or_revoked_auth_clears_setup_before_ingestion_or_sdk_call(
    integrated_gateway: Harness, failure: str
) -> None:
    h = integrated_gateway
    h.login()
    assert h.upload().status_code == 200
    if failure == "expired":
        h.clock.wall += timedelta(days=30)
    else:
        with h.engine.begin() as connection:
            connection.execute(update(auth_sessions).values(revoked_at=h.clock.wall))
    consumed = []

    def body() -> Iterator[bytes]:
        consumed.append(True)
        yield SOURCE_CANARY.encode()

    response = h.client.post(
        "/api/cv/parse",
        headers={"Origin": _ORIGIN, "Content-Type": "application/json"},
        content=body(),
    )
    assert response.status_code == 401 and not consumed
    assert len(h.wire.calls) == 1
    h.empty()


def test_sdk_generation_cancellation_releases_private_setup(integrated_gateway: Harness) -> None:
    h = integrated_gateway
    cookie = h.login()

    async def scenario() -> None:
        entered = asyncio.Event()

        async def wait(call: int) -> None:
            if call == 1:
                entered.set()
                await asyncio.Event().wait()

        h.wire.on_call = wait
        pending = asyncio.create_task(h.service.parse(h.request(cookie)))
        await asyncio.wait_for(entered.wait(), timeout=2)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert h.wire.cancelled == 1
        h.empty()

    asyncio.run(scenario())


def test_superseded_sdk_generation_cannot_restore_the_previous_upload(
    integrated_gateway: Harness,
) -> None:
    h = integrated_gateway
    cookie = h.login()

    async def scenario() -> None:
        entered, release = asyncio.Event(), asyncio.Event()

        async def wait(call: int) -> None:
            if call == 1:
                entered.set()
                await release.wait()

        h.wire.on_call = wait
        pending = asyncio.create_task(h.service.parse(h.request(cookie, SOURCE + " Previous.")))
        await asyncio.wait_for(entered.wait(), timeout=2)
        _review, current = await h.service.parse(h.request(cookie, SOURCE + " Replacement."))
        release.set()
        with pytest.raises(CvError, match="expired"):
            await pending
        async with h.service.claim(h.request(cookie), current.id) as lease:
            assert lease.value.documents.personal_statement_text == SOURCE + " Replacement."
        h.empty()

    asyncio.run(scenario())


@pytest.mark.parametrize("ending", ["logout", "expiry"])
def test_pending_sdk_generation_cannot_restore_ended_setup_ownership(
    integrated_gateway: Harness, ending: str
) -> None:
    h = integrated_gateway
    cookie = h.login()

    async def scenario() -> None:
        entered, release = asyncio.Event(), asyncio.Event()

        async def wait(_call: int) -> None:
            entered.set()
            await release.wait()

        h.wire.on_call = wait
        pending = asyncio.create_task(h.service.parse(h.request(cookie)))
        await asyncio.wait_for(entered.wait(), timeout=2)
        if ending == "logout":
            response = h.client.post("/api/auth/logout", headers={"Origin": _ORIGIN})
            assert response.status_code == 200
        else:
            h.clock.monotonic = 1800.0
            h.service.store.expire()
        release.set()
        with pytest.raises(CvError, match="expired"):
            await pending
        h.empty()

    asyncio.run(scenario())


def test_setup_expiry_and_logout_clear_validated_gateway_content(
    integrated_gateway: Harness,
) -> None:
    h = integrated_gateway
    cookie = h.login()
    response = h.upload()
    assert response.status_code == 200
    identifier = UUID(response.json()["setupId"])
    h.clock.monotonic = 1800.0
    with pytest.raises(CvError, match="not_found"):
        asyncio.run(h.service.review(h.request(cookie), identifier))
    h.empty()
    assert h.upload().status_code == 200
    assert h.client.post("/api/auth/logout", headers={"Origin": _ORIGIN}).status_code == 200
    h.empty()


def test_sdk_http_journey_never_spools_writes_content_sql_or_logs_private_values(
    integrated_gateway: Harness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    h = integrated_gateway
    h.login()
    document = make_pdf(SOURCE)
    forbidden: list[bool] = []
    sql_operations: list[str] = []

    def reject(*args: Any, **kwargs: Any) -> Any:
        forbidden.append(True)
        raise AssertionError("Synthetic private input reached persistent storage.")

    original_open, original_os_open, original_os_write = builtins.open, os.open, os.write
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
        return original_os_write(descriptor, data)

    def sql(
        _connection: Connection,
        _cursor: Any,
        statement: str,
        parameters: Any,
        _context: Any,
        _executemany: bool,
    ) -> None:
        sql_operations.append(statement.split(maxsplit=1)[0].upper())
        if sql_operations[-1] not in {"SELECT", "SET", "SHOW"} or SOURCE_CANARY in repr(parameters):
            reject()

    event.listen(h.engine, "before_cursor_execute", sql)
    try:
        with monkeypatch.context() as patches:
            patches.setattr(builtins, "open", readonly)
            patches.setattr(io, "open", readonly)
            patches.setattr(os, "open", open_descriptor)
            patches.setattr(os, "write", write_descriptor)
            for name in ("SpooledTemporaryFile", "NamedTemporaryFile", "TemporaryFile", "mkstemp"):
                patches.setattr(tempfile, name, reject)
            patches.setattr(starlette.formparsers, "SpooledTemporaryFile", reject)
            patches.setattr(multipart_library.File, "__init__", reject)
            patches.setattr(UploadFile, "__init__", reject)
            patches.setattr(Request, "form", reject)
            patches.setattr(Request, "body", reject)
            response = h.client.post(
                "/api/cv/parse",
                headers={"Origin": _ORIGIN},
                files={"cv": ("synthetic.pdf", document, "application/pdf")},
            )
            assert not forbidden
            # A positive control demonstrates that the guard rejects persistent creation.
            with pytest.raises(AssertionError, match="persistent storage"):
                os.open("/synthetic-must-not-be-created", os.O_WRONLY | os.O_CREAT, 0o600)
    finally:
        event.remove(h.engine, "before_cursor_execute", sql)
    assert forbidden == [True]
    assert response.status_code == 200, response.json().get("code")
    assert "SELECT" in sql_operations and len(h.wire.calls) == 1
    assert SOURCE_CANARY not in response.text and SOURCE_CANARY not in caplog.text
    assert "synthetic-provider-key" not in caplog.text
    with h.engine.connect() as connection:
        assert all(
            SOURCE_CANARY not in repr(connection.execute(select(table)).all())
            for table in metadata.sorted_tables
        )
