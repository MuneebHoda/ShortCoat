"""Opaque development dispatch metadata, separate from production context tickets."""

from typing import Self
from uuid import uuid4

from pydantic import UUID4, BaseModel, ConfigDict, Field, ValidationError


class InvalidDevelopmentDispatch(ValueError):
    def __init__(self) -> None:
        super().__init__("development_dispatch: invalid_metadata")


class DevelopmentDispatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    interview_id: UUID4 = Field(alias="interviewId", repr=False)

    @classmethod
    def create(cls) -> Self:
        return cls(interviewId=uuid4())

    @classmethod
    def from_json(cls, raw: str) -> Self:
        try:
            value = cls.model_validate_json(raw)
        except (ValidationError, ValueError):
            pass
        else:
            return value
        # Do not retain the untrusted metadata in an exception cause/context.
        raise InvalidDevelopmentDispatch()

    @property
    def room_name(self) -> str:
        return f"mw-{self.interview_id}"

    @property
    def participant_identity(self) -> str:
        return f"student-{self.interview_id}"
