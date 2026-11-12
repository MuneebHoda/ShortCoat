"""All mutations use the existing test-owned, disposable PostgreSQL fixture."""

import pytest
from matchwise_web.db import downgrade, migrate
from postgres_fixtures import empty_postgres_engine as empty_postgres_engine
from postgres_fixtures import postgres_server as postgres_server
from sqlalchemy import Engine, inspect, text

from scripts.release.common import ReleaseError
from scripts.release.preflight import check_database


def test_disposable_upgrade_preflight_and_rollback(empty_postgres_engine: Engine) -> None:
    engine = empty_postgres_engine
    with engine.begin() as connection:
        migrate(connection)
    with engine.connect() as connection:
        check_database(connection, "0006_privacy_and_specialty_taps")
        with pytest.raises(ReleaseError, match="revision_mismatch"):
            check_database(connection, "not_the_release_revision")
        assert connection.execute(text("SELECT count(*) FROM users")).scalar_one() == 0
    with engine.begin() as connection:
        downgrade(connection)
    assert "users" not in inspect(engine).get_table_names()
    with engine.begin() as connection:
        migrate(connection)
    with engine.connect() as connection:
        check_database(connection, "0006_privacy_and_specialty_taps")


def test_preflight_detects_schema_drift_without_repair(empty_postgres_engine: Engine) -> None:
    engine = empty_postgres_engine
    with engine.begin() as connection:
        migrate(connection)
        connection.exec_driver_sql("ALTER TABLE users ADD COLUMN synthetic_drift INTEGER")
    with engine.connect() as connection:
        with pytest.raises(ReleaseError, match="shape_mismatch"):
            check_database(connection, "0006_privacy_and_specialty_taps")
    assert "synthetic_drift" in {column["name"] for column in inspect(engine).get_columns("users")}
