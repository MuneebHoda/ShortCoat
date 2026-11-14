"""Planner JSON-text requests; historical strict-schema evidence stays intact."""

import asyncio
import copy
import json
from typing import Any

import anthropic
import httpx2
from matchwise_core.llm import AnthropicProvider
from matchwise_core.llm.cv_wire_schema import planner_wire_schema
from matchwise_core.schemas.cv import PlannerOutput


def objects(value: object) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(value, dict):
        if value.get("type") == "object" and "properties" in value:
            found.append(value)
        for child in value.values():
            found.extend(objects(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(objects(child))
    return found


def test_planner_wire_eliminates_optional_branches_without_changing_values() -> None:
    baseline = anthropic.transform_schema(PlannerOutput)
    untouched = copy.deepcopy(baseline)
    wire = planner_wire_schema()
    before, after = objects(baseline), objects(wire)
    assert len(before) == len(after)
    assert sum(len(set(v["properties"]) - set(v["required"])) for v in before) == 16
    for original, compiled in zip(before, after, strict=True):
        assert compiled["required"] == list(compiled["properties"])
        assert compiled["additionalProperties"] is False
        compiled["required"] = original["required"]
    # Only field presence changes on the wire: no field/type/union/ref/default,
    # bounds, enum, descriptions or closed-object policy is removed.
    assert wire == untouched
    assert baseline == untouched


def test_real_sdk_sends_planner_json_text_guide_and_keeps_original_defaults() -> None:
    expected = PlannerOutput(cv_profile=None)
    original_schema = PlannerOutput.model_json_schema(by_alias=True)
    calls = 0

    def handle(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        body = json.loads(request.content)
        assert request.headers["anthropic-version"] == "2023-06-01"
        assert body["model"] == "claude-haiku-5-5"
        assert body["thinking"] == {"type": "disabled"}
        assert body["max_tokens"] == 4096
        assert body["output_config"] == {"effort": "low"}
        assert "output_format" not in body and "tools" not in body
        assert body["system"][0] == {
            "type": "text",
            "text": "Synthetic instructions",
            "cache_control": {"type": "ephemeral", "ttl": "1h"},
        }
        assert len(body["system"]) == 2
        guide = body["system"][-1]
        assert guide["type"] == "text"
        assert guide["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
        instruction, raw_schema = guide["text"].split("\n", 1)
        assert instruction == (
            "Return only one JSON object matching this response schema. "
            "Do not include Markdown fences or commentary."
        )
        assert json.loads(raw_schema) == original_schema
        assert "Synthetic data" not in json.dumps(body["system"])
        assert body["messages"] == [{"role": "user", "content": "Synthetic data"}]
        return httpx2.Response(
            200,
            json={
                "id": "msg_synthetic",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [{"type": "text", "text": expected.model_dump_json(by_alias=True)}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    async def run() -> None:
        provider = AnthropicProvider(
            api_key="synthetic-key", transport=httpx2.MockTransport(handle)
        )
        try:
            result = await provider.complete(
                model="claude-haiku-5-5",
                system=("Synthetic instructions",),
                data="Synthetic data",
                schema=PlannerOutput,
                timeout=1,
            )
            assert PlannerOutput.model_validate_json(result.raw_json) == expected
        finally:
            await provider.aclose()

    asyncio.run(run())
    assert calls == 1
    assert PlannerOutput.model_json_schema(by_alias=True) == original_schema
