"""Shared `mw.getCameraMetrics` contract (#42), checked against the TypeScript fixture."""

import copy
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from matchwise_core.camera_metrics import (
    CAMERA_METRICS_MAX_BYTES,
    CameraMetrics,
    parse_camera_metrics,
)
from matchwise_core.interview_contracts import ContractError

_FIXTURE = Path(__file__).resolve().parents[2] / "client/tests/fixtures/camera_metrics.json"
_DATA: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
_INTERVIEW = UUID(_DATA["interviewId"])


def _apply(case: dict[str, Any]) -> dict[str, Any]:
    value: dict[str, Any] = copy.deepcopy(_DATA["metrics"])
    for path, replacement in case.get("set", {}).items():
        *parents, last = path.split(".")
        target: Any = value
        for part in parents:
            target = target[int(part)] if isinstance(target, list) else target[part]
        if isinstance(target, list):
            target[int(last)] = replacement
        else:
            target[last] = replacement
    for key in case.get("remove", []):
        del value[key]
    return value


def test_valid_example_parses_with_numbers_only() -> None:
    result = parse_camera_metrics(json.dumps(_DATA["metrics"]), _INTERVIEW)
    assert isinstance(result, CameraMetrics)
    assert result.overall.eye_contact_share == 0.64
    assert [answer.segment_id for answer in result.answers] == ["mw-2", "mw-4"]
    assert result.answers[1].samples == 0
    assert "0.64" not in repr(result)


def test_empty_reply_means_camera_off_or_unavailable() -> None:
    assert parse_camera_metrics("{}", _INTERVIEW) is None
    assert parse_camera_metrics(b"{}", _INTERVIEW) is None


@pytest.mark.parametrize("case", _DATA["invalid"], ids=lambda case: case["name"])
def test_shared_invalid_examples_are_rejected(case: dict[str, Any]) -> None:
    with pytest.raises(ContractError) as error:
        parse_camera_metrics(json.dumps(_apply(case)), _INTERVIEW)
    assert str(error.value) == "interview_contract: invalid_message"
    assert error.value.__cause__ is None


def test_duplicate_keys_oversize_and_non_json_are_rejected() -> None:
    text = json.dumps(_DATA["metrics"])
    duplicated = text.replace('"schemaVersion": 1,', '"schemaVersion": 1, "schemaVersion": 1,', 1)
    oversize = json.dumps(_DATA["metrics"] | {"pad": "x" * CAMERA_METRICS_MAX_BYTES})
    for raw in (duplicated, oversize, "not json", "[]", "null"):
        with pytest.raises(ContractError):
            parse_camera_metrics(raw, _INTERVIEW)


def test_answer_count_is_bounded() -> None:
    value = copy.deepcopy(_DATA["metrics"])
    template = value["answers"][1]
    value["answers"] = [template | {"segmentId": f"mw-{index}"} for index in range(1, 65)]
    assert len(CameraMetrics.model_validate_json(json.dumps(value)).answers) == 64
    value["answers"].append(template | {"segmentId": "mw-65"})
    with pytest.raises(ValueError):
        CameraMetrics.model_validate_json(json.dumps(value))
