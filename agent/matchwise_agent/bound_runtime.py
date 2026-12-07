"""Explicit authenticated-context entry point using the existing audio providers."""

import asyncio
import json
import random
import time
from collections.abc import Callable
from contextlib import AsyncExitStack

from livekit.agents import AgentSession, AutoSubscribe, JobContext
from livekit.agents.voice.events import (
    AgentStateChangedEvent,
    CloseEvent,
    ErrorEvent,
    UserInputTranscribedEvent,
    UserStateChangedEvent,
)
from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import (
    ContextDispatch,
    ContextEnvelope,
    ContextRequest,
    EventRequest,
)

from .config import AgentSettings
from .controls import InterviewRuntime
from .delivery_timing import DeliveryTimingCollector
from .latency import LatencyCollector
from .privacy import configure_sdk_privacy, sdk_log_guard
from .report_pipeline import (
    REPORT_STEP_CEILING_SECONDS,
    LiveReportStep,
    SignalCode,
    build_report_evaluator,
)
from .room_controls import LiveKitControlTransport, create_bound_runtime, start_bound_session
from .runtime import (
    PARTICIPANT_JOIN_TIMEOUT_SECONDS,
    AudioRuntimeError,
    _bind_adaptive_failure,
    _build_audio_session,
    require_runtime,
    sdk_environment,
)
from .usage import UsageCollector, attach_usage, error_events
from .web_client import AgentWebClient, BoundLifecycleClient


class MonotonicClock:
    def now(self) -> float:
        return time.monotonic()


def _bind_student_transcripts(
    session: AgentSession[None], runtime: InterviewRuntime
) -> Callable[[], None]:
    def received(event: UserInputTranscribedEvent) -> None:
        # Session room options already bind the microphone to the authenticated student.
        runtime.coordinator.observe_transcript(event.transcript, is_final=event.is_final)

    session.on("user_input_transcribed", received)
    return lambda: session.off("user_input_transcribed", received)


async def _finish_report(runtime: InterviewRuntime, report: LiveReportStep) -> None:
    """Keep the job and room alive until the report is delivered or abandoned.

    The session closes right after the closing line; the report is generated and
    handed over afterwards, so cleanup must not cancel it (#115).
    """
    if not report.attached:
        return
    if runtime.coordinator.state.end_reason is None:
        # A session that closed without an ending gets one now (as cleanup would),
        # so completed answers can still receive a partial report.
        await runtime.provider_failure()
    if runtime.lease is None:
        return
    try:
        async with asyncio.timeout(REPORT_STEP_CEILING_SECONDS):
            await report.wait()
    except TimeoutError:
        pass
    if report.result.status is not None:
        # Numbers and fixed codes only, like the latency report.
        print(report.result.numeric_line())


async def run_bound_session(
    ctx: JobContext,
    settings: AgentSettings,
    instructions: InstructionSets,
    client: AgentWebClient,
) -> None:
    """Authenticated, ticket-bound interview for the development or production worker."""
    require_runtime(settings)
    resources = AsyncExitStack()
    runtime: InterviewRuntime | None = None
    lifecycle: BoundLifecycleClient | None = None
    tasks: set[asyncio.Task[None]] = set()
    closed = asyncio.Event()
    failure: AudioRuntimeError | None = None
    cancelled = False
    context: ContextEnvelope | None = None
    usage: UsageCollector | None = None
    latency: LatencyCollector | None = None
    report: LiveReportStep | None = None
    started_at = time.monotonic()
    with sdk_environment(settings), sdk_log_guard():
        try:
            ctx.init_recording(
                {"audio": False, "transcript": False, "logs": False, "traces": False}
            )
            dispatch = ContextDispatch.from_json(ctx.job.metadata)
            if ctx.job.room.name != dispatch.room_name:
                raise AudioRuntimeError("invalid_dispatch")
            context = await client.consume(
                ContextRequest(
                    interview_id=dispatch.interview_id,
                    ticket=dispatch.ticket,
                    schema_version=2,
                    job_id=ctx.job.id,
                    instruction_version=instructions.instruction_version,
                )
            )
            del dispatch
            lifecycle = BoundLifecycleClient(client, context, close_client=False)
            configure_sdk_privacy()
            session = _build_audio_session(settings, resources, provider_recovery=True)
            usage = attach_usage(session)
            latency = LatencyCollector()
            # #120: speech timing for delivery metrics (numbers only, one clock).
            timing = DeliveryTimingCollector()

            @session.on("user_state_changed")
            def on_user_state(event: UserStateChangedEvent) -> None:
                timing.user_state(event.new_state)
                if runtime is not None:
                    runtime.coordinator.speech_activity(event.new_state == "speaking")

            @session.on("agent_state_changed")
            def on_agent_state(event: AgentStateChangedEvent) -> None:
                timing.agent_state(event.old_state, event.new_state)

            @session.on("close")
            def on_close(_event: CloseEvent) -> None:
                closed.set()

            def provider_failed() -> None:
                if runtime is None:
                    closed.set()
                    return
                task = asyncio.create_task(runtime.provider_failure())
                tasks.add(task)
                task.add_done_callback(tasks.discard)

            @session.on("error")
            def on_error(event: ErrorEvent) -> None:
                # SDK retries STT/TTS; awaited model/speech calls own their final
                # failure. Do not race those calls or end on a recoverable event.
                if event.source is session.llm or event.source is session.tts:
                    return
                if getattr(event.error, "recoverable", False) is True:
                    return
                provider_failed()

            await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
            if (
                ctx.room.name != context.room_name
                or ctx.room.local_participant.identity != context.agent_identity
            ):
                raise AudioRuntimeError("invalid_dispatch")
            interview_id, job_id = context.interview_id, ctx.job.id

            async def signal(code: SignalCode) -> None:
                await client.event(
                    EventRequest(
                        schema_version=1,
                        interview_id=interview_id,
                        job_id=job_id,
                        code=code,
                        count=1,
                    )
                )

            # The report step (#115) runs at every ending. Its evaluator and provider
            # client are created only then, never during the interview.
            report = LiveReportStep(
                lambda: build_report_evaluator(settings, instructions),
                interview_id=interview_id,
                signal=signal,
                timing=timing.metrics,
            )
            runtime = create_bound_runtime(
                context,
                instructions,
                room=ctx.room,
                session=session,
                clock=MonotonicClock(),
                rng=random.Random(),
                lifecycle=lifecycle,
                report_consumer=report,
                observer=timing,
                latency=latency,
                conversation_version=settings.conversation_engine,
            )
            # Fixed values only: which engine this session runs, for rollout checks.
            engine = runtime.coordinator.state.conversation_version
            print(json.dumps({"event": "engine", "conversationEngine": engine}, sort_keys=True))
            resources.callback(_bind_student_transcripts(session, runtime))
            if isinstance(runtime.transport, LiveKitControlTransport):
                report.attach(runtime.transport)
            # Remove the handoff copy; the coordinator owns its approved live projection.
            context = None
            ctx.add_shutdown_callback(runtime.aclose)
            await asyncio.wait_for(
                ctx.wait_for_participant(identity=runtime.student_identity),
                timeout=PARTICIPANT_JOIN_TIMEOUT_SECONDS,
            )
            await start_bound_session(session, ctx.room, runtime)
            _bind_adaptive_failure(session, resources, provider_failed)
            await closed.wait()
            await _finish_report(runtime, report)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            failure = AudioRuntimeError("bound_session_failed")
            if lifecycle is not None:
                try:
                    await lifecycle.end("error", "technical_failure")
                except Exception:
                    pass
        finally:
            context = None

            async def close_owned() -> None:
                nonlocal failure
                if runtime is not None:
                    try:
                        # Final Progress and End each retain their 31-second retry budget.
                        async with asyncio.timeout(63):
                            await runtime.aclose()
                    except (Exception, asyncio.CancelledError):
                        failure = AudioRuntimeError("cleanup_failed")
                for task in tuple(tasks):
                    task.cancel()
                if tasks:
                    try:
                        async with asyncio.timeout(10):
                            await asyncio.gather(*tasks, return_exceptions=True)
                    except (Exception, asyncio.CancelledError):
                        failure = AudioRuntimeError("cleanup_failed")
                # Closing the SDK session flushes its final numeric STT/TTS/LLM
                # measurements. Keep the HTTP client alive until that snapshot
                # has been projected and posted, including on cleanup failure.
                try:
                    async with asyncio.timeout(10):
                        await resources.aclose()
                except (Exception, asyncio.CancelledError):
                    failure = AudioRuntimeError("cleanup_failed")
                if latency is not None:
                    try:
                        print(
                            json.dumps(
                                {"event": "reply_stage_timing", **latency.stage_summary()},
                                allow_nan=False,
                            )
                        )
                    except OSError:
                        pass  # Diagnostics must not interrupt final usage delivery or cleanup.
                if runtime is not None and usage is not None and latency is not None:
                    # The owner retains the HTTP client until this final cumulative
                    # snapshot. Retries reuse identical totals, never usage deltas.
                    try:
                        value = usage.request(
                            ctx.job.id,
                            time.monotonic() - started_at,
                            runtime.coordinator,
                            latency,
                            live_provider=settings.llm_live_provider,
                            live_model=settings.llm_live_model,
                            report_delivered=report is not None and report.result.delivered,
                            report_tokens=report.result.report_tokens
                            if report is not None
                            else None,
                        )
                        async with asyncio.timeout(31):
                            await client.usage(runtime.interview_id, value)
                        for event in error_events(
                            runtime.interview_id, ctx.job.id, runtime.coordinator
                        ):
                            async with asyncio.timeout(31):
                                await client.event(event)
                    except (Exception, asyncio.CancelledError):
                        # Usage delivery is best effort; no raw failure is retained/logged.
                        pass
                try:
                    async with asyncio.timeout(10):
                        await client.aclose()
                except (Exception, asyncio.CancelledError):
                    failure = AudioRuntimeError("cleanup_failed")

            cleanup = asyncio.create_task(close_owned())
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    cancelled = True
            cleanup.result()
            del cleanup
    if cancelled:
        raise asyncio.CancelledError("Bound interview session cancelled.")
    if failure is not None:
        raise failure
