"""Interview worker entry point: the development worker or the hosted production worker.

Development (`AGENT_RUN_MODE` unset or `development`) is unchanged from #28: local,
`devmode=True`, loopback health server, no arguments, no console or recording.
Production (`AGENT_RUN_MODE=production`, #106) is the LiveKit Cloud hosted agent
(decision D1). Per LiveKit's hosted-agent documentation (read 2026-11-12) it is
launched with the `start` command, serves the health check on 0.0.0.0:8081 and
drains active interviews on SIGTERM before closing.
"""

import asyncio
import os
import re
import signal
import sys
from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from pathlib import Path
from typing import Any

from livekit.agents import AgentServer, JobContext, JobProcess, JobRequest, WorkerPermissions
from livekit.protocol import models
from matchwise_core.development_audio import DevelopmentDispatch
from matchwise_core.instructions import (
    DEVELOPMENT_SPECIALTIES,
    PRODUCTION_SPECIALTIES,
    InstructionSets,
    load_instruction_sets,
)
from matchwise_core.interview_contracts import ContextDispatch

from .bound_runtime import run_bound_session
from .config import AgentSettings
from .latency import emit_latency_report
from .privacy import configure_sdk_privacy, sdk_log_guard
from .runtime import (
    AudioRuntimeError,
    RunMode,
    require_runtime,
    run_development_session,
    sdk_environment,
)
from .web_client import AgentWebClient

# LiveKit Cloud health-checks the worker's HTTP server, which listens on all
# interfaces on port 8081 in production (docs.livekit.io/agents/server/options,
# "Health check endpoint"; LiveKit Cloud waits up to 5 minutes for it to pass).
PRODUCTION_HEALTH_HOST = "0.0.0.0"
PRODUCTION_HEALTH_PORT = 8081
PRODUCTION_COMMAND = "start"
_SPECIALTY_ID = re.compile(r"[a-z0-9-]{1,64}")


class SpecialtyError(AudioRuntimeError):
    """Names only the specialty identifier and the field (FR-47)."""

    def __init__(self, specialty: str) -> None:
        shown = specialty if _SPECIALTY_ID.fullmatch(specialty) else "[invalid]"
        self.specialty = shown
        super().__init__("unapproved_specialty")
        self.args = (f"enabled_specialties: {shown}: unapproved_specialty",)


def load_runtime_instructions(
    mode: RunMode,
    *,
    root: Path = Path("instruction-sets"),
    specialties: Sequence[str] | None = None,
) -> InstructionSets:
    """Load packs byte for byte, restricted to the owner-approved list for the mode."""
    approved = PRODUCTION_SPECIALTIES if mode == "production" else DEVELOPMENT_SPECIALTIES
    requested = tuple(approved if specialties is None else specialties)
    for specialty in requested:
        if specialty not in approved:
            raise SpecialtyError(specialty)
    return load_instruction_sets(root, enabled_specialties=requested)


def _setup_process(process: JobProcess) -> None:
    if "shortcoat_sdk_log_guard" not in process.userdata:
        guard = sdk_log_guard()
        guard.__enter__()
        process.userdata["shortcoat_sdk_log_guard"] = guard
    configure_sdk_privacy()


async def _entrypoint(ctx: JobContext, *, settings: AgentSettings) -> None:
    mode = require_runtime(settings)
    bound = _bound_configured(settings)
    if mode == "production" and not bound:
        # Production serves only authenticated, ticket-bound interviews.
        raise AudioRuntimeError("invalid_configuration")
    if bound:
        assert settings.web_api_base_url is not None and settings.agent_shared_secret is not None
        instructions = load_runtime_instructions(mode)
        client = AgentWebClient(
            settings.web_api_base_url.get_secret_value(), settings.agent_shared_secret
        )
        try:
            await run_bound_session(ctx, settings, instructions, client)
        finally:
            await client.aclose()
        # A connected SDK job stays alive after its entrypoint returns.
        ctx.shutdown("interview finished")
        return
    # Only the explicitly enabled #28 development probe accepts ticket-free metadata.
    invalid = False
    try:
        DevelopmentDispatch.from_json(ctx.job.metadata)
    except Exception:
        invalid = True
    if invalid:
        raise AudioRuntimeError("invalid_dispatch")
    collector = await run_development_session(ctx, settings)
    emit_latency_report(collector)


def _bound_configured(settings: AgentSettings) -> bool:
    if (settings.web_api_base_url is None) != (settings.agent_shared_secret is None):
        raise AudioRuntimeError("invalid_configuration")
    return settings.web_api_base_url is not None


async def accept_bound_job(request: JobRequest, *, agent_name: str) -> None:
    valid = False
    try:
        dispatch = ContextDispatch.from_json(request.job.metadata)
        valid = request.room.name == dispatch.room_name and request.agent_name == agent_name
    except Exception:
        pass
    if not valid:
        await request.reject()
        return
    await request.accept(identity=dispatch.agent_identity, name="Dr. Morgan")


def _server_options(mode: RunMode) -> dict[str, Any]:
    if mode == "production":
        # Documented hosted defaults: health endpoint on all interfaces at 8081;
        # SDK-default reconnect and process prewarming for a long-running worker.
        return {"host": PRODUCTION_HEALTH_HOST, "port": PRODUCTION_HEALTH_PORT}
    return {"host": "127.0.0.1", "port": 0, "max_retry": 0, "num_idle_processes": 0}


def create_server(
    settings: AgentSettings,
    *,
    integrated_entrypoint: Callable[[JobContext], Awaitable[None]] | None = None,
) -> AgentServer:
    mode = require_runtime(settings)
    bound = _bound_configured(settings)
    if mode == "production" and not bound:
        raise AudioRuntimeError("invalid_configuration")
    configure_sdk_privacy()
    with sdk_environment(settings):
        server = AgentServer(
            ws_url=settings.livekit_url.get_secret_value() if settings.livekit_url else None,
            api_key=settings.livekit_api_key.get_secret_value()
            if settings.livekit_api_key
            else None,
            api_secret=(
                settings.livekit_api_secret.get_secret_value()
                if settings.livekit_api_secret
                else None
            ),
            http_proxy=None,
            setup_fnc=_setup_process,
            # Unchanged in every mode: microphone-only publishing (FR-66, AGENTS.md).
            permissions=WorkerPermissions(
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
                can_publish_sources=[models.TrackSource.MICROPHONE],
                can_update_metadata=True,
            ),
            **_server_options(mode),
        )
        # Module-level partials remain pickleable for the SDK's spawned job processes.
        server.rtc_session(
            integrated_entrypoint or partial(_entrypoint, settings=settings),
            agent_name=settings.livekit_agent_name,
            on_request=partial(accept_bound_job, agent_name=settings.livekit_agent_name)
            if integrated_entrypoint is not None or bound
            else None,
        )
    return server


async def _stop(server: AgentServer, mode: RunMode) -> None:
    if mode == "production":
        # Like the SDK's `start` command: stop taking jobs and let active
        # interviews finish (default drain timeout one hour), then close.
        try:
            await server.drain()
        except TimeoutError:
            pass
    await server.aclose()


async def serve(settings: AgentSettings) -> None:
    mode = require_runtime(settings)
    failure: AudioRuntimeError | None = None
    server: AgentServer | None = None
    worker_task: asyncio.Task[None] | None = None
    stop_task: asyncio.Task[bool] | None = None
    close_attempted = False
    stopped = asyncio.Event()
    installed: list[signal.Signals] = []
    previous_handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    loop = asyncio.get_running_loop()
    with sdk_environment(settings), sdk_log_guard():
        try:
            server = create_server(settings)
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, stopped.set)
                installed.append(sig)
            worker_task = asyncio.create_task(server.run(devmode=mode == "development"))
            stop_task = asyncio.create_task(stopped.wait())
            await asyncio.wait((worker_task, stop_task), return_when=asyncio.FIRST_COMPLETED)
            if stop_task.done():
                close_attempted = True
                await _stop(server, mode)
            await worker_task
        except asyncio.CancelledError:
            raise
        except Exception:
            failure = AudioRuntimeError("worker_failed")
        finally:
            for sig in installed:
                loop.remove_signal_handler(sig)
                handler = previous_handlers[sig]
                if handler is not None:
                    signal.signal(sig, handler)
            if stop_task is not None:
                stop_task.cancel()
                await asyncio.gather(stop_task, return_exceptions=True)
            if server is not None and not close_attempted:
                try:
                    await server.aclose()
                except Exception:
                    failure = AudioRuntimeError("cleanup_failed")
            if worker_task is not None:
                if not worker_task.done():
                    worker_task.cancel()
                try:
                    await worker_task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    failure = failure or AudioRuntimeError("worker_failed")
    if failure is not None:
        raise failure


def main() -> None:
    arguments = sys.argv[1:]
    # Development accepts no arguments (no console, dev reload or recording).
    # Only an explicitly configured production worker accepts exactly `start`.
    if arguments not in ([], [PRODUCTION_COMMAND]):
        raise AudioRuntimeError("unsupported_command")
    if arguments and os.environ.get("AGENT_RUN_MODE") != "production":
        raise AudioRuntimeError("unsupported_command")
    settings = AgentSettings.from_environment()
    if (settings.agent_run_mode == "production") != bool(arguments):
        raise AudioRuntimeError("unsupported_command")
    asyncio.run(serve(settings))


if __name__ == "__main__":
    main()
