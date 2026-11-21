"""Approved setup choices and metadata retain #11 provenance and removal rules."""

import asyncio
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from matchwise_core.instructions import (
    DEVELOPMENT_SPECIALTIES,
    InstructionSets,
    load_instruction_sets,
)
from matchwise_core.llm import (
    Completion,
    Gateway,
    MockProvider,
    ModelConfig,
    ModelSpec,
)
from matchwise_core.llm.setup import SetupPlanner
from matchwise_core.llm.validation import PlannerValidationError, validate_planner
from matchwise_core.schemas.cv import (
    CvProcessingResult,
    CvSchemaError,
    DerivedFragment,
    PlannedCvQuestion,
    PlannedRedFlag,
    PlannerInput,
    PlannerOutput,
    ProfileFacts,
    SetupConfiguration,
)
from pydantic import ValidationError
from setup_gateway_fixtures import SOURCE as WIRE_SOURCE
from setup_gateway_fixtures import wire_data
from test_setup_validation import SOURCE, candidate


def configuration(**changes: object) -> SetupConfiguration:
    return SetupConfiguration.parse(
        {
            "applicantType": "us_md",
            "programType": "university",
            "styles": ["traditional"],
            "targetMinutes": 15,
            **changes,
        }
    )


def metadata_output() -> dict[str, Any]:
    value = candidate()
    for index, question in enumerate(value["cvQuestions"], 1):
        question.update(
            id=f"CV-{index}",
            domains=["APP"],
            probes=[{"text": question["text"], "sourceFactIds": question["sourceFactIds"]}],
        )
    value["redFlag"]["typeId"] = "RF-GAP"
    return value


@pytest.fixture
def instructions(synthetic_pack: Path) -> InstructionSets:
    return load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)


def validate(value: dict[str, Any], instructions: InstructionSets) -> PlannerOutput:
    return validate_planner(
        json.dumps(value),
        PlannerInput(cv_text=SOURCE, configuration=configuration()),
        instructions=instructions,
    )


def test_setup_configuration_is_private_frozen_and_revalidated() -> None:
    private = "SYNTHETIC_PRIVATE_PROGRAM_NOTES"
    value = configuration(programName="Synthetic program", programNotes=private)
    assert value.specialty == "internal-medicine"
    assert value.program_notes == private and private not in repr(value)
    assert PlannerInput(configuration=value).configuration == value
    with pytest.raises(ValidationError):
        value.program_notes = "changed"
    corrupt = value.model_copy(update={"target_minutes": 999})
    with pytest.raises(CvSchemaError):
        PlannerInput(configuration=corrupt)


@pytest.mark.parametrize(
    "changes",
    [
        {"specialty": "general-surgery"},
        {"applicantType": "unknown"},
        {"programType": "unknown"},
        {"styles": []},
        {"styles": ["traditional", "traditional"]},
        {"styles": ["unknown"]},
        {"targetMinutes": 15.0},
        {"targetMinutes": "15"},
        {"targetMinutes": 20},
        {"programName": "x" * 257},
        {"programNotes": "x" * 16001},
        {"model": "applicant-selected"},
    ],
)
def test_setup_configuration_rejects_unknown_or_invalid_choices(changes: dict[str, object]) -> None:
    with pytest.raises(CvSchemaError, match="cv_schema: invalid_profile"):
        configuration(**changes)


def test_legacy_fragment_objects_remain_readable_without_runtime_metadata() -> None:
    fragment = DerivedFragment(text="Synthetic service", source_fact_ids=("exp_1",))
    question = PlannedCvQuestion.model_validate(fragment)
    flag = PlannedRedFlag.model_validate(fragment)
    assert question.id is None and not question.domains and not question.probes
    assert flag.type_id is None
    legacy = PlannerOutput.parse(candidate())
    assert legacy.cv_questions[0].id is None


def test_configured_planner_accepts_the_approved_metadata(instructions: InstructionSets) -> None:
    output = validate(metadata_output(), instructions)
    assert output.cv_questions[0].id == "CV-1"
    assert output.cv_questions[0].domains == ("APP",)
    assert len(output.cv_questions[0].probes) == 1
    assert output.red_flag is not None and output.red_flag.type_id == "RF-GAP"


def test_approved_control_metadata_is_not_redacted_as_an_applicant_name(
    instructions: InstructionSets,
) -> None:
    value = metadata_output()
    value["excludedIdentifiers"] = ["Avery App", "Jordan Gap"]
    value["cvProfile"]["gapsOrTransitions"][0]["id"] = "transition_1"
    value["redFlag"]["sourceFactIds"][0] = "transition_1"
    output = validate(value, instructions)
    assert output.cv_questions[0].domains == ("APP",)
    assert output.red_flag is not None and output.red_flag.type_id == "RF-GAP"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", None),
        ("id", "COMM-1"),
        ("id", "RF-GAP"),
        ("id", "RF-UNUSED"),
        ("id", "_bad"),
        ("id", "-bad"),
        ("id", "CVT-EDU"),
        ("templateRef", "CVT-UNKNOWN"),
        ("templateRef", "CVT-HOBBY"),
        ("domains", []),
        ("domains", ["APP", "APP"]),
        ("domains", ["unknown"]),
        ("probes", []),
    ],
)
def test_configured_questions_require_valid_complete_metadata(
    instructions: InstructionSets,
    field: str,
    value: object,
) -> None:
    result = metadata_output()
    result["cvQuestions"][0][field] = value
    with pytest.raises(PlannerValidationError):
        validate(result, instructions)


@pytest.mark.parametrize(
    "kind", ["duplicate_id", "probe_unknown", "probe_outside", "probe_claim", "probe_contact"]
)
def test_question_probes_share_parent_provenance_and_identifier_guards(
    instructions: InstructionSets,
    kind: str,
) -> None:
    value = metadata_output()
    question = value["cvQuestions"][0]
    probe = question["probes"][0]
    if kind == "duplicate_id":
        question["id"] = value["cvQuestions"][1]["id"]
    elif kind == "probe_unknown":
        probe["sourceFactIds"] = ["missing"]
    elif kind == "probe_outside":
        probe["sourceFactIds"] = ["exp_2"]
    elif kind == "probe_claim":
        probe["text"] = "Won an unsupported achievement"
    else:
        probe["text"] = "private@example.invalid"
    with pytest.raises(PlannerValidationError):
        validate(value, instructions)


@pytest.mark.parametrize("type_id", [None, "RF-UNKNOWN", "RF-GAP-SPOOF"])
def test_red_flag_type_requires_an_approved_loaded_protocol_type(
    instructions: InstructionSets,
    type_id: object,
) -> None:
    value = metadata_output()
    value["redFlag"]["typeId"] = type_id
    with pytest.raises(PlannerValidationError):
        validate(value, instructions)


def test_configured_results_fail_closed_without_the_loaded_instruction_contract() -> None:
    with pytest.raises(PlannerValidationError):
        validate_planner(
            json.dumps(metadata_output()),
            PlannerInput(cv_text=SOURCE, configuration=configuration()),
        )
    with pytest.raises(PlannerValidationError):
        validate_planner(json.dumps(metadata_output()), PlannerInput(cv_text=SOURCE))
    legacy = candidate()
    legacy["cvQuestions"][0]["templateRef"] = "CVT-HOBBY"
    with pytest.raises(PlannerValidationError):
        validate_planner(json.dumps(legacy), PlannerInput(cv_text=SOURCE))


def test_metadata_and_probes_survive_only_the_existing_filtered_projection(
    instructions: InstructionSets,
) -> None:
    output = validate(metadata_output(), instructions)
    facts = ProfileFacts.build(output.cv_profile, uuid4())
    full = facts.project((), output)
    filtered = facts.project(("exp_1", "gap_1"), output)
    assert full.cv_questions[0].id == "CV-1" and full.cv_questions[0].probes
    assert [question.id for question in filtered.cv_questions] == ["CV-2"]
    assert filtered.cv_questions[0].probes == output.cv_questions[1].probes
    assert not filtered.inferred_context and filtered.red_flag is None
    assert "Synthetic service" not in filtered.model_dump_json()
    assert output.red_flag is not None
    empty = facts.project(tuple(facts.fact_ids), output)
    assert not empty.cv_questions and empty.red_flag is None


def test_removing_a_probe_supporting_fact_suppresses_the_whole_question(
    instructions: InstructionSets,
) -> None:
    value = metadata_output()
    question = value["cvQuestions"][0]
    question["sourceFactIds"].append("exp_2")
    question["probes"] = [
        {"text": "Describe Synthetic teaching experience?", "sourceFactIds": ["exp_2"]}
    ]
    output = validate(value, instructions)
    facts = ProfileFacts.build(output.cv_profile, uuid4())
    assert not facts.project(("exp_2",), output).cv_questions


def test_probe_name_variants_use_the_same_redaction_as_the_profile(
    instructions: InstructionSets,
) -> None:
    value = metadata_output()
    value["excludedIdentifiers"] = ["Avery Chen"]
    value["cvProfile"]["experiences"][0]["highlights"].append("Avery Chen Synthetic service")
    value["cvQuestions"][0]["probes"][0]["text"] = "Tell me about Dr. A. Chen Synthetic service?"
    output = validate_planner(
        json.dumps(value),
        PlannerInput(
            cv_text=SOURCE + "Avery Chen Synthetic service",
            configuration=configuration(),
        ),
        instructions=instructions,
    )
    assert output.cv_questions[0].probes[0].text == "Tell me about [redacted] Synthetic service?"


def test_program_notes_do_not_authorize_invented_applicant_facts(
    instructions: InstructionSets,
) -> None:
    value = metadata_output()
    value["cvProfile"]["experiences"][0]["highlights"].append("Won unsupported achievement")
    with pytest.raises(PlannerValidationError):
        validate_planner(
            json.dumps(value),
            PlannerInput(
                cv_text=SOURCE,
                configuration=configuration(programNotes="Won unsupported achievement"),
            ),
            instructions=instructions,
        )


@pytest.mark.parametrize("valid", [False, True])
def test_configured_gateway_requires_compact_metadata_on_first_response(
    instructions: InstructionSets,
    valid: bool,
) -> None:
    value = wire_data()
    value["redFlag"] = None
    if not valid:
        value["cvQuestions"][0]["templateRef"] = "CVT-UNKNOWN"
    provider = MockProvider([Completion(json.dumps(value)), Completion(json.dumps(value))])
    planner = SetupPlanner(
        Gateway(
            providers={"test": provider},
            models=ModelConfig(ModelSpec("test", "setup"), ModelSpec("test", "report")),
        ),
        instructions,
    )

    async def run() -> None:
        try:
            source = PlannerInput(
                personal_statement_text=WIRE_SOURCE, configuration=configuration()
            )
            result = await planner.plan_with_metadata(source)
            assert result.attempts == 1 and isinstance(result.content, CvProcessingResult)
            if valid:
                assert result.content.outcome == "COMPLETE"
                assert result.content.output.cv_questions[0].id == "cvq_0"
                assert result.content.output.cv_questions[0].domains == ("APP",)
            else:
                assert result.content.outcome == "PARTIAL"
                assert len(result.content.output.cv_questions) == 1
                assert "CVT-UNKNOWN" not in result.content.output.model_dump_json()
        finally:
            await planner.aclose()

    asyncio.run(run())
    assert provider.calls == 1 and provider.closed
