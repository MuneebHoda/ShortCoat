"""Pinned RTC callbacks and session options against the same real control coordinator."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from live_fixtures import make_instructions, make_plan
from livekit import rtc
from livekit.agents import AgentSession, JobRequest
from livekit.protocol import agent as agent_protocol
from livekit.protocol import models
from matchwise_agent.controls import ControlError
from matchwise_agent.main import accept_bound_job
from matchwise_agent.prompts import ConversationTurn
from matchwise_agent.room_controls import (
    LiveKitControlTransport,
    coordinator_from_context,
    start_bound_session,
)
from matchwise_core.interview_contracts import (
    CaptionMessage,
    ContextDispatch,
    ContextEnvelope,
    LiveContext,
)
from test_controls import Harness, make_runtime, ready, request


class Participant:
    def __init__(self, identity: str) -> None:
        self.identity = identity
        self.handlers: dict[str, Callable[[rtc.RpcInvocationData], Awaitable[str]]] = {}
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def register_rpc_method(
        self, name: str, handler: Callable[[rtc.RpcInvocationData], Awaitable[str]]
    ) -> None:
        assert name not in self.handlers
        self.handlers[name] = handler

    def unregister_rpc_method(self, name: str) -> None:
        self.handlers.pop(name, None)

    async def send_text(self, text: str, **kwargs: Any) -> None:
        self.sent.append((text, kwargs))


class Room:
    def __init__(self, context: ContextEnvelope) -> None:
        self.name = context.room_name
        self.local_participant = Participant(context.agent_identity)
        self.handlers: dict[str, Callable[[rtc.TextStreamReader, str], None]] = {}
        self.events: dict[str, Callable[..., None]] = {}

    def register_text_stream_handler(
        self, name: str, handler: Callable[[rtc.TextStreamReader, str], None]
    ) -> None:
        assert name not in self.handlers
        self.handlers[name] = handler

    def unregister_text_stream_handler(self, name: str) -> None:
        self.handlers.pop(name, None)

    def on(self, name: str, callback: Callable[..., None]) -> None:
        self.events[name] = callback

    def off(self, name: str, callback: Callable[..., None]) -> None:
        assert self.events.pop(name) == callback


class Session:
    def __init__(self) -> None:
        self.enabled: list[bool] = []
        self.input = SimpleNamespace(set_audio_enabled=self.enabled.append)
        self.shutdowns = 0
        self.options: dict[str, Any] = {}

    def shutdown(self, *, drain: bool) -> None:
        assert drain
        self.shutdowns += 1

    async def start(self, **kwargs: Any) -> None:
        self.options = kwargs


class Reader:
    def __init__(self, parts: list[str], attrs: dict[str, str]) -> None:
        self.parts = parts
        self.info = SimpleNamespace(attributes=attrs)
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[str]:
        for part in self.parts:
            yield part

    def close(self) -> None:
        self.closed = True


def context(tmp_path: Path, interview_id: UUID) -> ContextEnvelope:
    bundle = make_instructions(tmp_path)
    selection, _ = make_plan(bundle)
    return ContextEnvelope(
        schema_version=1,
        instruction_version=bundle.instruction_version,
        interview_id=interview_id,
        job_id="job-synthetic",
        room_name=f"mw-{interview_id}",
        student_identity=f"student-{interview_id}",
        agent_identity=f"agent-{interview_id}",
        target_minutes=15,
        selection=selection,
        context=LiveContext(
            applicant_type="us_md", program_type="university", styles=("traditional",)
        ),
    )


def binding(
    tmp_path: Path,
) -> tuple[Harness, ContextEnvelope, Room, Session, LiveKitControlTransport]:
    h = make_runtime(tmp_path / "coordinator")
    envelope = context(tmp_path / "envelope", h.runtime.interview_id)
    room, session = Room(envelope), Session()
    adapter = LiveKitControlTransport(
        cast(rtc.Room, room), cast(AgentSession[None], session), envelope
    )
    h.runtime.transport = adapter
    adapter.bind(h.runtime)
    return h, envelope, room, session, adapter


def attrs(h: Harness, request_id: UUID | None = None) -> dict[str, str]:
    return {
        "mw.schemaVersion": "1",
        "mw.interviewId": str(h.runtime.interview_id),
        "mw.requestId": str(request_id or uuid4()),
        "mw.revision": str(h.runtime.snapshot().revision),
        "mw.typed": "true",
    }


async def drain(adapter: LiveKitControlTransport) -> None:
    if adapter._tasks:
        await asyncio.gather(*tuple(adapter._tasks))


def test_context_factory_checks_instruction_compatibility(tmp_path: Path) -> None:
    envelope = context(tmp_path / "envelope", uuid4())
    h = make_runtime(tmp_path / "harness")
    bundle = make_instructions(tmp_path / "bundle")
    with pytest.raises(ControlError, match="incompatible"):
        coordinator_from_context(
            envelope.model_copy(update={"instruction_version": "other+12345678"}),
            bundle,
            clock=h.clock,
            rng=__import__("random").Random(1),
            model=h.model,
            speech=h.speech,
        )


@pytest.mark.parametrize("mismatch", ["room", "agent"])
def test_room_binding_rejects_wrong_transport_identity(tmp_path: Path, mismatch: str) -> None:
    envelope = context(tmp_path, uuid4())
    room, session = Room(envelope), Session()
    if mismatch == "room":
        room.name = "other-room"
    else:
        room.local_participant.identity = "other-agent"
    with pytest.raises(ControlError, match="unauthorized"):
        LiveKitControlTransport(cast(rtc.Room, room), cast(AgentSession[None], session), envelope)


def test_actual_rpc_invocation_uses_caller_and_returns_validated_ack(tmp_path: Path) -> None:
    async def scenario() -> None:
        h, _, room, _, adapter = binding(tmp_path)
        await ready(h)
        handler = room.local_participant.handlers["mw.pause"]
        good = rtc.RpcInvocationData(
            request_id="transport-request",
            caller_identity=h.runtime.student_identity,
            payload=request(h.runtime),
            response_timeout=5,
        )
        assert '"accepted":true' in await handler(good)
        forged = rtc.RpcInvocationData(
            request_id="forged",
            caller_identity="intruder",
            payload=request(h.runtime),
            response_timeout=5,
        )
        with pytest.raises(rtc.RpcError):
            await handler(forged)
        await h.runtime.aclose()
        assert not room.local_participant.handlers and not room.handlers and not room.events
        assert adapter._closed

    asyncio.run(scenario())


def test_one_lk_chat_handler_accepts_authorized_chunked_input_exactly_once(tmp_path: Path) -> None:
    async def scenario() -> None:
        h, _, room, session, adapter = binding(tmp_path)
        await ready(h)
        attributes = attrs(h)
        reader = Reader(["Synthetic ", "typed answer."], attributes)
        handler = room.handlers["lk.chat"]
        handler(cast(rtc.TextStreamReader, reader), h.runtime.student_identity)
        await drain(adapter)
        repeated = Reader(["Synthetic typed answer."], attributes)
        handler(cast(rtc.TextStreamReader, repeated), h.runtime.student_identity)
        await drain(adapter)
        turns = [turn for turn in h.runtime.coordinator.history if turn.role == "user"]
        assert len(turns) == 1 and turns[0].typed
        assert reader.closed and repeated.closed and len(room.handlers) == 1
        await start_bound_session(
            cast(AgentSession[None], session), cast(rtc.Room, room), h.runtime
        )
        options = session.options["room_options"]
        assert options.text_input is False and options.text_output is False
        assert options.close_on_disconnect is False and options.video_input is False
        assert options.participant_identity == h.runtime.student_identity
        assert session.options["record"] is False
        await h.runtime.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("bad", ["sender", "oversized", "marker", "revision", "extra", "binding"])
def test_invalid_typed_streams_never_enter_brain(tmp_path: Path, bad: str) -> None:
    async def scenario() -> None:
        h, _, room, _, adapter = binding(tmp_path)
        await ready(h)
        attributes, parts = attrs(h), ["Synthetic private text."]
        sender = h.runtime.student_identity
        if bad == "sender":
            sender = "forged"
        elif bad == "oversized":
            parts = ["x" * 16001]
        elif bad == "marker":
            attributes["mw.typed"] = "false"
        elif bad == "revision":
            attributes["mw.revision"] = "-1"
        elif bad == "extra":
            attributes["participantIdentity"] = sender
        else:
            attributes["mw.interviewId"] = str(uuid4())
        reader = Reader(parts, attributes)
        room.handlers["lk.chat"](cast(rtc.TextStreamReader, reader), sender)
        await drain(adapter)
        assert reader.closed and not [
            turn for turn in h.runtime.coordinator.history if turn.role == "user"
        ]
        assert all(
            "Synthetic private text" not in text
            for text, options in room.local_participant.sent
            if options["topic"] == "mw.error"
        )
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_caption_publisher_uses_bound_agent_finality_and_recipient(tmp_path: Path) -> None:
    async def scenario() -> None:
        h, envelope, room, _, adapter = binding(tmp_path)
        for turn in [
            ConversationTurn("assistant", "Approved synthetic delivered speech."),
            ConversationTurn("user", "Synthetic typed answer.", typed=True),
        ]:
            await adapter.caption(turn)
        for text, options in room.local_participant.sent:
            assert options["topic"] == "lk.transcription"
            assert options["destination_identities"] == [envelope.student_identity]
            assert "sender_identity" not in options
            parsed = CaptionMessage(text=text, attributes=options["attributes"])
            assert parsed.attributes["lk.transcription_final"] == "true"
        assert room.local_participant.sent[-1][1]["attributes"]["mw.typed"] == "true"
        with pytest.raises(ValueError):
            await adapter.caption(ConversationTurn("assistant", "<<action=close>>"))
        await h.runtime.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("valid", [True, False])
def test_public_job_acceptance_binds_identity_without_ticket_metadata(valid: bool) -> None:
    async def scenario() -> None:
        dispatch = ContextDispatch(interview_id=uuid4(), ticket="a" * 43)
        accepted: list[Any] = []
        rejected: list[bool] = []

        async def accept(value: Any) -> None:
            accepted.append(value)

        async def reject(value: bool) -> None:
            rejected.append(value)

        job = agent_protocol.Job(
            id="job-synthetic",
            agent_name="matchwise-interviewer",
            room=models.Room(name=dispatch.room_name if valid else "wrong"),
            metadata=dispatch.model_dump_json(by_alias=True),
        )
        await accept_bound_job(
            JobRequest(job=job, on_accept=accept, on_reject=reject),
            agent_name="matchwise-interviewer",
        )
        if valid:
            assert accepted[0].identity == dispatch.agent_identity and accepted[0].metadata == ""
            assert not rejected
        else:
            assert rejected == [True] and not accepted

    asyncio.run(scenario())
