"""Agent settings validated without constructing or contacting vendor clients."""

from typing import Literal, Self

from matchwise_core.config import ConfigurationError, OptionalSecret, RuntimeSettings
from pydantic import Field, model_validator


class AgentSettings(RuntimeSettings):
    web_api_base_url: OptionalSecret = Field(default=None, repr=False)
    soniox_api_key: OptionalSecret = Field(default=None, repr=False)
    soniox_stt_model: str = Field(default="stt-rt-v6", min_length=1, repr=False)
    soniox_tts_model: str = Field(default="tts-rt-v2", min_length=1, repr=False)
    soniox_tts_voice: OptionalSecret = Field(default=None, repr=False)
    llm_live_provider: str = Field(default="anthropic", min_length=1, repr=False)
    llm_live_model: str = Field(default="claude-haiku-5-5", min_length=1, repr=False)
    llm_report_provider: str = Field(default="anthropic", min_length=1, repr=False)
    llm_report_model: str = Field(default="claude-sonnet-5-5", min_length=1, repr=False)
    avatar_mode: Literal["boston_health_ai", "none"] = "none"
    boston_health_ai_api_key: OptionalSecret = Field(default=None, repr=False)
    boston_health_ai_avatar_id: OptionalSecret = Field(default=None, repr=False)
    endpointing_mode: Literal["dynamic"] = "dynamic"
    endpointing_min_delay: float = Field(default=0.6, gt=0, le=10, allow_inf_nan=False)
    endpointing_max_delay: float = Field(default=10.0, gt=0, le=10, allow_inf_nan=False)
    no_answer_nudge_seconds: float = Field(default=20, gt=0, allow_inf_nan=False)
    ack_probability: float = Field(default=0.3, ge=0, le=1, allow_inf_nan=False)
    report_delivery_timeout_seconds: float = Field(default=180, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_agent(self) -> Self:
        schemes = ("https",) if self.app_env == "production" else ("http", "https")
        self.check_url("web_api_base_url", schemes)
        if self.endpointing_min_delay > self.endpointing_max_delay:
            raise ConfigurationError("ENDPOINTING_MIN_DELAY", "inconsistent_range")
        if not self.mock_mode:
            if self.avatar_mode != "none":
                raise ConfigurationError("AVATAR_MODE", "unverified_contract")
            self.require(
                "livekit_url",
                "livekit_api_key",
                "livekit_api_secret",
                "soniox_api_key",
                "soniox_tts_voice",
                "anthropic_api_key",
            )
            if not self.dev_audio_enabled:
                self.require("agent_shared_secret", "web_api_base_url")
            self.check_llm("live", "claude-haiku-5-5")
            self.check_llm("report", "claude-sonnet-5-5")
            if self.soniox_stt_model not in {"stt-rt-v5", "stt-rt-v6"}:
                raise ConfigurationError("SONIOX_STT_MODEL", "unverified_contract")
            if self.soniox_tts_model != "tts-rt-v2":
                raise ConfigurationError("SONIOX_TTS_MODEL", "unverified_contract")
            assert self.soniox_tts_voice is not None
            if self.soniox_tts_voice.get_secret_value() not in {"Adrian", "Daniel"}:
                raise ConfigurationError("SONIOX_TTS_VOICE", "unverified_contract")
        return self
