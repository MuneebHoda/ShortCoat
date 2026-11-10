"""Fake channel/clock tests for acknowledged, bounded and memory-only report delivery."""

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from livekit import rtc
from matchwise_agent.interview import TerminalSnapshot
from matchwise_agent.lifecycle import PostInterviewLease
from matchwise_agent.prompts import ConversationTurn
from matchwise_agent.report_delivery import (
    DeliveryOutcome,
    ReportDelivery,
    ReportDeliveryError,
    build_envelope,
    transcript_from_history,
)
from matchwise_core.report.base import parse
from matchwise_core.report.delivery import (
    REPORT_ACK_METHOD,
    REPORT_ENVELOPE_MAX_BYTES,
    REPORT_TOPIC,
    ReportEnvelope,
)
from matchwise_core.report.models import ItemResult, Synthesis
from matchwise_core.report.validation import ReportOutcome
from state_fixtures import FakeClock
from test_room_controls import binding

_FIXTURE = Path(__file__).resolve().parents[2] / "client/tests/fixtures/report_protocol.json"
_BASE: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))["envelope"]
PRIVATE = "SYNTHETIC_REPORT_DELIVERY_CANARY"
HISTORY = (
    ConversationTurn("assistant", "Tell me about a time you led a team.", item_id="SYN-1"),
    ConversationTurn("user", _BASE["transcript"][1]["text"], item_id="SYN-1"),
    ConversationTurn("assistant", "   "),
    ConversationTurn("user", f"Typed synthetic answer {PRIVATE}.", typed=True, item_id="SYN-2"),
)


def outcome(status: str = "complete") -> ReportOutcome:
    report = parse(Synthesis, _BASE["report"])
    if status in {"complete", "partial"}:
        return ReportOutcome(status, report, report.feedback.items, partial=status == "partial")  # type: ignore[arg-type]
    items = report.feedback.items if status == "validation_failed" else ()
    return ReportOutcome(status, None, items)  # type: ignore[arg-type]


class Channel:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.sent: list[tuple[str, dict[str, str]]] = []
        self.present = True
        self.on_send: Any = None
        self.fail = False
        self.advance = 0.0
        self.present_after: int | None = None
        self.checks = 0

    async def send_report(self, text: str, attributes: dict[str, str]) -> None:
        self.sent.append((text, dict(attributes)))
        self.clock.advance(self.advance)
        if self.on_send is not None:
            self.on_send(text, attributes)
        if self.fail:
            raise ConnectionError(f"private transport detail {PRIVATE}")

    def student_present(self) -> bool:
        self.checks += 1
        if self.present_after is not None and self.checks > self.present_after:
            self.present = True
        if not self.present:
            self.clock.advance(30)
        return self.present


class Harness:
    def __init__(self, **options: Any) -> None:
        self.interview_id = uuid4()
        self.student = f"student-{self.interview_id}"
        self.clock = FakeClock()
        self.channel = Channel(self.clock)
        self.outcomes: list[DeliveryOutcome] = []

        async def sink(value: DeliveryOutcome) -> None:
            self.outcomes.append(value)

        defaults: dict[str, Any] = {"ack_wait_seconds": 0.01, "poll_seconds": 0.001}
        self.delivery = ReportDelivery(
            self.channel, interview_id=self.interview_id, outcome_sink=sink, **(defaults | options)
        )
        self.lease = PostInterviewLease(cast(TerminalSnapshot, object()), self.clock)

    def envelope(self, status: str = "complete") -> ReportEnvelope:
        return build_envelope(self.interview_id, outcome(status), history=HISTORY)

    def ack(self, delivery_id: UUID, *, interview_id: UUID | None = None) -> str:
        return json.dumps(
            {
                "schemaVersion": 1,
                "interviewId": str(interview_id or self.interview_id),
                "deliveryId": str(delivery_id),
            }
        )


def test_transcript_projection_is_positional_and_drops_blank_turns() -> None:
    segments = transcript_from_history(HISTORY)
    assert [s.id for s in segments] == ["turn_0", "turn_1", "turn_3"]
    assert [s.speaker for s in segments] == ["interviewer", "student", "student"]
    assert [s.typed for s in segments] == [False, False, True]
    assert segments[0].item_id == "SYN-1"


@pytest.mark.parametrize(
    "status", ["complete", "partial", "insufficient_evidence", "validation_failed", "unavailable"]
)
def test_envelope_projection_follows_approved_outcome_states(status: str) -> None:
    h = Harness()
    envelope = h.envelope(status)
    assert envelope.status == status and envelope.interview_id == h.interview_id
    assert (envelope.report is not None) == (status in {"complete", "partial"})
    assert bool(envelope.items) == (status == "validation_failed")
    assert bool(envelope.transcript) == (status != "unavailable")
    assert h.envelope(status).delivery_id != envelope.delivery_id


def test_projection_failure_is_content_free() -> None:
    bad = ReportOutcome("complete", parse(Synthesis, _BASE["report"]))
    with pytest.raises(ReportDeliveryError) as error:
        build_envelope(uuid4(), bad, history=HISTORY[:1])  # Quotes now reference no segment.
    assert str(error.value) == "report_delivery: invalid_message"
    assert error.value.__cause__ is None and error.value.__context__ is None


def test_acknowledged_delivery_is_the_only_delivered_path(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        h = Harness()
        envelope = h.envelope()
        results: list[str] = []
        h.channel.on_send = lambda text, attrs: results.append(
            h.delivery.acknowledge(h.ack(UUID(attrs["mw.deliveryId"])), h.student).code
        )
        assert await h.delivery.deliver(envelope, h.lease) == "delivered"
        [(text, attributes)] = h.channel.sent
        assert attributes == {
            "mw.schemaVersion": "1",
            "mw.interviewId": str(h.interview_id),
            "mw.deliveryId": str(envelope.delivery_id),
        }
        assert ReportEnvelope.from_json(text, max_bytes=REPORT_ENVELOPE_MAX_BYTES) == envelope
        assert results == ["accepted"] and h.outcomes == ["delivered"]
        assert h.lease.closed and h.lease.snapshot is None and not h.delivery.active
        # Duplicate/late acknowledgements of a delivered report stay idempotent.
        late = h.delivery.acknowledge(h.ack(envelope.delivery_id), h.student)
        assert late.code == "duplicate" and h.outcomes == ["delivered"]

    with caplog.at_level(logging.DEBUG):
        asyncio.run(scenario())
    assert PRIVATE not in caplog.text and "clarified" not in caplog.text


def test_sending_without_acknowledgement_is_bounded_and_undelivered() -> None:
    async def scenario() -> None:
        h = Harness(max_sends=3)
        envelope = h.envelope()
        assert await h.delivery.deliver(envelope, h.lease) == "undelivered"
        assert len(h.channel.sent) == 3
        assert len({attrs["mw.deliveryId"] for _, attrs in h.channel.sent}) == 1
        assert h.outcomes == ["undelivered"] and h.lease.closed
        late = h.delivery.acknowledge(h.ack(envelope.delivery_id), h.student)
        assert late.code == "ended" and h.outcomes == ["undelivered"]

    asyncio.run(scenario())


def test_duplicate_and_resent_streams_are_acknowledged_once() -> None:
    async def scenario() -> None:
        h = Harness()
        envelope = h.envelope()
        codes: list[str] = []

        def on_send(text: str, attrs: dict[str, str]) -> None:
            if len(h.channel.sent) == 2:  # The first acknowledgement was lost in transit.
                ack = h.ack(UUID(attrs["mw.deliveryId"]))
                codes.extend(h.delivery.acknowledge(ack, h.student).code for _ in range(2))

        h.channel.on_send = on_send
        assert await h.delivery.deliver(envelope, h.lease) == "delivered"
        assert len(h.channel.sent) == 2 and codes == ["accepted", "duplicate"]
        assert h.outcomes == ["delivered"]

    asyncio.run(scenario())


@pytest.mark.parametrize("forgery", ["identity", "interview", "unknown", "malformed", "oversized"])
def test_forged_or_invalid_acknowledgements_never_count(forgery: str) -> None:
    async def scenario() -> None:
        h = Harness(max_sends=1)
        envelope = h.envelope()
        errors: list[str] = []

        def on_send(text: str, attrs: dict[str, str]) -> None:
            identity, payload = h.student, h.ack(envelope.delivery_id)
            if forgery == "identity":
                identity = f"agent-{h.interview_id}"
            elif forgery == "interview":
                payload = h.ack(envelope.delivery_id, interview_id=uuid4())
            elif forgery == "unknown":
                payload = h.ack(uuid4())
            elif forgery == "malformed":
                payload = payload.replace('"deliveryId"', '"report":"x","deliveryId"')
            else:
                payload = payload + " " * 4096
            try:
                errors.append(h.delivery.acknowledge(payload, identity).code)
            except ReportDeliveryError as error:
                assert PRIVATE not in str(error) and error.__cause__ is None
                errors.append(error.code)

        h.channel.on_send = on_send
        assert await h.delivery.deliver(envelope, h.lease) == "undelivered"
        expected = {
            "identity": "unauthorized",
            "interview": "unauthorized",
            "unknown": "stale",
        }.get(forgery, "invalid_message")
        assert errors == [expected] and h.outcomes == ["undelivered"]

    asyncio.run(scenario())


def test_acknowledgement_of_an_earlier_delivery_cannot_complete_a_later_one() -> None:
    async def scenario() -> None:
        h = Harness(max_sends=1)
        first = h.envelope()
        assert await h.delivery.deliver(first, h.lease) == "undelivered"
        second = h.envelope("partial")
        h.lease = PostInterviewLease(cast(TerminalSnapshot, object()), h.clock)
        codes: list[str] = []
        h.channel.on_send = lambda text, attrs: codes.append(
            h.delivery.acknowledge(h.ack(first.delivery_id), h.student).code
        )
        assert await h.delivery.deliver(second, h.lease) == "undelivered"
        assert codes == ["ended"] and h.outcomes == ["undelivered", "undelivered"]
        with pytest.raises(ReportDeliveryError, match="invalid_message"):
            await h.delivery.deliver(first, h.lease)  # A delivery ID is never reused.

    asyncio.run(scenario())


def test_absent_browser_is_never_sent_to_and_content_is_disposed_at_the_ceiling() -> None:
    async def scenario() -> None:
        h = Harness()
        h.channel.present = False
        assert await h.delivery.deliver(h.envelope(), h.lease) == "undelivered"
        assert not h.channel.sent and h.clock.now() >= 180
        assert h.lease.closed and h.outcomes == ["undelivered"]

    asyncio.run(scenario())


def test_reconnecting_browser_receives_the_report_within_the_ceiling() -> None:
    async def scenario() -> None:
        h = Harness()
        h.channel.present = False
        h.channel.present_after = 3  # Away for ~90 fake seconds, then reconnects.
        h.channel.on_send = lambda text, attrs: h.delivery.acknowledge(
            h.ack(UUID(attrs["mw.deliveryId"])), h.student
        )
        assert await h.delivery.deliver(h.envelope(), h.lease) == "delivered"
        assert len(h.channel.sent) == 1 and 0 < h.clock.now() < 180

    asyncio.run(scenario())


def test_delivery_ceiling_stops_resends_before_the_budget() -> None:
    async def scenario() -> None:
        h = Harness(max_sends=16)
        h.channel.advance = 70  # Each attempt consumes fake time toward the 180 s ceiling.
        assert await h.delivery.deliver(h.envelope(), h.lease) == "undelivered"
        assert len(h.channel.sent) == 3 and h.lease.closed

    asyncio.run(scenario())


def test_send_failures_count_toward_the_budget_without_leaking_detail(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        h = Harness(max_sends=2)
        h.channel.fail = True
        assert await h.delivery.deliver(h.envelope(), h.lease) == "undelivered"
        assert len(h.channel.sent) == 2 and h.outcomes == ["undelivered"]

    with caplog.at_level(logging.DEBUG):
        asyncio.run(scenario())
    assert PRIVATE not in caplog.text


def test_cancellation_disposes_content_without_reporting_an_outcome() -> None:
    async def scenario() -> None:
        h = Harness(ack_wait_seconds=30)
        task = asyncio.create_task(h.delivery.deliver(h.envelope(), h.lease))
        while not h.channel.sent:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert h.lease.closed and not h.delivery.active and not h.outcomes

    asyncio.run(scenario())


@pytest.mark.parametrize("problem", ["other_interview", "oversized", "closed_lease"])
def test_invalid_deliveries_send_nothing_and_dispose_the_lease(problem: str) -> None:
    async def scenario() -> None:
        h = Harness()
        envelope = h.envelope()
        if problem == "other_interview":
            envelope = envelope.model_copy(update={"interview_id": uuid4()})
        elif problem == "oversized":
            big = ConversationTurn("assistant", "x" * 32000)
            envelope = build_envelope(
                h.interview_id, outcome("insufficient_evidence"), history=(big,) * 80
            )
        else:
            h.lease.dispose()
        if problem == "closed_lease":
            assert await h.delivery.deliver(envelope, h.lease) == "undelivered"
        else:
            with pytest.raises(ReportDeliveryError, match="invalid_message"):
                await h.delivery.deliver(envelope, h.lease)
        assert not h.channel.sent and h.lease.closed

    asyncio.run(scenario())


def test_livekit_transport_targets_only_the_student_and_routes_acknowledgements(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        h, envelope, room, _, adapter = binding(tmp_path)
        room.remote_participants = {}  # type: ignore[attr-defined]
        assert not adapter.student_present()
        room.remote_participants = {envelope.student_identity: object()}  # type: ignore[attr-defined]
        assert adapter.student_present()
        delivery = ReportDelivery(adapter, interview_id=h.runtime.interview_id)
        adapter.bind_report_ack(delivery.acknowledge)
        await adapter.send_report("{}", {"mw.schemaVersion": "1"})
        text, options = room.local_participant.sent[-1]
        assert text == "{}" and options == {
            "topic": REPORT_TOPIC,
            "destination_identities": [envelope.student_identity],
            "attributes": {"mw.schemaVersion": "1"},
        }
        handler = room.local_participant.handlers[REPORT_ACK_METHOD]
        payload = json.dumps(
            {
                "schemaVersion": 1,
                "interviewId": str(h.runtime.interview_id),
                "deliveryId": str(uuid4()),
            }
        )
        reply = await handler(rtc.RpcInvocationData("r1", envelope.student_identity, payload, 5))
        assert json.loads(reply)["code"] == "stale"
        with pytest.raises(rtc.RpcError):
            await handler(rtc.RpcInvocationData("r2", "intruder", payload, 5))
        await h.runtime.aclose()
        assert REPORT_ACK_METHOD not in room.local_participant.handlers
        assert not adapter.student_present()
        with pytest.raises(Exception, match="unavailable"):
            await adapter.send_report("{}", {})

    asyncio.run(scenario())


def test_invalid_delivery_options_are_rejected() -> None:
    clock = FakeClock()
    for options in ({"max_sends": 0}, {"ack_wait_seconds": 0}, {"poll_seconds": float("nan")}):
        with pytest.raises(ReportDeliveryError):
            ReportDelivery(Channel(clock), interview_id=uuid4(), **options)


def test_items_only_fallback_keeps_validated_items() -> None:
    h = Harness()
    envelope = h.envelope("validation_failed")
    assert all(type(item) is ItemResult for item in envelope.items)
    assert envelope.report is None and envelope.transcript[1].id == "turn_1"
