"""Immutable, private validation inputs; this module does not generate a report."""

from dataclasses import dataclass, field
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from matchwise_core.instructions.models import DomainId, Domains, ScoredAs
from matchwise_core.interview_contracts import EVALUATOR_TEXT_MAX_BYTES, EvaluatorInputs

from .base import REPORT_MAX_BYTES, Identifier, ReportModel, Text, invalid
from .grounding import extractive_supported

MAX_ITEMS = 64
MAX_SEGMENTS = 512
MAX_FACTS = 512
MAX_CONTEXT_TEXT_BYTES = 4 * EVALUATOR_TEXT_MAX_BYTES
Source = Literal["cv", "personal_statement"]
DeliveryMetric = Literal["pace", "fillers", "pauses", "length"]
CameraMetric = Literal["eye_contact", "head_steadiness", "facial_engagement", "framing"]
SegmentIds = Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=MAX_SEGMENTS)]


class AskedItem(ReportModel):
    id: Identifier
    scored_as: Annotated[tuple[ScoredAs, ...], Field(max_length=9)]
    behavioral: bool = False
    applicant_question: bool = False

    @field_validator("scored_as")
    @classmethod
    def unique_domains(cls, value: tuple[ScoredAs, ...]) -> tuple[ScoredAs, ...]:
        if len(set(value)) != len(value):
            raise ValueError("duplicate_domain")
        return value


class AnswerSegment(ReportModel):
    id: Identifier
    item_id: Identifier
    role: Literal["user", "assistant"]
    text: Annotated[str, Field(min_length=1, max_length=32768)] = Field(repr=False)
    typed: bool = False
    completed: bool = True

    @model_validator(mode="after")
    def valid_segment(self) -> Self:
        if not self.text.strip() or self.role == "assistant" and self.typed:
            raise ValueError("invalid_segment")
        return self


class SourceFact(ReportModel):
    source: Source
    ref: Identifier
    text: Text = Field(repr=False)

    @field_validator("text")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("invalid_fact")
        return value


class _MetricSupport(ReportModel):
    segment_ids: SegmentIds
    text: Text = Field(repr=False)

    @model_validator(mode="after")
    def valid_support(self) -> Self:
        if not self.text.strip() or len(set(self.segment_ids)) != len(self.segment_ids):
            raise ValueError("invalid_support")
        return self


class DeliverySupport(_MetricSupport):
    metric: DeliveryMetric


class CameraSupport(_MetricSupport):
    metric: CameraMetric


def _models[T: ReportModel](values: tuple[T, ...], model: type[T], maximum: int) -> tuple[T, ...]:
    if type(values) is not tuple or len(values) > maximum:
        raise ValueError("invalid_context")
    if any(type(value) is not model for value in values):
        raise ValueError("invalid_context")
    return tuple(model.model_validate(value) for value in values)


def _validated(
    items: tuple[AskedItem, ...],
    segments: tuple[AnswerSegment, ...],
    domains: Domains,
    documents: EvaluatorInputs | None,
    facts: tuple[SourceFact, ...],
    partial: bool,
    state_available: bool,
    delivery_support: tuple[DeliverySupport, ...],
    camera_support: tuple[CameraSupport, ...],
) -> tuple[
    tuple[AskedItem, ...],
    tuple[AnswerSegment, ...],
    Domains,
    EvaluatorInputs,
    tuple[SourceFact, ...],
    tuple[DeliverySupport, ...],
    tuple[CameraSupport, ...],
]:
    if (
        type(domains) is not Domains
        or type(partial) is not bool
        or type(state_available) is not bool
    ):
        raise ValueError("invalid_context")
    if documents is not None and type(documents) is not EvaluatorInputs:
        raise ValueError("invalid_context")
    domain_json = domains.model_dump_json(by_alias=True, warnings="error")
    if len(domain_json.encode("utf-8")) > REPORT_MAX_BYTES:
        raise ValueError("invalid_context")
    domains = Domains.model_validate_json(domain_json)
    documents = (
        EvaluatorInputs()
        if documents is None
        else EvaluatorInputs(
            cv_text=documents.cv_text,
            personal_statement_text=documents.personal_statement_text,
        )
    )
    items = _models(items, AskedItem, MAX_ITEMS)
    segments = _models(segments, AnswerSegment, MAX_SEGMENTS)
    facts = _models(facts, SourceFact, MAX_FACTS)
    delivery_support = _models(delivery_support, DeliverySupport, 4)
    camera_support = _models(camera_support, CameraSupport, 4)
    item_ids = {item.id for item in items}
    segment_ids = {segment.id for segment in segments}
    domain_ids = {domain.id for domain in domains.domains}
    if (
        len(item_ids) != len(items)
        or len(segment_ids) != len(segments)
        or any(segment.item_id not in item_ids for segment in segments)
        or any(
            ("COMM" if domain == "COMM_DELIVERY" else domain) not in domain_ids
            for item in items
            for domain in item.scored_as
        )
        or len({(fact.source, fact.ref) for fact in facts}) != len(facts)
        or len({support.metric for support in delivery_support}) != len(delivery_support)
        or len({support.metric for support in camera_support}) != len(camera_support)
    ):
        raise ValueError("invalid_context")
    size = sum(len(segment.text.encode("utf-8")) for segment in segments)
    size += sum(len(fact.text.encode("utf-8")) for fact in facts)
    size += sum(
        len(text.encode("utf-8"))
        for text in (
            documents.cv_text,
            documents.personal_statement_text,
            *(support.text for support in (*delivery_support, *camera_support)),
        )
        if text is not None
    )
    if size > MAX_CONTEXT_TEXT_BYTES:
        raise ValueError("invalid_context")
    for fact in facts:
        document = documents.cv_text if fact.source == "cv" else documents.personal_statement_text
        if document is None or not extractive_supported(fact.text, (document,)):
            raise ValueError("unsupported_fact")
    completed = {
        segment.id: segment for segment in segments if segment.role == "user" and segment.completed
    }
    for support in (*delivery_support, *camera_support):
        if any(identifier not in completed for identifier in support.segment_ids):
            raise ValueError("invalid_support")
        if isinstance(support, DeliverySupport) and any(
            completed[identifier].typed for identifier in support.segment_ids
        ):
            raise ValueError("invalid_support")
    return items, segments, domains, documents, facts, delivery_support, camera_support


@dataclass(frozen=True, slots=True, repr=False, init=False)
class ReportContext:
    items: tuple[AskedItem, ...]
    segments: tuple[AnswerSegment, ...]
    domains: Domains
    documents: EvaluatorInputs = field(repr=False)
    facts: tuple[SourceFact, ...] = field(repr=False)
    partial: bool
    state_available: bool
    delivery_support: tuple[DeliverySupport, ...] = field(repr=False)
    camera_support: tuple[CameraSupport, ...] = field(repr=False)

    def __init__(
        self,
        items: tuple[AskedItem, ...],
        segments: tuple[AnswerSegment, ...],
        domains: Domains,
        documents: EvaluatorInputs | None = None,
        facts: tuple[SourceFact, ...] = (),
        partial: bool = False,
        state_available: bool = True,
        delivery_support: tuple[DeliverySupport, ...] = (),
        camera_support: tuple[CameraSupport, ...] = (),
    ) -> None:
        failed = False
        result = None
        try:
            result = _validated(
                items,
                segments,
                domains,
                documents,
                facts,
                partial,
                state_available,
                delivery_support,
                camera_support,
            )
        except Exception:
            failed = True
        if failed:
            del self, items, segments, domains, documents, facts, delivery_support, camera_support
            invalid()
        assert result is not None
        names = (
            "items",
            "segments",
            "domains",
            "documents",
            "facts",
            "delivery_support",
            "camera_support",
        )
        for name, value in zip(names, result, strict=True):
            object.__setattr__(self, name, value)
        object.__setattr__(self, "partial", partial)
        object.__setattr__(self, "state_available", state_available)

    def __repr__(self) -> str:
        return "ReportContext(<private>)"

    def __str__(self) -> str:
        return repr(self)

    @property
    def item_ids(self) -> frozenset[str]:
        return frozenset(item.id for item in self.items)

    @property
    def segment_ids(self) -> frozenset[str]:
        return frozenset(segment.id for segment in self.segments)

    @property
    def domain_ids(self) -> frozenset[DomainId]:
        return frozenset(domain.id for domain in self.domains.domains)

    def item(self, identifier: str) -> AskedItem:
        for item in self.items:
            if item.id == identifier:
                return item
        del self, identifier
        invalid()

    def fact(self, source: Source, reference: str) -> SourceFact:
        for fact in self.facts:
            if fact.source == source and fact.ref == reference:
                return fact
        del self, source, reference
        invalid()

    def completed_segments(self, item_id: str | None = None) -> tuple[AnswerSegment, ...]:
        if item_id is not None:
            self.item(item_id)
        if not self.state_available:
            return ()
        return tuple(
            segment
            for segment in self.segments
            if segment.role == "user"
            and segment.completed
            and (item_id is None or segment.item_id == item_id)
        )

    def eligible_domains(self, item_id: str) -> frozenset[DomainId]:
        item = self.item(item_id)
        segments = self.completed_segments(item_id)
        if not segments:
            return frozenset()
        spoken = any(not segment.typed for segment in segments)
        result: set[DomainId] = set()
        for domain in item.scored_as:
            if domain == "COMM_DELIVERY":
                if spoken:
                    result.add("COMM")
            else:
                result.add(domain)
        return frozenset(result)

    def factual_sources(
        self, item_id: str | None = None, *, include_documents: bool = False
    ) -> tuple[str, ...]:
        sources = tuple(segment.text for segment in self.completed_segments(item_id))
        if not self.state_available:
            return ()
        if include_documents:
            sources += tuple(fact.text for fact in self.facts)
        return sources
