"""Real PostgreSQL/auth/#31 composition; only room and metadata providers are fake."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from live_fixtures import PRIVATE, make_instructions
from matchwise_core.interview_contracts import (
    ContextEnvelope,
    ContextRequest,
    EndRequest,
    ProgressRequest,
    StartResponse,
)
from matchwise_web.allowance.service import AllowanceService
from matchwise_web.allowance.store import AllowanceStore
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.db.auth_schema import auth_sessions
from matchwise_web.db.schema import grants, interviews, users
from matchwise_web.interview.ports import DispatchResult, InterviewRecord
from matchwise_web.interview.service import InterviewService
from matchwise_web.main import create_app
from privacy_fakes import accepted_privacy
from pydantic import SecretStr
from sqlalchemy import Engine, RowMapping, insert, select, update
from start_fakes import FakeClock, FakeDispatch, FakeMetadata, start_request

pytest_plugins = ["postgres_fixtures"]

_ORIGIN = "https://shortcoat.test"
_EMAIL = "student@example.invalid"
_ENV = {
    "MOCK_MODE": "true",
    "SESSION_SECRET": "synthetic-session-signing-key-for-tests",
    "EMAIL_HASH_SECRET": "synthetic-email-hashing-key-for-tests",
    "PILOT_CODE_SECRET": "synthetic-pilot-secret-for-tests",
    "PILOT_ALLOWED_EMAILS": _EMAIL,
    "AGENT_SHARED_SECRET": "synthetic-service-secret",
}
_SERVICE_HEADERS = {"Authorization": "Bearer synthetic-service-secret"}


@dataclass
class Clock:
    value: datetime = datetime(2026, 11, 5, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.value


class Dispatch(FakeDispatch):
    async def create(self, interview_id: UUID, ticket: str) -> DispatchResult:
        result = await super().create(interview_id, ticket)
        return DispatchResult(
            f"dispatch-{interview_id}", result.livekit_url, result.participant_token
        )

    async def verify(self, record: InterviewRecord, job_id: str) -> bool:
        return record.interview_id in self.tickets and job_id == f"job-{record.interview_id}"


@dataclass
class Harness:
    client: TestClient
    engine: Engine
    clock: Clock
    service: InterviewService
    dispatch: Dispatch

    def login(self) -> UUID:
        code = derive_code(_EMAIL, SecretStr(_ENV["PILOT_CODE_SECRET"]), 1)
        response = self.client.post(
            "/api/auth/code", headers={"Origin": _ORIGIN}, json={"email": _EMAIL, "code": code}
        )
        assert response.status_code == 200
        with self.engine.connect() as connection:
            owner = connection.execute(select(users.c.id)).scalar_one()
        assert isinstance(owner, UUID)
        return owner

    def start(self) -> StartResponse:
        response = self.client.post(
            "/api/interview/start",
            headers={"Origin": _ORIGIN},
            json=start_request().model_dump(mode="json", by_alias=True),
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "ticket" not in response.text and PRIVATE not in response.text
        return StartResponse.from_json(response.content)

    def consume(self, interview: StartResponse) -> ContextEnvelope:
        request = ContextRequest(
            schema_version=2,
            interview_id=interview.interview_id,
            ticket=self.dispatch.tickets[interview.interview_id],
            job_id=f"job-{interview.interview_id}",
            instruction_version=self.service.instructions.instruction_version,
        )
        response = self.client.post(
            "/internal/interview-context",
            headers=_SERVICE_HEADERS,
            json=request.model_dump(mode="json", by_alias=True),
        )
        assert response.status_code == 200
        return ContextEnvelope.from_json(response.content)

    def progress(self, context: ContextEnvelope, elapsed: float, *, started: bool = False) -> None:
        value = ProgressRequest(
            schema_version=1,
            job_id=context.job_id,
            event="started" if started else "progress",
            elapsed_sec=elapsed,
            avatar_mode="none",
            instruction_version=context.instruction_version,
        )
        response = self.client.post(
            f"/internal/interviews/{context.interview_id}/progress",
            headers=_SERVICE_HEADERS,
            json=value.model_dump(mode="json", by_alias=True),
        )
        assert response.status_code == 200

    def end(self, context: ContextEnvelope, *, technical: bool = False) -> None:
        value = EndRequest(
            schema_version=1,
            job_id=context.job_id,
            reason="error" if technical else "completed",
            error_code="technical_failure" if technical else None,
        )
        response = self.client.post(
            f"/internal/interviews/{context.interview_id}/end",
            headers=_SERVICE_HEADERS,
            json=value.model_dump(mode="json", by_alias=True),
        )
        assert response.status_code == 200

    def row(self, interview_id: UUID) -> RowMapping:
        with self.engine.connect() as connection:
            return (
                connection.execute(select(interviews).where(interviews.c.id == interview_id))
                .mappings()
                .one()
            )


@pytest.fixture
def integrated(postgres_engine: Engine, tmp_path: Path) -> Iterator[Harness]:
    clock, dispatch, settings = Clock(), Dispatch(), WebSettings.from_environment(_ENV)
    auth = AuthService(AuthPolicy(lambda: settings), AuthStore(postgres_engine, clock), clock=clock)
    allowance = AllowanceService(AllowanceStore(postgres_engine, clock))
    service = InterviewService(
        instructions=make_instructions(tmp_path),
        identity=auth,
        allowance=allowance,
        dispatch=dispatch,
        metadata=FakeMetadata(),
        clock=FakeClock(),
        wall_clock=clock,
    )
    app = create_app(
        privacy_store_factory=accepted_privacy,
        environ=_ENV,
        instruction_root=tmp_path / "pack",
        auth_service_factory=lambda _settings: auth,
        allowance_service_factory=lambda _settings: allowance,
        interview_service_factory=lambda _settings, _instructions: service,
    )
    with TestClient(app, base_url=_ORIGIN) as client:
        yield Harness(client, postgres_engine, clock, service, dispatch)


def test_real_authenticated_start_selection_count_and_normal_end_are_idempotent(
    integrated: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    h = integrated
    assert h.client.get("/api/allowance").status_code == 401
    h.login()
    initial = h.client.get("/api/allowance")
    assert initial.status_code == 200 and initial.headers["cache-control"] == "no-store"
    assert initial.json() == {
        "canStart": True,
        "reason": None,
        "nextFreeAt": None,
        "hasGrant": False,
    }
    interview = h.start()
    pending = h.row(interview.interview_id)
    assert pending["status"] == "pending" and not pending["counted"]
    assert pending["started_at"] is None and pending["drawn_item_ids"]
    assert h.client.get("/api/allowance").json()["reason"] == "active_interview"
    duplicate = h.client.post(
        "/api/interview/start",
        headers={"Origin": _ORIGIN},
        json=start_request().model_dump(mode="json", by_alias=True),
    )
    assert duplicate.status_code == 409 and len(h.dispatch.tickets) == 1
    context = h.consume(interview)
    assert list(context.selection.random_item_ids) == pending["drawn_item_ids"]
    h.progress(context, 0, started=True)
    for elapsed in (300, 300, 120):
        h.progress(context, elapsed)
    assert not h.row(interview.interview_id)["counted"]
    for elapsed in (301, 301, 180):
        h.progress(context, elapsed)
    counted = h.row(interview.interview_id)
    assert counted["counted"] and counted["funded_by"] == "free"
    assert counted["duration_sec"] == 301 and counted["counted_at"] == h.clock.value
    observed = h.client.post(
        f"/api/interview/{interview.interview_id}/client-end",
        headers={"Origin": _ORIGIN},
        json={"schemaVersion": 1, "reason": "agent_lost"},
    )
    assert observed.status_code == 200 and h.row(interview.interview_id)["counted"]
    h.end(context)
    h.end(context)
    h.end(context, technical=True)
    h.progress(context, 999)
    final = h.row(interview.interview_id)
    assert final["status"] == "completed" and final["end_reason"] == "completed"
    assert final["counted"] and final["counted_at"] == counted["counted_at"]
    assert final["duration_sec"] == 301 and final["grant_id"] is None
    status = h.client.get("/api/allowance").json()
    assert not status["canStart"] and status["reason"] == "allowance_unavailable"
    assert datetime.fromisoformat(status["nextFreeAt"].replace("Z", "+00:00")) == (
        h.clock.value + timedelta(days=30)
    )
    assert PRIVATE not in str(dict(final)) and PRIVATE not in caplog.text


@pytest.mark.parametrize("grant_funded", [False, True])
def test_trusted_technical_end_refunds_free_or_grant_and_releases_capacity(
    integrated: Harness, grant_funded: bool
) -> None:
    h = integrated
    owner = h.login()
    grant_id = uuid4()
    if grant_funded:
        free = h.consume(h.start())
        h.progress(free, 0, started=True)
        h.progress(free, 301)
        h.end(free)
        with h.engine.begin() as connection:
            connection.execute(
                insert(grants).values(
                    id=grant_id,
                    user_id=owner,
                    granted_by_hash="a" * 64,
                    created_at=h.clock.value,
                )
            )
    context = h.consume(h.start())
    h.progress(context, 0, started=True)
    h.progress(context, 301)
    counted = h.row(context.interview_id)
    assert counted["funded_by"] == ("grant" if grant_funded else "free")
    if grant_funded:
        assert counted["grant_id"] == grant_id
        with h.engine.connect() as connection:
            assert connection.execute(select(grants.c.used_at)).scalar_one() == h.clock.value
    h.end(context, technical=True)
    h.end(context, technical=True)
    h.end(context)
    h.progress(context, 900)
    refunded = h.row(context.interview_id)
    assert refunded["status"] == "failed" and refunded["end_reason"] == "error"
    assert not refunded["counted"] and refunded["counted_at"] is None
    assert refunded["funded_by"] == "none" and refunded["grant_id"] is None
    assert refunded["duration_sec"] == 301
    available = h.client.get("/api/allowance").json()
    assert available["canStart"] and available["hasGrant"] is grant_funded
    if grant_funded:
        with h.engine.connect() as connection:
            assert connection.execute(select(grants.c.used_at)).scalar_one() is None
    assert h.start().interview_id != context.interview_id


@pytest.mark.parametrize("failure", ["dispatch", "ticket"])
def test_failed_dispatch_or_context_ticket_releases_real_reservation(
    integrated: Harness, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    h = integrated
    h.login()
    with monkeypatch.context() as patch:
        if failure == "dispatch":
            h.dispatch.fail = True
        else:

            def fail_ticket(_context: object) -> str:
                raise RuntimeError("SYNTHETIC_PRIVATE_TICKET_ERROR")

            patch.setattr(h.service._tickets, "put", fail_ticket)
        response = h.client.post(
            "/api/interview/start",
            headers={"Origin": _ORIGIN},
            json=start_request().model_dump(mode="json", by_alias=True),
        )
        assert response.status_code == 502 and "SYNTHETIC_PRIVATE" not in response.text
    h.dispatch.fail = False
    with h.engine.connect() as connection:
        failed = connection.execute(select(interviews)).mappings().one()
    assert failed["status"] == "failed" and not failed["counted"]
    assert failed["grant_id"] is None and failed["ended_at"] is not None
    assert h.client.get("/api/allowance").json()["canStart"]
    assert h.start().interview_id != failed["id"]


def test_browser_wrong_service_secret_and_stale_job_cannot_change_accounting(
    integrated: Harness,
) -> None:
    h = integrated
    h.login()
    context = h.consume(h.start())
    body = ProgressRequest(
        schema_version=1,
        job_id=context.job_id,
        event="started",
        elapsed_sec=301,
        avatar_mode="none",
        instruction_version=context.instruction_version,
    ).model_dump(mode="json", by_alias=True)
    path = f"/internal/interviews/{context.interview_id}/progress"
    for headers in ({}, {"Authorization": "Bearer wrong-service-secret"}):
        assert h.client.post(path, headers=headers, json=body).status_code == 401
    assert (
        h.client.post(
            path, headers=_SERVICE_HEADERS, json=body | {"jobId": "stale-job"}
        ).status_code
        == 401
    )
    assert (
        h.client.post(
            path,
            headers=_SERVICE_HEADERS,
            json=body | {"instructionVersion": "other+12345678"},
        ).status_code
        == 409
    )
    row = h.row(context.interview_id)
    assert row["status"] == "pending" and row["started_at"] is None
    assert not row["counted"] and row["duration_sec"] == 0


def test_lost_consumed_context_is_not_replayed_and_trusted_failure_releases_reservation(
    integrated: Harness,
) -> None:
    h = integrated
    h.login()
    interview = h.start()
    context = h.consume(interview)
    repeated = h.client.post(
        "/internal/interview-context",
        headers=_SERVICE_HEADERS,
        json={
            "schemaVersion": 2,
            "interviewId": str(interview.interview_id),
            "ticket": h.dispatch.tickets[interview.interview_id],
            "jobId": context.job_id,
            "instructionVersion": context.instruction_version,
        },
    )
    assert repeated.status_code == 409 and PRIVATE not in repeated.text
    failed = h.client.post(
        f"/internal/interviews/{context.interview_id}/end",
        headers=_SERVICE_HEADERS,
        json={
            "schemaVersion": 1,
            "jobId": context.job_id,
            "reason": "error",
            "errorCode": "context_lost",
        },
    )
    assert failed.status_code == 200
    row = h.row(interview.interview_id)
    assert row["status"] == "failed" and not row["counted"]
    assert row["started_at"] is None and row["duration_sec"] == 0
    assert interview.interview_id in h.dispatch.cleaned
    assert h.start().interview_id != interview.interview_id


def test_context_handoff_cannot_continue_when_reservation_expires_during_job_verification(
    integrated: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = integrated
    h.login()
    interview = h.start()
    h.clock.value += timedelta(seconds=179.999)
    verify = h.dispatch.verify

    async def delayed_verify(record: InterviewRecord, job_id: str) -> bool:
        result = await verify(record, job_id)
        h.clock.value += timedelta(seconds=0.001)
        return result

    monkeypatch.setattr(h.dispatch, "verify", delayed_verify)
    request = ContextRequest(
        schema_version=2,
        interview_id=interview.interview_id,
        ticket=h.dispatch.tickets[interview.interview_id],
        job_id=f"job-{interview.interview_id}",
        instruction_version=h.service.instructions.instruction_version,
    )
    response = h.client.post(
        "/internal/interview-context",
        headers=_SERVICE_HEADERS,
        json=request.model_dump(mode="json", by_alias=True),
    )
    assert response.status_code == 409
    assert PRIVATE not in response.text and "selection" not in response.json()
    row = h.row(interview.interview_id)
    assert row["status"] == "abandoned" and row["job_id"] is None
    assert not row["counted"] and row["ended_at"] == h.clock.value
    assert h.start().interview_id != interview.interview_id


def test_slow_dispatch_cannot_return_credentials_after_reservation_abandonment(
    integrated: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = integrated
    h.login()
    create = h.dispatch.create

    async def delayed_create(interview_id: UUID, ticket: str) -> DispatchResult:
        result = await create(interview_id, ticket)
        h.clock.value += timedelta(seconds=180)
        return result

    monkeypatch.setattr(h.dispatch, "create", delayed_create)
    response = h.client.post(
        "/api/interview/start",
        headers={"Origin": _ORIGIN},
        json=start_request().model_dump(mode="json", by_alias=True),
    )
    assert response.status_code == 409
    assert "participantToken" not in response.json() and PRIVATE not in response.text
    interview_id = next(iter(h.dispatch.tickets))
    row = h.row(interview_id)
    assert row["status"] == "abandoned" and not row["counted"]
    assert row["dispatch_id"] is None and interview_id in h.dispatch.cleaned
    monkeypatch.setattr(h.dispatch, "create", create)
    assert h.start().interview_id != interview_id


@pytest.mark.parametrize("invalid", ["expired", "revoked", "tampered"])
def test_allowance_read_rejects_invalid_real_sessions(integrated: Harness, invalid: str) -> None:
    h = integrated
    h.login()
    if invalid == "expired":
        h.clock.value += timedelta(days=30)
    elif invalid == "revoked":
        with h.engine.begin() as connection:
            connection.execute(update(auth_sessions).values(revoked_at=h.clock.value))
    else:
        h.client.cookies.clear()
        h.client.cookies.set("__Host-mw-session", "synthetic-tampered", domain="shortcoat.test")
    response = h.client.get("/api/allowance")
    assert response.status_code == 401 and response.headers["cache-control"] == "no-store"
    assert set(response.json()).isdisjoint({"canStart", "hasGrant", "nextFreeAt"})


def test_allowance_read_rejects_submitted_identity_and_sanitizes_database_failure(
    integrated: Harness,
) -> None:
    h = integrated
    owner = h.login()
    submitted = h.client.get(f"/api/allowance?userId={uuid4()}")
    assert submitted.status_code == 400 and str(owner) not in submitted.text
    with h.engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE interviews RENAME TO unavailable_interviews")
    try:
        unavailable = h.client.get("/api/allowance")
        assert unavailable.status_code == 503
        assert unavailable.json() == {
            "code": "unavailable",
            "message": "Allowance is unavailable. Please try again later.",
        }
        assert unavailable.headers["cache-control"] == "no-store"
        assert "interviews" not in unavailable.text and str(owner) not in unavailable.text
    finally:
        with h.engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE unavailable_interviews RENAME TO interviews")
    assert h.client.get("/api/allowance").json()["canStart"]


def test_default_app_exposes_authenticated_allowance_but_keeps_interview_unavailable(
    postgres_engine: Engine,
) -> None:
    environment = _ENV | {
        "DATABASE_URL": postgres_engine.url.set(drivername="postgresql").render_as_string(
            hide_password=False
        )
    }
    with TestClient(
        create_app(privacy_store_factory=accepted_privacy, environ=environment), base_url=_ORIGIN
    ) as client:
        code = derive_code(_EMAIL, SecretStr(_ENV["PILOT_CODE_SECRET"]), 1)
        assert (
            client.post(
                "/api/auth/code",
                headers={"Origin": _ORIGIN},
                json={"email": _EMAIL, "code": code},
            ).status_code
            == 200
        )
        allowance = client.get("/api/allowance")
        assert allowance.status_code == 200 and allowance.json()["canStart"]
        assert (
            client.post(
                "/api/interview/start",
                headers={"Origin": _ORIGIN},
                json=start_request().model_dump(mode="json", by_alias=True),
            ).status_code
            == 503
        )
