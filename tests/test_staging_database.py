"""No credentials, network calls or staging mutations in these negative controls."""

from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr
from sqlalchemy.engine import make_url

from scripts.release import staging_database as target
from scripts.release.common import ReleaseError

URL = SecretStr(
    "postgresql://synthetic:synthetic@ep-synthetic.us-east-2.aws.neon.tech/"
    "shortcoat_staging?sslmode=verify-full"
)


def fake_engine(monkeypatch: pytest.MonkeyPatch, url: SecretStr = URL) -> MagicMock:
    engine = MagicMock()
    engine.url = make_url(url.get_secret_value())
    connection = engine.connect.return_value.__enter__.return_value
    connection.execute.return_value.scalar_one.side_effect = [1, "shortcoat_staging"]
    connection.connection.driver_connection.pgconn.ssl_in_use = True
    monkeypatch.setattr("matchwise_web.db.create_metadata_engine", lambda value: engine)
    return engine


def check(url: SecretStr = URL, *, demo_host: str | None = None) -> None:
    target.verify_staging(
        url,
        endpoint_id="ep-synthetic",
        database="shortcoat_staging",
        expected_revision="0005_admission_pause",
        demo_host=demo_host,
    )


def test_verified_connection_is_read_only_and_checks_original_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = fake_engine(monkeypatch)
    schema = MagicMock()
    monkeypatch.setattr(target, "check_database", schema)
    check()
    connection = engine.connect.return_value.__enter__.return_value
    statements = [str(call.args[0]) for call in connection.execute.call_args_list]
    assert statements == ["SELECT 1", "SELECT current_database()"]
    connection.exec_driver_sql.assert_any_call("SET TRANSACTION READ ONLY")
    schema.assert_called_once_with(connection, "0005_admission_pause")
    engine.dispose.assert_called_once()


@pytest.mark.parametrize(
    ("url", "code"),
    [
        (URL.get_secret_value().replace("ep-synthetic.", "ep-other."), "endpoint_mismatch"),
        (URL.get_secret_value().replace(".neon.tech", ".neon.tech.invalid"), "endpoint_mismatch"),
        (URL.get_secret_value().replace("/shortcoat_staging", "/production"), "database_mismatch"),
        (URL.get_secret_value().replace("verify-full", "require"), "certificate_verification"),
    ],
)
def test_wrong_target_or_weak_tls_never_connects(
    monkeypatch: pytest.MonkeyPatch, url: str, code: str
) -> None:
    secret = SecretStr(url)
    engine = fake_engine(monkeypatch, secret)
    with pytest.raises(ReleaseError, match=code):
        check(secret)
    engine.connect.assert_not_called()
    engine.dispose.assert_called_once()


def test_demo_target_never_connects(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = fake_engine(monkeypatch)
    with pytest.raises(ReleaseError, match="demo_target_rejected"):
        check(demo_host=str(engine.url.host))
    engine.connect.assert_not_called()


def test_unencrypted_transport_never_reaches_schema_check(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = fake_engine(monkeypatch)
    raw = engine.connect.return_value.__enter__.return_value.connection.driver_connection
    raw.pgconn.ssl_in_use = False
    schema = MagicMock()
    monkeypatch.setattr(target, "check_database", schema)
    with pytest.raises(ReleaseError, match="encrypted_connection"):
        check()
    schema.assert_not_called()
    engine.dispose.assert_called_once()


def test_raw_exception_is_not_printed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", URL.get_secret_value())
    monkeypatch.setattr(
        "sys.argv", ["check", "--endpoint-id", "ep-synthetic", "--database", "test"]
    )
    monkeypatch.setattr(target, "schema_head", lambda root: "0005_admission_pause")
    monkeypatch.setattr(
        target, "verify_staging", MagicMock(side_effect=RuntimeError("synthetic-private-canary"))
    )
    assert target.main() == 1
    output = capsys.readouterr().out
    assert "staging_database_check_failed" in output
    assert "synthetic-private-canary" not in output
    assert "postgresql://" not in output


def test_services_bind_same_configured_database(monkeypatch: pytest.MonkeyPatch) -> None:
    from matchwise_web.admin.service import AdminService
    from matchwise_web.allowance.service import AllowanceService
    from matchwise_web.auth.policy import AuthPolicy
    from matchwise_web.auth.service import AuthService
    from matchwise_web.config import WebSettings

    observed: list[SecretStr] = []
    engine = MagicMock()

    def factory(url: SecretStr) -> MagicMock:
        observed.append(url)
        return engine

    for module in ("admin.service", "allowance.service", "auth.service"):
        monkeypatch.setattr(f"matchwise_web.{module}.create_metadata_engine", factory)
    monkeypatch.setattr(AuthPolicy, "require", lambda self: None)
    settings = WebSettings.model_construct(database_url=URL, auth_mode="code", mock_mode=False)
    auth = AuthService.from_settings(lambda: settings)
    allowance = AllowanceService.from_settings(settings)
    admin = AdminService.from_settings(settings, "synthetic")
    assert auth is not None and allowance is not None and admin is not None
    assert observed == [URL, URL, URL]
    assert auth._owned_engine is allowance._owned_engine is admin._owned_engine is engine
    assert allowance.store._engine is engine
    # Construction must not log in, reserve, toggle admission or connect.
    engine.connect.assert_not_called()
    engine.begin.assert_not_called()


@pytest.mark.parametrize("mode", ["disable", "prefer", "require", "verify-full"])
def test_neon_engine_always_validates_certificate(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    from matchwise_web.db.connection import create_metadata_engine

    factory = MagicMock()
    monkeypatch.setattr("matchwise_web.db.connection.create_engine", factory)
    create_metadata_engine(SecretStr(URL.get_secret_value().replace("verify-full", mode)))
    assert factory.call_args.kwargs["connect_args"] == {
        "connect_timeout": 5,
        "sslmode": "verify-full",
        "sslrootcert": "system",
    }
    assert factory.call_args.kwargs["hide_parameters"] is True


def test_neon_engine_preserves_explicit_trusted_ca(monkeypatch: pytest.MonkeyPatch) -> None:
    from matchwise_web.db.connection import create_metadata_engine

    factory = MagicMock()
    monkeypatch.setattr("matchwise_web.db.connection.create_engine", factory)
    create_metadata_engine(SecretStr(URL.get_secret_value() + "&sslrootcert=/synthetic/ca.pem"))
    assert factory.call_args.kwargs["connect_args"]["sslrootcert"] == "/synthetic/ca.pem"
