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
from matchwise_core.report.base import ReportValidationError
from matchwise_core.report.evaluation import ReportEvaluator, _Warmup, validate_synthesis_judgments
from matchwise_core.report.models import ItemResult, ReportJudgments, StarCheck, Synthesis
from matchwise_core.report.prompts import EvaluatorPrompts
from matchwise_core.report.validation import ReportValidator
from pydantic import ValidationError
from report_fakes import item_candidate, make_context, synthesis_candidate
from test_llm_gateway import MODELS, message
from test_report_gateway import candidate, context
from test_report_validation import synthesis_data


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


def test_judgments_format_guide_preserves_the_original_model_contract() -> None:
    original = Synthesis.model_json_schema(by_alias=True)
    guide = ReportJudgments.model_json_schema(by_alias=True)
    expected = copy.deepcopy(original)
    expected["title"] = "ReportJudgments"
    expected["properties"]["feedback"]["$ref"] = "#/$defs/ReportLevelFeedback"
    feedback = expected["$defs"].pop("Feedback")
    feedback["title"] = "ReportLevelFeedback"
    del feedback["properties"]["items"]
    feedback["required"].remove("items")
    expected["$defs"]["ReportLevelFeedback"] = feedback
    for name in ("ItemResult", "DomainEvidence", "CvOpportunity", "StarCheck"):
        del expected["$defs"][name]
        assert name not in guide["$defs"]
    assert guide == expected
    assert original == Synthesis.model_json_schema(by_alias=True)


@pytest.mark.parametrize(
    "field", ["situationTask", "action", "result", "reflection", "iStatements", "oneExample"]
)
@pytest.mark.parametrize("value", [True, False, None, 0, 1, "true", {}, []])
def test_original_star_validator_keeps_exact_tristate_values(field: str, value: object) -> None:
    values: dict[str, object] = dict.fromkeys(StarCheck.model_json_schema()["properties"])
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
            {"ready": True}
            if data["mode"] == "WARMUP"
            else item_candidate(data)
            if data["mode"] == "ITEM"
            else synthesis_candidate(data, prompts)
        )
        return httpx2.Response(200, json=message(json.dumps(value), model="claude-sonnet-5-5"))

    async def run() -> None:
        gateway = sdk_gateway(handle)
        try:
            evaluator = ReportEvaluator(gateway, prompts, concurrency=1)
            await evaluator.warm_up(deadline=time.monotonic() + 5)
            with patch.object(
                Synthesis, "model_validate_json", wraps=Synthesis.model_validate_json
            ) as original_validator:
                result = await evaluator.evaluate(
                    make_context(prompts), deadline=time.monotonic() + 5
                )
                assert result.outcome.status == "complete"
                assert type(result.outcome.report) is Synthesis
                assert result.outcome.report.score_sheet.weighted_average == 3.0
                assert result.outcome.report.feedback.items == result.outcome.items
                original_validator.assert_called_once()
            expected_schemas = [
                anthropic.transform_schema(_Warmup),
                anthropic.transform_schema(ItemResult),
            ]
            actual_schemas = [r["output_config"]["format"]["schema"] for r in requests[:-1]]
            assert json.dumps(actual_schemas, sort_keys=True) == json.dumps(
                expected_schemas, sort_keys=True
            )
            assert len(requests) == 3
            report_request = requests[-1]
            assert report_request["output_config"] == {"effort": "low"}
            assert "output_format" not in report_request and "tools" not in report_request
            assert report_request["system"][:-1] == requests[0]["system"] == requests[1]["system"]
            guide = report_request["system"][-1]
            assert guide["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
            assert json.loads(guide["text"].split("\n", 1)[1]) == ReportJudgments.model_json_schema(
                by_alias=True
            )
            assert all(call.attempts == 1 for call in result.calls)
        finally:
            await gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["missing", "duplicate", "tampered"])
def test_assembly_still_requires_complete_revalidated_items(kind: str) -> None:
    validator = ReportValidator(context())
    item = validator.validate_item(candidate())
    items = (
        ()
        if kind == "missing"
        else (item, item)
        if kind == "duplicate"
        else (item.model_copy(update={"item_score": 3.25}),)
    )
    value = synthesis_data()
    del value["feedback"]["items"]
    before = item.model_dump_json()
    with pytest.raises(ReportValidationError):
        validate_synthesis_judgments(validator, items, json.dumps(value))
    assert item.model_dump_json() == before


@pytest.mark.parametrize(
    "failure",
    [
        "fractional_score",
        "out_of_range",
        "boolean_score",
        "string_score",
        "global_fraction",
        "forged_average",
        "not_assessed_with_quotes",
        "unsupported_quote",
        "unsupported_narrative",
        "changed_item",
        "unknown_field",
        "missing_field",
        "invalid_star",
        "duplicate_key",
        "malformed_json",
        "fenced_json",
        "extra_text",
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
    elif failure == "forged_average":
        value["scoreSheet"]["weightedAverage"] = 5.0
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

    def encoded(data: dict[str, Any]) -> str:
        raw = json.dumps(data)
        if failure == "fenced_json":
            return "```json\n" + raw + "\n```"
        if failure == "extra_text":
            return "Here is the report: " + raw
        if failure == "duplicate_key":
            return raw[:-1] + ', "feedback": ' + json.dumps(data["feedback"]) + "}"
        return raw[:-1] if failure == "malformed_json" else raw

    validator = ReportValidator(context())
    items = (validator.validate_item(candidate()),)
    # Keep every original full-Synthesis negative control, including changed items/STAR.
    with pytest.raises(ReportValidationError):
        validator.validate_synthesis(encoded(value), items)
    if failure not in {"changed_item", "invalid_star"}:
        del value["feedback"]["items"]
    # A provider attempting to supply items is rejected, never silently overwritten.
    raw = encoded(value)
    calls = 0

    def handle(_request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        assert json.loads(_request.content)["output_config"] == {"effort": "low"}
        return httpx2.Response(200, json=message(raw, model="claude-sonnet-5-5"))

    async def run() -> None:
        gateway = sdk_gateway(handle)
        try:
            with pytest.raises(GatewayError, match="invalid_output") as raised:
                await gateway.generate(
                    purpose="report",
                    system=("Synthetic instructions",),
                    data="Synthetic data",
                    schema=ReportJudgments,
                    validate=lambda output: validate_synthesis_judgments(validator, items, output),
                )
            # Exactly the existing initial attempt plus one validation repair.
            assert calls == raised.value.attempts == 2
        finally:
            await gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("initial", ["malformed", "invalid_score"])
def test_json_text_can_repair_once_and_only_complete_after_original_validation(
    initial: str,
) -> None:
    validator = ReportValidator(context())
    items = (validator.validate_item(candidate()),)
    valid = synthesis_data()
    del valid["feedback"]["items"]
    invalid = copy.deepcopy(valid)
    invalid["scoreSheet"]["domains"][0]["score"] = 3.25
    bad = "not JSON" if initial == "malformed" else json.dumps(invalid)
    requests: list[dict[str, Any]] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        assert body["output_config"] == {"effort": "low"}
        requests.append(body)
        if len(requests) == 1:
            return httpx2.Response(200, json=message(bad, model="claude-sonnet-5-5"))
        assert body["system"] == requests[0]["system"]
        repair = json.loads(body["messages"][0]["content"])
        assert repair == {
            "operation": "repair_structured_output",
            "validationErrors": ["invalid_output"],
            "inputData": "Synthetic data",
            "candidateOutput": bad,
        }
        return httpx2.Response(200, json=message(json.dumps(valid), model="claude-sonnet-5-5"))

    async def run() -> None:
        gateway = sdk_gateway(handle)
        try:
            result = await gateway.generate(
                purpose="report",
                system=("Synthetic instructions",),
                data="Synthetic data",
                schema=ReportJudgments,
                validate=lambda raw: validate_synthesis_judgments(validator, items, raw),
            )
            assert result.attempts == len(requests) == 2
            assert result.content.status == "complete" and type(result.content.report) is Synthesis
            assert result.content.report.feedback.items == items
            assert result.content.report.score_sheet.weighted_average == 3.0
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
                    schema=ReportJudgments,
                    validate=ReportJudgments.model_validate_json,
                )
            assert calls == raised.value.attempts == 1
        finally:
            await gateway.aclose()

    asyncio.run(run())
