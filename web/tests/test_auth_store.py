"""Durable pilot sessions, fixed-window storage and migration safety on PostgreSQL."""

import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier, Event
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from matchwise_web.auth.errors import AuthError
from matchwise_web.auth.store import AuthStore
from matchwise_web.db import MetadataError, create_metadata_engine, metadata_transaction, migrate
from matchwise_web.db.auth_schema import auth_rate_limits, auth_sessions
from matchwise_web.db.schema import users
from pydantic import SecretStr
from sqlalchemy import Connection, Engine, event, select, update
from sqlalchemy.exc import DBAPIError

if TYPE_CHECKING:
    from postgres_fixtures import PostgresServer

pytest_plugins = ["postgres_fixtures"]
_NOW = datetime(2026, 11, 5, tzinfo=UTC)
_CANARY = "synthetic-private-email-code-session-secret"


class Clock:
    def __init__(self) -> None:
        self.value = _NOW

    def __call__(self) -> datetime:
        return self.value


def digest(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


def configuration(connection: Connection) -> Config:
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).parents[1] / "matchwise_web/db/migrations")
    )
    config.attributes["connection"] = connection
    return config


def assert_safe(error: AuthError) -> None:
    assert str(error) == "auth: unavailable"
    assert error.__cause__ is None and error.__context__ is None


def test_session_schema_upgrades_existing_baseline_without_changing_users(
    empty_postgres_engine: Engine,
) -> None:
    identifier = uuid4()
    with empty_postgres_engine.begin() as connection:
        command.upgrade(configuration(connection), "0001_metadata")
        connection.execute(users.insert().values(id=identifier, email_hash=digest("email")))
        migrate(connection)
    inspector = sa.inspect(empty_postgres_engine)
    assert {"auth_sessions", "auth_rate_limits"} <= set(inspector.get_table_names())
    assert {column["name"] for column in inspector.get_columns("auth_sessions")} == {
        "credential_digest",
        "user_id",
        "created_at",
        "expires_at",
        "revoked_at",
    }
    assert {column["name"] for column in inspector.get_columns("auth_rate_limits")} == {
        "key_digest",
        "attempts",
        "expires_at",
    }
    with empty_postgres_engine.connect() as connection:
        assert connection.execute(select(users.c.id)).scalar_one() == identifier
    with empty_postgres_engine.begin() as connection:
        command.downgrade(configuration(connection), "0001_metadata")
    assert "auth_sessions" not in sa.inspect(empty_postgres_engine).get_table_names()
    with empty_postgres_engine.connect() as connection:
        assert connection.execute(select(users.c.id)).scalar_one() == identifier


@pytest.mark.parametrize("kind", ["session", "limiter"])
def test_auth_migration_refuses_populated_downgrade(postgres_engine: Engine, kind: str) -> None:
    store = AuthStore(postgres_engine, Clock())
    if kind == "session":
        store.create_session(digest("email"), digest("session"))
    else:
        store.increment_limit(digest("visitor"), 900)
    with pytest.raises(MetadataError, match="transaction_failed"):
        with metadata_transaction(postgres_engine) as connection:
            command.downgrade(configuration(connection), "0001_metadata")
    assert {"auth_sessions", "auth_rate_limits"} <= set(
        sa.inspect(postgres_engine).get_table_names()
    )


def test_two_independent_sessions_and_durable_revocation(
    postgres_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = Clock()
    store = AuthStore(postgres_engine, clock)
    first, second = digest("first-session"), digest("second-session")
    principal = store.create_session(digest("email"), first)
    assert store.create_session(digest("email"), second) == principal
    assert store.authenticate(first) == principal
    assert store.authenticate(second) == principal
    assert principal.email_hash not in repr(principal)
    store.revoke(first)
    store.revoke(first)
    assert store.authenticate(first) is None
    assert store.authenticate(second) == principal
    restarted_engine = create_metadata_engine(
        SecretStr(postgres_engine.url.render_as_string(hide_password=False))
    )
    try:
        restarted = AuthStore(restarted_engine, clock)
        assert restarted.authenticate(first) is None
        assert restarted.authenticate(second) == principal
    finally:
        restarted_engine.dispose()
    assert first not in caplog.text and second not in caplog.text
    with postgres_engine.connect() as connection:
        assert connection.execute(select(sa.func.count()).select_from(users)).scalar_one() == 1
        assert (
            connection.execute(select(sa.func.count()).select_from(auth_sessions)).scalar_one() == 2
        )


def test_session_expiration_is_exact_and_not_extended_by_access(postgres_engine: Engine) -> None:
    clock = Clock()
    store = AuthStore(postgres_engine, clock)
    credential = digest("credential")
    principal = store.create_session(digest("email"), credential)
    clock.value = _NOW + timedelta(days=30) - timedelta(microseconds=1)
    assert store.authenticate(credential) == principal
    clock.value += timedelta(microseconds=1)
    assert store.authenticate(credential) is None
    with postgres_engine.connect() as connection:
        assert connection.execute(
            select(auth_sessions.c.expires_at)
        ).scalar_one() == _NOW + timedelta(days=30)


def test_future_session_metadata_fails_closed(postgres_engine: Engine) -> None:
    clock = Clock()
    store = AuthStore(postgres_engine, clock)
    store.create_session(digest("email"), digest("credential"))
    clock.value -= timedelta(seconds=1)
    assert store.authenticate(digest("credential")) is None


def test_concurrent_first_signins_converge_on_one_normalized_identity(
    postgres_engine: Engine,
) -> None:
    store = AuthStore(postgres_engine, Clock())
    barrier = Barrier(6)

    def create(index: int) -> object:
        barrier.wait(timeout=5)
        return store.create_session(digest("normalized-email"), digest(f"session-{index}"))

    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = [executor.submit(create, index) for index in range(6)]
        principals = [future.result(timeout=15) for future in futures]
    assert all(principal == principals[0] for principal in principals)
    with postgres_engine.connect() as connection:
        assert connection.execute(select(sa.func.count()).select_from(users)).scalar_one() == 1
        assert (
            connection.execute(select(sa.func.count()).select_from(auth_sessions)).scalar_one() == 6
        )


def test_authentication_waits_for_concurrent_logout_and_cannot_replay(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    store = AuthStore(postgres_engine, clock)
    credential = digest("credential")
    store.create_session(digest("email"), credential)
    entered = Event()

    def authenticate() -> object:
        entered.set()
        return store.authenticate(credential)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with postgres_engine.begin() as connection:
            connection.execute(
                update(auth_sessions)
                .where(auth_sessions.c.credential_digest == credential)
                .values(revoked_at=_NOW)
            )
            future = executor.submit(authenticate)
            assert entered.wait(timeout=5)
        assert future.result(timeout=10) is None
    assert store.authenticate(credential) is None


def test_concurrent_logout_is_idempotent(postgres_engine: Engine) -> None:
    store = AuthStore(postgres_engine, Clock())
    credential = digest("credential")
    store.create_session(digest("email"), credential)
    barrier = Barrier(4)

    def logout() -> None:
        barrier.wait(timeout=5)
        store.revoke(credential)

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(logout) for _ in range(4)]
        for future in futures:
            future.result(timeout=15)
    assert store.authenticate(credential) is None
    with postgres_engine.connect() as connection:
        assert connection.execute(select(auth_sessions.c.revoked_at)).scalar_one() == _NOW


def test_expiry_is_rechecked_after_waiting_for_the_session_lock(postgres_engine: Engine) -> None:
    clock = Clock()
    store = AuthStore(postgres_engine, clock)
    credential = digest("credential")
    store.create_session(digest("email"), credential)
    entered = Event()

    def before_query(*arguments: object) -> None:
        statement = arguments[2]
        if isinstance(statement, str) and "JOIN users" in statement and "FOR UPDATE" in statement:
            entered.set()

    event.listen(postgres_engine, "before_cursor_execute", before_query)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            with postgres_engine.begin() as connection:
                connection.execute(
                    select(auth_sessions.c.user_id)
                    .where(auth_sessions.c.credential_digest == credential)
                    .with_for_update()
                )
                future = executor.submit(store.authenticate, credential)
                assert entered.wait(timeout=5)
                clock.value = _NOW + timedelta(days=30)
            assert future.result(timeout=10) is None
    finally:
        event.remove(postgres_engine, "before_cursor_execute", before_query)


def test_duplicate_session_digest_cannot_commit_a_second_identity(postgres_engine: Engine) -> None:
    store = AuthStore(postgres_engine, Clock())
    store.create_session(digest("first-email"), digest("same-session"))
    with pytest.raises(AuthError) as caught:
        store.create_session(digest("second-email"), digest("same-session"))
    assert_safe(caught.value)
    with postgres_engine.connect() as connection:
        assert connection.execute(select(sa.func.count()).select_from(users)).scalar_one() == 1
        assert (
            connection.execute(select(sa.func.count()).select_from(auth_sessions)).scalar_one() == 1
        )


def test_injected_session_write_failure_rolls_back_identity_and_sanitizes_errors(
    postgres_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*arguments: object) -> None:
        statement = arguments[2]
        if isinstance(statement, str) and statement.startswith("INSERT INTO auth_sessions"):
            raise RuntimeError(_CANARY)

    event.listen(postgres_engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(AuthError) as caught:
            AuthStore(postgres_engine, Clock()).create_session(digest("email"), digest("session"))
        assert_safe(caught.value)
    finally:
        event.remove(postgres_engine, "before_cursor_execute", fail)
    with postgres_engine.connect() as connection:
        assert connection.execute(select(sa.func.count()).select_from(users)).scalar_one() == 0
        assert (
            connection.execute(select(sa.func.count()).select_from(auth_sessions)).scalar_one() == 0
        )
    assert _CANARY not in caplog.text


def test_database_unavailability_never_falls_back_to_memory(postgres_engine: Engine) -> None:
    store = AuthStore(postgres_engine, Clock())

    def fail(*arguments: object) -> None:
        raise RuntimeError(_CANARY)

    event.listen(postgres_engine, "engine_connect", fail)
    try:
        operations = [
            lambda: store.create_session(digest("email"), digest("session")),
            lambda: store.authenticate(digest("session")),
            lambda: store.revoke(digest("session")),
            lambda: store.increment_limit(digest("key"), 900),
            lambda: store.get_limit(digest("key")),
            lambda: store.clear_limit(digest("key")),
            store.reset_limits,
            store.check,
        ]
        for operation in operations:
            with pytest.raises(AuthError) as caught:
                operation()
            assert_safe(caught.value)
    finally:
        event.remove(postgres_engine, "engine_connect", fail)


def test_missing_session_table_is_unavailable(postgres_engine: Engine) -> None:
    with postgres_engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE auth_sessions")
    with pytest.raises(AuthError) as caught:
        AuthStore(postgres_engine, Clock()).authenticate(digest("session"))
    assert_safe(caught.value)


def test_rate_storage_has_atomic_fixed_window_and_exact_expiry(postgres_engine: Engine) -> None:
    clock = Clock()
    store = AuthStore(postgres_engine, clock)
    key = digest("visitor-dimension")
    assert store.get_limit(key) == (0, _NOW.timestamp())
    assert store.increment_limit(key, 900) == 1
    clock.value += timedelta(seconds=100)
    assert store.increment_limit(key, 900, amount=2) == 3
    assert store.get_limit(key) == (3, (_NOW + timedelta(seconds=900)).timestamp())
    clock.value = _NOW + timedelta(seconds=900)
    assert store.get_limit(key) == (0, clock.value.timestamp())
    assert store.increment_limit(key, 900) == 1
    assert store.get_limit(key) == (1, (clock.value + timedelta(seconds=900)).timestamp())
    store.clear_limit(key)
    assert store.get_limit(key) == (0, clock.value.timestamp())
    assert store.check()


def test_rate_storage_increments_are_atomic_across_store_instances(postgres_engine: Engine) -> None:
    clock = Clock()
    barrier = Barrier(8)
    key = digest("email-dimension")

    def increment() -> int:
        barrier.wait(timeout=5)
        return AuthStore(postgres_engine, clock).increment_limit(key, 900)

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(increment) for _ in range(8)]
        values = [future.result(timeout=15) for future in futures]
    assert sorted(values) == list(range(1, 9))
    assert AuthStore(postgres_engine, clock).get_limit(key)[0] == 8
    assert AuthStore(postgres_engine, clock).reset_limits() == 1
    assert AuthStore(postgres_engine, clock).reset_limits() == 0


def test_limiter_window_is_rechecked_after_waiting_for_its_lock(postgres_engine: Engine) -> None:
    clock = Clock()
    store = AuthStore(postgres_engine, clock)
    key = digest("visitor-dimension")
    store.increment_limit(key, 900)
    entered = Event()

    def before_query(*arguments: object) -> None:
        statement = arguments[2]
        if isinstance(statement, str) and statement.startswith("INSERT INTO auth_rate_limits"):
            entered.set()

    event.listen(postgres_engine, "before_cursor_execute", before_query)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            with postgres_engine.begin() as connection:
                connection.execute(
                    select(auth_rate_limits.c.attempts)
                    .where(auth_rate_limits.c.key_digest == key)
                    .with_for_update()
                )
                future = executor.submit(store.increment_limit, key, 900)
                assert entered.wait(timeout=5)
                clock.value = _NOW + timedelta(seconds=900)
            assert future.result(timeout=10) == 1
        assert store.get_limit(key) == (1, (clock.value + timedelta(seconds=900)).timestamp())
    finally:
        event.remove(postgres_engine, "before_cursor_execute", before_query)


def test_limiter_read_uses_the_time_after_the_database_query(postgres_engine: Engine) -> None:
    clock = Clock()
    store = AuthStore(postgres_engine, clock)
    key = digest("visitor-dimension")
    store.increment_limit(key, 900)

    def after_query(*arguments: object) -> None:
        statement = arguments[2]
        if isinstance(statement, str) and statement.startswith("SELECT auth_rate_limits"):
            clock.value = _NOW + timedelta(seconds=900)

    event.listen(postgres_engine, "after_cursor_execute", after_query)
    try:
        assert store.get_limit(key) == (0, (_NOW + timedelta(seconds=900)).timestamp())
    finally:
        event.remove(postgres_engine, "after_cursor_execute", after_query)


@pytest.mark.parametrize("kind", ["session", "rate"])
def test_auth_metadata_constraints_reject_unapproved_values(
    postgres_engine: Engine, kind: str
) -> None:
    table = auth_sessions if kind == "session" else auth_rate_limits
    if kind == "session":
        user_id = uuid4()
        with postgres_engine.begin() as connection:
            connection.execute(users.insert().values(id=user_id, email_hash=digest("email")))
        values: dict[str, object] = {
            "credential_digest": _CANARY,
            "user_id": user_id,
            "created_at": _NOW,
            "expires_at": _NOW + timedelta(days=30),
        }
    else:
        values = {"key_digest": digest("key"), "attempts": -1, "expires_at": _NOW}
    rejected = False
    try:
        with postgres_engine.begin() as connection:
            connection.execute(table.insert().values(**values))
    except DBAPIError:
        rejected = True
    assert rejected


def test_auth_store_never_persists_private_inputs(
    postgres_engine: Engine, postgres_server: "PostgresServer", caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    store = AuthStore(postgres_engine, Clock())
    with pytest.raises(AuthError) as caught:
        store.create_session(_CANARY, _CANARY)
    assert_safe(caught.value)
    assert store.authenticate(_CANARY) is None
    store.revoke(_CANARY)
    assert _CANARY not in caplog.text
    assert _CANARY not in postgres_server.logs()
    with postgres_engine.connect() as connection:
        assert connection.execute(select(sa.func.count()).select_from(users)).scalar_one() == 0
        assert (
            connection.execute(select(sa.func.count()).select_from(auth_sessions)).scalar_one() == 0
        )
