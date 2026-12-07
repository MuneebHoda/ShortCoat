"""Pinned LiveKit transport adapter; one authorized typed-input/caption path."""

import asyncio
import json
from collections.abc import Callable, Coroutine
from typing import Any, Literal

from livekit import rtc
from livekit.agents import AgentSession, room_io
from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import (
    TYPED_MAX_BYTES,
    CaptionMessage,
    ContextEnvelope,
    ErrorCode,
    InterviewError,
    InterviewStatus,
    TypedInput,
)
from matchwise_core.report.delivery import REPORT_ACK_METHOD, REPORT_TOPIC, ReportAckResult
from matchwise_core.selection import RandomSource, ShortlistResult, select_shortlists

from .controls import ControlError, InterviewRuntime, LifecycleSink, TimingObserver
from .interview import InterviewCoordinator, coordinator_from_session
from .latency import LatencyCollector
from .lifecycle import ReportConsumer
from .prompts import ConversationTurn, ModelPort, StudentContext
from .report_delivery import ReportDeliveryError
from .speech import SpeechPort
from .state import Clock
from .structured_agent import StructuredInterviewAgent

_METHODS = ("mw.pause", "mw.resume", "mw.mute", "mw.unmute", "mw.end")
_TYPED_ATTRIBUTES = {
    "mw.schemaVersion",
    "mw.interviewId",
    "mw.requestId",
    "mw.revision",
    "mw.typed",
}


def coordinator_from_context(
    context: ContextEnvelope,
    instructions: InstructionSets,
    *,
    clock: Clock,
    rng: RandomSource,
    model: ModelPort,
    speech: SpeechPort,
) -> InterviewCoordinator:
    # This helper owns only the live projection, never the evaluator originals.
    context = context.model_copy(update={"evaluator_inputs": None})
    if context.instruction_version != instructions.instruction_version:
        raise ControlError("incompatible")
    return InterviewCoordinator(
        instructions,
        context.selection,
        target_minutes=context.target_minutes,
        context=StudentContext(**context.context.model_dump()),
        clock=clock,
        rng=rng,
        model=model,
        speech=speech,
        application_items=context.application_items,
        red_flag_id=context.red_flag_id,
        red_flag_wording=context.red_flag_wording,
        provider_recovery=True,
    )


class LiveKitControlTransport:
    def __init__(
        self, room: rtc.Room, session: AgentSession[None], context: ContextEnvelope
    ) -> None:
        if (
            room.name != context.room_name
            or room.local_participant.identity != context.agent_identity
        ):
            raise ControlError("unauthorized")
        self._room = room
        self._session = session
        self._interview_id = context.interview_id
        self._student_identity = context.student_identity
        self._runtime: InterviewRuntime | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._closed = False
        self._shutdown = False
        self._segments = 0
        self._report_ack: Callable[[str, str], ReportAckResult] | None = None

    def bind(self, runtime: InterviewRuntime) -> None:
        if self._runtime is not None or runtime.interview_id != self._interview_id:
            raise ControlError("invalid_message")
        self._runtime = runtime
        for method in _METHODS:
            self._room.local_participant.register_rpc_method(method, self._handler(method))
        self._room.register_text_stream_handler("lk.chat", self._on_text)
        self._room.on("participant_connected", self._connected)
        self._room.on("participant_disconnected", self._disconnected)

    def _spawn(self, operation: Coroutine[Any, Any, None]) -> None:
        async def run() -> None:
            try:
                await operation
            except asyncio.CancelledError:
                raise
            except Exception:
                if self._runtime is not None:
                    await self._runtime.publish_error("invalid_message")

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _handler(self, method: str) -> Callable[[rtc.RpcInvocationData], Coroutine[Any, Any, str]]:
        async def handle(data: rtc.RpcInvocationData) -> str:
            if self._runtime is None or self._closed:
                raise rtc.RpcError(2000, "Interview is unavailable.")
            try:
                result = await self._runtime.control(method, data.payload, data.caller_identity)
                return result.model_dump_json(by_alias=True)
            except ControlError as error:
                raise rtc.RpcError(2001, str(error)) from None

        return handle

    def _on_text(self, reader: rtc.TextStreamReader, participant_identity: str) -> None:
        if self._runtime is None or self._closed or participant_identity != self._student_identity:
            reader.close()
            return
        self._spawn(self._read_typed(reader, participant_identity))

    async def _read_typed(self, reader: rtc.TextStreamReader, participant_identity: str) -> None:
        assert self._runtime is not None
        try:
            attrs = dict(reader.info.attributes or {})
            if (
                set(attrs) != _TYPED_ATTRIBUTES
                or attrs["mw.schemaVersion"] != "1"
                or attrs["mw.typed"] != "true"
                or len(attrs["mw.interviewId"]) != 36
                or len(attrs["mw.requestId"]) != 36
                or len(attrs["mw.revision"]) > 16
            ):
                raise ControlError("invalid_message")
            parts: list[str] = []
            size = chunks = 0
            async with asyncio.timeout(10):
                async for part in reader:
                    size += len(part.encode("utf-8"))
                    chunks += 1
                    if size > TYPED_MAX_BYTES or chunks > 4096:
                        raise ControlError("invalid_message")
                    parts.append(part)
            if attrs != dict(reader.info.attributes or {}):
                raise ControlError("invalid_message")
            revision = attrs["mw.revision"]
            if not revision.isascii() or not revision.isdigit() or len(revision) > 16:
                raise ControlError("invalid_message")
            request = TypedInput.from_json(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "interviewId": attrs["mw.interviewId"],
                        "requestId": attrs["mw.requestId"],
                        "expectedRevision": int(revision),
                        "typed": True,
                        "text": "".join(parts),
                    }
                ),
                max_bytes=TYPED_MAX_BYTES + 1024,
            )
            result = await self._runtime.typed(request, participant_identity)
            if not result.accepted:
                await self._runtime.publish_error("stale" if result.code == "stale" else "busy")
        except asyncio.CancelledError:
            raise
        except Exception:
            await self._runtime.publish_error("invalid_message")
        finally:
            reader.close()

    def _connected(self, participant: rtc.RemoteParticipant) -> None:
        if self._runtime is not None and not self._closed:
            self._spawn(self._runtime.participant_connected(participant.identity))

    def _disconnected(self, participant: rtc.RemoteParticipant) -> None:
        if self._runtime is not None and not self._closed:
            self._spawn(self._runtime.participant_disconnected(participant.identity))

    async def status(self, value: InterviewStatus) -> None:
        await self._room.local_participant.send_text(
            value.model_dump_json(by_alias=True),
            topic="mw.status",
            destination_identities=[self._student_identity],
        )

    async def error(self, value: InterviewError) -> None:
        await self._room.local_participant.send_text(
            value.model_dump_json(by_alias=True),
            topic="mw.error",
            destination_identities=[self._student_identity],
        )

    async def caption(self, value: ConversationTurn) -> None:
        if self._closed or not value.text:
            return
        self._segments += 1
        caption = CaptionMessage(
            text=value.text,
            attributes={
                "lk.segment_id": f"mw-{self._segments}",
                "lk.transcription_final": "true",
                "mw.interviewId": str(self._interview_id),
                "mw.speaker": "interviewer" if value.role == "assistant" else "student",
                "mw.typed": "true" if value.typed else "false",
            },
        )
        await self._room.local_participant.send_text(
            caption.text,
            topic="lk.transcription",
            destination_identities=[self._student_identity],
            attributes=caption.attributes,
        )

    async def send_report(self, text: str, attributes: dict[str, str]) -> None:
        if self._closed:
            raise ControlError("unavailable")
        await self._room.local_participant.send_text(
            text,
            topic=REPORT_TOPIC,
            destination_identities=[self._student_identity],
            attributes=attributes,
        )

    def student_present(self) -> bool:
        return not self._closed and self._student_identity in self._room.remote_participants

    def bind_report_ack(self, handler: Callable[[str, str], ReportAckResult]) -> None:
        """Route `mw.reportAck` to one delivery owner; its sender is checked there first."""
        if self._closed or self._report_ack is not None:
            raise ControlError("invalid_message")
        self._report_ack = handler

        async def handle(data: rtc.RpcInvocationData) -> str:
            current = self._report_ack
            if current is None or self._closed:
                raise rtc.RpcError(2000, "Interview is unavailable.")
            try:
                return current(data.payload, data.caller_identity).model_dump_json(by_alias=True)
            except ReportDeliveryError as error:
                raise rtc.RpcError(2001, str(error)) from None

        self._room.local_participant.register_rpc_method(REPORT_ACK_METHOD, handle)

    def input_enabled(self, value: bool) -> None:
        self._session.input.set_audio_enabled(value)

    def disposed(self) -> None:
        if not self._shutdown:
            self._shutdown = True
            self._session.shutdown(drain=True)

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        for method in _METHODS:
            self._room.local_participant.unregister_rpc_method(method)
        if self._report_ack is not None:
            self._report_ack = None
            self._room.local_participant.unregister_rpc_method(REPORT_ACK_METHOD)
        self._room.unregister_text_stream_handler("lk.chat")
        self._room.off("participant_connected", self._connected)
        self._room.off("participant_disconnected", self._disconnected)
        for task in tuple(self._tasks):
            if task is not asyncio.current_task():
                task.cancel()
        await asyncio.gather(
            *(task for task in self._tasks if task is not asyncio.current_task()),
            return_exceptions=True,
        )
        self._runtime = None


def create_bound_runtime(
    context: ContextEnvelope,
    instructions: InstructionSets,
    *,
    room: rtc.Room,
    session: AgentSession[None],
    clock: Clock,
    rng: RandomSource,
    lifecycle: LifecycleSink,
    report_consumer: ReportConsumer | None = None,
    observer: TimingObserver | None = None,
    latency: LatencyCollector | None = None,
    conversation_version: Literal["v1", "v2"] = "v1",
) -> InterviewRuntime:
    runtime: InterviewRuntime | None = None
    coordinator: InterviewCoordinator | None = None
    shortlists: ShortlistResult | None = None
    code: ErrorCode = "invalid_message"
    failed = cancelled = False
    try:
        if context.instruction_version != instructions.instruction_version:
            raise ControlError("incompatible")
        if conversation_version == "v2":
            # Before any provider is borrowed: an invalid shortlist starts nothing.
            shortlists = select_shortlists(
                instructions.specialties["internal-medicine"],
                instructions.core,
                target_minutes=context.target_minutes,
                styles=context.context.styles,
                rng=rng,
            )
        elif conversation_version != "v1":
            raise ControlError("invalid_message")
        coordinator = coordinator_from_session(
            session,
            instructions,
            context.selection,
            target_minutes=context.target_minutes,
            context=StudentContext(**context.context.model_dump()),
            clock=clock,
            rng=rng,
            application_items=context.application_items,
            red_flag_id=context.red_flag_id,
            red_flag_wording=context.red_flag_wording,
            provider_recovery=True,
            conversation_version=conversation_version,
            shortlists=shortlists,
        )
        transport = LiveKitControlTransport(
            room, session, context.model_copy(update={"evaluator_inputs": None})
        )
        runtime = InterviewRuntime(
            coordinator,
            interview_id=context.interview_id,
            transport=transport,
            lifecycle=lifecycle,
            clock=clock,
            report_consumer=report_consumer,
            evaluator_inputs=context.evaluator_inputs,
            observer=observer,
            latency=latency,
        )
        transport.bind(runtime)
        return runtime
    except asyncio.CancelledError:
        cancelled = True
    except Exception as error:
        failed = True
        if isinstance(error, ControlError) and error.code == "incompatible":
            code = "incompatible"
    finally:
        if failed or cancelled:
            if runtime is not None:
                runtime._evaluator_inputs = None
            if coordinator is not None:
                coordinator._clear_private()
        # A failed construction must not retain the original-document envelope.
        del context
        shortlists = None
    if cancelled:
        raise asyncio.CancelledError("interview_control: construction_cancelled")
    raise ControlError(code)


async def start_bound_session(
    session: AgentSession[None], room: rtc.Room, runtime: InterviewRuntime
) -> None:
    await session.start(
        agent=StructuredInterviewAgent(runtime),
        room=room,
        room_options=room_io.RoomOptions(
            participant_identity=runtime.student_identity,
            video_input=False,
            audio_input=True,
            audio_output=True,
            text_input=False,
            text_output=False,
            close_on_disconnect=False,
        ),
        record=False,
        session_host=False,
    )
