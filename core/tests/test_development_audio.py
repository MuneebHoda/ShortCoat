"""Development dispatch and opt-in are separate from the future student workflow."""

import traceback
from uuid import UUID

import pytest
from matchwise_core.config import ConfigurationError, RuntimeSettings
from matchwise_core.development_audio import DevelopmentDispatch, InvalidDevelopmentDispatch
from pydantic import ValidationError


def test_dispatch_contains_only_a_unique_opaque_identifier() -> None:
    first, second = DevelopmentDispatch.create(), DevelopmentDispatch.create()
    assert first.interview_id != second.interview_id
    assert isinstance(first.interview_id, UUID)
    assert first.interview_id.version == 4
    assert first.room_name == f"mw-{first.interview_id}"
    assert first.participant_identity == f"student-{first.interview_id}"
    assert DevelopmentDispatch.from_json(first.model_dump_json(by_alias=True)) == first
    assert set(first.model_dump(by_alias=True)) == {"interviewId"}
    with pytest.raises(ValidationError):
        first.interview_id = second.interview_id


@pytest.mark.parametrize(
    "raw",
    [
        "SYNTHETIC_PRIVATE_DISPATCH_CANARY",
        '"SYNTHETIC_PRIVATE_DISPATCH_CANARY"',
        '{"interviewId":"SYNTHETIC_PRIVATE_DISPATCH_CANARY"}',
        '{"interviewId":"00000000-0000-0000-0000-000000000000"}',
        '{"ticket":"SYNTHETIC_PRIVATE_DISPATCH_CANARY"}',
        '{"interviewId":"fdbf975c-84ef-4fb1-9c42-b377d2819fbd","context":"SYNTHETIC_PRIVATE_DISPATCH_CANARY"}',
        "[]",
        "{}",
    ],
)
def test_dispatch_rejects_invalid_or_expanded_metadata_safely(raw: str) -> None:
    with pytest.raises(InvalidDevelopmentDispatch) as caught:
        DevelopmentDispatch.from_json(raw)
    assert str(caught.value) == "development_dispatch: invalid_metadata"
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    assert "SYNTHETIC_PRIVATE_DISPATCH_CANARY" not in "".join(
        traceback.format_exception(caught.value)
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"APP_ENV": "production"},
        {"MOCK_MODE": "true"},
        {"LIVEKIT_AGENT_DEPLOYMENT": "production"},
        {"LIVEKIT_AGENT_DEPLOYMENT": "prod"},
        {"LIVEKIT_AGENT_DEPLOYMENT": " "},
        {"LIVEKIT_AGENT_DEPLOYMENT": " shortcoat-dev"},
    ],
)
def test_development_opt_in_rejects_unsafe_modes(overrides: dict[str, str]) -> None:
    env = {"DEV_AUDIO_ENABLED": "true", "MOCK_MODE": "false", **overrides}
    with pytest.raises(ConfigurationError):
        RuntimeSettings.from_environment(env)


def test_development_opt_in_is_default_off_and_separate_from_mock_mode() -> None:
    assert RuntimeSettings.from_environment({}).dev_audio_enabled is False
    settings = RuntimeSettings.from_environment(
        {"DEV_AUDIO_ENABLED": "true", "MOCK_MODE": "false", "APP_ENV": "development"}
    )
    assert settings.dev_audio_enabled
    assert settings.livekit_agent_deployment == "shortcoat-dev"
