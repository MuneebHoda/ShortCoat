"""Authenticated same-origin bounded requests; fixed content-free diagnostics."""

import asyncio
from typing import cast
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from matchwise_core.interview_contracts import ContractError
from starlette.concurrency import run_in_threadpool

from ..auth.errors import AuthError
from ..auth.service import AuthService, require_same_origin
from ..interview.ports import InterviewError
from .contracts import SURVEY_BODY_BYTES, Context, SurveyRequest
from .store import SurveyError, SurveyStore


def add_survey_routes(application: FastAPI) -> None:
    @application.api_route("/api/survey", methods=["GET", "POST"], include_in_schema=False)
    async def survey(request: Request) -> JSONResponse:
        body = bytearray()
        status = 200
        content: dict[str, object]
        try:
            require_same_origin(request)
            auth: AuthService | None = getattr(request.app.state, "auth_service", None)
            store: SurveyStore | None = getattr(request.app.state, "survey_store", None)
            if auth is None:
                raise SurveyError("unavailable")
            principal = await auth.authenticate(request)
            if principal is None:
                raise SurveyError("unauthorized")
            if store is None:
                raise SurveyError("unavailable")
            owner = UUID(principal.user_id)
            if request.method == "GET":
                query = request.query_params
                if (
                    set(query) - {"context", "interviewId"}
                    or len(query.multi_items()) != len(query)
                    or query.get("context") not in {"pre_interview", "post_report", "coming_soon"}
                ):
                    raise SurveyError("invalid_message")
                context = cast(Context, query["context"])
                interview = UUID(query["interviewId"]) if "interviewId" in query else None
                if (interview is None) != (context == "coming_soon"):
                    raise SurveyError("invalid_message")
                content = await run_in_threadpool(store.status, owner, context, interview)
            else:
                if (
                    request.url.query
                    or request.headers.get("content-type", "").split(";", 1)[0].strip()
                    != "application/json"
                ):
                    raise SurveyError("invalid_message")
                async with asyncio.timeout(10):
                    async for chunk in request.stream():
                        if len(chunk) > SURVEY_BODY_BYTES - len(body):
                            raise SurveyError("invalid_message")
                        body.extend(chunk)
                value = SurveyRequest.from_json(bytes(body), max_bytes=SURVEY_BODY_BYTES)
                content = await run_in_threadpool(store.submit, owner, value)
        except (
            SurveyError,
            InterviewError,
            ContractError,
            AuthError,
            ValueError,
            TimeoutError,
        ) as error:
            code = "invalid_message"
            if isinstance(error, (SurveyError, InterviewError)):
                code = error.code
            elif isinstance(error, AuthError):
                code = "forbidden"
            status = {
                "unauthorized": 401,
                "forbidden": 403,
                "invalid_message": 400,
                "not_found": 404,
                "conflict": 409,
                "rate_limited": 429,
            }.get(code, 503)
            eligible = error.eligible if isinstance(error, SurveyError) else None
            content = {
                "schemaVersion": 1,
                "code": code,
                "nextEligibleAt": eligible.isoformat() if eligible else None,
            }
        except Exception:
            status = 503
            content = {"schemaVersion": 1, "code": "unavailable", "nextEligibleAt": None}
        finally:
            body.clear()
        return JSONResponse(
            content,
            status_code=status,
            headers={"Cache-Control": "no-store", "Pragma": "no-cache", "Vary": "Cookie"},
        )
