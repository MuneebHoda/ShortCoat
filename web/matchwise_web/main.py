"""Validate private startup configuration and expose only reviewed public metadata."""

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from matchwise_core.instructions import (
    DEVELOPMENT_SPECIALTIES,
    PRODUCTION_SPECIALTIES,
    InstructionSets,
    load_instruction_sets,
)
from pydantic import BaseModel, SecretStr
from starlette.concurrency import run_in_threadpool

from . import _revision
from .admin.routes import add_admin_routes
from .admin.service import AdminService
from .allowance.routes import add_allowance_routes
from .allowance.service import AllowanceService
from .analytics.routes import add_analytics_routes
from .analytics.service import AnalyticsService
from .auth.routes import add_auth_routes
from .auth.service import AuthService
from .config import PausedWebSettings, WebSettings
from .cv.planner import build_setup_planner
from .cv.routes import add_cv_routes
from .cv.service import CvService
from .development_audio import ClientFactory, add_development_audio_route
from .http_security import (
    ACCESS_LOGGER,
    AccessLogMiddleware,
    AccessLogRedaction,
    ContentFreeErrorMiddleware,
    RequestBoundaryMiddleware,
    SecurityHeadersMiddleware,
    security_headers,
    validation_failure,
)
from .interview.composition import build_interview_service
from .interview.routes import add_interview_routes
from .interview.service import InterviewService
from .privacy.routes import add_privacy_routes
from .privacy.store import PrivacyStore
from .public_config import PublicConfig, build_public_config
from .public_pilot import PublicPilotMiddleware
from .spa import add_frontend_routes
from .surveys.routes import add_survey_routes
from .surveys.store import SurveyStore


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


def create_app(
    *,
    public_pilot: tuple[str, SecretStr] | None = None,
    public_profile: Literal[
        "public-synthetic", "public-production", "public-paused"
    ] = "public-synthetic",
    environ: Mapping[str, str] | None = None,
    instruction_root: Path | None = None,
    frontend_root: Path | None = None,
    development_audio_client_factory: ClientFactory | None = None,
    interview_client_factory: ClientFactory | None = None,
    interview_service_factory: Callable[[WebSettings, InstructionSets], InterviewService]
    | None = None,
    auth_service_factory: Callable[[WebSettings], AuthService] | None = None,
    allowance_service_factory: Callable[[WebSettings], AllowanceService] | None = None,
    cv_service_factory: Callable[[WebSettings], CvService] | None = None,
    analytics_service_factory: Callable[[WebSettings], AnalyticsService] | None = None,
    admin_service_factory: Callable[[WebSettings], AdminService] | None = None,
    survey_store_factory: Callable[[WebSettings], SurveyStore] | None = None,
    privacy_store_factory: Callable[[WebSettings], PrivacyStore] | None = None,
) -> FastAPI:
    """Create the ASGI app; validate on startup without reading secret files."""
    paused = public_profile == "public-paused"
    if public_profile != "public-synthetic" and public_pilot is None:
        raise ValueError("public_guard_required")

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        settings = (PausedWebSettings if paused else WebSettings).from_environment(environ)
        if paused and (
            public_pilot is None or settings.public_origin != f"https://{public_pilot[0]}"
        ):
            raise ValueError("public_guard_required")
        # The web and the production agent load the same owner-approved list (D2).
        instructions = load_instruction_sets(
            instruction_root if instruction_root is not None else Path("instruction-sets"),
            enabled_specialties=PRODUCTION_SPECIALTIES
            if settings.app_env == "production"
            else DEVELOPMENT_SPECIALTIES,
        )
        application.state.settings = settings
        # Invalid header inputs (for example the LiveKit origin) fail startup.
        application.state.security_headers = security_headers(settings)
        application.state.instructions = instructions
        application.state.public_config = build_public_config(
            settings, instructions.public_specialties
        )
        service = (
            interview_service_factory(settings, instructions)
            if not paused and interview_service_factory is not None
            else None
        )
        application.state.interview_service = service
        auth = (
            auth_service_factory(settings)
            if auth_service_factory is not None
            else AuthService.from_settings(lambda: application.state.settings)
        )
        application.state.auth_service = auth
        allowance = (
            allowance_service_factory(settings)
            if allowance_service_factory is not None
            else AllowanceService.from_settings(settings)
        )
        application.state.allowance_service = allowance
        # If optional provider construction fails, unwind already-owned startup
        # dependencies. Successful startup transfers them to the normal shutdown below.
        async with AsyncExitStack() as startup:
            if auth is not None:
                startup.push_async_callback(run_in_threadpool, auth.close)
            if allowance is not None:
                startup.push_async_callback(allowance.aclose)
            if service is not None:
                startup.push_async_callback(service.aclose)
            admin = (
                admin_service_factory(settings)
                if admin_service_factory is not None
                else AdminService.from_settings(settings, instructions.instruction_version)
                if settings.database_url is not None
                else None
            )
            application.state.admin_service = admin
            if admin is not None:
                startup.push_async_callback(run_in_threadpool, admin.close)
            if paused:
                # Do not construct participant services, provider clients or maintenance jobs.
                if auth is None or allowance is None or admin is None:
                    raise ValueError("paused_services_required")
                redaction = AccessLogRedaction()
                logger = logging.getLogger(ACCESS_LOGGER)
                logger.addFilter(redaction)
                startup.callback(logger.removeFilter, redaction)
                yield
                return
            survey_store = (
                survey_store_factory(settings)
                if survey_store_factory is not None
                else SurveyStore.from_settings(settings)
            )
            application.state.survey_store = survey_store
            if survey_store is not None:
                startup.push_async_callback(run_in_threadpool, survey_store.close)
            privacy_store = (
                privacy_store_factory(settings)
                if privacy_store_factory is not None
                else PrivacyStore.from_settings(settings)
            )
            application.state.privacy_store = privacy_store
            if privacy_store is not None:
                startup.push_async_callback(run_in_threadpool, privacy_store.close)
            analytics = (
                analytics_service_factory(settings)
                if analytics_service_factory is not None
                else AnalyticsService.from_settings(settings)
            )
            application.state.analytics_service = analytics
            if analytics is not None:
                startup.push_async_callback(run_in_threadpool, analytics.close)
            planner = (
                build_setup_planner(settings, instructions) if cv_service_factory is None else None
            )
            if planner is not None:
                startup.push_async_callback(planner.aclose)
            cv = (
                cv_service_factory(settings)
                if cv_service_factory is not None
                else CvService(planner=planner)
            )
            startup.push_async_callback(cv.aclose)
            if interview_service_factory is None:
                service = build_interview_service(
                    settings,
                    instructions,
                    auth,
                    allowance,
                    cv,
                    interview_client_factory,
                    analytics=analytics,
                )
                if service is not None:
                    startup.push_async_callback(service.aclose)
            startup.pop_all()
        application.state.cv_service = cv
        application.state.interview_service = service

        def discard_private_setup(session_key: str) -> None:
            cv.discard_session(session_key)
            if service is not None:
                service.discard_session(session_key)

        application.state.private_setup_cleanup = discard_private_setup
        maintenance = []
        if service is not None:
            maintenance.append(asyncio.create_task(service.maintain()))
        if allowance is not None:
            maintenance.append(asyncio.create_task(allowance.maintain()))
        maintenance.append(asyncio.create_task(cv.maintain()))
        access_redaction = AccessLogRedaction()
        logging.getLogger(ACCESS_LOGGER).addFilter(access_redaction)
        try:
            yield
        finally:
            logging.getLogger(ACCESS_LOGGER).removeFilter(access_redaction)
            for task in maintenance:
                task.cancel()
            await asyncio.gather(*maintenance, return_exceptions=True)
            try:
                if service is not None:
                    await service.aclose()
            finally:
                try:
                    if allowance is not None:
                        await allowance.aclose()
                finally:
                    try:
                        await cv.aclose()
                    finally:
                        try:
                            if planner is not None:
                                await planner.aclose()
                        finally:
                            try:
                                if auth is not None:
                                    await run_in_threadpool(auth.close)
                            finally:
                                try:
                                    if analytics is not None:
                                        await run_in_threadpool(analytics.close)
                                finally:
                                    try:
                                        if admin is not None:
                                            await run_in_threadpool(admin.close)
                                    finally:
                                        try:
                                            if survey_store is not None:
                                                await run_in_threadpool(survey_store.close)
                                        finally:
                                            if privacy_store is not None:
                                                await run_in_threadpool(privacy_store.close)

    application = FastAPI(
        title="Matchwise API",
        debug=False,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    application.add_exception_handler(RequestValidationError, validation_failure)
    # Last added is outermost: the access record sees every final status; headers
    # wrap error replies, which wrap the boundary.
    if public_pilot is not None:
        host, health_token = public_pilot
        application.add_middleware(
            PublicPilotMiddleware, host=host, health_token=health_token, paused=paused
        )
    application.add_middleware(RequestBoundaryMiddleware)
    application.add_middleware(ContentFreeErrorMiddleware)
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(AccessLogMiddleware)

    @application.get("/api/health", response_model=HealthResponse)
    def health(response: Response) -> HealthResponse:
        if public_pilot is not None:
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-ShortCoat-Access"] = public_profile
        sha = _revision.GIT_SHA
        if sha is not None and re.fullmatch(r"[0-9a-f]{40}", sha):
            response.headers["X-ShortCoat-Revision"] = sha
        return HealthResponse()

    @application.get("/api/config", response_model=PublicConfig)
    def public_config(request: Request, response: Response) -> PublicConfig:
        if paused:
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-ShortCoat-Interviews"] = "paused"
        value: PublicConfig = request.app.state.public_config
        return value

    add_auth_routes(application)
    add_admin_routes(application, paused=paused)
    if not paused:
        add_development_audio_route(application, development_audio_client_factory)
        add_analytics_routes(application)
        add_allowance_routes(application)
        add_survey_routes(application)
        add_privacy_routes(application)
        add_cv_routes(application)
        add_interview_routes(application)

    add_frontend_routes(
        application, frontend_root if frontend_root is not None else Path("client/dist")
    )

    return application


app = create_app()
