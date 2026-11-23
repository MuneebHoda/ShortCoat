"""Validate synthetic agent settings without constructing any vendor clients."""

import traceback

import pytest
from matchwise_agent.config import AgentSettings
from matchwise_core.config import ConfigurationError
from matchwise_web.config import WebSettings
from pydantic import ValidationError

MOCK_ENV = {"MOCK_MODE": "true", "AVATAR_MODE": "none"}
LIVE_ENV = {
    "MOCK_MODE": "false",
    "AVATAR_MODE": "none",
    "LIVEKIT_URL": "wss://synthetic.livekit.invalid",
    "LIVEKIT_API_KEY": "synthetic-livekit-key",
    "LIVEKIT_API_SECRET": "synthetic-livekit-secret",
    "AGENT_SHARED_SECRET": "synthetic-shared-secret",
    "WEB_API_BASE_URL": "https://synthetic.invalid",
    "SONIOX_API_KEY": "synthetic-soniox-key",
    "SONIOX_TTS_VOICE": "Adrian",
    "ANTHROPIC_API_KEY": "synthetic-anthropic-key",
}


def test_agent_mock_audio_only_needs_no_provider_or_web_credentials() -> None:
    settings = AgentSettings.from_environment(MOCK_ENV)
    assert settings.mock_mode is True
    assert settings.avatar_mode == "none"
    assert settings.soniox_stt_model == "stt-rt-v6"
    assert settings.soniox_tts_model == "tts-rt-v2"
    assert settings.livekit_api_key is None
    assert settings.soniox_api_key is None
    assert settings.anthropic_api_key is None
    assert settings.boston_health_ai_api_key is None
    assert settings.boston_health_ai_avatar_id is None


def test_nonmock_audio_settings_do_not_need_unused_provider_or_boston_credentials() -> None:
    settings = AgentSettings.from_environment(LIVE_ENV)
    assert settings.mock_mode is False
    assert settings.avatar_mode == "none"
    assert settings.openai_api_key is None
    assert settings.gemini_api_key is None
    assert settings.boston_health_ai_api_key is None
    assert settings.boston_health_ai_avatar_id is None


def test_agent_and_web_share_the_configured_dispatch_target() -> None:
    env = MOCK_ENV | {"LIVEKIT_AGENT_NAME": "synthetic-interviewer"}
    assert AgentSettings.from_environment(env).livekit_agent_name == "synthetic-interviewer"
    assert WebSettings.from_environment(env).livekit_agent_name == "synthetic-interviewer"


def test_agent_dispatch_target_cannot_be_blank() -> None:
    with pytest.raises(ConfigurationError) as caught:
        AgentSettings.from_environment(MOCK_ENV | {"LIVEKIT_AGENT_NAME": " "})
    assert caught.value.setting == "LIVEKIT_AGENT_NAME"
    assert caught.value.code == "invalid_value"


@pytest.mark.parametrize(
    "setting",
    [
        "LIVEKIT_URL",
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
        "AGENT_SHARED_SECRET",
        "WEB_API_BASE_URL",
        "SONIOX_API_KEY",
        "SONIOX_TTS_VOICE",
        "ANTHROPIC_API_KEY",
    ],
)
@pytest.mark.parametrize("value", [None, "", "   "])
def test_agent_live_credentials_are_required(setting: str, value: str | None) -> None:
    env = LIVE_ENV.copy()
    if value is None:
        del env[setting]
    else:
        env[setting] = value
    with pytest.raises(ConfigurationError) as caught:
        AgentSettings.from_environment(env)
    assert caught.value.setting == setting
    assert caught.value.code == "missing_required"


@pytest.mark.parametrize(
    ("setting", "value", "code"),
    [
        ("AVATAR_MODE", "unknown", "invalid_value"),
        ("ENDPOINTING_MODE", "unknown", "invalid_value"),
        ("ENDPOINTING_MIN_DELAY", "0", "out_of_range"),
        ("ENDPOINTING_MAX_DELAY", "11", "out_of_range"),
        ("ENDPOINTING_MIN_DELAY", "not-a-number", "invalid_type"),
        ("NO_ANSWER_NUDGE_SECONDS", "0", "out_of_range"),
        ("REPORT_DELIVERY_TIMEOUT_SECONDS", "-1", "out_of_range"),
        ("ACK_PROBABILITY", "-0.01", "out_of_range"),
        ("ACK_PROBABILITY", "1.01", "out_of_range"),
        ("ACK_PROBABILITY", "nan", "invalid_value"),
        ("ENDPOINTING_MAX_DELAY", "inf", "invalid_value"),
        ("WEB_API_BASE_URL", "file:///synthetic", "invalid_value"),
        ("WEB_API_BASE_URL", "https://user:secret@synthetic.invalid", "invalid_value"),
        ("WEB_API_BASE_URL", "https://synthetic.invalid?secret=synthetic", "invalid_value"),
    ],
)
def test_agent_invalid_settings_fail_with_safe_location(
    setting: str, value: str, code: str
) -> None:
    with pytest.raises(ConfigurationError) as caught:
        AgentSettings.from_environment(MOCK_ENV | {setting: value})
    assert caught.value.setting == setting
    assert caught.value.code == code


def test_endpointing_minimum_cannot_exceed_maximum() -> None:
    with pytest.raises(ConfigurationError) as caught:
        AgentSettings.from_environment(
            MOCK_ENV | {"ENDPOINTING_MIN_DELAY": "2", "ENDPOINTING_MAX_DELAY": "1"}
        )
    assert caught.value.setting == "ENDPOINTING_MIN_DELAY"
    assert caught.value.code == "inconsistent_range"


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("LLM_LIVE_PROVIDER", "openai"),
        ("LLM_REPORT_PROVIDER", "gemini"),
        ("LLM_LIVE_MODEL", "unknown-live-model"),
        ("LLM_REPORT_MODEL", "unknown-report-model"),
        ("SONIOX_STT_MODEL", "unknown-stt"),
        ("SONIOX_TTS_MODEL", "tts-rt-v1-preview"),
        ("SONIOX_TTS_VOICE", "unknown-voice"),
        ("AVATAR_MODE", "boston_health_ai"),
    ],
)
def test_unverified_live_contracts_fail_even_with_synthetic_credentials(
    setting: str, value: str
) -> None:
    env = LIVE_ENV | {
        "OPENAI_API_KEY": "synthetic-openai-key",
        "GEMINI_API_KEY": "synthetic-gemini-key",
        "BOSTON_HEALTH_AI_API_KEY": "synthetic-boston-key",
        "BOSTON_HEALTH_AI_AVATAR_ID": "synthetic-avatar",
        setting: value,
    }
    with pytest.raises(ConfigurationError) as caught:
        AgentSettings.from_environment(env)
    assert caught.value.setting == setting
    assert caught.value.code == "unverified_contract"


@pytest.mark.parametrize("stt_model", ["stt-rt-v5", "stt-rt-v6"])
def test_documented_soniox_stt_identifiers_are_accepted(stt_model: str) -> None:
    settings = AgentSettings.from_environment(LIVE_ENV | {"SONIOX_STT_MODEL": stt_model})
    assert settings.soniox_stt_model == stt_model


@pytest.mark.parametrize("voice", ["Adrian", "Daniel"])
def test_documented_soniox_voice_examples_are_accepted(voice: str) -> None:
    settings = AgentSettings.from_environment(LIVE_ENV | {"SONIOX_TTS_VOICE": voice})
    assert settings.soniox_tts_voice is not None


def test_production_agent_disallows_insecure_urls() -> None:
    for setting, value in (
        ("LIVEKIT_URL", "ws://synthetic.invalid"),
        ("WEB_API_BASE_URL", "http://synthetic.invalid"),
    ):
        with pytest.raises(ConfigurationError) as caught:
            AgentSettings.from_environment(LIVE_ENV | {"APP_ENV": "production", setting: value})
        assert caught.value.setting == setting
        assert caught.value.code == "invalid_value"


def test_agent_secret_settings_are_masked_and_frozen() -> None:
    canary = "SYNTHETIC_AGENT_SECRET_CANARY"
    settings = AgentSettings.from_environment(
        MOCK_ENV
        | {
            "SONIOX_API_KEY": canary,
            "SONIOX_TTS_VOICE": canary,
            "BOSTON_HEALTH_AI_API_KEY": canary,
            "BOSTON_HEALTH_AI_AVATAR_ID": canary,
            "AGENT_SHARED_SECRET": canary,
        }
    )
    assert canary not in str(settings)
    assert canary not in repr(settings)
    assert canary not in settings.model_dump_json()
    with pytest.raises(ValidationError):
        settings.avatar_mode = "boston_health_ai"


def test_agent_configuration_failure_never_includes_supplied_secret_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    canary = "SYNTHETIC_SECRET_UNKNOWN_MODEL"
    with pytest.raises(ConfigurationError) as caught:
        AgentSettings.from_environment(LIVE_ENV | {"LLM_LIVE_MODEL": canary})
    error = caught.value
    diagnostic = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    assert error.setting == "LLM_LIVE_MODEL"
    assert canary not in str(error)
    assert canary not in repr(error)
    assert canary not in diagnostic
    assert canary not in caplog.text


def test_conversation_engine_defaults_to_v1_and_only_accepts_known_values() -> None:
    # #174: a missing setting is today's launch; nothing but an exact value enables v2.
    assert AgentSettings.from_environment(MOCK_ENV).conversation_engine == "v1"
    for value in ("v1", "v2"):
        settings = AgentSettings.from_environment(MOCK_ENV | {"CONVERSATION_ENGINE": value})
        assert settings.conversation_engine == value
    for value in ("V2", "v3", "2", " v2", "true"):
        with pytest.raises(ConfigurationError) as caught:
            AgentSettings.from_environment(MOCK_ENV | {"CONVERSATION_ENGINE": value})
        assert (caught.value.setting, caught.value.code) == ("CONVERSATION_ENGINE", "invalid_value")
    settings = AgentSettings.from_environment(MOCK_ENV)
    with pytest.raises(ValidationError):
        settings.conversation_engine = "v2"


@pytest.mark.parametrize("run_mode", ["development", "production"])
def test_production_refuses_v2_without_a_separate_release_change(run_mode: str) -> None:
    env = LIVE_ENV | {
        "APP_ENV": "production",
        "AGENT_RUN_MODE": run_mode,
        "CONVERSATION_ENGINE": "v2",
    }
    with pytest.raises(ConfigurationError) as caught:
        AgentSettings.from_environment(env)
    assert (caught.value.setting, caught.value.code) == ("CONVERSATION_ENGINE", "unsafe_mode")
    production = AgentSettings.from_environment(env | {"CONVERSATION_ENGINE": "v1"})
    assert production.conversation_engine == "v1"
