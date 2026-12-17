"""Default-deny entry rules shared by guarded public profiles."""

import hmac
import re

from fastapi import Request
from fastapi.responses import RedirectResponse, Response
from pydantic import SecretStr
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Receive, Scope, Send

from .auth.cookies import SESSION_COOKIE, read_cookie
from .auth.errors import AuthError
from .auth.service import AuthService

_PUBLIC = {"/", "/privacy.html", "/site.css", "/practice.svg", "/favicon.svg", "/sign-in"}
_STUDENT = {
    "/privacy",
    "/setup",
    "/setup/documents",
    "/setup/cv-review",
    "/setup/device-check",
    "/interview",
    "/report",
    "/coming-soon",
    "/error",
}
# These routes retain their own authentication, origin, role, resource and body checks.
# Explicit lists ensure new endpoints don't become reachable automatically.
_API = {
    "GET": {
        "/api/config",
        "/api/auth/me",
        "/api/allowance",
        "/api/privacy",
        "/api/survey",
        "/api/admin/metrics",
        "/api/admin/export.csv",
        "/api/admin/admission",
    },
    "POST": {
        "/api/auth/code",
        "/api/auth/logout",
        "/api/events",
        "/api/privacy/acknowledge",
        "/api/cv/parse",
        "/api/cv/review",
        "/api/cv/remove",
        "/api/cv/discard",
        "/api/interview/start",
        "/api/survey",
        "/api/admin/generate-code",
        "/api/admin/grant-extra",
        "/api/admin/admission",
    },
}
_PAUSED_API = {
    "GET": {"/api/config", "/api/auth/me", "/api/admin/metrics", "/api/admin/admission"},
    "POST": {"/api/auth/code", "/api/auth/logout", "/api/admin/generate-code"},
}
_ID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
_END = re.compile(rf"/api/interview/{_ID}/client-end")
_WORKER = re.compile(
    rf"/internal/(?:interview-context|events|interviews/{_ID}/(?:progress|end|usage))"
)
_NO_STORE = {"Cache-Control": "no-store"}


async def _document(request: Request) -> Response | None:
    """Check the current invite and role before sending a protected HTML entry point."""
    staff = request.url.path == "/admin"
    cookie = read_cookie(request, SESSION_COOKIE)
    if cookie is None:
        return None if staff else RedirectResponse("/sign-in", status_code=303, headers=_NO_STORE)
    service: AuthService | None = getattr(request.app.state, "auth_service", None)
    if service is None:
        return Response(status_code=503, headers=_NO_STORE)
    try:
        principal = await run_in_threadpool(service.current, cookie)
        if principal is None:
            # The admin document also hosts staff sign-in. No dashboard data is embedded.
            return (
                None if staff else RedirectResponse("/sign-in", status_code=303, headers=_NO_STORE)
            )
        if service.policy.is_admin_hash(principal.email_hash) != staff:
            return Response(status_code=403, headers=_NO_STORE)
    except AuthError:
        return Response(status_code=503, headers=_NO_STORE)
    return None


class PublicPilotMiddleware:
    def __init__(
        self, app: ASGIApp, *, host: str, health_token: SecretStr, paused: bool = False
    ) -> None:
        self.paused = paused
        self.app = app
        self.host = host
        self.health_token = health_token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] == "http":
            request = Request(scope)
            denied = await self._check(request)
            if denied is not None:
                await denied(scope, receive, send)
                return
        await self.app(scope, receive, send)

    async def _check(self, request: Request) -> Response | None:
        path = request.scope["path"]
        method = request.method
        headers = request.headers
        if headers.getlist("host") != [self.host]:
            return Response(status_code=403, headers=_NO_STORE)

        auth = headers.getlist("authorization")
        health = method == "GET" and path == "/api/health"
        if self.paused and not health:
            document = method in {"GET", "HEAD"} and (
                path in _PUBLIC or path in {"/setup", "/admin"} or path.startswith("/assets/")
            )
            if not document and path not in _PAUSED_API.get(method, set()):
                return Response(status_code=404, headers=_NO_STORE)
        if health or (method == "POST" and _WORKER.fullmatch(path)):
            if (
                len(auth) != 1
                or not auth[0].startswith("Bearer ")
                or request.scope["query_string"]
                or "origin" in headers
                or "cookie" in headers
                or any(name.startswith("sec-fetch-") for name in headers)
            ):
                return Response(status_code=401, headers=_NO_STORE)
            operator = hmac.compare_digest(
                auth[0].encode("latin-1"),
                b"Bearer " + self.health_token.get_secret_value().encode("ascii"),
            )
            if health != operator:
                return Response(status_code=401, headers=_NO_STORE)
            # Each internal handler still requires the worker secret and validates its binding.
            return None
        if auth:
            return Response(status_code=403, headers=_NO_STORE)
        if method in {"GET", "HEAD"}:
            if path in _PUBLIC or path.startswith("/assets/"):
                # The existing asset handler permits only reviewed, hashed files.
                return None
            if path in _STUDENT or path == "/admin":
                return await _document(request)
        if path in _API.get(method, set()) or (method == "POST" and _END.fullmatch(path)):
            return None
        return Response(status_code=404, headers=_NO_STORE)
