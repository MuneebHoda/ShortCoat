"""Read-only launch gate for a public site with interviews disabled."""

import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from alembic.script import ScriptDirectory
from pydantic import SecretStr
from sqlalchemy import Connection, text
from sqlalchemy.engine import make_url

from .common import ReleaseError
from .preflight import check_database

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


def _database_url(environment: Mapping[str, str]) -> SecretStr:
    raw = environment["DATABASE_URL"]
    location = urlsplit(raw)
    url = make_url(raw)
    host = location.hostname or ""
    # Disallow alternate hosts, services, options and database overrides in the query.
    if (
        environment.get("APP_ENV") != "production"
        or environment.get("MOCK_MODE") != "false"
        or environment.get("DEV_AUDIO_ENABLED") != "false"
        or url.drivername not in {"postgres", "postgresql"}
        or not raw.isprintable()
        or any(char.isspace() for char in raw)
        or "#" in raw
        or not url.username
        or not url.password
        or url.host != host
        or not re.fullmatch(rf"(?:{_LABEL}\.)+[a-z]{{2,63}}", host)
        or host.endswith((".localhost", ".local", ".test", ".example", ".invalid"))
        or location.port == 0
        or url.port != location.port
        or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}", url.database or "")
        or url.query.get("sslmode") != "verify-full"
        or url.query.keys() - {"sslmode", "sslrootcert", "channel_binding"}
        or any(not isinstance(value, str) or not value for value in url.query.values())
    ):
        raise ValueError
    return SecretStr(raw)


def _paused_and_drained(connection: Connection, database: str) -> bool:
    from matchwise_web import db

    # Use the installed web wheel, not a source checkout or an operator-supplied head.
    revision = ScriptDirectory(str(Path(db.__file__).parent / "migrations")).get_current_head()
    if not revision:
        return False
    check_database(connection, revision)
    with connection.begin():
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
        # Refuse an incomplete view if row-level security would filter the check.
        connection.exec_driver_sql("SET LOCAL row_security = off")
        # One statement sees a single snapshot. Only known terminal states are safe.
        name, singleton, paused, drained = connection.execute(
            text(
                "SELECT current_database(), id, paused, NOT EXISTS ("
                "SELECT 1 FROM interviews WHERE status IS NULL OR status NOT IN "
                "('completed', 'ended_early', 'failed', 'abandoned')) "
                "FROM admission_state LIMIT 2"
            )
        ).one()
        return name == database and singleton == 1 and paused is True and drained is True


def check_paused(environment: Mapping[str, str]) -> None:
    """Check both before spawning and in the child. Never repair the database."""
    try:
        from matchwise_web.db import create_metadata_engine

        engine = create_metadata_engine(_database_url(environment))
        try:
            with engine.connect() as connection:
                driver = connection.connection.driver_connection
                if (
                    driver is not None
                    and driver.pgconn.ssl_in_use
                    and engine.url.database
                    and _paused_and_drained(connection, engine.url.database)
                ):
                    return
        finally:
            engine.dispose()
    except Exception:
        # Leave the exception scope before raising so even the cause stays private.
        pass
    raise ReleaseError("paused_state_unverified")
