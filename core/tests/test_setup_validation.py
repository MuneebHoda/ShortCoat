"""Synthetic grounded planner results and private failure boundaries."""

import json
from copy import deepcopy
from time import monotonic
from typing import Any
from uuid import uuid4

import pytest
from matchwise_core.llm.validation import PlannerValidationError, validate_planner
from matchwise_core.schemas.cv import PROFILE_MAX_BYTES, PlannerInput, PlannerOutput, ProfileFacts

SOURCE = """Synthetic service
MD; Synthetic University; 2022-2026; Service honor
Synthetic community center; 2024-2025; Collaboration
Synthetic teaching; Communication
Education; 2 publications; 1 presentations
Synthetic teaching award; 2025
Spanish; Statistics; Hiking
Synthetic role transition
"""


def candidate() -> dict[str, Any]:
    return {
        "cvProfile": {
            "education": [
                {
                    "id": "edu_1",
                    "degree": "MD",
                    "institution": "Synthetic University",
                    "years": "2022-2026",
                    "honors": ["Service honor"],
                }
            ],
            "experiences": [
                {
                    "id": "exp_1",
                    "category": "service",
                    "title": "Synthetic service",
                    "organization": "Synthetic community center",
                    "timeframe": "2024-2025",
                    "highlights": ["Collaboration"],
                },
                {
                    "id": "exp_2",
                    "category": "teaching",
                    "title": "Synthetic teaching",
                    "highlights": ["Communication"],
                },
            ],
            "research": {"publicationsCount": 2, "presentationsCount": 1, "topics": ["Education"]},
            "awards": [{"id": "award_1", "name": "Synthetic teaching award", "year": "2025"}],
            "skillsAndLanguages": ["Spanish", "Statistics"],
            "interests": ["Hiking"],
            "gapsOrTransitions": [{"id": "gap_1", "description": "Synthetic role transition"}],
            "talkingPoints": [
                {"id": "hook_1", "text": "Synthetic service experience", "why": "Collaboration"},
                {"id": "hook_2", "text": "Synthetic teaching experience", "why": "Communication"},
                {"id": "hook_3", "text": "Research experience", "why": "Education"},
            ],
        },
        "inferredContext": [{"text": "Synthetic service", "sourceFactIds": ["hook_1"]}],
        "cvQuestions": [
            {"text": "Tell me about Synthetic service?", "sourceFactIds": ["hook_1"]},
            {"text": "Describe Synthetic teaching experience?", "sourceFactIds": ["exp_2"]},
        ],
        "redFlag": {"text": "Synthetic role transition", "sourceFactIds": ["gap_1", "exp_1"]},
        "profileDependencies": [
            {"derivedFactId": "hook_1", "sourceFactIds": ["exp_1"]},
            {"derivedFactId": "hook_2", "sourceFactIds": ["exp_2"]},
            {"derivedFactId": "hook_3", "sourceFactIds": ["research_topic_0"]},
        ],
        "excludedIdentifiers": [],
    }


def validate(value: dict[str, Any], source: PlannerInput | None = None) -> PlannerOutput:
    return validate_planner(json.dumps(value), source or PlannerInput(cv_text=SOURCE))


@pytest.mark.parametrize("location", ["cv", "statement", "both"])
def test_complete_existing_output_for_each_optional_document(location: str) -> None:
    source = PlannerInput(
        cv_text=SOURCE if location in {"cv", "both"} else None,
        personal_statement_text=SOURCE if location in {"statement", "both"} else None,
    )
    output = validate(candidate(), source)
    assert isinstance(output, PlannerOutput)
    assert output.cv_profile is not None
    assert len(output.cv_profile.talking_points) == 3 and len(output.cv_questions) == 2
    assert source.cv_text is None or source.cv_text == SOURCE


def test_no_documents_permits_only_the_existing_no_profile_shape() -> None:
    output = validate({"cvProfile": None, "excludedIdentifiers": []}, PlannerInput())
    assert output.cv_profile is None and not output.fragments
    with pytest.raises(PlannerValidationError):
        validate(candidate(), PlannerInput())
    with pytest.raises(PlannerValidationError):
        validate({"cvProfile": None, "excludedIdentifiers": []})


@pytest.mark.parametrize(
    "name",
    [
        "Avery Chen",
        "AVERY CHEN",
        "Dr. A. Chen",
        "Dr. Chen",
        "Avery",
        "Chen",
        "Ａｖｅｒｙ Ｃｈｅｎ",
        "A\u200bvery Chén",
        "Avery.Chen",
        "Avery-Chen",
    ],
)
def test_semantic_name_variants_redacted_without_modifying_source(name: str) -> None:
    value = candidate()
    value["excludedIdentifiers"] = ["Avery Chen"]
    value["cvProfile"]["experiences"][0]["highlights"].append(f"{name} organized synthetic service")
    source_text = SOURCE + "Avery Chen organized synthetic service\n"
    source = PlannerInput(cv_text=source_text)
    output = validate(value, source)
    assert output.cv_profile is not None
    assert (
        output.cv_profile.experiences[0].highlights[-1] == "[redacted] organized synthetic service"
    )
    assert source.cv_text == source_text


@pytest.mark.parametrize(
    "prefix",
    [
        "Avery Chen\n",
        "A\u200bvery Chen\n",
        "Dr. Avery Chen\n",
        "My name is Avery Chen.\n",
        "Name: Avery Chen\n",
    ],
)
def test_independent_header_and_introduction_hints_work_with_empty_inventory(prefix: str) -> None:
    value = candidate()
    value["cvProfile"]["experiences"][0]["highlights"].append(
        "Dr. A. Chen organized synthetic service"
    )
    output = validate(
        value, PlannerInput(cv_text=prefix + SOURCE + "Avery Chen organized synthetic service")
    )
    assert output.cv_profile is not None
    assert output.cv_profile.experiences[0].highlights[-1].startswith("[redacted] organized")


def test_name_inventory_with_credentials_still_recognizes_initial_and_surname() -> None:
    value = candidate()
    value["excludedIdentifiers"] = ["Dr. Avery Chen, MD"]
    value["cvProfile"]["experiences"][0]["highlights"].append("A. Chen organized synthetic service")
    output = validate(
        value, PlannerInput(cv_text=SOURCE + "Avery Chen organized synthetic service")
    )
    assert output.cv_profile is not None
    assert output.cv_profile.experiences[0].highlights[-1].startswith("[redacted] organized")


@pytest.mark.parametrize("inventory", [None, "Avery Chen", [""], [3], {"name": "Avery Chen"}])
def test_inventory_shape_never_weakens_schema(inventory: object) -> None:
    value = candidate()
    value["excludedIdentifiers"] = inventory
    with pytest.raises(PlannerValidationError):
        validate(value)


def test_missing_inventory_and_names_in_ids_are_invalid_not_rewritten() -> None:
    value = candidate()
    del value["excludedIdentifiers"]
    with pytest.raises(PlannerValidationError):
        validate(value)
    value = candidate()
    value["excludedIdentifiers"] = ["Avery Chen"]
    value["cvProfile"]["experiences"][0]["id"] = "Avery_Chen"
    with pytest.raises(PlannerValidationError):
        validate(value)


@pytest.mark.parametrize(
    "leak",
    [
        "private@example.test",
        "+1 202 555 0123",
        "123 Test Street",
        "https://example.test/private",
        "DOB 2000-01-01",
    ],
)
def test_contact_identifiers_are_rejected_even_when_in_source(leak: str) -> None:
    value = candidate()
    value["cvProfile"]["experiences"][0]["highlights"] = [leak]
    with pytest.raises(PlannerValidationError):
        validate(value, PlannerInput(cv_text=SOURCE + leak))


@pytest.mark.parametrize(
    "claim",
    [
        "Won Nobel award",
        "Led 30 clinical trials",
        "Performed surgery",
        "Guaranteed match",
        "Canadian nationality",
    ],
)
def test_unsupported_atomic_claims_fail_closed(claim: str) -> None:
    value = candidate()
    value["cvProfile"]["experiences"][0]["highlights"] = [claim]
    with pytest.raises(PlannerValidationError):
        validate(value)


def test_explicit_count_support_not_an_unrelated_year_digit() -> None:
    value = candidate()
    value["cvProfile"]["research"]["publicationsCount"] = 2025
    with pytest.raises(PlannerValidationError):
        validate(value)
    value["cvProfile"]["research"]["publicationsCount"] = 3
    with pytest.raises(PlannerValidationError):
        validate(value)


@pytest.mark.parametrize("field", ["inferredContext", "cvQuestions", "redFlag", "talkingPoints"])
def test_derived_claims_need_their_declared_evidence(field: str) -> None:
    value = candidate()
    if field == "talkingPoints":
        value["cvProfile"][field][0]["why"] = "Communication"
    elif field == "redFlag":
        value[field]["text"] = "Communication"
    else:
        value[field][0]["text"] = "Communication"
    # Communication really is in the source, but its exp_2 evidence is not linked.
    with pytest.raises(PlannerValidationError):
        validate(value)


def test_references_duplicates_cycles_and_missing_hooks_use_existing_schema_boundary() -> None:
    variants = []
    bad = candidate()
    bad["cvQuestions"][0]["sourceFactIds"] = ["missing"]
    variants.append(bad)
    bad = candidate()
    bad["cvProfile"]["experiences"][1]["id"] = "exp_1"
    variants.append(bad)
    bad = candidate()
    bad["profileDependencies"][0]["sourceFactIds"] = ["hook_2"]
    bad["profileDependencies"][1]["sourceFactIds"] = ["hook_1"]
    variants.append(bad)
    bad = candidate()
    bad["profileDependencies"].pop()
    variants.append(bad)
    for value in variants:
        with pytest.raises(PlannerValidationError):
            validate(value)


@pytest.mark.parametrize(
    "questions", [[], [candidate()["cvQuestions"][0]], candidate()["cvQuestions"] * 2]
)
def test_complete_profile_requires_two_or_three_questions(questions: list[object]) -> None:
    value = candidate()
    value["cvQuestions"] = questions
    with pytest.raises(PlannerValidationError):
        validate(value)


def test_transitive_removals_use_existing_fact_registry_before_and_after_review() -> None:
    value = candidate()
    # hook_2 becomes a nested derivation of hook_1, retaining that fact's evidence.
    value["profileDependencies"][1]["sourceFactIds"] = ["hook_1"]
    value["cvProfile"]["talkingPoints"][1] = {
        "id": "hook_2",
        "text": "Synthetic service experience",
        "why": "Collaboration",
    }
    value["inferredContext"][0]["sourceFactIds"] = ["hook_2"]
    output = validate(value)
    facts = ProfileFacts.build(output.cv_profile, uuid4())
    original = deepcopy(output.model_dump(mode="json", by_alias=True))
    for _ in range(2):
        projection = facts.project(("exp_1", "gap_1"), output)
        assert facts.suppressed_fact_ids(("exp_1",), output) == {"exp_1", "hook_1", "hook_2"}
        assert not projection.inferred_context and projection.red_flag is None
        assert len(projection.cv_questions) == 1
        assert projection.cv_profile is not None
        assert [point.id for point in projection.cv_profile.talking_points] == ["hook_3"]
        assert "Synthetic service" not in projection.model_dump_json()
    assert output.model_dump(mode="json", by_alias=True) == original


@pytest.mark.parametrize(
    "raw",
    [
        "not JSON",
        "[]",
        '{"cvProfile":null,"cvProfile":null}',
        "x" * (PROFILE_MAX_BYTES + 1),
        '["' + "[" * 1000,
    ],
)
def test_malformed_duplicate_and_oversized_payloads_have_fixed_private_errors(raw: str) -> None:
    marker = "SYNTHETIC_PRIVATE_ERROR_MARKER"
    with pytest.raises(PlannerValidationError) as caught:
        validate_planner(raw, PlannerInput(cv_text=marker))
    error = caught.value
    assert str(error) == "setup_planner: invalid_output"
    assert error.__context__ is None and error.__cause__ is None
    trace = error.__traceback__
    while trace:
        if trace.tb_frame.f_globals.get("__name__") == "matchwise_core.llm.validation":
            assert marker not in repr(trace.tb_frame.f_locals)
            assert raw not in repr(trace.tb_frame.f_locals) or not raw
        trace = trace.tb_next


@pytest.mark.parametrize(
    "qualifier",
    [
        "did not",
        "never",
        "observed",
        "shadowed",
        "plans",
        "didn't",
        "didn’t",
        "declined to",
        "was forbidden to",
    ],
)
def test_atomic_extraction_cannot_discard_source_negation_or_role(qualifier: str) -> None:
    value = candidate()
    value["cvProfile"]["experiences"][0]["highlights"].append("performed surgery")
    with pytest.raises(PlannerValidationError):
        validate(
            value, PlannerInput(cv_text=SOURCE + f"The applicant {qualifier} performed surgery")
        )


def test_derived_reordering_cannot_turn_observation_into_clinical_performance() -> None:
    value = candidate()
    value["cvProfile"]["experiences"][0]["highlights"].append(
        "observed clinician performed surgery"
    )
    source = PlannerInput(cv_text=SOURCE + "observed clinician performed surgery")
    value["cvQuestions"][0]["text"] = "I performed surgery"
    with pytest.raises(PlannerValidationError):
        validate(value, source)
    value["cvQuestions"][0]["text"] = "Tell me about performed surgery?"
    with pytest.raises(PlannerValidationError):
        validate(value, source)


def test_atomic_records_cannot_mix_unrelated_organizations() -> None:
    value = candidate()
    value["cvProfile"]["experiences"][0]["organization"] = "Unrelated hospital"
    source = PlannerInput(cv_text=SOURCE + "\n\nUnrelated teaching\nUnrelated hospital")
    with pytest.raises(PlannerValidationError):
        validate(value, source)


def test_maximum_document_inputs_have_practical_bounded_validation_cost() -> None:
    padding = "synthetic padding " * (PROFILE_MAX_BYTES // 18)
    text = SOURCE + padding[: PROFILE_MAX_BYTES - len(SOURCE)]
    source = PlannerInput(cv_text=text, personal_statement_text=text)
    start = monotonic()
    assert (
        validate_planner(json.dumps(candidate()), source, deadline=start + 10).cv_profile
        is not None
    )
    assert monotonic() - start < 10


def test_experience_category_cannot_relabel_a_service_role_as_clinical() -> None:
    value = candidate()
    value["cvProfile"]["experiences"][0]["category"] = "clinical"
    with pytest.raises(PlannerValidationError):
        validate(value)


def test_inventory_cannot_erase_source_negation_or_launder_an_entire_fact() -> None:
    value = candidate()
    value["excludedIdentifiers"] = ["did not"]
    value["cvProfile"]["experiences"][0]["highlights"].append("performed surgery")
    with pytest.raises(PlannerValidationError):
        validate(value, PlannerInput(cv_text=SOURCE + "did not performed surgery"))
    value = candidate()
    value["excludedIdentifiers"] = ["Won Nobel"]
    value["cvProfile"]["experiences"][0]["highlights"].append("Won Nobel")
    with pytest.raises(PlannerValidationError):
        validate(value, PlannerInput(cv_text="Avery Chen\n" + SOURCE))


def test_contact_in_inventory_still_reaches_existing_contact_rejection() -> None:
    value = candidate()
    value["excludedIdentifiers"] = ["private@example.test"]
    value["cvProfile"]["experiences"][0]["highlights"].append("private@example.test")
    with pytest.raises(PlannerValidationError):
        validate(value, PlannerInput(cv_text=SOURCE + "private@example.test"))


@pytest.mark.parametrize(
    "contact",
    [
        "private@\u200bexample.test",
        "ｐｒｉｖａｔｅ＠ｅｘａｍｐｌｅ．ｔｅｓｔ",
        "+１ ２０２ ５５５ ０１２３",
    ],
)
def test_obfuscated_contacts_are_rejected_even_when_copied_exactly(contact: str) -> None:
    value = candidate()
    value["cvProfile"]["experiences"][0]["highlights"].append(contact)
    with pytest.raises(PlannerValidationError):
        validate(value, PlannerInput(cv_text=SOURCE + contact))


def test_expired_deadline_is_safe_and_does_not_leak_to_next_request() -> None:
    marker = "SYNTHETIC_PRIVATE_DEADLINE_MARKER"
    with pytest.raises(TimeoutError) as caught:
        validate_planner(marker, PlannerInput(cv_text=marker), deadline=monotonic() - 1)
    assert str(caught.value) == "setup_planner: deadline"
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert validate(candidate()).cv_profile is not None


def test_deadline_is_checked_during_long_normalization(monkeypatch: pytest.MonkeyPatch) -> None:
    import matchwise_core.llm.validation as module

    calls = 0

    def clock() -> float:
        nonlocal calls
        calls += 1
        return 2.0 if calls >= 20 else 0.0

    text = SOURCE + "synthetic padding " * 20_000
    monkeypatch.setattr(module, "monotonic", clock)
    with pytest.raises(TimeoutError):
        validate_planner(json.dumps(candidate()), PlannerInput(cv_text=text), deadline=1.0)
    assert calls == 20
    assert validate(candidate()).cv_profile is not None


def test_multi_token_name_matches_cannot_skip_an_expired_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import matchwise_core.llm.validation as module

    calls = 0

    def clock() -> float:
        nonlocal calls
        calls += 1
        # Tokenization and the initial redaction step fit; the next step expires.
        return 0.0 if calls <= 2 else 2.0

    monkeypatch.setattr(module, "monotonic", clock)
    token = module._DEADLINE.set(1.0)
    try:
        with pytest.raises(TimeoutError, match="setup_planner: deadline"):
            module._redact("prefix Avery Chen Avery Chen", (("avery", "chen"),))
    finally:
        module._DEADLINE.reset(token)
    assert calls == 3
