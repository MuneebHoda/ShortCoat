"""Explicit contract fakes; never imported by runtime code."""

from dataclasses import replace
from pathlib import Path
from random import Random
from uuid import UUID

from fastapi import Request
from live_fixtures import make_instructions
from matchwise_core.interview_contracts import (
    EndRequest,
    EventRequest,
    ProgressRequest,
    StartRequest,
    UsageRequest,
)
from matchwise_web.interview.ports import (
    DispatchResult,
    InterviewError,
    InterviewRecord,
    Principal,
)
from matchwise_web.interview.service import InterviewService


class FakeClock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


class FakeIdentity:
    async def session_valid(self, owner_id: str, session_key: str) -> bool:
        return False  # This explicit fake never issues session-bound principals.

    async def authenticate(self, request: Request) -> Principal | None:
        value = request.headers.get("x-synthetic-user")
        return Principal(value) if value in {"synthetic-owner", "synthetic-other"} else None


class FakeAllowance:
    """Simulates the required #10 contract; it is not an allowance algorithm."""

    def __init__(self) -> None:
        self.records: dict[UUID, InterviewRecord] = {}
        self.draws: dict[UUID, tuple[str, ...]] = {}
        self.progresses: dict[UUID, float] = {}
        self.ends: dict[UUID, str] = {}
        self.aborts: list[UUID] = []
        self.observations: list[UUID] = []
        self.unavailable: list[tuple[UUID, str]] = []
        self.previous: tuple[str, ...] = ()
        self.fail = ""

    async def reserve(self, record: InterviewRecord) -> None:
        if self.fail == "reserve":
            raise InterviewError("capacity_unavailable")
        if any(r.owner_id == record.owner_id and not r.terminal for r in self.records.values()):
            raise InterviewError("capacity_unavailable")
        self.records[record.interview_id] = record

    async def get(self, interview_id: UUID) -> InterviewRecord | None:
        return self.records.get(interview_id)

    async def previous_item_ids(self, owner_id: str) -> tuple[str, ...]:
        return self.previous

    async def selected(self, interview_id: UUID, item_ids: tuple[str, ...]) -> None:
        self.draws[interview_id] = item_ids

    async def dispatched(self, interview_id: UUID, dispatch_id: str) -> None:
        if self.fail == "dispatched":
            raise RuntimeError("SYNTHETIC_PRIVATE_METADATA_ERROR")
        self.records[interview_id] = replace(self.records[interview_id], dispatch_id=dispatch_id)

    async def bind_job(self, interview_id: UUID, job_id: str) -> None:
        record = self.records[interview_id]
        if record.job_id and record.job_id != job_id:
            raise InterviewError("unauthorized")
        self.records[interview_id] = replace(record, job_id=job_id)

    async def progress(self, interview_id: UUID, value: ProgressRequest) -> None:
        if not self.records[interview_id].terminal:
            self.progresses[interview_id] = max(
                self.progresses.get(interview_id, 0), value.elapsed_sec
            )

    async def end(self, interview_id: UUID, value: EndRequest) -> None:
        self.ends.setdefault(interview_id, value.reason)
        self.records[interview_id] = replace(self.records[interview_id], terminal=True)

    async def abort(self, interview_id: UUID, code: str) -> None:
        if interview_id in self.records:
            self.records[interview_id] = replace(self.records[interview_id], terminal=True)
        self.aborts.append(interview_id)

    async def client_end(self, interview_id: UUID) -> None:
        self.observations.append(interview_id)

    async def report_unavailable(self, interview_id: UUID, job_id: str) -> None:
        self.unavailable.append((interview_id, job_id))


class FakeDispatch:
    def __init__(self) -> None:
        self.tickets: dict[UUID, str] = {}
        self.cleaned: list[UUID] = []
        self.fail = False

    async def create(self, interview_id: UUID, ticket: str) -> DispatchResult:
        if self.fail:
            raise RuntimeError("SYNTHETIC_PRIVATE_DISPATCH_ERROR")
        self.tickets[interview_id] = ticket
        return DispatchResult("synthetic-dispatch", "wss://synthetic.invalid", "synthetic-token")

    async def verify(self, record: InterviewRecord, job_id: str) -> bool:
        return record.interview_id in self.tickets and job_id == "synthetic-job"

    async def cleanup(self, record: InterviewRecord) -> None:
        self.cleaned.append(record.interview_id)


class FakeMetadata:
    def __init__(self) -> None:
        self.usages: list[UsageRequest] = []
        self.events: list[EventRequest] = []

    async def usage(self, interview_id: UUID, value: UsageRequest) -> None:
        self.usages.append(value)

    async def event(self, value: EventRequest) -> None:
        self.events.append(value)


def start_request() -> StartRequest:
    return StartRequest(
        schema_version=1,
        specialty="internal-medicine",
        target_minutes=15,
        styles=("traditional",),
        applicant_type="us_md",
        program_type="university",
        setup_id=None,
    )


def make_service(
    path: Path,
) -> tuple[InterviewService, FakeAllowance, FakeDispatch, FakeMetadata, FakeClock]:
    allowance, dispatch, metadata, clock = (
        FakeAllowance(),
        FakeDispatch(),
        FakeMetadata(),
        FakeClock(),
    )
    service = InterviewService(
        instructions=make_instructions(path),
        identity=FakeIdentity(),
        allowance=allowance,
        dispatch=dispatch,
        metadata=metadata,
        clock=clock,
        rng=Random(17),
    )
    return service, allowance, dispatch, metadata, clock
