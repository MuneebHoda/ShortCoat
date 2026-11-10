"""Pure private validation; generation, scheduling and delivery belong to later issues."""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from .base import ReportValidationError, invalid, parse
from .context import ReportContext
from .grounding import ExtractiveIndex
from .models import EvidenceQuote, ItemResult, Synthesis
from .scoring import validate_score_math

# Abstract advice is permitted without inventing facts about the applicant.
# Unknown factual prose must be extractive; this is deliberately conservative.
_ADVICE_VERBS = frozenset(
    "use describe explain clarify include reflect practice structure connect consider state "
    "summarize focus prepare avoid identify show pause outline compare".split()
)
_ADVICE_WORDS = frozenset(
    "a an the your you on in at with and or to for of before after next more less one "
    "specific example examples situation task action actions result results reflection "
    "role individual contribution contributions learning answer answers response responses "
    "question questions point points structure sequence context detail details concise "
    "clear clearly briefly directly why how what impact team communication teamwork "
    "professionalism leadership reasoning fit experience experiences evidence follow "
    "up steps step goal goals practice interview explain describe include reflect "
    "summarize focus prepare avoid identify show pause outline compare use state "
    "consider connect clarify".split()
)
_UNSAFE = re.compile(
    r"\b(?:accent|accents|ethnic\w*|racial\w*|race|racism|religio\w*|pregnan\w*|"
    r"marital|marriage|sexual\w*|gender\w*|disab\w*|nationality|national\s+origin|"
    r"protected\s+(?:trait|characteristic)\w*|age|foreign|native\s+speaker|liar|dishonest)\b|"
    r"\bmatch(?:ing|ed)?\b|\b(?:will|would|likely|unlikely|chance|predict\w*)\b.*"
    r"\b(?:residen\w*|rank\w*|admission|accept\w*)\b|"
    r"\b(?:actual|real|official)\s+faculty\s+(?:assessment|evaluation|rating)\b"
)


def _words(text: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text)).casefold()
    normalized = "".join(c for c in normalized if unicodedata.category(c) not in {"Mn", "Cf"})
    return tuple(re.findall(r"[^\W_]+", normalized))


def _safe_assessment(text: str) -> None:
    if _UNSAFE.search(" ".join(_words(text))):
        raise ValueError("inappropriate_assessment")


def _narrative(text: str, sources: ExtractiveIndex, *, advice: bool = True) -> None:
    _safe_assessment(text)
    if sources.supports(text):
        return
    words = _words(text)
    if advice and words and words[0] in _ADVICE_VERBS and set(words) <= _ADVICE_WORDS:
        return
    raise ValueError("unsupported_statement")


@dataclass(frozen=True, slots=True, repr=False)
class ReportOutcome:
    status: Literal[
        "complete", "partial", "insufficient_evidence", "unavailable", "validation_failed"
    ]
    report: Synthesis | None = None
    items: tuple[ItemResult, ...] = ()
    partial: bool = False

    def __repr__(self) -> str:
        return f"ReportOutcome(status={self.status!r})"


@dataclass(frozen=True, slots=True, repr=False, init=False)
class ReportValidator:
    context: ReportContext
    _support: Mapping[tuple[str, ...], ExtractiveIndex] = field(init=False, repr=False)

    def __init__(self, context: ReportContext) -> None:
        failed = False
        sources: list[tuple[str, ...]] = []
        support: dict[tuple[str, ...], ExtractiveIndex] = {}
        try:
            if type(context) is not ReportContext:
                raise ValueError("invalid_context")
            sources = [context.factual_sources(include_documents=True)]
            sources.extend(context.factual_sources(item.id) for item in context.items)
            sources.extend((fact.text,) for fact in context.facts)
            sources.extend(
                (entry.text,) for entry in (*context.delivery_support, *context.camera_support)
            )
            support = {source: ExtractiveIndex(source) for source in sources}
        except Exception:
            failed = True
        if failed:
            sources, support = [], {}
            del self, context
            invalid()
        object.__setattr__(self, "context", context)
        object.__setattr__(self, "_support", MappingProxyType(support))

    def __repr__(self) -> str:
        return "ReportValidator(<private>)"

    def _quote(self, quote: EvidenceQuote, item_id: str) -> None:
        for segment in self.context.completed_segments(item_id):
            if segment.id != quote.segment_id:
                continue
            for match in re.finditer(re.escape(quote.text), segment.text):
                before = segment.text[: match.start()].rstrip("\u200b\u200c\u200d\ufeff")
                after = segment.text[match.end() :].lstrip("\u200b\u200c\u200d\ufeff")
                if (
                    (quote.text[0].isalnum() or quote.text[0] == "_")
                    and before
                    and (before[-1].isalnum() or before[-1] == "_")
                ) or (
                    (quote.text[-1].isalnum() or quote.text[-1] == "_")
                    and after
                    and (after[0].isalnum() or after[0] == "_")
                ):
                    continue
                return
        raise ValueError("unsupported_quote")

    def _item(self, raw: object) -> ItemResult:
        if not self.context.state_available:
            raise ValueError("state_unavailable")
        item = parse(ItemResult, raw)
        selected = self.context.item(item.item_id)
        if not self.context.completed_segments(item.item_id):
            raise ValueError("missing_answer")
        eligible = self.context.eligible_domains(item.item_id)
        for evidence in item.domain_evidence:
            if evidence.domain not in self.context.domain_ids:
                raise ValueError("unknown_domain")
            if evidence.score != "NOT_ASSESSED" and evidence.domain not in eligible:
                raise ValueError("unelicited_domain")
            for quote in evidence.quotes:
                self._quote(quote, item.item_id)
                if (
                    evidence.domain == "COMM"
                    and "COMM" not in selected.scored_as
                    and "COMM_DELIVERY" in selected.scored_as
                    and any(
                        segment.id == quote.segment_id and segment.typed
                        for segment in self.context.completed_segments(item.item_id)
                    )
                ):
                    raise ValueError("typed_delivery_evidence")
        if item.star is not None and not selected.behavioral:
            raise ValueError("unexpected_star")
        if selected.behavioral and item.item_score is not None and item.star is None:
            raise ValueError("missing_star")
        answer_sources = self._support[self.context.factual_sources(item.item_id)]
        all_sources = self._support[self.context.factual_sources(include_documents=True)]
        _narrative(item.answer_summary, answer_sources, advice=False)
        for text in (*item.what_worked, *item.what_to_change):
            _narrative(text, answer_sources)
        for text in item.stronger_answer_outline:
            _narrative(text, all_sources, advice=False)
        if item.sample_answer is not None:
            _narrative(item.sample_answer, all_sources, advice=False)
        for opportunity in item.cv_opportunities:
            fact = self.context.fact(opportunity.source, opportunity.ref)
            _narrative(opportunity.how_to_use, self._support[(fact.text,)])
        for flag in item.flags:
            self._quote(flag.quote, item.item_id)
            _narrative(flag.coaching, answer_sources)
        return item

    def validate_item(self, raw: object) -> ItemResult:
        failed = False
        try:
            result = self._item(raw)
        except Exception:
            failed = True
        if failed:
            raw = None
            del self
            invalid()
        return result

    def _synthesis(self, raw: object, items: tuple[ItemResult, ...]) -> ReportOutcome:
        if not self.context.state_available:
            return ReportOutcome("unavailable")
        if not self.context.completed_segments():
            return ReportOutcome("insufficient_evidence", partial=self.context.partial)
        if type(items) is not tuple or len(items) > 64:
            raise ValueError("invalid_items")
        validated = tuple(self._item(item) for item in items)
        by_id = {item.item_id: item for item in validated}
        expected = {segment.item_id for segment in self.context.completed_segments()}
        if len(by_id) != len(validated) or set(by_id) != expected:
            raise ValueError("missing_or_duplicate_item")
        synthesis = parse(Synthesis, raw)
        feedback, sheet = synthesis.feedback, synthesis.score_sheet
        if len(feedback.items) != len(validated) or {i.item_id for i in feedback.items} != set(
            by_id
        ):
            raise ValueError("invalid_item_reference")
        if any(item != by_id[item.item_id] for item in feedback.items):
            raise ValueError("changed_item_result")
        if {entry.id for entry in sheet.domains} != self.context.domain_ids:
            raise ValueError("missing_domain")
        for entry in sheet.domains:
            for item_id in entry.items_asked:
                if item_id not in by_id or entry.id not in {
                    "COMM" if domain == "COMM_DELIVERY" else domain
                    for domain in self.context.item(item_id).scored_as
                }:
                    raise ValueError("invalid_domain_reference")
                if entry.score != "NOT_ASSESSED" and entry.id not in self.context.eligible_domains(
                    item_id
                ):
                    raise ValueError("unelicited_domain")
            supported = {
                quote
                for item_id in entry.items_asked
                for evidence in by_id[item_id].domain_evidence
                if evidence.domain == entry.id and evidence.score != "NOT_ASSESSED"
                for quote in evidence.quotes
            }
            if not set(entry.quotes) <= supported:
                raise ValueError("unsupported_domain_quote")
        sheet = validate_score_math(sheet, self.context.domains)
        all_sources = self._support[self.context.factual_sources(include_documents=True)]
        if sheet.global_rating is not None and sheet.global_rating.justification is not None:
            _narrative(sheet.global_rating.justification, all_sources)
        assessed = {entry.id: entry for entry in sheet.domains if entry.score != "NOT_ASSESSED"}
        summary = feedback.summary
        for entries, is_strongest in ((summary.strongest, True), (summary.weakest, False)):
            selected_domains = {summary_entry.domain for summary_entry in entries}
            if len(selected_domains) != len(entries) or not selected_domains <= assessed.keys():
                raise ValueError("invalid_summary_domain")
            for summary_entry in entries:
                score = assessed[summary_entry.domain].score
                other = [
                    row.score
                    for key, row in assessed.items()
                    if key not in selected_domains and isinstance(row.score, float)
                ]
                if (
                    not isinstance(score, float)
                    or other
                    and (score < max(other) if is_strongest else score > min(other))
                ):
                    raise ValueError("invalid_summary_rank")
        for strongest in summary.strongest:
            if strongest.quote not in assessed[strongest.domain].quotes:
                raise ValueError("unsupported_summary_quote")
            _narrative(strongest.why, all_sources)
        for weakest in summary.weakest:
            _narrative(weakest.fix, all_sources)
        if summary.model_answer is not None:
            answer = summary.model_answer
            scored = [item for item in validated if item.item_score is not None]
            if (
                answer.item_id not in by_id
                or not scored
                or by_id[answer.item_id].item_score
                != min(item.item_score for item in scored if item.item_score is not None)
            ):
                raise ValueError("invalid_model_answer")
            _narrative(answer.answer, all_sources, advice=False)
        flags = {flag for item in validated for flag in item.flags}
        if not set(sheet.flags) <= flags:
            raise ValueError("unsupported_flag")
        if not set(feedback.flags_coaching) <= {flag.coaching for flag in sheet.flags}:
            raise ValueError("unsupported_flag_coaching")
        question_sources = tuple(
            segment.text
            for segment in self.context.completed_segments()
            if self.context.item(segment.item_id).applicant_question
        )
        seen_questions: set[str] = set()
        for question in feedback.applicant_questions:
            if question.question in seen_questions or question.question not in question_sources:
                raise ValueError("unsupported_applicant_question")
            seen_questions.add(question.question)
            _narrative(question.why, all_sources)
            if question.better_alternative is not None:
                _narrative(question.better_alternative, all_sources)
        for comments, support in (
            (feedback.delivery, self.context.delivery_support),
            (feedback.camera_presence or (), self.context.camera_support),
        ):
            if len({comment.metric for comment in comments}) != len(comments):
                raise ValueError("duplicate_metric")
            for comment in comments:
                sources = tuple(entry.text for entry in support if entry.metric == comment.metric)
                if not sources or not self._support[sources].supports(comment.observation):
                    raise ValueError("unsupported_metric")
                _safe_assessment(comment.observation)
                _narrative(comment.tip, all_sources)
        if len(set(feedback.practice_next)) != 3:
            raise ValueError("duplicate_practice")
        for text in feedback.practice_next:
            _narrative(text, all_sources)
        if feedback.transcription_caveat is not None:
            _narrative(feedback.transcription_caveat, all_sources)
        return ReportOutcome(
            "partial" if self.context.partial else "complete",
            synthesis.model_copy(update={"score_sheet": sheet}),
            validated,
            self.context.partial,
        )

    def validate_synthesis(self, raw: object, items: tuple[ItemResult, ...]) -> ReportOutcome:
        failed = False
        try:
            result = self._synthesis(raw, items)
        except Exception:
            failed = True
        if failed:
            raw, items = None, ()
            del self
            invalid()
        return result

    def fallback(self, items: tuple[ItemResult, ...]) -> ReportOutcome:
        """Call only after the existing gateway exhausts its single repair.

        No failed synthesis, invented scores or generic filler are salvaged.
        This is a failed-generation outcome, never a completed assessment.
        """
        if not self.context.state_available:
            return ReportOutcome("unavailable")
        if not self.context.completed_segments():
            return ReportOutcome("insufficient_evidence", partial=self.context.partial)
        if type(items) is not tuple or len(items) > 64:
            items = ()
            del self
            invalid()
        kept: dict[str, ItemResult] = {}
        for item in items:
            try:
                valid = self.validate_item(item)
                kept.setdefault(valid.item_id, valid)
            except ReportValidationError:
                continue
        return ReportOutcome("validation_failed", items=tuple(kept.values()), partial=True)
