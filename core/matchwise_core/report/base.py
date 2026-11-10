"""Bounded private report parsing; caller-facing failures contain no model text."""

import json
from collections.abc import Mapping
from typing import Annotated, NoReturn

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

REPORT_MAX_BYTES = 524288
Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]
Text = Annotated[str, Field(min_length=1, max_length=4000)]


class ReportValidationError(ValueError):
    def __init__(self) -> None:
        super().__init__("report: invalid_output")


def invalid() -> NoReturn:
    try:
        raise ReportValidationError() from None
    except ReportValidationError as error:
        error.__cause__ = error.__context__ = None
        raise


class ReportModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
        alias_generator=to_camel,
        populate_by_name=True,
    )

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<private>)"

    def __str__(self) -> str:
        return repr(self)


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate_key")
        result[name] = value
    return result


def parse[T: ReportModel](model: type[T], raw: object) -> T:
    failed = False
    try:
        if isinstance(raw, BaseModel):
            raw = raw.model_dump(mode="json", by_alias=True, warnings="error")
        if isinstance(raw, Mapping):
            raw = json.dumps(raw, allow_nan=False)
        if not isinstance(raw, (str, bytes)):
            raise ValueError("invalid_type")
        encoded = raw.encode("utf-8") if isinstance(raw, str) else raw
        if len(encoded) > REPORT_MAX_BYTES:
            raise ValueError("invalid_size")
        value = json.loads(encoded, object_pairs_hook=_pairs)
        pending: list[tuple[object, int]] = [(value, 0)]
        nodes = 0
        while pending:
            item, depth = pending.pop()
            nodes += 1
            if nodes > 32768 or depth > 16:
                raise ValueError("invalid_size")
            if isinstance(item, dict):
                pending.extend((entry, depth + 1) for entry in item.values())
            elif isinstance(item, list):
                pending.extend((entry, depth + 1) for entry in item)
        result = model.model_validate_json(encoded)
    except Exception:
        failed = True
    if failed:
        raw = value = item = None
        encoded = b""
        pending = []
        invalid()
    return result
