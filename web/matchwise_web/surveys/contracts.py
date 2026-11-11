"""Closed survey inputs; no client identity, timestamps or free text."""

from typing import Annotated, Literal, Self

from matchwise_core.interview_contracts import WireModel
from pydantic import UUID4, Field, model_validator

Context = Literal["pre_interview", "post_report", "coming_soon"]
SURVEY_BODY_BYTES = 4096
Rating = Annotated[int, Field(ge=1, le=5)]
ANSWERS = (
    "confidence_before",
    "usefulness",
    "realism",
    "confidence_after",
    "would_pay",
    "price_band",
)


class SurveyRequest(WireModel):
    schema_version: Literal[1]
    submission_id: UUID4
    context: Context
    interview_id: UUID4 | None = None
    confidence_before: Rating | None = None
    usefulness: Rating | None = None
    realism: Rating | None = None
    confidence_after: Rating | None = None
    would_pay: Literal["yes", "maybe", "no"] | None = None
    price_band: Literal["5", "10", "15", "20_plus", "wont_pay"] | None = None

    @model_validator(mode="after")
    def context_fields(self) -> Self:
        permitted = {
            "pre_interview": {"confidence_before"},
            "post_report": set(ANSWERS) - {"confidence_before"},
            "coming_soon": {"would_pay", "price_band"},
        }[self.context]
        if any(getattr(self, field) is not None for field in set(ANSWERS) - permitted):
            raise ValueError("invalid_context")
        if (self.interview_id is None) != (self.context == "coming_soon"):
            raise ValueError("invalid_context")
        return self
