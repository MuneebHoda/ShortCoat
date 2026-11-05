"""Bounded JSON authentication input; untrusted values never become diagnostics."""

import json
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .errors import fail_auth

AUTH_BODY_BYTES = 2048


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError
        value[key] = item
    return value


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    email: str = Field(min_length=1, max_length=512, repr=False)
    code: SecretStr = Field(min_length=1, max_length=16, repr=False)

    @classmethod
    def parse(cls, raw: bytes) -> Self:
        failed = False
        try:
            if len(raw) > AUTH_BODY_BYTES:
                raise ValueError
            json.loads(raw, object_pairs_hook=_unique)
            value = cls.model_validate_json(raw)
        except Exception:
            failed = True
        if failed:
            fail_auth("invalid_request")
        return value


class LogoutInput:
    @staticmethod
    def parse(raw: bytes) -> None:
        failed = False
        try:
            if len(raw) > AUTH_BODY_BYTES or (
                raw and json.loads(raw, object_pairs_hook=_unique) != {}
            ):
                raise ValueError
        except Exception:
            failed = True
        if failed:
            fail_auth("invalid_request")
