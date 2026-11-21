"""Only authenticated profile review data may leave the document boundary."""

import asyncio
import json
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from matchwise_core.schemas.cv import FactId
from pydantic import TypeAdapter
from starlette.types import Receive, Scope, Send

from ..privacy.routes import privacy_gate
from .auth import authenticate
from .errors import CvError, fail_cv
from .ingestion import _receive, _request_headers
from .limits import INGEST_TIMEOUT_SECONDS, MAX_OPERATION_BYTES
from .service import CvService
from .store import Reservation

_HEADERS = {"Cache-Control": "no-store", "Pragma": "no-cache", "Vary": "Cookie"}
_FACT_ID: TypeAdapter[str] = TypeAdapter(FactId)


def _error(failure: str) -> JSONResponse:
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
        "planner_disabled": 503,
        "planner_timeout": 503,
        "planner_failed": 503,
    }.get(failure, 422)
    return JSONResponse(
        {
            "code": failure,
            "message": "The document request could not be completed.",
            **({"processingOutcome": "INVALID"} if failure == "invalid_profile" else {}),
        },
        status_code=status,
        headers=_HEADERS,
    )


async def _operation(request: Request, *, removal: bool = False) -> tuple[UUID, tuple[str, ...]]:
    """Authenticate first; never cache a body or reflect JSON validation details."""
    await authenticate(request)
    raw = bytearray()
    value: object = None
    supplied: object = None
    identifier: object = None
    fact_ids: tuple[str, ...] = ()
    failure = "invalid_request"
    try:
        if request.url.query:
            fail_cv("invalid_request")
        media_type, parameters, length = _request_headers(request)
        if media_type != b"application/json" or parameters not in ({}, {b"charset": b"utf-8"}):
            fail_cv("unsupported_format")
        if length is not None and length > MAX_OPERATION_BYTES:
            fail_cv("resource_limit")
        async with asyncio.timeout(INGEST_TIMEOUT_SECONDS):
            received = await _receive(request, raw.extend, MAX_OPERATION_BYTES)
        if length is not None and length != received:
            fail_cv("invalid_request")

        def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
            result: dict[str, object] = {}
            for key, value in pairs:
                if key in result:
                    fail_cv("invalid_request")
                result[key] = value
            return result

        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        fields = {"setupId", "factIds"} if removal else {"setupId"}
        if not isinstance(value, dict) or value.keys() != fields:
            fail_cv("invalid_request")
        identifier = value["setupId"]
        if type(identifier) is not str or len(identifier) != 36:
            fail_cv("invalid_request")
        parsed = UUID(identifier)
        if str(parsed) != identifier:
            fail_cv("invalid_request")
        if removal:
            supplied = value["factIds"]
            if type(supplied) is not list or len(supplied) > 512:
                fail_cv("invalid_request")
            fact_ids = tuple(_FACT_ID.validate_python(item, strict=True) for item in supplied)
        return parsed, fact_ids
    except CvError as error:
        failure = error.code
    except TimeoutError:
        failure = "resource_limit"
    except Exception:
        pass
    finally:
        raw.clear()
        value = supplied = identifier = None
        fact_ids = ()
    fail_cv(failure)


def _service(request: Request) -> CvService:
    service: CvService | None = getattr(request.app.state, "cv_service", None)
    if service is None:
        fail_cv("unavailable")
    return service


class _ProfileResponse(JSONResponse):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.body = b""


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
        # #114: setup cannot be created before the current privacy notice is accepted.
        gate = await privacy_gate(request)
        if gate is not None:
            return gate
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
        return _error(failure)

    @application.post("/api/cv/review", include_in_schema=False)
    async def review(request: Request) -> Response:
        try:
            identifier, _ = await _operation(request)
            content = await _service(request).review(request, identifier)
            return _ProfileResponse(content, headers=_HEADERS)
        except CvError as error:
            return _error(error.code)
        except Exception:
            return _error("unavailable")

    @application.post("/api/cv/remove", include_in_schema=False)
    async def remove(request: Request) -> Response:
        try:
            identifier, fact_ids = await _operation(request, removal=True)
            content = await _service(request).remove(request, identifier, fact_ids)
            return _ProfileResponse(content, headers=_HEADERS)
        except CvError as error:
            return _error(error.code)
        except Exception:
            return _error("unavailable")

    @application.post("/api/cv/discard", include_in_schema=False)
    async def discard(request: Request) -> Response:
        try:
            identifier, _ = await _operation(request)
            await _service(request).discard(request, identifier)
            return Response(status_code=204, headers=_HEADERS)
        except CvError as error:
            return _error(error.code)
        except Exception:
            return _error("unavailable")
