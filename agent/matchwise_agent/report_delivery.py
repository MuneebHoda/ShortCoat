"""Ephemeral `mw.report` delivery with browser acknowledgement and bounded resend (#39).

Delivery starts the approved post-interview handover clock (`PostInterviewLease`,
180 s from handover). A report counts as delivered only when the intended student
identity acknowledges this session's delivery ID after validating the envelope;
sending bytes alone is not delivery. Every exit path (acknowledgement, resend
budget exhausted, student absent past the ceiling, cancellation) drops the
serialized report and disposes the lease. Only a content-free outcome leaves.
"""

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Literal, Protocol
from uuid import UUID, uuid4

from matchwise_core.interview_contracts import ContractError
from matchwise_core.metrics.delivery import DeliveryMetrics
from matchwise_core.report.delivery import (
    REPORT_ACK_MAX_BYTES,
    REPORT_ENVELOPE_MAX_BYTES,
    ReportAck,
    ReportAckResult,
    ReportEnvelope,
    TranscriptSegment,
)
from matchwise_core.report.validation import ReportOutcome

from .lifecycle import PostInterviewLease
from .prompts import ConversationTurn

DeliveryOutcome = Literal["delivered", "undelivered"]

# Implementation bounds within the approved ceiling; not new product policy.
ACK_WAIT_SECONDS = 15.0
MAX_SENDS = 4
PRESENCE_POLL_SECONDS = 1.0
SEND_TIMEOUT_SECONDS = 30.0


class ReportDeliveryError(ValueError):
    def __init__(self, code: Literal["unauthorized", "invalid_message"]) -> None:
        self.code = code
        super().__init__(f"report_delivery: {code}")


def _fail(code: Literal["unauthorized", "invalid_message"]) -> ReportDeliveryError:
    error = ReportDeliveryError(code)
    error.__cause__ = error.__context__ = None
    return error


class ReportChannel(Protocol):
    async def send_report(self, text: str, attributes: dict[str, str]) -> None: ...

    def student_present(self) -> bool: ...


def transcript_from_history(
    history: tuple[ConversationTurn, ...],
) -> tuple[TranscriptSegment, ...]:
    """Positional `turn_<n>` IDs over the finalized history, matching evaluator quotes."""
    return tuple(
        TranscriptSegment(
            id=f"turn_{index}",
            speaker="interviewer" if turn.role == "assistant" else "student",
            item_id=turn.item_id,
            typed=turn.typed and turn.role == "user",
            text=turn.text,
        )
        for index, turn in enumerate(history)
        if turn.text.strip()
    )


def build_envelope(
    interview_id: UUID,
    outcome: ReportOutcome,
    *,
    history: tuple[ConversationTurn, ...],
    delivery: DeliveryMetrics | None = None,
) -> ReportEnvelope:
    """Project a validated outcome; private inputs and rubric content have no field here."""
    failed = False
    result: ReportEnvelope | None = None
    try:
        unavailable = outcome.status == "unavailable"
        result = ReportEnvelope(
            schema_version=1,
            interview_id=interview_id,
            delivery_id=uuid4(),
            status=outcome.status,
            report=outcome.report,
            items=outcome.items if outcome.status == "validation_failed" else (),
            delivery=None if unavailable else delivery,
            transcript=() if unavailable else transcript_from_history(history),
        )
    except Exception:
        failed = True
    finally:
        history = ()
    if failed:
        raise _fail("invalid_message")
    assert result is not None
    return result


class ReportDelivery:
    """One-session delivery owner. Bind `acknowledge` to the `mw.reportAck` RPC."""

    def __init__(
        self,
        channel: ReportChannel,
        *,
        interview_id: UUID,
        outcome_sink: Callable[[DeliveryOutcome], Awaitable[None]] | None = None,
        ack_wait_seconds: float = ACK_WAIT_SECONDS,
        max_sends: int = MAX_SENDS,
        poll_seconds: float = PRESENCE_POLL_SECONDS,
        send_timeout_seconds: float = SEND_TIMEOUT_SECONDS,
    ) -> None:
        if (
            interview_id.version != 4
            or type(max_sends) is not int
            or not 1 <= max_sends <= 16
            or not all(
                type(value) in (int, float) and 0 < value <= 60
                for value in (ack_wait_seconds, poll_seconds, send_timeout_seconds)
            )
        ):
            raise _fail("invalid_message")
        self._channel = channel
        self._interview_id = interview_id
        self._student_identity = f"student-{interview_id}"
        self._sink = outcome_sink
        self._ack_wait = float(ack_wait_seconds)
        self._max_sends = max_sends
        self._poll = float(poll_seconds)
        self._send_timeout = float(send_timeout_seconds)
        self._active: UUID | None = None
        self._acked = asyncio.Event()
        # Delivery IDs only (no content), to answer duplicate/late acknowledgements.
        self._finished: OrderedDict[UUID, bool] = OrderedDict()

    @property
    def active(self) -> bool:
        return self._active is not None

    async def _wait(self, seconds: float) -> None:
        try:
            async with asyncio.timeout(seconds):
                await self._acked.wait()
        except TimeoutError:
            pass

    async def deliver(self, envelope: ReportEnvelope, lease: PostInterviewLease) -> DeliveryOutcome:
        if (
            self._active is not None
            or type(envelope) is not ReportEnvelope
            or envelope.interview_id != self._interview_id
            or envelope.delivery_id in self._finished
        ):
            lease.dispose()
            raise _fail("invalid_message")
        text = envelope.model_dump_json(by_alias=True)
        delivery_id = envelope.delivery_id
        del envelope
        if len(text.encode("utf-8")) > REPORT_ENVELOPE_MAX_BYTES:
            text = ""
            lease.dispose()
            raise _fail("invalid_message")
        attributes = {
            "mw.schemaVersion": "1",
            "mw.interviewId": str(self._interview_id),
            "mw.deliveryId": str(delivery_id),
        }
        self._active = delivery_id
        self._acked = asyncio.Event()
        delivered = False
        try:
            lease.begin_delivery()
            sends = 0
            while not self._acked.is_set() and not lease.poll():
                if not self._channel.student_present():
                    # A disconnected browser is waited for within the ceiling, never resent to.
                    await self._wait(self._poll)
                    continue
                if sends >= self._max_sends:
                    break
                sends += 1
                try:
                    async with asyncio.timeout(self._send_timeout):
                        await self._channel.send_report(text, attributes)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # A failed send counts toward the bounded budget; no error detail is kept.
                    pass
                await self._wait(self._ack_wait)
            delivered = self._acked.is_set()
        except RuntimeError:
            delivered = False  # The lease was already closed; nothing may be sent.
        finally:
            text = ""
            attributes.clear()
            self._active = None
            self._finished[delivery_id] = delivered
            while len(self._finished) > 8:
                self._finished.popitem(last=False)
            lease.dispose()
        outcome: DeliveryOutcome = "delivered" if delivered else "undelivered"
        if self._sink is not None:
            try:
                async with asyncio.timeout(31):
                    await self._sink(outcome)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass  # Metadata recording is best effort and never retains error detail.
        return outcome

    def acknowledge(self, payload: str, caller_identity: str) -> ReportAckResult:
        # Authenticate the transport sender before reading any payload.
        if caller_identity != self._student_identity:
            raise _fail("unauthorized")
        try:
            ack = ReportAck.from_json(payload, max_bytes=REPORT_ACK_MAX_BYTES)
        except ContractError:
            raise _fail("invalid_message") from None
        if ack.interview_id != self._interview_id:
            raise _fail("unauthorized")
        code: Literal["accepted", "duplicate", "stale", "ended"]
        if ack.delivery_id == self._active:
            code = "duplicate" if self._acked.is_set() else "accepted"
            self._acked.set()
        elif ack.delivery_id in self._finished:
            code = "duplicate" if self._finished[ack.delivery_id] else "ended"
        else:
            code = "stale"
        return ReportAckResult(
            schema_version=1,
            interview_id=self._interview_id,
            delivery_id=ack.delivery_id,
            code=code,
        )
