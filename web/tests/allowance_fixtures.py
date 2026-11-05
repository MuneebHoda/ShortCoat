"""Synthetic allowance data and independent connections to an owned test database."""

import hashlib
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

from matchwise_core.interview_contracts import EndRequest, ProgressRequest
from matchwise_web.allowance.store import AllowanceStore
from matchwise_web.db import create_metadata_engine
from matchwise_web.db.schema import grants, interviews, users
from matchwise_web.interview.ports import InterviewError, InterviewRecord
from pydantic import SecretStr
from sqlalchemy import Engine, RowMapping, func, select, text

VERSION = "synthetic-v1+1234abcd"
ACTIVE = ("pending", "started")


class Clock:
    def __init__(self, value: datetime | None = None) -> None:
        self.value = value or datetime(2026, 11, 5, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += timedelta(seconds=seconds)


def seed_user(engine: Engine, clock: Clock) -> str:
    identifier = uuid4()
    with engine.begin() as connection:
        connection.execute(
            users.insert().values(
                id=identifier,
                email_hash=hashlib.sha256(identifier.bytes).hexdigest(),
                created_at=clock() - timedelta(days=31),
            )
        )
    return str(identifier)


def seed_grant(engine: Engine, owner: str, clock: Clock) -> UUID:
    identifier = uuid4()
    with engine.begin() as connection:
        connection.execute(
            grants.insert().values(
                id=identifier,
                user_id=UUID(owner),
                granted_by_hash="a" * 64,
                created_at=clock() - timedelta(days=1),
            )
        )
    return identifier


def seed_free_history(engine: Engine, owner: str, clock: Clock) -> UUID:
    identifier = uuid4()
    counted_at = clock() - timedelta(days=1)
    started_at = counted_at - timedelta(seconds=301)
    with engine.begin() as connection:
        connection.execute(
            interviews.insert().values(
                id=identifier,
                user_id=UUID(owner),
                reserved_at=started_at,
                started_at=started_at,
                ended_at=counted_at,
                last_progress_at=counted_at,
                status="completed",
                end_reason="completed",
                counted=True,
                counted_at=counted_at,
                funded_by="free",
                duration_sec=301,
                instruction_version=VERSION,
            )
        )
    return identifier


def record(owner: str) -> InterviewRecord:
    return InterviewRecord(uuid4(), owner, VERSION)


def progress(record: InterviewRecord, elapsed: float, *, started: bool = False) -> ProgressRequest:
    return ProgressRequest(
        schema_version=1,
        job_id=f"job-{record.interview_id.hex}",
        event="started" if started else "progress",
        elapsed_sec=elapsed,
        avatar_mode="none",
        instruction_version=VERSION,
    )


def ending(record: InterviewRecord, *, technical: bool = False) -> EndRequest:
    return EndRequest(
        schema_version=1,
        job_id=f"job-{record.interview_id.hex}",
        reason="error" if technical else "completed",
        error_code="technical_failure" if technical else None,
    )


def start(store: AllowanceStore, owner: str, *, elapsed: float = 0) -> InterviewRecord:
    value = record(owner)
    store.reserve(value)
    store.dispatched(value.interview_id, f"dispatch-{value.interview_id.hex}")
    store.bind_job(value.interview_id, f"job-{value.interview_id.hex}")
    store.progress(value.interview_id, progress(value, 0, started=True))
    if elapsed:
        store.progress(value.interview_id, progress(value, elapsed))
    return value


def snapshot(engine: Engine, identifier: UUID) -> RowMapping:
    with engine.connect() as connection:
        return (
            connection.execute(select(interviews).where(interviews.c.id == identifier))
            .mappings()
            .one()
        )


def active_count(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(
                select(func.count()).select_from(interviews).where(interviews.c.status.in_(ACTIVE))
            ).scalar_one()
        )


def independent_engine(engine: Engine) -> Engine:
    return create_metadata_engine(SecretStr(engine.url.render_as_string(hide_password=False)))


@contextmanager
def independent_store(engine: Engine, clock: Clock) -> Iterator[AllowanceStore]:
    separate = independent_engine(engine)
    try:
        yield AllowanceStore(separate, clock)
    finally:
        separate.dispose()


def concurrent[T](
    engine: Engine, clock: Clock, operations: Sequence[Callable[[AllowanceStore], T]]
) -> list[T]:
    """Every racing worker owns a separate engine and physical PostgreSQL session."""
    barrier = Barrier(len(operations))

    def run(operation: Callable[[AllowanceStore], T]) -> tuple[int, T]:
        separate = independent_engine(engine)
        try:
            with separate.connect() as connection:
                pid = int(connection.execute(text("SELECT pg_backend_pid()")).scalar_one())
            barrier.wait(timeout=10)
            return pid, operation(AllowanceStore(separate, clock))
        finally:
            separate.dispose()

    with ThreadPoolExecutor(max_workers=len(operations)) as executor:
        futures = [executor.submit(run, operation) for operation in operations]
        results = [future.result(timeout=20) for future in futures]
    assert len({pid for pid, _ in results}) == len(operations)
    return [result for _, result in results]


def try_reserve(store: AllowanceStore, value: InterviewRecord) -> bool:
    try:
        store.reserve(value)
    except InterviewError as error:
        assert error.code == "capacity_unavailable"
        return False
    return True
