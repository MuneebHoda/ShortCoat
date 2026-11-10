"""The same synthetic wire examples are consumed by the real TypeScript parsers."""

import json
from pathlib import Path
from typing import Any

import pytest
from matchwise_core.interview_contracts import (
    CaptionMessage,
    ContextDispatch,
    ContractError,
    ControlAck,
    ControlRequest,
    InterviewError,
    InterviewStatus,
    StartFailure,
    StartRequest,
    StartResponse,
    TimingSummary,
    TypedInput,
    UsageRequest,
    WireModel,
)

_FIXTURE = Path(__file__).resolve().parents[2] / "client/tests/fixtures/interview_protocol.json"
_CASES: list[dict[str, Any]] = json.loads(_FIXTURE.read_text())["cases"]
_MODELS: dict[str, type[WireModel]] = {
    "status": InterviewStatus,
    "startRequest": StartRequest,
    "start": StartResponse,
    "control": ControlRequest,
    "ack": ControlAck,
    "typed": TypedInput,
    "error": InterviewError,
    "failure": StartFailure,
    "caption": CaptionMessage,
}


@pytest.mark.parametrize("case", _CASES, ids=[case["name"] for case in _CASES])
def test_shared_wire_examples(case: dict[str, Any]) -> None:
    model = _MODELS[case["kind"]]
    raw = json.dumps(case["value"])
    if case["valid"]:
        result = model.from_json(raw, max_bytes=32768)
        assert json.loads(result.model_dump_json(by_alias=True)) == case["value"]
    else:
        with pytest.raises(ContractError, match="^interview_contract: invalid_message$") as error:
            model.from_json(raw, max_bytes=32768)
        assert error.value.__context__ is None
        assert error.value.__cause__ is None


@pytest.mark.parametrize(
    "raw",
    [
        '{"schemaVersion":1,"schemaVersion":1}',
        '{"schemaVersion":1,"nested":{"value":1,"value":2}}',
        '{"schemaVersion":NaN}',
        '{"schemaVersion":Infinity}',
        '"synthetic-private-content"',
        '{"synthetic-private-content":',
    ],
)
def test_malformed_json_has_only_a_safe_error(raw: str) -> None:
    with pytest.raises(ContractError) as error:
        InterviewStatus.from_json(raw)
    assert str(error.value) == "interview_contract: invalid_message"
    assert error.value.__context__ is None


def test_limits_count_utf8_bytes_before_json_parsing() -> None:
    raw = json.dumps(_CASES[0]["value"])
    with pytest.raises(ContractError):
        InterviewStatus.from_json(raw, max_bytes=len(raw.encode()) - 1)


def test_wire_json_accepts_only_canonical_field_names() -> None:
    value = dict(_CASES[0]["value"])
    value["schema_version"] = value.pop("schemaVersion")
    with pytest.raises(ContractError):
        InterviewStatus.from_json(json.dumps(value))


def test_latency_summary_cannot_fabricate_or_carry_content() -> None:
    valid = {"turns": 0, "medianEndToFirstAudioSeconds": None, "p90EndToFirstAudioSeconds": None}
    assert TimingSummary.from_json(json.dumps(valid)).turns == 0
    for changes in (
        {"turns": 1},
        {"transcript": "synthetic private content"},
        {"medianEndToFirstAudioSeconds": 0.0},
    ):
        with pytest.raises(ContractError):
            TimingSummary.from_json(json.dumps(valid | changes))


def test_dispatch_contains_only_opaque_identifiers_and_hides_ticket_repr() -> None:
    raw = json.dumps(
        {
            "interviewId": "11111111-1111-4111-8111-111111111111",
            "ticket": "s" * 43,
        }
    )
    dispatch = ContextDispatch.from_json(raw)
    assert set(json.loads(dispatch.model_dump_json(by_alias=True))) == {"interviewId", "ticket"}
    assert "s" * 43 not in repr(dispatch)
    assert dispatch.room_name == f"mw-{dispatch.interview_id}"
    with pytest.raises(ContractError):
        ContextDispatch.from_json(raw[:-1] + ',"plan":"synthetic-private-content"}')


def usage_payload() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "jobId": "synthetic-job",
        "liveTokens": {"inputTokens": 9, "outputTokens": 4},
        "setupTokens": None,
        "reportTokens": None,
        "sttSeconds": 12.5,
        "ttsSeconds": 2.5,
        "agentMinutes": 0.5,
        "reportDelivered": False,
    }


def test_usage_keeps_unknown_purposes_distinct_from_measured_zero() -> None:
    value = UsageRequest.from_json(json.dumps(usage_payload()))
    assert value.setup_tokens is None and value.report_tokens is None
    assert value.live_tokens is not None and value.live_tokens.input_tokens == 9
    assert value.asked_item_ids == ()
    known = UsageRequest.from_json(json.dumps(usage_payload() | {"setupTokens": {}}))
    assert known.setup_tokens is not None and known.setup_tokens.input_tokens == 0
    without_report = usage_payload()
    del without_report["reportTokens"]
    with pytest.raises(ContractError):
        UsageRequest.from_json(json.dumps(without_report))


@pytest.mark.parametrize(
    "changes",
    [
        {"askedItemIds": ["TEAM-1", "TEAM-1"]},
        {"askedItemIds": ["SYNTHETIC private content"]},
        {"askedItemIds": [f"TEAM-{i}" for i in range(65)]},
        {"cvQuestionCount": True},
        {"cvQuestionCount": -1},
        {"cvQuestionCount": 1_000_001},
        {"redFlagAsked": 1},
        {"liveTokens": {"inputTokens": True}},
        {"liveTokens": {"inputTokens": 9007199254740992}},
        {"liveTokens": {"inputTokens": -1}},
        {"sttSeconds": float("inf")},
        {"agentMinutes": float("nan")},
        {"report": "SYNTHETIC private content"},
        {"liveTokens": {"transcript": "SYNTHETIC private content"}},
    ],
)
def test_usage_rejects_unbounded_or_content_metadata(changes: dict[str, object]) -> None:
    with pytest.raises(ContractError) as error:
        UsageRequest.from_json(json.dumps(usage_payload() | changes))
    assert str(error.value) == "interview_contract: invalid_message"
    assert error.value.__context__ is None
