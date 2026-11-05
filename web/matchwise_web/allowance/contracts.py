"""The approved allowance read response contains no private identity data."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

AllowanceReason = Literal["active_interview", "capacity_unavailable", "allowance_unavailable"]


class AllowanceStatus(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, alias_generator=to_camel, populate_by_name=True
    )

    can_start: bool
    reason: AllowanceReason | None
    next_free_at: AwareDatetime | None
    has_grant: bool
