"""Synthesis-only schema adaptation; original report validation stays authoritative."""

from typing import Any

import anthropic

from matchwise_core.report.models import Synthesis


def synthesis_wire_schema() -> dict[str, Any]:
    schema = anthropic.transform_schema(Synthesis)
    for field in schema["$defs"]["StarCheck"]["properties"].values():
        if field.get("anyOf") != [{"type": "boolean"}, {"type": "null"}]:
            raise ValueError("unsupported_star_schema")
        # Same three JSON values, without six nullable-union grammar branches.
        del field["anyOf"]
        field["enum"] = [True, False, None]
    return schema
