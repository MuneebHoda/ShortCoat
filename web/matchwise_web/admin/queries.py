"""Read only metadata projections; aggregate before returning across the admin API."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from statistics import mean, median
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Engine

from ..db import metadata_transaction
from ..db.schema import (
    AGENT_EVENT_TYPES,
    COMING_SOON_SPECIALTIES,
    ERROR_CODES,
    events,
    interviews,
    surveys,
)
from .models import Cell, ContentStatus, Dashboard, Filters, Plan, Table

# UUIDs are used only inside the query process for distinct counts and pairing.
# Never select email hashes, selected question IDs, or any faculty/student text.
_INTERVIEW_COLUMNS = (
    "id",
    "user_id",
    "reserved_at",
    "started_at",
    "ended_at",
    "status",
    "counted",
    "specialty_id",
    "styles",
    "duration_sec",
    "avatar_mode",
    "agent_minutes",
    "usage",
    "live_provider",
    "live_model",
    "report_provider",
    "report_model",
    "timings",
    "est_cost_usd",
    "instruction_version",
    "instruction_version_agent",
    "pdf_downloaded",
    "report_delivered",
    "error_code",
)


def bounds(filters: Filters) -> tuple[datetime, datetime]:
    return (
        datetime.combine(filters.start, time.min, UTC),
        datetime.combine(filters.end + timedelta(days=1), time.min, UTC),
    )


def _event_error_code(row: Mapping[str, Any]) -> str | None:
    kind = row["type"]
    if kind == "error":
        code = row["props"].get("code")
        return code if isinstance(code, str) and code in ERROR_CODES else None
    return kind if isinstance(kind, str) and kind in AGENT_EVENT_TYPES else None


@dataclass(frozen=True)
class Snapshot:
    interviews: Sequence[Mapping[str, Any]]
    events: Sequence[Mapping[str, Any]]
    surveys: Sequence[Mapping[str, Any]]
    pre_surveys: Sequence[Mapping[str, Any]]
    ever_started: frozenset[object]
    plan_minutes: float = 0
    plan_measured: int = 0
    plan_unknown: int = 0
    error_interviews: Sequence[Mapping[str, Any]] = ()
    represented_errors: frozenset[tuple[object, str]] = frozenset()


class AdminStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def load(self, filters: Filters, plan: Plan | None) -> Snapshot:
        start, end = bounds(filters)
        cohort = sa.and_(interviews.c.reserved_at >= start, interviews.c.reserved_at < end)
        specialty = filters.specialty
        if specialty is not None:
            cohort = sa.and_(cohort, interviews.c.specialty_id == specialty)
        # Every panel sees one bounded, read-only, repeatable snapshot. No lazy
        # query or private identifier escapes this adapter.
        engine = self.engine.execution_options(isolation_level="REPEATABLE READ")
        with metadata_transaction(engine) as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
            interview_rows = list(
                connection.execute(
                    sa.select(*(interviews.c[name] for name in _INTERVIEW_COLUMNS)).where(cohort)
                ).mappings()
            )
            event_scope = sa.and_(events.c.ts >= start, events.c.ts < end)
            survey_scope = sa.and_(surveys.c.created_at >= start, surveys.c.created_at < end)
            error_scope = sa.and_(
                interviews.c.error_code.is_not(None),
                interviews.c.ended_at >= start,
                interviews.c.ended_at < end,
            )
            if specialty is not None:
                matching = sa.select(interviews.c.id).where(interviews.c.specialty_id == specialty)
                event_scope = sa.and_(event_scope, events.c.interview_id.in_(matching))
                survey_scope = sa.and_(survey_scope, surveys.c.interview_id.in_(matching))
                error_scope = sa.and_(error_scope, interviews.c.specialty_id == specialty)
            error_rows = list(
                connection.execute(
                    sa.select(
                        interviews.c.id,
                        interviews.c.error_code,
                        interviews.c.ended_at,
                    ).where(error_scope)
                ).mappings()
            )
            # Match across all event dates, not only the selected period. A
            # delayed event must not duplicate a lifecycle fallback in another
            # period. The candidate interview IDs remain bounded by end date.
            represented_rows = connection.execute(
                sa.select(
                    events.c.interview_id,
                    events.c.type,
                    events.c.props,
                ).where(
                    events.c.interview_id.in_({row["id"] for row in error_rows}),
                    events.c.type.in_(("error", *AGENT_EVENT_TYPES)),
                )
            ).mappings()
            represented = frozenset(
                (row["interview_id"], code)
                for row in represented_rows
                if (code := _event_error_code(dict(row))) is not None
                and row["props"].get("count", 1) > 0
            )
            event_rows = list(
                connection.execute(
                    sa.select(
                        events.c.visitor_id,
                        events.c.user_id,
                        events.c.interview_id,
                        events.c.type,
                        events.c.ts,
                        events.c.props,
                    ).where(event_scope)
                ).mappings()
            )
            survey_rows = list(
                connection.execute(sa.select(surveys).where(survey_scope)).mappings()
            )
            post_ids = {
                row["interview_id"] for row in survey_rows if row["context"] == "post_report"
            }
            pre_rows = list(
                connection.execute(
                    sa.select(surveys).where(
                        surveys.c.context == "pre_interview",
                        surveys.c.interview_id.in_(post_ids),
                        surveys.c.created_at < end,
                    )
                ).mappings()
            )
            signed = {row["user_id"] for row in event_rows if row["type"] == "sign_in_success"}
            ever_started = frozenset(
                connection.execute(
                    sa.select(interviews.c.user_id).where(
                        interviews.c.user_id.in_(signed),
                        interviews.c.started_at < end,
                    )
                ).scalars()
            )
            minutes, measured, unknown = 0.0, 0, 0
            if plan is not None:
                # Project-wide allowance coverage is independent of dashboard
                # filters and includes failed/uncounted interviews that used compute.
                period = sa.and_(
                    interviews.c.reserved_at >= datetime.combine(plan.period_start, time.min, UTC),
                    interviews.c.reserved_at < datetime.combine(plan.period_end, time.min, UTC),
                )
                summary = connection.execute(
                    sa.select(
                        sa.func.coalesce(
                            sa.func.sum(
                                sa.case(
                                    (interviews.c.usage.is_not(None), interviews.c.agent_minutes),
                                    else_=0,
                                )
                            ),
                            0,
                        ),
                        sa.func.count().filter(interviews.c.usage.is_not(None)),
                        sa.func.count().filter(interviews.c.usage.is_(None)),
                    ).where(period)
                ).one()
                minutes, measured, unknown = float(summary[0]), summary[1], summary[2]
            return Snapshot(
                [dict(row) for row in interview_rows],
                [dict(row) for row in event_rows],
                [dict(row) for row in survey_rows],
                [dict(row) for row in pre_rows],
                ever_started,
                minutes,
                measured,
                unknown,
                error_interviews=[dict(row) for row in error_rows],
                represented_errors=represented,
            )


def _table(
    identifier: str,
    title: str,
    columns: tuple[str, ...],
    rows: Iterable[tuple[Cell, ...]],
    note: str,
) -> Table:
    return Table(id=identifier, title=title, columns=columns, rows=tuple(rows), note=note)


def _average(values: Iterable[float | int | Decimal | None]) -> float | None:
    known = [float(value) for value in values if value is not None]
    return mean(known) if known else None


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _costs(rows: Sequence[Mapping[str, Any]]) -> tuple[Cell, ...]:
    known = [Decimal(str(row["est_cost_usd"])) for row in rows if row["est_cost_usd"] is not None]
    completed = sum(row["status"] == "completed" for row in rows)
    total = sum(known, Decimal(0))
    all_known = bool(rows) and len(known) == len(rows)
    return (
        len(rows),
        completed,
        len(known),
        len(rows) - len(known),
        float(total) if known else None,
        _average(known),
        float(total / len(rows)) if all_known else None,
        float(total / completed) if all_known and completed else None,
    )


def aggregate(
    data: Snapshot,
    filters: Filters,
    *,
    instruction_version: str,
    content_status: ContentStatus,
    plan: Plan | None,
) -> Dashboard:
    """All null values mean unavailable/not measured, never an inferred zero."""
    tables: list[Table] = []
    rows, observed, answers = data.interviews, data.events, data.surveys
    started = [row for row in rows if row["started_at"] is not None]
    completed = sum(row["status"] == "completed" for row in rows)
    terminal = [row for row in started if row["ended_at"] is not None]
    signed = {row["user_id"] for row in observed if row["type"] == "sign_in_success"}
    tables.append(
        _table(
            "funnel",
            "Pilot funnel",
            ("Stage", "Count", "Unit"),
            (
                (
                    "Visitors",
                    len({row["visitor_id"] for row in observed if row["type"] == "visit"})
                    if filters.specialty is None
                    else None,
                    "distinct visitors",
                ),
                ("Signed in", len(signed) if filters.specialty is None else None, "distinct users"),
                (
                    "Started setup",
                    len({row["visitor_id"] for row in observed if row["type"] == "setup_started"})
                    if filters.specialty is None
                    else None,
                    "distinct visitors",
                ),
                ("Started an interview", len(started), "interviews"),
                ("Completed", completed, "interviews"),
                ("Downloaded report", sum(row["pdf_downloaded"] for row in rows), "interviews"),
                (
                    "Signed in but never started",
                    len(signed - data.ever_started) if filters.specialty is None else None,
                    "distinct users as of period end",
                ),
            ),
            "Event milestones use their UTC event date; interview cohorts use reservation date. "
            "Never started excludes any prior observed start through period end. "
            "Pre-interview milestones have no specialty attribution and are "
            "unavailable with that filter. "
            "Stages have different units; these are not attributed conversion probabilities.",
        )
    )
    fallbacks = sum(row["avatar_mode"] == "audio_only_fallback" for row in started)
    busy = sum(row["type"] == "interviewers_busy" for row in observed)
    tables.append(
        _table(
            "usage",
            "Usage overview",
            ("Metric", "Value", "Denominator / samples"),
            (
                ("Reservations", len(rows), len(rows)),
                ("Started", len(started), len(rows)),
                ("Currently counted", sum(row["counted"] for row in rows), len(rows)),
                ("Completed", completed, len(started)),
                ("Ended early", sum(row["status"] == "ended_early" for row in rows), len(rows)),
                ("Failed", sum(row["status"] == "failed" for row in rows), len(rows)),
                ("Abandoned", sum(row["status"] == "abandoned" for row in rows), len(rows)),
                ("Completion rate", _rate(completed, len(started)), len(started)),
                (
                    "Average duration seconds",
                    _average(row["duration_sec"] for row in terminal),
                    len(terminal),
                ),
                ("All interviewers busy", busy if filters.specialty is None else None, None),
                ("Audio-only fallback rate", _rate(fallbacks, len(started)), len(started)),
                (
                    "Report undelivered interviews",
                    len(
                        {
                            row["interview_id"]
                            for row in observed
                            if row["type"] == "report_undelivered"
                        }
                    ),
                    None,
                ),
            ),
            "Lifecycle counts come from current interview state, including "
            "refunds and abandonment. "
            "Rates are fractions (0–1). Completion includes active starts in its denominator. "
            "Average duration uses terminal starts; undelivered uses distinct affected interviews. "
            "Busy is a count with no rate denominator; its specialty attribution is unavailable.",
        )
    )
    daily: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    specialties: Counter[str] = Counter()
    styles: Counter[str] = Counter()
    versions: Counter[tuple[str, str]] = Counter()
    models: dict[tuple[str, str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        daily[row["reserved_at"].astimezone(UTC).date().isoformat()].append(row)
        specialties[row["specialty_id"] or "unknown"] += 1
        styles.update(row["styles"] or ("unknown",))
        versions[
            (row["instruction_version"] or "unknown", row["instruction_version_agent"] or "unknown")
        ] += 1
        models[
            (
                row["live_provider"] or "unknown",
                row["live_model"] or "unknown",
                row["report_provider"] or "unknown",
                row["report_model"] or "unknown",
            )
        ].append(row)
    tables.append(
        _table(
            "daily",
            "Usage over time",
            ("UTC date", "Reservations", "Started", "Completed"),
            (
                (
                    day,
                    len(group),
                    sum(row["started_at"] is not None for row in group),
                    sum(row["status"] == "completed" for row in group),
                )
                for day, group in sorted(daily.items())
            ),
            "Only observed dates are listed. Missing dates have no reservations, "
            "not missing measurements.",
        )
    )
    for identifier, title, counts in (
        ("specialties", "Specialty demand", specialties),
        ("styles", "Style demand", styles),
    ):
        tables.append(
            _table(
                identifier,
                title,
                ("Choice", "Reservations", "All reservations"),
                ((key, count, len(rows)) for key, count in sorted(counts.items())),
                "Multi-style interviews appear in each selected style; style counts "
                "can overlap. Unknown is explicit.",
            )
        )
    tables.append(
        _table(
            "coming_soon",
            "Coming-soon specialty demand",
            ("Specialty", "Distinct tap milestones"),
            tuple(
                (
                    specialty,
                    sum(
                        row["type"] == "coming_soon_specialty_tapped"
                        and (row["props"] or {}).get("specialty")
                        == (None if specialty == "unattributed" else specialty)
                        for row in observed
                    )
                    if filters.specialty is None
                    else None,
                )
                for specialty in (*COMING_SOON_SPECIALTIES, "unattributed")
            ),
            "Each tap records which coming-soon specialty was chosen, from a fixed "
            "list (#114); taps recorded before that have no specialty and are "
            "unattributed. No specialty is inferred from a later interview. These are "
            "deduplicated milestones (once per visitor and specialty), not all taps.",
        )
    )
    survey_groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in answers:
        survey_groups[row["context"]].append(row)
    rating_rows: list[tuple[Cell, ...]] = []
    for context in ("pre_interview", "post_report", "coming_soon"):
        group = survey_groups[context]
        for field in ("usefulness", "realism", "confidence_before", "confidence_after"):
            if context == "coming_soon" and filters.specialty is not None:
                rating_rows.append((context, field, None, None, None))
                continue
            values = [row[field] for row in group if row[field] is not None]
            rating_rows.append((context, field, _average(values), len(values), len(group)))
    tables.append(
        _table(
            "surveys",
            "Survey ratings",
            ("Context", "Rating", "Mean", "Answered", "Submissions"),
            rating_rows,
            "Submission-date cohort. Omitted ratings remain missing; each mean "
            "uses only its answered sample. "
            "Coming-soon survey attribution is unavailable under a specialty filter. "
            "Survey collection (#36) is not implemented by this dashboard.",
        )
    )
    pre: dict[object, list[Mapping[str, Any]]] = defaultdict(list)
    post: dict[object, list[Mapping[str, Any]]] = defaultdict(list)
    for row in data.pre_surveys:
        pre[row["interview_id"]].append(row)
    for row in answers:
        if row["context"] == "post_report" and row["interview_id"] is not None:
            post[row["interview_id"]].append(row)
    pairs: list[tuple[float, float]] = []
    for interview_identifier, group in post.items():
        before = pre[interview_identifier]
        if len(group) == len(before) == 1:
            first, last = before[0], group[0]
            if (
                first["user_id"] == last["user_id"]
                and first["created_at"] <= last["created_at"]
                and first["confidence_before"] is not None
                and last["confidence_after"] is not None
            ):
                pairs.append((first["confidence_before"], last["confidence_after"]))
    tables.append(
        _table(
            "confidence",
            "Paired confidence",
            (
                "Pairs",
                "Before mean",
                "After mean",
                "Mean change",
                "Post interviews without an unambiguous pair",
            ),
            (
                (
                    len(pairs),
                    _average(pair[0] for pair in pairs),
                    _average(pair[1] for pair in pairs),
                    _average(pair[1] - pair[0] for pair in pairs),
                    len(post) - len(pairs),
                ),
            ),
            "Same user and interview, exactly one pre-interview and one "
            "post-report submission, in time order. "
            "Post-report submissions are in the filter period; their prior "
            "pre-survey may precede it. "
            "Duplicates, missing links and omitted values are excluded, never guessed.",
        )
    )
    pay_rows: list[tuple[Cell, ...]] = []
    band_rows: list[tuple[Cell, ...]] = []
    for context, group in sorted(survey_groups.items()):
        unavailable = context == "coming_soon" and filters.specialty is not None
        pay = Counter(row["would_pay"] or "unanswered" for row in group)
        denominator = len(group) - pay["unanswered"]
        for choice in ("yes", "maybe", "no", "unanswered"):
            if unavailable:
                pay_rows.append((context, choice, None, None, None))
                continue
            pay_rows.append(
                (
                    context,
                    choice,
                    pay[choice],
                    denominator,
                    _rate(pay[choice], denominator) if choice != "unanswered" else None,
                )
            )
        bands = Counter(row["price_band"] or "unanswered" for row in group)
        for choice in ("5", "10", "15", "20_plus", "wont_pay", "unanswered"):
            band_rows.append(
                (
                    context,
                    choice,
                    None if unavailable else bands[choice],
                    None if unavailable else len(group),
                )
            )
    tables.append(
        _table(
            "willingness",
            "Willingness to pay",
            ("Context", "Answer", "Count", "Answered denominator", "Share"),
            pay_rows,
            "Yes and maybe are reported separately; willingness (yes) uses only "
            "non-omitted answers. Coming-soon values are unavailable under a specialty filter.",
        )
    )
    tables.append(
        _table(
            "price_bands",
            "Price bands",
            ("Context", "USD band", "Count", "Submissions"),
            band_rows,
            "Optional choices, separated by context. No payment or market-price inference. "
            "Coming-soon values are unavailable under a specialty filter.",
        )
    )
    cost_columns = (
        "Interviews",
        "Completed",
        "Known costs",
        "Unknown costs",
        "Known USD subtotal",
        "Mean known USD",
        "USD per interview",
        "USD per completed interview",
    )
    tables.append(
        _table(
            "costs",
            "Estimated cost",
            cost_columns,
            (_costs(rows),),
            "Stored USD estimates use the approved configured price table. "
            "Whole-cohort unit costs remain "
            "unknown if any cost is missing. Per completed interview divides all "
            "cohort cost by completions. "
            "Historical price-table versions are not archived by ingestion; "
            "these are not vendor invoices.",
        )
    )
    model_rows: list[tuple[Cell, ...]] = []
    for key, group in sorted(models.items()):
        group_ids = {row["id"] for row in group}
        unique_post = [
            value[0]
            for identifier, value in post.items()
            if identifier in group_ids and len(value) == 1
        ]
        timings = [
            float(row["timings"]["medianEndToFirstAudioSeconds"])
            for row in group
            if row["timings"] and row["timings"]["medianEndToFirstAudioSeconds"] is not None
        ]
        starts = sum(row["started_at"] is not None for row in group)
        model_rows.append(
            (
                *key,
                *_costs(group),
                starts,
                _rate(sum(row["status"] == "completed" for row in group), starts),
                _average(row["usefulness"] for row in unique_post),
                sum(row["usefulness"] is not None for row in unique_post),
                _average(row["realism"] for row in unique_post),
                sum(row["realism"] is not None for row in unique_post),
                median(timings) if timings else None,
                len(timings),
            )
        )
    tables.append(
        _table(
            "models",
            "Model comparison",
            (
                "Live provider",
                "Live model",
                "Report provider",
                "Report model",
                *cost_columns,
                "Started denominator",
                "Completion rate",
                "Usefulness mean",
                "Usefulness sample",
                "Realism mean",
                "Realism sample",
                "Median interview-median latency seconds",
                "Latency sample",
            ),
            model_rows,
            "Grouped by live/report model pair. Latency is the median of "
            "measured interview medians; "
            "pooled turn latency cannot be reconstructed from stored summaries. "
            "Survey samples require one "
            "unambiguous post-report submission in the filter period for an "
            "interview in the reservation cohort.",
        )
    )
    errors: Counter[tuple[str, str]] = Counter()
    recorded = set(data.represented_errors)
    for row in observed:
        code = _event_error_code(row)
        if code is not None and row["props"].get("count", 1) > 0:
            errors[(row["ts"].astimezone(UTC).date().isoformat(), code)] += row["props"].get(
                "count", 1
            )
            recorded.add((row["interview_id"], code))
    start, end = bounds(filters)
    for row in data.error_interviews:
        code = row["error_code"]
        timestamp = row["ended_at"]
        if code and start <= timestamp < end and (row["id"], code) not in recorded:
            errors[(timestamp.astimezone(UTC).date().isoformat(), code)] += 1
    for row in rows:
        if row["avatar_mode"] == "audio_only_fallback":
            errors[
                (row["reserved_at"].astimezone(UTC).date().isoformat(), "audio_only_fallback")
            ] += 1
    error_values: list[tuple[Cell, ...]] = [
        (day, code, count) for (day, code), count in sorted(errors.items())
    ]
    if filters.specialty is not None:
        error_values.append((None, "unattributed", None))
    tables.append(
        _table(
            "errors",
            "Errors and fallbacks",
            ("UTC date", "Code", "Occurrences"),
            error_values,
            "Events use event dates. Lifecycle errors use end dates, independently of reservation "
            "dates, only when no matching event exists in any period. Fallbacks use reservation "
            "dates. Cumulative event counters count once. With a specialty filter, unlinked error "
            "coverage is unavailable and is shown separately from interview-linked counts.",
        )
    )
    tables.append(
        _table(
            "versions",
            "Instruction versions",
            ("API version", "Agent version", "Interviews"),
            ((*key, count) for key, count in sorted(versions.items())),
            "Version identifiers only. Unknown agent versions are not assumed to "
            "match. Faculty content is never returned.",
        )
    )
    if plan is None:
        plan_row: tuple[Cell, ...] = (None, None, None, None, None, None, None, None, None)
    else:
        included = float(plan.included_agent_minutes)
        plan_row = (
            plan.period_start.isoformat(),
            plan.period_end.isoformat(),
            plan.verified_on.isoformat(),
            included,
            data.plan_minutes,
            data.plan_measured,
            data.plan_unknown,
            data.plan_minutes / included if not data.plan_unknown else None,
            "80% warning"
            if data.plan_minutes >= included * 0.8
            else "Below 80% of observed minutes",
        )
    tables.append(
        _table(
            "plan",
            "LiveKit plan allowance",
            (
                "Period start UTC",
                "Period end exclusive UTC",
                "Owner verified on",
                "Included minutes",
                "Observed agent minutes",
                "Measured interviews",
                "Unmeasured interviews",
                "Observed fraction",
                "Warning",
            ),
            (plan_row,),
            "Project-wide configured period, independent of date/specialty filters. "
            "Requires owner-verified account allowance; no vendor plan is "
            "assumed. Minutes are attributed "
            "by reservation date and are a lower bound; cross-period usage and "
            "external project use cannot "
            "be reconstructed. Unknown coverage suppresses the fraction, never a "
            "known lower-bound warning.",
        )
    )
    return Dashboard(
        filters=filters,
        instruction_version=instruction_version,
        content_status=content_status,
        tables=tuple(tables),
    )
