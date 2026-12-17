"""Every admin data/export/tool route verifies the current server-side admin policy."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from matchwise_core.interview_contracts import ContractError
from starlette.concurrency import run_in_threadpool

from ..allowance.contracts import AdmissionInput
from ..allowance.service import AllowanceService
from ..auth.codes import derive_code
from ..auth.cookies import SESSION_COOKIE, read_cookie
from ..auth.errors import AuthError, fail_auth
from ..auth.service import AuthService
from ..interview.ports import InterviewError, Principal
from .models import CodeInput, Filters, GrantInput
from .service import AdminService, export_csv

HEADERS = {"Cache-Control": "no-store", "Pragma": "no-cache", "Vary": "Cookie"}
ADMIN_BODY_BYTES = 2048


async def _admin(request: Request) -> tuple[AuthService, Principal]:
    # An unconfigured service cannot turn anonymous access into a permissive path.
    if read_cookie(request, SESSION_COOKIE) is None:
        fail_auth("unauthorized")
    auth: AuthService | None = getattr(request.app.state, "auth_service", None)
    if auth is None:
        fail_auth("unavailable")
    return auth, await auth.require_admin(request)


def _service(request: Request) -> AdminService:
    value: AdminService | None = getattr(request.app.state, "admin_service", None)
    if value is None:
        fail_auth("unavailable")
    return value


def _filters(request: Request) -> Filters:
    params = request.query_params
    if any(
        key not in {"start", "end", "specialty"} or len(params.getlist(key)) != 1 for key in params
    ):
        fail_auth("invalid_request")
    end = datetime.now(UTC).date()
    # JSON validation handles ISO dates and bounded enums without coercing extra keys.
    import json

    return Filters.from_json(
        json.dumps(
            {
                "start": params.get("start", (end - timedelta(days=29)).isoformat()),
                "end": params.get("end", end.isoformat()),
                "specialty": params.get("specialty") or None,
            }
        )
    )


async def _body(request: Request) -> bytes:
    if request.url.query or request.headers.getlist("content-type") != ["application/json"]:
        fail_auth("invalid_request")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > ADMIN_BODY_BYTES:
            fail_auth("invalid_request")
        data.extend(chunk)
    return bytes(data)


async def _safe(operation: Callable[[], Awaitable[Response]]) -> Response:
    failure: str | None = None
    try:
        response = await operation()
    except AuthError as error:
        failure = error.code
    except ContractError:
        failure = "invalid_request"
    except InterviewError as error:
        failure = "invalid_request" if error.code == "invalid_message" else "unavailable"
    except Exception:
        failure = "unavailable"
    if failure is not None:
        status, message = {
            "unauthorized": (401, "Sign in is required."),
            "forbidden": (403, "Administrator access is required."),
            "invalid_credentials": (400, "The pilot recipient is invalid."),
            "invalid_request": (400, "The admin request is invalid."),
        }.get(failure, (503, "Admin tools are unavailable. Please try again."))
        return JSONResponse(
            {"code": failure if status != 503 else "unavailable", "message": message},
            status_code=status,
            headers=HEADERS,
        )
    return response


def add_admin_routes(application: FastAPI, *, paused: bool = False) -> None:
    @application.get("/api/admin/metrics", include_in_schema=False)
    async def metrics(request: Request) -> Response:
        async def operation() -> Response:
            await _admin(request)
            result = await run_in_threadpool(_service(request).dashboard, _filters(request))
            return JSONResponse(result.model_dump(mode="json", by_alias=True), headers=HEADERS)

        return await _safe(operation)

    @application.post("/api/admin/generate-code", include_in_schema=False)
    async def code(request: Request) -> Response:
        async def operation() -> Response:
            auth, _ = await _admin(request)
            value = CodeInput.from_json(await _body(request), max_bytes=ADMIN_BODY_BYTES)
            recipient = value.email.get_secret_value()
            if not auth.policy.is_invited_hash(auth.policy.email_hash(recipient)):
                fail_auth("invalid_request")
            settings = auth.policy.require()
            assert settings.pilot_code_secret is not None
            result = derive_code(recipient, settings.pilot_code_secret, settings.pilot_code_version)
            return JSONResponse({"code": result}, headers=HEADERS)

        return await _safe(operation)

    def _allowance(request: Request) -> AllowanceService:
        allowance: AllowanceService | None = getattr(request.app.state, "allowance_service", None)
        if allowance is None:
            fail_auth("unavailable")
        return allowance

    @application.get("/api/admin/admission", include_in_schema=False)
    async def admission(request: Request) -> Response:
        """Release operator view (#109): pause state and pending/started counts only."""

        async def operation() -> Response:
            await _admin(request)
            service = _allowance(request)
            status = await service.locked_admission() if paused else await service.admission()
            return JSONResponse(status.model_dump(mode="json", by_alias=True), headers=HEADERS)

        return await _safe(operation)

    if paused:
        return

    @application.get("/api/admin/export.csv", include_in_schema=False)
    async def export(request: Request) -> Response:
        async def operation() -> Response:
            await _admin(request)
            result = await run_in_threadpool(_service(request).dashboard, _filters(request))
            return Response(
                export_csv(result),
                media_type="text/csv; charset=utf-8",
                headers=HEADERS
                | {
                    "Content-Disposition": 'attachment; filename="shortcoat-aggregates.csv"',
                },
            )

        return await _safe(operation)

    @application.post("/api/admin/admission", include_in_schema=False)
    async def set_admission(request: Request) -> Response:
        async def operation() -> Response:
            await _admin(request)
            body = await _body(request)
            invalid = False
            try:
                value = AdmissionInput.model_validate_json(body)
            except ValueError:
                invalid = True
            if invalid:
                fail_auth("invalid_request")
            status = await _allowance(request).set_admission(value.paused)
            return JSONResponse(status.model_dump(mode="json", by_alias=True), headers=HEADERS)

        return await _safe(operation)

    @application.post("/api/admin/grant-extra", include_in_schema=False)
    async def grant(request: Request) -> Response:
        async def operation() -> Response:
            auth, principal = await _admin(request)
            value = GrantInput.from_json(await _body(request), max_bytes=ADMIN_BODY_BYTES)
            hashed = auth.policy.email_hash(value.email.get_secret_value())
            if not auth.policy.is_invited_hash(hashed):
                fail_auth("invalid_request")
            allowance: AllowanceService | None = getattr(
                request.app.state, "allowance_service", None
            )
            if allowance is None:
                fail_auth("unavailable")
            await allowance.issue_grant(value.request_id, hashed, principal.user_id)
            return JSONResponse({"granted": True}, headers=HEADERS)

        return await _safe(operation)
