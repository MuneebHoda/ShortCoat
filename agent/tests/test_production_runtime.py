"""Production worker run mode (#106): synthetic settings, fake server, no network."""

import asyncio
import os
import signal
import socket
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from livekit.agents import AgentServer
from livekit.plugins import soniox
from matchwise_agent import main, runtime
from matchwise_agent.config import AgentSettings
from matchwise_core.config import ConfigurationError
from matchwise_core.instructions import (
    DEVELOPMENT_SPECIALTIES,
    PRODUCTION_SPECIALTIES,
    InstructionLoadError,
)

ROOT = Path(__file__).parents[2]
PRIVATE = "SYNTHETIC_PRODUCTION_SECRET_NEVER_PRINTED"
PRODUCTION_ENV = {
    "APP_ENV": "production",
    "AGENT_RUN_MODE": "production",
    "MOCK_MODE": "false",
    "DEV_AUDIO_ENABLED": "false",
    "AVATAR_MODE": "none",
    "LIVEKIT_URL": "wss://synthetic.livekit.invalid",
    "LIVEKIT_API_KEY": "synthetic-livekit-key",
    "LIVEKIT_API_SECRET": PRIVATE,
    "LIVEKIT_AGENT_NAME": "matchwise-interviewer",
    "AGENT_SHARED_SECRET": "synthetic-shared-secret",
    "WEB_API_BASE_URL": "https://synthetic.invalid",
    "SONIOX_API_KEY": "synthetic-soniox-key",
    "SONIOX_TTS_VOICE": "Adrian",
    "ANTHROPIC_API_KEY": "synthetic-anthropic-key",
}
REQUIRED = (
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "AGENT_SHARED_SECRET",
    "WEB_API_BASE_URL",
    "SONIOX_API_KEY",
    "SONIOX_TTS_VOICE",
    "ANTHROPIC_API_KEY",
)


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("outbound connection attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def no_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("provider client constructed")

    monkeypatch.setattr(soniox, "STT", refuse)
    monkeypatch.setattr(soniox, "TTS", refuse)
    monkeypatch.setattr(runtime, "build_live_llm", refuse)


def production(**changes: str) -> AgentSettings:
    return AgentSettings.from_environment(PRODUCTION_ENV | changes)


def test_production_settings_are_explicit_and_validated() -> None:
    settings = production()
    assert settings.agent_run_mode == "production"
    assert runtime.require_runtime(settings) == "production"
    # LiveKit Cloud's production deployment injects an empty deployment name.
    assert production(LIVEKIT_AGENT_DEPLOYMENT="").livekit_agent_deployment == ""
    assert production(LIVEKIT_AGENT_DEPLOYMENT="staging").livekit_agent_deployment == "staging"
    # Production is never inferred: APP_ENV=production alone stays refused.
    implicit = {k: v for k, v in PRODUCTION_ENV.items() if k != "AGENT_RUN_MODE"}
    with pytest.raises(runtime.AudioRuntimeError, match="disabled"):
        runtime.require_runtime(AgentSettings.from_environment(implicit))


@pytest.mark.parametrize("name", REQUIRED)
@pytest.mark.parametrize("engine", ["v1", "v2"])
def test_missing_required_secret_fails_closed_without_values(name: str, engine: str) -> None:
    environment = PRODUCTION_ENV | {"CONVERSATION_ENGINE": engine}
    del environment[name]
    with pytest.raises(ConfigurationError) as captured:
        AgentSettings.from_environment(environment)
    assert (captured.value.setting, captured.value.code) == (name, "missing_required")
    assert PRIVATE not in str(captured.value)


@pytest.mark.parametrize(
    ("changes", "setting", "code"),
    [
        ({"APP_ENV": "development"}, "AGENT_RUN_MODE", "unsafe_mode"),
        ({"MOCK_MODE": "true"}, "MOCK_MODE", "unsafe_mode"),
        ({"DEV_AUDIO_ENABLED": "true"}, "DEV_AUDIO_ENABLED", "unsafe_mode"),
        ({"AVATAR_MODE": "boston_health_ai"}, "AVATAR_MODE", "unverified_contract"),
        ({"WEB_API_BASE_URL": "http://127.0.0.1:5000"}, "WEB_API_BASE_URL", "invalid_value"),
        ({"LIVEKIT_URL": "ws://synthetic.invalid"}, "LIVEKIT_URL", "invalid_value"),
        (
            {"AGENT_LIVEKIT_WSS_URL": "ws://synthetic.livekit.cloud"},
            "AGENT_LIVEKIT_WSS_URL",
            "invalid_value",
        ),
        (
            {"AGENT_LIVEKIT_WSS_URL": "wss://synthetic.livekit.cloud.example.invalid"},
            "AGENT_LIVEKIT_WSS_URL",
            "invalid_value",
        ),
        ({"AGENT_LIVEKIT_WSS_URL": "wss://["}, "AGENT_LIVEKIT_WSS_URL", "invalid_value"),
        (
            {"AGENT_LIVEKIT_WSS_URL": "wss://synthetic.livekit.cloud?token=synthetic"},
            "LIVEKIT_URL",
            "invalid_value",
        ),
        ({"LIVEKIT_AGENT_DEPLOYMENT": "-bad name-"}, "LIVEKIT_AGENT_DEPLOYMENT", "invalid_value"),
        ({"AGENT_RUN_MODE": "staging"}, "AGENT_RUN_MODE", "invalid_value"),
    ],
)
@pytest.mark.parametrize("engine", ["v1", "v2"])
def test_unsafe_production_settings_fail_with_fixed_codes(
    changes: dict[str, str], setting: str, code: str, engine: str
) -> None:
    with pytest.raises(ConfigurationError) as captured:
        production(CONVERSATION_ENGINE=engine, **changes)
    assert (captured.value.setting, captured.value.code) == (setting, code)
    assert PRIVATE not in str(captured.value)


def test_development_keeps_rejecting_an_empty_deployment_name() -> None:
    development = {k: v for k, v in PRODUCTION_ENV.items() if k != "AGENT_RUN_MODE"}
    development |= {"APP_ENV": "development"}
    with pytest.raises(ConfigurationError) as captured:
        AgentSettings.from_environment(development | {"LIVEKIT_AGENT_DEPLOYMENT": ""})
    assert captured.value.setting == "LIVEKIT_AGENT_DEPLOYMENT"


def test_production_settings_never_satisfy_the_development_only_probe() -> None:
    with pytest.raises(runtime.AudioRuntimeError, match="disabled"):
        runtime.require_development_audio(production())


def test_production_can_use_the_cloud_project_wss_endpoint(
    monkeypatch: pytest.MonkeyPatch, no_network: None, no_providers: None
) -> None:
    endpoint = "wss://synthetic.livekit.cloud"
    monkeypatch.setattr(main, "configure_sdk_privacy", lambda: None)
    settings = production(
        LIVEKIT_URL="ws://synthetic.invalid",
        AGENT_LIVEKIT_WSS_URL=endpoint,
    )
    assert main.create_server(settings)._ws_url == endpoint


def test_development_ignores_the_cloud_project_wss_endpoint() -> None:
    settings = AgentSettings.from_environment(
        PRODUCTION_ENV
        | {
            "APP_ENV": "development",
            "AGENT_RUN_MODE": "development",
            "LIVEKIT_URL": "ws://localhost:7880",
            "AGENT_LIVEKIT_WSS_URL": "wss://synthetic.livekit.cloud",
        }
    )
    assert settings.livekit_url is not None
    assert settings.livekit_url.get_secret_value() == "ws://localhost:7880"


def test_production_server_is_hosted_shape_with_unchanged_permissions(
    monkeypatch: pytest.MonkeyPatch, no_network: None, no_providers: None
) -> None:
    privacy: list[str] = []
    monkeypatch.setattr(main, "configure_sdk_privacy", lambda: privacy.append("configured"))
    monkeypatch.setenv("LIVEKIT_AGENT_DEPLOYMENT", "")
    server = main.create_server(production())
    assert privacy == ["configured"]
    assert server._agent_name == "matchwise-interviewer"
    # Health endpoint where LiveKit Cloud checks it (documented default).
    assert (server._host, server._port) == ("0.0.0.0", 8081)
    # Registers under the deployment LiveKit Cloud injected (empty = production).
    assert server._deployment == ""
    assert server._http_proxy is None
    # Microphone-only publishing, exactly as in development.
    permissions = server._permissions
    assert permissions.can_publish_sources == [2]
    assert (permissions.can_publish, permissions.can_subscribe) == (True, True)
    assert permissions.can_publish_data is True and permissions.hidden is False
    assert server._request_fnc is not None  # ticket-bound jobs only


def test_production_and_development_permissions_are_identical(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "configure_sdk_privacy", lambda: None)
    development_env = {k: v for k, v in PRODUCTION_ENV.items() if k != "AGENT_RUN_MODE"}
    development_env |= {"APP_ENV": "development", "DEV_AUDIO_ENABLED": "true"}
    development = main.create_server(AgentSettings.from_environment(development_env))
    hosted = main.create_server(production())
    assert vars(development._permissions) == vars(hosted._permissions)
    assert (development._host, development._port) == ("127.0.0.1", 0)


def test_production_sdk_environment_keeps_platform_injected_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    injected = {
        "LIVEKIT_AGENT_DEPLOYMENT": "",
        "LIVEKIT_WORKER_TOKEN": "synthetic-platform-token",
        "LIVEKIT_AGENT_NAME_OVERRIDE": "synthetic-platform-name",
    }
    for key, value in injected.items():
        monkeypatch.setenv(key, value)
    with runtime.sdk_environment(production()):
        assert {key: os.environ[key] for key in injected} == injected
        assert os.environ["LIVEKIT_AGENTS_PRELOAD_LOCAL_INFERENCE"] == "0"
        assert os.environ["LIVEKIT_INFERENCE_URL"] == "https://agent-gateway.livekit.cloud/v1"
    assert {key: os.environ[key] for key in injected} == injected


class FakeServer:
    def __init__(self, *, drain_timeout: bool = False) -> None:
        self.events: list[str] = []
        self.started = asyncio.Event()
        self.stop = asyncio.Event()
        self.devmode: bool | None = None
        self.drain_timeout = drain_timeout

    async def run(self, *, devmode: bool) -> None:
        self.devmode = devmode
        self.started.set()
        await self.stop.wait()

    async def drain(self) -> None:
        self.events.append("drain")
        if self.drain_timeout:
            raise TimeoutError

    async def aclose(self) -> None:
        self.events.append("aclose")
        self.stop.set()


@pytest.mark.parametrize("drain_timeout", [False, True])
def test_production_serve_runs_without_devmode_and_drains_before_closing(
    monkeypatch: pytest.MonkeyPatch, drain_timeout: bool, no_network: None, no_providers: None
) -> None:
    async def scenario() -> None:
        server = FakeServer(drain_timeout=drain_timeout)
        monkeypatch.setattr(main, "create_server", lambda _: server)
        loop = asyncio.get_running_loop()
        callbacks: dict[int, Callable[[], None]] = {}
        monkeypatch.setattr(loop, "add_signal_handler", lambda sig, cb: callbacks.update({sig: cb}))
        monkeypatch.setattr(loop, "remove_signal_handler", lambda _: True)
        task = asyncio.create_task(main.serve(production()))
        await server.started.wait()
        assert server.devmode is False
        callbacks[signal.SIGTERM]()
        await asyncio.wait_for(task, timeout=1)
        assert server.events == ["drain", "aclose"]

    asyncio.run(scenario())


def test_actual_sdk_server_offers_drain() -> None:
    assert callable(getattr(AgentServer, "drain", None))


def test_production_loads_exactly_the_approved_specialties() -> None:
    assert PRODUCTION_SPECIALTIES == ("internal-medicine",)
    instructions = main.load_runtime_instructions("production", root=ROOT / "instruction-sets")
    development = main.load_runtime_instructions("development", root=ROOT / "instruction-sets")
    assert tuple(instructions.specialties) == PRODUCTION_SPECIALTIES
    assert development.instruction_version == instructions.instruction_version
    assert DEVELOPMENT_SPECIALTIES == PRODUCTION_SPECIALTIES


@pytest.mark.parametrize("specialty", ["general-surgery", "cardiology", "Not A Specialty!"])
def test_unapproved_or_unknown_specialty_is_rejected_at_startup(specialty: str) -> None:
    with pytest.raises(main.SpecialtyError) as captured:
        main.load_runtime_instructions(
            "production", root=ROOT / "instruction-sets", specialties=(specialty,)
        )
    shown = specialty if specialty.islower() and " " not in specialty else "[invalid]"
    assert str(captured.value) == f"enabled_specialties: {shown}: unapproved_specialty"
    assert captured.value.code == "unapproved_specialty"


def test_loader_still_rejects_an_approved_list_with_unavailable_packs(tmp_path: Path) -> None:
    with pytest.raises(InstructionLoadError):
        main.load_runtime_instructions("production", root=tmp_path)


@pytest.mark.parametrize(
    ("arguments", "environment"),
    [
        (["dev"], PRODUCTION_ENV),
        (["console"], PRODUCTION_ENV),
        (["start", "--record"], PRODUCTION_ENV),
        (["download-files"], PRODUCTION_ENV),
        ([], PRODUCTION_ENV),  # production must be launched with `start`
        (["start"], {k: v for k, v in PRODUCTION_ENV.items() if k != "AGENT_RUN_MODE"}),
    ],
)
def test_unsupported_commands_fail_closed(
    arguments: list[str], environment: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for key in [*PRODUCTION_ENV, "AGENT_RUN_MODE"]:
        monkeypatch.delenv(key, raising=False)
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    started: list[Any] = []
    monkeypatch.setattr(main, "serve", lambda settings: started.append(settings))
    monkeypatch.setattr(sys, "argv", ["matchwise_agent.main", *arguments])
    with pytest.raises(runtime.AudioRuntimeError, match="unsupported_command"):
        main.main()
    assert started == []


@pytest.mark.parametrize("engine", [None, "v1", "v2"])
def test_production_start_command_reaches_serve(
    monkeypatch: pytest.MonkeyPatch, engine: str | None
) -> None:
    for key, value in PRODUCTION_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("CONVERSATION_ENGINE", raising=False)
    if engine is not None:
        monkeypatch.setenv("CONVERSATION_ENGINE", engine)
    seen: list[AgentSettings] = []

    async def fake_serve(settings: AgentSettings) -> None:
        seen.append(settings)

    monkeypatch.setattr(main, "serve", fake_serve)
    monkeypatch.setattr(sys, "argv", ["matchwise_agent.main", "start"])
    main.main()
    assert [settings.agent_run_mode for settings in seen] == ["production"]
    assert seen[0].conversation_engine == (engine or "v1")
