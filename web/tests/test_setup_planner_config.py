"""Real-provider wiring is an explicit server-only opt-in, without inference."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from live_fixtures import make_instructions
from matchwise_core.config import ConfigurationError
from matchwise_core.llm import Gateway, GatewayError, MockProvider, ModelConfig, ModelSpec
from matchwise_core.llm.setup import SetupPlanner
from matchwise_web import main
from matchwise_web.config import WebSettings
from matchwise_web.cv.planner import build_setup_planner

_ENV = {"MOCK_MODE": "true"}


def test_no_provider_configuration_or_network_needed_when_disabled(tmp_path: Path) -> None:
    settings = WebSettings.from_environment(_ENV)
    assert not settings.setup_planner_enabled
    assert build_setup_planner(settings, make_instructions(tmp_path)) is None
    with TestClient(main.create_app(environ=_ENV)) as client:
        assert client.get("/api/health").status_code == 200
        assert "setup" not in client.get("/api/config").json()


@pytest.mark.parametrize(
    ("extra", "setting"),
    [
        ({}, "ANTHROPIC_API_KEY"),
        ({"ANTHROPIC_API_KEY": "synthetic", "LLM_SETUP_PROVIDER": "unknown"}, "LLM_SETUP_PROVIDER"),
        ({"ANTHROPIC_API_KEY": "synthetic", "LLM_SETUP_MODEL": "unknown"}, "LLM_SETUP_MODEL"),
    ],
)
def test_explicit_opt_in_fails_closed_for_absent_or_unsupported_config(
    extra: dict[str, str],
    setting: str,
) -> None:
    with pytest.raises(ConfigurationError) as caught:
        WebSettings.from_environment(_ENV | {"SETUP_PLANNER_ENABLED": "true"} | extra)
    assert caught.value.setting == setting


def test_setup_and_report_settings_are_independent_without_activating_reports(
    tmp_path: Path,
) -> None:
    settings = WebSettings.from_environment(_ENV | {"LLM_REPORT_MODEL": "future-unverified"})
    assert settings.llm_setup_model == "claude-haiku-5-5"
    assert settings.llm_report_model == "future-unverified"
    assert build_setup_planner(settings, make_instructions(tmp_path)) is None


def test_configured_planner_client_is_constructible_without_live_inference(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS", raising=False)
    settings = WebSettings.from_environment(
        _ENV | {"SETUP_PLANNER_ENABLED": "true", "ANTHROPIC_API_KEY": "synthetic-not-live"}
    )
    planner = build_setup_planner(settings, make_instructions(tmp_path))
    assert isinstance(planner, SetupPlanner)
    asyncio.run(planner.aclose())


def test_app_shutdown_closes_its_planner_after_cv_work(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    provider = MockProvider([])
    planner = SetupPlanner(
        Gateway(
            providers={"test": provider},
            models=ModelConfig(ModelSpec("test", "setup"), ModelSpec("test", "report")),
        ),
        make_instructions(tmp_path),
    )
    monkeypatch.setattr(main, "build_setup_planner", lambda settings, instructions: planner)
    with TestClient(main.create_app(environ=_ENV)) as client:
        assert client.get("/api/health").status_code == 200
        assert not provider.closed
    assert provider.closed


def test_provider_startup_failure_closes_already_owned_dependencies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth, allowance, interview = Mock(), Mock(), Mock()
    allowance.aclose, interview.aclose = AsyncMock(), AsyncMock()

    def unavailable(*args: object) -> None:
        raise GatewayError("configuration")

    monkeypatch.setattr(main, "build_setup_planner", unavailable)
    app = main.create_app(
        environ=_ENV,
        auth_service_factory=lambda settings: auth,
        allowance_service_factory=lambda settings: allowance,
        interview_service_factory=lambda settings, instructions: interview,
    )
    with pytest.raises(GatewayError, match="llm: configuration"), TestClient(app):
        pass
    interview.aclose.assert_awaited_once()
    allowance.aclose.assert_awaited_once()
    auth.close.assert_called_once()
