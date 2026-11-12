"""Real PostgreSQL accounting boundaries and safe metadata lifecycle transitions."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from allowance_fixtures import (
    VERSION,
    Clock,
    ending,
    progress,
    record,
    seed_free_history,
    seed_grant,
    seed_user,
    snapshot,
    start,
)
from matchwise_core.interview_contracts import EndRequest, ProgressRequest
from matchwise_web.allowance.store import AllowanceStore
from matchwise_web.db import MetadataError, downgrade, migrate
from matchwise_web.db.inputs import InterviewMetadata
from matchwise_web.db.schema import grants, interviews
from matchwise_web.interview.ports import InterviewError, InterviewRecord
from sqlalchemy import Engine

pytest_plugins = ["postgres_fixtures"]


def _grant_used(engine: Engine, identifier: UUID) -> datetime | None:
    with engine.connect() as connection:
        result = connection.execute(
            sa.select(grants.c.used_at).where(grants.c.id == identifier)
        ).scalar_one()
    assert result is None or isinstance(result, datetime)
    return result


def _bound(store: AllowanceStore, owner: str) -> InterviewRecord:
    value = record(owner)
    store.reserve(value)
    store.dispatched(value.interview_id, f"dispatch-{value.interview_id.hex}")
    store.bind_job(value.interview_id, f"job-{value.interview_id.hex}")
    return value


def _revision(engine: Engine, revision: str) -> None:
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).parents[1] / "matchwise_web/db/migrations")
    )
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


def test_initial_eligibility_and_pending_reservation(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    assert store.read(owner).model_dump() == {
        "can_start": True,
        "reason": None,
        "next_free_at": None,
        "has_grant": False,
    }
    value = record(owner)
    store.reserve(value)
    store.reserve(value)
    row = snapshot(postgres_engine, value.interview_id)
    assert row["reserved_at"] == clock()
    assert row["last_progress_at"] is None
    assert row["status"] == "pending" and not row["counted"]
    assert store.read(owner).reason == "active_interview"
    assert store.get(value.interview_id) == value
    assert store.get(uuid4()) is None


@pytest.mark.parametrize(
    "local_time",
    [
        datetime(2026, 2, 15, 12, tzinfo=ZoneInfo("America/Chicago")),
        datetime(2026, 10, 15, 12, tzinfo=ZoneInfo("America/Chicago")),
        datetime(2026, 12, 15, 23, 59, tzinfo=UTC),
        datetime(2028, 1, 31, 12, tzinfo=UTC),
    ],
)
def test_free_window_is_exactly_thirty_utc_days(
    postgres_engine: Engine, local_time: datetime
) -> None:
    # PostgreSQL can return timestamptz in the session's DST-observing timezone.
    with postgres_engine.begin() as connection:
        connection.execute(sa.text("SET TIME ZONE 'America/Chicago'"))
    clock = Clock(local_time.astimezone(UTC))
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, owner, elapsed=300.001)
    counted_at = clock()
    store.end(value.interview_id, ending(value))
    clock.value = counted_at + timedelta(days=30) - timedelta(microseconds=1)
    blocked = store.read(owner)
    assert not blocked.can_start and blocked.reason == "allowance_unavailable"
    assert blocked.next_free_at == counted_at + timedelta(days=30)
    clock.advance(0.000001)
    assert store.read(owner).can_start and store.read(owner).next_free_at is None
    clock.advance(86400)
    assert store.read(owner).can_start


@pytest.mark.parametrize(
    "elapsed,counted", [(299.999, False), (300.0, False), (300.001, True), (301.0, True)]
)
def test_counting_requires_strictly_more_than_five_minutes(
    postgres_engine: Engine, elapsed: float, counted: bool
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, owner, elapsed=elapsed)
    row = snapshot(postgres_engine, value.interview_id)
    assert row["counted"] is counted
    assert row["counted_at"] == (clock() if counted else None)
    assert row["funded_by"] == ("free" if counted else "none")
    clock.advance(1)
    store.progress(value.interview_id, progress(value, elapsed))
    assert snapshot(postgres_engine, value.interview_id)["counted_at"] == row["counted_at"]


def test_duplicate_and_reordered_signals_never_reset_accounting(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = _bound(store, owner)
    store.progress(value.interview_id, progress(value, 301))
    first = snapshot(postgres_engine, value.interview_id)
    clock.advance(60)
    store.progress(value.interview_id, progress(value, 0, started=True))
    assert snapshot(postgres_engine, value.interview_id) == first
    store.progress(value.interview_id, progress(value, 100))
    row = snapshot(postgres_engine, value.interview_id)
    assert row["duration_sec"] == 301
    assert row["counted_at"] == first["counted_at"]
    assert row["started_at"] == first["started_at"]
    assert row["last_progress_at"] == clock()


def test_grant_hold_count_refund_and_reuse_are_atomic(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    store = AllowanceStore(postgres_engine, clock)
    status = store.read(owner)
    assert status.can_start and status.has_grant and status.next_free_at is not None
    value = start(store, owner)
    pending = snapshot(postgres_engine, value.interview_id)
    assert pending["grant_id"] == grant and pending["funded_by"] == "none"
    assert _grant_used(postgres_engine, grant) is None
    assert not store.read(owner).has_grant
    store.progress(value.interview_id, progress(value, 301))
    row = snapshot(postgres_engine, value.interview_id)
    assert row["counted"] and row["funded_by"] == "grant" and row["grant_id"] == grant
    assert _grant_used(postgres_engine, grant) == clock()
    assert store.read(owner).next_free_at == status.next_free_at
    store.end(value.interview_id, ending(value, technical=True))
    refunded = snapshot(postgres_engine, value.interview_id)
    assert not refunded["counted"] and refunded["counted_at"] is None
    assert refunded["funded_by"] == "none" and refunded["grant_id"] is None
    assert _grant_used(postgres_engine, grant) is None
    assert store.read(owner).has_grant and store.read(owner).can_start
    store.end(value.interview_id, ending(value, technical=True))
    replacement = start(store, owner, elapsed=301)
    assert snapshot(postgres_engine, replacement.interview_id)["grant_id"] == grant


def test_normally_consumed_grant_is_exhausted_without_resetting_free_window(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    store = AllowanceStore(postgres_engine, clock)
    deadline = store.read(owner).next_free_at
    value = start(store, owner, elapsed=301)
    store.end(value.interview_id, ending(value))
    status = store.read(owner)
    assert not status.can_start and status.reason == "allowance_unavailable"
    assert not status.has_grant and status.next_free_at == deadline
    assert _grant_used(postgres_engine, grant) == clock()
    assert snapshot(postgres_engine, value.interview_id)["grant_id"] == grant


def test_free_window_falls_back_to_latest_still_counted_history_after_refund(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    older = seed_free_history(postgres_engine, owner, clock)
    older_counted_at = snapshot(postgres_engine, older)["counted_at"]
    clock.advance(20 * 86400)
    newer = seed_free_history(postgres_engine, owner, clock)
    # Synthetic legacy history may contain overlapping counts; a refund must
    # still derive eligibility from retained rows, never a user-level cache.
    with postgres_engine.begin() as connection:
        connection.execute(
            sa.update(interviews)
            .where(interviews.c.id == newer)
            .values(
                status="started",
                ended_at=None,
                end_reason=None,
                last_progress_at=clock(),
                dispatch_id=f"dispatch-{newer.hex}",
                job_id=f"job-{newer.hex}",
            )
        )
    store = AllowanceStore(postgres_engine, clock)
    assert store.read(owner).next_free_at == clock() + timedelta(days=29)
    value = InterviewRecord(newer, owner, VERSION)
    store.end(newer, ending(value, technical=True))
    status = store.read(owner)
    assert not status.can_start
    assert status.next_free_at == older_counted_at + timedelta(days=30)
    assert snapshot(postgres_engine, newer)["counted_at"] is None
    assert snapshot(postgres_engine, older)["counted"]


def test_free_funding_wins_even_when_grant_was_held_before_expiration(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    history = seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    with postgres_engine.begin() as connection:
        connection.execute(
            sa.update(interviews)
            .where(interviews.c.id == history)
            .values(
                reserved_at=clock() - timedelta(days=30),
                started_at=clock() - timedelta(days=30),
                counted_at=clock() - timedelta(days=30) + timedelta(seconds=60),
                ended_at=clock() - timedelta(days=30) + timedelta(seconds=60),
                last_progress_at=clock() - timedelta(days=30) + timedelta(seconds=60),
            )
        )
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, owner)
    assert snapshot(postgres_engine, value.interview_id)["grant_id"] == grant
    clock.advance(60)
    store.progress(value.interview_id, progress(value, 301))
    row = snapshot(postgres_engine, value.interview_id)
    assert row["funded_by"] == "free" and row["grant_id"] is None
    assert _grant_used(postgres_engine, grant) is None


@pytest.mark.parametrize("elapsed", [0.0, 301.0])
def test_abandonment_exact_boundary_preserves_counted_funding(
    postgres_engine: Engine, elapsed: float
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, owner, elapsed=elapsed)
    clock.advance(179.999)
    assert store.reap() == 0
    clock.advance(0.001)
    assert store.reap() == 1
    row = snapshot(postgres_engine, value.interview_id)
    assert row["status"] == "abandoned" and row["end_reason"] == "error"
    # Decision D6: the reaper's missing-heartbeat outcome is a refunded agent loss.
    assert row["error_code"] == "agent_lost"
    assert row["counted"] is False
    store.end(value.interview_id, ending(value, technical=True))
    store.abort(value.interview_id, "shutdown")
    store.progress(value.interview_id, progress(value, 400))
    assert snapshot(postgres_engine, value.interview_id) == row


def test_frozen_elapsed_heartbeats_preserve_liveness_and_browser_end_does_not_refund(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, owner, elapsed=301)
    for _ in range(4):
        clock.advance(60)
        store.progress(value.interview_id, progress(value, 301))
        assert store.reap() == 0
    store.client_end(value.interview_id)
    row = snapshot(postgres_engine, value.interview_id)
    assert row["status"] == "started" and row["counted"]
    clock.advance(180)
    assert store.reap() == 1


@pytest.mark.parametrize("termination", ["completed", "hard_stop", "user_ended", "error"])
def test_first_terminal_decision_wins(postgres_engine: Engine, termination: str) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, owner, elapsed=301)
    event = EndRequest.from_json(
        '{"schemaVersion":1,"jobId":"job-'
        + value.interview_id.hex
        + '","reason":"'
        + termination
        + '"'
        + (',"errorCode":"technical_failure"' if termination == "error" else "")
        + "}"
    )
    store.end(value.interview_id, event)
    row = snapshot(postgres_engine, value.interview_id)
    assert row["counted"] is (termination != "error")
    store.end(value.interview_id, ending(value, technical=termination != "error"))
    store.abort(value.interview_id, "start_failed")
    store.progress(value.interview_id, progress(value, 400))
    assert snapshot(postgres_engine, value.interview_id) == row


def test_pending_end_requires_trusted_start_proof_but_context_loss_can_cleanup(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = _bound(store, owner)
    with pytest.raises(InterviewError, match="invalid_message"):
        store.end(value.interview_id, ending(value))
    store.abort(value.interview_id, "context_expired")
    next_value = record(owner)
    store.reserve(next_value)
    store.dispatched(next_value.interview_id, f"dispatch-{next_value.interview_id.hex}")
    store.end(
        next_value.interview_id,
        EndRequest(
            schema_version=1, job_id="job-context-lost", reason="error", error_code="context_lost"
        ),
    )
    row = snapshot(postgres_engine, next_value.interview_id)
    assert row["job_id"] == "job-context-lost" and row["status"] == "failed"


def test_precounct_terminal_releases_grant_hold(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    seed_free_history(postgres_engine, owner, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, owner, elapsed=300)
    store.end(
        value.interview_id,
        EndRequest(schema_version=1, job_id=f"job-{value.interview_id.hex}", reason="user_ended"),
    )
    row = snapshot(postgres_engine, value.interview_id)
    assert row["status"] == "ended_early" and row["grant_id"] is None
    assert not row["counted"] and _grant_used(postgres_engine, grant) is None
    assert store.read(owner).has_grant


def test_previous_selection_is_latest_nonempty_draw_not_asked_history(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    assert store.previous_item_ids(owner) == ()
    value = record(owner)
    store.reserve(value)
    store.selected(value.interview_id, ("IM-001", "CORE-002"))
    store.selected(value.interview_id, ("IM-001", "CORE-002"))
    with pytest.raises(InterviewError, match="invalid_message"):
        store.selected(value.interview_id, ("IM-003",))
    store.abort(value.interview_id, "start_failed")
    clock.advance(1)
    empty = record(owner)
    store.reserve(empty)
    assert store.previous_item_ids(owner) == ("IM-001", "CORE-002")
    assert snapshot(postgres_engine, value.interview_id)["asked_item_ids"] == []


@pytest.mark.parametrize("operation", ["selected", "dispatched", "bind_job"])
def test_expired_start_prerequisites_commit_abandonment_and_reject_continuation(
    postgres_engine: Engine, operation: str
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = record(owner)
    store.reserve(value)
    if operation == "bind_job":
        store.dispatched(value.interview_id, "dispatch-synthetic")

    def invoke() -> None:
        if operation == "selected":
            store.selected(value.interview_id, ("IM-001",))
        elif operation == "dispatched":
            store.dispatched(value.interview_id, "dispatch-synthetic")
        else:
            store.bind_job(value.interview_id, "job-synthetic")

    invoke()
    original = snapshot(postgres_engine, value.interview_id)
    invoke()
    assert snapshot(postgres_engine, value.interview_id) == original
    clock.advance(180)
    with pytest.raises(InterviewError, match="context_unavailable"):
        invoke()
    expired = snapshot(postgres_engine, value.interview_id)
    assert expired["status"] == "abandoned" and expired["ended_at"] == clock()
    assert not expired["counted"] and expired["grant_id"] is None
    store.reserve(record(owner))
    assert snapshot(postgres_engine, value.interview_id) == expired


def test_wrong_job_version_or_constructed_content_fails_closed(
    postgres_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = start(store, owner)
    original = snapshot(postgres_engine, value.interview_id)
    canary = "synthetic private CV TRANSCRIPT faculty rubric canary"
    requests = [
        progress(value, 301).model_copy(update={"job_id": "stale-job"}),
        progress(value, 301).model_copy(update={"instruction_version": "other+1234abcd"}),
        progress(value, 301).model_copy(update={"elapsed_sec": canary}),
        ProgressRequest.model_construct(
            schema_version=1,
            job_id=canary,
            event="progress",
            elapsed_sec=301,
            avatar_mode="none",
            instruction_version=VERSION,
        ),
    ]
    for request in requests:
        with pytest.raises(InterviewError) as caught:
            store.progress(value.interview_id, request)
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        assert canary not in str(caught.value)
        assert snapshot(postgres_engine, value.interview_id) == original
    with pytest.raises(InterviewError, match="invalid_message"):
        store.selected(value.interview_id, (canary,))
    with pytest.raises(InterviewError, match="unauthorized"):
        store.read(str(uuid4()))
    assert canary not in caplog.text


def test_reserved_timestamp_and_active_user_unique_constraint(postgres_engine: Engine) -> None:
    inspector = sa.inspect(postgres_engine)
    column = next(x for x in inspector.get_columns("interviews") if x["name"] == "reserved_at")
    assert column["nullable"] is False and column["default"] is not None
    index = next(
        x for x in inspector.get_indexes("interviews") if x["name"] == "uq_interviews_active_user"
    )
    assert index["unique"] and index["column_names"] == ["user_id"]
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    store = AllowanceStore(postgres_engine, clock)
    value = record(owner)
    store.reserve(value)
    with pytest.raises(sa.exc.IntegrityError):
        with postgres_engine.begin() as connection:
            connection.execute(interviews.insert().values(id=uuid4(), user_id=UUID(owner)))
    parsed = InterviewMetadata.parse({"id": uuid4(), "user_id": UUID(owner)})
    assert parsed.reserved_at.utcoffset() == timedelta(0)
    assert parsed.last_progress_at is None


def test_legacy_active_duplicate_migration_rolls_back_without_rewriting_rows(
    empty_postgres_engine: Engine,
) -> None:
    engine = empty_postgres_engine
    _revision(engine, "0002_pilot_auth")
    clock = Clock()
    owner = seed_user(engine, clock)
    ids = [uuid4(), uuid4()]
    with engine.begin() as connection:
        for identifier in ids:
            connection.execute(
                sa.text("INSERT INTO interviews (id,user_id) VALUES (:id,:owner)"),
                {"id": identifier, "owner": UUID(owner)},
            )
    with pytest.raises(MetadataError, match="migration_failed"):
        with engine.begin() as connection:
            migrate(connection)
    assert "reserved_at" not in {x["name"] for x in sa.inspect(engine).get_columns("interviews")}
    with engine.connect() as connection:
        assert set(connection.execute(sa.text("SELECT id FROM interviews")).scalars()) == set(ids)
        assert (
            connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
            == "0002_pilot_auth"
        )


def test_migration_backfill_does_not_fabricate_heartbeat_and_populated_downgrade_refuses(
    empty_postgres_engine: Engine,
) -> None:
    engine = empty_postgres_engine
    _revision(engine, "0002_pilot_auth")
    clock = Clock()
    owner = seed_user(engine, clock)
    identifier = uuid4()
    with engine.begin() as connection:
        connection.execute(
            sa.text("INSERT INTO interviews (id,user_id) VALUES (:id,:owner)"),
            {"id": identifier, "owner": UUID(owner)},
        )
        before = connection.execute(sa.text("SELECT clock_timestamp()")).scalar_one()
    with engine.begin() as connection:
        migrate(connection)
        after = connection.execute(sa.text("SELECT clock_timestamp()")).scalar_one()
    row = snapshot(engine, identifier)
    assert before <= row["reserved_at"] <= after
    assert row["last_progress_at"] is None
    with pytest.raises(MetadataError, match="migration_failed"):
        with engine.begin() as connection:
            downgrade(connection)
    assert snapshot(engine, identifier) == row
