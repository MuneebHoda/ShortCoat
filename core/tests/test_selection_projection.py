"""Synthetic allowlist and forgery checks for the private live-plan projection."""

import json
import random
from dataclasses import FrozenInstanceError, asdict, replace
from pathlib import Path
from types import MappingProxyType
from typing import cast

import pytest
from matchwise_core.instructions import (
    DEVELOPMENT_SPECIALTIES,
    CoreInstructions,
    SpecialtyPack,
    load_instruction_sets,
    models,
)
from matchwise_core.selection import (
    SelectionError,
    project_live_plan,
    select_questions,
    select_shortlists,
)

EVALUATOR = "SYNTHETIC_EVALUATOR_ONLY_CANARY"
INTERNAL = "SYNTHETIC_INTERNAL_METADATA_CANARY"
WITH_NOTES = "SYNTHETIC_WITH_NOTES_FIRST"
WITHOUT_NOTES = "SYNTHETIC_WITHOUT_NOTES_FIRST"


class ConstantRandom:
    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value


@pytest.fixture
def projection_pack(synthetic_pack: Path) -> tuple[SpecialtyPack, CoreInstructions]:
    loaded = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    specialty = loaded.specialties["internal-medicine"]
    questions = tuple(
        question.model_copy(
            update={
                "stem": f"SYNTHETIC_STEM_{question.id}",
                "strong": EVALUATOR,
                "weak": EVALUATOR,
                "note": INTERNAL,
                "alt_stems": (INTERNAL,),
                "probes": (f"SYNTHETIC_PROBE_{question.id}",),
            }
        )
        for question in specialty.questions.questions
    )
    extras = tuple(
        models.Question(
            id=item_id,
            domain=cast(models.DomainId, domain),
            type="G",
            pool="extended",
            delivery="scripted",
            stem=f"SYNTHETIC_STEM_{item_id}",
            strong=EVALUATOR,
            weak=EVALUATOR,
            note=INTERNAL,
        )
        for item_id, domain in (("PROF-9", "PROF"), ("TEAM-9", "TEAM"))
    )
    blocked = models.Question(
        id="PROF-99",
        domain="PROF",
        type="G",
        pool="core",
        delivery="scripted",
        stem="SYNTHETIC_BLOCKED_STEM_CANARY",
        strong=EVALUATOR,
        weak=EVALUATOR,
        status="blocked",
    )
    specialty = replace(
        specialty,
        questions=specialty.questions.model_copy(
            update={"questions": (*questions, *extras, blocked)}
        ),
        pack=specialty.pack.model_copy(
            update={
                "default_probes": MappingProxyType(
                    {kind: (f"SYNTHETIC_DEFAULT_{kind}",) for kind in ("G", "B", "S")}
                ),
                "paired_followups": (
                    models.PairedFollowup(
                        domain="PROF", g="SYNTHETIC_OTHER_G", b="SYNTHETIC_FIRST_PROF_PARTNER"
                    ),
                    models.PairedFollowup(
                        domain="PROF", g="SYNTHETIC_STEM_PROF-1", b="SYNTHETIC_EXACT_PROF_PARTNER"
                    ),
                    models.PairedFollowup(
                        domain="TEAM", g="SYNTHETIC_OTHER_TEAM_G", b="SYNTHETIC_FIRST_TEAM_PARTNER"
                    ),
                ),
            }
        ),
        interviewer=INTERNAL,
        evaluator=EVALUATOR,
    )
    why_program = loaded.core.fit_bank.why_program.model_copy(
        update={
            "with_program_notes": (WITH_NOTES, "SYNTHETIC_WITH_NOTES_UNSELECTED"),
            "without_program_notes": (WITHOUT_NOTES, "SYNTHETIC_WITHOUT_NOTES_UNSELECTED"),
            "probes": ("SYNTHETIC_FIT_BANK_PROBE",),
        }
    )
    core = replace(
        loaded.core,
        fit_bank=loaded.core.fit_bank.model_copy(update={"why_program": why_program}),
        optional_items=loaded.core.optional_items.model_copy(
            update={
                "items": tuple(
                    item.model_copy(update={"stem": f"SYNTHETIC_STEM_{item.id}", "note": INTERNAL})
                    for item in loaded.core.optional_items.items
                )
            }
        ),
        interviewer=INTERNAL,
        evaluator=EVALUATOR,
        setup_planner=INTERNAL,
    )
    return specialty, core


def test_projection_is_an_exact_allowlist_with_no_unselected_or_evaluator_content(
    projection_pack: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = projection_pack
    result = select_questions(specialty, core, styles=("traditional",), rng=random.Random(41))
    plan = project_live_plan(result, specialty, core)
    payload = asdict(plan)
    assert set(payload) == {"open", "random_draw", "fit", "fit_if_time", "applicant_questions"}
    scripted_fields = {"id", "block", "delivery", "stem", "probes", "behavioral_followup"}
    natural_fields = {
        "id",
        "block",
        "delivery",
        "intent",
        "suggested_wording",
        "probes",
        "behavioral_followup",
        "domains",
    }
    for group in payload.values():
        for item in group:
            assert set(item) == (
                scripted_fields if item["delivery"] == "scripted" else natural_fields
            )
            if item["delivery"] == "natural":
                assert item["domains"] == ()  # Bank projection adds no inferred domain metadata.
    serialized = json.dumps(payload)
    assert EVALUATOR not in serialized
    assert INTERNAL not in serialized
    assert "SYNTHETIC_PRIVATE_CANARY" not in serialized
    assert "SYNTHETIC_BLOCKED_STEM_CANARY" not in serialized
    selected = {
        item.id
        for group in (
            plan.open,
            plan.random_draw,
            plan.fit,
            plan.fit_if_time,
            plan.applicant_questions,
        )
        for item in group
    }
    unselected = [
        question for question in specialty.questions.questions if question.id not in selected
    ]
    assert unselected
    for question in unselected:
        assert question.stem not in serialized
    for optional in core.optional_items.items:
        if optional.id not in selected:
            assert optional.stem not in serialized
    assert "SYNTHETIC_WITH_NOTES_UNSELECTED" not in serialized
    assert "SYNTHETIC_WITHOUT_NOTES_UNSELECTED" not in serialized


def test_projection_preserves_separate_fixed_groups_and_random_priority(
    projection_pack: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = projection_pack
    result = select_questions(specialty, core, styles=("traditional",), rng=random.Random(3))
    plan = project_live_plan(result, specialty, core)
    assert tuple(item.id for item in plan.open) == ("COMM-1",)
    assert tuple(item.id for item in plan.fit) == ("FIT-1", "FIT-2")
    assert tuple(item.id for item in plan.fit_if_time) == ("FIT-3",)
    assert tuple(item.id for item in plan.applicant_questions) == ("FIT-4",)
    assert tuple(item.id for item in plan.random_draw) == result.random_item_ids
    assert len(plan.random_draw) == 9
    assert tuple(item.id.split("-", 1)[0] for item in plan.random_draw[:5]) == (
        "PROF",
        "TEAM",
        "SELF",
        "REAS",
        "LEAD",
    )
    for item in plan.open:
        assert item.block == "open"
    for item in plan.random_draw:
        assert item.block == "competency"
    for item in (*plan.fit, *plan.fit_if_time):
        assert item.block == "fit"
    for item in plan.applicant_questions:
        assert item.block == "applicant_questions"


@pytest.mark.parametrize("has_program_notes", [False, True])
def test_natural_fit_variant_uses_only_the_chosen_context_wording(
    projection_pack: tuple[SpecialtyPack, CoreInstructions],
    has_program_notes: bool,
) -> None:
    specialty, core = projection_pack
    result = select_questions(specialty, core, styles=("traditional",), rng=random.Random(4))
    plan = project_live_plan(result, specialty, core, has_program_notes=has_program_notes)
    fit = next(item for item in plan.fit if item.id == "FIT-2")
    assert fit.delivery == "natural"
    selected = WITH_NOTES if has_program_notes else WITHOUT_NOTES
    assert fit.intent == selected
    assert fit.suggested_wording == selected
    assert fit.probes == ("SYNTHETIC_PROBE_FIT-2",)
    assert "SYNTHETIC_FIT_BANK_PROBE" not in json.dumps(asdict(plan))
    assert (WITHOUT_NOTES if has_program_notes else WITH_NOTES) not in json.dumps(asdict(plan))


def test_scripted_stems_item_probes_defaults_and_domain_matched_partners(
    projection_pack: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = projection_pack
    questions = tuple(
        question.model_copy(
            update={"type": "B" if question.domain == "SELF" else "S", "probes": ()}
        )
        if question.domain == "SELF" or question.id == "REAS-1"
        else question
        for question in specialty.questions.questions
        if question.domain != "PROF" or question.id in {"PROF-1", "PROF-99"}
    )
    specialty = replace(
        specialty, questions=specialty.questions.model_copy(update={"questions": questions})
    )
    result = select_questions(specialty, core, styles=("traditional",), rng=ConstantRandom(0.75))
    plan = project_live_plan(result, specialty, core)
    by_id = {item.id: item for item in plan.random_draw}
    for item in plan.random_draw:
        assert item.delivery == "scripted"
        assert item.stem == f"SYNTHETIC_STEM_{item.id}"
    assert by_id["SELF-1"].probes == ("SYNTHETIC_DEFAULT_B",)
    assert by_id["REAS-1"].probes == ("SYNTHETIC_DEFAULT_S",)
    assert by_id["LEAD-1"].probes == ("SYNTHETIC_PROBE_LEAD-1",)
    assert by_id["SELF-1"].behavioral_followup is None
    assert by_id["REAS-1"].behavioral_followup is None
    assert by_id["LEAD-1"].behavioral_followup is None
    prof = next(item for item in plan.random_draw if item.id.startswith("PROF-"))
    assert prof.id == "PROF-1"
    assert prof.behavioral_followup == "SYNTHETIC_EXACT_PROF_PARTNER"
    team = next(item for item in plan.random_draw if item.id.startswith("TEAM-"))
    assert team.behavioral_followup == "SYNTHETIC_FIRST_TEAM_PARTNER"


def test_optional_projection_is_scripted_without_regular_type_probes_or_partners(
    projection_pack: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = projection_pack
    result = select_questions(specialty, core, styles=("traditional",), rng=ConstantRandom(0.0))
    assert result.optional_item_id is not None
    plan = project_live_plan(result, specialty, core)
    optional = plan.random_draw[-1]
    assert optional.delivery == "scripted"
    assert optional.id == result.optional_item_id
    assert optional.stem == f"SYNTHETIC_STEM_{optional.id}"
    assert optional.block == "competency"
    assert optional.probes == ()
    assert optional.behavioral_followup is None


def test_live_plan_and_items_are_frozen_and_repr_does_not_reveal_content(
    projection_pack: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = projection_pack
    result = select_questions(specialty, core, styles=("traditional",), rng=random.Random(3))
    plan = project_live_plan(result, specialty, core)
    for value, attribute, replacement in (
        (plan, "open", ()),
        (plan.random_draw[0], "stem", "SYNTHETIC_REPLACEMENT"),
    ):
        with pytest.raises(FrozenInstanceError):
            setattr(value, attribute, replacement)
    for value in (plan, *plan.random_draw, *plan.open, *plan.fit, *plan.fit_if_time):
        assert "SYNTHETIC_" not in repr(value)
        assert "SYNTHETIC_" not in str(value)


@pytest.mark.parametrize(
    "forgery",
    [
        "duplicate",
        "unknown",
        "required_order",
        "blocked",
        "fixed_as_random",
        "short",
        "fixed_order",
        "missing_conditional",
        "unknown_fixed",
        "optional_not_last",
        "optional_marker",
    ],
)
def test_projection_rejects_forged_selection_without_content_errors(
    projection_pack: tuple[SpecialtyPack, CoreInstructions],
    forgery: str,
) -> None:
    specialty, core = projection_pack
    result = select_questions(specialty, core, styles=("traditional",), rng=ConstantRandom(0.0))
    ids = result.random_item_ids
    if forgery == "duplicate":
        forged = replace(result, random_item_ids=(*ids[:-1], ids[0]))
    elif forgery == "unknown":
        forged = replace(result, random_item_ids=(*ids[:-1], INTERNAL))
    elif forgery == "required_order":
        forged = replace(result, random_item_ids=(ids[1], ids[0], *ids[2:]))
    elif forgery == "blocked":
        forged = replace(result, random_item_ids=("PROF-99", *ids[1:]))
    elif forgery == "fixed_as_random":
        forged = replace(result, random_item_ids=(*ids[:5], "FIT-3", *ids[6:]))
    elif forgery == "short":
        forged = replace(result, random_item_ids=ids[:-1])
    elif forgery == "fixed_order":
        forged = replace(result, fixed=replace(result.fixed, fit=("FIT-2", "FIT-1")))
    elif forgery == "missing_conditional":
        forged = replace(result, fixed=replace(result.fixed, fit_if_time=()))
    elif forgery == "unknown_fixed":
        forged = replace(result, fixed=replace(result.fixed, open=(INTERNAL,)))
    elif forgery == "optional_not_last":
        forged = replace(result, random_item_ids=(*ids[:5], ids[-1], *ids[5:-1]))
    else:
        forged = replace(result, optional_item_id=None)
    with pytest.raises(SelectionError) as error:
        project_live_plan(forged, specialty, core)
    assert error.value.code == "invalid_selection"
    assert EVALUATOR not in str(error.value)
    assert INTERNAL not in str(error.value)
    assert error.value.__cause__ is None


def test_v2_shortlist_projection_is_private_frozen_and_an_exact_delivery_allowlist(
    projection_pack: tuple[SpecialtyPack, CoreInstructions],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    specialty, core = projection_pack

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("unexpected_io")

    with monkeypatch.context() as patches:
        patches.setattr("builtins.open", forbidden)
        patches.setattr("socket.create_connection", forbidden)
        result = select_shortlists(
            specialty, core, target_minutes=15, styles=("traditional",), rng=ConstantRandom(0.0)
        )
    payload = asdict(result)
    assert set(payload) == {"domains", "optional"}
    assert all(set(group) == {"domain", "items"} for group in payload["domains"])
    items = [item for group in result.domains for item in group.items]
    assert result.optional is not None
    items.append(result.optional)
    fields = {"id", "block", "stem", "probes", "behavioral_followup", "delivery"}
    assert all(set(asdict(item)) == fields and item.delivery == "scripted" for item in items)
    serialized = json.dumps(payload)
    assert EVALUATOR not in serialized and INTERNAL not in serialized
    assert "SYNTHETIC_BLOCKED_STEM_CANARY" not in serialized
    selected = {item.id for item in items}
    for question in specialty.questions.questions:
        if question.id not in selected:
            assert question.stem not in serialized
    for value, attribute in ((result, "domains"), (result.domains[0], "items"), (items[0], "stem")):
        with pytest.raises(FrozenInstanceError):
            setattr(value, attribute, ())
        assert "SYNTHETIC" not in repr(value)
    assert result.optional.probes == () and result.optional.behavioral_followup is None


def test_v2_reuses_v1_probe_defaults_and_paired_followup_projection(
    projection_pack: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = projection_pack
    questions = tuple(
        q.model_copy(update={"type": "B", "probes": ()}) if q.domain == "SELF" else q
        for q in specialty.questions.questions
    )
    specialty = replace(
        specialty, questions=specialty.questions.model_copy(update={"questions": questions})
    )
    result = select_shortlists(
        specialty, core, target_minutes=15, styles=("traditional",), rng=ConstantRandom(0.0)
    )
    by_id = {item.id: item for group in result.domains for item in group.items}
    assert by_id["PROF-1"].behavioral_followup == "SYNTHETIC_EXACT_PROF_PARTNER"
    assert by_id["TEAM-1"].behavioral_followup == "SYNTHETIC_FIRST_TEAM_PARTNER"
    assert by_id["SELF-1"].probes == ("SYNTHETIC_DEFAULT_B",)
    assert by_id["SELF-1"].behavioral_followup is None
    selection = select_questions(specialty, core, styles=("traditional",), rng=random.Random(4))
    plan = project_live_plan(selection, specialty, core)
    assert len(plan.random_draw) == 9
    for item in plan.random_draw:
        if item.id in by_id:
            assert item == by_id[item.id]
