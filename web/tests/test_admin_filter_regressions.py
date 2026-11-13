"""Missing specialty attribution and cross-period error accounting regressions."""

from dataclasses import replace
from datetime import UTC, date, datetime

from matchwise_web.admin.models import Filters
from matchwise_web.admin.queries import Snapshot, aggregate
from matchwise_web.admin.seed import VERSION, synthetic_snapshot
from matchwise_web.db.schema import COMING_SOON_SPECIALTIES


def test_unattributed_metrics_remain_unknown_under_specialty_filter() -> None:
    original = synthetic_snapshot()
    rows = [row for row in original.interviews if row["specialty_id"] == "internal-medicine"]
    identifiers = {row["id"] for row in rows}
    data = replace(
        original,
        interviews=rows,
        events=[row for row in original.events if row["interview_id"] in identifiers],
        surveys=[row for row in original.surveys if row["interview_id"] in identifiers],
        pre_surveys=[row for row in original.pre_surveys if row["interview_id"] in identifiers],
    )
    filters = Filters(start=date(2026, 11, 1), end=date(2026, 11, 3), specialty="internal-medicine")
    tables = {
        table.id: table
        for table in aggregate(
            data, filters, instruction_version=VERSION, content_status="unknown", plan=None
        ).tables
    }
    assert ("All interviewers busy", None, None) in tables["usage"].rows
    # Per-specialty demand (#114) is unknown under a specialty filter, row by row.
    assert tables["coming_soon"].rows == tuple(
        (name, None) for name in (*COMING_SOON_SPECIALTIES, "unattributed")
    )
    assert [row[2:] for row in tables["surveys"].rows if row[0] == "coming_soon"] == [
        (None, None, None)
    ] * 4
    assert [row[2:] for row in tables["willingness"].rows if row[0] == "coming_soon"] == [
        (None, None, None)
    ] * 4
    assert [row[2:] for row in tables["price_bands"].rows if row[0] == "coming_soon"] == [
        (None, None)
    ] * 6
    assert (None, "unattributed", None) in tables["errors"].rows
    assert ("2026-11-01", "provider_error", 4) in tables["errors"].rows


def test_lifecycle_errors_use_end_period_and_delayed_events_are_not_counted_twice() -> None:
    failed = synthetic_snapshot().interviews[1]
    terminal = dict(failed, ended_at=datetime(2026, 11, 2, 0, 5, tzinfo=UTC))
    data = Snapshot([], [], [], [], frozenset(), error_interviews=[terminal])

    def errors(day: int, snapshot: Snapshot) -> tuple[tuple[str | int | float | None, ...], ...]:
        filters = Filters(start=date(2026, 11, day), end=date(2026, 11, day))
        dashboard = aggregate(
            snapshot, filters, instruction_version=VERSION, content_status="unknown", plan=None
        )
        return next(table.rows for table in dashboard.tables if table.id == "errors")

    assert errors(1, data) == ()
    assert errors(2, data) == (("2026-11-02", "provider_error", 1),)
    assert errors(3, data) == ()
    # A delayed matching event is canonical even though it belongs to another
    # period. The fallback cannot be counted on day 2 as well as that event.
    represented = frozenset({(failed["id"], "provider_error")})
    recorded = replace(data, represented_errors=represented)
    assert errors(2, recorded) == ()
    event = dict(synthetic_snapshot().events[-2], ts=datetime(2026, 11, 3, 0, 5, tzinfo=UTC))
    assert errors(3, replace(recorded, events=[event])) == (("2026-11-03", "provider_error", 4),)
