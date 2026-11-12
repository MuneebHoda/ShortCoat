"""Actual PostgreSQL races, rollback and durable recovery; synthetic metadata only."""

import asyncio
import logging
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from typing import TYPE_CHECKING, Literal
from uuid import UUID

import pytest
from allowance_fixtures import (
    Clock,
    active_count,
    concurrent,
    ending,
    independent_engine,
    independent_store,
    progress,
    record,
    seed_free_history,
    seed_grant,
    seed_user,
    snapshot,
    start,
    try_reserve,
)
from matchwise_web.allowance.service import AllowanceService
from matchwise_web.allowance.store import _LOCK, AllowanceStore
from matchwise_web.db.schema import grants, interviews
from matchwise_web.interview.ports import InterviewError, InterviewRecord
from sqlalchemy import Engine, ExceptionContext, event, func, select, text

if TYPE_CHECKING:
    from postgres_fixtures import PostgresServer

pytest_plugins = ["postgres_fixtures"]
_SQL_CANARY = "synthetic-private-failure-message"


def _bind_started(store: AllowanceStore, value: InterviewRecord) -> None:
    store.dispatched(value.interview_id, f"dispatch-{value.interview_id.hex}")
    store.bind_job(value.interview_id, f"job-{value.interview_id.hex}")
    store.progress(value.interview_id, progress(value, 0, started=True))


def _grant_state(engine: Engine, identifier: UUID) -> tuple[object, int]:
    with engine.connect() as connection:
        used_at = connection.execute(
            select(grants.c.used_at).where(grants.c.id == identifier)
        ).scalar_one()
        links = connection.execute(
            select(func.count()).select_from(interviews).where(interviews.c.grant_id == identifier)
        ).scalar_one()
    return used_at, int(links)


def test_many_connections_cannot_reserve_twice_for_one_user(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    values = [record(owner) for _ in range(12)]
    results = concurrent(
        postgres_engine,
        clock,
        [partial(try_reserve, value=value) for value in values],
    )
    assert results.count(True) == 1
    assert active_count(postgres_engine) == 1
    with postgres_engine.connect() as connection:
        row = connection.execute(select(interviews)).mappings().one()
    assert row["user_id"] == UUID(owner)
    assert row["status"] == "pending" and not row["counted"]
    assert row["grant_id"] is None and row["funded_by"] == "none"


def test_distinct_connections_share_five_pending_slots_and_reuse_released_capacity(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    values = [record(seed_user(postgres_engine, clock)) for _ in range(12)]
    results = concurrent(
        postgres_engine,
        clock,
        [partial(try_reserve, value=value) for value in values],
    )
    assert results.count(True) == 5
    assert active_count(postgres_engine) == 5
    with postgres_engine.connect() as connection:
        assert set(connection.execute(select(interviews.c.status)).scalars()) == {"pending"}
    winner = next(value for value, accepted in zip(values, results, strict=True) if accepted)
    loser = next(value for value, accepted in zip(values, results, strict=True) if not accepted)
    with independent_store(postgres_engine, clock) as restarted:
        assert not restarted.read(loser.owner_id).can_start
        restarted.abort(winner.interview_id, "start_failed")
        restarted.reserve(loser)
    assert active_count(postgres_engine) == 5
    assert snapshot(postgres_engine, winner.interview_id)["status"] == "failed"


def test_concurrent_grant_reservations_are_owned_held_and_counted_once(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    other = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    seed_free_history(postgres_engine, other, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    values = [record(owner) for _ in range(8)]
    results = concurrent(
        postgres_engine,
        clock,
        [partial(try_reserve, value=value) for value in values]
        + [lambda store: try_reserve(store, record(other))],
    )
    assert results[:-1].count(True) == 1 and results[-1] is False
    assert _grant_state(postgres_engine, grant) == (None, 1)
    winner = next(value for value, accepted in zip(values, results[:-1], strict=True) if accepted)
    store = AllowanceStore(postgres_engine, clock)
    _bind_started(store, winner)
    concurrent(
        postgres_engine,
        clock,
        [lambda store: store.progress(winner.interview_id, progress(winner, 300.001))] * 8,
    )
    first = snapshot(postgres_engine, winner.interview_id)
    assert first["counted"] and first["funded_by"] == "grant" and first["grant_id"] == grant
    assert _grant_state(postgres_engine, grant) == (clock(), 1)
    clock.advance(60)
    concurrent(
        postgres_engine,
        clock,
        [lambda store: store.progress(winner.interview_id, progress(winner, 301))] * 8,
    )
    second = snapshot(postgres_engine, winner.interview_id)
    assert second["counted_at"] == first["counted_at"]
    assert _grant_state(postgres_engine, grant) == (first["counted_at"], 1)


@pytest.mark.parametrize("technical", [False, True])
def test_progress_racing_end_cannot_charge_after_termination(
    postgres_engine: Engine, technical: bool
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    value = start(AllowanceStore(postgres_engine, clock), owner)
    concurrent(
        postgres_engine,
        clock,
        [lambda store: store.progress(value.interview_id, progress(value, 301))] * 6
        + [lambda store: store.end(value.interview_id, ending(value, technical=technical))] * 6,
    )
    first = snapshot(postgres_engine, value.interview_id)
    assert first["status"] == ("failed" if technical else "completed")
    if technical:
        assert first["counted"] is False
    if first["counted"]:
        assert first["duration_sec"] == 301 and first["funded_by"] == "free"
    else:
        assert first["counted_at"] is None and first["funded_by"] == "none"
    assert active_count(postgres_engine) == 0
    concurrent(
        postgres_engine,
        clock,
        [lambda store: store.progress(value.interview_id, progress(value, 400))] * 4
        + [lambda store: store.end(value.interview_id, ending(value, technical=not technical))] * 4,
    )
    assert snapshot(postgres_engine, value.interview_id) == first


def test_conflicting_terminal_decisions_and_duplicate_refunds_are_atomic(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    value = start(AllowanceStore(postgres_engine, clock), owner, elapsed=301)
    concurrent(
        postgres_engine,
        clock,
        [lambda store: store.end(value.interview_id, ending(value))] * 5
        + [lambda store: store.end(value.interview_id, ending(value, technical=True))] * 5,
    )
    first = snapshot(postgres_engine, value.interview_id)
    assert first["status"] in ("completed", "failed")
    if first["status"] == "completed":
        assert first["counted"] and first["grant_id"] == grant
        assert _grant_state(postgres_engine, grant) == (first["counted_at"], 1)
    else:
        assert not first["counted"] and first["counted_at"] is None
        assert first["funded_by"] == "none" and first["grant_id"] is None
        assert _grant_state(postgres_engine, grant) == (None, 0)
    concurrent(
        postgres_engine,
        clock,
        [lambda store: store.end(value.interview_id, ending(value, technical=True))] * 8,
    )
    assert snapshot(postgres_engine, value.interview_id) == first
    assert active_count(postgres_engine) == 0


def test_refund_racing_new_reservation_reuses_one_grant_without_double_funding(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    store = AllowanceStore(postgres_engine, clock)
    old = start(store, owner, elapsed=301)
    new = record(owner)
    outcomes = concurrent(
        postgres_engine,
        clock,
        [
            lambda store: store.end(old.interview_id, ending(old, technical=True)),
            lambda store: try_reserve(store, new),
        ],
    )
    old_row = snapshot(postgres_engine, old.interview_id)
    assert old_row["status"] == "failed" and not old_row["counted"]
    assert old_row["grant_id"] is None and old_row["counted_at"] is None
    if not outcomes[1]:
        store.reserve(new)
    assert active_count(postgres_engine) == 1
    assert snapshot(postgres_engine, new.interview_id)["grant_id"] == grant
    assert _grant_state(postgres_engine, grant) == (None, 1)
    _bind_started(store, new)
    store.progress(new.interview_id, progress(new, 301))
    assert _grant_state(postgres_engine, grant) == (clock(), 1)
    assert snapshot(postgres_engine, new.interview_id)["funded_by"] == "grant"


@pytest.mark.parametrize("elapsed", [0, 301])
def test_frozen_elapsed_heartbeat_beats_abandonment_before_exact_boundary(
    postgres_engine: Engine, elapsed: float
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, owner, elapsed=elapsed)
    clock.advance(179.999)
    concurrent(
        postgres_engine,
        clock,
        [
            lambda store: store.reap(),
            lambda store: store.progress(value.interview_id, progress(value, elapsed)),
        ],
    )
    assert snapshot(postgres_engine, value.interview_id)["status"] == "started"
    clock.advance(179.999)
    assert store.reap() == 0
    clock.advance(0.001)
    assert store.reap() == 1
    row = snapshot(postgres_engine, value.interview_id)
    # Decision D6: a missing heartbeat is a system-side loss and is refunded.
    assert row["status"] == "abandoned" and row["counted"] is False
    assert row["error_code"] == "agent_lost" and row["funded_by"] == "none"
    assert active_count(postgres_engine) == 0


@pytest.mark.parametrize("elapsed", [0, 301])
def test_at_180_seconds_abandonment_and_late_heartbeat_cannot_refund_or_resurrect(
    postgres_engine: Engine, elapsed: float
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    value = start(AllowanceStore(postgres_engine, clock), owner, elapsed=elapsed)
    clock.advance(180)
    concurrent(
        postgres_engine,
        clock,
        [
            lambda store: store.reap(),
            lambda store: store.progress(value.interview_id, progress(value, elapsed)),
        ],
    )
    first = snapshot(postgres_engine, value.interview_id)
    # Decision D6: reaped interviews are refunded exactly once.
    assert first["status"] == "abandoned" and first["counted"] is False
    assert first["end_reason"] == "error" and first["error_code"] == "agent_lost"
    with independent_store(postgres_engine, clock) as restarted:
        restarted.end(value.interview_id, ending(value, technical=True))
        restarted.progress(value.interview_id, progress(value, 400))
        restarted.abort(value.interview_id, "start_failed")
    assert snapshot(postgres_engine, value.interview_id) == first
    assert active_count(postgres_engine) == 0


@pytest.mark.parametrize("state", ["pending", "started", "counted"])
def test_restarted_engine_recovers_durable_reservation_and_abandonment(
    postgres_engine: Engine, state: str
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    with independent_store(postgres_engine, clock) as original:
        if state == "pending":
            value = record(owner)
            original.reserve(value)
        else:
            value = start(original, owner, elapsed=301 if state == "counted" else 0)
    with independent_store(postgres_engine, clock) as restarted:
        assert restarted.get(value.interview_id) is not None
        assert restarted.read(owner).reason == "active_interview"
        clock.advance(180)
        assert restarted.reap() == 1
        assert restarted.reap() == 0
        assert restarted.read(owner).can_start
        replacement = record(owner)
        restarted.reserve(replacement)
    old = snapshot(postgres_engine, value.interview_id)
    # Decision D6: the lost interview is refunded, so the free window stays open
    # and the replacement holds no grant.
    assert old["status"] == "abandoned" and old["counted"] is False
    assert old["error_code"] == "agent_lost"
    assert snapshot(postgres_engine, replacement.interview_id)["status"] == "pending"
    assert snapshot(postgres_engine, replacement.interview_id)["grant_id"] is None
    with postgres_engine.connect() as connection:
        assert (
            connection.execute(select(grants.c.used_at).where(grants.c.id == grant)).scalar_one()
            is None
        )
    assert active_count(postgres_engine) == 1


@contextmanager
def _serialization_failure(
    engine: Engine, operation: Literal["reserve", "count", "refund"]
) -> Iterator[list[str | None]]:
    """A real owned PostgreSQL trigger raises SQLSTATE 40001; SQL is never mocked."""
    condition = {
        "reserve": "TG_OP = 'INSERT'",
        "count": "TG_OP = 'UPDATE' AND NEW.counted AND NOT OLD.counted",
        "refund": "TG_OP = 'UPDATE' AND OLD.counted AND NOT NEW.counted",
    }[operation]
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE FUNCTION shortcoat_test_failure() RETURNS trigger LANGUAGE plpgsql AS $$ "
            f"BEGIN IF {condition} THEN RAISE EXCEPTION USING ERRCODE = '40001', "
            f"MESSAGE = '{_SQL_CANARY}'; END IF; RETURN NEW; END $$"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER shortcoat_test_failure AFTER INSERT OR UPDATE ON interviews "
            "FOR EACH ROW EXECUTE FUNCTION shortcoat_test_failure()"
        )
    observed: list[str | None] = []

    def capture(context: ExceptionContext) -> None:
        observed.append(getattr(context.original_exception, "sqlstate", None))

    event.listen(engine, "handle_error", capture)
    try:
        yield observed
    finally:
        event.remove(engine, "handle_error", capture)
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TRIGGER shortcoat_test_failure ON interviews")
            connection.exec_driver_sql("DROP FUNCTION shortcoat_test_failure()")


@pytest.mark.parametrize("operation", ["reserve", "count", "refund"])
def test_postgresql_raised_serialization_failure_rolls_back_then_next_request_recovers(
    postgres_engine: Engine,
    postgres_server: "PostgresServer",
    caplog: pytest.LogCaptureFixture,
    operation: Literal["reserve", "count", "refund"],
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    store = AllowanceStore(postgres_engine, clock)
    if operation == "reserve":
        value = record(owner)
    else:
        value = start(store, owner, elapsed=301 if operation == "refund" else 0)
    before = snapshot(postgres_engine, value.interview_id) if operation != "reserve" else None
    grant_before = _grant_state(postgres_engine, grant)

    def invoke() -> None:
        if operation == "reserve":
            store.reserve(value)
        elif operation == "count":
            store.progress(value.interview_id, progress(value, 301))
        else:
            store.end(value.interview_id, ending(value, technical=True))

    with _serialization_failure(postgres_engine, operation) as observed:
        with pytest.raises(InterviewError) as caught:
            invoke()
        assert caught.value.code == "unavailable"
        assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert observed == ["40001"]
    assert _grant_state(postgres_engine, grant) == grant_before
    if before is None:
        assert store.get(value.interview_id) is None
        assert active_count(postgres_engine) == 0
    else:
        assert snapshot(postgres_engine, value.interview_id) == before
    invoke()
    row = snapshot(postgres_engine, value.interview_id)
    if operation == "reserve":
        assert row["status"] == "pending" and _grant_state(postgres_engine, grant) == (None, 1)
    elif operation == "count":
        assert row["counted"] and _grant_state(postgres_engine, grant) == (clock(), 1)
    else:
        assert row["status"] == "failed" and not row["counted"]
        assert row["grant_id"] is None and _grant_state(postgres_engine, grant) == (None, 0)
    assert _SQL_CANARY not in caplog.text
    assert _SQL_CANARY not in postgres_server.logs()


@pytest.mark.parametrize("operation", ["reserve", "count", "refund"])
def test_terminated_database_connection_fails_closed_then_next_request_recovers(
    postgres_engine: Engine,
    operation: Literal["reserve", "count", "refund"],
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    healthy = AllowanceStore(postgres_engine, clock)
    value = (
        record(owner)
        if operation == "reserve"
        else start(healthy, owner, elapsed=301 if operation == "refund" else 0)
    )
    before = snapshot(postgres_engine, value.interview_id) if operation != "reserve" else None
    grant_before = _grant_state(postgres_engine, grant)
    separate = independent_engine(postgres_engine)
    disconnected: list[bool] = []

    def capture(context: ExceptionContext) -> None:
        disconnected.append(context.is_disconnect)

    event.listen(separate, "handle_error", capture)
    try:
        with separate.connect() as connection:
            pid = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
        # Kill only this test's warmed, idle connection; the next store checkout
        # must encounter the physical failure rather than mocked SQL execution.
        with postgres_engine.connect() as connection:
            assert connection.execute(
                text("SELECT pg_terminate_backend(:pid, 5000)"), {"pid": pid}
            ).scalar_one()
        store = AllowanceStore(separate, clock)

        def invoke() -> None:
            if operation == "reserve":
                store.reserve(value)
            elif operation == "count":
                store.progress(value.interview_id, progress(value, 301))
            else:
                store.end(value.interview_id, ending(value, technical=True))

        with pytest.raises(InterviewError) as caught:
            invoke()
        assert caught.value.code == "unavailable"
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        assert disconnected == [True]
        assert _grant_state(postgres_engine, grant) == grant_before
        if before is None:
            assert healthy.get(value.interview_id) is None
            assert active_count(postgres_engine) == 0
        else:
            assert snapshot(postgres_engine, value.interview_id) == before
        invoke()
        row = snapshot(postgres_engine, value.interview_id)
        if operation == "reserve":
            assert row["status"] == "pending" and _grant_state(postgres_engine, grant) == (None, 1)
        elif operation == "count":
            assert row["counted"] and _grant_state(postgres_engine, grant) == (clock(), 1)
        else:
            assert row["status"] == "failed" and not row["counted"]
            assert row["grant_id"] is None and _grant_state(postgres_engine, grant) == (None, 0)
    finally:
        event.remove(separate, "handle_error", capture)
        separate.dispose()


def _wait_for_advisory_waiter(engine: Engine) -> None:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        with engine.connect() as connection:
            waiting = connection.execute(
                text(
                    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted "
                    "AND classid = :namespace AND objid = :resource AND objsubid = 2 "
                    "AND database = (SELECT oid FROM pg_database "
                    "WHERE datname = current_database())"
                ),
                {"namespace": _LOCK[0], "resource": _LOCK[1]},
            ).scalar_one()
        if waiting:
            return
        time.sleep(0.01)
    raise AssertionError("Allowance operation did not wait for the PostgreSQL advisory lock.")


def test_waiting_heartbeat_uses_time_after_the_database_lock(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    value = start(AllowanceStore(postgres_engine, clock), owner, elapsed=301)
    clock.advance(179.999)
    with independent_store(postgres_engine, clock) as other:
        with ThreadPoolExecutor(max_workers=1) as executor:
            with postgres_engine.begin() as blocker:
                blocker.execute(
                    text("SELECT pg_advisory_xact_lock(:namespace, :resource)"),
                    {"namespace": _LOCK[0], "resource": _LOCK[1]},
                )
                pending = executor.submit(other.progress, value.interview_id, progress(value, 301))
                _wait_for_advisory_waiter(postgres_engine)
                clock.advance(0.001)
            pending.result(timeout=10)
    row = snapshot(postgres_engine, value.interview_id)
    assert row["status"] == "abandoned" and not row["counted"]
    assert row["error_code"] == "agent_lost"
    assert active_count(postgres_engine) == 0


def test_cancelled_async_reservation_joins_commit_before_start_cleanup(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    value = record(owner)

    async def scenario() -> None:
        separate = independent_engine(postgres_engine)
        service = AllowanceService(AllowanceStore(separate, clock), owned_engine=separate)
        try:
            with postgres_engine.begin() as blocker:
                blocker.execute(
                    text("SELECT pg_advisory_xact_lock(:namespace, :resource)"),
                    {"namespace": _LOCK[0], "resource": _LOCK[1]},
                )
                pending = asyncio.create_task(service.reserve(value))
                await asyncio.to_thread(_wait_for_advisory_waiter, postgres_engine)
                pending.cancel()
                await asyncio.sleep(0)
                assert not pending.done()
                # A repeated cancellation must not abandon the already-running transaction.
                pending.cancel()
                await asyncio.sleep(0)
                assert not pending.done()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(pending, timeout=10)
            assert snapshot(postgres_engine, value.interview_id)["status"] == "pending"
            await service.abort(value.interview_id, "start_failed")
            terminal = snapshot(postgres_engine, value.interview_id)
            assert terminal["status"] == "failed" and not terminal["counted"]
            assert active_count(postgres_engine) == 0
        finally:
            await service.aclose()
        assert snapshot(postgres_engine, value.interview_id) == terminal
        assert active_count(postgres_engine) == 0

    asyncio.run(scenario())


def test_maintenance_reaps_first_cancelled_start_without_a_successful_caller(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    value = record(owner)

    async def scenario() -> None:
        separate = independent_engine(postgres_engine)
        service = AllowanceService(AllowanceStore(separate, clock), owned_engine=separate)
        maintenance = asyncio.create_task(service.maintain())
        try:
            with postgres_engine.begin() as blocker:
                blocker.execute(
                    text("SELECT pg_advisory_xact_lock(:namespace, :resource)"),
                    {"namespace": _LOCK[0], "resource": _LOCK[1]},
                )
                pending = asyncio.create_task(service.reserve(value))
                await asyncio.to_thread(_wait_for_advisory_waiter, postgres_engine)
                pending.cancel()
                await asyncio.sleep(0)
                assert not pending.done()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(pending, timeout=10)
            assert snapshot(postgres_engine, value.interview_id)["status"] == "pending"
            # Simulate failed caller cleanup: no further allowance call triggers a sweep.
            clock.advance(180)
            async with asyncio.timeout(5):
                while snapshot(postgres_engine, value.interview_id)["status"] != "abandoned":
                    await asyncio.sleep(0.02)
            assert active_count(postgres_engine) == 0
            assert not snapshot(postgres_engine, value.interview_id)["counted"]
        finally:
            maintenance.cancel()
            await asyncio.gather(maintenance, return_exceptions=True)
            await service.aclose()

    asyncio.run(scenario())
