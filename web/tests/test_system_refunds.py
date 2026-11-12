"""Decision D6 refunds on real PostgreSQL: system-side endings refunded, student-side kept."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import UUID

import pytest
import sqlalchemy as sa
from allowance_fixtures import (
    Clock,
    ending,
    independent_engine,
    progress,
    record,
    seed_free_history,
    seed_grant,
    seed_user,
    snapshot,
    start,
)
from matchwise_core.interview_contracts import ContextRequest, EndRequest, EventRequest
from matchwise_web.allowance.store import AllowanceStore
from matchwise_web.db.schema import grants
from matchwise_web.interview.ports import InterviewError, InterviewRecord, Principal
from sqlalchemy import Engine
from start_fakes import make_service, start_request

pytest_plugins = ["postgres_fixtures"]


def _grant_used(engine: Engine, identifier: UUID) -> bool:
    with engine.connect() as connection:
        return (
            connection.execute(
                sa.select(grants.c.used_at).where(grants.c.id == identifier)
            ).scalar_one()
            is not None
        )


def _end(value: InterviewRecord, reason: str, code: str | None = None) -> EndRequest:
    return EndRequest(
        schema_version=1,
        job_id=f"job-{value.interview_id.hex}",
        reason=reason,  # type: ignore[arg-type]
        error_code=code,  # type: ignore[arg-type]
    )


# --- System-side endings: refunded -----------------------------------------


def test_lost_agent_is_refunded_and_the_free_window_reopens(postgres_engine: Engine) -> None:
    clock = Clock()
    store = AllowanceStore(postgres_engine, clock)
    owner = seed_user(postgres_engine, clock)
    value = start(store, owner, elapsed=301)
    assert snapshot(postgres_engine, value.interview_id)["counted"] is True
    assert store.read(owner).reason == "active_interview"
    clock.advance(180)
    assert store.reap() == 1
    row = snapshot(postgres_engine, value.interview_id)
    assert (row["status"], row["end_reason"], row["error_code"]) == (
        "abandoned",
        "error",
        "agent_lost",
    )
    assert (row["counted"], row["funded_by"], row["counted_at"]) == (False, "none", None)
    status = store.read(owner)
    assert status.can_start is True and status.next_free_at is None


def test_lost_agent_restores_a_used_grant(postgres_engine: Engine) -> None:
    clock = Clock()
    store = AllowanceStore(postgres_engine, clock)
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    value = start(store, owner, elapsed=301)
    assert snapshot(postgres_engine, value.interview_id)["funded_by"] == "grant"
    assert _grant_used(postgres_engine, grant)
    clock.advance(180)
    assert store.reap() == 1
    assert not _grant_used(postgres_engine, grant)
    row = snapshot(postgres_engine, value.interview_id)
    assert row["grant_id"] is None and row["counted"] is False
    assert store.read(owner).has_grant is True


def test_hard_killed_web_ticket_is_reaped_without_using_anything(postgres_engine: Engine) -> None:
    # A hard kill skips graceful ticket cleanup; the reservation never progresses.
    clock = Clock()
    store = AllowanceStore(postgres_engine, clock)
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    value = record(owner)
    store.reserve(value)
    assert snapshot(postgres_engine, value.interview_id)["grant_id"] == grant
    clock.advance(180)
    assert store.reap() == 1
    row = snapshot(postgres_engine, value.interview_id)
    assert (row["status"], row["error_code"], row["counted"]) == ("abandoned", "agent_lost", False)
    assert row["grant_id"] is None and not _grant_used(postgres_engine, grant)
    assert store.read(owner).can_start is True


@pytest.mark.parametrize("code", ["technical_failure", "client_disconnected", "context_lost"])
def test_error_endings_are_refunded(postgres_engine: Engine, code: str) -> None:
    # technical_failure: provider failure after retries or a crashed session.
    # client_disconnected: kept as a technical error (Q6a, spec 4.9, FR-6).
    clock = Clock()
    store = AllowanceStore(postgres_engine, clock)
    owner = seed_user(postgres_engine, clock)
    value = start(store, owner, elapsed=301)
    store.end(value.interview_id, _end(value, "error", code))
    row = snapshot(postgres_engine, value.interview_id)
    assert (row["status"], row["error_code"], row["counted"]) == ("failed", code, False)
    assert store.read(owner).can_start is True


def test_unavailable_report_after_a_counted_interview_is_refunded_once(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    store = AllowanceStore(postgres_engine, clock)
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    value = start(store, owner, elapsed=301)
    store.end(value.interview_id, ending(value))
    assert snapshot(postgres_engine, value.interview_id)["counted"] is True
    job = f"job-{value.interview_id.hex}"
    store.report_unavailable(value.interview_id, job)
    after = snapshot(postgres_engine, value.interview_id)
    assert (after["status"], after["end_reason"]) == ("completed", "completed")
    assert (after["counted"], after["funded_by"], after["grant_id"]) == (False, "none", None)
    assert not _grant_used(postgres_engine, grant)
    store.report_unavailable(value.interview_id, job)  # duplicate signal: no change
    assert snapshot(postgres_engine, value.interview_id) == after
    with pytest.raises(InterviewError, match="unauthorized"):
        store.report_unavailable(value.interview_id, "job-someone-else")


def test_unavailable_report_signal_cannot_refund_an_active_or_uncounted_interview(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    store = AllowanceStore(postgres_engine, clock)
    owner = seed_user(postgres_engine, clock)
    value = start(store, owner, elapsed=301)
    job = f"job-{value.interview_id.hex}"
    store.report_unavailable(value.interview_id, job)  # still running: ignored
    assert snapshot(postgres_engine, value.interview_id)["counted"] is True
    store.end(value.interview_id, ending(value))
    assert snapshot(postgres_engine, value.interview_id)["counted"] is True
    early = start(store, seed_user(postgres_engine, clock), elapsed=120)
    store.end(early.interview_id, _end(early, "user_ended"))
    before = snapshot(postgres_engine, early.interview_id)
    store.report_unavailable(early.interview_id, f"job-{early.interview_id.hex}")
    assert snapshot(postgres_engine, early.interview_id) == before


# --- Student-side endings: consumed ----------------------------------------


@pytest.mark.parametrize(
    ("reason", "status"),
    [("completed", "completed"), ("hard_stop", "completed"), ("user_ended", "ended_early")],
)
def test_student_side_endings_use_the_allowance(
    postgres_engine: Engine, reason: str, status: str
) -> None:
    # user_ended covers the End button, a spoken request and the 5-minute pause limit.
    clock = Clock()
    store = AllowanceStore(postgres_engine, clock)
    owner = seed_user(postgres_engine, clock)
    value = start(store, owner, elapsed=301)
    store.end(value.interview_id, _end(value, reason))
    row = snapshot(postgres_engine, value.interview_id)
    assert (row["status"], row["counted"], row["funded_by"]) == (status, True, "free")
    allowance = store.read(owner)
    assert (allowance.can_start, allowance.reason) == (False, "allowance_unavailable")


def test_paused_or_disconnected_student_with_heartbeats_is_never_reaped(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, seed_user(postgres_engine, clock), elapsed=301)
    for _ in range(5):  # the agent keeps posting while the student is away
        clock.advance(60)
        store.progress(value.interview_id, progress(value, 301))
        assert store.reap() == 0
    assert snapshot(postgres_engine, value.interview_id)["status"] == "started"


# --- Idempotency and concurrency ---------------------------------------------


def test_duplicate_and_late_endings_count_once(postgres_engine: Engine) -> None:
    clock = Clock()
    store = AllowanceStore(postgres_engine, clock)
    owner = seed_user(postgres_engine, clock)
    finished = start(store, owner, elapsed=301)
    store.end(finished.interview_id, ending(finished))
    first = snapshot(postgres_engine, finished.interview_id)
    store.end(finished.interview_id, ending(finished))
    store.end(finished.interview_id, ending(finished, technical=True))
    clock.advance(600)
    store.reap()
    assert snapshot(postgres_engine, finished.interview_id) == first
    # Reaped first, then a late completion: it stays refunded.
    lost = start(store, seed_user(postgres_engine, clock), elapsed=301)
    clock.advance(180)
    store.reap()
    reaped = snapshot(postgres_engine, lost.interview_id)
    store.end(lost.interview_id, ending(lost))
    assert snapshot(postgres_engine, lost.interview_id) == reaped


def test_concurrent_endings_and_signals_settle_exactly_once(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    value = start(AllowanceStore(postgres_engine, clock), owner, elapsed=301)
    job = f"job-{value.interview_id.hex}"
    clock.advance(180)  # the reaper may also fire
    operations = [
        lambda store: store.end(value.interview_id, ending(value)),
        lambda store: store.reap(),
        lambda store: store.end(value.interview_id, ending(value, technical=True)),
        lambda store: store.report_unavailable(value.interview_id, job),
        lambda store: store.report_unavailable(value.interview_id, job),
    ]
    barrier = Barrier(len(operations))
    engines = [independent_engine(postgres_engine) for _ in operations]

    def run(index: int) -> None:
        barrier.wait()
        operations[index](AllowanceStore(engines[index], clock))

    try:
        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            for future in [pool.submit(run, index) for index in range(len(operations))]:
                future.result()
    finally:
        for engine in engines:
            engine.dispose()
    row = snapshot(postgres_engine, value.interview_id)
    assert row["status"] in {"completed", "failed", "abandoned"}
    # Whatever ended it first, a grant is never consumed twice and a system-side
    # outcome never leaves the interview counted.
    if row["status"] in {"failed", "abandoned"}:
        assert row["counted"] is False and not _grant_used(postgres_engine, grant)
    else:
        assert row["counted"] is _grant_used(postgres_engine, grant)
    with postgres_engine.connect() as connection:
        used = connection.execute(
            sa.select(sa.func.count()).select_from(grants).where(grants.c.used_at.is_not(None))
        ).scalar_one()
    assert used <= 1


# --- Service: only the authenticated agent signal refunds -------------------


def test_only_the_bound_agent_report_unavailable_event_requests_a_refund(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        response = await service.start(Principal("synthetic-owner"), start_request())
        await service.consume(
            ContextRequest(
                schema_version=2,
                interview_id=response.interview_id,
                job_id="synthetic-job",
                ticket=dispatch.tickets[response.interview_id],
                instruction_version=service.instructions.instruction_version,
            )
        )

        def event(code: str, job: str = "synthetic-job") -> EventRequest:
            return EventRequest(
                schema_version=1,
                interview_id=response.interview_id,
                job_id=job,
                code=code,  # type: ignore[arg-type]
                count=1,
            )

        await service.event(event("report_undelivered"))
        await service.event(event("provider_error"))
        assert allowance.unavailable == []
        with pytest.raises(InterviewError, match="unauthorized"):
            await service.event(event("report_unavailable", "another-job"))
        assert allowance.unavailable == []
        await service.event(event("report_unavailable"))
        assert allowance.unavailable == [(response.interview_id, "synthetic-job")]
        # The browser's agent_lost claim is an observation only.
        await service.client_end(Principal("synthetic-owner"), response.interview_id)
        assert allowance.unavailable == [(response.interview_id, "synthetic-job")]
        await service.aclose()

    asyncio.run(scenario())
