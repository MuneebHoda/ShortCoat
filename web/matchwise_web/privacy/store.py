"""Acknowledgement metadata only: (user, notice version, time). No content."""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import Engine
from sqlalchemy.dialects.postgresql import insert

from ..config import WebSettings
from ..db import create_metadata_engine
from ..db.schema import privacy_acknowledgements, users
from . import NOTICE_VERSION


class PrivacyError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class PrivacyStore:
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
    def from_settings(cls, settings: WebSettings) -> "PrivacyStore | None":
        if settings.database_url is None:
            return None
        return cls(create_metadata_engine(settings.database_url), owned=True)

    def close(self) -> None:
        if self.owned:
            self.engine.dispose()

    def acknowledged(self, owner: UUID, version: int | None = None) -> bool:
        # The current version is read at call time, so a new version prompts again.
        version = NOTICE_VERSION if version is None else version
        try:
            with self.engine.connect() as connection:
                return (
                    connection.execute(
                        sa.select(sa.literal(1)).where(
                            privacy_acknowledgements.c.user_id == owner,
                            privacy_acknowledgements.c.notice_version == version,
                        )
                    ).first()
                    is not None
                )
        except Exception:
            raise PrivacyError("unavailable") from None

    def status(self, owner: UUID) -> dict[str, object]:
        return {
            "schemaVersion": 1,
            "noticeVersion": NOTICE_VERSION,
            "acknowledged": self.acknowledged(owner),
        }

    def acknowledge(self, owner: UUID, version: int) -> dict[str, object]:
        """Idempotent for the current version; any other version is refused."""
        if version != NOTICE_VERSION:
            raise PrivacyError("conflict")
        try:
            with self.engine.begin() as connection:
                if (
                    connection.execute(sa.select(users.c.id).where(users.c.id == owner)).first()
                    is None
                ):
                    raise PrivacyError("unauthorized")
                connection.execute(
                    insert(privacy_acknowledgements)
                    .values(user_id=owner, notice_version=version, acknowledged_at=self.clock())
                    .on_conflict_do_nothing(index_elements=["user_id", "notice_version"])
                )
        except PrivacyError:
            raise
        except Exception:
            raise PrivacyError("unavailable") from None
        return {"schemaVersion": 1, "noticeVersion": NOTICE_VERSION, "acknowledged": True}
