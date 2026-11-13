"""Small public event vocabulary; ownership and timestamps are server-owned."""

from typing import Literal, Self

from matchwise_core.interview_contracts import WireModel
from pydantic import UUID4, Field, model_validator

from ..db.schema import COMING_SOON_SPECIALTIES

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
    # Only a coming-soon tap may name its specialty, from a fixed list (#114).
    props: dict[str, object] = Field(max_length=1, repr=False)
    interview_id: UUID4 | None = None

    @model_validator(mode="after")
    def interview_scope(self) -> Self:
        if (self.type in {"report_viewed", "pdf_downloaded"}) != (self.interview_id is not None):
            raise ValueError("invalid_event_scope")
        if self.props and (
            self.type != "coming_soon_specialty_tapped"
            or set(self.props) != {"specialty"}
            or self.props["specialty"] not in COMING_SOON_SPECIALTIES
        ):
            raise ValueError("invalid_event_properties")
        return self

    @property
    def specialty(self) -> str | None:
        value = self.props.get("specialty")
        return value if isinstance(value, str) else None
