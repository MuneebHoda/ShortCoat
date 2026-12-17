"""Online sign-in and aggregate dashboard, with a fixed interview lock and no vendors."""

from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from allowance_fixtures import Clock, record, seed_user, snapshot
from fastapi import FastAPI
from fastapi.testclient import TestClient
from matchwise_core.config import ConfigurationError
from matchwise_web import _revision
from matchwise_web.admin.queries import AdminStore
from matchwise_web.admin.seed import VERSION, synthetic_snapshot
from matchwise_web.admin.service import AdminService
from matchwise_web.allowance.contracts import AdmissionStatus
from matchwise_web.allowance.service import AllowanceService
from matchwise_web.allowance.store import AllowanceStore
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.cookies import SESSION_COOKIE
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthPrincipal, AuthStore
from matchwise_web.config import PausedWebSettings, WebSettings
from matchwise_web.db.schema import admission_state
from matchwise_web.main import create_app
from pydantic import SecretStr
from sqlalchemy import Engine, select

pytest_plugins = ["postgres_fixtures"]

HOST = "pilot.example.test"
ORIGIN = f"https://{HOST}"
HEADERS = {"Origin": ORIGIN}
PROBE = SecretStr("b" * 64)
STAFF = "staff@school.example"
STUDENT = "student@school.example"
ENV = {
    "APP_ENV": "production",
    "PUBLIC_ORIGIN": ORIGIN,
    "DATABASE_URL": "postgresql://127.0.0.1/unused",
    "SESSION_SECRET": "synthetic-session-for-tests",
    "EMAIL_HASH_SECRET": "synthetic-email-for-tests",
    "PILOT_CODE_SECRET": "synthetic-code-for-tests",
    "PILOT_ALLOWED_EMAILS": f"{STAFF},{STUDENT}",
    "ADMIN_EMAILS": STAFF,
}
ADMISSION = "/api/admin/admission"
METRICS = "/api/admin/metrics?start=2026-11-01&end=2026-11-03"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    pages = tmp_path / "public-site"
    pages.mkdir()
    for name in ("index.html", "privacy.html", "site.css", "practice.svg", "favicon.svg"):
        (pages / name).write_text("synthetic")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/index-AbCd1234.js").write_text("synthetic")
    (tmp_path / "index.html").write_text('<script src="/assets/index-AbCd1234.js"></script>')

    sessions: dict[str, AuthPrincipal] = {}
    store = Mock(spec=AuthStore)
    store.increment_limit.return_value = 1
    store.authenticate.side_effect = sessions.get
    store.create_session.side_effect = lambda email_hash, digest: sessions.setdefault(
        digest, AuthPrincipal(uuid4(), email_hash)
    )
    store.revoke.side_effect = sessions.pop
    aggregates = Mock(spec=AdminStore)
    aggregates.load.return_value = synthetic_snapshot()
    dashboard = AdminService(aggregates, instruction_version=VERSION, content_status="draft")
    forbidden = Mock(side_effect=AssertionError("participant services must stay uninitialized"))
    state = AdmissionStatus(
        paused=False, pending=1, started=2, capacity=3, changed_at=datetime.now(UTC)
    )
    allowance = AllowanceStore(Mock())
    app = create_app(
        public_pilot=(HOST, PROBE),
        public_profile="public-paused",
        frontend_root=tmp_path,
        environ=ENV,
        auth_service_factory=lambda _: AuthService(AuthPolicy(lambda: app.state.settings), store),
        allowance_service_factory=lambda _: AllowanceService(allowance),
        admin_service_factory=lambda _: dashboard,
        cv_service_factory=forbidden,
        interview_service_factory=forbidden,
        analytics_service_factory=forbidden,
        survey_store_factory=forbidden,
        privacy_store_factory=forbidden,
        interview_client_factory=forbidden,
    )
    with (
        patch.object(
            allowance, "_transaction", return_value=nullcontext((Mock(), state.changed_at))
        ) as transaction,
        patch.object(allowance, "_admission_status", return_value=state),
        patch.object(AllowanceService, "maintain") as maintenance,
        patch("matchwise_web.main.build_setup_planner", forbidden),
        patch("matchwise_web.main.build_interview_service", forbidden),
        TestClient(app, base_url=ORIGIN, follow_redirects=False) as browser,
    ):
        assert app.state.interview_service is None
        yield browser
        forbidden.assert_not_called()
        maintenance.assert_not_called()
        for call in transaction.call_args_list:
            assert call.kwargs == {"sweep": False}


def login(client: TestClient, email: str) -> None:
    code = derive_code(email, SecretStr(ENV["PILOT_CODE_SECRET"]), 1)
    reply = client.post("/api/auth/code", headers=HEADERS, json={"email": email, "code": code})
    assert reply.status_code == 200
    cookie = reply.headers.get_list("set-cookie")[0]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie


def test_guarded_pages_health_and_config(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_revision, "GIT_SHA", "a" * 40)
    for path in ("/", "/sign-in", "/privacy.html", "/admin", "/assets/index-AbCd1234.js"):
        assert client.get(path).status_code == 200
    assert client.get("/", headers={"Host": "wrong.test"}).status_code == 403
    assert client.get("/setup").headers["location"] == "/sign-in"
    for path in (METRICS, ADMISSION, "/api/auth/me", "/api/health"):
        assert client.get(path).status_code == 401
    assert (
        client.post("/api/auth/code", headers={"Origin": "https://wrong.test"}).status_code == 403
    )
    response = client.get("/api/config")
    assert response.status_code == 200
    assert response.headers["X-ShortCoat-Interviews"] == "paused"
    assert response.headers["Cache-Control"] == "no-store"
    auth = {"Authorization": "Bearer " + PROBE.get_secret_value()}
    health = client.get("/api/health", headers=auth)
    assert health.status_code == 200
    assert health.headers["X-ShortCoat-Revision"] == "a" * 40
    assert health.headers["X-ShortCoat-Access"] == "public-paused"
    assert client.get("/api/health", headers=auth | HEADERS).status_code == 401
    assert client.post("/internal/events", headers=auth).status_code == 404


def test_invited_student_role_changes_and_revocation(client: TestClient) -> None:
    login(client, STUDENT)
    assert client.get("/setup").status_code == 200
    for path in ("/admin", METRICS, ADMISSION):
        assert client.get(path).status_code == 403
    code = "/api/admin/generate-code"
    assert client.post(code, headers=HEADERS, json={"email": STAFF}).status_code == 403
    app = cast(FastAPI, client.app)
    app.state.settings = PausedWebSettings.from_environment(ENV | {"ADMIN_EMAILS": STUDENT})
    assert client.get("/setup").status_code == 403
    assert client.get("/admin").status_code == 200
    app.state.settings = PausedWebSettings.from_environment(ENV | {"PILOT_ALLOWED_EMAILS": STAFF})
    assert client.get("/setup").status_code == 303
    assert client.get(METRICS).status_code == 401


def test_dashboard_stays_locked_even_when_database_is_open(client: TestClient) -> None:
    login(client, STAFF)
    assert client.get("/api/auth/me").json() == {"authenticated": True, "isAdmin": True}
    assert client.get(METRICS).status_code == 200
    status = client.get(ADMISSION).json()
    assert status["paused"] is True and status["pending"] == 1 and status["started"] == 2
    code = "/api/admin/generate-code"
    assert client.post(code, headers=HEADERS, json={"email": STUDENT}).status_code == 200
    assert (
        client.post(code, headers=HEADERS, json={"email": "other@school.example"}).status_code
        == 400
    )
    assert client.post(ADMISSION, headers=HEADERS, json={"paused": False}).status_code == 404
    assert client.get(ADMISSION).json()["paused"] is True
    session = client.cookies[SESSION_COOKIE]
    client.cookies.clear()
    cookie = f"{SESSION_COOKIE}={session}"
    assert client.get(METRICS, headers={"Cookie": f"{cookie}; {cookie}"}).status_code == 401
    assert client.post("/api/auth/logout", headers=HEADERS | {"Cookie": cookie}).status_code == 200
    assert client.get(METRICS, headers={"Cookie": cookie}).status_code == 401


@pytest.mark.parametrize("email", [STAFF, STUDENT])
def test_no_participant_or_worker_entrypoints(client: TestClient, email: str) -> None:
    login(client, email)
    for path in (
        "/setup/documents",
        "/setup/cv-review",
        "/setup/device-check",
        "/interview",
        "/report",
        "/api/allowance",
        "/api/privacy",
        "/api/admin/export.csv",
        "/api/survey",
    ):
        assert client.get(path).status_code == 404
    for path in (
        "/api/events",
        "/api/privacy/acknowledge",
        "/api/cv/parse",
        "/api/cv/discard",
        "/api/interview/start",
        f"/api/interview/{uuid4()}/client-end",
        "/api/admin/grant-extra",
        ADMISSION,
        "/api/survey",
        "/api/dev/audio/start",
    ):
        assert client.post(path, headers=HEADERS, json={}).status_code == 404
    client.cookies.clear()
    for path in (
        "/internal/interview-context",
        "/internal/events",
        f"/internal/interviews/{uuid4()}/end",
    ):
        assert (
            client.post(path, headers={"Authorization": "Bearer synthetic-worker"}).status_code
            == 404
        )


def test_only_explicit_guarded_profile_can_launch_without_vendor_credentials() -> None:
    with pytest.raises(ValueError, match="public_guard_required"):
        create_app(public_profile="public-paused")
    with pytest.raises(ConfigurationError):
        WebSettings.from_environment(ENV)
    for key in ("DATABASE_URL", "PILOT_ALLOWED_EMAILS", "PILOT_CODE_SECRET", "SESSION_SECRET"):
        with pytest.raises(ConfigurationError):
            PausedWebSettings.from_environment({k: v for k, v in ENV.items() if k != key})
    for invalid in (
        {"APP_ENV": "development"},
        {"MOCK_MODE": "true"},
        {"DEV_AUDIO_ENABLED": "true"},
        {"AGENT_SHARED_SECRET": "synthetic"},
        {"ANTHROPIC_API_KEY": "synthetic"},
        {"EYE_TRACKING_ENABLED": "true"},
        {"SETUP_PLANNER_ENABLED": "true"},
    ):
        with pytest.raises(ConfigurationError):
            PausedWebSettings.from_environment(ENV | invalid)
    normal = create_app(environ={"MOCK_MODE": "true"})
    with TestClient(normal) as browser:
        assert "X-ShortCoat-Interviews" not in browser.get("/api/config").headers


def test_disposable_database_drift_cannot_reopen_or_reap_interviews(
    postgres_engine: Engine,
) -> None:
    # The launch gate checks a paused and drained database. Simulate a subsequent
    # change through a separate connection while the guarded app stays online.
    clock = Clock(datetime.now(UTC) - timedelta(days=1))
    store = AllowanceStore(postgres_engine, clock=clock)
    assert store.set_admission(True).paused
    database = postgres_engine.url.set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    app = create_app(
        public_pilot=(HOST, PROBE),
        public_profile="public-paused",
        environ=ENV | {"DATABASE_URL": database},
    )
    with TestClient(app, base_url=ORIGIN) as browser:
        login(browser, STAFF)
        assert browser.get(ADMISSION).json()["paused"] is True
        assert browser.get(METRICS).status_code == 200
        store.set_admission(False)
        ticket = record(seed_user(postgres_engine, clock))
        store.reserve(ticket)
        result = browser.get(ADMISSION).json()
        assert result["paused"] is True and result["pending"] == 1
        assert browser.post(ADMISSION, headers=HEADERS, json={"paused": False}).status_code == 404
        assert browser.post("/api/auth/logout", headers=HEADERS).status_code == 200
        login(browser, STUDENT)
        assert browser.post("/api/interview/start", headers=HEADERS, json={}).status_code == 404
    assert snapshot(postgres_engine, ticket.interview_id)["status"] == "pending"
    with postgres_engine.connect() as connection:
        assert connection.scalar(select(admission_state.c.paused)) is False
