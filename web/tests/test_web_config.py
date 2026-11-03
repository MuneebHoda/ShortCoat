"""Use explicit, synthetic configuration; never inherit a developer's credentials."""

import traceback
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from matchwise_core.config import ConfigurationError
from matchwise_core.instructions import (
    DEVELOPMENT_SPECIALTIES,
    InstructionLoadError,
    PublicSpecialty,
)
from matchwise_web import main
from matchwise_web.config import WebSettings
from pydantic import ValidationError

MOCK_ENV = {"MOCK_MODE": "true", "APP_ENV": "development", "AVATAR_MODE": "none"}
PRIVATE = "SYNTHETIC_PRIVATE_CONFIG_CANARY"
LIVE_ENV = {
    "MOCK_MODE": "false",
    "DATABASE_URL": "postgresql://synthetic:synthetic@localhost:5432/synthetic",
    "SESSION_SECRET": "synthetic-session-secret",
    "EMAIL_HASH_SECRET": "synthetic-email-hash-secret",
    "PILOT_CODE_SECRET": "synthetic-pilot-code-secret",
    "PILOT_ALLOWED_EMAILS": "student@synthetic.invalid",
    "ADMIN_EMAILS": "admin@synthetic.invalid",
    "LIVEKIT_URL": "wss://synthetic.livekit.invalid",
    "LIVEKIT_API_KEY": "synthetic-livekit-key",
    "LIVEKIT_API_SECRET": "synthetic-livekit-secret",
    "AGENT_SHARED_SECRET": "synthetic-shared-secret",
    "ANTHROPIC_API_KEY": "synthetic-anthropic-key",
}


def test_web_mock_settings_need_no_database_authentication_or_provider_keys() -> None:
    settings = WebSettings.from_environment(MOCK_ENV)
    assert settings.mock_mode is True
    assert settings.database_url is None
    assert settings.session_secret is None
    assert settings.anthropic_api_key is None
    assert settings.livekit_api_key is None


def test_nonmock_web_settings_need_only_the_selected_provider_credentials() -> None:
    settings = WebSettings.from_environment(LIVE_ENV)
    assert settings.mock_mode is False
    assert settings.llm_setup_provider == "anthropic"
    assert settings.openai_api_key is None
    assert settings.gemini_api_key is None
    assert settings.resend_api_key is None


@pytest.mark.parametrize(
    "setting",
    [
        "DATABASE_URL",
        "SESSION_SECRET",
        "EMAIL_HASH_SECRET",
        "PILOT_CODE_SECRET",
        "PILOT_ALLOWED_EMAILS",
        "ADMIN_EMAILS",
        "LIVEKIT_URL",
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
        "AGENT_SHARED_SECRET",
        "ANTHROPIC_API_KEY",
    ],
)
@pytest.mark.parametrize("value", [None, "", "   "])
def test_web_live_credentials_are_required(setting: str, value: str | None) -> None:
    env = LIVE_ENV.copy()
    if value is None:
        del env[setting]
    else:
        env[setting] = value
    with pytest.raises(ConfigurationError) as caught:
        WebSettings.from_environment(env)
    assert caught.value.setting == setting
    assert caught.value.code == "missing_required"


@pytest.mark.parametrize(
    ("setting", "value", "code"),
    [
        ("PORT", "0", "out_of_range"),
        ("PORT", "65536", "out_of_range"),
        ("PORT", "synthetic-invalid", "invalid_type"),
        ("PILOT_CODE_VERSION", "0", "out_of_range"),
        ("MAX_CONCURRENT_INTERVIEWS", "0", "out_of_range"),
        ("MAX_CONCURRENT_INTERVIEWS", "6", "out_of_range"),
        ("FREE_INTERVIEWS_PER_WINDOW", "2", "out_of_range"),
        ("FREE_WINDOW_DAYS", "31", "out_of_range"),
        ("COUNT_AFTER_MINUTES", "6", "out_of_range"),
        ("HARD_STOP_MINUTES_15", "31", "out_of_range"),
        ("HARD_STOP_MINUTES_30", "61", "out_of_range"),
        ("TARGET_MINUTES_OPTIONS", "15,15", "invalid_value"),
        ("TARGET_MINUTES_OPTIONS", "45", "invalid_value"),
        ("TARGET_MINUTES_OPTIONS", "", "invalid_value"),
        ("EYE_TRACKING_ENABLED", "unknown", "invalid_type"),
        ("AUTH_MODE", "unknown", "invalid_value"),
        ("TIMEZONE", "Synthetic/Not_A_Zone", "invalid_value"),
        ("APP_NAME", "   ", "invalid_value"),
        ("PERSONA_NAME", "\t", "invalid_value"),
        ("DATABASE_URL", "sqlite:///synthetic.db", "invalid_value"),
        ("DATABASE_URL", "postgresql://localhost:not-a-port/synthetic", "invalid_value"),
        ("DATABASE_URL", "postgresql://localhost:65536/synthetic", "invalid_value"),
        ("DATABASE_URL", "postgresql://local host/synthetic", "invalid_value"),
        ("DATABASE_URL", "postgresql://localhost/synthetic#private", "invalid_value"),
        ("LIVEKIT_URL", "https://synthetic.invalid", "invalid_value"),
        ("LIVEKIT_URL", "wss://synthetic.invalid:65536", "invalid_value"),
    ],
)
def test_web_invalid_settings_fail_with_safe_location(setting: str, value: str, code: str) -> None:
    with pytest.raises(ConfigurationError) as caught:
        WebSettings.from_environment(MOCK_ENV | {setting: value})
    assert caught.value.setting == setting
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("LLM_SETUP_PROVIDER", "openai"),
        ("LLM_SETUP_MODEL", "unknown-model"),
        ("AUTH_MODE", "email_link"),
        ("PRICE_TABLE_JSON", '{"invented_contract": 1}'),
    ],
)
def test_unverified_web_contracts_are_rejected(setting: str, value: str) -> None:
    env = LIVE_ENV | {
        "OPENAI_API_KEY": "synthetic-openai-key",
        "RESEND_API_KEY": "synthetic-resend-key",
        setting: value,
    }
    with pytest.raises(ConfigurationError) as caught:
        WebSettings.from_environment(env)
    assert caught.value.setting == setting
    assert caught.value.code == "unverified_contract"


def test_web_settings_are_frozen() -> None:
    settings = WebSettings.from_environment(MOCK_ENV)
    with pytest.raises(ValidationError):
        settings.mock_mode = False


def test_web_configuration_failure_never_displays_input_or_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    canary = "SYNTHETIC_WEB_UNKNOWN_MODEL_SECRET_CANARY"
    with pytest.raises(ConfigurationError) as caught:
        WebSettings.from_environment(
            LIVE_ENV | {"LLM_SETUP_MODEL": canary, "SESSION_SECRET": canary}
        )
    error = caught.value
    diagnostic = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    assert error.setting == "LLM_SETUP_MODEL"
    assert canary not in str(error)
    assert canary not in repr(error)
    assert canary not in diagnostic
    assert canary not in caplog.text


def test_public_config_exposes_only_reviewed_metadata_from_validated_pack() -> None:
    with TestClient(main.create_app(environ=MOCK_ENV)) as client:
        response = client.get("/api/config")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert "set-cookie" not in response.headers
    value = response.json()
    assert set(value) == {
        "appName",
        "personaName",
        "specialties",
        "styles",
        "targetMinutesOptions",
        "features",
    }
    assert value["appName"] == "Matchwise"
    assert value["personaName"] == "Dr. Morgan"
    assert value["targetMinutesOptions"] == [15, 30]
    assert value["styles"] == [
        {"id": "traditional", "name": "Traditional"},
        {"id": "behavioral", "name": "Behavioral"},
        {"id": "situational_ethics", "name": "Situational/Ethics"},
    ]
    assert value["features"] == {
        "mockMode": True,
        "eyeTrackingEnabled": True,
        "showDomainScores": True,
        "showWeightedAverage": True,
        "showGlobalRating": True,
    }
    specialties = {item["id"]: item for item in value["specialties"]}
    assert specialties["internal-medicine"] == {
        "id": "internal-medicine",
        "name": "Internal Medicine",
        "status": "active",
    }
    assert specialties["general-surgery"] == {
        "id": "general-surgery",
        "name": "General Surgery",
        "status": "coming_soon",
    }
    assert [item["id"] for item in value["specialties"] if item["status"] == "active"] == [
        "internal-medicine"
    ]
    assert all(set(item) == {"id", "name", "status"} for item in value["specialties"])


def test_public_config_applies_validated_display_settings() -> None:
    env = MOCK_ENV | {
        "APP_NAME": "Synthetic Interview",
        "PERSONA_NAME": "Synthetic Interviewer",
        "TARGET_MINUTES_OPTIONS": "30",
        "EYE_TRACKING_ENABLED": "false",
        "SHOW_DOMAIN_SCORES": "false",
        "SHOW_WEIGHTED_AVERAGE": "false",
        "SHOW_GLOBAL_RATING": "false",
    }
    with TestClient(main.create_app(environ=env)) as client:
        value = client.get("/api/config").json()

    assert value["appName"] == "Synthetic Interview"
    assert value["personaName"] == "Synthetic Interviewer"
    assert value["targetMinutesOptions"] == [30]
    assert value["features"] == {
        "mockMode": True,
        "eyeTrackingEnabled": False,
        "showDomainScores": False,
        "showWeightedAverage": False,
        "showGlobalRating": False,
    }


def test_private_settings_and_instruction_content_never_enter_config_or_logs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[tuple[Path, Sequence[str] | None]] = []

    def load(root: Path, *, enabled_specialties: Sequence[str] | None = None) -> SimpleNamespace:
        calls.append((root, enabled_specialties))
        return SimpleNamespace(
            public_specialties=(
                PublicSpecialty(id="internal-medicine", name="Synthetic Medicine", status="active"),
                PublicSpecialty(
                    id="general-surgery", name="Synthetic Surgery", status="coming_soon"
                ),
            ),
            instruction_version=PRIVATE,
            release=PRIVATE,
            runtime_files=(PRIVATE,),
            core=SimpleNamespace(interviewer=PRIVATE, evaluator=PRIVATE, questions=PRIVATE),
            specialties={"internal-medicine": SimpleNamespace(questions=PRIVATE, rubrics=PRIVATE)},
        )

    monkeypatch.setattr(main, "load_instruction_sets", load)
    env = MOCK_ENV | {
        name: PRIVATE
        for name in (
            "SESSION_SECRET",
            "EMAIL_HASH_SECRET",
            "PILOT_CODE_SECRET",
            "PILOT_ALLOWED_EMAILS",
            "ADMIN_EMAILS",
            "LIVEKIT_API_KEY",
            "LIVEKIT_API_SECRET",
            "AGENT_SHARED_SECRET",
            "ANTHROPIC_API_KEY",
            "OPENAI_API_KEY",
            "GEMINI_API_KEY",
            "RESEND_API_KEY",
        )
    }
    settings = WebSettings.from_environment(env)
    assert PRIVATE not in str(settings)
    assert PRIVATE not in repr(settings)
    assert PRIVATE not in settings.model_dump_json()
    with TestClient(main.create_app(environ=env, instruction_root=tmp_path)) as client:
        response = client.get("/api/config")

    assert response.status_code == 200
    assert calls == [(tmp_path, DEVELOPMENT_SPECIALTIES)]
    assert PRIVATE not in response.text
    assert PRIVATE not in caplog.text
    assert set(response.json()) == {
        "appName",
        "personaName",
        "specialties",
        "styles",
        "targetMinutesOptions",
        "features",
    }
    assert response.json()["specialties"] == [
        {"id": "internal-medicine", "name": "Synthetic Medicine", "status": "active"},
        {"id": "general-surgery", "name": "Synthetic Surgery", "status": "coming_soon"},
    ]


def test_invalid_instruction_pack_stops_mock_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(root: Path, *, enabled_specialties: Sequence[str] | None = None) -> SimpleNamespace:
        assert root == tmp_path
        assert enabled_specialties == DEVELOPMENT_SPECIALTIES
        raise InstructionLoadError("synthetic.yaml", "required_field", "missing_required")

    monkeypatch.setattr(main, "load_instruction_sets", fail)
    with pytest.raises(
        InstructionLoadError, match="synthetic.yaml: required_field: missing_required"
    ):
        with TestClient(main.create_app(environ=MOCK_ENV, instruction_root=tmp_path)):
            pytest.fail("Invalid instructions must prevent startup")
    assert PRIVATE not in caplog.text


def test_app_construction_defers_validation_until_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> SimpleNamespace:
        raise AssertionError("Instruction loader ran before startup")

    monkeypatch.setattr(main, "load_instruction_sets", fail)
    application = main.create_app(environ={"MOCK_MODE": "invalid"})
    assert application is not None


def test_public_config_rejects_mutation() -> None:
    with TestClient(main.create_app(environ=MOCK_ENV)) as client:
        response = client.post("/api/config", json={"mockMode": False})
    assert response.status_code == 405
