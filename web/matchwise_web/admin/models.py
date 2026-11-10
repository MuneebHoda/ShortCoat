"""Small aggregate response contract, shared by the dashboard and CSV exporter."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal, Self

from matchwise_core.interview_contracts import WireModel
from pydantic import UUID4, Field, SecretStr, model_validator

Specialty = Literal["internal-medicine", "general-surgery"]
ContentStatus = Literal["unknown", "draft", "reviewed"]
Cell = str | int | float | None


class Filters(WireModel):
    start: date
    end: date
    specialty: Specialty | None = None

    @model_validator(mode="after")
    def bounded_period(self) -> Self:
        if (
            self.end == date.max
            or self.end < self.start
            or self.end - self.start > timedelta(days=365)
        ):
            raise ValueError("invalid_period")
        return self


class Plan(WireModel):
    """Owner-supplied account readback; never a built-in vendor allowance."""

    verified_on: date
    period_start: date
    period_end: date
    included_agent_minutes: Annotated[Decimal, Field(gt=0, le=100000000, allow_inf_nan=False)]

    @model_validator(mode="after")
    def valid_period(self) -> Self:
        if not self.period_start <= self.verified_on < self.period_end:
            raise ValueError("invalid_plan_period")
        if not 1 <= (self.period_end - self.period_start).days <= 31:
            raise ValueError("invalid_plan_period")
        return self


class Table(WireModel):
    id: str
    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Cell, ...], ...]
    note: str

    @model_validator(mode="after")
    def rectangular(self) -> Self:
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("invalid_table")
        return self


class Dashboard(WireModel):
    schema_version: Literal[1] = 1
    filters: Filters
    instruction_version: str
    content_status: ContentStatus
    tables: tuple[Table, ...]


class CodeInput(WireModel):
    email: SecretStr = Field(min_length=3, max_length=254, repr=False)


class GrantInput(CodeInput):
    request_id: UUID4
