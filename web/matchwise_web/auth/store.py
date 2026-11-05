"""PostgreSQL session and limiter operations; never stores raw credentials or email."""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import NoReturn
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert

from matchwise_web.db import metadata_transaction
from matchwise_web.db.auth_schema import auth_rate_limits, auth_sessions
from matchwise_web.db.schema import users

from .errors import fail_auth

_HASH = re.compile(r"^[0-9a-f]{64}$")
_MAX_COUNT = 9223372036854775807
SESSION_LIFETIME = timedelta(days=30)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _unavailable() -> NoReturn:
    fail_auth("unavailable")


def _digest(value: str) -> None:
    if type(value) is not str or _HASH.fullmatch(value) is None:
        _unavailable()


@dataclass(frozen=True, slots=True, repr=False)
class AuthPrincipal:
    user_id: UUID
    email_hash: str = field(repr=False)


class AuthStore:
    def __init__(self, engine: Engine, clock: Callable[[], datetime] = _utc_now) -> None:
        self._engine = engine
        self._clock = clock

    def _now(self) -> datetime:
        failed = False
        try:
            value = self._clock()
            if not isinstance(value, datetime) or value.utcoffset() is None:
                raise ValueError
        except Exception:
            failed = True
        if failed:
            _unavailable()
        return value.astimezone(UTC)

    @contextmanager
    def _transaction(self) -> Iterator[Connection]:
        failed = False
        try:
            with metadata_transaction(self._engine) as connection:
                connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
                yield connection
        except Exception:
            failed = True
        if failed:
            _unavailable()

    def create_session(self, email_hash: str, credential_digest: str) -> AuthPrincipal:
        _digest(email_hash)
        _digest(credential_digest)
        now = self._now()
        with self._transaction() as connection:
            identity = connection.execute(
                insert(users)
                .values(id=uuid4(), email_hash=email_hash, created_at=now, last_seen_at=now)
                .on_conflict_do_update(
                    index_elements=[users.c.email_hash],
                    set_={
                        "last_seen_at": func.greatest(users.c.created_at, users.c.last_seen_at, now)
                    },
                )
                .returning(users.c.id)
            ).scalar_one()
            if not isinstance(identity, UUID):
                _unavailable()
            connection.execute(
                insert(auth_sessions).values(
                    credential_digest=credential_digest,
                    user_id=identity,
                    created_at=now,
                    expires_at=now + SESSION_LIFETIME,
                )
            )
        return AuthPrincipal(identity, email_hash)

    def authenticate(self, credential_digest: str) -> AuthPrincipal | None:
        if type(credential_digest) is not str or _HASH.fullmatch(credential_digest) is None:
            return None
        with self._transaction() as connection:
            row = connection.execute(
                select(
                    users.c.id,
                    users.c.email_hash,
                    auth_sessions.c.created_at,
                    auth_sessions.c.expires_at,
                    auth_sessions.c.revoked_at,
                )
                .select_from(auth_sessions.join(users, users.c.id == auth_sessions.c.user_id))
                .where(auth_sessions.c.credential_digest == credential_digest)
                .with_for_update(of=auth_sessions)
            ).one_or_none()
            if row is None:
                return None
            user_id, email_hash, created_at, expires_at, revoked_at = row
            if (
                not isinstance(user_id, UUID)
                or not isinstance(email_hash, str)
                or _HASH.fullmatch(email_hash) is None
                or not isinstance(created_at, datetime)
                or created_at.utcoffset() is None
                or not isinstance(expires_at, datetime)
                or expires_at.utcoffset() is None
                or expires_at <= created_at
            ):
                _unavailable()
            # A logout or other transaction may have held this row until expiry.
            now = self._now()
            if revoked_at is not None or now < created_at or now >= expires_at:
                return None
            return AuthPrincipal(user_id, email_hash)

    def revoke(self, credential_digest: str) -> None:
        if type(credential_digest) is not str or _HASH.fullmatch(credential_digest) is None:
            return
        now = self._now()
        with self._transaction() as connection:
            # UPDATE takes the same row lock as authenticate's SELECT FOR UPDATE.
            connection.execute(
                update(auth_sessions)
                .where(auth_sessions.c.credential_digest == credential_digest)
                .values(
                    revoked_at=func.coalesce(
                        auth_sessions.c.revoked_at, func.greatest(auth_sessions.c.created_at, now)
                    )
                )
            )

    def increment_limit(self, key_digest: str, expiry: int, amount: int = 1) -> int:
        _digest(key_digest)
        if (
            type(expiry) is not int
            or expiry < 1
            or type(amount) is not int
            or not 1 <= amount <= _MAX_COUNT
        ):
            _unavailable()
        with self._transaction() as connection:
            connection.execute(
                insert(auth_rate_limits)
                .values(key_digest=key_digest, attempts=0, expires_at=self._now())
                .on_conflict_do_nothing(index_elements=[auth_rate_limits.c.key_digest])
            )
            count, deadline = connection.execute(
                select(auth_rate_limits.c.attempts, auth_rate_limits.c.expires_at)
                .where(auth_rate_limits.c.key_digest == key_digest)
                .with_for_update()
            ).one()
            if (
                type(count) is not int
                or count < 0
                or not isinstance(deadline, datetime)
                or deadline.utcoffset() is None
            ):
                _unavailable()
            now = self._now()
            if count == 0 or deadline <= now:
                value = amount
                deadline = now + timedelta(seconds=expiry)
            else:
                value = count + amount
            if value > _MAX_COUNT:
                _unavailable()
            connection.execute(
                update(auth_rate_limits)
                .where(auth_rate_limits.c.key_digest == key_digest)
                .values(attempts=value, expires_at=deadline)
            )
            return value

    def get_limit(self, key_digest: str) -> tuple[int, float]:
        _digest(key_digest)
        with self._transaction() as connection:
            row = connection.execute(
                select(auth_rate_limits.c.attempts, auth_rate_limits.c.expires_at).where(
                    auth_rate_limits.c.key_digest == key_digest
                )
            ).one_or_none()
            now = self._now()
            if row is None:
                return 0, now.timestamp()
            count, deadline = row
            if type(count) is not int or count < 0 or not isinstance(deadline, datetime):
                _unavailable()
            if deadline.utcoffset() is None:
                _unavailable()
            if deadline <= now:
                return 0, now.timestamp()
            return count, deadline.timestamp()

    def clear_limit(self, key_digest: str) -> None:
        _digest(key_digest)
        with self._transaction() as connection:
            connection.execute(
                delete(auth_rate_limits).where(auth_rate_limits.c.key_digest == key_digest)
            )

    def reset_limits(self) -> int:
        with self._transaction() as connection:
            result = connection.execute(delete(auth_rate_limits))
            if result.rowcount < 0:
                _unavailable()
            return result.rowcount

    def check(self) -> bool:
        with self._transaction() as connection:
            connection.execute(select(literal(1)).select_from(auth_rate_limits).limit(1)).all()
            return True
