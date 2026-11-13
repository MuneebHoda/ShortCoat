"""Explicit engines and transactions; imports never connect or migrate."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.engine import make_url

from .errors import fail


def create_metadata_engine(database_url: SecretStr) -> Engine:
    failed = False
    try:
        url = make_url(database_url.get_secret_value())
        if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}:
            raise ValueError
        if not url.database:
            raise ValueError
        connect_args: dict[str, str | int] = {"connect_timeout": 5}
        if (url.host or "").lower().endswith(".neon.tech"):
            # Neon connections must validate the certificate and hostname.
            # Psycopg keyword arguments override weaker URL query parameters.
            # Preserve an explicit CA bundle; otherwise use libpq's system trust.
            root_cert = url.query.get("sslrootcert", "system")
            if not isinstance(root_cert, str) or not root_cert:
                raise ValueError
            connect_args.update(sslmode="verify-full", sslrootcert=root_cert)
        engine = create_engine(
            url.set(drivername="postgresql+psycopg"),
            echo=False,
            hide_parameters=True,
            connect_args=connect_args,
        )
    except Exception:
        failed = True
    if failed:
        fail("invalid_database")
    return engine


@contextmanager
def metadata_transaction(engine: Engine) -> Iterator[Connection]:
    """Commit together or roll back together, exposing no raw driver diagnostics."""
    failed = False
    try:
        if engine.dialect.name != "postgresql":
            raise ValueError
        with engine.begin() as connection:
            yield connection
    except Exception:
        failed = True
    if failed:
        fail("transaction_failed")


def _migration(connection: Connection, *, reverse: bool) -> None:
    failed = False
    try:
        if connection.dialect.name != "postgresql":
            raise ValueError
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
        config.attributes["connection"] = connection
        if reverse:
            command.downgrade(config, "base")
        else:
            command.upgrade(config, "head")
    except Exception:
        failed = True
    if failed:
        fail("migration_failed")


def migrate(connection: Connection) -> None:
    """Apply the reviewed baseline on an explicit PostgreSQL connection."""
    _migration(connection, reverse=False)


def downgrade(connection: Connection) -> None:
    """Destructively reverse the baseline; used only on disposable test databases."""
    _migration(connection, reverse=True)
