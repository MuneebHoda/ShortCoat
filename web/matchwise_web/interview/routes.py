"""Bounded validated HTTP boundaries; cookies never authorize internal handlers."""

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

from ..config import WebSettings
from .ports import InterviewError, Principal
from .service import InterviewService


def _reply(status: int, content: dict[str, object]) -> JSONResponse:
    return JSONResponse(status_code=status, content=content, headers={"Cache-Control": "no-store"})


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
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 16384:
            raise InterviewError("invalid_message")
    return model.from_json(bytes(body), max_bytes=16384)


def _service_auth(request: Request) -> None:
    settings: WebSettings = request.app.state.settings
    configured = settings.agent_shared_secret
    supplied = request.headers.get("authorization", "")
    if configured is None or not hmac.compare_digest(
        supplied.encode("utf-8"), f"Bearer {configured.get_secret_value()}".encode()
    ):
        raise InterviewError("unauthorized")


async def _owner(request: Request, service: InterviewService) -> Principal:
    owner = await service.identity.authenticate(request)
    if owner is None or not owner.user_id:
        raise InterviewError("unauthorized")
    return owner


async def _safe(operation: Callable[[], Awaitable[dict[str, object]]]) -> JSONResponse:
    failure: tuple[int, ErrorCode] | None = None
    try:
        result = await operation()
    except InterviewError as error:
        mapping: dict[str, tuple[int, ErrorCode]] = {
            "unavailable": (503, "unavailable"),
            "setup_unavailable": (503, "unavailable"),
            "unauthorized": (401, "unauthorized"),
            "invalid_message": (400, "invalid_message"),
            "incompatible": (409, "incompatible"),
            "context_unavailable": (409, "unavailable"),
            "capacity_unavailable": (409, "busy"),
        }
        failure = mapping.get(error.code, (502, "start_failed"))
    except ValueError:
        failure = (400, "invalid_message")
    except Exception:
        failure = (502, "technical_failure")
    if failure is not None:
        return _failure(*failure)
    return _reply(200, result)


def add_interview_routes(application: FastAPI) -> None:
    @application.post("/api/interview/start", include_in_schema=False)
    async def start(request: Request) -> JSONResponse:
        async def operation() -> dict[str, object]:
            service = _service(request)
            owner = await _owner(request, service)
            value = await _read(request, StartRequest)
            result = await service.start(owner, value)
            return result.model_dump(mode="json", by_alias=True)

        return await _safe(operation)

    @application.post("/api/interview/{interview_id}/client-end", include_in_schema=False)
    async def client_end(interview_id: str, request: Request) -> JSONResponse:
        async def operation() -> dict[str, object]:
            service = _service(request)
            owner = await _owner(request, service)
            await _read(request, ClientEndRequest)
            await service.client_end(owner, UUID(interview_id))
            return {"schemaVersion": 1, "accepted": True}

        return await _safe(operation)

    @application.post("/internal/interview-context", include_in_schema=False)
    async def context(request: Request) -> JSONResponse:
        async def operation() -> dict[str, object]:
            _service_auth(request)
            value = await _read(request, ContextRequest)
            result = await _service(request).consume(value)
            return result.model_dump(mode="json", by_alias=True)

        return await _safe(operation)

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
