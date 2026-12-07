"""`GET /api/privacy` and `POST /api/privacy/acknowledge`; fixed content-free replies."""

import asyncio
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from matchwise_core.interview_contracts import ContractError, WireModel
from starlette.concurrency import run_in_threadpool

from ..auth.errors import AuthError
from ..auth.routes import student_access_denied
from ..auth.service import AuthService, require_same_origin
from ..interview.ports import InterviewError
from . import PRIVACY_BODY_BYTES
from .store import PrivacyError, PrivacyStore

_STATUS = {
    "unauthorized": 401,
    "forbidden": 403,
    "invalid_message": 400,
    "conflict": 409,
}
_HEADERS = {"Cache-Control": "no-store"}


class AcknowledgeRequest(WireModel):
    schema_version: Literal[1]
    notice_version: int


def _reply(content: dict[str, object], status: int = 200) -> JSONResponse:
    return JSONResponse(content, status_code=status, headers=_HEADERS)


async def privacy_gate(request: Request) -> JSONResponse | None:
    """Before setup creation and interview start (#114): a signed-in student who has
    not acknowledged the current notice gets a fixed 403. Without a session the
    route's own authentication answers as before."""
    auth: AuthService | None = getattr(request.app.state, "auth_service", None)
    store: PrivacyStore | None = getattr(request.app.state, "privacy_store", None)
    try:
        principal = await auth.authenticate(request) if auth is not None else None
        if principal is None:
            return None
        if store is not None and await run_in_threadpool(
            store.acknowledged, UUID(principal.user_id)
        ):
            return None
    except InterviewError as error:
        if error.code == "forbidden":
            return student_access_denied()
    except Exception:
        pass
    return _reply(
        {
            "code": "privacy_acknowledgement_required",
            "message": "Review and accept the privacy notice before you continue.",
        },
        403,
    )


def add_privacy_routes(application: FastAPI) -> None:
    @application.api_route("/api/privacy", methods=["GET"], include_in_schema=False)
    @application.api_route("/api/privacy/acknowledge", methods=["POST"], include_in_schema=False)
    async def privacy(request: Request) -> JSONResponse:
        body = bytearray()
        try:
            require_same_origin(request)
            auth: AuthService | None = getattr(request.app.state, "auth_service", None)
            store: PrivacyStore | None = getattr(request.app.state, "privacy_store", None)
            if auth is None:
                raise PrivacyError("unavailable")
            principal = await auth.authenticate(request)
            if principal is None:
                raise PrivacyError("unauthorized")
            if store is None:
                raise PrivacyError("unavailable")
            owner = UUID(principal.user_id)
            if request.url.query:
                raise PrivacyError("invalid_message")
            if request.method == "GET":
                return _reply(await run_in_threadpool(store.status, owner))
            if (
                request.headers.get("content-type", "").split(";", 1)[0].strip()
                != "application/json"
            ):
                raise PrivacyError("invalid_message")
            async with asyncio.timeout(10):
                async for chunk in request.stream():
                    if len(chunk) > PRIVACY_BODY_BYTES - len(body):
                        raise PrivacyError("invalid_message")
                    body.extend(chunk)
            value = AcknowledgeRequest.from_json(bytes(body), max_bytes=PRIVACY_BODY_BYTES)
            return _reply(await run_in_threadpool(store.acknowledge, owner, value.notice_version))
        except (
            PrivacyError,
            InterviewError,
            ContractError,
            AuthError,
            ValueError,
            TimeoutError,
        ) as error:
            code = "invalid_message"
            if isinstance(error, (PrivacyError, InterviewError)):
                code = error.code
            elif isinstance(error, AuthError):
                code = "forbidden"
            return _reply({"schemaVersion": 1, "code": code}, _STATUS.get(code, 503))
        finally:
            body.clear()
