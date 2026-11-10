"""Independent HTTP journeys through real PostgreSQL-backed pilot authentication."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import TYPE_CHECKING
from uuid import uuid4

import httpx2
import pytest
import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.cookies import (
    SESSION_COOKIE,
    SESSION_SECONDS,
    VISITOR_COOKIE,
    VISITOR_PROOF_COOKIE,
)
from matchwise_web.auth.errors import AuthError
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.db import create_metadata_engine
from matchwise_web.main import create_app
from pydantic import SecretStr
from sqlalchemy import Engine

if TYPE_CHECKING:
    from postgres_fixtures import PostgresServer

pytest_plugins = ["postgres_fixtures"]
_ORIGIN = "https://auth.example.invalid"
_EMAIL = "student@example.invalid"
_ADMIN = "admin@example.invalid"
_PILOT_SECRET = "synthetic-pilot-secret-for-tests"
_SESSION_SECRET = "synthetic-session-signing-canary-for-security-tests"
_EMAIL_HASH_SECRET = "synthetic-email-hash-canary-for-security-tests"


@dataclass
class Clock:
    instant: datetime = datetime(2026, 11, 5, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.instant

    def advance(self, seconds: int) -> None:
        self.instant += timedelta(seconds=seconds)


def _environment(engine: Engine) -> dict[str, str]:
    invitees = [_EMAIL, _ADMIN, *(f"student{index}@example.invalid" for index in range(8))]
    return {
        "APP_ENV": "development",
        "MOCK_MODE": "true",
        "AVATAR_MODE": "none",
        "DATABASE_URL": engine.url.set(drivername="postgresql").render_as_string(
            hide_password=False
        ),
        "SESSION_SECRET": _SESSION_SECRET,
        "EMAIL_HASH_SECRET": _EMAIL_HASH_SECRET,
        "PILOT_CODE_SECRET": _PILOT_SECRET,
        "PILOT_CODE_VERSION": "1",
        "PILOT_ALLOWED_EMAILS": ",".join(invitees),
        "ADMIN_EMAILS": _ADMIN,
    }


def _application(
    engine: Engine, clock: Clock, environment: dict[str, str] | None = None
) -> tuple[FastAPI, list[AuthService], dict[str, str]]:
    configured = environment if environment is not None else _environment(engine)
    services: list[AuthService] = []

    def factory(_settings: WebSettings) -> AuthService:
        service = AuthService(
            AuthPolicy(lambda: WebSettings.from_environment(configured)),
            AuthStore(engine, clock=clock),
        )
        services.append(service)
        return service

    application = create_app(environ=configured, auth_service_factory=factory)

    # A test-only consumer exercises the real privilege boundary without adding a dashboard.
    @application.get("/_synthetic/admin")
    async def privileged(request: Request) -> JSONResponse:
        try:
            await services[-1].require_admin(request)
        except AuthError:
            return JSONResponse({"authorized": False}, status_code=403)
        return JSONResponse({"authorized": True})

    return application, services, configured


def _login(
    client: TestClient,
    *,
    email: str = _EMAIL,
    code: str | None = None,
    headers: dict[str, str] | None = None,
) -> httpx2.Response:
    return client.post(
        "/api/auth/code",
        json={
            "email": email,
            "code": code if code is not None else derive_code(email, SecretStr(_PILOT_SECRET), 1),
        },
        headers={"Origin": _ORIGIN, **(headers or {})},
    )


def _cookie(client: TestClient) -> str:
    value = client.cookies.get(SESSION_COOKIE)
    assert value is not None
    return value


def _me(client: TestClient, cookie: str) -> httpx2.Response:
    return client.get("/api/auth/me", headers={"Cookie": f"{SESSION_COOKIE}={cookie}"})


def _database_rows(engine: Engine) -> tuple[str, list[str]]:
    rows: list[dict[str, object]] = []
    digests: list[str] = []
    # This test's introspection must not itself print secret-derived result rows.
    logger = logging.getLogger("sqlalchemy.engine")
    previous = logger.level
    logger.setLevel(logging.WARNING)
    try:
        with engine.connect() as connection:
            for name in sa.inspect(connection).get_table_names():
                table = sa.Table(name, sa.MetaData(), autoload_with=connection)
                for row in connection.execute(sa.select(table)).mappings():
                    item = dict(row)
                    rows.append(item)
                    if name == "auth_sessions":
                        digests.append(str(item["credential_digest"]))
    finally:
        logger.setLevel(previous)
    return json.dumps(rows, default=str), digests


def test_real_http_sessions_revoke_independently_and_survive_application_restart(
    postgres_engine: Engine,
    postgres_server: "PostgresServer",
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = Clock()
    application, _, configured = _application(postgres_engine, clock)
    captured: list[str] = []
    with TestClient(application, base_url=_ORIGIN) as client:
        assert _login(client).status_code == 200
        first = _cookie(client)
        assert _login(client, email="  STUDENT@EXAMPLE.INVALID  ").status_code == 200
        second = _cookie(client)
        assert first != second
        assert _me(client, first).json() == {"authenticated": True, "isAdmin": False}
        assert _me(client, second).status_code == 200
        logged_out = client.post(
            "/api/auth/logout", headers={"Origin": _ORIGIN, "Cookie": f"{SESSION_COOKIE}={first}"}
        )
        assert logged_out.status_code == 200
        assert "Max-Age=0" in logged_out.headers["set-cookie"]
        assert _me(client, first).status_code == 401
        assert _me(client, second).status_code == 200
        assert (
            client.post(
                "/api/auth/logout",
                headers={"Origin": _ORIGIN, "Cookie": f"{SESSION_COOKIE}={first}"},
            ).status_code
            == 200
        )
        captured.extend([logged_out.text, str(logged_out.url)])

    restarted, _, _ = _application(postgres_engine, clock, configured)
    with TestClient(restarted, base_url=_ORIGIN) as client:
        revoked, independent = _me(client, first), _me(client, second)
        assert revoked.status_code == 401 and independent.status_code == 200
        assert client.get("/api/config").status_code == 200
        # Auth alone cannot activate #31's missing allowance/setup production path.
        assert (
            client.post("/api/interview/start", json={}, headers={"Origin": _ORIGIN}).status_code
            == 503
        )
        captured.extend([revoked.text, independent.text, str(independent.url)])

    stored, digests = _database_rows(postgres_engine)
    values = [
        _EMAIL,
        _PILOT_SECRET,
        _SESSION_SECRET,
        _EMAIL_HASH_SECRET,
        derive_code(_EMAIL, SecretStr(_PILOT_SECRET), 1),
        first,
        second,
        *first.split(".")[1:],
        *second.split(".")[1:],
    ]
    for private in values:
        assert private not in stored and private not in caplog.text
        assert all(private not in text for text in captured)
        assert private not in postgres_server.logs()
    for digest in digests:
        assert digest not in caplog.text and all(digest not in text for text in captured)


def test_current_admin_eligibility_is_rechecked_without_trusting_client_flags(
    postgres_engine: Engine,
) -> None:
    application, _, configured = _application(postgres_engine, Clock())
    with TestClient(application, base_url=_ORIGIN) as client:
        assert _login(client).status_code == 200
        assert client.get("/_synthetic/admin", headers={"x-admin": "true"}).status_code == 403
        forged = client.post(
            "/api/auth/code",
            json={"email": _EMAIL, "code": "AAAA-AAAA", "isAdmin": True},
            headers={"Origin": _ORIGIN},
        )
        assert forged.status_code in {400, 401}
        assert _login(client, email=_ADMIN).status_code == 200
        assert client.get("/_synthetic/admin").status_code == 200
        configured["ADMIN_EMAILS"] = _EMAIL
        assert client.get("/_synthetic/admin").status_code == 403
        assert client.get("/api/auth/me").status_code == 200


def test_concurrent_first_http_sign_ins_normalize_to_one_identity_and_two_sessions(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    first_app, _, _ = _application(postgres_engine, clock)
    second_app, _, _ = _application(postgres_engine, clock)
    barrier = Barrier(2)
    with (
        TestClient(first_app, base_url=_ORIGIN) as first,
        TestClient(second_app, base_url=_ORIGIN) as second,
    ):

        def sign_in(client: TestClient, email: str) -> tuple[int, str]:
            barrier.wait(timeout=5)
            response = _login(client, email=email)
            return response.status_code, _cookie(client)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(sign_in, first, "  STUDENT@EXAMPLE.INVALID  "),
                executor.submit(sign_in, second, _EMAIL),
            ]
            results = [future.result(timeout=15) for future in futures]
        assert [status for status, _cookie_value in results] == [200, 200]
        assert results[0][1] != results[1][1]
    with postgres_engine.connect() as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM users")).scalar_one() == 1
        assert connection.execute(sa.text("SELECT count(*) FROM auth_sessions")).scalar_one() == 2


def test_session_expiry_has_an_exact_boundary_and_is_not_refreshed_by_me(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    application, _, _ = _application(postgres_engine, clock)
    with TestClient(application, base_url=_ORIGIN) as client:
        assert _login(client).status_code == 200
        cookie = _cookie(client)
        clock.advance(SESSION_SECONDS - 1)
        valid = _me(client, cookie)
        assert valid.status_code == 200
        assert not any(SESSION_COOKIE in value for value in valid.headers.get_list("set-cookie"))
        clock.advance(1)
        assert _me(client, cookie).status_code == 401


@pytest.mark.parametrize("origin", [None, "null", "https://evil.example.invalid", _ORIGIN + "/"])
def test_invalid_origin_logout_clears_cookie_without_revoking_a_copied_session(
    postgres_engine: Engine,
    origin: str | None,
) -> None:
    application, _, _ = _application(postgres_engine, Clock())
    with TestClient(application, base_url=_ORIGIN) as client:
        assert _login(client).status_code == 200
        cookie = _cookie(client)
        response = client.post(
            "/api/auth/logout", headers={} if origin is None else {"Origin": origin}
        )
        assert response.status_code in {400, 403}
        assert "Max-Age=0" in response.headers["set-cookie"]
        assert _me(client, cookie).status_code == 200


def test_malformed_logout_clears_cookie_but_does_not_mutate_verified_session(
    postgres_engine: Engine,
) -> None:
    application, _, _ = _application(postgres_engine, Clock())
    with TestClient(application, base_url=_ORIGIN) as client:
        assert _login(client).status_code == 200
        cookie = _cookie(client)
        response = client.post(
            "/api/auth/logout",
            content=b'{"userId":"forged"}',
            headers={"Origin": _ORIGIN, "Content-Type": "application/json"},
        )
        assert response.status_code == 400 and "Max-Age=0" in response.headers["set-cookie"]
        assert _me(client, cookie).status_code == 200


def test_email_quota_survives_missing_and_forged_visitor_identifiers(
    postgres_engine: Engine,
) -> None:
    application, _, _ = _application(postgres_engine, Clock())
    with TestClient(application, base_url=_ORIGIN) as client:
        for _ in range(5):
            client.cookies.clear()
            assert (
                _login(
                    client,
                    code="AAAA-AAAA",
                    headers={
                        "Cookie": f"{VISITOR_COOKIE}={uuid4()}; {VISITOR_PROOF_COOKIE}=forged"
                    },
                ).status_code
                == 401
            )
        client.cookies.clear()
        assert _login(client).status_code == 429


def test_forwarded_client_headers_cannot_reset_or_split_sign_in_quotas(
    postgres_engine: Engine,
) -> None:
    # Issue #37: quotas key on the signed visitor proof and email hash, never on
    # client-supplied address headers, so rotating them earns no extra attempts.
    application, _, _ = _application(postgres_engine, Clock())
    with TestClient(application, base_url=_ORIGIN) as client:
        for index in range(5):
            spoofed = f"198.51.100.{index}"
            forged = {
                "X-Forwarded-For": spoofed,
                "X-Real-IP": spoofed,
                "Forwarded": f"for={spoofed}",
            }
            assert _login(client, code="AAAA-AAAA", headers=forged).status_code == 401
        assert _login(client, headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 429


def test_visitor_quota_is_independent_of_email_and_resists_raw_uuid_changes(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    application, _, _ = _application(postgres_engine, clock)
    with TestClient(application, base_url=_ORIGIN) as client:
        assert _login(client, email="student0@example.invalid", code="AAAA-AAAA").status_code == 401
        proof = client.cookies.get(VISITOR_PROOF_COOKIE)
        assert proof is not None
        for index in range(1, 5):
            assert (
                _login(
                    client,
                    email=f"student{index}@example.invalid",
                    code="AAAA-AAAA",
                    headers={
                        "Cookie": f"{VISITOR_COOKIE}={uuid4()}; {VISITOR_PROOF_COOKIE}={proof}"
                    },
                ).status_code
                == 401
            )
        assert (
            _login(
                client,
                email="student5@example.invalid",
                headers={"Cookie": f"{VISITOR_COOKIE}={uuid4()}; {VISITOR_PROOF_COOKIE}={proof}"},
            ).status_code
            == 429
        )
        clock.advance(899)
        assert _login(client, email="student5@example.invalid").status_code == 429
        clock.advance(1)
        assert _login(client, email="student5@example.invalid").status_code == 200


def test_wrong_code_and_uninvited_identity_have_the_same_public_failure(
    postgres_engine: Engine,
) -> None:
    application, _, _ = _application(postgres_engine, Clock())
    with TestClient(application, base_url=_ORIGIN) as client:
        wrong = _login(client, code="AAAA-AAAA")
        uninvited = _login(client, email="uninvited@example.invalid")
        assert wrong.status_code == uninvited.status_code == 401
        assert wrong.json() == uninvited.json()
        assert _EMAIL not in wrong.text and "uninvited@example.invalid" not in uninvited.text


def test_unavailable_database_fails_closed_for_authentication_and_logout(
    postgres_engine: Engine,
    postgres_server: "PostgresServer",
) -> None:
    application, _, _ = _application(postgres_engine, Clock())
    with TestClient(application, base_url=_ORIGIN) as client:
        assert _login(client).status_code == 200
        cookie = _cookie(client)
        # Remove only this fixture-owned database, then exercise the actual driver outage path.
        database = postgres_engine.url.database
        assert database is not None and database.startswith("shortcoat_test_")
        postgres_engine.dispose()
        admin = create_metadata_engine(
            SecretStr(postgres_server.url.render_as_string(hide_password=False))
        ).execution_options(isolation_level="AUTOCOMMIT")
        try:
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{database}" WITH (FORCE)')
        finally:
            admin.dispose()
        assert _me(client, cookie).status_code == 503
        assert _login(client).status_code == 503
        response = client.post("/api/auth/logout", headers={"Origin": _ORIGIN})
        assert response.status_code == 503 and "Max-Age=0" in response.headers["set-cookie"]


def test_missing_runtime_dependencies_never_enable_mock_authentication() -> None:
    application = create_app(environ={"MOCK_MODE": "true", "APP_ENV": "development"})
    with TestClient(application, base_url=_ORIGIN) as client:
        assert client.get("/api/auth/me").status_code == 503
        assert _login(client).status_code == 503
        response = client.post("/api/auth/logout", headers={"Origin": _ORIGIN})
        assert response.status_code == 503 and "Max-Age=0" in response.headers["set-cookie"]
