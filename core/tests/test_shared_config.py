"""Shared runtime settings reject unsafe inputs without displaying their values."""

import traceback

import pytest
from matchwise_core.config import ConfigurationError, RuntimeSettings
from pydantic import ValidationError


def test_shared_defaults_are_live_development() -> None:
    settings = RuntimeSettings.from_environment({})
    assert settings.app_env == "development"
    assert settings.mock_mode is False


def test_explicit_mapping_ignores_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("MOCK_MODE", "not-a-boolean")
    settings = RuntimeSettings.from_environment({"MOCK_MODE": "true"})
    assert settings.app_env == "development"
    assert settings.mock_mode is True


def test_unrelated_process_variables_are_not_configuration() -> None:
    settings = RuntimeSettings.from_environment({"MOCK_MODE": "true", "PATH": "/synthetic/bin"})
    assert settings.mock_mode is True


@pytest.mark.parametrize("value", ["", "yes-please", "2"])
def test_invalid_boolean_is_rejected(value: str) -> None:
    with pytest.raises(ConfigurationError) as caught:
        RuntimeSettings.from_environment({"MOCK_MODE": value})
    assert caught.value.setting == "MOCK_MODE"
    assert caught.value.code == "invalid_type"


def test_production_mock_mode_is_rejected() -> None:
    with pytest.raises(ConfigurationError) as caught:
        RuntimeSettings.from_environment({"APP_ENV": "production", "MOCK_MODE": "true"})
    assert caught.value.setting == "MOCK_MODE"
    assert caught.value.code == "unsafe_mode"


def test_runtime_settings_are_immutable() -> None:
    settings = RuntimeSettings.from_environment({"MOCK_MODE": "true"})
    with pytest.raises(ValidationError):
        settings.mock_mode = False


@pytest.mark.parametrize("setting", ["APP_ENV", "MOCK_MODE"])
def test_invalid_setting_value_is_absent_from_error_and_traceback(setting: str) -> None:
    canary = "SYNTHETIC_SECRET_VALUE_NOT_A_CONFIGURATION_OPTION"
    with pytest.raises(ConfigurationError) as caught:
        RuntimeSettings.from_environment({"MOCK_MODE": "true", setting: canary})
    error = caught.value
    assert error.setting == setting
    assert error.code in {"invalid_type", "invalid_value"}
    diagnostic = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    assert canary not in str(error)
    assert canary not in repr(error)
    assert canary not in diagnostic


def test_unknown_field_name_and_value_are_absent_from_diagnostics() -> None:
    canary = "SYNTHETIC_UNKNOWN_SECRET_FIELD"
    with pytest.raises(ConfigurationError) as caught:
        RuntimeSettings(**{canary: canary})
    error = caught.value
    assert error.setting == "CONFIGURATION"
    diagnostic = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    assert canary not in str(error)
    assert canary not in repr(error)
    assert canary not in diagnostic


def test_shared_secret_values_are_masked_in_settings() -> None:
    canary = "SYNTHETIC_SECRET_CREDENTIAL_CANARY"
    settings = RuntimeSettings.from_environment(
        {
            "LIVEKIT_URL": f"wss://{canary}.invalid",
            "LIVEKIT_API_KEY": canary,
            "LIVEKIT_API_SECRET": canary,
            "AGENT_SHARED_SECRET": canary,
            "ANTHROPIC_API_KEY": canary,
            "OPENAI_API_KEY": canary,
            "GEMINI_API_KEY": canary,
        }
    )
    assert canary not in str(settings)
    assert canary not in repr(settings)
    assert canary not in settings.model_dump_json()
