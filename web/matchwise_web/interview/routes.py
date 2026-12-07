"""Bounded validated HTTP boundaries; cookies never authorize internal handlers."""

import asyncio
import hmac
from collections.abc import Awaitable, Callable
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from matchwise_core.interview_contracts import (
    ERROR_MESSAGES,
    ClientEndRequest,
    ContextRequest,
    EndRequest,
    ErrorCode,
    EventRequest,
    ProgressRequest,
    StartRequest,
    UsageRequest,
    WireModel,
)
from starlette.types import Receive, Scope, Send

from ..auth.routes import student_access_denied
from ..auth.service import AuthService
from ..config import WebSettings
from ..privacy.routes import privacy_gate
from .ports import InterviewError, Principal
from .service import InterviewService

# Existing browser start/end and agent internal JSON bound.
INTERVIEW_BODY_BYTES = 16384


class _EphemeralResponse(JSONResponse):
    def __init__(
        self,
        status: int,
        content: dict[str, object],
        on_failure: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        super().__init__(status_code=status, content=content, headers={"Cache-Control": "no-store"})
        self._on_failure = on_failure

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        delivered = False
        failed = cancelled = cleanup_failed = False
        try:
            await super().__call__(scope, receive, send)
            delivered = True
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            failed = True
        finally:
            self.body = b""
        callback, self._on_failure = self._on_failure, None
        cleanup: asyncio.Future[None] | None = None
        if not delivered and callback is not None:
            cleanup = asyncio.ensure_future(callback())
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    cancelled = True
                except Exception:
                    break
            try:
                cleanup.result()
            except asyncio.CancelledError:
                cancelled = True
            except Exception:
                cleanup_failed = True
        callback = cleanup = None
        if cancelled:
            raise asyncio.CancelledError("interview: response_cancelled")
        if failed or cleanup_failed:
            raise InterviewError("cleanup_failed" if cleanup_failed else "start_failed")


def _reply(
    status: int,
    content: dict[str, object],
    on_failure: Callable[[], Awaitable[None]] | None = None,
) -> JSONResponse:
    return _EphemeralResponse(status, content, on_failure)


def _failure(status: int, code: ErrorCode) -> JSONResponse:
    return _reply(status, {"schemaVersion": 1, "code": code, "message": ERROR_MESSAGES[code]})


def _service(request: Request) -> InterviewService:
    service: InterviewService | None = getattr(request.app.state, "interview_service", None)
    if service is None:
        raise InterviewError("unavailable")
    return service


async def _read[Model: WireModel](request: Request, model: type[Model]) -> Model:
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise InterviewError("invalid_message")
    body = bytearray()
    chunk = b""
    try:
        async for chunk in request.stream():
            if len(chunk) > INTERVIEW_BODY_BYTES - len(body):
                raise InterviewError("invalid_message")
            body.extend(chunk)
        return model.from_json(bytes(body), max_bytes=INTERVIEW_BODY_BYTES)
    finally:
        body.clear()
        chunk = b""


def _service_auth(request: Request) -> None:
    settings: WebSettings = request.app.state.settings
    configured = settings.agent_shared_secret
    supplied = request.headers.getlist("authorization")
    # Server-to-server calls carry no browser context. Browsers always attach
    # Fetch Metadata (and Origin on POST), so a page cannot use a leaked secret.
    browser = any(
        name.lower() == "origin" or name.lower().startswith("sec-fetch-")
        for name in request.headers
    )
    if (
        configured is None
        or browser
        or len(supplied) != 1
        or not hmac.compare_digest(
            supplied[0].encode("utf-8"), f"Bearer {configured.get_secret_value()}".encode()
        )
    ):
        raise InterviewError("unauthorized")


async def _browser_owner(request: Request) -> tuple[InterviewService, Principal]:
    auth: AuthService | None = getattr(request.app.state, "auth_service", None)
    if auth is None:
        service = _service(request)
        owner = await service.identity.authenticate(request)
    else:
        owner = await auth.authenticate(request)
        service = _service(request)
    if owner is None or not owner.user_id:
        raise InterviewError("unauthorized")
    return service, owner


async def _safe(
    operation: Callable[[], Awaitable[dict[str, object]]],
    on_failure: Callable[[], Awaitable[None]] | None = None,
) -> JSONResponse:
    failure: tuple[int, ErrorCode] | None = None
    try:
        result = await operation()
    except InterviewError as error:
        if error.code == "forbidden":
            return student_access_denied()
        mapping: dict[str, tuple[int, ErrorCode]] = {
            "unavailable": (503, "unavailable"),
            "setup_unavailable": (503, "unavailable"),
            "unauthorized": (401, "unauthorized"),
            "invalid_message": (400, "invalid_message"),
            "incompatible": (409, "incompatible"),
            "setup_mismatch": (409, "incompatible"),
            "context_unavailable": (409, "unavailable"),
            "capacity_unavailable": (409, "busy"),
            "admission_paused": (503, "paused"),
        }
        failure = mapping.get(error.code, (502, "start_failed"))
    except ValueError:
        failure = (400, "invalid_message")
    except Exception:
        failure = (502, "technical_failure")
    if failure is not None:
        return _failure(*failure)
    return _reply(200, result, on_failure)


def add_interview_routes(application: FastAPI) -> None:
    @application.post("/api/interview/start", include_in_schema=False)
    async def start(request: Request) -> JSONResponse:
        # #114: no interview starts before the current privacy notice is accepted.
        gate = await privacy_gate(request)
        if gate is not None:
            return gate
        binding: tuple[str, UUID] | None = None

        async def operation() -> dict[str, object]:
            nonlocal binding
            service, owner = await _browser_owner(request)
            value = await _read(request, StartRequest)
            try:
                result = await service.start(owner, value, http_request=request)
            except InterviewError as error:
                if error.code == "unauthorized":
                    # The owner may have become an administrator while admission was pending.
                    await _browser_owner(request)
                raise
            binding = (owner.user_id, result.interview_id)
            return result.model_dump(mode="json", by_alias=True)

        async def failed_delivery() -> None:
            if binding is not None:
                await _service(request).start_response_failed(*binding)

        return await _safe(operation, failed_delivery)

    @application.post("/api/interview/{interview_id}/client-end", include_in_schema=False)
    async def client_end(interview_id: str, request: Request) -> JSONResponse:
        async def operation() -> dict[str, object]:
            service, owner = await _browser_owner(request)
            await _read(request, ClientEndRequest)
            await service.client_end(owner, UUID(interview_id))
            return {"schemaVersion": 1, "accepted": True}

        return await _safe(operation)

    @application.post("/internal/interview-context", include_in_schema=False)
    async def context(request: Request) -> JSONResponse:
        binding: tuple[UUID, str] | None = None

        async def operation() -> dict[str, object]:
            nonlocal binding
            _service_auth(request)
            value = await _read(request, ContextRequest)
            result = await _service(request).consume(value)
            binding = (value.interview_id, value.job_id)
            return result.model_dump(mode="json", by_alias=True)

        async def failed_delivery() -> None:
            if binding is not None:
                await _service(request).end(
                    binding[0],
                    EndRequest(
                        schema_version=1,
                        job_id=binding[1],
                        reason="error",
                        error_code="context_lost",
                    ),
                )

        return await _safe(operation, failed_delivery)

    @application.post("/internal/interviews/{interview_id}/progress", include_in_schema=False)
    async def progress(interview_id: str, request: Request) -> JSONResponse:
        async def operation() -> dict[str, object]:
            _service_auth(request)
            value = await _read(request, ProgressRequest)
            await _service(request).progress(UUID(interview_id), value)
            return {"schemaVersion": 1, "accepted": True}

        return await _safe(operation)

    @application.post("/internal/interviews/{interview_id}/end", include_in_schema=False)
    async def end(interview_id: str, request: Request) -> JSONResponse:
        async def operation() -> dict[str, object]:
            _service_auth(request)
            value = await _read(request, EndRequest)
            await _service(request).end(UUID(interview_id), value)
            return {"schemaVersion": 1, "accepted": True}

        return await _safe(operation)

    @application.post("/internal/interviews/{interview_id}/usage", include_in_schema=False)
    async def usage(interview_id: str, request: Request) -> JSONResponse:
        async def operation() -> dict[str, object]:
            _service_auth(request)
            value = await _read(request, UsageRequest)
            await _service(request).usage(UUID(interview_id), value)
            return {"schemaVersion": 1, "accepted": True}

        return await _safe(operation)

    @application.post("/internal/events", include_in_schema=False)
    async def event(request: Request) -> JSONResponse:
        async def operation() -> dict[str, object]:
            _service_auth(request)
            value = await _read(request, EventRequest)
            await _service(request).event(value)
            return {"schemaVersion": 1, "accepted": True}

        return await _safe(operation)
