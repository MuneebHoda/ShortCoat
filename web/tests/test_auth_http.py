"""Actual auth HTTP wiring and explicit settings, with disposable PostgreSQL."""

import asyncio
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from http.cookies import SimpleCookie
from pathlib import Path
from typing import cast

import pytest
import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.cookies import SESSION_COOKIE, SESSION_SECONDS
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.db.auth_schema import auth_sessions
from matchwise_web.db.schema import users
from matchwise_web.interview.ports import Principal
from matchwise_web.main import create_app
from pydantic import SecretStr
from sqlalchemy import Engine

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
_NOW = datetime(2026, 11, 5, tzinfo=UTC)


def _service(engine: Engine) -> AuthService:
    settings = WebSettings.from_environment(_ENV)
    return AuthService(
        AuthPolicy(lambda: settings), AuthStore(engine, lambda: _NOW), clock=lambda: _NOW
    )


def _client(service: AuthService) -> TestClient:
    return TestClient(
        create_app(
            environ={"MOCK_MODE": "true"},
            instruction_root=Path("instruction-sets"),
            auth_service_factory=lambda _settings: service,
        ),
        base_url=_ORIGIN,
    )


def _code() -> str:
    return derive_code(_EMAIL, SecretStr(_ENV["PILOT_CODE_SECRET"]), 1)


def test_real_auth_http_flow_delivers_only_the_cookie_and_public_flags(
    postgres_engine: Engine,
) -> None:
    service = _service(postgres_engine)
    with _client(service) as client:
        assert client.get("/api/auth/me").status_code == 401
        result = client.post(
            "/api/auth/code", headers={"Origin": _ORIGIN}, json={"email": _EMAIL, "code": _code()}
        )
        assert result.status_code == 200
        assert result.json() == {"authenticated": True, "isAdmin": False}
        cookie = result.headers.get_list("set-cookie")[0]
        assert SESSION_COOKIE in cookie
        assert f"Max-Age={SESSION_SECONDS}" in cookie
        assert parsedate_to_datetime(SimpleCookie(cookie)[SESSION_COOKIE]["expires"]) == (
            _NOW + timedelta(seconds=SESSION_SECONDS)
        )
        assert "Secure" in cookie and "HttpOnly" in cookie
        assert "SameSite=lax" in cookie and "Path=/" in cookie and "Domain=" not in cookie
        assert client.get("/api/auth/me").json() == {"authenticated": True, "isAdmin": False}
        assert cast(FastAPI, client.app).state.interview_service is None
        with postgres_engine.connect() as connection:
            assert (
                connection.execute(sa.select(sa.func.count()).select_from(users)).scalar_one() == 1
            )
            assert (
                connection.execute(
                    sa.select(sa.func.count()).select_from(auth_sessions)
                ).scalar_one()
                == 1
            )
        ended = client.post("/api/auth/logout", headers={"Origin": _ORIGIN})
        assert ended.status_code == 200
        assert ended.json() == {"authenticated": False, "isAdmin": False}
        assert "Max-Age=0" in ended.headers["set-cookie"]
        assert client.get("/api/auth/me").status_code == 401


def test_default_factory_uses_real_configured_database_and_never_migrates(
    postgres_engine: Engine,
) -> None:
    environ = _ENV | {
        "DATABASE_URL": postgres_engine.url.set(drivername="postgresql").render_as_string(
            hide_password=False
        )
    }
    with TestClient(create_app(environ=environ), base_url=_ORIGIN) as client:
        assert client.get("/api/health").status_code == 200
        assert isinstance(cast(FastAPI, client.app).state.auth_service, AuthService)
        signed = client.post(
            "/api/auth/code", headers={"Origin": _ORIGIN}, json={"email": _EMAIL, "code": _code()}
        )
        assert signed.status_code == 200
        with postgres_engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE auth_sessions")
        assert client.get("/api/auth/me").status_code == 503
        assert client.post("/api/auth/logout", headers={"Origin": _ORIGIN}).status_code == 503
        assert client.get("/api/health").status_code == 200


@pytest.mark.parametrize("mode", ["code", "email_link"])
def test_missing_auth_dependencies_and_disabled_mode_remain_unavailable(mode: str) -> None:
    with TestClient(
        create_app(environ={"MOCK_MODE": "true", "AUTH_MODE": mode}), base_url=_ORIGIN
    ) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/config").status_code == 200
        assert client.get("/api/auth/me").status_code == 503
        assert (
            client.post(
                "/api/auth/code",
                headers={"Origin": _ORIGIN},
                json={"email": _EMAIL, "code": _code()},
            ).status_code
            == 503
        )
        response = client.post("/api/auth/logout", headers={"Origin": _ORIGIN})
        assert response.status_code == 503 and "Max-Age=0" in response.headers["set-cookie"]


@pytest.mark.parametrize(
    "body,content_type",
    [
        (
            b'{"email":"student@example.invalid","code":"AAAA-AAAA","email":"other"}',
            "application/json",
        ),
        (b"{}", "text/plain"),
        (b"x" * 2049, "application/json"),
        (b'{"email":"student@example.invalid","code":1}', "application/json"),
        (
            b'{"email":"student@example.invalid","code":"AAAA-AAAA","isAdmin":true}',
            "application/json",
        ),
    ],
)
def test_http_boundary_rejects_invalid_content_without_echo(
    postgres_engine: Engine, body: bytes, content_type: str
) -> None:
    with _client(_service(postgres_engine)) as client:
        response = client.post(
            "/api/auth/code",
            headers={"Origin": _ORIGIN, "Content-Type": content_type},
            content=body,
        )
        assert response.status_code == 400
        assert _EMAIL not in response.text and "AAAA-AAAA" not in response.text
        assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("path", ["/api/auth/code", "/api/auth/me", "/api/auth/logout"])
def test_credentials_cannot_be_supplied_in_query_parameters(
    postgres_engine: Engine, path: str
) -> None:
    with _client(_service(postgres_engine)) as client:
        if path.endswith("me"):
            response = client.get(path + "?code=synthetic-canary")
        else:
            response = client.post(
                path + "?code=synthetic-canary", headers={"Origin": _ORIGIN}, json={}
            )
        assert response.status_code == 400
        assert "synthetic-canary" not in response.text


def test_interview_identity_adapter_uses_only_the_verified_session(postgres_engine: Engine) -> None:
    service = _service(postgres_engine)
    with _client(service) as client:
        response = client.post(
            "/api/auth/code", headers={"Origin": _ORIGIN}, json={"email": _EMAIL, "code": _code()}
        )
        assert response.status_code == 200
        value = client.cookies[SESSION_COOKIE]
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/synthetic-protected",
                "scheme": "https",
                "headers": [
                    (b"host", b"shortcoat.test"),
                    (b"cookie", f"{SESSION_COOKIE}={value}".encode()),
                    (b"x-user-id", b"forged-user"),
                ],
            }
        )
        principal = asyncio.run(service.authenticate(request))
        assert isinstance(principal, Principal) and principal.user_id != "forged-user"
        with postgres_engine.connect() as connection:
            assert principal.user_id == str(connection.execute(sa.select(users.c.id)).scalar_one())


def test_ambient_slowapi_flags_cannot_disable_postgres_auth_throttling(
    postgres_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RATELIMIT_ENABLED", "false")
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "memory://")
    monkeypatch.setenv("RATELIMIT_STORAGE_URL", "memory://")
    monkeypatch.setenv("RATELIMIT_IN_MEMORY_FALLBACK_ENABLED", "true")
    monkeypatch.setenv("RATELIMIT_IN_MEMORY_FALLBACK", "1000/minute")
    monkeypatch.setenv("RATELIMIT_SWALLOW_ERRORS", "true")
    service = _service(postgres_engine)
    with _client(service) as client:
        for _ in range(5):
            response = client.post(
                "/api/auth/code",
                headers={"Origin": _ORIGIN},
                json={"email": _EMAIL, "code": "0000-0000"},
            )
            assert response.status_code == 401
        assert (
            client.post(
                "/api/auth/code",
                headers={"Origin": _ORIGIN},
                json={"email": _EMAIL, "code": _code()},
            ).status_code
            == 429
        )
    assert service.throttle.limiter.limiter.storage.check()


@pytest.mark.parametrize("suffix", ["?", "#", ":0", ":"])
def test_malformed_origin_components_are_rejected_before_authentication(
    postgres_engine: Engine, suffix: str
) -> None:
    with _client(_service(postgres_engine)) as client:
        response = client.post(
            "/api/auth/code",
            headers={"Origin": _ORIGIN + suffix},
            json={"email": _EMAIL, "code": _code()},
        )
        assert response.status_code == 403
        with postgres_engine.connect() as connection:
            assert (
                connection.execute(sa.select(sa.func.count()).select_from(users)).scalar_one() == 0
            )
            assert (
                connection.execute(
                    sa.select(sa.func.count()).select_from(auth_sessions)
                ).scalar_one()
                == 0
            )


def test_invalid_admin_configuration_never_commits_a_user_or_session(
    postgres_engine: Engine,
) -> None:
    settings = WebSettings.from_environment(_ENV | {"ADMIN_EMAILS": "not-an-email"})
    service = AuthService(AuthPolicy(lambda: settings), AuthStore(postgres_engine))
    with _client(service) as client:
        response = client.post(
            "/api/auth/code", headers={"Origin": _ORIGIN}, json={"email": _EMAIL, "code": _code()}
        )
        assert response.status_code == 503
        assert not any(SESSION_COOKIE in value for value in response.headers.get_list("set-cookie"))
        with postgres_engine.connect() as connection:
            assert (
                connection.execute(sa.select(sa.func.count()).select_from(users)).scalar_one() == 0
            )
            assert (
                connection.execute(
                    sa.select(sa.func.count()).select_from(auth_sessions)
                ).scalar_one()
                == 0
            )


def test_malformed_credential_json_still_consumes_the_signed_visitor_budget(
    postgres_engine: Engine,
) -> None:
    with _client(_service(postgres_engine)) as client:
        for _ in range(5):
            response = client.post(
                "/api/auth/code",
                headers={"Origin": _ORIGIN, "Content-Type": "application/json"},
                content=b'{"email":"student@example.invalid","code":false}',
            )
            assert response.status_code == 400
        rejected = client.post(
            "/api/auth/code",
            headers={"Origin": _ORIGIN, "Content-Type": "application/json"},
            content=b'{"email":"student@example.invalid","code":false}',
        )
        assert rejected.status_code == 429
        with postgres_engine.connect() as connection:
            assert (
                connection.execute(sa.select(sa.func.count()).select_from(users)).scalar_one() == 0
            )
            assert (
                connection.execute(
                    sa.select(sa.func.count()).select_from(auth_sessions)
                ).scalar_one()
                == 0
            )
