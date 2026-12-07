"""Dependency contracts, without implementing identity or allowance policy."""

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from fastapi import Request
from matchwise_core.interview_contracts import (
    EndRequest,
    EvaluatorInputs,
    EventRequest,
    LiveContext,
    ProgressRequest,
    StartRequest,
    UsageRequest,
)
from matchwise_core.selection import NaturalItem


class InterviewError(RuntimeError):
    """Fixed diagnostics only; external exceptions must not become causes."""

    def __init__(self, code: str) -> None:
        self.code = (
            code
            if code
            in {
                "unavailable",
                "setup_unavailable",
                "capacity_unavailable",
                "admission_paused",
                "invalid_message",
                "unauthorized",
                "forbidden",
                "incompatible",
                "context_unavailable",
                "setup_mismatch",
                "start_failed",
                "cleanup_failed",
                "dependency_failed",
            }
            else "dependency_failed"
        )
        super().__init__(f"interview: {self.code}")


@dataclass(frozen=True, slots=True, repr=False)
class Principal:
    user_id: str
    session_key: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class InterviewRecord:
    interview_id: UUID
    owner_id: str
    instruction_version: str
    dispatch_id: str = ""
    job_id: str = ""
    terminal: bool = False

    @property
    def room_name(self) -> str:
        return f"mw-{self.interview_id}"

    @property
    def student_identity(self) -> str:
        return f"student-{self.interview_id}"

    @property
    def agent_identity(self) -> str:
        return f"agent-{self.interview_id}"


class IdentityPort(Protocol):
    async def authenticate(self, request: Request) -> Principal | None: ...

    async def session_valid(self, owner_id: str, session_key: str) -> bool: ...


class AllowancePort(Protocol):
    """#10 owns atomic reservations, durable metadata and signal idempotency.

    reserve must reject concurrent active interviews and unavailable capacity/funding.
    abort/end must release capacity and apply trusted error refunds idempotently.
    progress must not resurrect terminal records or decrease recorded active time.
    """

    async def reserve(self, record: InterviewRecord) -> None: ...

    async def get(self, interview_id: UUID) -> InterviewRecord | None: ...

    async def previous_item_ids(self, owner_id: str) -> tuple[str, ...]: ...

    async def selected(self, interview_id: UUID, item_ids: tuple[str, ...]) -> None: ...

    async def dispatched(self, interview_id: UUID, dispatch_id: str) -> None: ...

    async def bind_job(self, interview_id: UUID, job_id: str) -> None: ...

    async def progress(self, interview_id: UUID, value: ProgressRequest) -> None: ...

    async def end(self, interview_id: UUID, value: EndRequest) -> None: ...

    async def abort(self, interview_id: UUID, code: str) -> None: ...

    async def client_end(self, interview_id: UUID) -> None:
        """Untrusted observation only: cannot authorize a refund."""
        ...

    async def report_unavailable(self, interview_id: UUID, job_id: str) -> None:
        """Authenticated, job-bound agent signal (decision D6): refund once if counted."""
        ...


@dataclass(frozen=True, slots=True, repr=False)
class ReviewedSetup:
    """Reviewed live fields and separately owned evaluator-only document text.

    Original text never enters context. #11/#29 suppress removed facts from every
    live field before the setup-to-ticket ownership transfer.
    """

    context: LiveContext
    application_items: tuple[NaturalItem, ...] = ()
    red_flag_id: str | None = None
    evaluator_inputs: EvaluatorInputs | None = None
    session_key: str | None = None
    red_flag_wording: str | None = None


class SetupPort(Protocol):
    async def validate(
        self, request: Request | None, setup_id: UUID, owner: Principal, start: StartRequest
    ) -> None: ...

    def claim(
        self, request: Request | None, setup_id: UUID, owner: Principal, start: StartRequest
    ) -> AbstractAsyncContextManager[ReviewedSetup]:
        """Move the session-owned final projection into the ticket in the caller's task."""
        ...


class MetadataSink(Protocol):
    async def usage(self, interview_id: UUID, value: UsageRequest) -> None: ...

    async def event(self, value: EventRequest) -> None: ...


@dataclass(frozen=True, slots=True, repr=False)
class DispatchResult:
    dispatch_id: str
    livekit_url: str
    participant_token: str


class DispatchPort(Protocol):
    async def create(self, interview_id: UUID, ticket: str) -> DispatchResult: ...

    async def verify(self, record: InterviewRecord, job_id: str) -> bool: ...

    async def cleanup(self, record: InterviewRecord) -> None: ...
