"""Internal ITEM/SYNTHESIS contracts from Prompt Architecture §7; no transport."""

from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from matchwise_core.instructions.models import DomainId

from .base import Identifier, ReportModel, Text
from .scoring import GlobalScore, Score

Assessment = Score | Literal["NOT_ASSESSED"]


class EvidenceQuote(ReportModel):
    segment_id: Identifier
    text: Annotated[str, Field(min_length=1, max_length=2048)]

    @field_validator("text")
    @classmethod
    def bounded_quote(cls, value: str) -> str:
        if not 1 <= len(value.split()) <= 30:
            raise ValueError("invalid_quote")
        return value


Quotes = Annotated[tuple[EvidenceQuote, ...], Field(max_length=2)]
Strings = Annotated[tuple[Text, ...], Field(max_length=16)]


class DomainEvidence(ReportModel):
    domain: DomainId
    score: Assessment
    quotes: Quotes

    @model_validator(mode="after")
    def supported_score(self) -> Self:
        if (self.score == "NOT_ASSESSED") != (not self.quotes):
            raise ValueError("invalid_evidence")
        if len(set(self.quotes)) != len(self.quotes):
            raise ValueError("duplicate_quote")
        return self


class StarCheck(ReportModel):
    situation_task: bool | None
    action: bool | None
    result: bool | None
    reflection: bool | None
    i_statements: bool | None
    one_example: bool | None


class CvOpportunity(ReportModel):
    source: Literal["cv", "personal_statement"]
    ref: Identifier
    how_to_use: Text


class CoachingFlag(ReportModel):
    type: Literal["credibility", "professionalism", "safety"]
    quote: EvidenceQuote
    coaching: Text


class ItemResult(ReportModel):
    item_id: Identifier
    item_score: Score | None
    domain_evidence: Annotated[tuple[DomainEvidence, ...], Field(max_length=8)]
    star: StarCheck | None = None
    answer_summary: Text
    what_worked: Strings
    what_to_change: Strings
    stronger_answer_outline: Strings
    sample_answer: Text | None
    cv_opportunities: Annotated[tuple[CvOpportunity, ...], Field(max_length=32)]
    flags: Annotated[tuple[CoachingFlag, ...], Field(max_length=16)]

    @model_validator(mode="after")
    def unique_evidence(self) -> Self:
        if len({entry.domain for entry in self.domain_evidence}) != len(self.domain_evidence):
            raise ValueError("duplicate_domain")
        if self.item_score is not None and not any(
            entry.score != "NOT_ASSESSED" for entry in self.domain_evidence
        ):
            raise ValueError("unsupported_score")
        refs = [(entry.source, entry.ref) for entry in self.cv_opportunities]
        if len(set(refs)) != len(refs):
            raise ValueError("duplicate_fact")
        return self


class DomainScore(ReportModel):
    id: DomainId
    score: Assessment
    quotes: Quotes
    items_asked: Annotated[tuple[Identifier, ...], Field(max_length=64)]

    @model_validator(mode="after")
    def supported_score(self) -> Self:
        if (self.score == "NOT_ASSESSED") != (not self.quotes):
            raise ValueError("invalid_evidence")
        if self.score != "NOT_ASSESSED" and not self.items_asked:
            raise ValueError("missing_item_reference")
        if len(set(self.quotes)) != len(self.quotes) or len(set(self.items_asked)) != len(
            self.items_asked
        ):
            raise ValueError("duplicate_reference")
        return self


class GlobalAssessment(ReportModel):
    score: GlobalScore
    label: Text
    justification: Text | None = None


class ScoreSheet(ReportModel):
    domains: Annotated[tuple[DomainScore, ...], Field(min_length=1, max_length=8)]
    global_rating: GlobalAssessment | None = Field(alias="global")
    weighted_average: Score | None = None
    flags: Annotated[tuple[CoachingFlag, ...], Field(max_length=64)]

    @model_validator(mode="after")
    def unique_domains(self) -> Self:
        if len({entry.id for entry in self.domains}) != len(self.domains):
            raise ValueError("duplicate_domain")
        return self


class StrongDomain(ReportModel):
    domain: DomainId
    quote: EvidenceQuote
    why: Text


class WeakDomain(ReportModel):
    domain: DomainId
    fix: Text


class ModelAnswer(ReportModel):
    item_id: Identifier
    answer: Text


class Summary(ReportModel):
    strongest: Annotated[tuple[StrongDomain, ...], Field(max_length=2)]
    weakest: Annotated[tuple[WeakDomain, ...], Field(max_length=2)]
    model_answer: ModelAnswer | None


class ApplicantQuestion(ReportModel):
    question: Text
    strength: Literal["strong", "fair", "weak"]
    why: Text
    better_alternative: Text | None = None


class DeliveryComment(ReportModel):
    metric: Literal["pace", "fillers", "pauses", "length"]
    observation: Text
    tip: Text


class CameraComment(ReportModel):
    metric: Literal["eye_contact", "head_steadiness", "facial_engagement", "framing"]
    observation: Text
    tip: Text


class Feedback(ReportModel):
    summary: Summary
    items: Annotated[tuple[ItemResult, ...], Field(max_length=64)]
    applicant_questions: Annotated[tuple[ApplicantQuestion, ...], Field(max_length=32)]
    delivery: Annotated[tuple[DeliveryComment, ...], Field(max_length=4)]
    camera_presence: Annotated[tuple[CameraComment, ...], Field(max_length=4)] | None = None
    flags_coaching: Strings
    practice_next: Annotated[tuple[Text, ...], Field(min_length=3, max_length=3)]
    transcription_caveat: Text | None = None


class Synthesis(ReportModel):
    score_sheet: ScoreSheet
    feedback: Feedback


class ReportLevelFeedback(ReportModel):
    summary: Summary
    applicant_questions: Annotated[tuple[ApplicantQuestion, ...], Field(max_length=32)]
    delivery: Annotated[tuple[DeliveryComment, ...], Field(max_length=4)]
    camera_presence: Annotated[tuple[CameraComment, ...], Field(max_length=4)] | None = None
    flags_coaching: Strings
    practice_next: Annotated[tuple[Text, ...], Field(min_length=3, max_length=3)]
    transcription_caveat: Text | None = None


class ReportJudgments(ReportModel):
    score_sheet: ScoreSheet
    feedback: ReportLevelFeedback
