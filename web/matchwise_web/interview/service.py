"""Compose trusted dependencies; never substitute fake authentication or accounting."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from random import SystemRandom
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from fastapi import Request
from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import (
    PRIVATE_HANDOFF_MAX_BYTES,
    ContextEnvelope,
    ContextRequest,
    EndRequest,
    EventRequest,
    LiveContext,
    ProgressRequest,
    StartRequest,
    StartResponse,
    UsageRequest,
)
from matchwise_core.selection import RandomSource, project_live_plan, select_questions

from .ports import (
    AllowancePort,
    DispatchPort,
    IdentityPort,
    InterviewError,
    InterviewRecord,
    MetadataSink,
    Principal,
    ReviewedSetup,
    SetupPort,
)
from .tickets import PreparedContext, TicketStore

if TYPE_CHECKING:
    from ..analytics.service import AnalyticsService


async def _safe_await[T](operation: Awaitable[T]) -> T:
    code = "dependency_failed"
    cancelled = False
    try:
        return await operation
    except asyncio.CancelledError:
        cancelled = True
    except InterviewError as error:
        code = error.code
    except Exception:
        pass
    if cancelled:
        raise asyncio.CancelledError("interview: request_cancelled")
    raise InterviewError(code)


def _envelope(value: PreparedContext, job_id: str) -> ContextEnvelope:
    return ContextEnvelope(
        schema_version=2,
        instruction_version=value.instruction_version,
        interview_id=value.interview_id,
        job_id=job_id,
        room_name=f"mw-{value.interview_id}",
        student_identity=f"student-{value.interview_id}",
        agent_identity=f"agent-{value.interview_id}",
        target_minutes=value.target_minutes,
        selection=value.selection,
        context=value.context,
        application_items=value.application_items,
        red_flag_id=value.red_flag_id,
        evaluator_inputs=value.evaluator_inputs,
        red_flag_wording=value.red_flag_wording,
    )


class InterviewService:
    def __init__(
        self,
        *,
        instructions: InstructionSets,
        identity: IdentityPort,
        allowance: AllowancePort,
        dispatch: DispatchPort,
        metadata: MetadataSink,
        analytics: "AnalyticsService | None" = None,
        setup: SetupPort | None = None,
        capacity: int = 5,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        rng: RandomSource | None = None,
    ) -> None:
        self.instructions = instructions
        self.identity = identity
        self.allowance = allowance
        self.dispatch = dispatch
        self.metadata = metadata
        self.analytics = analytics
        self.setup = setup
        self._wall_clock = wall_clock
        self._rng = rng if rng is not None else SystemRandom()
        self._tickets = TicketStore(clock, capacity)
        self._handoff_lock = asyncio.Lock()
        self._closed = False
        self._stopping = False
        self._discarded_sessions: set[UUID] = set()

    async def _require_student_session(self, owner_id: str, session_key: str | None) -> None:
        if session_key is not None and not await _safe_await(
            self.identity.session_valid(owner_id, session_key)
        ):
            raise InterviewError("unauthorized")

    async def start(
        self, owner: Principal, request: StartRequest, *, http_request: Request | None = None
    ) -> StartResponse:
        if self._closed:
            raise InterviewError("unavailable")
        if request.setup_id is not None and self.setup is None:
            raise InterviewError("setup_unavailable")
        await self._require_student_session(owner.user_id, owner.session_key)
        if request.setup_id is not None:
            assert self.setup is not None
            await _safe_await(self.setup.validate(http_request, request.setup_id, owner, request))
        await self.expire()
        record = InterviewRecord(uuid4(), owner.user_id, self.instructions.instruction_version)
        failed = cancelled = False
        error_code = "start_failed"
        response: StartResponse | None = None
        claims = AsyncExitStack()
        reviewed = prepared = validated = created = None
        try:
            # #10 owns the atomic user/global-capacity reservation, including retries.
            await self.allowance.reserve(record)
            if request.setup_id is not None:
                assert self.setup is not None
                reviewed = await claims.enter_async_context(
                    self.setup.claim(http_request, request.setup_id, owner, request)
                )
            else:
                reviewed = ReviewedSetup(
                    LiveContext(
                        applicant_type=request.applicant_type,
                        program_type=request.program_type,
                        styles=request.styles,
                    ),
                    session_key=owner.session_key,
                )
            if (
                reviewed.context.styles != request.styles
                or reviewed.context.applicant_type != request.applicant_type
                or reviewed.context.program_type != request.program_type
            ):
                raise InterviewError("setup_mismatch")
            if not 0 <= len(reviewed.application_items) <= 3:
                # Recheck after the claim: removals may race the reservation await.
                raise InterviewError("incompatible")
            selection = select_questions(
                self.instructions.specialties[request.specialty],
                self.instructions.core,
                styles=request.styles,
                previous_item_ids=await self.allowance.previous_item_ids(owner.user_id),
                rng=self._rng,
            )
            project_live_plan(
                selection, self.instructions.specialties[request.specialty], self.instructions.core
            )
            await self.allowance.selected(record.interview_id, selection.random_item_ids)
            if self.analytics is not None:
                await self.analytics.prepared(
                    record.interview_id,
                    request,
                    selection,
                    http_request=http_request,
                    program_tailored=bool(
                        reviewed.context.program_name or reviewed.context.program_notes
                    ),
                    cv_provided=bool(
                        reviewed.evaluator_inputs and reviewed.evaluator_inputs.cv_text
                    ),
                    personal_statement_provided=bool(
                        reviewed.evaluator_inputs
                        and reviewed.evaluator_inputs.personal_statement_text
                    ),
                )
            prepared = PreparedContext(
                record.interview_id,
                record.instruction_version,
                request.target_minutes,
                selection,
                reviewed.context,
                reviewed.application_items,
                reviewed.red_flag_id,
                reviewed.evaluator_inputs,
                reviewed.session_key,
                reviewed.red_flag_wording,
            )
            # Validate private data before reservation progresses to external dispatch.
            validated = _envelope(prepared, "unassigned")
            if len(validated.model_dump_json(by_alias=True).encode()) > PRIVATE_HANDOFF_MAX_BYTES:
                raise InterviewError("invalid_message")
            # A newly assigned agent can fetch immediately, before create() returns.
            async with self._handoff_lock:
                ticket = self._tickets.put(prepared)
                # The ticket owns the immutable snapshot; close setup ownership
                # in this same task before any external dispatch await.
                await claims.aclose()
                # Access may have changed while the setup claim and reservation were pending.
                await self._require_student_session(owner.user_id, prepared.session_key)
                created = await self.dispatch.create(record.interview_id, ticket)
                record = replace(record, dispatch_id=created.dispatch_id)
                await self.allowance.dispatched(record.interview_id, created.dispatch_id)
                if not self._tickets.valid(record.interview_id, ticket):
                    raise InterviewError("context_unavailable")
                await self._require_student_session(owner.user_id, prepared.session_key)
            response = StartResponse(
                schema_version=1,
                livekit_url=created.livekit_url,
                participant_token=created.participant_token,
                interview_id=record.interview_id,
                hard_stop_at=(self._wall_clock() + timedelta(minutes=request.target_minutes * 2))
                .isoformat()
                .replace("+00:00", "Z"),
                student_identity=record.student_identity,
                agent_identity=record.agent_identity,
            )
        except asyncio.CancelledError:
            cancelled = True
        except InterviewError as error:
            failed, error_code = True, error.code
        except Exception:
            failed = True
        finally:
            try:
                await claims.aclose()
            except asyncio.CancelledError:
                cancelled = True
            except Exception:
                failed = True
            reviewed = prepared = validated = created = None
        if failed or cancelled:
            self._tickets.discard(record.interview_id)
            await self._abort(record, "start_failed")
            if cancelled:
                raise asyncio.CancelledError("interview: start_cancelled")
            if error_code == "capacity_unavailable" and self.analytics is not None:
                try:
                    await self.analytics.busy(http_request, owner.user_id)
                except Exception:
                    pass  # Preserve the original allowance/capacity error.
            raise InterviewError(error_code)
        assert response is not None
        return response

    async def _abort(self, record: InterviewRecord, code: str) -> None:
        async def cleanup() -> tuple[bool, bool]:
            failed = cancelled = False
            if record.dispatch_id:
                try:
                    await asyncio.wait_for(self.dispatch.cleanup(record), 30)
                except asyncio.CancelledError:
                    cancelled = True
                except Exception:
                    failed = True
            try:
                await asyncio.wait_for(self.allowance.abort(record.interview_id, code), 10)
            except asyncio.CancelledError:
                cancelled = True
            except Exception:
                failed = True
            if self.analytics is not None:
                try:
                    await asyncio.wait_for(self.analytics.lifecycle(record.interview_id), 10)
                except Exception:
                    pass  # Reservation failure may precede creation of a metadata row.
            return failed, cancelled

        # Repeated request cancellation must not interrupt reservation release.
        # This joins one bounded cleanup operation; it does not retry providers.
        task = asyncio.create_task(cleanup())
        interrupted = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                interrupted = True
        failed, cancelled = task.result()
        if interrupted or cancelled:
            raise asyncio.CancelledError("interview: cleanup_cancelled")
        if failed:
            raise InterviewError("cleanup_failed")

    async def start_response_failed(self, owner_id: str, interview_id: UUID) -> None:
        """Trusted failed browser delivery, not a browser-authored refund claim."""
        record = await _safe_await(self.allowance.get(interview_id))
        if record is None or record.owner_id != owner_id:
            raise InterviewError("unauthorized")
        pending_context = self._tickets.discard(interview_id)
        if not record.terminal or pending_context:
            await self._abort(record, "start_failed")

    async def owned(self, owner: Principal, interview_id: UUID) -> InterviewRecord:
        record = await _safe_await(self.allowance.get(interview_id))
        if record is None or record.owner_id != owner.user_id:
            raise InterviewError("unauthorized")
        return record

    async def _bound(self, interview_id: UUID, job_id: str) -> InterviewRecord:
        record = await _safe_await(self.allowance.get(interview_id))
        if record is None or not record.dispatch_id:
            raise InterviewError("unauthorized")
        if record.job_id:
            if record.job_id != job_id:
                raise InterviewError("unauthorized")
        elif not await _safe_await(self.dispatch.verify(record, job_id)):
            raise InterviewError("unauthorized")
        return record

    async def consume(self, request: ContextRequest) -> ContextEnvelope:
        await self.expire()
        prepared = value = None
        try:
            async with self._handoff_lock:
                record = await self._bound(request.interview_id, request.job_id)
                if record.terminal:
                    raise InterviewError("context_unavailable")
                if request.instruction_version != record.instruction_version:
                    if self.analytics is not None:
                        await _safe_await(
                            self.analytics.instruction(
                                request.interview_id, request.job_id, request.instruction_version
                            )
                        )
                    raise InterviewError("incompatible")
                prepared = self._tickets.peek(request.interview_id, request.ticket)
                if prepared.session_key is not None and not await _safe_await(
                    self.identity.session_valid(record.owner_id, prepared.session_key)
                ):
                    self.discard_session(prepared.session_key)
                    raise InterviewError("unauthorized")
                # Bind first. No subsequent await separates destructive take and response creation.
                await _safe_await(self.allowance.bind_job(request.interview_id, request.job_id))
                if self.analytics is not None:
                    await _safe_await(
                        self.analytics.instruction(
                            request.interview_id, request.job_id, request.instruction_version
                        )
                    )
                if prepared.session_key is not None and not await _safe_await(
                    self.identity.session_valid(record.owner_id, prepared.session_key)
                ):
                    self.discard_session(prepared.session_key)
                    raise InterviewError("unauthorized")
                value = self._tickets.take(request.interview_id, request.ticket)
                return _envelope(value, request.job_id)
        finally:
            prepared = value = None

    def discard_session(self, session_key: str) -> None:
        # Logout drops private data synchronously; bounded metadata/room cleanup
        # follows in maintenance without cancelling already-consumed interviews.
        self._discarded_sessions.update(self._tickets.discard_session(session_key))

    async def progress(self, interview_id: UUID, value: ProgressRequest) -> None:
        record = await self._bound(interview_id, value.job_id)
        if self.analytics is not None:
            await _safe_await(
                self.analytics.instruction(interview_id, value.job_id, value.instruction_version)
            )
        if value.instruction_version != record.instruction_version:
            raise InterviewError("incompatible")
        if not record.job_id:
            raise InterviewError("context_unavailable")
        await _safe_await(self.allowance.progress(interview_id, value))
        if self.analytics is not None:
            await _safe_await(self.analytics.lifecycle(interview_id))

    async def end(self, interview_id: UUID, value: EndRequest) -> None:
        record = await self._bound(interview_id, value.job_id)
        self._tickets.discard(interview_id)
        # #10 owns duplicate/reordered accounting. The room remains for bounded report handoff.
        await _safe_await(self.allowance.end(interview_id, value))
        if value.error_code == "context_lost":
            await _safe_await(self.dispatch.cleanup(record))
        if self.analytics is not None:
            await _safe_await(self.analytics.lifecycle(interview_id))

    async def usage(self, interview_id: UUID, value: UsageRequest) -> None:
        await self._bound(interview_id, value.job_id)
        await _safe_await(self.metadata.usage(interview_id, value))

    async def event(self, value: EventRequest) -> None:
        await self._bound(value.interview_id, value.job_id)
        await _safe_await(self.metadata.event(value))
        if value.code == "report_unavailable":
            # Decision D6: an evaluator or provider failure means no report was
            # produced. Only this authenticated agent signal can refund it.
            await _safe_await(self.allowance.report_unavailable(value.interview_id, value.job_id))

    async def client_end(self, owner: Principal, interview_id: UUID) -> None:
        await self.owned(owner, interview_id)
        await _safe_await(self.allowance.client_end(interview_id))

    async def _cleanup_tickets(self, interview_ids: tuple[UUID, ...], code: str) -> None:
        async def cleanup_all() -> tuple[bool, bool]:
            failed = cancelled = False
            for interview_id in interview_ids:
                try:
                    record = await asyncio.wait_for(self.allowance.get(interview_id), 10)
                    if record is not None:
                        await self._abort(record, code)
                except asyncio.CancelledError:
                    cancelled = True
                except Exception:
                    failed = True
            return failed, cancelled

        # These IDs have already lost their private contexts. Finish the whole
        # bounded metadata cleanup batch before propagating request cancellation.
        task = asyncio.create_task(cleanup_all())
        interrupted = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                interrupted = True
        failed, cancelled = task.result()
        if failed or cancelled:
            self._closed = True
        if interrupted or cancelled:
            raise asyncio.CancelledError("interview: cleanup_cancelled")
        if failed:
            raise InterviewError("cleanup_failed")

    async def expire(self) -> None:
        discarded = tuple(self._discarded_sessions)
        self._discarded_sessions.clear()
        await self._cleanup_tickets(
            tuple(dict.fromkeys((*self._tickets.expired(), *discarded))), "context_expired"
        )

    async def maintain(self) -> None:
        while not self._stopping:
            await asyncio.sleep(1)
            if self._stopping:
                return
            try:
                await self.expire()
            except InterviewError:
                pass  # Starts stay closed, but other private tickets must still expire.
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if task is None or task.cancelling():
                    raise
                # A provider's cancellation must not stop private TTL housekeeping.

    async def aclose(self) -> None:
        self._closed = True
        self._stopping = True
        discarded = tuple(self._discarded_sessions)
        self._discarded_sessions.clear()
        await self._cleanup_tickets(
            tuple(dict.fromkeys((*self._tickets.clear(), *discarded))), "shutdown"
        )
