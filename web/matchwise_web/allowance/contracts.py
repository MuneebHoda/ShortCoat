"""The approved allowance read response contains no private identity data."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

AllowanceReason = Literal[
    "active_interview", "admission_paused", "capacity_unavailable", "allowance_unavailable"
]


class AllowanceStatus(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, alias_generator=to_camel, populate_by_name=True
    )

    can_start: bool
    reason: AllowanceReason | None
    next_free_at: AwareDatetime | None
    has_grant: bool


class AdmissionStatus(BaseModel):
    """Admin/release view (#109): the pause and status counts only, no identities."""

    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, alias_generator=to_camel, populate_by_name=True
    )

    paused: bool
    changed_at: AwareDatetime
    pending: int = Field(ge=0)
    started: int = Field(ge=0)
    capacity: int = Field(ge=1, le=5)


class AdmissionInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, alias_generator=to_camel, populate_by_name=True
    )

    paused: bool
