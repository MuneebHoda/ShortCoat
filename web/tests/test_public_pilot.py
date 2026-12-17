"""Exercise same-host entry rules against the real handlers using a synthetic session store."""

from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from typing import cast
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from matchwise_web.auth.cookies import SESSION_COOKIE
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthPrincipal, AuthStore
from matchwise_web.main import create_app
from pydantic import SecretStr

HOST = "pilot.example.test"
ORIGIN = f"https://{HOST}"
PROBE = SecretStr(sha256(b"synthetic operator").hexdigest())
OPERATOR = "Bearer " + PROBE.get_secret_value()
WORKER = "Bearer synthetic-worker"
STUDENT = "student@example.test"
STAFF = "staff@example.test"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    pages = tmp_path / "public-site"
    pages.mkdir()
    for name in ("index.html", "privacy.html", "site.css", "practice.svg", "favicon.svg"):
        (pages / name).write_text("synthetic")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/index-AbCd1234.js").write_text("")
    (tmp_path / "index.html").write_text('<script src="/assets/index-AbCd1234.js"></script>')
    app = create_app(
        public_pilot=(HOST, PROBE),
        frontend_root=tmp_path,
        environ={
            "MOCK_MODE": "true",
            "PUBLIC_ORIGIN": ORIGIN,
            "AGENT_SHARED_SECRET": WORKER.removeprefix("Bearer "),
            "SESSION_SECRET": "synthetic-session",
            "EMAIL_HASH_SECRET": "synthetic-hash",
            "PILOT_CODE_SECRET": "synthetic-code",
            "PILOT_ALLOWED_EMAILS": f"{STUDENT},{STAFF}",
            "ADMIN_EMAILS": STAFF,
        },
        auth_service_factory=lambda settings: AuthService(
            AuthPolicy(lambda: settings), Mock(spec=AuthStore)
        ),
    )
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as browser:
        yield browser


def test_public_documents_and_login_dependencies(client: TestClient) -> None:
    for path in (
        "/",
        "/privacy.html",
        "/site.css",
        "/practice.svg",
        "/favicon.svg",
        "/sign-in",
        "/admin",
        "/assets/index-AbCd1234.js",
    ):
        for method in ("GET", "HEAD"):
            assert client.request(method, path).status_code == 200
    assert client.get("/api/config").status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/admin/admission").status_code == 401
    assert client.get("/api/allowance").status_code == 401
    assert (
        client.post("/api/auth/code", headers={"Origin": "https://wrong.test"}).status_code == 403
    )


def test_deny_unlisted_routes_methods_and_untrusted_hosts(client: TestClient) -> None:
    for method, path in (
        ("POST", "/"),
        ("GET", "/api/auth/code"),
        ("GET", "/api/new"),
        ("POST", "/internal/other"),
        ("GET", "/api/dev/audio/start"),
    ):
        assert client.request(method, path).status_code == 404
    for headers in ([("Host", "other.test"), ("X-Forwarded-Host", HOST)], [("Host", HOST)] * 2):
        assert client.get("/", headers=headers).status_code == 403
    assert client.get("/sign-in", headers={"Authorization": OPERATOR}).status_code == 403


def test_document_access_rechecks_current_session_and_role(client: TestClient) -> None:
    state = cast(FastAPI, client.app).state
    auth: AuthService = state.auth_service
    store = cast(Mock, auth.store)
    paths = (
        "/privacy",
        "/setup",
        "/setup/documents",
        "/setup/cv-review",
        "/setup/device-check",
        "/interview",
        "/report",
        "/coming-soon",
        "/error",
    )
    for path in paths:
        response = client.get(path + "?return_to=synthetic")
        assert response.status_code == 303 and response.headers["location"] == "/sign-in"
        assert response.headers["cache-control"] == "no-store"
    client.cookies.set(SESSION_COOKIE, auth.codec().new_session().value.get_secret_value())
    store.authenticate.return_value = AuthPrincipal(uuid4(), auth.policy.email_hash(STUDENT))
    for path in paths:
        assert client.get(path).status_code == 200
    assert client.get("/admin").status_code == 403
    assert client.get("/api/admin/admission").status_code == 403
    store.authenticate.return_value = AuthPrincipal(uuid4(), auth.policy.email_hash(STAFF))
    assert client.get("/admin").status_code == 200
    assert client.head("/interview").status_code == 403
    assert client.get("/api/allowance").status_code == 403
    store.authenticate.return_value = None
    assert client.get("/interview").status_code == 303
    state.auth_service = None
    assert client.get("/setup").status_code == 503


def test_health_and_worker_credentials_are_not_interchangeable(client: TestClient) -> None:
    health = "/api/health"
    assert client.get(health, headers={"Authorization": OPERATOR}).status_code == 200
    assert client.get(health, headers={"Authorization": WORKER}).status_code == 401
    uid = uuid4()
    for path in (
        "/internal/interview-context",
        "/internal/events",
        *(f"/internal/interviews/{uid}/{event}" for event in ("progress", "end", "usage")),
    ):
        for credential in (OPERATOR, "Bearer invalid"):
            assert client.post(path, headers={"Authorization": credential}).status_code == 401
        # Only the correct service credential reaches payload validation.
        assert client.post(path, headers={"Authorization": WORKER}, json={}).status_code == 400


@pytest.mark.parametrize("method,path", [("GET", "/api/health"), ("POST", "/internal/events")])
def test_service_routes_reject_browser_or_ambiguous_requests(
    client: TestClient, method: str, path: str
) -> None:
    credential = OPERATOR if method == "GET" else WORKER
    auth = ("Authorization", credential)
    for extra in (auth, ("Origin", ORIGIN), ("Cookie", "synthetic=1"), ("Sec-Fetch-Mode", "cors")):
        assert client.request(method, path, headers=[auth, extra]).status_code == 401
    assert client.request(method, path).status_code == 401
    assert client.request(method, path + "?unexpected=1", headers=[auth]).status_code == 401
