"""Planner JSON-text requests; historical strict-schema evidence stays intact."""

import asyncio
import copy
import json
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import UUID

import anthropic
import httpx2
import pytest
from matchwise_core.instructions import DEVELOPMENT_SPECIALTIES, load_instruction_sets
from matchwise_core.llm import AnthropicProvider
from matchwise_core.llm.cv_wire_schema import CompactPlannerOutput, planner_wire_schema
from matchwise_core.llm.validation import PlannerValidationError, validate_planner
from matchwise_core.schemas.cv import PlannerInput, PlannerOutput, ProfileFacts
from pydantic import BaseModel
from setup_gateway_fixtures import SOURCE, wire_data, wire_json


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
    assert sum(len(set(v["properties"]) - set(v["required"])) for v in before) == 17
    for original, compiled in zip(before, after, strict=True):
        assert compiled["required"] == list(compiled["properties"])
        assert compiled["additionalProperties"] is False
        compiled["required"] = original["required"]
    # Only field presence changes on the wire: no field/type/union/ref/default,
    # bounds, enum, descriptions or closed-object policy is removed.
    assert wire == untouched
    assert baseline == untouched


@pytest.mark.parametrize("schema", [PlannerOutput, CompactPlannerOutput])
def test_real_sdk_sends_planner_json_text_guide_and_keeps_original_defaults(
    schema: type[BaseModel],
) -> None:
    expected = (
        CompactPlannerOutput.parse(wire_data())
        if schema is CompactPlannerOutput
        else PlannerOutput(cv_profile=None)
    )
    original_schema = schema.model_json_schema(by_alias=True)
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
        assert guide["text"] == instruction + "\n" + json.dumps(original_schema, ensure_ascii=False)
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
                schema=schema,
                timeout=1,
            )
            assert schema.model_validate_json(result.raw_json) == expected
        finally:
            await provider.aclose()

    asyncio.run(run())
    assert calls == 1
    assert schema.model_json_schema(by_alias=True) == original_schema


def compact_validate(
    value: dict[str, Any], synthetic_pack: Path, text: str = SOURCE
) -> PlannerOutput:
    instructions = load_instruction_sets(
        synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES
    )
    return validate_planner(
        json.dumps(value), PlannerInput(cv_text=text), instructions=instructions, compact=True
    )


def test_compact_compiles_canonical_ids_dependencies_and_own_evidence(synthetic_pack: Path) -> None:
    value = wire_data()
    question = value["cvQuestions"][0]
    question["probes"] = [
        {"probeRef": "/templates/1/probes/0", "evidence": ["/cvProfile/skillsAndLanguages/1"]}
    ]
    output = compact_validate(value, synthetic_pack)
    assert output.cv_profile is not None
    assert [point.id for point in output.cv_profile.talking_points] == [
        "hook_0",
        "hook_1",
        "hook_2",
    ]
    assert [point.text for point in output.cv_profile.talking_points] == [
        "Synthetic service",
        "Synthetic teaching",
        "Education",
    ]
    assert [
        item.model_dump(mode="json", by_alias=True) for item in output.profile_dependencies
    ] == [
        {"derivedFactId": "hook_0", "sourceFactIds": ["exp_0"]},
        {"derivedFactId": "hook_1", "sourceFactIds": ["exp_1", "exp_0"]},
        {"derivedFactId": "hook_2", "sourceFactIds": ["research_topic_0"]},
    ]
    assert output.cv_questions[0].id == "cvq_0"
    assert output.cv_questions[0].source_fact_ids == ("hook_2", "skill_1")
    assert output.cv_questions[0].probes[0].source_fact_ids == ("skill_1",)
    assert output.cv_profile.experiences[0].organization is None
    # Full provenance validation is still mandatory on the compiled result.
    assert PlannerOutput.parse(output) == output


@pytest.mark.parametrize(
    "bad_ref",
    [
        "exp_0",
        "CV-1",
        "/cvProfile/experiences/9/title",
        "/cvProfile/experiences/00/title",
        "/cvProfile/experiences/0",
        "/cvProfile/experiences/0/id",
        "/cvProfile/experiences/0/category",
        "/cvProfile/experiences/0/organization",
        "/excludedIdentifiers/0",
        "/configuration/programNotes",
        "/cvProfile/research/publicationsCount",
        "/cvProfile/talkingPoints/99/text",
        "https://example.test/evidence",
        "/cvProfile/experiences/0/highlights/0/../title",
    ],
)
def test_compact_rejects_nonexistent_or_nonselectable_refs(
    synthetic_pack: Path, bad_ref: str
) -> None:
    value = wire_data()
    value["cvQuestions"][0]["evidence"] = [bad_ref]
    with pytest.raises(PlannerValidationError, match="invalid_output"):
        compact_validate(value, synthetic_pack)


@pytest.mark.parametrize(
    "failure",
    [
        "self",
        "forward",
        "missing_selection",
        "duplicate",
        "wrong_leaf",
        "probe_mask",
        "unsupported",
        "qualifier",
        "missing_inventory",
        "invented_ids",
        "invented_dependencies",
        "absent_count",
        "negative_count",
        "duplicate_count",
        "null_optional",
        "whitespace_optional",
    ],
)
def test_compact_failures_are_rejected_without_inference(
    synthetic_pack: Path, failure: str
) -> None:
    value = wire_data()
    point = value["cvProfile"]["talkingPoints"][0]
    question = value["cvQuestions"][0]
    source = SOURCE
    if failure in {"self", "forward"}:
        point["textAt"] = f"/cvProfile/talkingPoints/{0 if failure == 'self' else 1}/text"
    elif failure == "missing_selection":
        del point["whyAt"]
    elif failure == "duplicate":
        question["evidence"] *= 2
    elif failure in {"wrong_leaf", "probe_mask"}:
        question["evidence"] = ["/cvProfile/experiences/0/highlights/0"]
        if failure == "probe_mask":
            question["probes"] = [
                {
                    "probeRef": "/templates/1/probes/0",
                    "evidence": ["/cvProfile/experiences/0/title"],
                }
            ]
    elif failure == "unsupported":
        question["text"] = "Performed transplant surgery"
    elif failure == "qualifier":
        source = SOURCE.replace("Synthetic service", "Observed Synthetic service")
    elif failure == "missing_inventory":
        del value["excludedIdentifiers"]
    elif failure == "invented_ids":
        value["cvProfile"]["experiences"][0]["id"] = "arbitrary"
    elif failure == "invented_dependencies":
        value["profileDependencies"] = []
    elif failure in {"absent_count", "negative_count", "duplicate_count"}:
        value["cvProfile"]["research"]["publicationsCount"] = {
            "absent_count": [2],
            "negative_count": [-1],
            "duplicate_count": [0, 1],
        }[failure]
    else:
        value["cvProfile"]["experiences"][0]["organization"] = (
            None if failure == "null_optional" else " "
        )
    with pytest.raises(PlannerValidationError, match="invalid_output"):
        compact_validate(value, synthetic_pack, source)


def test_compact_preserves_explicit_zero_and_identifier_redaction(synthetic_pack: Path) -> None:
    value = wire_data()
    value["cvProfile"]["research"]["publicationsCount"] = [0]
    value["excludedIdentifiers"] = ["Jordan Vale"]
    value["cvProfile"]["experiences"][0]["title"] = "Jordan Vale Synthetic service"
    source = "Applicant: Jordan Vale\n0 publications. " + SOURCE.replace(
        "Synthetic service", "Jordan Vale Synthetic service"
    )
    output = compact_validate(value, synthetic_pack, source)
    assert output.cv_profile is not None
    assert output.cv_profile.research.publications_count == 0
    assert output.cv_profile.research.presentations_count is None
    assert "Jordan" not in output.cv_questions[0].text
    assert output.cv_profile.talking_points[0].text == "[redacted] Synthetic service"


def test_compact_invalid_tracebacks_and_deadlines_do_not_retain_content(
    synthetic_pack: Path,
) -> None:
    instructions = load_instruction_sets(
        synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES
    )
    raw = wire_json().replace("Synthetic service", "PRIVATE_COMPACT_CANARY")
    with pytest.raises(PlannerValidationError) as caught:
        validate_planner(raw, PlannerInput(cv_text=SOURCE), instructions=instructions, compact=True)
    assert caught.value.__cause__ is caught.value.__context__ is None
    tb = caught.value.__traceback__
    while tb:
        if tb.tb_frame.f_code.co_filename.endswith("validation.py"):
            assert "PRIVATE_COMPACT_CANARY" not in repr(tb.tb_frame.f_locals)
        tb = tb.tb_next
    with pytest.raises(TimeoutError):
        validate_planner(
            wire_json(),
            PlannerInput(cv_text=SOURCE),
            instructions=instructions,
            compact=True,
            deadline=monotonic() - 1,
        )


def test_compact_preserves_all_fact_id_conventions_and_review_snapshot(
    synthetic_pack: Path,
) -> None:
    value = wire_data()
    profile = value["cvProfile"]
    profile["education"] = [
        {
            "degree": "MD",
            "institution": "Synthetic University",
            "years": "2022",
            "honors": ["Service honor"],
        }
    ]
    profile["awards"] = [{"name": "Teaching award", "year": "2025"}]
    profile["research"].update(publicationsCount=[2], presentationsCount=[1])
    output = compact_validate(
        value,
        synthetic_pack,
        SOURCE + " MD; Synthetic University; 2022; Service honor; Teaching award; 2025; "
        "2 publications; 1 presentations.",
    )
    facts = ProfileFacts.build(output.cv_profile, UUID(int=0))
    assert facts.fact_ids == frozenset(
        {
            "edu_0",
            "exp_0",
            "exp_1",
            "award_0",
            "gap_0",
            "hook_0",
            "hook_1",
            "hook_2",
            "research_topic_0",
            "research_publications_count",
            "research_presentations_count",
            "skill_0",
            "skill_1",
            "interest_0",
        }
    )
    projected = facts.project(("exp_0", "skill_0"), output)
    assert projected.cv_profile is not None
    assert [record.id for record in projected.cv_profile.experiences] == ["exp_1"]
    assert [point.id for point in projected.cv_profile.talking_points] == ["hook_2"]
    assert (
        projected.cv_questions == ()
        and projected.inferred_context == ()
        and projected.red_flag is None
    )
    assert projected.cv_profile.skills_and_languages == ("Statistics",)
    # Removal is projected from the original ID/path snapshot, never recompiled.
    assert "skill_1" in facts.fact_ids and output.cv_questions[0].id == "cvq_0"


@pytest.mark.parametrize("documents", ["cv", "statement", "both"])
def test_compact_realistic_content_reduces_serialized_response(
    synthetic_pack: Path, documents: str
) -> None:
    phrases = [
        "Synthetic service coordinating weekly community education sessions with supervised "
        "volunteers and preparing accessible information about local resources",
        "Synthetic teaching facilitating small group practice sessions for junior students "
        "and collecting feedback to improve the clarity of structured explanations",
        "Collaboration with supervised volunteers to plan accessible community sessions "
        "and share clear responsibilities before each scheduled activity",
    ]
    value = wire_data()
    value["cvProfile"]["experiences"][0]["title"] = phrases[0]
    value["cvProfile"]["experiences"][1]["title"] = phrases[1]
    value["cvProfile"]["experiences"][0]["highlights"][0] = phrases[2]
    # Three genuinely different hooks/context passages, each copied by Python.
    value["cvProfile"]["talkingPoints"][2] = {
        "textAt": "/cvProfile/experiences/0/highlights/0",
        "whyAt": "/cvProfile/experiences/1/title",
    }
    value["cvQuestions"][0]["bindings"] = {"project": "/cvProfile/research/topics/0"}
    value["cvQuestions"][0]["evidence"] = ["/cvProfile/research/topics/0"]
    value["inferredContext"] = [
        {"kind": "mission", "evidence": ["/cvProfile/experiences/0/title"]},
        {"kind": "career", "evidence": ["/cvProfile/research/topics/0"]},
    ]
    text = SOURCE + ". " + ". ".join(phrases)
    source = PlannerInput(
        cv_text=text if documents != "statement" else None,
        personal_statement_text=text if documents != "cv" else None,
    )
    instructions = load_instruction_sets(
        synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES
    )
    output = validate_planner(json.dumps(value), source, instructions=instructions, compact=True)
    compact_bytes = len(json.dumps(value, separators=(",", ":")).encode())
    expanded_bytes = len(output.model_dump_json(by_alias=True).encode())
    assert compact_bytes <= expanded_bytes * 0.70, (compact_bytes, expanded_bytes)


@pytest.mark.parametrize(
    "failure",
    [
        "unknown_template",
        "binding_outside",
        "missing_binding",
        "wrong_slot",
        "wrong_field",
        "cross_template_probe",
        "unknown_probe",
        "duplicate_probe",
        "duplicate_question",
        "duplicate_hook",
        "unsupported_context",
        "derived_context",
        "array_red_flag",
        "invented_text",
        "invented_domains",
        "too_few_hooks",
        "unsupported_red_flag",
        "negated_teaching",
    ],
)
def test_compact_contract_rejects_invalid_selections_and_assertions(
    synthetic_pack: Path,
    failure: str,
) -> None:
    value = wire_data()
    question = value["cvQuestions"][0]
    source = SOURCE
    if failure == "unknown_template":
        question["templateRef"] = "CVT-UNKNOWN"
    elif failure == "binding_outside":
        question["bindings"]["project"] = "/cvProfile/experiences/0/title"
    elif failure == "missing_binding":
        question["bindings"] = {}
    elif failure == "wrong_slot":
        question["bindings"] = {"role": question["evidence"][0]}
    elif failure == "wrong_field":
        question["bindings"] = {"project": "/cvProfile/experiences/0/title"}
        question["evidence"] = ["/cvProfile/experiences/0/title"]
    elif failure in {"cross_template_probe", "unknown_probe"}:
        question["probes"][0]["probeRef"] = (
            "/templates/2/probes/0"
            if failure == "cross_template_probe"
            else "/templates/99/probes/0"
        )
    elif failure == "duplicate_probe":
        question["probes"] *= 2
    elif failure == "duplicate_question":
        value["cvQuestions"][1] = copy.deepcopy(question)
    elif failure == "duplicate_hook":
        value["cvProfile"]["talkingPoints"][1] = copy.deepcopy(
            value["cvProfile"]["talkingPoints"][0]
        )
    elif failure == "unsupported_context":
        value["inferredContext"][0]["kind"] = "career"
    elif failure == "derived_context":
        value["inferredContext"][0]["evidence"] = ["/cvProfile/talkingPoints/0/text"]
    elif failure == "array_red_flag":
        value["redFlag"] = []
    elif failure == "invented_text":
        question["text"] = "Invented achievement"
    elif failure == "invented_domains":
        question["domains"] = ["APP"]
    elif failure == "too_few_hooks":
        value["cvProfile"]["talkingPoints"] = value["cvProfile"]["talkingPoints"][:2]
    elif failure == "unsupported_red_flag":
        value["redFlag"]["evidence"] = ["/cvProfile/experiences/0/title"]
    else:
        value["cvProfile"]["experiences"][1]["title"] = "Observed Synthetic teaching"
        source = SOURCE.replace("Synthetic teaching", "Observed Synthetic teaching")
    with pytest.raises(PlannerValidationError):
        compact_validate(value, synthetic_pack, source)


@pytest.mark.parametrize("count", [0, 1])
def test_thin_documents_have_explicit_nonready_outcome_without_filling_quotas(
    synthetic_pack: Path,
    count: int,
) -> None:
    from matchwise_core.llm import (
        Completion,
        Gateway,
        GatewayError,
        MockProvider,
        ModelConfig,
        ModelSpec,
    )
    from matchwise_core.llm.setup import SetupPlanner

    value = wire_data()
    value.update(outcome="insufficientEvidence", cvQuestions=value["cvQuestions"][:count])
    value["cvProfile"]["talkingPoints"] = []
    # The transport can honestly report thin input; it cannot become a ready plan.
    assert len(CompactPlannerOutput.parse(value).cv_questions) == count
    provider = MockProvider([Completion(json.dumps(value)), Completion(wire_json())])
    planner = SetupPlanner(
        Gateway(
            providers={"test": provider},
            models=ModelConfig(ModelSpec("test", "setup"), ModelSpec("test", "report")),
        ),
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES),
    )

    async def run() -> None:
        try:
            with pytest.raises(GatewayError, match="invalid_output") as caught:
                await planner.plan(PlannerInput(cv_text="Thin synthetic document"))
            assert caught.value.attempts == 1
        finally:
            await planner.aclose()

    asyncio.run(run())
    assert provider.calls == 1


def test_actual_faculty_templates_context_red_flags_and_unscored_metadata() -> None:
    instructions = load_instruction_sets(
        Path(__file__).resolve().parents[2] / "instruction-sets",
        enabled_specialties=DEVELOPMENT_SPECIALTIES,
    )
    catalog = instructions.core.cv_question_templates
    value = wire_data()
    for question in value["cvQuestions"]:
        index = next(i for i, t in enumerate(catalog.templates) if t.id == question["templateRef"])
        question["probes"][0]["probeRef"] = f"/templates/{index}/probes/0"
    value["redFlag"]["bindings"] = {"period": "/cvProfile/gapsOrTransitions/0/description"}
    source = PlannerInput(cv_text=SOURCE)
    output = validate_planner(json.dumps(value), source, instructions=instructions, compact=True)
    wording_matches = output.cv_questions[0].text == catalog.templates[0].question.format(
        project="Education"
    )
    assert wording_matches
    probe_matches = output.cv_questions[0].probes[0].text == catalog.templates[0].probes[0]
    assert probe_matches
    assert output.cv_questions[0].domains == catalog.templates[0].scored_as
    assert output.red_flag is not None
    flag_matches = output.red_flag.text == catalog.red_flag_protocol.types[0].question.format(
        period="Synthetic gap during 2024"
    )
    assert flag_matches
    context = output.inferred_context[0]
    assert "(inference)" in context.text and "Synthetic service" in context.text
    assert "Confirm" in context.text and context.source_fact_ids == ("exp_0",)
    # Exact-phrase protection still rejects these strings on the historical free-prose path.
    with pytest.raises(PlannerValidationError):
        validate_planner(output.model_dump_json(by_alias=True), source, instructions=instructions)
    value["redFlag"] = None
    value["cvQuestions"][0] = {
        "templateRef": "CVT-HOBBY",
        "bindings": {"interest": "/cvProfile/interests/0"},
        "evidence": ["/cvProfile/interests/0"],
        "probes": [
            {
                "probeRef": "/defaultProbes/internal-medicine/G/0",
                "evidence": ["/cvProfile/interests/0"],
            }
        ],
    }
    output = validate_planner(json.dumps(value), source, instructions=instructions, compact=True)
    assert output.red_flag is None and output.cv_questions[0].domains == ()
    assert output.cv_questions[0].template_ref == "CVT-HOBBY"
    facts = ProfileFacts.build(output.cv_profile, UUID(int=0))
    retained = facts.project((), output)
    assert retained.cv_questions[0].template_ref == "CVT-HOBBY"
    filtered = facts.project(("interest_0", "exp_0"), output)
    assert not filtered.cv_questions and not filtered.inferred_context


@pytest.mark.parametrize("omit_verification", [False, True])
def test_actual_img_verification_uses_same_site_evidence_and_counts_as_cv_question(
    omit_verification: bool,
) -> None:
    instructions = load_instruction_sets(
        Path(__file__).resolve().parents[2] / "instruction-sets",
        enabled_specialties=DEVELOPMENT_SPECIALTIES,
    )
    value = wire_data()
    value["redFlag"] = None
    value["cvProfile"]["experiences"].append(
        {
            "category": "clinical",
            "title": "United States clinical rotation",
            "organization": "Synthetic Hospital",
            "timeframe": "",
            "highlights": [],
        }
    )
    question = value["cvQuestions"][0]
    if not omit_verification:
        question.update(
            templateRef="/img_usce_verification/0",
            bindings={"site": "/cvProfile/experiences/2/organization"},
            evidence=["/cvProfile/experiences/2/organization", "/cvProfile/experiences/2/title"],
            probes=[
                {
                    "probeRef": "/defaultProbes/internal-medicine/G/0",
                    "evidence": ["/cvProfile/experiences/2/title"],
                }
            ],
        )
    else:
        question["probes"][0]["probeRef"] = "/templates/0/probes/0"
    value["cvQuestions"][1]["probes"][0]["probeRef"] = "/templates/4/probes/0"
    from matchwise_core.schemas.cv import SetupConfiguration

    configuration = SetupConfiguration.parse(
        {
            "applicantType": "img",
            "programType": "community",
            "styles": ["traditional"],
            "targetMinutes": 15,
        }
    )
    source = PlannerInput(
        cv_text=SOURCE + "\n\nUnited States clinical rotation; Synthetic Hospital.",
        configuration=configuration,
    )
    if omit_verification:
        with pytest.raises(PlannerValidationError):
            validate_planner(json.dumps(value), source, instructions=instructions, compact=True)
    else:
        output = validate_planner(
            json.dumps(value), source, instructions=instructions, compact=True
        )
        assert len(output.cv_questions) == 2
        assert output.cv_questions[0].domains == ("APP",)
        assert "Synthetic Hospital" in output.cv_questions[0].text
        assert output.cv_questions[0].source_fact_ids == ("exp_2",)


@pytest.mark.parametrize(
    "description",
    ["No gap during 2024", "Gap for medical leave during 2024", "Surgery in Singapore"],
)
def test_compact_red_flags_cannot_promote_negated_or_health_evidence(
    synthetic_pack: Path,
    description: str,
) -> None:
    value = wire_data()
    value["cvProfile"]["gapsOrTransitions"][0]["description"] = description
    with pytest.raises(PlannerValidationError):
        compact_validate(value, synthetic_pack, SOURCE + "\n\n" + description)


@pytest.mark.parametrize("first", [False, True])
def test_actual_multi_research_template_requires_a_nonfirst_item(first: bool) -> None:
    instructions = load_instruction_sets(
        Path(__file__).resolve().parents[2] / "instruction-sets",
        enabled_specialties=DEVELOPMENT_SPECIALTIES,
    )
    value = wire_data()
    value["redFlag"] = None
    topics = ["Education", "Project one", "Project two", "Project three", "Project four"]
    value["cvProfile"]["research"]["topics"] = topics
    ref = f"/cvProfile/research/topics/{0 if first else 1}"
    value["cvQuestions"][0].update(
        templateRef="CVT-RESEARCH-MULTI",
        bindings={"project": ref},
        evidence=[ref],
        probes=[{"probeRef": "/templates/1/probes/0", "evidence": [ref]}],
    )
    value["cvQuestions"][1]["probes"][0]["probeRef"] = "/templates/4/probes/0"
    source = PlannerInput(cv_text=SOURCE + ". ".join(topics))
    if first:
        with pytest.raises(PlannerValidationError):
            validate_planner(json.dumps(value), source, instructions=instructions, compact=True)
    else:
        result = validate_planner(
            json.dumps(value), source, instructions=instructions, compact=True
        )
        assert result.cv_questions[0].source_fact_ids == ("research_topic_1",)


@pytest.mark.parametrize(
    ("type_id", "description"),
    [
        ("RF-THIN-SCHOLARSHIP", "No research"),
        ("RF-UNMATCHED", "Did not match last cycle"),
    ],
)
def test_actual_red_flag_negatives_that_establish_the_type_remain_supported(
    type_id: str,
    description: str,
) -> None:
    instructions = load_instruction_sets(
        Path(__file__).resolve().parents[2] / "instruction-sets",
        enabled_specialties=DEVELOPMENT_SPECIALTIES,
    )
    value = wire_data()
    value["cvProfile"]["gapsOrTransitions"][0]["description"] = description
    value["redFlag"].update(typeId=type_id, evidence=["/cvProfile/gapsOrTransitions/0/description"])
    value["cvQuestions"][0]["probes"][0]["probeRef"] = "/templates/0/probes/0"
    value["cvQuestions"][1]["probes"][0]["probeRef"] = "/templates/4/probes/0"
    result = validate_planner(
        json.dumps(value),
        PlannerInput(cv_text=SOURCE + "\n\n" + description),
        instructions=instructions,
        compact=True,
    )
    assert result.red_flag is not None and result.red_flag.type_id == type_id


def test_actual_red_flag_cannot_bind_an_unrelated_supported_fact() -> None:
    instructions = load_instruction_sets(
        Path(__file__).resolve().parents[2] / "instruction-sets",
        enabled_specialties=DEVELOPMENT_SPECIALTIES,
    )
    value = wire_data()
    value["redFlag"]["bindings"] = {"period": "/cvProfile/interests/0"}
    value["redFlag"]["evidence"].append("/cvProfile/interests/0")
    value["cvQuestions"][0]["probes"][0]["probeRef"] = "/templates/0/probes/0"
    value["cvQuestions"][1]["probes"][0]["probeRef"] = "/templates/4/probes/0"
    with pytest.raises(PlannerValidationError):
        validate_planner(
            json.dumps(value), PlannerInput(cv_text=SOURCE), instructions=instructions, compact=True
        )


@pytest.mark.parametrize("statement", [False, True])
def test_actual_patient_story_requires_evidence_in_the_statement(statement: bool) -> None:
    instructions = load_instruction_sets(
        Path(__file__).resolve().parents[2] / "instruction-sets",
        enabled_specialties=DEVELOPMENT_SPECIALTIES,
    )
    value = wire_data()
    phrase = "Supported a patient during a service visit"
    value["cvProfile"]["experiences"][0]["highlights"].append(phrase)
    value["redFlag"] = None
    ref = "/cvProfile/experiences/0/highlights/1"
    value["cvQuestions"][0].update(
        templateRef="CVT-PATIENT-STORY",
        bindings={"patient_ref": ref},
        evidence=[ref],
        probes=[{"probeRef": "/templates/5/probes/0", "evidence": [ref]}],
    )
    value["cvQuestions"][1]["probes"][0]["probeRef"] = "/templates/4/probes/0"
    source = PlannerInput(
        cv_text=SOURCE + " " + phrase, personal_statement_text=phrase if statement else None
    )
    if statement:
        result = validate_planner(
            json.dumps(value), source, instructions=instructions, compact=True
        )
        assert result.cv_questions[0].template_ref == "CVT-PATIENT-STORY"
    else:
        with pytest.raises(PlannerValidationError):
            validate_planner(json.dumps(value), source, instructions=instructions, compact=True)


@pytest.mark.parametrize("usce", ["absent", "unselected", "selected"])
def test_actual_path_template_requires_its_own_us_rotation_evidence(usce: str) -> None:
    instructions = load_instruction_sets(
        Path(__file__).resolve().parents[2] / "instruction-sets",
        enabled_specialties=DEVELOPMENT_SPECIALTIES,
    )
    value = wire_data()
    text = SOURCE
    if usce != "absent":
        value["cvProfile"]["experiences"].append(
            {
                "category": "clinical",
                "title": "United States clinical rotation",
                "organization": "",
                "timeframe": "",
                "highlights": [],
            }
        )
        text += " United States clinical rotation."
    value["redFlag"] = None
    value["cvQuestions"][0].update(
        templateRef="CVT-PATH",
        bindings={},
        evidence=[f"/cvProfile/experiences/{2 if usce == 'selected' else 0}/title"],
        probes=[
            {
                "probeRef": "/defaultProbes/internal-medicine/G/0",
                "evidence": ["/cvProfile/experiences/0/title"],
            }
        ],
    )
    value["cvQuestions"][1]["probes"][0]["probeRef"] = "/templates/4/probes/0"
    source = PlannerInput(cv_text=text)
    if usce == "selected":
        result = validate_planner(
            json.dumps(value), source, instructions=instructions, compact=True
        )
        assert result.cv_questions[0].template_ref == "CVT-PATH"
        facts = ProfileFacts.build(result.cv_profile, UUID(int=0))
        assert [q.id for q in facts.project(("exp_2",), result).cv_questions] == ["cvq_1"]
    else:
        with pytest.raises(PlannerValidationError):
            validate_planner(json.dumps(value), source, instructions=instructions, compact=True)
