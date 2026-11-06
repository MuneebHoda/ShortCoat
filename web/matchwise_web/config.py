"""Web settings, including policy constants rather than authentication behavior."""

from typing import Literal, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from matchwise_core.config import ConfigurationError, OptionalSecret, RuntimeSettings
from pydantic import Field, field_validator, model_validator


class WebSettings(RuntimeSettings):
    app_name: str = Field(default="Matchwise", min_length=1, repr=False)
    persona_name: str = Field(default="Dr. Morgan", min_length=1, repr=False)
    port: int = Field(default=5000, ge=1, le=65535)
    database_url: OptionalSecret = Field(default=None, repr=False)
    session_secret: OptionalSecret = Field(default=None, repr=False)
    email_hash_secret: OptionalSecret = Field(default=None, repr=False)
    pilot_code_secret: OptionalSecret = Field(default=None, repr=False)
    pilot_code_version: int = Field(default=1, ge=1)
    pilot_allowed_emails: OptionalSecret = Field(default=None, repr=False)
    admin_emails: OptionalSecret = Field(default=None, repr=False)
    auth_mode: Literal["code", "email_link"] = "code"
    allowed_email_domains: OptionalSecret = Field(default=None, repr=False)
    resend_api_key: OptionalSecret = Field(default=None, repr=False)
    email_from: OptionalSecret = Field(default=None, repr=False)
    llm_setup_provider: str = Field(default="anthropic", min_length=1, repr=False)
    llm_setup_model: str = Field(default="claude-haiku-5-5", min_length=1, repr=False)
    setup_planner_enabled: bool = False
    llm_report_provider: str = Field(default="anthropic", min_length=1, repr=False)
    llm_report_model: str = Field(default="claude-sonnet-5-5", min_length=1, repr=False)
    show_domain_scores: bool = True
    show_weighted_average: bool = True
    show_global_rating: bool = True
    free_interviews_per_window: int = Field(default=1, ge=1, le=1)
    free_window_days: int = Field(default=30, ge=30, le=30)
    count_after_minutes: int = Field(default=5, ge=5, le=5)
    target_minutes_options: tuple[Literal[15, 30], ...] = Field(
        default=(15, 30), min_length=1, max_length=2
    )
    hard_stop_minutes_15: int = Field(default=30, ge=30, le=30)
    hard_stop_minutes_30: int = Field(default=60, ge=60, le=60)
    max_concurrent_interviews: int = Field(default=5, ge=1, le=5)
    eye_tracking_enabled: bool = True
    price_table_json: OptionalSecret = Field(default=None, repr=False)
    timezone: str = Field(default="America/Chicago", repr=False)

    @field_validator("app_name", "persona_name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("empty display name")
        return value

    @field_validator("target_minutes_options", mode="before")
    @classmethod
    def parse_minutes(cls, value: object) -> object:
        if isinstance(value, str):
            try:
                return tuple(int(item.strip()) for item in value.split(","))
            except ValueError:
                raise ValueError("invalid length list") from None
        return value

    @field_validator("target_minutes_options")
    @classmethod
    def unique_minutes(cls, value: tuple[Literal[15, 30], ...]) -> tuple[Literal[15, 30], ...]:
        if len(value) != len(set(value)):
            raise ValueError("duplicate interview length")
        return value

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("invalid timezone") from None
        return value

    @model_validator(mode="after")
    def check_web(self) -> Self:
        if self.setup_planner_enabled:
            self.require("anthropic_api_key")
            self.check_llm("setup", "claude-haiku-5-5")
        if self.price_table_json is not None:
            # No machine-readable cost-table contract exists yet; issue #40 owns it.
            raise ConfigurationError("PRICE_TABLE_JSON", "unverified_contract")
        if self.database_url is not None:
            valid = False
            try:
                url = urlsplit(self.database_url.get_secret_value())
                valid = bool(
                    url.scheme in {"postgres", "postgresql"}
                    and url.hostname
                    and url.path.strip("/")
                    and (url.port is None or 1 <= url.port <= 65535)
                    and not url.fragment
                    and not any(char.isspace() for char in self.database_url.get_secret_value())
                )
            except ValueError:
                pass
            if not valid:
                raise ConfigurationError("DATABASE_URL", "invalid_value")
        if self.dev_audio_enabled:
            self.require("livekit_url", "livekit_api_key", "livekit_api_secret")
        elif not self.mock_mode:
            if self.auth_mode != "code":
                raise ConfigurationError("AUTH_MODE", "unverified_contract")
            self.require(
                "database_url",
                "session_secret",
                "email_hash_secret",
                "pilot_code_secret",
                "pilot_allowed_emails",
                "admin_emails",
                "livekit_url",
                "livekit_api_key",
                "livekit_api_secret",
                "agent_shared_secret",
                "anthropic_api_key",
            )
            self.check_llm("setup", "claude-haiku-5-5")
        return self
