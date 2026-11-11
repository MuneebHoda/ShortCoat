"""Real disposable PostgreSQL and signed pilot sessions, with synthetic metadata only."""

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from allowance_fixtures import Clock, seed_user
from fastapi.testclient import TestClient
from live_fixtures import make_instructions
from matchwise_core.interview_contracts import ContractError
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.db.schema import interviews, surveys, users
from matchwise_web.main import create_app
from matchwise_web.surveys.contracts import SurveyRequest
from matchwise_web.surveys.store import WINDOW, SurveyError, SurveyStore
from pydantic import SecretStr
from sqlalchemy import Engine, func, select

pytest_plugins = ["postgres_fixtures"]
ORIGIN = "https://shortcoat.test"
EMAIL = "survey@example.invalid"
ENV = {
    "MOCK_MODE": "true",
    "SESSION_SECRET": "synthetic-session-signing-key",
    "EMAIL_HASH_SECRET": "synthetic-email-hashing-key",
    "PILOT_CODE_SECRET": "synthetic-pilot-code-key",
    "PILOT_ALLOWED_EMAILS": EMAIL,
    "PUBLIC_ORIGIN": ORIGIN,
}


def payload(**changes: object) -> dict[str, object]:
    return {"schemaVersion": 1, "submissionId": str(uuid4()), "context": "coming_soon", **changes}


def parsed(**changes: object) -> SurveyRequest:
    return SurveyRequest.from_json(json.dumps(payload(**changes)), max_bytes=4096)


@dataclass
class Harness:
    client: TestClient
    store: SurveyStore
    clock: Clock
    engine: Engine

    def login(self) -> UUID:
        code = derive_code(EMAIL, SecretStr(ENV["PILOT_CODE_SECRET"]), 1)
        response = self.client.post(
            "/api/auth/code", headers={"Origin": ORIGIN}, json={"email": EMAIL, "code": code}
        )
        assert response.status_code == 200
        with self.engine.connect() as connection:
            return UUID(str(connection.execute(select(users.c.id)).scalar_one()))

    def post(self, data: dict[str, object]) -> tuple[int, dict[str, object]]:
        response = self.client.post("/api/survey", headers={"Origin": ORIGIN}, json=data)
        assert response.headers["cache-control"] == "no-store"
        return response.status_code, response.json()


@pytest.fixture
def harness(postgres_engine: Engine, tmp_path: Path) -> Iterator[Harness]:
    clock = Clock()
    store = SurveyStore(postgres_engine, clock=clock)
    settings = WebSettings.from_environment(ENV)
    auth = AuthService(AuthPolicy(lambda: settings), AuthStore(postgres_engine, clock), clock=clock)
    make_instructions(tmp_path)
    app = create_app(
        environ=ENV,
        instruction_root=tmp_path / "pack",
        auth_service_factory=lambda _: auth,
        survey_store_factory=lambda _: store,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        yield Harness(client, store, clock, postgres_engine)


def test_real_session_partial_skip_retry_and_immutable_answers(harness: Harness) -> None:
    h = harness
    assert h.post(payload(wouldPay="yes"))[0] == 401
    h.login()
    assert h.post(payload())[1]["code"] == "skipped"
    assert h.client.get("/api/survey?context=coming_soon").json()["canSubmit"] is True
    request = payload(wouldPay="maybe")
    assert h.post(request)[1]["code"] == "accepted"
    assert h.post(request)[1]["code"] == "duplicate"
    assert h.post(request | {"wouldPay": "no"})[0] == 409
    assert h.post(payload(priceBand="5"))[0] == 429
    state = h.client.get("/api/survey?context=coming_soon").json()
    assert state["canSubmit"] is False
    assert state["nextEligibleAt"] == (h.clock() + WINDOW).isoformat()
    with h.engine.connect() as connection:
        records = connection.execute(select(surveys)).mappings().all()
    assert len(records) == 1
    assert records[0]["price_band"] is None and records[0]["usefulness"] is None
    h.client.post("/api/auth/logout", headers={"Origin": ORIGIN}, json={})
    assert h.post(payload(wouldPay="yes"))[0] == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"wouldPay": "free-text"},
        {"priceBand": 10},
        {"priceBand": "100"},
        {"usefulness": 3},
        {"confidenceBefore": 0},
        {"confidenceAfter": 6},
        {"feedback": "SYNTHETIC_PRIVATE_CANARY"},
        {"userId": str(uuid4())},
        {"createdAt": "2026-01-01T00:00:00Z"},
        {"interviewId": str(uuid4())},
        {"schemaVersion": True},
        {"submissionId": "not-a-uuid"},
    ],
)
def test_closed_payloads_reject_extra_fields_and_wrong_context(changes: dict[str, object]) -> None:
    with pytest.raises(ContractError):
        parsed(**changes)


@pytest.mark.parametrize("rating", [0, 6, True, 1.5, "3"])
def test_post_ratings_are_strict(rating: object) -> None:
    with pytest.raises(ContractError):
        parsed(context="post_report", interviewId=str(uuid4()), usefulness=rating)


def test_api_failures_do_not_echo_private_input(
    harness: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    h = harness
    h.login()
    marker = "SYNTHETIC_PRIVATE_CANARY"
    status, response = h.post(payload(feedback=marker))
    assert status == 400 and marker not in json.dumps(response)
    assert marker not in caplog.text
    foreign = h.client.post(
        "/api/survey", headers={"Origin": "https://foreign.invalid"}, json=payload(wouldPay="yes")
    )
    assert foreign.status_code == 403
    assert h.client.post("/api/survey", json=payload()).status_code == 403
    repeated = h.client.post(
        "/api/survey",
        headers={"Origin": ORIGIN, "Content-Type": "application/json"},
        content='{"context":"coming_soon","context":"post_report"}',
    )
    assert repeated.status_code == 400
    oversized = h.client.post(
        "/api/survey",
        headers={"Origin": ORIGIN, "Content-Type": "application/json"},
        content=b" " * 4097,
    )
    # The shared boundary preserves the route's explicit bounded 4xx rejection.
    assert oversized.status_code == 400 and oversized.json()["code"] == "invalid_message"
    assert h.client.get("/api/survey?context=coming_soon&context=coming_soon").status_code == 400


def test_exact_window_and_late_retry_do_not_reset_clock(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = UUID(seed_user(postgres_engine, clock))
    store = SurveyStore(postgres_engine, clock=clock)
    first = parsed(wouldPay="yes")
    store.submit(owner, first)
    clock.advance(WINDOW.total_seconds() - 0.000001)
    with pytest.raises(SurveyError, match="rate_limited"):
        store.submit(owner, parsed(wouldPay="no"))
    clock.advance(0.000001)
    assert store.status(owner, "coming_soon", None)["canSubmit"] is True
    assert store.submit(owner, first)["code"] == "duplicate"
    assert store.submit(owner, parsed(priceBand="wont_pay"))["code"] == "accepted"
    assert store.status(owner, "coming_soon", None)["canSubmit"] is False


def test_concurrent_requests_create_only_one_row(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = UUID(seed_user(postgres_engine, clock))
    store = SurveyStore(postgres_engine, clock=clock)
    same = parsed(wouldPay="yes")
    with ThreadPoolExecutor(max_workers=4) as executor:
        outcomes = list(executor.map(lambda _: store.submit(owner, same)["code"], range(4)))
    assert outcomes.count("accepted") == 1 and outcomes.count("duplicate") == 3
    clock.advance(WINDOW.total_seconds())

    def submit(_: int) -> object:
        try:
            return store.submit(owner, parsed(wouldPay="maybe"))["code"]
        except SurveyError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(submit, range(4)))
    assert results.count("accepted") == 1 and results.count("rate_limited") == 3
    with postgres_engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(surveys)) == 2


def test_interview_ownership_context_and_paired_confidence(harness: Harness) -> None:
    h = harness
    owner = h.login()
    other = UUID(seed_user(h.engine, h.clock))
    interview = uuid4()
    foreign_interview = uuid4()
    with h.engine.begin() as connection:
        connection.execute(interviews.insert().values(id=interview, user_id=owner))
        connection.execute(interviews.insert().values(id=foreign_interview, user_id=other))
    foreign = payload(
        context="pre_interview", interviewId=str(foreign_interview), confidenceBefore=2
    )
    assert h.post(foreign)[0] == 404
    foreign_status = h.client.get(
        f"/api/survey?context=post_report&interviewId={foreign_interview}"
    )
    assert foreign_status.status_code == 404
    pre = payload(context="pre_interview", interviewId=str(interview), confidenceBefore=2)
    assert h.post(pre)[0] == 200
    assert h.post(pre)[1]["code"] == "duplicate"
    assert h.post(pre | {"submissionId": str(uuid4())})[0] == 409
    post = payload(context="post_report", interviewId=str(interview), confidenceAfter=4)
    assert h.post(post)[0] == 409
    with pytest.raises(SurveyError, match="not_found"):
        h.store.submit(other, SurveyRequest.from_json(json.dumps(post)))
    with pytest.raises(SurveyError, match="not_found"):
        h.store.status(other, "post_report", interview)
    h.clock.advance(1)
    with h.engine.begin() as connection:
        connection.execute(
            interviews.update().where(interviews.c.id == interview).values(report_delivered=True)
        )
    assert h.post(post)[1]["code"] == "accepted"
    assert h.post(post)[1]["code"] == "duplicate"
    assert h.post(post | {"submissionId": str(uuid4())})[0] == 409
    with h.engine.connect() as connection:
        rows = connection.execute(select(surveys).order_by(surveys.c.created_at)).mappings().all()
    assert len(rows) == 2 and rows[0]["created_at"] < rows[1]["created_at"]
    assert rows[0]["confidence_before"] == 2 and rows[1]["confidence_after"] == 4
    assert rows[0]["user_id"] == rows[1]["user_id"] == owner
    assert rows[0]["interview_id"] == rows[1]["interview_id"] == interview
    assert h.store.status(owner, "post_report", interview)["canSubmit"] is False
