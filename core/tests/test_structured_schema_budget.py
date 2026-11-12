"""Strict-schema budget for every schema sent through the structured-output gateway.

Documented per-request limits (Anthropic structured outputs, "JSON Schema
limitations", https://platform.claude.com/docs/en/build-with-claude/structured-outputs,
read 2026-11-12): across all strict schemas in one request, at most 24 optional
parameters ("each parameter not listed in `required`") and at most 16 parameters
that use `anyOf` or type arrays (nullable fields included). Unsupported features
include numeric and string-length constraints, array bounds other than
`minItems` 0 or 1, `additionalProperties` other than false, external or recursive
`$ref`, and complex regex features.

The documentation does not say whether `$ref` targets count once or per use, so
the budget uses the stricter per-use count (references expanded). Each gateway
request carries exactly one schema, so the per-request total is that schema's.
"""

import ast
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anthropic
import pytest
from matchwise_core.llm.cv_wire_schema import planner_wire_schema
from matchwise_core.report.evaluation import _Warmup
from matchwise_core.report.models import ItemResult, Synthesis
from matchwise_core.schemas.cv import PlannerOutput
from pydantic import BaseModel

OPTIONAL_LIMIT = 24
UNION_LIMIT = 16
SUPPORTED_FORMATS = {
    "date-time",
    "time",
    "date",
    "duration",
    "email",
    "hostname",
    "uri",
    "ipv4",
    "ipv6",
    "uuid",
}
UNSUPPORTED_KEYWORDS = {
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minLength",
    "maxLength",
    "maxItems",
    "uniqueItems",
    "minProperties",
    "maxProperties",
    "patternProperties",
    "propertyNames",
    "if",
    "then",
    "else",
    "not",
    "dependentSchemas",
    "dependentRequired",
}
UNSUPPORTED_REGEX = (
    re.compile(r"\\[1-9]"),  # backreferences
    re.compile(r"\(\?[=!<]"),  # lookahead / lookbehind
    re.compile(r"\\[bB]"),  # word boundaries
    re.compile(r"\{\d+,\d{3,}\}"),  # large {n,m} ranges
)

# Every schema passed to Gateway.generate today, as the provider sends it.
GATEWAY_SCHEMAS: dict[str, dict[str, Any]] = {
    "setup PlannerOutput (wire)": planner_wire_schema(),
    "report _Warmup": anthropic.transform_schema(_Warmup),
    "report ItemResult": anthropic.transform_schema(ItemResult),
    "report Synthesis": anthropic.transform_schema(Synthesis),
}

# Known over-budget schemas, pinned so they cannot silently grow and so no new
# schema can join them. Not changed under #102; tracked by its own backlog issue.
KNOWN_OVER_BUDGET = {"report Synthesis": {"optional": 6, "unions": 18}}


def _walk(
    node: Any, definitions: dict[str, Any], seen: tuple[str, ...]
) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        reference = node.get("$ref")
        if isinstance(reference, str):
            if not reference.startswith("#/$defs/"):
                raise AssertionError("external $ref")
            name = reference.removeprefix("#/$defs/")
            if name in seen:
                raise AssertionError("recursive $ref")
            yield from _walk(definitions[name], definitions, seen + (name,))
        yield node
        for key, value in node.items():
            if key == "$defs":
                continue
            if key == "properties" and isinstance(value, dict):
                for child in value.values():
                    yield from _walk(child, definitions, seen)
            else:
                yield from _walk(value, definitions, seen)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value, definitions, seen)


def budget(schema: dict[str, Any]) -> dict[str, int]:
    definitions = schema.get("$defs", {})
    optional = unions = 0
    for node in _walk(schema, definitions, ()):
        if "anyOf" in node or "oneOf" in node or isinstance(node.get("type"), list):
            unions += 1
        if node.get("type") == "object" and isinstance(node.get("properties"), dict):
            required = set(node.get("required", []))
            optional += sum(name not in required for name in node["properties"])
    return {"optional": optional, "unions": unions}


def unsupported_features(schema: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for node in _walk(schema, schema.get("$defs", {}), ()):
        found.extend(sorted(UNSUPPORTED_KEYWORDS & node.keys()))
        if node.get("type") == "object" and node.get("additionalProperties") is not False:
            found.append("additionalProperties")
        if "minItems" in node and node["minItems"] not in (0, 1):
            found.append("minItems")
        if "format" in node and node["format"] not in SUPPORTED_FORMATS:
            found.append("format")
        if "allOf" in node and any("$ref" in part for part in node["allOf"]):
            found.append("allOf+$ref")
        pattern = node.get("pattern")
        if isinstance(pattern, str) and any(rule.search(pattern) for rule in UNSUPPORTED_REGEX):
            found.append("pattern")
    return found


def test_negative_controls_detect_over_budget_and_unsupported_schemas() -> None:
    nullable = {f"field{i}": {"anyOf": [{"type": "string"}, {"type": "null"}]} for i in range(17)}
    over_unions = {
        "type": "object",
        "properties": nullable,
        "required": list(nullable),
        "additionalProperties": False,
    }
    assert budget(over_unions) == {"optional": 0, "unions": 17}
    optional = {f"field{i}": {"type": "string"} for i in range(25)}
    over_optional = {
        "type": "object",
        "properties": optional,
        "required": [],
        "additionalProperties": False,
    }
    assert budget(over_optional) == {"optional": 25, "unions": 0}
    # A shared definition counts once per use.
    shared = {
        "type": "object",
        "properties": {"a": {"$ref": "#/$defs/N"}, "b": {"$ref": "#/$defs/N"}},
        "required": ["a", "b"],
        "additionalProperties": False,
        "$defs": {"N": {"anyOf": [{"type": "integer"}, {"type": "null"}]}},
    }
    assert budget(shared)["unions"] == 2
    bad = {
        "type": "object",
        "properties": {
            "n": {"type": "integer", "minimum": 1},
            "s": {"type": "string", "maxLength": 3, "pattern": r"(?=x)\bword"},
            "l": {"type": "array", "items": {"type": "string"}, "minItems": 2},
            "f": {"type": "string", "format": "credit-card"},
        },
        "required": ["n", "s", "l", "f"],
        "additionalProperties": True,
    }
    assert set(unsupported_features(bad)) == {
        "minimum",
        "maxLength",
        "pattern",
        "minItems",
        "format",
        "additionalProperties",
    }
    with pytest.raises(AssertionError, match="recursive"):
        budget({"$ref": "#/$defs/R", "$defs": {"R": {"$ref": "#/$defs/R"}}})


@pytest.mark.parametrize("name", sorted(GATEWAY_SCHEMAS))
def test_gateway_schema_uses_only_documented_features(name: str) -> None:
    assert unsupported_features(GATEWAY_SCHEMAS[name]) == []


@pytest.mark.parametrize("name", sorted(GATEWAY_SCHEMAS))
def test_gateway_schema_within_documented_limits(name: str) -> None:
    counts = budget(GATEWAY_SCHEMAS[name])
    if name in KNOWN_OVER_BUDGET:
        # Pinned exactly: any change needs review under the evaluator budget issue.
        assert counts == KNOWN_OVER_BUDGET[name]
        assert counts["unions"] > UNION_LIMIT or counts["optional"] > OPTIONAL_LIMIT
        return
    assert counts["optional"] <= OPTIONAL_LIMIT, counts
    assert counts["unions"] <= UNION_LIMIT, counts


def test_planner_schema_is_within_limits_before_and_after_the_wire_change() -> None:
    # The #102 rejection is not explained by the documented explicit limits:
    # the original transform and the all-required wire schema are both within them.
    assert budget(anthropic.transform_schema(PlannerOutput)) == {"optional": 16, "unions": 10}
    assert budget(planner_wire_schema()) == {"optional": 0, "unions": 10}


def _schema_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    names: set[str] = set()
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        target = call.func
        called = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        if called == "generate":
            # `_call` forwards its own lowercase `schema` parameter; the model classes
            # reach it through `_call`'s third argument, collected below.
            names.update(
                keyword.value.id
                for keyword in call.keywords
                if keyword.arg == "schema"
                and isinstance(keyword.value, ast.Name)
                and keyword.value.id != "schema"
            )
        elif called == "_call" and len(call.args) >= 3 and isinstance(call.args[2], ast.Name):
            names.add(call.args[2].id)
    return names


def test_budget_covers_every_schema_sent_through_the_gateway() -> None:
    root = Path(__file__).parents[1] / "matchwise_core"
    sent = _schema_names(root / "llm" / "setup.py") | _schema_names(
        root / "report" / "evaluation.py"
    )
    covered: set[type[BaseModel]] = {PlannerOutput, _Warmup, ItemResult, Synthesis}
    assert sent == {model.__name__ for model in covered}
