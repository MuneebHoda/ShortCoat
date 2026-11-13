"""Exact SDK requests and original report validators; synthetic HTTP transport only."""

import asyncio
import copy
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import anthropic
import httpx2
import pytest
from live_fixtures import make_instructions
from matchwise_core.llm import AnthropicProvider, Gateway, GatewayError
from matchwise_core.llm.synthesis_wire_schema import synthesis_wire_schema
from matchwise_core.report.evaluation import ReportEvaluator
from matchwise_core.report.models import ItemResult, StarCheck, Synthesis
from matchwise_core.report.prompts import EvaluatorPrompts
from matchwise_core.report.validation import ReportValidator
from pydantic import ValidationError
from report_fakes import item_candidate, make_context, synthesis_candidate
from test_llm_gateway import MODELS, message
from test_report_gateway import candidate, context
from test_report_validation import synthesis_data
from test_structured_schema_budget import UNION_LIMIT, budget, unsupported_features


@pytest.fixture(autouse=True)
def forbid_live_http(monkeypatch: pytest.MonkeyPatch) -> None:
    async def blocked(
        _transport: httpx2.AsyncHTTPTransport, _request: httpx2.Request
    ) -> httpx2.Response:
        pytest.fail("live_http_forbidden")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", blocked)


def sdk_gateway(handler: Callable[[httpx2.Request], httpx2.Response]) -> Gateway:
    provider = AnthropicProvider(api_key="synthetic-key", transport=httpx2.MockTransport(handler))
    return Gateway(providers={"anthropic": provider}, models=MODELS)


def test_only_the_six_tristate_boolean_schemas_change() -> None:
    original = anthropic.transform_schema(Synthesis)
    before = copy.deepcopy(original)
    wire = synthesis_wire_schema()
    assert budget(original) == {"optional": 6, "unions": 18}
    assert budget(original)["unions"] > UNION_LIMIT
    assert budget(wire) == {"optional": 6, "unions": 12}
    assert unsupported_features(wire) == []
    fields = wire["$defs"]["StarCheck"]["properties"]
    assert len(fields) == 6
    for field in fields.values():
        assert json.dumps(field.pop("enum")) == "[true, false, null]"
        field["anyOf"] = [{"type": "boolean"}, {"type": "null"}]
    # Reversing just those six equivalent expressions recovers the entire schema.
    assert json.dumps(wire, sort_keys=True) == json.dumps(before, sort_keys=True)
    assert before == original == anthropic.transform_schema(Synthesis)


def test_unexpected_sdk_field_shape_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    schema = anthropic.transform_schema(Synthesis)
    schema["$defs"]["StarCheck"]["properties"]["action"]["anyOf"][0]["type"] = "string"
    monkeypatch.setattr(anthropic, "transform_schema", lambda _model: schema)
    with pytest.raises(ValueError, match="^unsupported_star_schema$"):
        synthesis_wire_schema()


@pytest.mark.parametrize(
    "field", ["situationTask", "action", "result", "reflection", "iStatements", "oneExample"]
)
@pytest.mark.parametrize("value", [True, False, None, 0, 1, "true", {}, []])
def test_original_star_validator_keeps_exact_tristate_values(field: str, value: object) -> None:
    values: dict[str, object] = dict.fromkeys(
        synthesis_wire_schema()["$defs"]["StarCheck"]["properties"]
    )
    values[field] = value
    if value is True or value is False or value is None:
        parsed = StarCheck.model_validate_json(json.dumps(values))
        assert parsed.model_dump(by_alias=True)[field] is value
    else:
        with pytest.raises(ValidationError):
            StarCheck.model_validate_json(json.dumps(values))


def test_real_evaluator_sdk_request_and_original_synthesis_validation(tmp_path: Path) -> None:
    instructions = make_instructions(tmp_path)
    prompts = EvaluatorPrompts(instructions.core, instructions.specialties["internal-medicine"])
    requests: list[dict[str, Any]] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        requests.append(body)
        assert request.headers["anthropic-version"] == "2023-06-01"
        data = json.loads(body["messages"][0]["content"])
        value = (
            item_candidate(data) if data["mode"] == "ITEM" else synthesis_candidate(data, prompts)
        )
        return httpx2.Response(200, json=message(json.dumps(value), model="claude-sonnet-5-5"))

    async def run() -> None:
        gateway = sdk_gateway(handle)
        try:
            with patch.object(
                Synthesis, "model_validate_json", wraps=Synthesis.model_validate_json
            ) as original_validator:
                result = await ReportEvaluator(gateway, prompts, concurrency=1).evaluate(
                    make_context(prompts), deadline=time.monotonic() + 5
                )
                assert result.outcome.status == "complete"
                assert type(result.outcome.report) is Synthesis
                assert result.outcome.report.score_sheet.weighted_average == 3.0
                original_validator.assert_called_once()
            expected_schemas = [
                anthropic.transform_schema(ItemResult),
                synthesis_wire_schema(),
            ]
            actual_schemas = [r["output_config"]["format"]["schema"] for r in requests]
            assert json.dumps(actual_schemas, sort_keys=True) == json.dumps(
                expected_schemas, sort_keys=True
            )
            assert all(call.attempts == 1 for call in result.calls)
        finally:
            await gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize(
    "failure",
    [
        "fractional_score",
        "out_of_range",
        "boolean_score",
        "string_score",
        "global_fraction",
        "not_assessed_with_quotes",
        "unsupported_quote",
        "unsupported_narrative",
        "changed_item",
        "unknown_field",
        "missing_field",
        "invalid_star",
        "duplicate_key",
        "malformed_json",
    ],
)
def test_sdk_responses_still_require_original_model_and_evidence_validation(failure: str) -> None:
    value = synthesis_data()
    row = value["scoreSheet"]["domains"][0]
    invalid_scores: dict[str, object] = {
        "fractional_score": 3.25,
        "out_of_range": 6,
        "boolean_score": True,
        "string_score": "3",
    }
    if failure in invalid_scores:
        row["score"] = invalid_scores[failure]
    elif failure == "global_fraction":
        value["scoreSheet"]["global"]["score"] = 3.5
    elif failure == "not_assessed_with_quotes":
        row["score"] = "NOT_ASSESSED"
    elif failure == "unsupported_quote":
        row["quotes"][0]["text"] = "I invented a fictional award."
    elif failure == "unsupported_narrative":
        value["feedback"]["practiceNext"][0] = "I invented a fictional award."
    elif failure == "changed_item":
        value["feedback"]["items"][0]["itemScore"] = 4.0
    elif failure == "unknown_field":
        value["unexpected"] = "synthetic"
    elif failure == "missing_field":
        del value["feedback"]["practiceNext"]
    elif failure == "invalid_star":
        value["feedback"]["items"][0]["star"] = {"action": "yes"}
    raw = json.dumps(value)
    if failure == "duplicate_key":
        raw = raw[:-1] + ', "feedback": ' + json.dumps(value["feedback"]) + "}"
    elif failure == "malformed_json":
        raw = raw[:-1]
    calls = 0

    def handle(_request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(200, json=message(raw, model="claude-sonnet-5-5"))

    async def run() -> None:
        validator = ReportValidator(context())
        items = (validator.validate_item(candidate()),)
        gateway = sdk_gateway(handle)
        try:
            with pytest.raises(GatewayError, match="invalid_output") as raised:
                await gateway.generate(
                    purpose="report",
                    system=("Synthetic instructions",),
                    data="Synthetic data",
                    schema=Synthesis,
                    validate=lambda output: validator.validate_synthesis(output, items),
                )
            # Exactly the existing initial attempt plus one validation repair.
            assert calls == raised.value.attempts == 2
        finally:
            await gateway.aclose()

    asyncio.run(run())


def test_synthesis_http_400_is_not_retried_or_claimed_repaired() -> None:
    calls = 0

    def handle(_request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(400, json={"error": {"message": "Synthetic rejection"}})

    async def run() -> None:
        gateway = sdk_gateway(handle)
        try:
            with pytest.raises(GatewayError, match="configuration") as raised:
                await gateway.generate(
                    purpose="report",
                    system=("Synthetic instructions",),
                    data="Synthetic data",
                    schema=Synthesis,
                    validate=Synthesis.model_validate_json,
                )
            assert calls == raised.value.attempts == 1
        finally:
            await gateway.aclose()

    asyncio.run(run())
