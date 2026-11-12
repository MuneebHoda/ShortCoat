"""Planner-only provider schema; does not replace PlannerOutput validation."""

from typing import Any

import anthropic

from matchwise_core.schemas.cv import PlannerOutput


def planner_wire_schema() -> dict[str, Any]:
    schema = anthropic.transform_schema(PlannerOutput)

    def explicit_properties(value: object) -> None:
        if isinstance(value, dict):
            if value.get("type") == "object" and isinstance(value.get("properties"), dict):
                value["required"] = list(value["properties"])
            for child in value.values():
                explicit_properties(child)
        elif isinstance(value, list):
            for child in value:
                explicit_properties(child)

    # Optional properties multiply compiled grammar states. Require their explicit
    # nullable/default values on the wire; preserve all original value constraints.
    # The gateway still validates replies against the original PlannerOutput.
    explicit_properties(schema)
    return schema
