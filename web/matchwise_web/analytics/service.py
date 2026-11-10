"""Project trusted identifiers and numeric metadata into the persistence boundary."""

from uuid import UUID

from fastapi import Request
from matchwise_core.interview_contracts import EventRequest, StartRequest, UsageRequest
from matchwise_core.selection import SelectionResult
from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from ..auth.cookies import VISITOR_COOKIE, VISITOR_PROOF_COOKIE, CookieCodec, read_cookie
from ..config import WebSettings
from ..db.connection import create_metadata_engine
from .pricing import PriceTable
from .store import AnalyticsStore


class AnalyticsService:
    def __init__(
        self, store: AnalyticsStore, settings: WebSettings, *, owned_engine: Engine | None = None
    ) -> None:
        self.store = store
        self.settings = settings
        self._owned_engine = owned_engine
        self.prices = (
            PriceTable.from_json(settings.price_table_json.get_secret_value(), max_bytes=32768)
            if settings.price_table_json is not None
            else None
        )

    @classmethod
    def from_settings(cls, settings: WebSettings) -> "AnalyticsService | None":
        if settings.database_url is None:
            return None
        engine = create_metadata_engine(settings.database_url)
        return cls(AnalyticsStore(engine), settings, owned_engine=engine)

    async def prepared(
        self,
        interview_id: UUID,
        request: StartRequest,
        selection: SelectionResult,
        *,
        http_request: Request | None,
        program_tailored: bool,
        cv_provided: bool,
        personal_statement_provided: bool,
    ) -> None:
        fields: dict[str, object] = {
            "specialty_id": request.specialty,
            "styles": request.styles,
            "target_minutes": request.target_minutes,
            "applicant_type": request.applicant_type,
            "program_type": request.program_type,
            "program_tailored": program_tailored,
            "cv_provided": cv_provided,
            "personal_statement_provided": personal_statement_provided,
            "camera_enabled": False,
            "optional_item_id": selection.optional_item_id,
            "plan_model": self.settings.llm_setup_model,
            "report_provider": self.settings.llm_report_provider,
            "report_model": self.settings.llm_report_model,
        }
        if http_request is not None and self.settings.session_secret is not None:
            visitor = CookieCodec(self.settings.session_secret).visitor(
                read_cookie(http_request, VISITOR_COOKIE),
                read_cookie(http_request, VISITOR_PROOF_COOKIE),
            )
            # An unseen cookie cannot be delivered by this internal observer. The
            # public event endpoint creates it; absent linkage stays explicitly null.
            if not visitor.is_new:
                fields["visitor_id"] = visitor.id
        await run_in_threadpool(self.store.setup, interview_id, fields)

    async def usage(self, interview_id: UUID, value: UsageRequest) -> None:
        prices = self.prices
        if prices is None:
            await run_in_threadpool(self.store.usage, interview_id, value)
        else:
            await run_in_threadpool(
                self.store.usage,
                interview_id,
                value,
                lambda merged, row: prices.estimate(
                    merged, dict(row) | {"setup_provider": self.settings.llm_setup_provider}
                ),
            )

    async def event(self, value: EventRequest) -> None:
        await run_in_threadpool(self.store.internal_event, value)

    async def instruction(self, interview_id: UUID, job_id: str, version: str) -> None:
        await run_in_threadpool(self.store.instruction, interview_id, job_id, version)

    async def lifecycle(self, interview_id: UUID) -> None:
        await run_in_threadpool(self.store.sync_lifecycle, interview_id)

    async def server_event(self, visitor_id: UUID, user_id: UUID | None, kind: str) -> None:
        await run_in_threadpool(self.store.server_event, visitor_id, user_id, kind)

    async def busy(self, request: Request | None, owner_id: str) -> None:
        if request is None or self.settings.session_secret is None:
            return
        visitor = CookieCodec(self.settings.session_secret).visitor(
            read_cookie(request, VISITOR_COOKIE), read_cookie(request, VISITOR_PROOF_COOKIE)
        )
        if not visitor.is_new:
            await self.server_event(visitor.id, UUID(owner_id), "interviewers_busy")

    def close(self) -> None:
        if self._owned_engine is not None:
            self._owned_engine.dispose()
