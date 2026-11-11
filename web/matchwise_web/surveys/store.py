"""Serialize submissions on the existing owner row; never mutate accepted answers."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import Connection, Engine, RowMapping
from sqlalchemy.exc import IntegrityError

from ..config import WebSettings
from ..db import create_metadata_engine
from ..db.inputs import SurveyMetadata
from ..db.schema import interviews, surveys, users
from .contracts import ANSWERS, Context, SurveyRequest

WINDOW = timedelta(days=30)


class SurveyError(Exception):
    def __init__(self, code: str, eligible: datetime | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.eligible = eligible


class SurveyStore:
    def __init__(
        self,
        engine: Engine,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        owned: bool = False,
    ) -> None:
        self.engine = engine
        self.clock = clock
        self.owned = owned

    @classmethod
    def from_settings(cls, settings: WebSettings) -> "SurveyStore | None":
        if settings.database_url is None:
            return None
        return cls(create_metadata_engine(settings.database_url), owned=True)

    def close(self) -> None:
        if self.owned:
            self.engine.dispose()

    @contextmanager
    def _transaction(self, owner: UUID) -> Iterator[Connection]:
        try:
            with self.engine.begin() as connection:
                connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
                identity = connection.execute(
                    sa.select(users.c.id).where(users.c.id == owner).with_for_update()
                ).scalar_one_or_none()
                if identity is None:
                    raise SurveyError("unauthorized")
                yield connection
        except SurveyError:
            raise
        except IntegrityError:
            raise SurveyError("conflict") from None
        except Exception:
            raise SurveyError("unavailable") from None

    def _owned(
        self, connection: Connection, owner: UUID, context: Context, interview: UUID | None
    ) -> RowMapping | None:
        if context == "coming_soon":
            if interview is not None:
                raise SurveyError("invalid_message")
            return None
        row = (
            connection.execute(
                sa.select(interviews).where(
                    interviews.c.id == interview, interviews.c.user_id == owner
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise SurveyError("not_found")
        return row

    def _latest(
        self, connection: Connection, owner: UUID, context: Context, interview: UUID | None
    ) -> RowMapping | None:
        return (
            connection.execute(
                sa.select(surveys)
                .where(
                    surveys.c.user_id == owner,
                    surveys.c.context == context,
                    surveys.c.interview_id == interview,
                )
                .order_by(surveys.c.created_at.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )

    def status(self, owner: UUID, context: Context, interview: UUID | None) -> dict[str, object]:
        with self._transaction(owner) as connection:
            row = self._owned(connection, owner, context, interview)
            latest = self._latest(connection, owner, context, interview)
            eligible = (
                latest["created_at"] + WINDOW if latest and context == "coming_soon" else None
            )
            allowed = latest is None or (eligible is not None and self.clock() >= eligible)
            if row is not None:
                allowed = allowed and (
                    row["ended_at"] is None and not row["report_delivered"]
                    if context == "pre_interview"
                    else row["report_delivered"]
                )
            return {
                "schemaVersion": 1,
                "canSubmit": bool(allowed),
                "nextEligibleAt": eligible.isoformat() if eligible else None,
            }

    def submit(self, owner: UUID, value: SurveyRequest) -> dict[str, object]:
        # Revalidate direct callers as well as the HTTP parser.
        value = SurveyRequest.from_json(value.model_dump_json(by_alias=True), max_bytes=4096)
        with self._transaction(owner) as connection:
            row = self._owned(connection, owner, value.context, value.interview_id)
            existing = (
                connection.execute(sa.select(surveys).where(surveys.c.id == value.submission_id))
                .mappings()
                .first()
            )
            if existing is not None:
                fields = {"context": value.context, "interview_id": value.interview_id}
                fields.update({key: getattr(value, key) for key in ANSWERS})
                if existing["user_id"] != owner or any(
                    existing[key] != expected for key, expected in fields.items()
                ):
                    raise SurveyError("conflict")
                eligible = (
                    existing["created_at"] + WINDOW if value.context == "coming_soon" else None
                )
                return self._result("duplicate", eligible)
            if not any(getattr(value, key) is not None for key in ANSWERS):
                return self._result("skipped")
            now = self.clock()
            latest = self._latest(connection, owner, value.context, value.interview_id)
            if latest is not None:
                if value.context != "coming_soon":
                    raise SurveyError("conflict")
                eligible = latest["created_at"] + WINDOW
                if now < eligible:
                    raise SurveyError("rate_limited", eligible)
            if row is not None and (
                (
                    value.context == "pre_interview"
                    and (row["ended_at"] is not None or row["report_delivered"])
                )
                or (value.context == "post_report" and not row["report_delivered"])
            ):
                raise SurveyError("conflict")
            record = SurveyMetadata.parse(
                {
                    "id": value.submission_id,
                    "user_id": owner,
                    "interview_id": value.interview_id,
                    "context": value.context,
                    **{key: getattr(value, key) for key in ANSWERS},
                    "created_at": now,
                }
            )
            connection.execute(surveys.insert().values(**record.model_dump(mode="python")))
            return self._result(
                "accepted", now + WINDOW if value.context == "coming_soon" else None
            )

    @staticmethod
    def _result(code: str, eligible: datetime | None = None) -> dict[str, object]:
        return {
            "schemaVersion": 1,
            "code": code,
            "nextEligibleAt": eligible.isoformat() if eligible else None,
        }
