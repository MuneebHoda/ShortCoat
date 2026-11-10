"""Small public event vocabulary; ownership and timestamps are server-owned."""

from typing import Literal, Self

from matchwise_core.interview_contracts import WireModel
from pydantic import UUID4, Field, model_validator

EVENT_BODY_BYTES = 4096


class ClientEvent(WireModel):
    schema_version: Literal[1]
    event_id: UUID4
    type: Literal[
        "visit",
        "setup_started",
        "coming_soon_specialty_tapped",
        "coming_soon_viewed",
        "report_viewed",
        "pdf_downloaded",
    ]
    props: dict[str, object] = Field(max_length=0, repr=False)
    interview_id: UUID4 | None = None

    @model_validator(mode="after")
    def interview_scope(self) -> Self:
        if (self.type in {"report_viewed", "pdf_downloaded"}) != (self.interview_id is not None):
            raise ValueError("invalid_event_scope")
        return self
