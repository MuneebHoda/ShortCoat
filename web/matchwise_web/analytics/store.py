"""Transactional, content-free analytics with cumulative retry-safe accounting."""

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid5

import sqlalchemy as sa
from matchwise_core.interview_contracts import (
    EventRequest,
    TimingSummary,
    TokenUsage,
    UsageRequest,
    WireModel,
)
from sqlalchemy import Connection, Engine, RowMapping
from sqlalchemy.dialects.postgresql import insert

from ..db import metadata_transaction
from ..db.errors import fail
from ..db.inputs import EventMetadata, InterviewMetadata, TimingMetadata, UsageMetadata
from ..db.schema import COMING_SOON_SPECIALTIES, events, interviews

PUBLIC_EVENTS = frozenset(
    {
        "visit",
        "setup_started",
        "coming_soon_specialty_tapped",
        "report_viewed",
        "pdf_downloaded",
        "coming_soon_viewed",
    }
)
_INTERVIEW_EVENTS = frozenset({"report_viewed", "pdf_downloaded"})
_SERVER_EVENTS = frozenset({"sign_in_attempt", "sign_in_success", "interviewers_busy"})
_SETUP_FIELDS = frozenset(
    {
        "visitor_id",
        "specialty_id",
        "styles",
        "target_minutes",
        "applicant_type",
        "program_type",
        "program_tailored",
        "cv_provided",
        "personal_statement_provided",
        "camera_enabled",
        "live_provider",
        "live_model",
        "plan_model",
        "report_provider",
        "report_model",
        "drawn_item_ids",
        "asked_item_ids",
        "optional_item_id",
        "cv_question_count",
        "red_flag_asked",
    }
)
CostCalculator = Callable[[UsageRequest, Mapping[str, object]], Decimal | None]


def _uuid(value: UUID) -> UUID:
    if not isinstance(value, UUID):
        fail("invalid_metadata")
    return value


def _wire[Model: WireModel](value: Model, model: type[Model]) -> Model:
    failed = False
    try:
        # Validate Python values before JSON can turn an invalid bool count into 1.
        value = model.model_validate(value.model_dump(warnings="error"))
        result = model.from_json(
            value.model_dump_json(by_alias=True, warnings="error"), max_bytes=16384
        )
    except Exception:
        failed = True
    if failed:
        fail("invalid_metadata")
    return result


def _event(
    identifier: UUID,
    visitor: UUID,
    owner: UUID | None,
    kind: str,
    interview: UUID | None = None,
    props: dict[str, str | int] | None = None,
    timestamp: datetime | None = None,
) -> EventMetadata:
    return EventMetadata.parse(
        {
            "id": identifier,
            "visitor_id": visitor,
            "user_id": owner,
            "interview_id": interview,
            "type": kind,
            "props": props or {},
            **({"ts": timestamp} if timestamp is not None else {}),
        }
    )


def _insert_event(connection: Connection, value: EventMetadata) -> None:
    connection.execute(
        insert(events)
        .values(**value.model_dump(mode="python"))
        .on_conflict_do_nothing(index_elements=[events.c.id])
    )


def _row(connection: Connection, interview_id: UUID) -> RowMapping:
    value = (
        connection.execute(
            sa.select(interviews).where(interviews.c.id == _uuid(interview_id)).with_for_update()
        )
        .mappings()
        .one_or_none()
    )
    if value is None:
        fail("invalid_metadata")
    return value


def _binding(row: RowMapping, job_id: str) -> None:
    if not row["job_id"] or row["job_id"] != job_id:
        fail("invalid_metadata")


def _visitor(row: RowMapping) -> UUID:
    return row["visitor_id"] or uuid5(_uuid(row["id"]), "analytics-unlinked-visitor-v1")


def _lifecycle(connection: Connection, row: RowMapping) -> None:
    """Record observed milestones; current allowance truth remains in interviews.

    A later technical refund can clear ``counted``. Its earlier counted milestone
    is retained as history, so allowance/current-count reports must query the
    authoritative interview columns instead of counting these event rows.
    """
    types: list[tuple[str, datetime | None]] = []
    if row["started_at"] is not None:
        types.append(("interview_started", row["started_at"]))
    if row["counted"]:
        types.append(("interview_counted", row["counted_at"]))
    terminal = {
        "completed": "interview_completed",
        "ended_early": "interview_ended_early",
        "failed": "interview_failed",
        "abandoned": "interview_failed",
    }
    if row["status"] in terminal:
        types.append((terminal[row["status"]], row["ended_at"]))
    if row["report_delivered"]:
        types.append(("report_delivered", None))
    for kind, timestamp in types:
        _insert_event(
            connection,
            _event(
                uuid5(row["id"], f"analytics-lifecycle-v1:{kind}"),
                _visitor(row),
                row["user_id"],
                kind,
                row["id"],
                timestamp=timestamp,
            ),
        )


class AnalyticsStore:
    """The caller owns the engine; neither construction nor import opens a connection."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def _transaction(self) -> Iterator[Connection]:
        with metadata_transaction(self._engine) as connection:
            # Reuse the existing auth/allowance database bound, including row-lock
            # waits. A retry must not leave an unbounded analytics statement alive.
            connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
            yield connection

    @staticmethod
    def _link(connection: Connection, visitor_id: UUID, user_id: UUID) -> None:
        # Only previously anonymous records are linked. A shared browser cannot
        # reassign another user's records, and no raw email/session data is stored.
        connection.execute(
            sa.update(events)
            .where(events.c.visitor_id == visitor_id, events.c.user_id.is_(None))
            .values(user_id=user_id)
        )
        _insert_event(
            connection,
            _event(
                uuid5(visitor_id, f"analytics-sign-in-v1:{user_id}"),
                visitor_id,
                user_id,
                "sign_in_success",
            ),
        )

    def public_event(
        self,
        visitor_id: UUID,
        user_id: UUID | None,
        event_id: UUID,
        event_type: str,
        interview_id: UUID | None = None,
        specialty: str | None = None,
    ) -> None:
        _uuid(event_id)
        _uuid(visitor_id)
        if specialty is not None and (
            event_type != "coming_soon_specialty_tapped" or specialty not in COMING_SOON_SPECIALTIES
        ):
            fail("invalid_metadata")
        # A specialty tap counts once per visitor and specialty (#114).
        scope = f":{specialty}" if specialty is not None else ""
        if event_type not in PUBLIC_EVENTS or (
            (event_type in _INTERVIEW_EVENTS) != (interview_id is not None)
        ):
            fail("invalid_metadata")
        if user_id is not None:
            _uuid(user_id)
        if interview_id is not None:
            _uuid(interview_id)
        # Funnel milestones count once per visitor/type/interview even if a
        # client retries with another request UUID. UUIDs never carry content.
        value = _event(
            uuid5(
                visitor_id,
                f"analytics-public-v1:{user_id or ''}:{event_type}:{interview_id or ''}{scope}",
            ),
            visitor_id,
            user_id,
            event_type,
            interview_id,
            {"specialty": specialty} if specialty is not None else None,
        )
        with self._transaction() as connection:
            if interview_id is not None:
                row = _row(connection, interview_id)
                if user_id is None or row["user_id"] != user_id:
                    fail("invalid_metadata")
            if user_id is not None:
                self._link(connection, visitor_id, user_id)
            anonymous_id = uuid5(
                visitor_id, f"analytics-public-v1::{event_type}:{interview_id or ''}{scope}"
            )
            linked_anonymous = (
                connection.execute(
                    sa.select(events.c.id).where(
                        events.c.id == anonymous_id, events.c.user_id == user_id
                    )
                ).scalar_one_or_none()
                if user_id is not None
                else None
            )
            # The browser deliberately repeats visit after sign-in to attach the
            # verified principal. Its already-linked anonymous milestone is the
            # same funnel observation, not a second visit. Another user's linked
            # observation never suppresses this user's separate milestone.
            if linked_anonymous is None:
                _insert_event(connection, value)
            if event_type == "pdf_downloaded":
                connection.execute(
                    sa.update(interviews)
                    .where(interviews.c.id == interview_id)
                    .values(pdf_downloaded=True)
                )

    def server_event(self, visitor_id: UUID, user_id: UUID | None, event_type: str) -> None:
        _uuid(visitor_id)
        if event_type not in _SERVER_EVENTS or (
            event_type == "sign_in_success" and user_id is None
        ):
            fail("invalid_metadata")
        value = _event(
            uuid5(visitor_id, f"analytics-server-v1:{event_type}:{user_id or ''}"),
            visitor_id,
            user_id,
            event_type,
        )
        with self._transaction() as connection:
            if user_id is not None:
                self._link(connection, visitor_id, user_id)
            if event_type != "sign_in_success":
                _insert_event(connection, value)

    def internal_event(self, value: EventRequest) -> None:
        # Round-trip revalidation rejects model_construct/model_copy bypasses.
        request = _wire(value, EventRequest)
        with self._transaction() as connection:
            row = _row(connection, request.interview_id)
            _binding(row, request.job_id)
            record = _event(
                uuid5(row["id"], f"analytics-agent-v1:{request.job_id}:{request.code}"),
                _visitor(row),
                row["user_id"],
                request.code,
                row["id"],
                {"count": request.count},
            )
            statement = insert(events).values(**record.model_dump(mode="python"))
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[events.c.id],
                    set_={
                        "props": sa.func.jsonb_build_object(
                            "count",
                            sa.func.greatest(events.c.props["count"].as_integer(), request.count),
                        )
                    },
                )
            )

    def usage(
        self,
        interview_id: UUID,
        value: UsageRequest,
        cost: CostCalculator | None = None,
    ) -> UsageRequest:
        request = _wire(value, UsageRequest)
        with self._transaction() as connection:
            row = _row(connection, interview_id)
            _binding(row, request.job_id)
            old = UsageMetadata.parse(row["usage"]) if row["usage"] is not None else None
            totals: dict[str, TokenUsage | None] = {}
            for purpose in ("live", "setup", "report"):
                incoming = getattr(request, f"{purpose}_tokens")
                stored = getattr(old, purpose) if old is not None else None
                previous = TokenUsage.model_validate(stored.model_dump()) if stored else None
                if previous is None or incoming is None:
                    totals[purpose] = previous or incoming
                    continue
                totals[purpose] = TokenUsage(
                    **{
                        key: max(previous.model_dump()[key], incoming.model_dump()[key])
                        for key in TokenUsage.model_fields
                    }
                )
            timing = request.timings
            if row["timings"] is not None:
                previous_timing = TimingMetadata.parse(row["timings"])
                if timing is None or previous_timing.turns >= timing.turns:
                    timing = TimingSummary.model_validate(previous_timing.model_dump())
            asked = tuple(dict.fromkeys((*row["asked_item_ids"], *request.asked_item_ids)))
            if not set(asked) <= set(row["drawn_item_ids"]):
                fail("invalid_metadata")
            model_identity = {
                "live_provider": row["live_provider"],
                "live_model": row["live_model"],
            }
            for key in model_identity:
                supplied = getattr(request, key)
                if supplied is not None:
                    if row[key] is not None and row[key] != supplied:
                        fail("invalid_metadata")
                    model_identity[key] = supplied
            merged = UsageRequest(
                schema_version=1,
                job_id=request.job_id,
                live_tokens=totals["live"],
                setup_tokens=totals["setup"],
                report_tokens=totals["report"],
                stt_seconds=max(row["stt_seconds"], request.stt_seconds),
                tts_seconds=max(row["tts_seconds"], request.tts_seconds),
                agent_minutes=max(row["agent_minutes"], request.agent_minutes),
                report_delivered=row["report_delivered"] or request.report_delivered,
                timings=timing,
                asked_item_ids=asked,
                cv_question_count=max(row["cv_question_count"], request.cv_question_count),
                red_flag_asked=row["red_flag_asked"] or request.red_flag_asked,
                live_provider=model_identity["live_provider"],
                live_model=model_identity["live_model"],
            )
            estimate = cost(merged, dict(row) | model_identity) if cost is not None else None
            if estimate is not None and (
                not isinstance(estimate, Decimal)
                or not estimate.is_finite()
                or estimate < 0
                or estimate >= Decimal("10000000000")
            ):
                fail("invalid_metadata")
            values: dict[str, object] = {
                "usage": {
                    purpose: counts.model_dump(by_alias=True) if counts is not None else None
                    for purpose, counts in totals.items()
                },
                "stt_seconds": merged.stt_seconds,
                "tts_seconds": merged.tts_seconds,
                "agent_minutes": merged.agent_minutes,
                "report_delivered": merged.report_delivered,
                "timings": timing.model_dump(by_alias=True) if timing is not None else None,
                "turns": max(row["turns"], timing.turns if timing is not None else 0),
                "est_cost_usd": estimate,
                "asked_item_ids": merged.asked_item_ids,
                "cv_question_count": merged.cv_question_count,
                "red_flag_asked": merged.red_flag_asked,
                **model_identity,
            }
            connection.execute(
                sa.update(interviews).where(interviews.c.id == interview_id).values(**values)
            )
            _lifecycle(connection, _row(connection, interview_id))
            return merged

    def sync_lifecycle(self, interview_id: UUID) -> None:
        with self._transaction() as connection:
            _lifecycle(connection, _row(connection, interview_id))

    def setup(self, interview_id: UUID, fields: Mapping[str, object]) -> None:
        _uuid(interview_id)
        if not fields or not set(fields) <= _SETUP_FIELDS:
            fail("invalid_metadata")
        with self._transaction() as connection:
            row = _row(connection, interview_id)
            record = InterviewMetadata.parse(
                {"id": interview_id, "user_id": row["user_id"], **fields}
            )
            validated = record.model_dump(mode="python", include=set(fields))
            # Visitor attribution cannot be reassigned after the initial setup.
            for key, value in validated.items():
                if key == "visitor_id" and row[key] is not None and row[key] != value:
                    fail("invalid_metadata")
            connection.execute(
                sa.update(interviews).where(interviews.c.id == interview_id).values(**validated)
            )

    def instruction(self, interview_id: UUID, job_id: str, version: str) -> None:
        with self._transaction() as connection:
            row = _row(connection, interview_id)
            if row["job_id"]:
                _binding(row, job_id)
            elif not row["dispatch_id"]:
                fail("invalid_metadata")
            # On the first handoff, InterviewService verifies the real dispatch
            # before calling this observer. A mismatch precedes durable job binding;
            # recording it must not claim or change the job authorization itself.
            record = InterviewMetadata.parse(
                {
                    "id": interview_id,
                    "user_id": row["user_id"],
                    "job_id": job_id,
                    "instruction_version_agent": version,
                }
            )
            connection.execute(
                sa.update(interviews)
                .where(interviews.c.id == interview_id)
                .values(instruction_version_agent=record.instruction_version_agent)
            )
            if row["instruction_version"] != version:
                _insert_event(
                    connection,
                    _event(
                        uuid5(interview_id, "analytics-instruction-mismatch-v1"),
                        _visitor(row),
                        row["user_id"],
                        "error",
                        interview_id,
                        {"code": "incompatible", "count": 1},
                    ),
                )
