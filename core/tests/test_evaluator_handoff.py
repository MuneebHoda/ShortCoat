"""Originals have a separate private bound and never enlarge the live projection."""

import json
import random
from pathlib import Path
from uuid import uuid4

import pytest
from live_fixtures import make_instructions
from matchwise_core.interview_contracts import (
    CONTEXT_MAX_BYTES,
    EVALUATOR_TEXT_MAX_BYTES,
    PRIVATE_HANDOFF_MAX_BYTES,
    ContextEnvelope,
    ContractError,
    EvaluatorInputs,
    LiveContext,
)
from matchwise_core.selection import NaturalItem, select_questions


def envelope(tmp_path: Path, **updates: object) -> ContextEnvelope:
    instructions = make_instructions(tmp_path)
    identifier = uuid4()
    values: dict[str, object] = {
        "schema_version": 2,
        "instruction_version": instructions.instruction_version,
        "interview_id": identifier,
        "job_id": "synthetic-job",
        "room_name": f"mw-{identifier}",
        "student_identity": f"student-{identifier}",
        "agent_identity": f"agent-{identifier}",
        "target_minutes": 15,
        "selection": select_questions(
            instructions.specialties["internal-medicine"],
            instructions.core,
            styles=("traditional",),
            rng=random.Random(31),
        ),
        "context": LiveContext(
            applicant_type="us_md", program_type="community", styles=("traditional",)
        ),
        **updates,
    }
    return ContextEnvelope.model_validate(values)


def test_two_maximum_originals_fit_derived_private_wire_bound(tmp_path: Path) -> None:
    # Control characters exercise JSON's six-byte escape expansion.
    original = "\0" * EVALUATOR_TEXT_MAX_BYTES
    value = envelope(
        tmp_path,
        evaluator_inputs=EvaluatorInputs(
            cv_text=original,
            personal_statement_text=original,
        ),
    )
    raw = value.model_dump_json(by_alias=True)
    assert CONTEXT_MAX_BYTES < len(raw.encode()) <= PRIVATE_HANDOFF_MAX_BYTES
    result = ContextEnvelope.from_json(raw, max_bytes=PRIVATE_HANDOFF_MAX_BYTES)
    assert result.evaluator_inputs is not None
    assert result.evaluator_inputs.cv_text == original
    assert result.evaluator_inputs.personal_statement_text == original
    assert result.context.applicant_summary == result.context.personal_statement == ""
    assert "evaluatorInputs" not in result.context.model_dump(by_alias=True)


@pytest.mark.parametrize("field", ["cvText", "personalStatementText"])
def test_originals_enforce_utf8_byte_limits(tmp_path: Path, field: str) -> None:
    raw = json.loads(envelope(tmp_path).model_dump_json(by_alias=True))
    marker = "SYNTHETIC_PRIVATE_ORIGINAL_CANARY"
    raw["evaluatorInputs"] = {field: marker + "é" * (EVALUATOR_TEXT_MAX_BYTES // 2)}
    with pytest.raises(ContractError) as caught:
        ContextEnvelope.from_json(json.dumps(raw), max_bytes=PRIVATE_HANDOFF_MAX_BYTES)
    assert marker not in str(caught.value)
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    traceback = caught.value.__traceback__
    while traceback is not None:
        frame = traceback.tb_frame
        if frame.f_code.co_filename.endswith("interview_contracts.py"):
            assert marker not in repr(frame.f_locals)
        traceback = traceback.tb_next


def test_originals_do_not_increase_allowed_live_context(tmp_path: Path) -> None:
    value = envelope(tmp_path)
    raw = json.loads(value.model_dump_json(by_alias=True))
    raw["applicationItems"] = [
        {
            "id": "CV-1",
            "block": "application",
            "intent": "x" * CONTEXT_MAX_BYTES,
            "suggested_wording": "Synthetic question",
            "probes": [],
            "behavioral_followup": None,
            "delivery": "natural",
            "domains": ["APP"],
        }
    ]
    raw["evaluatorInputs"] = {"cvText": "Synthetic original"}
    with pytest.raises(ContractError):
        ContextEnvelope.from_json(json.dumps(raw), max_bytes=PRIVATE_HANDOFF_MAX_BYTES)


def test_original_representations_are_private_and_metadata_survives(tmp_path: Path) -> None:
    marker = "SYNTHETIC_PRIVATE_EVALUATOR_INPUT"
    originals = EvaluatorInputs(cv_text=marker)
    item = NaturalItem("CV-1", "application", "Synthetic", "Synthetic", (), None, domains=("APP",))
    value = envelope(tmp_path, evaluator_inputs=originals, application_items=(item,))
    assert marker not in repr(value) + repr(originals) + str(originals)
    assert value.application_items[0].domains == ("APP",)


@pytest.mark.parametrize("history", [["PROF-1", "not an id"], ["PROF-1"] * 65, "PROF-1", [1]])
def test_previous_item_ids_are_bounded_question_identifiers(
    tmp_path: Path, history: object
) -> None:
    raw = json.loads(envelope(tmp_path).model_dump_json(by_alias=True))
    assert raw["previousItemIds"] == []
    raw["previousItemIds"] = history
    with pytest.raises(ContractError):
        ContextEnvelope.from_json(json.dumps(raw), max_bytes=PRIVATE_HANDOFF_MAX_BYTES)
    raw["previousItemIds"] = ["PROF-1", "OPT-ETHICS-2"]
    result = ContextEnvelope.from_json(json.dumps(raw), max_bytes=PRIVATE_HANDOFF_MAX_BYTES)
    assert result.previous_item_ids == ("PROF-1", "OPT-ETHICS-2")
