"""Shared report-delivery wire contract (#39), checked against the TypeScript fixture."""

import json
from pathlib import Path
from typing import Any

import pytest
from matchwise_core.interview_contracts import ContractError, WireModel
from matchwise_core.report.delivery import (
    REPORT_ACK_MAX_BYTES,
    REPORT_ENVELOPE_MAX_BYTES,
    TRANSCRIPT_MAX_SEGMENTS,
    ReportAck,
    ReportAckResult,
    ReportEnvelope,
)

_FIXTURE = Path(__file__).resolve().parents[2] / "client/tests/fixtures/report_protocol.json"
_DATA: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
_CASES: list[dict[str, Any]] = _DATA["cases"]
_MODELS: dict[str, type[WireModel]] = {
    "envelope": ReportEnvelope,
    "ack": ReportAck,
    "ackResult": ReportAckResult,
}


def _base() -> dict[str, Any]:
    value: dict[str, Any] = json.loads(json.dumps(_DATA["envelope"]))
    return value


def _payload(case: dict[str, Any]) -> object:
    """Envelope cases are changes applied to the shared base envelope."""
    if case["kind"] != "envelope":
        return case["value"]
    value: Any = _base()
    for change in case["changes"]:
        cursor = value
        for key in change["path"][:-1]:
            cursor = cursor[key]
        if change.get("delete"):
            del cursor[change["path"][-1]]
        else:
            cursor[change["path"][-1]] = change["value"]
    return value


@pytest.mark.parametrize("case", _CASES, ids=[case["name"] for case in _CASES])
def test_shared_examples_match_typescript(case: dict[str, Any]) -> None:
    model = _MODELS[case["kind"]]
    raw = json.dumps(_payload(case))
    if case["valid"]:
        value = model.from_json(raw, max_bytes=REPORT_ENVELOPE_MAX_BYTES)
        # Round trip is lossless apart from defaulted optional fields.
        again = model.from_json(value.model_dump_json(by_alias=True), max_bytes=len(raw) * 2)
        assert again == value
    else:
        with pytest.raises(ContractError, match="interview_contract: invalid_message"):
            model.from_json(raw, max_bytes=REPORT_ENVELOPE_MAX_BYTES)


def test_duplicate_keys_and_size_limits_are_rejected_without_content() -> None:
    base = _base()
    raw = json.dumps(base)
    duplicated = raw.replace('"status": "complete"', '"status": "complete", "status": "partial"')
    for candidate, limit in (
        (duplicated, REPORT_ENVELOPE_MAX_BYTES),
        (raw, len(raw.encode()) - 1),
    ):
        with pytest.raises(ContractError) as error:
            ReportEnvelope.from_json(candidate, max_bytes=limit)
        assert "clarified" not in str(error.value) and error.value.__cause__ is None
    ack = json.dumps(
        {"schemaVersion": 1, "interviewId": base["interviewId"], "deliveryId": "x" * 4096}
    )
    with pytest.raises(ContractError):
        ReportAck.from_json(ack, max_bytes=REPORT_ACK_MAX_BYTES)


def test_transcript_segment_count_is_bounded() -> None:
    base = _base()
    base["status"], base["report"] = "insufficient_evidence", None
    base["transcript"] = [
        {"id": f"turn_{n}", "speaker": "interviewer", "itemId": None, "typed": False, "text": "Q."}
        for n in range(TRANSCRIPT_MAX_SEGMENTS + 1)
    ]
    with pytest.raises(ContractError):
        ReportEnvelope.from_json(json.dumps(base), max_bytes=REPORT_ENVELOPE_MAX_BYTES)


def test_representations_never_expose_report_or_transcript_content() -> None:
    value = ReportEnvelope.from_json(json.dumps(_base()), max_bytes=REPORT_ENVELOPE_MAX_BYTES)
    text = repr(value) + str(value) + repr(value.transcript) + repr(value.report)
    assert text.startswith("ReportEnvelope(status='complete')")
    assert "clarified" not in text and "Tell me about" not in text
