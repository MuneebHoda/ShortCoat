"""Session-owned, uncached allowance reads with fixed public diagnostics."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..auth.service import AuthService
from ..interview.ports import InterviewError
from .errors import fail_allowance
from .service import AllowanceService


def add_allowance_routes(application: FastAPI) -> None:
    @application.get("/api/allowance", include_in_schema=False)
    async def allowance(request: Request) -> JSONResponse:
        status = 200
        content: dict[str, object]
        failure: str | None = None
        try:
            auth: AuthService | None = getattr(request.app.state, "auth_service", None)
            service: AllowanceService | None = getattr(request.app.state, "allowance_service", None)
            if auth is None:
                fail_allowance("unavailable")
            principal = await auth.authenticate(request)
            if principal is None:
                fail_allowance("unauthorized")
            if service is None:
                fail_allowance("unavailable")
            if request.url.query:
                fail_allowance("invalid_message")
            content = (await service.read(principal.user_id)).model_dump(mode="json", by_alias=True)
        except InterviewError as error:
            failure = error.code
        except Exception:
            failure = "unavailable"
        if failure is not None:
            status, message = {
                "unauthorized": (401, "Sign in is required."),
                "forbidden": (403, "Student access is required."),
                "invalid_message": (400, "The allowance request is invalid."),
            }.get(failure, (503, "Allowance is unavailable. Please try again later."))
            content = {"code": failure if status != 503 else "unavailable", "message": message}
        return JSONResponse(
            content,
            status_code=status,
            headers={"Cache-Control": "no-store", "Pragma": "no-cache", "Vary": "Cookie"},
        )
