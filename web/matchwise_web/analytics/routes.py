"""Same-origin public events: no client-selected user, visitor, timestamp or usage."""

import asyncio
import hashlib
import hmac
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from matchwise_core.interview_contracts import ContractError
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from starlette.concurrency import run_in_threadpool

from ..auth.cookies import (
    SESSION_COOKIE,
    VISITOR_COOKIE,
    VISITOR_PROOF_COOKIE,
    VISITOR_SECONDS,
    read_cookie,
)
from ..auth.errors import AuthError
from ..auth.service import AuthService, require_same_origin
from ..db.errors import MetadataError
from .contracts import EVENT_BODY_BYTES, ClientEvent
from .service import AnalyticsService


def add_analytics_routes(application: FastAPI) -> None:
    # Process-local abuse bound, independent of authentication/allowance limits.
    # Peer addresses are hashed with a process-only random key; no proxy header,
    # raw address or request content enters storage or diagnostic responses.
    salt = os.urandom(32)

    def peer_key(request: Request) -> str:
        peer = request.client.host if request.client is not None else "unknown"
        return hmac.new(salt, peer.encode(), hashlib.sha256).hexdigest()

    limiter = Limiter(key_func=peer_key, config_filename=os.devnull, auto_check=True)

    async def rate_limited(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse(
            {"code": "rate_limited"},
            status_code=429,
            headers={"Cache-Control": "no-store", "Retry-After": "60"},
        )

    application.add_exception_handler(RateLimitExceeded, rate_limited)

    @application.post("/api/events", include_in_schema=False)
    @limiter.limit("60/minute")
    async def event(request: Request) -> JSONResponse:
        body = bytearray()
        visitor = None
        status, code = 200, "accepted"
        try:
            require_same_origin(request)
            if (
                request.url.query
                or request.headers.get("content-type", "").split(";", 1)[0].strip()
                != "application/json"
            ):
                raise ContractError()
            analytics: AnalyticsService | None = request.app.state.analytics_service
            auth: AuthService | None = request.app.state.auth_service
            if analytics is None or auth is None:
                return JSONResponse(
                    {"code": "unavailable"}, status_code=503, headers={"Cache-Control": "no-store"}
                )
            visitor = auth.codec().visitor(
                read_cookie(request, VISITOR_COOKIE), read_cookie(request, VISITOR_PROOF_COOKIE)
            )
            async with asyncio.timeout(10):
                async for chunk in request.stream():
                    if len(chunk) > EVENT_BODY_BYTES - len(body):
                        raise ContractError()
                    body.extend(chunk)
            value = ClientEvent.from_json(bytes(body), max_bytes=EVENT_BODY_BYTES)
            principal = await run_in_threadpool(auth.current, read_cookie(request, SESSION_COOKIE))
            if value.interview_id is not None and principal is None:
                status, code = 401, "unauthorized"
            else:
                await run_in_threadpool(
                    analytics.store.public_event,
                    visitor.id,
                    principal.user_id if principal is not None else None,
                    value.event_id,
                    value.type,
                    value.interview_id,
                    value.specialty,
                )
        except (ContractError, TimeoutError):
            status, code = 400, "invalid_message"
        except AuthError:
            status, code = 403, "unauthorized"
        except MetadataError:
            status, code = 400, "invalid_message"
        except Exception:
            status, code = 503, "unavailable"
        finally:
            body.clear()
        response = JSONResponse(
            {"schemaVersion": 1, "code": code},
            status_code=status,
            headers={"Cache-Control": "no-store"},
        )
        if visitor is not None and visitor.is_new:
            for name, cookie_value in (
                (VISITOR_COOKIE, str(visitor.id)),
                (VISITOR_PROOF_COOKIE, visitor.proof.get_secret_value()),
            ):
                response.set_cookie(
                    name,
                    cookie_value,
                    max_age=VISITOR_SECONDS,
                    path="/",
                    secure=True,
                    httponly=True,
                    samesite="lax",
                )
        return response
