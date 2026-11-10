"""Versioned report-delivery wire contract (#39): envelope, acknowledgement and result.

`ReportEnvelope` is the only report-bearing message that reaches the browser. It
carries the already validated #12 projection, code-measured delivery numbers and
the in-memory transcript needed for the PDF appendix. Rubrics, anchors, prompts,
banks, private markers, original documents and source facts are never part of it.
Camera aggregates stay on the approved `mw.getCameraMetrics` RPC and are omitted
while camera feedback is disabled.
"""

from typing import Annotated, Literal, Self

from pydantic import UUID4, Field, model_validator

from matchwise_core.interview_contracts import CONTROL_MAX_BYTES, Identifier, WireModel
from matchwise_core.metrics.delivery import DeliveryMetrics

from .models import CoachingFlag, EvidenceQuote, ItemResult, Synthesis

REPORT_TOPIC = "mw.report"
REPORT_ACK_METHOD = "mw.reportAck"
# Bounded by the #12 parse limit for the report plus a transcript and metrics margin.
REPORT_ENVELOPE_MAX_BYTES = 2_097_152
REPORT_ACK_MAX_BYTES = CONTROL_MAX_BYTES
TRANSCRIPT_MAX_SEGMENTS = 1024
TRANSCRIPT_SEGMENT_MAX_BYTES = 32768
REPORT_STREAM_ATTRIBUTES = frozenset({"mw.schemaVersion", "mw.interviewId", "mw.deliveryId"})

EnvelopeStatus = Literal[
    "complete", "partial", "insufficient_evidence", "validation_failed", "unavailable"
]


class TranscriptSegment(WireModel):
    """One finalized turn. IDs are positional (`turn_<n>`) and referenced by quotes."""

    id: Identifier
    speaker: Literal["interviewer", "student"]
    item_id: Identifier | None
    typed: bool
    text: Annotated[str, Field(min_length=1, max_length=TRANSCRIPT_SEGMENT_MAX_BYTES)] = Field(
        repr=False
    )

    @model_validator(mode="after")
    def safe_segment(self) -> Self:
        if (
            not self.text.strip()
            or len(self.text.encode("utf-8")) > TRANSCRIPT_SEGMENT_MAX_BYTES
            or (self.speaker == "interviewer" and self.typed)
        ):
            raise ValueError("invalid_segment")
        return self


def _quotes(report: Synthesis | None, items: tuple[ItemResult, ...]) -> list[EvidenceQuote]:
    flags: list[CoachingFlag] = []
    quotes: list[EvidenceQuote] = []
    results = items
    if report is not None:
        results = report.feedback.items
        flags.extend(report.score_sheet.flags)
        quotes.extend(entry.quote for entry in report.feedback.summary.strongest)
        for domain in report.score_sheet.domains:
            quotes.extend(domain.quotes)
    for item in results:
        flags.extend(item.flags)
        for entry in item.domain_evidence:
            quotes.extend(entry.quotes)
    quotes.extend(flag.quote for flag in flags)
    return quotes


class ReportEnvelope(WireModel):
    schema_version: Literal[1]
    interview_id: UUID4
    delivery_id: UUID4
    status: EnvelopeStatus
    report: Synthesis | None
    items: Annotated[tuple[ItemResult, ...], Field(max_length=64)]
    delivery: DeliveryMetrics | None
    transcript: Annotated[tuple[TranscriptSegment, ...], Field(max_length=TRANSCRIPT_MAX_SEGMENTS)]

    def __repr__(self) -> str:
        return f"ReportEnvelope(status={self.status!r})"

    def __str__(self) -> str:
        return repr(self)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        assessed = self.status in {"complete", "partial"}
        if assessed != (self.report is not None):
            raise ValueError("invalid_status")
        # A complete report carries its items inside feedback; only the approved
        # validation fallback carries independently revalidated items alone.
        if self.items and self.status != "validation_failed":
            raise ValueError("invalid_items")
        # Lost state has no recoverable content at all.
        if self.status == "unavailable" and (self.transcript or self.delivery is not None):
            raise ValueError("invalid_unavailable")
        identifiers = [segment.id for segment in self.transcript]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("duplicate_segment")
        results = self.report.feedback.items if self.report is not None else self.items
        if len({item.item_id for item in results}) != len(results):
            raise ValueError("duplicate_item")
        students = {segment.id for segment in self.transcript if segment.speaker == "student"}
        # Grounding was validated by the producer; the wire only proves that every
        # quote belongs to this envelope's own student transcript.
        if any(quote.segment_id not in students for quote in _quotes(self.report, self.items)):
            raise ValueError("unknown_segment")
        return self


class ReportAck(WireModel):
    """Sent by the intended browser only after it has validated the whole envelope."""

    schema_version: Literal[1]
    interview_id: UUID4
    delivery_id: UUID4


class ReportAckResult(WireModel):
    schema_version: Literal[1]
    interview_id: UUID4
    delivery_id: UUID4
    code: Literal["accepted", "duplicate", "stale", "ended"]
