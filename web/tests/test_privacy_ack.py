"""Privacy notice acknowledgement (#114) against disposable PostgreSQL.

Metadata only (account, notice version, time); once per version; setup creation and
interview start are refused before the current version is accepted.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from live_fixtures import make_instructions
from matchwise_web import privacy
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.cv.service import CvService, OwnedSetup
from matchwise_web.cv.store import SetupStore
from matchwise_web.db.schema import privacy_acknowledgements, users
from matchwise_web.main import create_app
from matchwise_web.privacy import store as privacy_store
from matchwise_web.privacy.store import PrivacyError, PrivacyStore
from sqlalchemy import Engine
from test_cv_http import _ENV, _ORIGIN, Clock, Harness, MockPlanner

pytest_plugins = ["postgres_fixtures"]

_ORIGIN_HEADERS = {"Origin": _ORIGIN}


@pytest.fixture
def harness(postgres_engine: Engine, tmp_path: Path) -> Iterator[Harness]:
    clock, planner = Clock(), MockPlanner()
    settings = WebSettings.from_environment(_ENV)
    auth = AuthService(
        AuthPolicy(lambda: settings),
        AuthStore(postgres_engine, lambda: clock.wall),
        clock=lambda: clock.wall,
    )
    service = CvService(planner, store=SetupStore[OwnedSetup](clock.now))
    make_instructions(tmp_path)
    app = create_app(
        environ=_ENV,
        instruction_root=tmp_path / "pack",
        auth_service_factory=lambda _settings: auth,
        cv_service_factory=lambda _settings: service,
        privacy_store_factory=lambda _settings: PrivacyStore(postgres_engine),
    )
    with TestClient(app, base_url=_ORIGIN) as client:
        yield Harness(client, app, auth, service, planner, postgres_engine, clock)


def acknowledge(client: TestClient, version: int = 1) -> tuple[int, dict[str, object]]:
    response = client.post(
        "/api/privacy/acknowledge",
        headers=_ORIGIN_HEADERS,
        json={"schemaVersion": 1, "noticeVersion": version},
    )
    return response.status_code, response.json()


def test_acknowledgement_is_stored_once_per_version_as_metadata_only(harness: Harness) -> None:
    harness.login()
    client = harness.client
    status = client.get("/api/privacy", headers=_ORIGIN_HEADERS)
    assert status.status_code == 200 and status.headers["cache-control"] == "no-store"
    assert status.json() == {"schemaVersion": 1, "noticeVersion": 1, "acknowledged": False}
    assert acknowledge(client) == (
        200,
        {"schemaVersion": 1, "noticeVersion": 1, "acknowledged": True},
    )
    with harness.engine.connect() as connection:
        first = connection.execute(sa.select(privacy_acknowledgements)).mappings().one()
    # Repeating it is idempotent and keeps the first time.
    assert acknowledge(client)[0] == 200
    with harness.engine.connect() as connection:
        rows = connection.execute(sa.select(privacy_acknowledgements)).mappings().all()
        owner = connection.execute(sa.select(users.c.id)).scalar_one()
    assert len(rows) == 1 and rows[0] == first
    assert set(rows[0]) == {"user_id", "notice_version", "acknowledged_at"}
    assert rows[0]["user_id"] == owner and rows[0]["notice_version"] == 1
    assert client.get("/api/privacy", headers=_ORIGIN_HEADERS).json()["acknowledged"] is True


def test_a_new_notice_version_prompts_again(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness.login()
    assert acknowledge(harness.client)[0] == 200
    monkeypatch.setattr(privacy_store, "NOTICE_VERSION", 2)
    monkeypatch.setattr(privacy, "NOTICE_VERSION", 2)
    store = PrivacyStore(harness.engine)
    with harness.engine.connect() as connection:
        owner = connection.execute(sa.select(users.c.id)).scalar_one()
    assert store.acknowledged(owner) is False
    assert store.status(owner) == {"schemaVersion": 1, "noticeVersion": 2, "acknowledged": False}
    with pytest.raises(PrivacyError, match="conflict"):
        store.acknowledge(owner, 1)
    assert store.acknowledge(owner, 2)["acknowledged"] is True
    assert store.acknowledged(owner) is True


@pytest.mark.parametrize(
    ("headers", "body", "status"),
    [
        (_ORIGIN_HEADERS, {"schemaVersion": 1, "noticeVersion": 2}, 409),
        (_ORIGIN_HEADERS, {"schemaVersion": 1, "noticeVersion": 1, "extra": True}, 400),
        (_ORIGIN_HEADERS, {"schemaVersion": 2, "noticeVersion": 1}, 400),
        (_ORIGIN_HEADERS, {"schemaVersion": 1, "noticeVersion": "1"}, 400),
        ({"Origin": "https://attacker.example"}, {"schemaVersion": 1, "noticeVersion": 1}, 403),
    ],
)
def test_invalid_acknowledgements_are_refused_without_storage(
    harness: Harness, headers: dict[str, str], body: dict[str, object], status: int
) -> None:
    harness.login()
    response = harness.client.post("/api/privacy/acknowledge", headers=headers, json=body)
    assert response.status_code == status
    with harness.engine.connect() as connection:
        assert connection.execute(sa.select(privacy_acknowledgements)).first() is None


def test_signed_out_and_oversized_requests_are_refused(harness: Harness) -> None:
    assert harness.client.get("/api/privacy", headers=_ORIGIN_HEADERS).status_code == 401
    harness.login()
    response = harness.client.post(
        "/api/privacy/acknowledge",
        headers=_ORIGIN_HEADERS | {"Content-Type": "application/json"},
        content=b'{"schemaVersion":1,"noticeVersion":1,"pad":"' + b"x" * 1024 + b'"}',
    )
    assert response.status_code in {400, 413}
    with harness.engine.connect() as connection:
        assert connection.execute(sa.select(privacy_acknowledgements)).first() is None


def test_setup_and_start_are_refused_before_acceptance(harness: Harness) -> None:
    harness.login()
    client = harness.client
    for path, body in (
        ("/api/cv/parse", {"personalStatementText": "Synthetic statement."}),
        ("/api/interview/start", {"not": "even valid"}),
    ):
        response = client.post(path, headers=_ORIGIN_HEADERS, json=body)
        assert response.status_code == 403, path
        assert response.json()["code"] == "privacy_acknowledgement_required"
    # Refused before any document was read or planned.
    assert harness.planner.inputs == []
    assert acknowledge(client)[0] == 200
    assert (
        client.post(
            "/api/cv/parse", headers=_ORIGIN_HEADERS, json={"personalStatementText": "Synthetic."}
        ).status_code
        != 403
    )
    start = client.post("/api/interview/start", headers=_ORIGIN_HEADERS, json={})
    assert start.status_code != 403


def test_without_a_session_the_routes_keep_their_own_answers(harness: Harness) -> None:
    assert harness.client.post("/api/cv/parse", headers=_ORIGIN_HEADERS, json={}).status_code == 401
    # This app has no interview service, so start answers its own 503, never the gate's 403.
    start = harness.client.post("/api/interview/start", headers=_ORIGIN_HEADERS, json={})
    assert start.status_code != 403


def test_a_missing_store_fails_closed(harness: Harness) -> None:
    harness.login()
    harness.app.state.privacy_store = None
    response = harness.client.post("/api/interview/start", headers=_ORIGIN_HEADERS, json={})
    assert response.status_code == 403
    assert harness.client.get("/api/privacy", headers=_ORIGIN_HEADERS).status_code == 503


def test_acknowledgement_time_comes_from_the_server_clock(harness: Harness) -> None:
    harness.login()
    with harness.engine.connect() as connection:
        owner = connection.execute(sa.select(users.c.id)).scalar_one()
    fixed = datetime(2026, 11, 12, 12, tzinfo=UTC)
    PrivacyStore(harness.engine, clock=lambda: fixed).acknowledge(owner, 1)
    with harness.engine.connect() as connection:
        stored = connection.execute(sa.select(privacy_acknowledgements)).mappings().one()
    assert stored["acknowledged_at"] == fixed
    assert isinstance(stored["user_id"], UUID)
