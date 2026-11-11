"""Shared HTTP boundary controls; each route's documented error contract stays first.

Every route that reads a body already bounds it and answers with its own fixed
error. The request boundary here is the uniform backstop: it validates message
framing before any route runs, counts actual body bytes against that route
family's existing limit, bounds total body-read time, stops further reads once a
limit is breached and never lets such a request end in a non-4xx outcome.

Response headers come from validated settings only. Unhandled failures and
framework validation errors are answered and logged without request content.
"""

import asyncio
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse
from matchwise_core.config import ConfigurationError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .admin.routes import ADMIN_BODY_BYTES
from .analytics.contracts import EVENT_BODY_BYTES
from .auth.inputs import AUTH_BODY_BYTES
from .config import WebSettings, canonical_origin
from .cv.limits import INGEST_TIMEOUT_SECONDS, MAX_OPERATION_BYTES, MAX_REQUEST_BYTES
from .development_audio import DEVELOPMENT_AUDIO_BODY_BYTES
from .interview.routes import INTERVIEW_BODY_BYTES
from .surveys.contracts import SURVEY_BODY_BYTES

Failure = Literal["invalid_request", "request_too_large", "request_timeout", "unavailable"]
Header = tuple[bytes, bytes]

_LOGGER = logging.getLogger("matchwise_web.http")
_FAILURES: Final[dict[Failure, tuple[int, bytes]]] = {
    "invalid_request": (
        400,
        b'{"code":"invalid_request","message":"The request could not be accepted."}',
    ),
    "request_too_large": (
        413,
        b'{"code":"request_too_large","message":"The request is too large."}',
    ),
    "request_timeout": (
        408,
        b'{"code":"request_timeout","message":"The request was not received in time."}',
    ),
    "unavailable": (
        500,
        b'{"code":"unavailable","message":"The service is temporarily unavailable."}',
    ),
}

# Exact paths precede prefixes (ending in "/"). Each value is that route
# family's existing approved bound; no new limit is introduced here.
BODY_LIMITS: Final[tuple[tuple[str, int], ...]] = (
    ("/api/admin/generate-code", ADMIN_BODY_BYTES),
    ("/api/admin/grant-extra", ADMIN_BODY_BYTES),
    ("/api/events", EVENT_BODY_BYTES),
    ("/api/survey", SURVEY_BODY_BYTES),
    ("/api/cv/parse", MAX_REQUEST_BYTES),
    ("/api/cv/", MAX_OPERATION_BYTES),
    ("/api/auth/", AUTH_BODY_BYTES),
    ("/api/interview/", INTERVIEW_BODY_BYTES),
    ("/internal/", INTERVIEW_BODY_BYTES),
    ("/api/dev/audio/start", DEVELOPMENT_AUDIO_BODY_BYTES),
)
# Routes without a body contract accept no body.
NO_BODY_LIMIT: Final = 0
# The existing document ingestion bound also bounds every other body read.
BODY_READ_SECONDS: Final = float(INGEST_TIMEOUT_SECONDS)
_LENGTH = re.compile(rb"[0-9]{1,20}")


def body_limit(path: str) -> int:
    for pattern, limit in BODY_LIMITS:
        if path == pattern or (pattern.endswith("/") and path.startswith(pattern)):
            return limit
    return NO_BODY_LIMIT


class RequestBoundaryError(Exception):
    """Raised to a route that keeps reading after the boundary has failed it."""

    def __init__(self, failure: Failure) -> None:
        self.failure = failure
        super().__init__(f"http_boundary: {failure}")


async def _reply(send: Send, failure: Failure) -> None:
    status, body = _FAILURES[failure]
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


def _framing(headers: Iterable[Header]) -> tuple[bool, int | None]:
    """Validate body framing headers; return (valid, declared length)."""
    lengths: list[bytes] = []
    encodings: list[bytes] = []
    for name, value in headers:
        lowered = name.lower()
        if lowered == b"content-length":
            lengths.append(value.strip())
        elif lowered == b"transfer-encoding":
            encodings.append(value.strip().lower())
    if len(lengths) > 1 or len(encodings) > 1:
        return False, None
    # Both framings at once is a request-smuggling shape; only chunked is defined.
    if encodings and (lengths or encodings[0] != b"chunked"):
        return False, None
    if lengths:
        if _LENGTH.fullmatch(lengths[0]) is None:
            return False, None
        return True, int(lengths[0])
    return True, None


@dataclass(slots=True)
class _Body:
    limit: int
    declared: int | None
    received: int = 0
    finished: bool = False
    deadline: float | None = None
    failure: Failure | None = None
    started: bool = False
    replaced: bool = False

    def fail(self, failure: Failure) -> None:
        if self.failure is None:
            self.failure = failure


class RequestBoundaryMiddleware:
    """Framing, size and read-time backstop in front of every HTTP route."""

    def __init__(self, app: ASGIApp, *, read_seconds: float = BODY_READ_SECONDS) -> None:
        self.app = app
        self.read_seconds = read_seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        valid, declared = _framing(scope.get("headers", ()))
        if not valid:
            await _reply(send, "invalid_request")
            return
        body = _Body(body_limit(scope.get("path", "")), declared)
        loop = asyncio.get_running_loop()

        async def bounded_receive() -> Message:
            if body.failure is not None:
                if body.started:
                    return {"type": "http.disconnect"}
                raise RequestBoundaryError(body.failure)
            if body.finished:
                return await receive()
            if body.deadline is None:
                # Starts at the first read, so a route's own read timer answers first.
                body.deadline = loop.time() + self.read_seconds
            try:
                async with asyncio.timeout_at(body.deadline):
                    message = await receive()
            except TimeoutError:
                body.fail("request_timeout")
                raise RequestBoundaryError("request_timeout") from None
            if message["type"] == "http.request":
                body.received += len(message.get("body", b""))
                more = bool(message.get("more_body", False))
                if body.received > body.limit:
                    # Deliver this once: a bounded route rejects it with its own
                    # contract error. Any further read raises; success is replaced.
                    body.fail("request_too_large")
                elif body.declared is not None and (
                    body.received > body.declared or (not more and body.received != body.declared)
                ):
                    body.fail("invalid_request")
                if not more:
                    body.finished = True
            elif message["type"] == "http.disconnect":
                body.finished = True
            return message

        async def guarded_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                status = message.get("status", 500)
                failure = body.failure
                body.started = True
                if failure is not None and not 400 <= status < 500:
                    body.replaced = True
                    await _reply(send, failure)
                    return
            elif body.replaced:
                return
            await send(message)

        try:
            await self.app(scope, bounded_receive, guarded_send)
        except RequestBoundaryError as error:
            if body.started:
                raise
            await _reply(send, body.failure or error.failure)


class ResponseDeliveryError(RuntimeError):
    """A failed response delivery without the private transport exception."""


class ContentFreeErrorMiddleware:
    """Answer failures before any reply with a fixed body and fixed diagnostic.

    Such an exception is not re-raised: server traceback logging would otherwise
    record exception text that may contain request or applicant content.

    A failure after the response has started cannot be answered. A fixed,
    cause-free exception still tells the server that delivery failed, without
    exporting the transport's potentially private exception text.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        failed = False
        cancelled = False
        try:
            await self.app(scope, receive, tracking_send)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            failed = True
        if cancelled:
            raise asyncio.CancelledError("request_cancelled")
        if not failed:
            return
        # Raise outside the handler so neither cause nor context retains content.
        if started:
            raise ResponseDeliveryError("response_delivery_failed")
        _LOGGER.error("request_failed")
        await _reply(send, "unavailable")


async def validation_failure(request: Request, error: Exception) -> JSONResponse:
    """Replace FastAPI's default 422, which echoes the rejected input."""
    return JSONResponse(
        {"code": "invalid_request", "message": "The request could not be accepted."},
        status_code=422,
        headers={"Cache-Control": "no-store"},
    )


def livekit_origins(settings: WebSettings) -> tuple[str, ...]:
    """WebSocket and HTTPS origins of the one configured LiveKit project."""
    if settings.livekit_url is None:
        return ()
    netloc = ""
    scheme = ""
    try:
        # RuntimeSettings already required ws/wss (wss only in production), a host,
        # no credentials, query or fragment. A path is not part of the origin.
        url = urlsplit(settings.livekit_url.get_secret_value())
        scheme, netloc = url.scheme, url.netloc
    except ValueError:
        pass
    if scheme not in {"ws", "wss"}:
        raise ConfigurationError("LIVEKIT_URL", "invalid_value")
    # ws/wss share default ports with http/https. canonical_origin admits only a
    # DNS name or IP literal and a valid port, so no CSP syntax can be injected.
    http_origin = canonical_origin(
        f"{'https' if scheme == 'wss' else 'http'}://{netloc}", "LIVEKIT_URL"
    )
    return f"{scheme}://{http_origin.split('://', 1)[1]}", http_origin


def content_security_policy(settings: WebSettings) -> str:
    """Same-origin built assets, same-origin API and the configured LiveKit project.

    The React/Vite build is external hashed scripts and styles only (the SPA
    refuses an index with inline scripts). React style props use the CSSOM, which
    style-src does not restrict. Microphone and local camera streams are attached
    with srcObject, which media-src does not govern. WebRTC/TURN transport is not
    governed by CSP. No wildcard, inline, eval, data: or blob: source is allowed.
    """
    directives: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("default-src", ("'none'",)),
        ("script-src", ("'self'",)),
        ("style-src", ("'self'",)),
        ("img-src", ("'self'",)),
        ("font-src", ("'self'",)),
        ("connect-src", ("'self'", *livekit_origins(settings))),
        ("base-uri", ("'none'",)),
        ("form-action", ("'self'",)),
        ("frame-ancestors", ("'none'",)),
        ("object-src", ("'none'",)),
    )
    return "; ".join(f"{name} {' '.join(sources)}" for name, sources in directives)


def permissions_policy(settings: WebSettings) -> str:
    camera = "(self)" if settings.eye_tracking_enabled else "()"
    return (
        f"camera={camera}, microphone=(self), display-capture=(), "
        "geolocation=(), payment=(), usb=()"
    )


def security_headers(settings: WebSettings) -> tuple[Header, ...]:
    values = [
        ("content-security-policy", content_security_policy(settings)),
        ("permissions-policy", permissions_policy(settings)),
        ("x-content-type-options", "nosniff"),
        ("referrer-policy", "same-origin"),
        ("x-frame-options", "DENY"),
        ("cross-origin-opener-policy", "same-origin"),
        ("cross-origin-resource-policy", "same-origin"),
    ]
    if settings.app_env == "production":
        values.append(("strict-transport-security", "max-age=31536000"))
    return tuple((name.encode("ascii"), value.encode("ascii")) for name, value in values)


# Before startup validation (or if it failed) responses use the strictest policy.
STRICT_HEADERS: Final[tuple[Header, ...]] = (
    (b"content-security-policy", b"default-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
    (
        b"permissions-policy",
        b"camera=(), microphone=(), display-capture=(), geolocation=(), payment=(), usb=()",
    ),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),
    (b"x-frame-options", b"DENY"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
)


class SecurityHeadersMiddleware:
    """Add the startup-computed security headers to every HTTP response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = getattr(scope.get("app"), "state", None)
        extra: tuple[Header, ...] = getattr(state, "security_headers", STRICT_HEADERS)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", ()))
                present = {name.lower() for name, _value in headers}
                headers.extend(item for item in extra if item[0] not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


class AccessLogRedaction(logging.Filter):
    """Project access records to fixed HTTP metadata, never user-controlled URLs."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5 or not isinstance(args[2], str):
            return False
        method = (
            args[1]
            if args[1] in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
            else "OTHER"
        )
        status = args[4]
        if type(status) is not int or not 100 <= status <= 599:
            return False
        # Even a rejected path/method, client address or structured extra may
        # contain content. Replace the record rather than redact known tokens.
        safe = logging.LogRecord(
            ACCESS_LOGGER,
            logging.INFO,
            __file__,
            0,
            '%s - "%s %s HTTP/%s" %d',
            ("[redacted]", method, "[redacted]", "-", status),
            None,
        )
        record.__dict__.clear()
        record.__dict__.update(safe.__dict__)
        return True


ACCESS_LOGGER: Final = "uvicorn.access"
