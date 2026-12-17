"""Production URL checks use fakes. SQL runs only on the disposable fixture."""

from unittest.mock import MagicMock

import pytest
from matchwise_web import db
from postgres_fixtures import empty_postgres_engine as empty_postgres_engine
from postgres_fixtures import postgres_engine as postgres_engine
from postgres_fixtures import postgres_server as postgres_server
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import MultipleResultsFound, NoResultFound

from scripts.release import paused
from scripts.release.common import ReleaseError

URL = (
    "postgresql://fixture:fictional@ep-synthetic.us-east-2.aws.neon.tech/"
    "fixture?sslmode=verify-full&channel_binding=require"
)
ENVIRONMENT = {
    "APP_ENV": "production",
    "MOCK_MODE": "false",
    "DEV_AUDIO_ENABLED": "false",
    "DATABASE_URL": URL,
}


@pytest.mark.parametrize(
    "change",
    [
        {"APP_ENV": "development"},
        {"MOCK_MODE": "true"},
        {"DEV_AUDIO_ENABLED": "true"},
        *[
            {"DATABASE_URL": value}
            for value in (
                "",
                "postgresql://localhost/placeholder",
                URL.replace("postgresql", "sqlite"),
                URL.replace("ep-synthetic.us-east-2.aws.neon.tech", "127.0.0.1"),
                URL.replace("neon.tech", "example.invalid"),
                URL.replace("fixture:fictional@", ""),
                URL.replace("/fixture?", "/?"),
                URL.replace(".tech/", ".tech:0/"),
                URL.replace("verify-full", "require"),
                URL.split("?")[0],
                URL + "&host=elsewhere",
                URL + "&sslmode=disable",
                URL + "&options=wrong",
                URL + "#fragment",
            )
        ],
    ],
)
def test_unsafe_environment_cannot_connect(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, str]
) -> None:
    factory = MagicMock()
    monkeypatch.setattr(db, "create_metadata_engine", factory)
    with pytest.raises(ReleaseError, match="^paused_state_unverified$"):
        paused.check_paused(ENVIRONMENT | change)
    factory.assert_not_called()


@pytest.mark.parametrize("fault", ["", "driver", "tls", "schema", "open", "dispose"])
def test_launch_gate_has_no_driver_diagnostics(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fault: str
) -> None:
    engine = MagicMock()
    engine.url = make_url(URL)
    factory = MagicMock(return_value=engine)
    monkeypatch.setattr(db, "create_metadata_engine", factory)
    connection = engine.connect.return_value.__enter__.return_value
    connection.connection.driver_connection.pgconn.ssl_in_use = fault != "tls"
    read = MagicMock(return_value=fault != "open")
    monkeypatch.setattr(paused, "_paused_and_drained", read)
    if fault == "driver":
        engine.connect.side_effect = RuntimeError(URL)
    elif fault == "schema":
        read.side_effect = RuntimeError(URL)
    elif fault == "dispose":
        engine.dispose.side_effect = RuntimeError(URL)
    if fault:
        with pytest.raises(ReleaseError, match="^paused_state_unverified$") as failed:
            paused.check_paused(ENVIRONMENT)
        assert failed.value.__context__ is failed.value.__cause__ is None
    else:
        paused.check_paused(ENVIRONMENT)
    if fault in {"driver", "tls"}:
        read.assert_not_called()
    else:
        read.assert_called_once_with(connection, "fixture")
    factory.assert_called_once_with(SecretStr(URL))
    engine.dispose.assert_called_once_with()
    assert capsys.readouterr() == ("", "")


def test_admission_evidence_uses_one_read_only_statement(monkeypatch: pytest.MonkeyPatch) -> None:
    preflight = MagicMock()
    monkeypatch.setattr(paused, "check_database", preflight)
    connection = MagicMock()
    connection.execute.return_value.one.return_value = ("fixture", 1, True, True)
    assert paused._paused_and_drained(connection, "fixture")
    preflight.assert_called_once_with(connection, "0006_privacy_and_specialty_taps")
    connection.begin.assert_called_once_with()
    assert connection.exec_driver_sql.call_args_list[0].args == ("SET TRANSACTION READ ONLY",)
    connection.execute.assert_called_once()
    query = str(connection.execute.call_args.args[0])
    assert query.startswith("SELECT ") and "FROM interviews" in query
    assert "FROM admission_state" in query


def test_database_snapshot_requires_drain_without_changing_state(postgres_engine: Engine) -> None:
    database = postgres_engine.url.database
    assert database
    with postgres_engine.connect() as connection:
        assert not paused._paused_and_drained(connection, database)
        with connection.begin():
            connection.exec_driver_sql("UPDATE admission_state SET paused = true")
        assert not paused._paused_and_drained(connection, "other")
        assert paused._paused_and_drained(connection, database)
        with connection.begin():
            connection.exec_driver_sql(
                "INSERT INTO users (id, email_hash) VALUES (gen_random_uuid(), repeat('a', 64))"
            )
            connection.exec_driver_sql(
                "INSERT INTO interviews (id, user_id) SELECT gen_random_uuid(), id FROM users"
            )
        assert not paused._paused_and_drained(connection, database)
        with connection.begin():
            connection.exec_driver_sql("UPDATE interviews SET status='started', started_at=now()")
        assert not paused._paused_and_drained(connection, database)
        with connection.begin():
            connection.exec_driver_sql(
                "UPDATE interviews SET status='completed', ended_at=now(), end_reason='completed'"
            )
        assert paused._paused_and_drained(connection, database)
        assert connection.exec_driver_sql("SELECT paused FROM admission_state").scalar_one() is True
        assert (
            connection.exec_driver_sql("SELECT count(*) FROM admission_changes").scalar_one() == 0
        )


def test_missing_duplicate_or_wrong_pause_row_and_old_schema(postgres_engine: Engine) -> None:
    database = postgres_engine.url.database
    assert database
    with postgres_engine.connect() as connection:
        with connection.begin():
            connection.exec_driver_sql("DELETE FROM admission_state")
        with pytest.raises(NoResultFound):
            paused._paused_and_drained(connection, database)
        with connection.begin():
            connection.exec_driver_sql(
                "ALTER TABLE admission_state DROP CONSTRAINT ck_admission_state_single_row"
            )
            connection.exec_driver_sql("INSERT INTO admission_state (id, paused) VALUES (2, true)")
        assert not paused._paused_and_drained(connection, database)
        with connection.begin():
            connection.exec_driver_sql("INSERT INTO admission_state (id, paused) VALUES (1, true)")
        with pytest.raises(MultipleResultsFound):
            paused._paused_and_drained(connection, database)
        with connection.begin():
            connection.exec_driver_sql("UPDATE alembic_version SET version_num='old'")
        with pytest.raises(ReleaseError, match="schema_revision_mismatch"):
            paused._paused_and_drained(connection, database)
