"""Local development worker; no console, recording option or deployment command."""

import asyncio
import signal
import sys
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

from livekit.agents import AgentServer, JobContext, JobProcess, JobRequest, WorkerPermissions
from livekit.protocol import models
from matchwise_core.development_audio import DevelopmentDispatch
from matchwise_core.instructions import DEVELOPMENT_SPECIALTIES, load_instruction_sets
from matchwise_core.interview_contracts import ContextDispatch

from .bound_runtime import run_bound_session
from .config import AgentSettings
from .latency import emit_latency_report
from .privacy import configure_sdk_privacy, sdk_log_guard
from .runtime import (
    AudioRuntimeError,
    require_development_audio,
    run_development_session,
    sdk_environment,
)
from .web_client import AgentWebClient


def _setup_process(process: JobProcess) -> None:
    if "shortcoat_sdk_log_guard" not in process.userdata:
        guard = sdk_log_guard()
        guard.__enter__()
        process.userdata["shortcoat_sdk_log_guard"] = guard
    configure_sdk_privacy()


async def _entrypoint(ctx: JobContext, *, settings: AgentSettings) -> None:
    require_development_audio(settings)
    if _bound_configured(settings):
        assert settings.web_api_base_url is not None and settings.agent_shared_secret is not None
        instructions = load_instruction_sets(
            Path("instruction-sets"), enabled_specialties=DEVELOPMENT_SPECIALTIES
        )
        client = AgentWebClient(
            settings.web_api_base_url.get_secret_value(), settings.agent_shared_secret
        )
        try:
            await run_bound_session(ctx, settings, instructions, client)
        finally:
            await client.aclose()
        return
    # Only the explicitly enabled #28 probe accepts ticket-free metadata.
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


def create_server(
    settings: AgentSettings,
    *,
    integrated_entrypoint: Callable[[JobContext], Awaitable[None]] | None = None,
) -> AgentServer:
    require_development_audio(settings)
    bound = _bound_configured(settings)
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
            host="127.0.0.1",
            port=0,
            max_retry=0,
            http_proxy=None,
            num_idle_processes=0,
            setup_fnc=_setup_process,
            permissions=WorkerPermissions(
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
                can_publish_sources=[models.TrackSource.MICROPHONE],
                can_update_metadata=True,
            ),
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


async def serve(settings: AgentSettings) -> None:
    require_development_audio(settings)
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
            worker_task = asyncio.create_task(server.run(devmode=True))
            stop_task = asyncio.create_task(stopped.wait())
            await asyncio.wait((worker_task, stop_task), return_when=asyncio.FIRST_COMPLETED)
            if stop_task.done():
                close_attempted = True
                await server.aclose()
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
    if sys.argv[1:]:
        raise AudioRuntimeError("unsupported_command")
    asyncio.run(serve(AgentSettings.from_environment()))


if __name__ == "__main__":
    main()
