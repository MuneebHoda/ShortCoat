"""Real disposable PostgreSQL projections, grant races and durable retries."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from matchwise_web.admin.models import Filters
from matchwise_web.admin.queries import AdminStore, aggregate
from matchwise_web.admin.seed import VERSION, synthetic_plan, synthetic_snapshot
from matchwise_web.allowance.store import AllowanceStore
from matchwise_web.db.schema import events, grants, interviews, surveys, users
from matchwise_web.interview.ports import InterviewError
from sqlalchemy import Engine

pytest_plugins = ["postgres_fixtures"]


def _seed(engine: Engine) -> None:
    data = synthetic_snapshot()
    with engine.begin() as connection:
        for row in data.interviews:
            connection.execute(
                users.insert().values(id=row["user_id"], email_hash=f"{row['user_id'].int:064x}")
            )
        for row in data.interviews:
            connection.execute(
                interviews.insert().values(
                    **dict(row),
                    funded_by="free" if row["counted"] else "none",
                    counted_at=row["ended_at"] if row["counted"] else None,
                    end_reason="completed"
                    if row["status"] == "completed"
                    else "error"
                    if row["status"] == "failed"
                    else None,
                )
            )
        for row in data.events:
            connection.execute(events.insert().values(id=uuid4(), **dict(row)))
        for row in data.surveys:
            connection.execute(surveys.insert().values(**dict(row)))


def test_database_projection_matches_known_counts_and_uses_current_lifecycle(
    postgres_engine: Engine,
) -> None:
    _seed(postgres_engine)
    filters = Filters(start=date(2026, 11, 1), end=date(2026, 11, 3))
    snapshot = AdminStore(postgres_engine).load(filters, synthetic_plan())
    result = aggregate(
        snapshot,
        filters,
        instruction_version=VERSION,
        content_status="draft",
        plan=synthetic_plan(),
    )
    tables = {table.id: table for table in result.tables}
    assert tables["costs"].rows == ((4, 2, 3, 1, 4.0, 4 / 3, None, None),)
    assert tables["confidence"].rows == ((2, 2.5, 3.0, 0.5, 1),)
    assert tables["funnel"].rows[-1][1] == 1
    assert tables["plan"].rows[0][4:] == (35.0, 3, 1, None, "80% warning")
    # A refund doesn't remove old counted events; only current state is authoritative.
    row = synthetic_snapshot().interviews[0]
    with postgres_engine.begin() as connection:
        connection.execute(
            interviews.update()
            .where(interviews.c.id == row["id"])
            .values(counted=False, counted_at=None, funded_by="none")
        )
    updated = AdminStore(postgres_engine).load(filters, None)
    assert sum(row["counted"] for row in updated.interviews) == 1


def test_inclusive_day_specialty_empty_and_partial_period_filters(postgres_engine: Engine) -> None:
    _seed(postgres_engine)
    store = AdminStore(postgres_engine)
    first_day = Filters(start=date(2026, 11, 1), end=date(2026, 11, 1))
    snapshot = store.load(first_day, synthetic_plan())
    assert len(snapshot.interviews) == 2
    tables = {
        table.id: table
        for table in aggregate(
            snapshot,
            first_day,
            instruction_version=VERSION,
            content_status="unknown",
            plan=synthetic_plan(),
        ).tables
    }
    assert tables["costs"].rows == ((2, 1, 2, 0, 2.0, 1.0, 1.0, 2.0),)
    # Plan usage is explicitly project-wide, not a filtered invoice.
    assert snapshot.plan_minutes == 35
    filtered = Filters(start=date(2026, 11, 1), end=date(2026, 11, 3), specialty="general-surgery")
    data = store.load(filtered, None)
    assert len(data.interviews) == 1 and data.interviews[0]["est_cost_usd"] == Decimal("2")
    assert len(data.surveys) == 2
    result = aggregate(
        data, filtered, instruction_version=VERSION, content_status="unknown", plan=None
    )
    tables = {table.id: table for table in result.tables}
    assert tables["funnel"].rows[0][1] is None
    assert tables["coming_soon"].rows[0][1] is None
    assert ("All interviewers busy", None, None) in tables["usage"].rows
    assert tables["errors"].rows == ((None, "unattributed", None),)
    assert all(row[3:] == (None, None) for row in tables["surveys"].rows if row[0] == "coming_soon")
    assert tables["costs"].rows == ((1, 1, 1, 0, 2.0, 2.0, 2.0, 2.0),)
    empty = store.load(Filters(start=date(2026, 12, 1), end=date(2026, 12, 1)), None)
    assert not empty.interviews and not empty.events and not empty.surveys


def test_prior_pre_survey_pairs_without_expanding_post_submission_filter(
    postgres_engine: Engine,
) -> None:
    _seed(postgres_engine)
    with postgres_engine.begin() as connection:
        connection.execute(
            surveys.update()
            .where(surveys.c.context == "pre_interview")
            .values(created_at=sa.column("created_at") - timedelta(days=1))
        )
    filters = Filters(start=date(2026, 11, 2), end=date(2026, 11, 2))
    data = AdminStore(postgres_engine).load(filters, None)
    assert len(data.pre_surveys) == 1
    table = next(
        table
        for table in aggregate(
            data, filters, instruction_version=VERSION, content_status="unknown", plan=None
        ).tables
        if table.id == "confidence"
    )
    assert table.rows == ((1, 3.0, 2.0, -1.0, 0),)


def test_error_end_dates_and_global_event_match_cross_periods(postgres_engine: Engine) -> None:
    _seed(postgres_engine)
    failed = synthetic_snapshot().interviews[1]
    with postgres_engine.begin() as connection:
        connection.execute(
            interviews.update()
            .where(interviews.c.id == failed["id"])
            .values(ended_at=failed["ended_at"] + timedelta(days=1))
        )
        connection.execute(
            events.update()
            .where(
                events.c.interview_id == failed["id"],
                events.c.type == "error",
            )
            .values(ts=failed["ended_at"] + timedelta(days=2))
        )

    def error_rows(day: int) -> tuple[tuple[str | int | float | None, ...], ...]:
        filters = Filters(start=date(2026, 11, day), end=date(2026, 11, day))
        data = AdminStore(postgres_engine).load(filters, None)
        dashboard = aggregate(
            data, filters, instruction_version=VERSION, content_status="unknown", plan=None
        )
        return next(table.rows for table in dashboard.tables if table.id == "errors")

    first, second, third = error_rows(1), error_rows(2), error_rows(3)
    assert all(row[1] != "provider_error" for row in first + second)
    assert third == (("2026-11-03", "provider_error", 4),)
    # Without an event, an interview reserved earlier still contributes exactly
    # one lifecycle error in its end period, independent of reservation cohort.
    with postgres_engine.begin() as connection:
        connection.execute(
            events.delete().where(events.c.interview_id == failed["id"], events.c.type == "error")
        )
    assert ("2026-11-02", "provider_error", 1) in error_rows(2)
    assert all(row[1] != "provider_error" for row in error_rows(1) + error_rows(3))


def _users(engine: Engine) -> tuple[UUID, str, UUID, str]:
    actor, target, other = uuid4(), uuid4(), uuid4()
    with engine.begin() as connection:
        for identifier, hashed in ((actor, "a" * 64), (target, "b" * 64), (other, "c" * 64)):
            connection.execute(users.insert().values(id=identifier, email_hash=hashed))
    return actor, "b" * 64, target, "c" * 64


def test_concurrent_retry_is_durable_and_cannot_change_recipient_or_actor(
    postgres_engine: Engine,
) -> None:
    actor, hashed, target, other_hash = _users(postgres_engine)
    identifier = uuid4()

    def issue(_: int) -> None:
        AllowanceStore(postgres_engine).issue_grant(identifier, hashed, str(actor))

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(issue, range(8)))
    with postgres_engine.begin() as connection:
        row = connection.execute(sa.select(grants)).mappings().one()
        assert (
            row["id"] == identifier
            and row["user_id"] == target
            and row["granted_by_hash"] == "a" * 64
        )
        connection.execute(grants.update().values(used_at=sa.func.now()))
    # A new service instance and a consumed grant cannot turn a retry into another grant.
    AllowanceStore(postgres_engine).issue_grant(identifier, hashed, str(actor))
    for recipient, requester in ((other_hash, actor), (hashed, target)):
        with pytest.raises(InterviewError, match="invalid_message"):
            AllowanceStore(postgres_engine).issue_grant(identifier, recipient, str(requester))
    with postgres_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(grants)).scalar_one() == 1
        assert connection.execute(sa.select(grants.c.used_at)).scalar_one() is not None
    # A fresh, explicit action adds exactly one additional grant.
    AllowanceStore(postgres_engine).issue_grant(uuid4(), hashed, str(actor))
    assert AllowanceStore(postgres_engine).read(str(target)).has_grant


def test_invalid_grant_target_or_actor_rolls_back(postgres_engine: Engine) -> None:
    actor, hashed, _, _ = _users(postgres_engine)
    store = AllowanceStore(postgres_engine)
    for target_hash, actor_id in (("d" * 64, str(actor)), (hashed, str(uuid4()))):
        with pytest.raises(InterviewError):
            store.issue_grant(uuid4(), target_hash, actor_id)
    with postgres_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(grants)).scalar_one() == 0
