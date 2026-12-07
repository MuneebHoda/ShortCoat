"""Small, same-origin HTTP surface; credentials travel only in secure cookies."""

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .cookies import (
    SESSION_COOKIE,
    SESSION_SECONDS,
    VISITOR_COOKIE,
    VISITOR_PROOF_COOKIE,
    VISITOR_SECONDS,
    Visitor,
    read_cookie,
)
from .errors import AuthCode, AuthError, fail_auth
from .inputs import AUTH_BODY_BYTES, LogoutInput
from .service import AuthService, discard_private_setup, require_same_origin

if TYPE_CHECKING:
    from ..analytics.service import AnalyticsService

_ERRORS: dict[AuthCode, tuple[int, str]] = {
    "invalid_credentials": (401, "That email and code don't match an invited account."),
    "unauthorized": (401, "Sign in is required."),
    "forbidden": (403, "This request is not permitted."),
    "invalid_request": (400, "The sign-in request is invalid."),
    "rate_limited": (429, "Too many sign-in attempts. Please try again later."),
    "unavailable": (503, "Sign-in is unavailable. Please try again later."),
}


def _service(request: Request) -> AuthService:
    service: AuthService | None = getattr(request.app.state, "auth_service", None)
    if service is None:
        fail_auth("unavailable")
    return service


def _reply(content: dict[str, object], status: int = 200) -> JSONResponse:
    return JSONResponse(
        content,
        status_code=status,
        headers={"Cache-Control": "no-store", "Pragma": "no-cache", "Vary": "Cookie"},
    )


def _failure(code: AuthCode) -> JSONResponse:
    status, message = _ERRORS[code]
    content: dict[str, object] = {"code": code, "message": message}
    if code == "invalid_credentials":
        content["contact"] = "mtnasim@illinois.edu"
    return _reply(content, status)


def student_access_denied() -> JSONResponse:
    return _reply(
        {"schemaVersion": 1, "code": "forbidden", "message": "Student access is required."}, 403
    )


def _clear_session(response: JSONResponse) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="lax")


def _visitor(response: JSONResponse, visitor: Visitor) -> None:
    if not visitor.is_new:
        return
    for name, value in (
        (VISITOR_COOKIE, str(visitor.id)),
        (VISITOR_PROOF_COOKIE, visitor.proof.get_secret_value()),
    ):
        response.set_cookie(
            name,
            value,
            max_age=VISITOR_SECONDS,
            path="/",
            secure=True,
            httponly=True,
            samesite="lax",
        )


async def _read(request: Request, *, allow_empty: bool = False) -> bytes:
    if request.url.query:
        fail_auth("invalid_request")
    content_types = request.headers.getlist("content-type")
    if len(content_types) > 1:
        fail_auth("invalid_request")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > AUTH_BODY_BYTES:
            fail_auth("invalid_request")
        body.extend(chunk)
    if not body and allow_empty:
        return b""
    if not content_types or content_types[0].split(";", 1)[0].strip().lower() != "application/json":
        fail_auth("invalid_request")
    return bytes(body)


async def _safe(operation: Callable[[], Awaitable[JSONResponse]]) -> JSONResponse:
    failure: AuthCode | None = None
    try:
        result = await operation()
    except AuthError as error:
        failure = error.code
    except Exception:
        failure = "unavailable"
    return _failure(failure) if failure is not None else result


def add_auth_routes(application: FastAPI) -> None:
    @application.post("/api/auth/code", include_in_schema=False)
    async def login(request: Request) -> JSONResponse:
        visitor: Visitor | None = None

        async def operation() -> JSONResponse:
            nonlocal visitor
            require_same_origin(request)
            service = _service(request)
            visitor = service.codec().visitor(
                read_cookie(request, VISITOR_COOKIE), read_cookie(request, VISITOR_PROOF_COOKIE)
            )
            analytics: AnalyticsService | None = getattr(
                request.app.state, "analytics_service", None
            )
            if analytics is not None:
                try:
                    await analytics.server_event(visitor.id, None, "sign_in_attempt")
                except Exception:
                    pass  # Metadata availability cannot change the authentication outcome.
            raw = await _read(request)
            result = await run_in_threadpool(service.login, raw, visitor)
            if analytics is not None:
                try:
                    principal = await run_in_threadpool(
                        service.current, result.cookie.get_secret_value()
                    )
                    if principal is not None:
                        await analytics.server_event(
                            visitor.id, principal.user_id, "sign_in_success"
                        )
                except Exception:
                    pass  # Only identifiers cross the analytics boundary; never credentials.
            response = _reply({"authenticated": True, "isAdmin": result.is_admin})
            response.set_cookie(
                SESSION_COOKIE,
                result.cookie.get_secret_value(),
                max_age=SESSION_SECONDS,
                expires=result.expires_at,
                path="/",
                secure=True,
                httponly=True,
                samesite="lax",
            )
            return response

        response = await _safe(operation)
        if visitor is not None:
            _visitor(response, visitor)
        return response

    @application.get("/api/auth/me", include_in_schema=False)
    async def current(request: Request) -> JSONResponse:
        async def operation() -> JSONResponse:
            require_same_origin(request)
            if request.url.query:
                fail_auth("invalid_request")
            service = _service(request)
            cookie = read_cookie(request, SESSION_COOKIE)
            principal = await run_in_threadpool(service.current, cookie)
            if principal is None:
                discard_private_setup(request, service.codec().session_digest(cookie))
                fail_auth("unauthorized")
            is_admin = service.policy.is_admin_hash(principal.email_hash)
            if is_admin:
                discard_private_setup(request, service.codec().session_digest(cookie))
            return _reply({"authenticated": True, "isAdmin": is_admin})

        return await _safe(operation)

    @application.post("/api/auth/logout", include_in_schema=False)
    async def logout(request: Request) -> JSONResponse:
        async def operation() -> JSONResponse:
            require_same_origin(request)
            service = _service(request)
            LogoutInput.parse(await _read(request, allow_empty=True))
            cookie = read_cookie(request, SESSION_COOKIE)
            discard_private_setup(request, service.codec().session_digest(cookie))
            await run_in_threadpool(service.logout, cookie)
            return _reply({"authenticated": False, "isAdmin": False})

        response = await _safe(operation)
        _clear_session(response)
        return response
