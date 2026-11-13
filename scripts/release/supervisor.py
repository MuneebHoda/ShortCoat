"""Bounded fail-together child supervision; no restart loop or content logging."""

import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .common import ReleaseError, clean_environment

_COMMON = {
    "APP_ENV",
    "MOCK_MODE",
    "DEV_AUDIO_ENABLED",
    "AVATAR_MODE",
    "AGENT_SHARED_SECRET",
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "LIVEKIT_AGENT_NAME",
    "LIVEKIT_AGENT_DEPLOYMENT",
}
_WEB = {
    "PUBLIC_ORIGIN",
    "DATABASE_URL",
    "SESSION_SECRET",
    "EMAIL_HASH_SECRET",
    "PILOT_CODE_SECRET",
    "PILOT_CODE_VERSION",
    "PILOT_ALLOWED_EMAILS",
    "ADMIN_EMAILS",
    "AUTH_MODE",
    "SETUP_PLANNER_ENABLED",
    "LLM_SETUP_PROVIDER",
    "LLM_SETUP_MODEL",
    "ANTHROPIC_API_KEY",
    "MAX_CONCURRENT_INTERVIEWS",
    # Master switch for local camera feedback (#42); a non-secret web setting.
    "EYE_TRACKING_ENABLED",
    # Pilot report display decision (#115): non-secret web settings.
    "SHOW_DOMAIN_SCORES",
    "SHOW_WEIGHTED_AVERAGE",
    "SHOW_GLOBAL_RATING",
}
_WORKER = {
    "WEB_API_BASE_URL",
    "SONIOX_API_KEY",
    "SONIOX_STT_MODEL",
    "SONIOX_TTS_MODEL",
    "SONIOX_TTS_VOICE",
    "ANTHROPIC_API_KEY",
    "LLM_LIVE_PROVIDER",
    "LLM_LIVE_MODEL",
    "LLM_REPORT_PROVIDER",
    "LLM_REPORT_MODEL",
    "REPORT_DELIVERY_TIMEOUT_SECONDS",
}


def process_environment(
    role: Literal["web", "worker"], values: Mapping[str, str]
) -> dict[str, str]:
    # Decision D1: the production agent is a LiveKit Cloud hosted agent. A worker
    # started from this bundle is a local development and testing tool only.
    if role == "worker" and values.get("APP_ENV", "development").strip().lower() != "development":
        raise ReleaseError("bundled_worker_development_only")
    allowed = _COMMON | (_WEB if role == "web" else _WORKER)
    return clean_environment() | {key: value for key, value in values.items() if key in allowed}


@dataclass(frozen=True)
class Child:
    argv: list[str]
    cwd: Path
    environment: dict[str, str]


def _signal_group(process: subprocess.Popen[bytes], sig: signal.Signals) -> None:
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        pass


def supervise(
    children: Sequence[Child],
    ready: Callable[[], bool],
    *,
    startup_seconds: float = 15,
    shutdown_seconds: float = 5,
    stop: threading.Event | None = None,
) -> None:
    if not children or startup_seconds <= 0 or shutdown_seconds <= 0:
        raise ReleaseError("invalid_supervisor_configuration")
    stopped = stop if stop is not None else threading.Event()
    processes: list[subprocess.Popen[bytes]] = []
    old_handlers = {}
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            old_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, lambda *_: stopped.set())
    try:
        for child in children:
            processes.append(
                subprocess.Popen(
                    child.argv,
                    cwd=child.cwd,
                    env=child.environment,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            )
        deadline = time.monotonic() + startup_seconds
        established = False
        while not stopped.is_set():
            if any(process.poll() is not None for process in processes):
                raise ReleaseError("child_exited")
            if not established:
                established = ready()
                if not established and time.monotonic() >= deadline:
                    raise ReleaseError("readiness_timeout")
            stopped.wait(0.05)
    except OSError:
        raise ReleaseError("child_start_failed") from None
    finally:
        for process in processes:
            _signal_group(process, signal.SIGTERM)
        deadline = time.monotonic() + shutdown_seconds
        for process in processes:
            try:
                process.wait(timeout=max(0.01, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                pass
        for process in processes:
            _signal_group(process, signal.SIGKILL)
            process.wait()
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)
