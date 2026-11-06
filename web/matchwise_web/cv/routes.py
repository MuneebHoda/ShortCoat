"""Only authenticated profile review data may leave the document boundary."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from .errors import CvError, fail_cv
from .service import CvService
from .store import Reservation

_HEADERS = {"Cache-Control": "no-store", "Pragma": "no-cache", "Vary": "Cookie"}


class _ReviewResponse(JSONResponse):
    def __init__(
        self, content: dict[str, object], service: CvService, reservation: Reservation
    ) -> None:
        super().__init__(content, headers=_HEADERS)
        self._service = service
        self._reservation = reservation

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        delivered = False
        try:
            await super().__call__(scope, receive, send)
            self._service.delivered(self._reservation)
            delivered = True
        finally:
            self.body = b""
            if not delivered:
                self._service.store.abort(self._reservation)


def add_cv_routes(application: FastAPI) -> None:
    @application.post("/api/cv/parse", include_in_schema=False)
    async def parse(request: Request) -> JSONResponse:
        failure: str | None = None
        reservation: Reservation | None = None
        service: CvService | None = None
        try:
            service = getattr(request.app.state, "cv_service", None)
            if service is None:
                fail_cv("unavailable")
            content, reservation = await service.parse(request)
            return _ReviewResponse(content, service, reservation)
        except CvError as error:
            failure = error.code
        except Exception:
            failure = "unavailable"
        if service is not None and reservation is not None:
            service.store.abort(reservation)
        status = {
            "unauthorized": 401,
            "forbidden": 403,
            "not_found": 404,
            "expired": 404,
            "invalid_request": 400,
            "unsupported_format": 415,
            "file_too_large": 413,
            "empty_file": 400,
            "busy": 503,
            "unavailable": 503,
        }.get(failure, 422)
        return JSONResponse(
            {"code": failure, "message": "The document request could not be completed."},
            status_code=status,
            headers=_HEADERS,
        )
