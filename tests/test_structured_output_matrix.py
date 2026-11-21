"""Offline tests for the #102 five-request diagnostic. No request leaves the process."""

import asyncio
import json
from typing import Any

import anthropic
import httpx2
import pytest
from matchwise_core.llm.anthropic import AnthropicProvider
from matchwise_core.llm.cv_wire_schema import planner_wire_schema
from matchwise_core.report.models import ItemResult, Synthesis
from matchwise_core.schemas.cv import PlannerOutput

from scripts.diagnostics import structured_output_matrix as matrix

CANARY = "SYNTHETIC-PROVIDER-MESSAGE-CANARY-7f3a"


def _ok(text: str = '{"ok": true}', model: str = "claude-haiku-5-5") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_synthetic",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        },
    )


def _rejected(message: str, status: int = 400) -> httpx2.Response:
    return httpx2.Response(
        status,
        json={"type": "error", "error": {"type": "invalid_request_error", "message": message}},
    )


def _capture_adapter_request() -> tuple[dict[str, Any], dict[str, str]]:
    captured: dict[str, Any] = {}

    def handle(request: httpx2.Request) -> httpx2.Response:
        captured["body"] = json.loads(request.content)
        captured["headers"] = dict(request.headers)
        return _ok(PlannerOutput(cv_profile=None).model_dump_json(by_alias=True))

    async def run() -> None:
        provider = AnthropicProvider(
            api_key="synthetic-key", transport=httpx2.MockTransport(handle)
        )
        try:
            await provider.complete(
                model="claude-haiku-5-5",
                system=("Synthetic instructions",),
                data="Synthetic data",
                schema=PlannerOutput,
                timeout=1,
            )
        finally:
            await provider.aclose()

    asyncio.run(run())
    return captured["body"], captured["headers"]


def _capture_matrix_requests(
    respond: Any = None,
) -> tuple[list[matrix.Outcome], list[dict[str, Any]], list[dict[str, str]]]:
    bodies: list[dict[str, Any]] = []
    headers: list[dict[str, str]] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        headers.append(dict(request.headers))
        if respond is not None:
            return respond(len(bodies))  # type: ignore[no-any-return]
        return _ok()

    client = matrix.create_client("synthetic-key", httpx2.MockTransport(handle))
    outcomes = asyncio.run(matrix.run_matrix(client))
    return outcomes, bodies, headers


def test_historical_case_a_stays_strict_while_the_planner_uses_json_text() -> None:
    adapter, adapter_headers = _capture_adapter_request()
    _, bodies, headers = _capture_matrix_requests()
    case_a = bodies[0]
    for key in ("model", "max_tokens", "thinking"):
        assert case_a[key] == adapter[key], key
    # The consumed diagnostic preserves #103's request, not today's JSON-text path.
    assert case_a["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": planner_wire_schema()},
    }
    assert adapter["output_config"] == {"effort": "low"}
    assert len(adapter["system"]) == 2
    assert json.loads(adapter["system"][-1]["text"].split("\n", 1)[1]) == (
        PlannerOutput.model_json_schema(by_alias=True)
    )
    assert [block["cache_control"] for block in case_a["system"]] == [
        block["cache_control"] for block in adapter["system"][:1]
    ]
    assert headers[0]["anthropic-version"] == adapter_headers["anthropic-version"] == "2023-06-01"
    assert "temperature" not in case_a and "tools" not in case_a and "citations" not in case_a
    # Requests end with a user turn: no assistant prefill (documented incompatibility).
    assert all(body["messages"][-1]["role"] == "user" for body in bodies)


def test_matrix_varies_only_the_approved_settings() -> None:
    _, bodies, _ = _capture_matrix_requests()
    a, b, c, d, e = bodies
    # (b): same schema, thinking disabled, effort unset, default cache TTL.
    assert b["output_config"]["format"] == a["output_config"]["format"]
    assert "effort" not in b["output_config"] and a["output_config"]["effort"] == "low"
    assert b["thinking"] == {"type": "disabled"}
    assert b["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert a["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    # (c): trivial schema with (a)'s exact settings.
    assert c["output_config"]["format"]["schema"] == matrix.TRIVIAL_SCHEMA
    assert {k: v for k, v in c.items() if k != "output_config"} == {
        k: v for k, v in a.items() if k != "output_config"
    }
    assert c["output_config"]["effort"] == a["output_config"]["effort"]
    # (d) and (e): the report path's settings with the real evaluator schemas.
    for body, model in ((d, ItemResult), (e, Synthesis)):
        assert body["model"] == "claude-sonnet-5-5"
        assert body["thinking"] == {"type": "between_tools"}
        assert body["output_config"]["effort"] == "low"
        assert body["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
        assert body["output_config"]["format"]["schema"] == anthropic.transform_schema(model)


def test_matrix_sends_each_case_exactly_once_and_never_prints_provider_text() -> None:
    messages = {
        1: "Schema is too complex for compilation. " + CANARY,
        2: "output_config.effort is not compatible with this request " + CANARY,
        3: CANARY,
    }

    def respond(index: int) -> httpx2.Response:
        if index in messages:
            return _rejected(messages[index])
        if index == 4:
            return _rejected(CANARY, status=500)
        return _ok(model="claude-sonnet-5-5")

    outcomes, bodies, _ = _capture_matrix_requests(respond)
    assert len(bodies) == 5  # no retries, no extra request
    assert [(o.case, o.status, o.category) for o in outcomes] == [
        ("a", 400, "schema_too_complex"),
        ("b", 400, "parameter_combination_rejected"),
        ("c", 400, "other_400"),
        ("d", 500, "other_error"),
        ("e", 200, "success"),
    ]
    printed = "\n".join(outcome.line() for outcome in outcomes)
    assert CANARY not in printed
    for line in printed.splitlines():
        assert set(json.loads(line)) == {"case", "status", "duration_s", "category"}


def test_timeouts_and_connection_failures_are_fixed_categories() -> None:
    def respond(index: int) -> httpx2.Response:
        if index == 1:
            raise httpx2.ReadTimeout("synthetic timeout " + CANARY)
        raise httpx2.ConnectError("synthetic connect failure " + CANARY)

    outcomes, bodies, _ = _capture_matrix_requests(respond)
    assert len(bodies) == 5
    assert outcomes[0].category == "timeout"
    assert {o.category for o in outcomes[1:]} == {"other_error"}
    assert CANARY not in "".join(o.line() for o in outcomes)


@pytest.mark.parametrize(
    ("message", "category"),
    [
        ("Schema is too complex for compilation.", "schema_too_complex"),
        ("Citations cannot be enabled with output_config.format", "citations_incompatible"),
        ("Prefilling the assistant message is not supported here", "prefill_incompatible"),
        ("output_format requires the structured-outputs beta header", "deprecated_output_format"),
        ("output_config.format.schema: 'maxLength' is not supported", "unsupported_schema_feature"),
        ("thinking.type: unexpected value for this model", "parameter_combination_rejected"),
        ("cache_control.ttl is not available", "parameter_combination_rejected"),
        ("Something unexpected happened", "other_400"),
        ("", "other_400"),
    ],
)
def test_classify_rejection(message: str, category: str) -> None:
    assert matrix.classify_rejection(message) == category


def test_main_refuses_without_confirmation_or_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def never(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("no client may be created")

    monkeypatch.setattr(matrix, "create_client", never)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-key")
    assert matrix.main([]) == 2
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert matrix.main([matrix.CONFIRMATION]) == 2
    assert "refused" in capsys.readouterr().out


def test_main_prints_one_line_per_case(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    transport = httpx2.MockTransport(lambda _request: _rejected(CANARY))
    original = matrix.create_client
    monkeypatch.setattr(
        matrix, "create_client", lambda key, _transport=None: original(key, transport)
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-key")
    assert matrix.main([matrix.CONFIRMATION]) == 0
    out = capsys.readouterr().out
    assert CANARY not in out and "synthetic-key" not in out
    assert [json.loads(line)["case"] for line in out.splitlines()] == list(matrix.CASES)
