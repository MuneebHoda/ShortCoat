"""Permission matrix uses the real session codec, admin policy and route guards."""

from collections.abc import Iterator
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from matchwise_web.admin.queries import AdminStore
from matchwise_web.admin.seed import VERSION, synthetic_plan, synthetic_snapshot
from matchwise_web.admin.service import AdminService
from matchwise_web.allowance.service import AllowanceService
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.cookies import SESSION_COOKIE
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthPrincipal, AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.main import create_app
from pydantic import SecretStr

ORIGIN = "https://shortcoat.test"
OWNER = "owner@example.invalid"
STUDENT = "student@example.invalid"
ENV = {
    "MOCK_MODE": "true",
    "SESSION_SECRET": "synthetic-session-secret",
    "EMAIL_HASH_SECRET": "synthetic-hash-secret",
    "PILOT_CODE_SECRET": "synthetic-code-secret",
    "PILOT_ALLOWED_EMAILS": f"{OWNER},{STUDENT}",
    "ADMIN_EMAILS": OWNER,
}
PERIOD = "?start=2026-11-01&end=2026-11-03"


@pytest.fixture
def admin_client() -> Iterator[tuple[TestClient, dict[str, str], Mock, Mock, AuthService]]:
    settings = WebSettings.from_environment(ENV)
    store = Mock(spec=AuthStore)
    auth = AuthService(AuthPolicy(lambda: settings), store)
    sessions = {}
    cookies = {}
    for email in (OWNER, STUDENT):
        session = auth.codec().new_session()
        sessions[session.digest.get_secret_value()] = AuthPrincipal(
            uuid4(), auth.policy.email_hash(email)
        )
        cookies[email] = session.value.get_secret_value()
    store.authenticate.side_effect = lambda digest: sessions.get(digest)
    aggregates = Mock(spec=AdminStore)
    aggregates.load.return_value = synthetic_snapshot()
    allowance = Mock(spec=AllowanceService)
    service = AdminService(
        aggregates, instruction_version=VERSION, content_status="draft", plan=synthetic_plan()
    )
    application = create_app(
        environ={"MOCK_MODE": "true"},
        auth_service_factory=lambda _: auth,
        allowance_service_factory=lambda _: allowance,
        admin_service_factory=lambda _: service,
    )
    with TestClient(application, base_url=ORIGIN) as client:
        yield client, cookies, aggregates, allowance, auth


@pytest.mark.parametrize(
    "path,method",
    [("metrics", "GET"), ("export.csv", "GET"), ("generate-code", "POST"), ("grant-extra", "POST")],
)
@pytest.mark.parametrize("identity,status", [(None, 401), (STUDENT, 403), (OWNER, 200)])
def test_every_route_checks_admin_before_querying_or_mutating(
    admin_client: tuple[TestClient, dict[str, str], Mock, Mock, AuthService],
    path: str,
    method: str,
    identity: str | None,
    status: int,
) -> None:
    client, cookies, store, allowance, _ = admin_client
    if identity is not None:
        client.cookies.set(SESSION_COOKIE, cookies[identity])
    payload = {"email": STUDENT, **({"requestId": str(uuid4())} if path == "grant-extra" else {})}
    response = client.request(
        method,
        "/api/admin/" + path + (PERIOD if method == "GET" else ""),
        headers={"Origin": ORIGIN},
        json=payload if method == "POST" else None,
    )
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    if status != 200:
        store.load.assert_not_called()
        allowance.issue_grant.assert_not_called()
        assert "synthetic" not in response.text and STUDENT not in response.text


def test_tools_reuse_approved_derivation_and_exact_request_identity(
    admin_client: tuple[TestClient, dict[str, str], Mock, Mock, AuthService],
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, cookies, _, allowance, auth = admin_client
    client.cookies.set(SESSION_COOKIE, cookies[OWNER])
    expected = derive_code(STUDENT, SecretStr(ENV["PILOT_CODE_SECRET"]), 1)
    for _ in range(2):
        response = client.post(
            "/api/admin/generate-code", json={"email": STUDENT}, headers={"Origin": ORIGIN}
        )
        assert response.json() == {"code": expected}
    identifier = uuid4()
    for _ in range(2):
        response = client.post(
            "/api/admin/grant-extra",
            json={"email": STUDENT, "requestId": str(identifier)},
            headers={"Origin": ORIGIN},
        )
        assert response.json() == {"granted": True}
    assert allowance.issue_grant.await_count == 2
    assert allowance.issue_grant.await_args_list[0] == allowance.issue_grant.await_args_list[1]
    assert allowance.issue_grant.await_args.args[:2] == (
        identifier,
        auth.policy.email_hash(STUDENT),
    )
    assert expected not in caplog.text and STUDENT not in caplog.text and OWNER not in caplog.text


@pytest.mark.parametrize(
    "body",
    [
        b'{"email":"not-invited@example.invalid"}',
        b'{"email":"synthetic-private-transcript","extra":"synthetic-private-transcript"}',
        b'{"email":"student@example.invalid","email":"other@example.invalid"}',
        b'{"email":12}',
        b'{"email":"student@example.invalid","code":"secret"}',
    ],
)
def test_invalid_or_uninvited_tool_inputs_never_echo_or_log_content(
    admin_client: tuple[TestClient, dict[str, str], Mock, Mock, AuthService],
    body: bytes,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, cookies, _, _, _ = admin_client
    client.cookies.set(SESSION_COOKIE, cookies[OWNER])
    response = client.post(
        "/api/admin/generate-code",
        content=body,
        headers={"Origin": ORIGIN, "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert "synthetic-private-transcript" not in response.text + caplog.text
    assert STUDENT not in response.text + caplog.text


@pytest.mark.parametrize(
    "query",
    [
        "start=nope",
        "start=2026-11-03&end=2026-11-01",
        "start=2020-01-01&end=2026-01-01",
        "specialty=other",
        "email=private",
        "start=2026-11-01&start=2026-11-02",
        "start=9999-12-31&end=9999-12-31",
    ],
)
def test_bad_filters_fail_before_queries(
    admin_client: tuple[TestClient, dict[str, str], Mock, Mock, AuthService],
    query: str,
) -> None:
    client, cookies, store, _, _ = admin_client
    client.cookies.set(SESSION_COOKIE, cookies[OWNER])
    assert client.get("/api/admin/metrics?" + query).status_code == 400
    store.load.assert_not_called()


def test_policy_revocation_and_cross_origin_requests_fail_closed(
    admin_client: tuple[TestClient, dict[str, str], Mock, Mock, AuthService],
) -> None:
    client, cookies, store, allowance, auth = admin_client
    client.cookies.set(SESSION_COOKIE, cookies[OWNER])
    assert (
        client.post(
            "/api/admin/grant-extra",
            json={"email": STUDENT, "requestId": str(uuid4())},
            headers={"Origin": "https://other.invalid"},
        ).status_code
        == 403
    )
    allowance.issue_grant.assert_not_called()
    settings = WebSettings.from_environment(ENV | {"ADMIN_EMAILS": ""})
    auth.policy = AuthPolicy(lambda: settings)
    assert client.get("/api/admin/metrics" + PERIOD).status_code == 403
    store.load.assert_not_called()


def test_query_and_tool_failures_have_fixed_diagnostics(
    admin_client: tuple[TestClient, dict[str, str], Mock, Mock, AuthService],
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, cookies, store, allowance, _ = admin_client
    client.cookies.set(SESSION_COOKIE, cookies[OWNER])
    store.load.side_effect = RuntimeError("synthetic-private-transcript")
    response = client.get("/api/admin/metrics" + PERIOD)
    assert (
        response.status_code == 503
        and "synthetic-private-transcript" not in response.text + caplog.text
    )
    allowance.issue_grant.side_effect = RuntimeError("synthetic-private-transcript")
    response = client.post(
        "/api/admin/grant-extra",
        json={"email": STUDENT, "requestId": str(uuid4())},
        headers={"Origin": ORIGIN},
    )
    assert (
        response.status_code == 503
        and "synthetic-private-transcript" not in response.text + caplog.text
    )
