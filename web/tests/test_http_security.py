"""Issue #37 HTTP boundary controls with synthetic requests and disposable state only."""

import asyncio
import json
import logging
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from matchwise_core.config import ConfigurationError
from matchwise_web.admin.routes import ADMIN_BODY_BYTES
from matchwise_web.auth.errors import AuthError
from matchwise_web.auth.inputs import AUTH_BODY_BYTES
from matchwise_web.auth.service import require_same_origin
from matchwise_web.config import WebSettings
from matchwise_web.cv.limits import MAX_OPERATION_BYTES, MAX_REQUEST_BYTES
from matchwise_web.development_audio import DEVELOPMENT_AUDIO_BODY_BYTES
from matchwise_web.http_security import (
    ACCESS_LOGGER,
    BODY_READ_SECONDS,
    NO_BODY_LIMIT,
    UNLISTED,
    AccessLogRedaction,
    ContentFreeErrorMiddleware,
    RequestBoundaryMiddleware,
    ResponseDeliveryError,
    SecurityHeadersMiddleware,
    body_limit,
    content_security_policy,
    error_type,
    livekit_origins,
    permissions_policy,
)
from matchwise_web.interview.routes import INTERVIEW_BODY_BYTES
from matchwise_web.main import create_app
from matchwise_web.spa import CLIENT_ROUTES
from pydantic import SecretStr
from starlette.requests import Request
from starlette.types import Message, Receive, Scope, Send
from test_web_development_audio import PRODUCTION_ENV

CANARY = "SYNTHETIC_HTTP_SECURITY_CANARY"
SECRET = "synthetic-service-secret"
SERVICE = {"Authorization": f"Bearer {SECRET}"}
MOCK_ENV = {
    "APP_ENV": "development",
    "MOCK_MODE": "true",
    "AVATAR_MODE": "none",
    "AGENT_SHARED_SECRET": SECRET,
}
LIVEKIT = "wss://synthetic-project.livekit.invalid"
SCRIPT = "index-AbCd1234.js"
STYLE = "index-EfGh5678.css"
INDEX = (
    '<!doctype html><html><head><link rel="icon" href="/favicon.svg">'
    f'<link rel="stylesheet" crossorigin href="/assets/{STYLE}"></head>'
    '<body><div id="root"></div>'
    f'<script type="module" crossorigin src="/assets/{SCRIPT}"></script></body></html>'
)
FIXED_BODIES = {
    400: {"code": "invalid_request", "message": "The request could not be accepted."},
    408: {"code": "request_timeout", "message": "The request was not received in time."},
    413: {"code": "request_too_large", "message": "The request is too large."},
    500: {"code": "unavailable", "message": "The service is temporarily unavailable."},
}
SECURITY_HEADERS = (
    "content-security-policy",
    "permissions-policy",
    "x-content-type-options",
    "referrer-policy",
    "x-frame-options",
    "cross-origin-opener-policy",
    "cross-origin-resource-policy",
)


# ---------------------------------------------------------------------------
# Raw ASGI harness: deterministic messages, no server, no network.


def _scope(path: str, headers: list[tuple[bytes, bytes]] | None = None) -> Scope:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers or [],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }


def _source(*parts: bytes, stall: bool = False) -> tuple[Receive, list[int]]:
    """Deliver parts in order; with stall, never complete the body."""
    delivered: list[int] = []
    queue = list(parts)

    async def receive() -> Message:
        if queue:
            part = queue.pop(0)
            delivered.append(len(part))
            return {"type": "http.request", "body": part, "more_body": bool(queue) or stall}
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    return receive, delivered


class Reader:
    """A synthetic route: optional own bound, optional catch-all error mapping."""

    def __init__(
        self,
        own_limit: int | None = None,
        *,
        mode: Literal["propagate", "catch"] = "propagate",
        status: int = 200,
    ) -> None:
        self.own_limit = own_limit
        self.mode = mode
        self.status = status
        self.received = 0
        self.calls = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        self.calls += 1
        try:
            while True:
                message = await receive()
                if message["type"] != "http.request":
                    raise RuntimeError("disconnected")
                size = len(message.get("body", b""))
                if self.own_limit is not None and self.received + size > self.own_limit:
                    await _send(send, 400, b'{"code":"route_contract"}')
                    return
                self.received += size
                if not message.get("more_body", False):
                    break
        except Exception:
            if self.mode == "propagate":
                raise
            await _send(send, 503, b'{"code":"route_unavailable"}')
            return
        await _send(send, self.status, str(self.received).encode())


async def _send(send: Send, status: int, body: bytes) -> None:
    await send({"type": "http.response.start", "status": status, "headers": []})
    await send({"type": "http.response.body", "body": body, "more_body": False})


def _run(
    app: Reader,
    path: str,
    receive: Receive,
    headers: list[tuple[bytes, bytes]] | None = None,
    *,
    read_seconds: float = BODY_READ_SECONDS,
) -> tuple[int, dict[bytes, bytes], bytes]:
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    async def scenario() -> None:
        boundary = RequestBoundaryMiddleware(app, read_seconds=read_seconds)
        await boundary(_scope(path, headers), receive, send)

    asyncio.run(scenario())
    starts = [message for message in sent if message["type"] == "http.response.start"]
    assert len(starts) == 1
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return starts[0]["status"], dict(starts[0]["headers"]), body


def _assert_fixed(status: int, headers: dict[bytes, bytes], body: bytes) -> None:
    assert json.loads(body) == FIXED_BODIES[status]
    assert headers[b"cache-control"] == b"no-store"
    assert headers[b"connection"] == b"close"
    assert CANARY.encode() not in body


def test_body_limits_reuse_each_route_familys_existing_bound() -> None:
    assert body_limit("/api/cv/parse") == MAX_REQUEST_BYTES
    for path in ("/api/cv/review", "/api/cv/remove", "/api/cv/discard"):
        assert body_limit(path) == MAX_OPERATION_BYTES
    for path in ("/api/auth/code", "/api/auth/logout"):
        assert body_limit(path) == AUTH_BODY_BYTES == 2048
    for path in ("/api/interview/start", f"/api/interview/{uuid4()}/client-end"):
        assert body_limit(path) == INTERVIEW_BODY_BYTES == 16384
    assert body_limit("/internal/interview-context") == INTERVIEW_BODY_BYTES
    assert body_limit("/api/dev/audio/start") == DEVELOPMENT_AUDIO_BODY_BYTES == 64
    # Admin tools, including the release admission switch (#109), share one bound.
    for path in ("/api/admin/generate-code", "/api/admin/grant-extra", "/api/admin/admission"):
        assert body_limit(path) == ADMIN_BODY_BYTES == 2048
    assert body_limit("/api/admin/admissionx") == NO_BODY_LIMIT
    # Routes without a body contract, and near-miss spellings, accept no body.
    for path in ("/", "/api/health", "/api/config", "/API/cv/parse", "/api/cvx", "/internalx"):
        assert body_limit(path) == NO_BODY_LIMIT == 0
    # Unrouted paths under a family prefix keep that family's bound, never more.
    assert body_limit("/api/cv/parse/x") == MAX_OPERATION_BYTES
    assert BODY_READ_SECONDS == 15


@pytest.mark.parametrize(
    "headers",
    [
        [(b"content-length", b"2"), (b"content-length", b"2")],
        [(b"content-length", b"+2")],
        [(b"content-length", b"-1")],
        [(b"content-length", b"2, 2")],
        [(b"content-length", b"0x10")],
        [(b"content-length", b"1" * 21)],
        [(b"content-length", b"2"), (b"transfer-encoding", b"chunked")],
        [(b"transfer-encoding", b"gzip")],
        [(b"transfer-encoding", b"chunked"), (b"transfer-encoding", b"chunked")],
    ],
)
def test_malformed_framing_is_rejected_before_any_route_runs(
    headers: list[tuple[bytes, bytes]],
) -> None:
    app = Reader()
    receive, delivered = _source(b"{}")
    status, response_headers, body = _run(app, "/internal/events", receive, headers)
    assert status == 400 and app.calls == 0 and delivered == []
    _assert_fixed(status, response_headers, body)


@pytest.mark.parametrize("declared", [True, False])
@pytest.mark.parametrize(
    ("path", "limit"),
    [
        ("/api/auth/code", AUTH_BODY_BYTES),
        ("/internal/interview-context", INTERVIEW_BODY_BYTES),
        ("/api/cv/review", MAX_OPERATION_BYTES),
        ("/api/cv/parse", MAX_REQUEST_BYTES),
    ],
)
def test_bodies_at_the_exact_limit_reach_the_route_unchanged(
    path: str, limit: int, declared: bool
) -> None:
    piece = 65536
    parts = [b"x" * min(piece, limit - offset) for offset in range(0, limit, piece)]
    headers = [(b"content-length", str(limit).encode())] if declared else []
    if not declared:
        headers.append((b"transfer-encoding", b"chunked"))
    app = Reader()
    status, _, body = _run(app, path, _source(*parts)[0], headers)
    assert status == 200 and body == str(limit).encode() and app.received == limit


@pytest.mark.parametrize("declared", [True, False])
def test_a_bounded_route_answers_oversize_with_its_own_contract_error(declared: bool) -> None:
    limit = AUTH_BODY_BYTES
    headers = [(b"content-length", str(limit + 1).encode())] if declared else []
    app = Reader(own_limit=limit)
    status, _, body = _run(app, "/api/auth/code", _source(b"x" * limit, b"y")[0], headers)
    # The route's documented 400 stands; the boundary does not mask it.
    assert status == 400 and body == b'{"code":"route_contract"}'


@pytest.mark.parametrize("mode", ["propagate", "catch"])
def test_an_unbounded_route_cannot_read_past_the_limit_or_succeed(
    mode: Literal["propagate", "catch"],
) -> None:
    piece = 1024
    app = Reader(mode=mode)
    receive, delivered = _source(*[b"x" * piece] * 64)
    status, headers, body = _run(app, "/api/auth/code", receive)
    assert status == 413
    _assert_fixed(status, headers, body)
    # One over-limit piece is delivered so a bounded route can reject it; no more.
    assert sum(delivered) == AUTH_BODY_BYTES + piece and len(delivered) == 3


def test_a_single_over_limit_message_cannot_produce_success() -> None:
    app = Reader()
    status, headers, body = _run(app, "/api/auth/code", _source(b"x" * (AUTH_BODY_BYTES + 1))[0])
    assert status == 413 and app.received == AUTH_BODY_BYTES + 1
    _assert_fixed(status, headers, body)


def test_body_free_routes_accept_no_body_but_unread_bodies_are_ignored() -> None:
    reader = Reader()
    status, _, _ = _run(reader, "/api/health", _source(b"{}")[0])
    assert status == 413

    class Ignores:
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            await _send(send, 405, b"")

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    asyncio.run(
        RequestBoundaryMiddleware(Ignores())(_scope("/api/health"), _source(b"{}")[0], send)
    )
    assert sent[0]["status"] == 405


@pytest.mark.parametrize(("declared", "parts"), [(10, (b"12345",)), (5, (b"123", b"456789"))])
def test_a_body_disagreeing_with_content_length_cannot_succeed(
    declared: int, parts: tuple[bytes, ...]
) -> None:
    app = Reader()
    headers = [(b"content-length", str(declared).encode())]
    status, response_headers, body = _run(app, "/internal/events", _source(*parts)[0], headers)
    assert status == 400
    _assert_fixed(status, response_headers, body)


@pytest.mark.parametrize("mode", ["propagate", "catch"])
def test_a_stalled_body_gets_a_fixed_timeout(mode: Literal["propagate", "catch"]) -> None:
    app = Reader(mode=mode)
    receive, _ = _source(b'{"partial":', stall=True)
    status, headers, body = _run(app, "/internal/events", receive, read_seconds=0.05)
    assert status == 408
    _assert_fixed(status, headers, body)


def test_a_route_timer_that_answers_first_keeps_its_contract_error() -> None:
    class OwnTimer:
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            try:
                async with asyncio.timeout(0.02):
                    while (await receive()).get("more_body", False):
                        pass
            except TimeoutError:
                await _send(send, 422, b'{"code":"resource_limit"}')

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    receive, _ = _source(b"{", stall=True)
    boundary = RequestBoundaryMiddleware(OwnTimer(), read_seconds=1)
    asyncio.run(boundary(_scope("/api/cv/review"), receive, send))
    assert sent[0]["status"] == 422 and sent[1]["body"] == b'{"code":"resource_limit"}'


def test_reads_after_a_started_response_end_as_disconnect() -> None:
    observed: list[str] = []

    class AnswersThenReads:
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            await receive()  # over the limit: flagged and delivered once
            await send({"type": "http.response.start", "status": 400, "headers": []})
            observed.append((await receive())["type"])
            await send({"type": "http.response.body", "body": b"", "more_body": False})

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    receive, _ = _source(b"x" * (AUTH_BODY_BYTES + 1), b"more")
    asyncio.run(
        RequestBoundaryMiddleware(AnswersThenReads())(_scope("/api/auth/code"), receive, send)
    )
    assert observed == ["http.disconnect"] and sent[0]["status"] == 400


def test_a_client_disconnect_mid_body_is_passed_to_the_route_unchanged() -> None:
    messages: list[Message] = [
        {"type": "http.request", "body": b'{"partial":', "more_body": True},
        {"type": "http.disconnect"},
    ]

    async def receive() -> Message:
        return messages.pop(0)

    app = Reader(mode="catch")
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    asyncio.run(RequestBoundaryMiddleware(app)(_scope("/internal/events"), receive, send))
    # No boundary failure: the route's own disconnect handling stands.
    assert sent[0]["status"] == 503 and sent[1]["body"] == b'{"code":"route_unavailable"}'


def test_a_route_failing_after_its_own_reply_propagates_without_a_second_reply(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class RepliesThenRaises:
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            await receive()
            try:
                await receive()
            except Exception:
                await send({"type": "http.response.start", "status": 400, "headers": []})
                raise

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    stack = ContentFreeErrorMiddleware(RequestBoundaryMiddleware(RepliesThenRaises()))
    receive, _ = _source(b"x" * (AUTH_BODY_BYTES + 1), b"more")
    caplog.set_level(logging.ERROR)
    # A started reply can't be replaced, so the server must observe the failure.
    with pytest.raises(ResponseDeliveryError, match="response_delivery_failed"):
        asyncio.run(stack(_scope("/api/auth/code"), receive, send))
    assert [message["status"] for message in sent] == [400]
    # No router ran in this bare stack, so the route is unrouted.
    assert [r.getMessage() for r in caplog.records] == [
        "response_delivery_failed "
        "error_type=matchwise_web.http_security.RequestBoundaryError route=[unrouted]"
    ]


def test_a_lost_private_delivery_reaches_the_server_through_the_full_stack() -> None:
    # Mirrors the composed #31 contract without a database: when the body send
    # fails after the reply started, the route's failure must not be swallowed.
    app = create_app(environ=MOCK_ENV)

    @app.get("/api/synthetic-delivery")
    async def delivery() -> dict[str, str]:
        return {"private": CANARY}

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.body":
            raise RuntimeError("synthetic lost delivery")

    scope = {**_scope("/api/synthetic-delivery"), "method": "GET"}
    with pytest.raises(RuntimeError, match="response_delivery_failed"):
        asyncio.run(app(scope, receive, send))


# ---------------------------------------------------------------------------
# Through the composed application (mock mode, no database or vendor).


@pytest.fixture
def frontend_build(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    assets = root / "assets"
    assets.mkdir(parents=True)
    (root / "index.html").write_text(INDEX, encoding="utf-8")
    (root / "favicon.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    (assets / SCRIPT).write_text('document.title = "Synthetic";', encoding="utf-8")
    (assets / STYLE).write_text("body { color: #123; }", encoding="utf-8")
    return root


@pytest.fixture
def client(frontend_build: Path) -> Iterator[TestClient]:
    environment = MOCK_ENV | {"LIVEKIT_URL": LIVEKIT}
    with TestClient(create_app(environ=environment, frontend_root=frontend_build)) as value:
        yield value


def _context_body(size: int | None = None) -> bytes:
    value = json.dumps(
        {
            "schemaVersion": 2,
            "interviewId": str(uuid4()),
            "ticket": "t" * 43,
            "jobId": "synthetic-job",
            "instructionVersion": "synthetic-pack+0123abcd",
        }
    ).encode()
    return value if size is None else value + b" " * (size - len(value))


@pytest.mark.parametrize("streamed", [False, True])
def test_internal_json_at_the_limit_is_accepted_and_one_byte_more_keeps_the_route_error(
    client: TestClient, streamed: bool
) -> None:
    def post(raw: bytes) -> tuple[int, dict[str, object]]:
        content: bytes | Iterator[bytes] = (
            iter([raw[i : i + 4096] for i in range(0, len(raw), 4096)]) if streamed else raw
        )
        response = client.post(
            "/internal/interview-context",
            content=content,
            headers={**SERVICE, "Content-Type": "application/json"},
        )
        return response.status_code, response.json()

    # The exact limit parses; mock mode then has no interview service (503).
    assert post(_context_body(INTERVIEW_BODY_BYTES)) == (
        503,
        {
            "schemaVersion": 1,
            "code": "unavailable",
            "message": "Interview service is not available yet.",
        },
    )
    status, body = post(_context_body(INTERVIEW_BODY_BYTES + 1))
    assert status == 400 and body["code"] == "invalid_message"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": f"bearer {SECRET}"},
        {"Authorization": f"Bearer {SECRET} "},
        {"Authorization": f"Basic {SECRET}"},
        {"Authorization": SECRET},
        SERVICE | {"Origin": "http://testserver"},
        SERVICE | {"Sec-Fetch-Site": "same-origin"},
        SERVICE | {"Sec-Fetch-Mode": "cors"},
        {"Cookie": f"__Host-mw-session=v1.{'a' * 43}.{'b' * 43}"},
    ],
)
def test_forged_or_browser_borne_service_credentials_are_rejected(
    client: TestClient, headers: dict[str, str]
) -> None:
    interview = uuid4()
    for path in (
        "/internal/interview-context",
        f"/internal/interviews/{interview}/progress",
        f"/internal/interviews/{interview}/end",
        f"/internal/interviews/{interview}/usage",
        "/internal/events",
    ):
        response = client.post(
            path, content=_context_body(), headers={**headers, "Content-Type": "application/json"}
        )
        assert response.status_code == 401
        assert response.json()["code"] == "unauthorized"
        assert SECRET not in response.text


def test_a_repeated_service_credential_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/internal/interview-context",
        content=_context_body(),
        headers=[
            ("Authorization", f"Bearer {SECRET}"),
            ("Authorization", f"Bearer {SECRET}"),
            ("Content-Type", "application/json"),
        ],
    )
    assert response.status_code == 401
    accepted = client.post(
        "/internal/interview-context",
        content=_context_body(),
        headers={**SERVICE, "Content-Type": "application/json"},
    )
    assert accepted.status_code == 503  # authenticated; no interview service in mock mode


def _expected_policy(connect: str) -> str:
    return (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        f"font-src 'self'; connect-src {connect}; base-uri 'none'; form-action 'self'; "
        "frame-ancestors 'none'; object-src 'none'"
    )


def test_every_response_class_carries_the_security_headers(client: TestClient) -> None:
    responses = {
        "shell": client.get("/setup"),
        "asset": client.get(f"/assets/{SCRIPT}"),
        "health": client.get("/api/health"),
        "config": client.get("/api/config"),
        "missing": client.get("/api/not-a-route"),
        "method": client.post("/api/health"),
        "internal": client.post("/internal/events", json={}),
        "framing": client.post(
            "/internal/events", content=b"{}", headers={"Transfer-Encoding": "gzip"}
        ),
    }
    assert responses["shell"].status_code == 200 and responses["framing"].status_code == 400
    policy = _expected_policy(
        "'self' wss://synthetic-project.livekit.invalid https://synthetic-project.livekit.invalid"
    )
    for name, response in responses.items():
        headers = response.headers
        assert headers["content-security-policy"] == policy, name
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["referrer-policy"] == "same-origin"
        assert headers["x-frame-options"] == "DENY"
        assert headers["cross-origin-opener-policy"] == "same-origin"
        assert headers["cross-origin-resource-policy"] == "same-origin"
        assert headers["permissions-policy"] == (
            "camera=(self), microphone=(self), display-capture=(), "
            "geolocation=(), payment=(), usb=()"
        )
        # Development is served over plain HTTP locally; HSTS is production only.
        assert "strict-transport-security" not in headers
        assert len(headers.get_list("content-security-policy")) == 1


def test_policy_has_no_wildcard_inline_eval_or_opaque_sources(client: TestClient) -> None:
    policy = client.get("/").headers["content-security-policy"]
    tokens = policy.replace(";", " ").split()
    assert "*" not in tokens and not any(token.endswith("*") for token in tokens)
    assert not any("unsafe" in token or token.startswith("'nonce-") for token in tokens)
    assert not {"data:", "blob:", "http:", "https:", "ws:", "wss:"} & set(tokens)


def test_built_shell_references_are_all_covered_by_self_sources(client: TestClient) -> None:
    # A synthetic Vite-shaped build: external hashed module script and stylesheet.
    shell = client.get("/interview")
    assert shell.status_code == 200 and "<script>" not in shell.text
    for reference in (f"/assets/{SCRIPT}", f"/assets/{STYLE}", "/favicon.svg"):
        asset = client.get(reference)
        assert asset.status_code == 200
        assert asset.headers["cross-origin-resource-policy"] == "same-origin"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            LIVEKIT,
            (
                "wss://synthetic-project.livekit.invalid",
                "https://synthetic-project.livekit.invalid",
            ),
        ),
        (
            "wss://Synthetic.LiveKit.invalid:443/rtc",
            ("wss://synthetic.livekit.invalid", "https://synthetic.livekit.invalid"),
        ),
        (
            "wss://synthetic.livekit.invalid:7443",
            ("wss://synthetic.livekit.invalid:7443", "https://synthetic.livekit.invalid:7443"),
        ),
        ("ws://127.0.0.1:7880", ("ws://127.0.0.1:7880", "http://127.0.0.1:7880")),
        ("ws://[::1]:7880", ("ws://[::1]:7880", "http://[::1]:7880")),
    ],
)
def test_livekit_connect_sources_are_exactly_the_configured_project(
    url: str, expected: tuple[str, str]
) -> None:
    settings = WebSettings.from_environment(MOCK_ENV | {"LIVEKIT_URL": url})
    assert livekit_origins(settings) == expected
    assert f"connect-src 'self' {expected[0]} {expected[1]};" in content_security_policy(settings)


def test_without_livekit_the_browser_may_connect_only_to_its_own_origin() -> None:
    settings = WebSettings.from_environment(MOCK_ENV)
    assert livekit_origins(settings) == ()
    assert content_security_policy(settings) == _expected_policy("'self'")


@pytest.mark.parametrize("url", ["https://synthetic.invalid", "wss://[synthetic"])
def test_a_non_websocket_livekit_url_is_never_turned_into_a_source(url: str) -> None:
    # Defensive: settings validation already rejects these before headers are built.
    settings = WebSettings.model_construct(livekit_url=SecretStr(url))
    with pytest.raises(ConfigurationError) as caught:
        livekit_origins(settings)
    assert (caught.value.setting, caught.value.code) == ("LIVEKIT_URL", "invalid_value")


@pytest.mark.parametrize(
    "url",
    ["wss://synthetic;script-src", "wss://synthetic_host.invalid", "wss://synthetic,x.invalid"],
)
def test_a_livekit_host_that_could_inject_policy_syntax_fails_startup(url: str) -> None:
    app = create_app(environ=MOCK_ENV | {"LIVEKIT_URL": url})
    with pytest.raises(ConfigurationError) as caught:
        with TestClient(app):
            pass
    assert (caught.value.setting, caught.value.code) == ("LIVEKIT_URL", "invalid_value")
    assert url not in str(caught.value)


def test_camera_permission_follows_the_eye_tracking_switch() -> None:
    disabled = WebSettings.from_environment(MOCK_ENV | {"EYE_TRACKING_ENABLED": "false"})
    assert permissions_policy(disabled).startswith("camera=(), microphone=(self),")
    enabled = WebSettings.from_environment(MOCK_ENV)
    assert permissions_policy(enabled).startswith("camera=(self), microphone=(self),")


def test_headers_fall_back_to_the_strictest_policy_before_startup() -> None:
    sent: list[Message] = []

    async def plain(scope: Scope, receive: Receive, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"x-frame-options", b"SAMEORIGIN")],
            }
        )
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def send(message: Message) -> None:
        sent.append(message)

    asyncio.run(SecurityHeadersMiddleware(plain)(_scope("/"), _source(b"")[0], send))
    headers = sent[0]["headers"]
    values = dict(headers)
    assert values[b"content-security-policy"] == (
        b"default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    assert values[b"permissions-policy"].startswith(b"camera=(), microphone=(),")
    # A header a route sets explicitly is not duplicated.
    assert [name for name, _ in headers].count(b"x-frame-options") == 1


# ---------------------------------------------------------------------------
# Production fails closed.


@pytest.fixture
def production() -> Iterator[TestClient]:
    with TestClient(create_app(environ=PRODUCTION_ENV), base_url="https://testserver") as value:
        yield value


def test_production_requires_an_explicit_https_public_origin() -> None:
    environment = {key: value for key, value in PRODUCTION_ENV.items() if key != "PUBLIC_ORIGIN"}
    with pytest.raises(ConfigurationError) as missing:
        WebSettings.from_environment(environment)
    assert (missing.value.setting, missing.value.code) == ("PUBLIC_ORIGIN", "missing_required")
    with pytest.raises(ConfigurationError) as plain:
        WebSettings.from_environment(environment | {"PUBLIC_ORIGIN": "http://shortcoat.invalid"})
    assert (plain.value.setting, plain.value.code) == ("PUBLIC_ORIGIN", "unsafe_mode")
    app = create_app(environ=environment)
    with pytest.raises(ConfigurationError):
        with TestClient(app):
            pass


@pytest.mark.parametrize(
    "value",
    [
        "https://shortcoat.invalid/path",
        "https://shortcoat.invalid?x=1",
        "https://shortcoat.invalid#x",
        "https://user@shortcoat.invalid",
        "https://shortcoat.invalid:",
        "https://shortcoat.invalid:0",
        "https://shortcoat.invalid:65536",
        "https://short coat.invalid",
        "https://shortcoat_bad.invalid",
        "https://shórtcoat.invalid",
        "ftp://shortcoat.invalid",
        "//shortcoat.invalid",
        f"https://{CANARY.lower()}.invalid\\x",
    ],
)
def test_malformed_public_origins_fail_without_echoing_the_value(value: str) -> None:
    with pytest.raises(ConfigurationError) as caught:
        WebSettings.from_environment(MOCK_ENV | {"PUBLIC_ORIGIN": value})
    assert (caught.value.setting, caught.value.code) == ("PUBLIC_ORIGIN", "invalid_value")
    assert CANARY.lower() not in str(caught.value) and value not in str(caught.value)


def test_public_origin_is_stored_canonically() -> None:
    settings = WebSettings.from_environment(
        PRODUCTION_ENV | {"PUBLIC_ORIGIN": "HTTPS://ShortCoat.Synthetic.invalid:443/"}
    )
    assert settings.public_origin == "https://shortcoat.synthetic.invalid"
    blank = WebSettings.from_environment(MOCK_ENV | {"PUBLIC_ORIGIN": "  "})
    assert blank.public_origin is None


@pytest.mark.parametrize(("name", "value"), [("MOCK_MODE", "true"), ("DEV_AUDIO_ENABLED", "true")])
def test_production_rejects_mock_and_development_audio_modes(name: str, value: str) -> None:
    with pytest.raises(ConfigurationError) as caught:
        WebSettings.from_environment(PRODUCTION_ENV | {name: value})
    assert (caught.value.setting, caught.value.code) == (name, "unsafe_mode")


def test_production_exposes_no_debug_schema_or_development_surface(
    production: TestClient,
) -> None:
    app = production.app
    assert isinstance(app, FastAPI) and app.debug is False
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert production.get(path).status_code == 404
    started = production.post("/api/dev/audio/start", json={})
    assert started.status_code == 404 and started.json() == {"detail": "Not Found"}
    response = production.get("/api/health")
    assert response.headers["strict-transport-security"] == "max-age=31536000"
    assert response.headers["content-security-policy"].startswith("default-src 'none';")


def test_production_web_loads_exactly_the_owner_approved_specialties(
    production: TestClient,
) -> None:
    from matchwise_core.instructions import PRODUCTION_SPECIALTIES

    # Decision D2: the web and the production agent load the same list.
    app = production.app
    assert isinstance(app, FastAPI)
    assert tuple(app.state.instructions.specialties) == PRODUCTION_SPECIALTIES
    assert PRODUCTION_SPECIALTIES == ("internal-medicine",)


def test_responses_never_reveal_server_only_settings(production: TestClient) -> None:
    secrets = [
        value
        for key, value in PRODUCTION_ENV.items()
        if key
        in {
            "DATABASE_URL",
            "SESSION_SECRET",
            "EMAIL_HASH_SECRET",
            "PILOT_CODE_SECRET",
            "PILOT_ALLOWED_EMAILS",
            "ADMIN_EMAILS",
            "AGENT_SHARED_SECRET",
            "ANTHROPIC_API_KEY",
            "LIVEKIT_API_KEY",
            "LIVEKIT_API_SECRET",
        }
    ]
    assert len(secrets) == 10
    responses = [production.get(path) for path in (*CLIENT_ROUTES, "/api/config", "/api/health")]
    responses += [
        production.get("/api/missing"),
        production.post("/internal/events", json={}),
        production.post("/api/interview/start", json={}),
        production.post("/api/auth/code", json={}),
    ]
    for response in responses:
        exposed = response.text + json.dumps(dict(response.headers))
        for secret in secrets:
            assert secret not in exposed


# ---------------------------------------------------------------------------
# Same-origin checks use only the configured public origin.


def _origin_request(
    headers: list[tuple[str, str]],
    *,
    method: str = "POST",
    scheme: str = "http",
    public_origin: str | None = "https://shortcoat.synthetic.invalid",
) -> Request:
    state = SimpleNamespace(settings=SimpleNamespace(public_origin=public_origin))
    scope: Scope = {
        "type": "http",
        "method": method,
        "scheme": scheme,
        "path": "/api/auth/code",
        "query_string": b"",
        "server": ("10.0.0.5", 5000),
        "headers": [(name.lower().encode(), value.encode()) for name, value in headers],
        "app": SimpleNamespace(state=state),
    }
    return Request(scope)


def test_a_tls_proxied_request_matches_the_configured_public_origin() -> None:
    # The proxy forwards plain HTTP with an internal Host; the browser's Origin is public.
    request = _origin_request(
        [("host", "10.0.0.5:5000"), ("origin", "https://shortcoat.synthetic.invalid")]
    )
    require_same_origin(request)
    require_same_origin(
        _origin_request(
            [("host", "shortcoat.synthetic.invalid"), ("sec-fetch-site", "same-origin")],
            method="GET",
        )
    )


@pytest.mark.parametrize(
    "headers",
    [
        # Matches the request Host, but not the configured public origin.
        [("host", "evil.synthetic.invalid"), ("origin", "http://evil.synthetic.invalid")],
        # Forwarded headers cannot select another trusted origin.
        [
            ("host", "evil.synthetic.invalid"),
            ("origin", "https://evil.synthetic.invalid"),
            ("x-forwarded-host", "evil.synthetic.invalid"),
            ("x-forwarded-proto", "https"),
            ("forwarded", "host=evil.synthetic.invalid;proto=https"),
        ],
        [("host", "10.0.0.5"), ("origin", "http://shortcoat.synthetic.invalid")],
        [("host", "10.0.0.5"), ("origin", "https://shortcoat.synthetic.invalid:8443")],
        [("host", "10.0.0.5"), ("origin", "null")],
        [("host", "10.0.0.5")],
        [
            ("host", "10.0.0.5"),
            ("origin", "https://shortcoat.synthetic.invalid"),
            ("sec-fetch-site", "cross-site"),
        ],
        [
            ("host", "10.0.0.5"),
            ("origin", "https://shortcoat.synthetic.invalid"),
            ("sec-fetch-site", "same-site"),
        ],
    ],
)
def test_unauthorized_origins_and_cross_site_requests_are_forbidden(
    headers: list[tuple[str, str]],
) -> None:
    with pytest.raises(AuthError) as caught:
        require_same_origin(_origin_request(headers))
    assert caught.value.code == "forbidden"


def test_without_a_configured_origin_development_uses_the_request_origin() -> None:
    headers = [("host", "127.0.0.1:8000"), ("origin", "http://127.0.0.1:8000")]
    require_same_origin(_origin_request(headers, public_origin=None))
    with pytest.raises(AuthError):
        require_same_origin(
            _origin_request(
                [("host", "127.0.0.1:8000"), ("origin", "http://127.0.0.1:5173")],
                public_origin=None,
            )
        )


# ---------------------------------------------------------------------------
# Sanitized failures and logs.


def test_unhandled_failures_are_fixed_and_logged_without_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(environ=MOCK_ENV)

    @app.post("/api/synthetic-failure")
    async def failure() -> None:
        raise ValueError(f"private request content {CANARY}")

    caplog.set_level(logging.DEBUG)
    with TestClient(app) as client:
        response = client.post("/api/synthetic-failure")
    assert response.status_code == 500 and response.json() == FIXED_BODIES[500]
    assert response.headers["cache-control"] == "no-store"
    assert all(name in response.headers for name in SECURITY_HEADERS)
    assert CANARY not in response.text and CANARY not in caplog.text
    assert "Traceback" not in caplog.text
    assert any(
        r.getMessage() == "request_failed error_type=ValueError route=/api/synthetic-failure"
        for r in caplog.records
    )


def test_error_types_name_only_statically_defined_classes() -> None:
    class Local(RuntimeError):
        pass

    dynamic = type(CANARY, (RuntimeError,), {"__module__": "matchwise_web.http_security"})
    assert error_type(ValueError(CANARY)) == "ValueError"
    assert error_type(asyncio.CancelledError()) == "asyncio.exceptions.CancelledError"
    assert error_type(AuthError("unauthorized")) == "matchwise_web.auth.errors.AuthError"
    assert error_type(ResponseDeliveryError()) == (
        "matchwise_web.http_security.ResponseDeliveryError"
    )
    # Defined in a test module, nested in a function, or built at runtime.
    assert error_type(Local()) == UNLISTED
    assert error_type(dynamic()) == UNLISTED
    assert error_type(type(CANARY, (RuntimeError,), {})()) == UNLISTED


def _access_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == ACCESS_LOGGER]


def test_access_records_carry_the_route_template_never_the_request(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(environ=MOCK_ENV)

    @app.get("/api/synthetic-items/{item_id}")
    async def item(item_id: str) -> dict[str, bool]:
        return {"ok": True}

    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER)
    with TestClient(app) as client:
        assert client.get(f"/api/synthetic-items/{CANARY}?q={CANARY}").status_code == 200
        assert client.get(f"/api/{CANARY}-missing").status_code == 404
        assert client.request("PROPFIND", "/api/health").status_code == 405
        assert client.get(
            "/api/health", headers={"user-agent": CANARY, "x-forwarded-for": CANARY}
        ).is_success
    assert _access_lines(caplog) == [
        '- - "GET /api/synthetic-items/{item_id} HTTP/1.1" 200',
        '- - "GET [unrouted] HTTP/1.1" 404',
        '- - "OTHER /api/health HTTP/1.1" 405',
        '- - "GET /api/health HTTP/1.1" 200',
    ]
    assert CANARY not in caplog.text and "testclient" not in caplog.text


def test_boundary_rejections_and_failures_are_counted_in_access_records(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(environ=MOCK_ENV)

    @app.post("/api/synthetic-failure/{part}")
    async def failure(part: str) -> None:
        raise ValueError(CANARY)

    @app.post("/api/synthetic-upload/{part}")
    async def upload(part: str, request: Request) -> dict[str, bool]:
        await request.body()  # No body contract: the boundary replaces this reply.
        return {"ok": True}

    caplog.set_level(logging.INFO)
    with TestClient(app) as client:
        too_large = client.post(f"/api/synthetic-upload/{CANARY}", content=CANARY.encode())
        failed = client.post(f"/api/synthetic-failure/{CANARY}")
    assert (too_large.status_code, failed.status_code) == (413, 500)
    assert _access_lines(caplog) == [
        '- - "POST /api/synthetic-upload/{part} HTTP/1.1" 413',
        '- - "POST /api/synthetic-failure/{part} HTTP/1.1" 500',
    ]
    # The test client's own httpx2 logger records its request URL; it isn't the server.
    server = [r.getMessage() for r in caplog.records if not r.name.startswith("httpx")]
    assert server and not any(CANARY in line for line in server)


def test_framework_validation_errors_do_not_echo_input() -> None:
    app = create_app(environ=MOCK_ENV)

    @app.get("/api/synthetic-validation")
    async def validation(count: int) -> dict[str, int]:
        return {"count": count}

    with TestClient(app) as client:
        response = client.get("/api/synthetic-validation", params={"count": CANARY})
    assert response.status_code == 422 and CANARY not in response.text
    assert response.json() == {
        "code": "invalid_request",
        "message": "The request could not be accepted.",
    }


def _access_record(path: str) -> logging.LogRecord:
    return logging.LogRecord(
        ACCESS_LOGGER,
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:50000", "POST", path, "1.1", 400),
        None,
    )


def test_uvicorn_access_records_are_dropped_in_favor_of_application_records() -> None:
    record = _access_record(f"/api/auth/code?code={CANARY}&email=student@example.invalid")
    assert AccessLogRedaction().filter(record) is False
    unknown = logging.LogRecord(ACCESS_LOGGER, logging.INFO, __file__, 1, "%s", (CANARY,), None)
    assert AccessLogRedaction().filter(unknown) is False
    # A forged marker value that is not exactly True does not pass either.
    unknown.matchwise_access = "yes"
    assert AccessLogRedaction().filter(unknown) is False


def test_access_log_redaction_is_installed_only_while_the_app_runs() -> None:
    logger = logging.getLogger(ACCESS_LOGGER)

    def installed() -> int:
        return sum(isinstance(item, AccessLogRedaction) for item in logger.filters)

    before = installed()
    with TestClient(create_app(environ=MOCK_ENV)):
        assert installed() == before + 1
    assert installed() == before
