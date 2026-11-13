"""All mutations use the existing test-owned, disposable PostgreSQL fixture."""

import pytest
from matchwise_web.db import downgrade, migrate
from postgres_fixtures import empty_postgres_engine as empty_postgres_engine
from postgres_fixtures import postgres_server as postgres_server
from sqlalchemy import Engine, inspect, text

from scripts.release.common import ReleaseError
from scripts.release.database_schema import schema_signature
from scripts.release.preflight import check_database


@pytest.mark.parametrize("stale_revision", ["0005_admission_pause", "not_the_release_revision"])
def test_disposable_upgrade_preflight_and_rollback(
    empty_postgres_engine: Engine, stale_revision: str
) -> None:
    engine = empty_postgres_engine
    with engine.begin() as connection:
        migrate(connection)
    with engine.connect() as connection:
        check_database(connection, "0006_privacy_and_specialty_taps")
        with pytest.raises(ReleaseError, match="revision_mismatch"):
            check_database(connection, stale_revision)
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


@pytest.mark.parametrize(
    "mutation",
    [
        "CREATE TABLE unexpected_content (id integer)",
        "DROP INDEX ix_admission_changes_changed_at",
        "DROP INDEX ix_admission_changes_changed_at; "
        "CREATE INDEX ix_admission_changes_changed_at ON admission_changes (previous)",
        "ALTER TABLE admission_state DROP CONSTRAINT pk_admission_state",
        "ALTER TABLE interviews DROP CONSTRAINT fk_interviews_grant_owner",
        "ALTER TABLE admission_state DROP CONSTRAINT ck_admission_state_single_row",
        "ALTER TABLE admission_state DROP CONSTRAINT ck_admission_state_single_row; "
        "ALTER TABLE admission_state ADD CONSTRAINT ck_admission_state_single_row CHECK (id > 0)",
        "ALTER TABLE admission_changes ALTER COLUMN changed_at DROP NOT NULL",
    ],
)
def test_full_schema_signature_rejects_drift(empty_postgres_engine: Engine, mutation: str) -> None:
    engine = empty_postgres_engine
    with engine.begin() as connection:
        migrate(connection)
    with engine.connect() as connection, connection.begin():
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        reference = schema_signature(connection)
    with engine.connect() as connection:
        check_database(connection, "0006_privacy_and_specialty_taps", reference)
    with engine.begin() as connection:
        connection.exec_driver_sql(mutation)
    with engine.connect() as connection:
        with pytest.raises(ReleaseError, match="schema_definition_mismatch"):
            check_database(connection, "0006_privacy_and_specialty_taps", reference)
