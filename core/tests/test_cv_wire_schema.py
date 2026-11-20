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
    assert sum(len(set(v["properties"]) - set(v["required"])) for v in before) == 16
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
        {"text": "Describe Statistics", "evidence": ["/cvProfile/skillsAndLanguages/1"]}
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
    assert output.cv_questions[0].source_fact_ids == ("hook_0", "skill_1")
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
                {"text": "Synthetic service", "evidence": ["/cvProfile/experiences/0/title"]}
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
    value["cvQuestions"][0]["text"] = "Tell me about Jordan Vale Synthetic service"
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
    value["inferredContext"] = [f"/cvProfile/talkingPoints/{i}/text" for i in range(3)]
    for index, question in enumerate(value["cvQuestions"]):
        question["text"] = "Tell me about " + phrases[index]
        question["domains"] = ["TEAM"]
        question["probes"] = [
            {
                "text": "Describe " + phrases[2],
                "evidence": ["/cvProfile/experiences/0/highlights/0"],
            }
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
