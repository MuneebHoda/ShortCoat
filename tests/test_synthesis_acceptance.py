"""Offline one-request acceptance regression; real HTTP is forbidden."""

import asyncio
import json

import httpx2
import pytest
from matchwise_core.report.evaluation import validate_synthesis_judgments
from matchwise_core.report.models import ReportJudgments, Synthesis

from scripts.diagnostics import synthesis_acceptance as diagnostic


@pytest.fixture(autouse=True)
def forbid_live_http(monkeypatch: pytest.MonkeyPatch) -> None:
    async def blocked(*_args: object, **_kwargs: object) -> httpx2.Response:
        pytest.fail("live_http_forbidden")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", blocked)


@pytest.mark.parametrize(
    ("kind", "category", "valid"),
    [
        ("valid", "success", True),
        ("bad_score", "validation_failed", False),
        ("bad_evidence", "validation_failed", False),
        ("malformed", "validation_failed", False),
        ("refused", "refused", False),
        ("truncated", "truncated", False),
        ("400", "error_message_unrecognized", False),
        ("401", "configuration", False),
        ("429", "throttled", False),
        ("500", "unavailable", False),
    ],
)
def test_one_request(kind: str, category: str, valid: bool) -> None:
    requests = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        body = json.loads(request.content)
        assert body["model"] == "claude-sonnet-5-5"
        assert body["max_tokens"] == 4096
        assert body["thinking"] == {"type": "between_tools"}
        assert body["output_config"]["effort"] == "low"
        assert body["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
        assert request.headers["anthropic-version"] == "2023-06-01"
        assert body["output_config"] == {"effort": "low"}
        assert "output_format" not in body and "tools" not in body
        assert json.loads(body["system"][-1]["text"].split("\n", 1)[1]) == (
            ReportJudgments.model_json_schema(by_alias=True)
        )
        assert "Return only ReportJudgments, not full Synthesis" in body["system"][0]["text"]
        raw = json.loads(body["messages"][0]["content"])
        assert "items" not in raw["feedback"]
        ReportJudgments.model_validate_json(body["messages"][0]["content"])
        if kind.isdigit():
            return httpx2.Response(
                int(kind), json={"error": {"type": "invalid_request_error", "message": "CANARY"}}
            )
        if kind == "bad_score":
            raw["scoreSheet"]["domains"][0]["score"] = 3.25
        if kind == "bad_evidence":
            raw["scoreSheet"]["domains"][0]["quotes"][0]["text"] = "Invented achievement."
        assert "items" not in raw["feedback"]
        return httpx2.Response(
            200,
            json={
                "id": "synthetic",
                "type": "message",
                "role": "assistant",
                "model": diagnostic.MODEL,
                "content": [
                    {"type": "text", "text": "CANARY" if kind == "malformed" else json.dumps(raw)}
                ],
                "stop_reason": (
                    "refusal"
                    if kind == "refused"
                    else "max_tokens"
                    if kind == "truncated"
                    else "end_turn"
                ),
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    result = asyncio.run(
        diagnostic.run_acceptance("synthetic-key", transport=httpx2.MockTransport(handle))
    )
    assert len(requests) == result["request_count"] == 1
    assert result["validation_pass"] is valid
    assert result["category"] == category
    assert "CANARY" not in json.dumps(result)
    assert set(result) == {
        "http_status",
        "category",
        "duration_s",
        "request_count",
        "validation_pass",
    }


def test_fictional_judgments_assemble_with_validated_item() -> None:
    validator, item, raw = diagnostic.fictional_fixture()
    assert "items" not in json.loads(raw)["feedback"]
    ReportJudgments.model_validate_json(raw)
    validated_item = validator.validate_item(item)
    outcome = validate_synthesis_judgments(validator, (validated_item,), raw)
    assert outcome.status == "complete"
    assert outcome.report is not None
    report = Synthesis.model_validate(outcome.report)
    assert report.feedback.items == (validated_item,)
    assert (
        validator.validate_synthesis(
            report.model_dump(mode="json", by_alias=True), (validated_item,)
        ).status
        == "complete"
    )


def test_absolute_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    closed = []

    class SlowTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            await asyncio.sleep(2)
            raise AssertionError("deadline_failed")

        async def aclose(self) -> None:
            closed.append(True)

    monkeypatch.setattr(diagnostic, "DEADLINE", 0.5)
    result = asyncio.run(diagnostic.run_acceptance("synthetic-key", transport=SlowTransport()))
    assert result["category"] == "timeout"
    assert result["request_count"] == 1
    assert not result["validation_pass"]
    assert closed


def test_cli_requires_explicit_development_confirmation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "CANARY")
    assert diagnostic.main([diagnostic.CONFIRMATION]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["request_count"] == 0
    assert result["category"] == "prerequisite_failed"


def test_transport_rejects_second_attempt_before_sending() -> None:
    requests = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json={})

    async def run() -> None:
        transport = diagnostic.OneRequestTransport(httpx2.MockTransport(handle))
        try:
            request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
            await transport.handle_async_request(request)
            with pytest.raises(RuntimeError, match="^request_limit$"):
                await transport.handle_async_request(request)
            assert transport.count == len(requests) == 1
        finally:
            await transport.aclose()

    asyncio.run(run())
