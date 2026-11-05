"""Local development worker; no console, recording option or deployment command."""

import asyncio
import signal
import sys
from collections.abc import Awaitable, Callable
from functools import partial

from livekit.agents import AgentServer, JobContext, JobProcess, JobRequest, WorkerPermissions
from livekit.protocol import models
from matchwise_core.interview_contracts import ContextDispatch

from .config import AgentSettings
from .latency import emit_latency_report
from .privacy import configure_sdk_privacy, sdk_log_guard
from .runtime import (
    AudioRuntimeError,
    require_development_audio,
    run_development_session,
    sdk_environment,
)


def _setup_process(process: JobProcess) -> None:
    if "shortcoat_sdk_log_guard" not in process.userdata:
        guard = sdk_log_guard()
        guard.__enter__()
        process.userdata["shortcoat_sdk_log_guard"] = guard
    configure_sdk_privacy()


async def _entrypoint(ctx: JobContext, *, settings: AgentSettings) -> None:
    collector = await run_development_session(ctx, settings)
    emit_latency_report(collector)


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
            if integrated_entrypoint is not None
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
