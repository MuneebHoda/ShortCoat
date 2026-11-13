"""Public analytics trust boundary and real signed visitor identity, synthetic only."""

import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from matchwise_web.analytics.service import AnalyticsService
from matchwise_web.analytics.store import AnalyticsStore
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.cookies import VISITOR_COOKIE, VISITOR_PROOF_COOKIE
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthPrincipal, AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.db.schema import events
from matchwise_web.main import create_app
from pydantic import SecretStr
from sqlalchemy import Engine

pytest_plugins = ["postgres_fixtures"]
ORIGIN = "https://shortcoat.test"
EMAIL = "synthetic@example.invalid"
CANARY = "synthetic CV transcript report private source"
ENV = {
    "MOCK_MODE": "true",
    "SESSION_SECRET": "synthetic-session-secret",
    "EMAIL_HASH_SECRET": "synthetic-email-secret",
    "PILOT_CODE_SECRET": "synthetic-code-secret",
    "PILOT_ALLOWED_EMAILS": EMAIL,
}


class RecordingStore(AnalyticsStore):
    def __init__(self) -> None:
        self.calls: list[tuple[UUID, UUID | None, UUID, str, UUID | None]] = []
        self.specialties: list[str | None] = []
        self.fail = False

    def public_event(
        self,
        visitor_id: UUID,
        user_id: UUID | None,
        event_id: UUID,
        event_type: str,
        interview_id: UUID | None = None,
        specialty: str | None = None,
    ) -> None:
        if self.fail:
            raise RuntimeError(CANARY)
        self.calls.append((visitor_id, user_id, event_id, event_type, interview_id))
        self.specialties.append(specialty)


def payload(kind: str = "visit") -> dict[str, object]:
    return {"schemaVersion": 1, "eventId": str(uuid4()), "type": kind, "props": {}}


def client_for(auth: AuthService, analytics: AnalyticsService) -> TestClient:
    return TestClient(
        create_app(
            environ=ENV,
            instruction_root=Path("instruction-sets"),
            auth_service_factory=lambda _settings: auth,
            analytics_service_factory=lambda _settings: analytics,
        ),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
    )


@pytest.fixture
def boundary(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, RecordingStore, AuthService]:
    settings = WebSettings.from_environment(ENV)
    # Never connects; current() is explicitly replaced for boundary-only tests.
    engine = sa.create_engine("sqlite://")
    auth = AuthService(AuthPolicy(lambda: settings), AuthStore(engine))
    monkeypatch.setattr(auth, "current", lambda _cookie: None)
    store = RecordingStore()
    return client_for(auth, AnalyticsService(store, settings)), store, auth


def test_visit_cookie_is_signed_first_party_and_forgery_cannot_select_identity(
    boundary: tuple[TestClient, RecordingStore, AuthService],
) -> None:
    client, store, _ = boundary
    with client:
        response = client.post("/api/events", json=payload())
        assert response.status_code == 200
        cookies = response.headers.get_list("set-cookie")
        assert len(cookies) == 2
        for cookie in cookies:
            assert all(
                value in cookie
                for value in ("Secure", "HttpOnly", "SameSite=lax", "Max-Age=31536000", "Path=/")
            )
            assert "Domain=" not in cookie
        original = store.calls[-1][0]
        assert client.post("/api/events", json=payload()).status_code == 200
        assert store.calls[-1][0] == original and store.calls[-1][1] is None
        client.cookies.clear()
        client.cookies.set(VISITOR_COOKIE, str(original))
        client.cookies.set(VISITOR_PROOF_COOKIE, "forged")
        assert client.post("/api/events", json=payload()).status_code == 200
        assert store.calls[-1][0] != original


def test_a_coming_soon_tap_carries_only_a_listed_specialty(
    boundary: tuple[TestClient, RecordingStore, AuthService],
) -> None:
    client, store, _ = boundary
    tap = payload("coming_soon_specialty_tapped")
    with client:
        tapped = client.post("/api/events", json=tap | {"props": {"specialty": "pmr"}})
        assert tapped.status_code == 200
        assert store.calls[-1][3] == "coming_soon_specialty_tapped"
        assert store.specialties == ["pmr"]
        for props in (
            {"specialty": CANARY},
            {"specialty": "PMR"},
            {"specialty": "pmr", "note": CANARY},
        ):
            refused = client.post(
                "/api/events", json=payload("coming_soon_specialty_tapped") | {"props": props}
            )
            assert refused.status_code == 400
            assert CANARY not in refused.text
        refused = client.post(
            "/api/events", json=payload("visit") | {"props": {"specialty": "pmr"}}
        )
        assert refused.status_code == 400
    assert store.specialties == ["pmr"]


@pytest.mark.parametrize(
    "change",
    [
        {"type": "interview_counted"},
        {"type": "sign_in_success"},
        {"type": "provider_error"},
        {"userId": str(uuid4())},
        {"visitorId": str(uuid4())},
        {"ts": "2026-11-09"},
        {"props": {"transcript": CANARY}},
        {"props": {"count": 1}},
        {"type": CANARY},
        {"eventId": CANARY},
        {"schemaVersion": True},
        {"interviewId": str(uuid4())},
    ],
)
def test_unknown_props_content_and_authoritative_events_rejected(
    boundary: tuple[TestClient, RecordingStore, AuthService],
    change: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, store, _ = boundary
    with client:
        response = client.post("/api/events", json=payload() | change)
    assert response.status_code == 400 and not store.calls
    assert CANARY not in response.text + caplog.text


def test_duplicate_json_oversize_origin_and_failures_never_leak_input(
    boundary: tuple[TestClient, RecordingStore, AuthService],
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, store, _ = boundary
    with client:
        raw = json.dumps(payload())
        for body in (raw[:-1] + ', "type":"visit"}', raw + " " * 4097):
            response = client.post(
                "/api/events", content=body, headers={"Content-Type": "application/json"}
            )
            assert 400 <= response.status_code < 500
        assert (
            client.post(
                "/api/events", json=payload(), headers={"Origin": "https://other.invalid"}
            ).status_code
            == 403
        )
        assert client.post("/api/events?content=" + CANARY, json=payload()).status_code == 400
        assert not store.calls
        store.fail = True
        response = client.post("/api/events", json=payload())
        assert response.status_code == 503
    assert CANARY not in response.text + caplog.text


def test_user_identity_comes_only_from_authenticated_session(
    boundary: tuple[TestClient, RecordingStore, AuthService],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, store, auth = boundary
    owner = uuid4()
    with client:
        report = payload("report_viewed") | {"interviewId": str(uuid4())}
        assert client.post("/api/events", json=report).status_code == 401
        monkeypatch.setattr(auth, "current", lambda _cookie: AuthPrincipal(owner, "1" * 64))
        assert client.post("/api/events", json=report).status_code == 200
    assert store.calls[-1][1] == owner


def test_public_event_rate_limit_is_content_free_and_cookie_changes_cannot_reset_it(
    boundary: tuple[TestClient, RecordingStore, AuthService],
) -> None:
    client, store, _ = boundary
    with client:
        for _ in range(60):
            client.cookies.clear()
            assert client.post("/api/events", json=payload()).status_code == 200
        response = client.post("/api/events", json=payload())
    assert response.status_code == 429 and response.json() == {"code": "rate_limited"}
    assert response.headers["Retry-After"] == "60" and len(store.calls) == 60


def test_real_database_visitor_to_authenticated_linkage(postgres_engine: Engine) -> None:
    settings = WebSettings.from_environment(ENV)
    auth = AuthService(AuthPolicy(lambda: settings), AuthStore(postgres_engine))
    analytics = AnalyticsService(AnalyticsStore(postgres_engine), settings)
    with client_for(auth, analytics) as client:
        assert client.post("/api/events", json=payload()).status_code == 200
        code = derive_code(EMAIL, SecretStr(ENV["PILOT_CODE_SECRET"]), 1)
        assert client.post("/api/auth/code", json={"email": EMAIL, "code": code}).status_code == 200
        assert client.post("/api/events", json=payload("setup_started")).status_code == 200
        assert client.post("/api/events", json=payload("setup_started")).status_code == 200
    with postgres_engine.connect() as connection:
        rows = list(connection.execute(sa.select(events)).mappings())
    assert {row["type"] for row in rows} == {
        "visit",
        "sign_in_attempt",
        "sign_in_success",
        "setup_started",
    }
    assert len(rows) == 4 and len({row["user_id"] for row in rows}) == 1
    assert all(row["user_id"] is not None for row in rows)
    assert EMAIL not in repr(rows) and code not in repr(rows)
