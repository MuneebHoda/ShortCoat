"""Serialized PostgreSQL allowance decisions; no interview content is accepted."""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

from matchwise_core.interview_contracts import EndRequest, ProgressRequest
from sqlalchemy import Connection, Engine, RowMapping, func, select, text, update

from ..db.inputs import InterviewMetadata
from ..db.schema import admission_changes, admission_state, grants, interviews, users
from ..interview.ports import InterviewError, InterviewRecord
from .contracts import AdmissionStatus, AllowanceReason, AllowanceStatus
from .errors import fail_allowance

_ACTIVE = ("pending", "started")
_WINDOW = timedelta(days=30)
_ABANDON = timedelta(seconds=180)
_LOCK = (1936224116, 1634495607)
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _uuid(value: object) -> UUID:
    failed = False
    try:
        result = value if isinstance(value, UUID) else UUID(str(value))
    except Exception:
        failed = True
    if failed:
        fail_allowance("invalid_message")
    return result


def _identifier(value: object) -> str:
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        fail_allowance("invalid_message")
    return value


class AllowanceStore:
    def __init__(
        self,
        engine: Engine,
        clock: Callable[[], datetime] = _utc_now,
        capacity: int = 5,
    ) -> None:
        if type(capacity) is not int or not 1 <= capacity <= 5:
            fail_allowance("unavailable")
        self._engine, self._clock, self._capacity = engine, clock, capacity

    def _now(self) -> datetime:
        failed = False
        try:
            value = self._clock()
            if not isinstance(value, datetime) or value.utcoffset() is None:
                raise ValueError
        except Exception:
            failed = True
        if failed:
            fail_allowance("unavailable")
        return value.astimezone(UTC)

    @contextmanager
    def _transaction(self, *, sweep: bool = True) -> Iterator[tuple[Connection, datetime]]:
        code = "unavailable"
        try:
            with self._engine.connect().execution_options(
                isolation_level="READ COMMITTED"
            ) as connection:
                with connection.begin():
                    connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
                    connection.execute(
                        text("SELECT pg_advisory_xact_lock(:namespace, :resource)"),
                        {"namespace": _LOCK[0], "resource": _LOCK[1]},
                    )
                    now = self._now()
                    if sweep:
                        self._reap(connection, now)
                    yield connection, now
            return
        except InterviewError as error:
            code = error.code
        except Exception:
            pass
        fail_allowance(code)

    @staticmethod
    def _owner(connection: Connection, owner: UUID) -> None:
        if (
            connection.execute(
                select(users.c.id).where(users.c.id == owner).with_for_update()
            ).scalar_one_or_none()
            is None
        ):
            fail_allowance("unauthorized")

    @staticmethod
    def _row(connection: Connection, interview_id: UUID) -> RowMapping:
        row = (
            connection.execute(
                select(interviews).where(interviews.c.id == interview_id).with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            fail_allowance("unauthorized")
        return row

    @staticmethod
    def _record(row: RowMapping) -> InterviewRecord:
        if not isinstance(row["instruction_version"], str):
            fail_allowance("unavailable")
        return InterviewRecord(
            row["id"],
            str(row["user_id"]),
            row["instruction_version"],
            row["dispatch_id"] or "",
            row["job_id"] or "",
            row["status"] not in _ACTIVE,
        )

    @staticmethod
    def _free(connection: Connection, owner: UUID, now: datetime) -> tuple[bool, datetime | None]:
        counted = connection.execute(
            select(func.max(interviews.c.counted_at)).where(
                interviews.c.user_id == owner,
                interviews.c.counted.is_(True),
                interviews.c.funded_by == "free",
            )
        ).scalar_one()
        deadline = counted.astimezone(UTC) + _WINDOW if counted is not None else None
        return (
            deadline is None or now >= deadline,
            deadline if deadline is not None and now < deadline else None,
        )

    @staticmethod
    def _grant(connection: Connection, owner: UUID) -> UUID | None:
        linked = select(interviews.c.id).where(interviews.c.grant_id == grants.c.id).exists()
        return connection.execute(
            select(grants.c.id)
            .where(grants.c.user_id == owner, grants.c.used_at.is_(None), ~linked)
            .order_by(grants.c.created_at, grants.c.id)
            .limit(1)
            .with_for_update()
        ).scalar_one_or_none()

    @staticmethod
    def _admission(connection: Connection) -> RowMapping:
        """The single pause row; read inside the serialized allowance transaction."""
        row = (
            connection.execute(select(admission_state).where(admission_state.c.id == 1))
            .mappings()
            .one_or_none()
        )
        if row is None:
            fail_allowance("unavailable")
        return row

    def _status(self, connection: Connection, owner: UUID, now: datetime) -> AllowanceStatus:
        free, deadline = self._free(connection, owner, now)
        paused = bool(self._admission(connection)["paused"])
        available_grant = self._grant(connection, owner) is not None
        active = (
            connection.execute(
                select(interviews.c.id)
                .where(interviews.c.user_id == owner, interviews.c.status.in_(_ACTIVE))
                .limit(1)
            ).scalar_one_or_none()
            is not None
        )
        count = connection.execute(
            select(func.count()).select_from(interviews).where(interviews.c.status.in_(_ACTIVE))
        ).scalar_one()
        reason: AllowanceReason | None = (
            "active_interview"
            if active
            else "admission_paused"
            if paused
            else "capacity_unavailable"
            if count >= self._capacity
            else "allowance_unavailable"
            if not free and not available_grant
            else None
        )
        return AllowanceStatus(
            can_start=reason is None,
            reason=reason,
            next_free_at=deadline,
            has_grant=available_grant,
        )

    def read(self, owner_id: str) -> AllowanceStatus:
        owner = _uuid(owner_id)
        with self._transaction() as (connection, now):
            self._owner(connection, owner)
            return self._status(connection, owner, now)

    def issue_grant(self, request_id: UUID, recipient_hash: str, actor_id: str) -> None:
        """Issue exactly one grant per action; the HTTP caller must require admin.

        The existing grant primary key is the durable idempotency key. No new
        accounting rule or raw email is introduced. Replays remain idempotent
        after the grant has been consumed, including across server restarts.
        """
        identifier, actor = _uuid(request_id), _uuid(actor_id)
        if (
            identifier.version != 4
            or type(recipient_hash) is not str
            or _HASH.fullmatch(recipient_hash) is None
        ):
            fail_allowance("invalid_message")
        with self._transaction() as (connection, now):
            recipient = connection.execute(
                select(users.c.id).where(users.c.email_hash == recipient_hash)
            ).scalar_one_or_none()
            actor_hash = connection.execute(
                select(users.c.email_hash).where(users.c.id == actor)
            ).scalar_one_or_none()
            if recipient is None or actor_hash is None:
                fail_allowance("invalid_message")
            previous = (
                connection.execute(
                    select(grants).where(grants.c.id == identifier).with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if previous is not None:
                if previous["user_id"] != recipient or previous["granted_by_hash"] != actor_hash:
                    fail_allowance("invalid_message")
                return
            connection.execute(
                grants.insert().values(
                    id=identifier, user_id=recipient, granted_by_hash=actor_hash, created_at=now
                )
            )

    def reserve(self, record: InterviewRecord) -> None:
        owner, identifier = _uuid(record.owner_id), _uuid(record.interview_id)
        failed = False
        try:
            InterviewMetadata.parse(
                {
                    "id": identifier,
                    "user_id": owner,
                    "instruction_version": record.instruction_version,
                }
            )
            if record.dispatch_id or record.job_id or record.terminal:
                raise ValueError
        except Exception:
            failed = True
        if failed:
            fail_allowance("invalid_message")
        with self._transaction() as (connection, now):
            self._owner(connection, owner)
            existing = (
                connection.execute(
                    select(interviews).where(interviews.c.id == identifier).with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if existing is not None:
                if (
                    existing["user_id"] != owner
                    or existing["instruction_version"] != record.instruction_version
                ):
                    fail_allowance("unauthorized")
                if existing["status"] in _ACTIVE:
                    return
                fail_allowance("capacity_unavailable")
            status = self._status(connection, owner, now)
            if not status.can_start:
                # A pause refuses new reservations only; it never touches existing ones.
                fail_allowance(
                    "admission_paused"
                    if status.reason == "admission_paused"
                    else "capacity_unavailable"
                )
            free, _ = self._free(connection, owner, now)
            held = None if free else self._grant(connection, owner)
            connection.execute(
                interviews.insert().values(
                    id=identifier,
                    user_id=owner,
                    reserved_at=now,
                    instruction_version=record.instruction_version,
                    livekit_room=record.room_name,
                    grant_id=held,
                )
            )

    def get(self, interview_id: UUID) -> InterviewRecord | None:
        identifier = _uuid(interview_id)
        with self._transaction() as (connection, _now):
            row = (
                connection.execute(select(interviews).where(interviews.c.id == identifier))
                .mappings()
                .one_or_none()
            )
            return self._record(row) if row is not None else None

    def previous_item_ids(self, owner_id: str) -> tuple[str, ...]:
        owner = _uuid(owner_id)
        with self._transaction() as (connection, _now):
            self._owner(connection, owner)
            value = connection.execute(
                select(interviews.c.drawn_item_ids)
                .where(
                    interviews.c.user_id == owner, func.cardinality(interviews.c.drawn_item_ids) > 0
                )
                .order_by(
                    func.coalesce(interviews.c.started_at, interviews.c.reserved_at).desc(),
                    interviews.c.id.desc(),
                )
                .limit(1)
            ).scalar_one_or_none()
            return tuple(value) if value is not None else ()

    def selected(self, interview_id: UUID, item_ids: tuple[str, ...]) -> None:
        identifier = _uuid(interview_id)
        terminal = False
        with self._transaction() as (connection, _now):
            row = self._row(connection, identifier)
            failed = False
            try:
                InterviewMetadata.parse(
                    {"id": identifier, "user_id": row["user_id"], "drawn_item_ids": item_ids}
                )
            except Exception:
                failed = True
            if failed:
                fail_allowance("invalid_message")
            if row["status"] not in _ACTIVE:
                terminal = True
            elif row["drawn_item_ids"] and tuple(row["drawn_item_ids"]) != item_ids:
                fail_allowance("invalid_message")
            else:
                connection.execute(
                    update(interviews)
                    .where(interviews.c.id == identifier)
                    .values(drawn_item_ids=item_ids)
                )
        if terminal:
            fail_allowance("context_unavailable")

    def dispatched(self, interview_id: UUID, dispatch_id: str) -> None:
        identifier, dispatch = _uuid(interview_id), _identifier(dispatch_id)
        terminal = False
        with self._transaction() as (connection, _now):
            row = self._row(connection, identifier)
            if row["dispatch_id"] is not None and row["dispatch_id"] != dispatch:
                fail_allowance("unauthorized")
            if row["status"] not in _ACTIVE:
                terminal = True
            else:
                connection.execute(
                    update(interviews)
                    .where(interviews.c.id == identifier)
                    .values(dispatch_id=dispatch)
                )
        if terminal:
            fail_allowance("context_unavailable")

    def bind_job(self, interview_id: UUID, job_id: str) -> None:
        identifier, job = _uuid(interview_id), _identifier(job_id)
        terminal = False
        with self._transaction() as (connection, _now):
            row = self._row(connection, identifier)
            if not row["dispatch_id"] or (row["job_id"] is not None and row["job_id"] != job):
                fail_allowance("unauthorized")
            if row["status"] not in _ACTIVE:
                terminal = True
            else:
                connection.execute(
                    update(interviews).where(interviews.c.id == identifier).values(job_id=job)
                )
        if terminal:
            fail_allowance("context_unavailable")

    @staticmethod
    def _wire[T: ProgressRequest | EndRequest](value: T, model: type[T]) -> T:
        failed = False
        try:
            if type(value) is not model:
                raise ValueError
            result = model.from_json(value.model_dump_json(by_alias=True, warnings="error"))
        except Exception:
            failed = True
        if failed:
            fail_allowance("invalid_message")
        return cast(T, result)

    @staticmethod
    def _bound(row: RowMapping, job: str, *, allow_unbound: bool = False) -> None:
        if not row["dispatch_id"] or (
            row["job_id"] != job and not (allow_unbound and row["job_id"] is None)
        ):
            fail_allowance("unauthorized")

    def _count(self, connection: Connection, row: RowMapping, now: datetime) -> dict[str, Any]:
        if row["counted"]:
            return {}
        free, _ = self._free(connection, row["user_id"], now)
        if free:
            return {"counted": True, "counted_at": now, "funded_by": "free", "grant_id": None}
        grant = row["grant_id"]
        if grant is None:
            grant = self._grant(connection, row["user_id"])
        if grant is None:
            fail_allowance("unavailable")
        owned = (
            connection.execute(select(grants).where(grants.c.id == grant).with_for_update())
            .mappings()
            .one_or_none()
        )
        if owned is None or owned["user_id"] != row["user_id"] or owned["used_at"] is not None:
            fail_allowance("unavailable")
        connection.execute(update(grants).where(grants.c.id == grant).values(used_at=now))
        return {"counted": True, "counted_at": now, "funded_by": "grant", "grant_id": grant}

    def progress(self, interview_id: UUID, value: ProgressRequest) -> None:
        identifier, request = _uuid(interview_id), self._wire(value, ProgressRequest)
        with self._transaction() as (connection, now):
            row = self._row(connection, identifier)
            self._bound(row, request.job_id)
            if request.instruction_version != row["instruction_version"]:
                fail_allowance("incompatible")
            if row["status"] not in _ACTIVE or (
                request.event == "started" and row["started_at"] is not None
            ):
                return
            elapsed = max(row["duration_sec"], request.elapsed_sec)
            values: dict[str, Any] = {
                "status": "started",
                "started_at": row["started_at"] or now,
                "last_progress_at": max(row["last_progress_at"] or now, now),
                "duration_sec": elapsed,
                "instruction_version_agent": request.instruction_version,
                "avatar_mode": request.avatar_mode,
            }
            if elapsed > 300:
                values.update(self._count(connection, row, now))
            connection.execute(
                update(interviews).where(interviews.c.id == identifier).values(**values)
            )

    @staticmethod
    def _finish(
        connection: Connection,
        row: RowMapping,
        now: datetime,
        status: str,
        reason: str,
        code: str | None,
        *,
        refund: bool,
    ) -> None:
        values: dict[str, Any] = {
            "status": status,
            "end_reason": reason,
            "error_code": code,
            "ended_at": max(row["started_at"] or now, now),
        }
        if refund:
            values.update(AllowanceStore._refund(connection, row))
        elif not row["counted"]:
            values["grant_id"] = None
        connection.execute(update(interviews).where(interviews.c.id == row["id"]).values(**values))

    @staticmethod
    def _refund(connection: Connection, row: RowMapping) -> dict[str, Any]:
        """Undo counting: restore a used grant and clear the free-window anchor."""
        if row["counted"] and row["funded_by"] == "grant" and row["grant_id"] is not None:
            connection.execute(
                update(grants)
                .where(grants.c.id == row["grant_id"], grants.c.user_id == row["user_id"])
                .values(used_at=None)
            )
        return {"counted": False, "counted_at": None, "funded_by": "none", "grant_id": None}

    def report_unavailable(self, interview_id: UUID, job_id: str) -> None:
        """Decision D6: no report could be produced (evaluator or provider failure).

        Called only for the authenticated, job-bound agent event `report_unavailable`,
        never on a browser claim. The interview has already ended; if it was counted,
        it is refunded once. Repeats, and events for an uncounted or still-active
        interview, change nothing. A report that was produced but not delivered
        (`report_undelivered`, the student left) keeps the interview counted.
        """
        identifier, job = _uuid(interview_id), _identifier(job_id)
        with self._transaction() as (connection, _now):
            row = self._row(connection, identifier)
            self._bound(row, job)
            if row["status"] in _ACTIVE or not row["counted"]:
                return
            connection.execute(
                update(interviews)
                .where(interviews.c.id == identifier)
                .values(**self._refund(connection, row))
            )

    def end(self, interview_id: UUID, value: EndRequest) -> None:
        identifier, request = _uuid(interview_id), self._wire(value, EndRequest)
        with self._transaction() as (connection, now):
            row = self._row(connection, identifier)
            unbound = request.reason == "error" and request.error_code == "context_lost"
            self._bound(row, request.job_id, allow_unbound=unbound)
            if row["status"] not in _ACTIVE:
                return
            if request.reason in {"completed", "hard_stop"} and row["started_at"] is None:
                fail_allowance("invalid_message")
            if unbound and row["job_id"] is None:
                connection.execute(
                    update(interviews)
                    .where(interviews.c.id == identifier)
                    .values(job_id=request.job_id)
                )
            status = (
                "failed"
                if request.reason == "error"
                else ("ended_early" if request.reason == "user_ended" else "completed")
            )
            self._finish(
                connection,
                row,
                now,
                status,
                request.reason,
                request.error_code,
                refund=request.reason == "error",
            )

    def abort(self, interview_id: UUID, code: str) -> None:
        identifier = _uuid(interview_id)
        if code not in {"start_failed", "context_expired", "shutdown"}:
            fail_allowance("invalid_message")
        with self._transaction() as (connection, now):
            row = (
                connection.execute(
                    select(interviews).where(interviews.c.id == identifier).with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if row is None or row["status"] not in _ACTIVE:
                return
            self._finish(connection, row, now, "failed", "error", "technical_failure", refund=True)

    def client_end(self, interview_id: UUID) -> None:
        with self._transaction() as (connection, _now):
            self._row(connection, _uuid(interview_id))

    def _reap(self, connection: Connection, now: datetime) -> int:
        stale = (
            connection.execute(
                select(interviews)
                .where(
                    interviews.c.status.in_(_ACTIVE),
                    func.coalesce(interviews.c.last_progress_at, interviews.c.reserved_at)
                    <= now - _ABANDON,
                )
                .order_by(interviews.c.id)
                .with_for_update()
            )
            .mappings()
            .all()
        )
        # Decision D6: the agent keeps posting progress while the student is paused or
        # disconnected, so a missing heartbeat means the agent or web was lost (crash,
        # deploy or restart, hard kill, web unreachable). That is system-side: refund.
        for row in stale:
            self._finish(connection, row, now, "abandoned", "error", "agent_lost", refund=True)
        return len(stale)

    def _admission_status(self, connection: Connection) -> AdmissionStatus:
        state = self._admission(connection)
        counts: dict[str, int] = {
            str(status): int(total)
            for status, total in connection.execute(
                select(interviews.c.status, func.count())
                .where(interviews.c.status.in_(_ACTIVE))
                .group_by(interviews.c.status)
            ).all()
        }
        return AdmissionStatus(
            paused=bool(state["paused"]),
            changed_at=state["changed_at"].astimezone(UTC),
            pending=int(counts.get("pending", 0)),
            started=int(counts.get("started", 0)),
            capacity=self._capacity,
        )

    def admission(self) -> AdmissionStatus:
        """Pause state and in-progress counts (pending/started); no identities."""
        with self._transaction() as (connection, _now):
            return self._admission_status(connection)

    def locked_admission(self) -> AdmissionStatus:
        """Report the effective web lock without expiring or refunding any interviews."""
        with self._transaction(sweep=False) as (connection, _now):
            return self._admission_status(connection).model_copy(update={"paused": True})

    def set_admission(self, paused: bool) -> AdmissionStatus:
        """Admin-only caller. Serialized with reservations by the same advisory lock."""
        if type(paused) is not bool:
            fail_allowance("invalid_message")
        with self._transaction() as (connection, now):
            current = bool(self._admission(connection)["paused"])
            if current != paused:
                connection.execute(
                    update(admission_state)
                    .where(admission_state.c.id == 1)
                    .values(paused=paused, changed_at=now)
                )
                connection.execute(
                    admission_changes.insert().values(
                        id=uuid4(), changed_at=now, previous=current, paused=paused
                    )
                )
            return self._admission_status(connection)

    def reap(self) -> int:
        with self._transaction(sweep=False) as (connection, now):
            return self._reap(connection, now)
