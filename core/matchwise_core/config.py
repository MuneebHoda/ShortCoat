"""Shared, server-only settings with explicit environment input and safe errors."""

import os
from collections.abc import Mapping
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)


class ConfigurationError(ValueError):
    """A setting name and fixed code; never retain environment values or causes."""

    def __init__(self, setting: str, code: str) -> None:
        self.setting = setting
        self.code = code
        super().__init__(f"{setting}: {code}")


def _empty_to_none(value: object) -> object:
    text = value.get_secret_value() if isinstance(value, SecretStr) else value
    return None if isinstance(text, str) and not text.strip() else value


OptionalSecret = Annotated[SecretStr | None, BeforeValidator(_empty_to_none)]


class RuntimeSettings(BaseModel):
    """Use from_environment; it reads declared names only and never loads .env files."""

    model_config = ConfigDict(
        alias_generator=str.upper,
        validate_by_name=True,
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
        validate_default=True,
    )

    app_env: Literal["development", "production"] = "development"
    mock_mode: bool = False
    dev_audio_enabled: bool = False
    livekit_url: OptionalSecret = Field(default=None, repr=False)
    livekit_api_key: OptionalSecret = Field(default=None, repr=False)
    livekit_api_secret: OptionalSecret = Field(default=None, repr=False)
    livekit_agent_name: str = Field(default="matchwise-interviewer", min_length=1, repr=False)
    livekit_agent_deployment: str = Field(default="shortcoat-dev", min_length=1, repr=False)
    agent_shared_secret: OptionalSecret = Field(default=None, repr=False)
    anthropic_api_key: OptionalSecret = Field(default=None, repr=False)
    openai_api_key: OptionalSecret = Field(default=None, repr=False)
    gemini_api_key: OptionalSecret = Field(default=None, repr=False)

    @field_validator("livekit_agent_name")
    @classmethod
    def nonempty_agent_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("empty dispatch name")
        return value

    def __init__(self, **data: Any) -> None:
        failure: ConfigurationError | None = None
        try:
            super().__init__(**data)
        except ValidationError as error:
            detail = error.errors(include_input=False, include_url=False)[0]
            location = detail["loc"][0] if detail["loc"] else None
            fields = type(self).model_fields
            names = {name: field.alias or name for name, field in fields.items()}
            names.update({alias: alias for alias in tuple(names.values())})
            setting = (
                names.get(location, "CONFIGURATION")
                if isinstance(location, str)
                else "CONFIGURATION"
            )
            error_type = detail["type"]
            code = (
                "missing_required"
                if error_type == "missing"
                else "out_of_range"
                if error_type
                in {"greater_than", "greater_than_equal", "less_than", "less_than_equal"}
                else "invalid_type"
                if error_type.endswith(("_type", "_parsing"))
                else "invalid_value"
            )
            validator_error = detail.get("ctx", {}).get("error")
            if isinstance(validator_error, ConfigurationError):
                setting, code = validator_error.setting, validator_error.code
            failure = ConfigurationError(setting, code)
        # Raising outside the handler also avoids retaining a raw validation cause.
        if failure is not None:
            raise failure

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> Self:
        source = os.environ if environ is None else environ
        values = {
            alias: source[alias]
            for name, field in cls.model_fields.items()
            if (alias := field.alias or name) in source
        }
        return cls(**values)

    def require(self, *names: str) -> None:
        for name in names:
            if getattr(self, name) is None:
                raise ConfigurationError(name.upper(), "missing_required")

    def check_url(self, name: str, schemes: tuple[str, ...]) -> None:
        value: SecretStr | None = getattr(self, name)
        if value is None:
            return
        valid = False
        try:
            url = urlsplit(value.get_secret_value())
            valid = bool(
                url.scheme in schemes
                and url.hostname
                and not any(char.isspace() for char in value.get_secret_value())
                and (url.port is None or 1 <= url.port <= 65535)
                and not url.username
                and not url.password
                and not url.query
                and not url.fragment
            )
        except ValueError:
            pass
        if not valid:
            raise ConfigurationError(name.upper(), "invalid_value")

    def check_llm(self, purpose: str, model: str) -> None:
        if getattr(self, f"llm_{purpose}_provider") != "anthropic":
            raise ConfigurationError(f"LLM_{purpose.upper()}_PROVIDER", "unverified_contract")
        if getattr(self, f"llm_{purpose}_model") != model:
            raise ConfigurationError(f"LLM_{purpose.upper()}_MODEL", "unverified_contract")

    @model_validator(mode="after")
    def check_runtime(self) -> Self:
        if self.app_env == "production" and self.mock_mode:
            raise ConfigurationError("MOCK_MODE", "unsafe_mode")
        if self.dev_audio_enabled:
            if self.app_env != "development" or self.mock_mode:
                raise ConfigurationError("DEV_AUDIO_ENABLED", "unsafe_mode")
            if (
                not self.livekit_agent_deployment.strip()
                or self.livekit_agent_deployment.lower().strip() in {"production", "prod"}
                or self.livekit_agent_deployment != self.livekit_agent_deployment.strip()
            ):
                raise ConfigurationError("LIVEKIT_AGENT_DEPLOYMENT", "unsafe_mode")
        schemes = ("wss",) if self.app_env == "production" else ("ws", "wss")
        self.check_url("livekit_url", schemes)
        return self
