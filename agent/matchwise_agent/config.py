"""Agent settings validated without constructing or contacting vendor clients."""

import os
import re
from collections.abc import Mapping
from typing import Literal, Self
from urllib.parse import urlsplit

from matchwise_core.config import ConfigurationError, OptionalSecret, RuntimeSettings
from pydantic import Field, model_validator

# LiveKit deployment names: start and end alphanumeric; alphanumerics, "-", "_" and
# "." only; at most 63 characters (docs.livekit.io/deploy/agents/deployments, read
# 2026-11-12). LiveKit Cloud sets LIVEKIT_AGENT_DEPLOYMENT on hosted containers and
# sets it to an empty string for the reserved `production` deployment.
_DEPLOYMENT = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,61}[A-Za-z0-9])?")


class AgentSettings(RuntimeSettings):
    # Selected explicitly; never inferred from APP_ENV or other defaults (#106).
    agent_run_mode: Literal["development", "production"] = "development"
    # Redeclared without the shared minimum length: a hosted production container
    # receives an empty value from LiveKit Cloud. check_agent keeps development
    # strict (non-empty, as before) and validates the production value.
    livekit_agent_deployment: str = Field(default="shortcoat-dev", repr=False)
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
    # Worker-level engine (#174): read once at start, so rollback is a setting change
    # plus restart and running sessions keep theirs. Never from browser/room metadata.
    conversation_engine: Literal["v1", "v2"] = "v1"

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> Self:
        source = os.environ if environ is None else environ
        endpoint = source.get("AGENT_LIVEKIT_WSS_URL")
        if source.get("AGENT_RUN_MODE") != "production" or endpoint is None:
            return super().from_environment(source)
        # Cloud credentials must stay on LiveKit even when the injected URL is unusable.
        try:
            url = urlsplit(endpoint)
            is_project_endpoint = url.scheme == "wss" and (url.hostname or "").endswith(
                ".livekit.cloud"
            )
        except ValueError:
            is_project_endpoint = False
        if not is_project_endpoint:
            raise ConfigurationError("AGENT_LIVEKIT_WSS_URL", "invalid_value")
        return super().from_environment({**source, "LIVEKIT_URL": endpoint})

    @model_validator(mode="after")
    def check_agent(self) -> Self:
        if (
            self.conversation_engine == "v2"
            and self.app_env == "production"
            and self.agent_run_mode != "production"
        ):
            raise ConfigurationError("AGENT_RUN_MODE", "unsafe_mode")
        if self.agent_run_mode == "production":
            # Production is only the hosted, audio-only, non-mock interview worker.
            if self.app_env != "production":
                raise ConfigurationError("AGENT_RUN_MODE", "unsafe_mode")
            if self.mock_mode:
                raise ConfigurationError("MOCK_MODE", "unsafe_mode")
            if self.dev_audio_enabled:
                raise ConfigurationError("DEV_AUDIO_ENABLED", "unsafe_mode")
            if self.avatar_mode != "none":
                raise ConfigurationError("AVATAR_MODE", "unverified_contract")
            if self.livekit_agent_deployment and not _DEPLOYMENT.fullmatch(
                self.livekit_agent_deployment
            ):
                raise ConfigurationError("LIVEKIT_AGENT_DEPLOYMENT", "invalid_value")
        elif not self.livekit_agent_deployment:
            raise ConfigurationError("LIVEKIT_AGENT_DEPLOYMENT", "invalid_value")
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
