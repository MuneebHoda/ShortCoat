"""Selection invariants over synthetic banks; never read faculty question content."""

import socket
import traceback
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from random import Random
from typing import Any, Literal, NoReturn, cast

import pytest
from matchwise_core.instructions import (
    DEVELOPMENT_SPECIALTIES,
    CoreInstructions,
    SpecialtyPack,
    load_instruction_sets,
)
from matchwise_core.instructions.models import (
    DomainId,
    OptionalItem,
    Question,
    QuestionType,
)
from matchwise_core.selection import (
    InterviewStyle,
    RandomSource,
    SelectionError,
    SelectionResult,
    ShortlistResult,
    select_questions,
    select_shortlists,
)

REQUIRED = ("PROF", "TEAM", "SELF", "REAS", "LEAD")
FILL_DOMAINS = ("COMM", *REQUIRED)
STYLES: tuple[InterviewStyle, ...] = ("traditional", "behavioral", "situational_ethics")
TYPE_FOR_STYLE = {"traditional": "G", "behavioral": "B", "situational_ethics": "S"}
PRIVATE = "SYNTHETIC_EVALUATOR_ONLY_CANARY"


class Rolls:
    """A visible deterministic draw tape, with a constant tail for simple cases."""

    def __init__(self, *values: float, tail: float = 0.0) -> None:
        self.values = values
        self.tail = tail
        self.calls = 0

    def random(self) -> float:
        value = self.values[self.calls] if self.calls < len(self.values) else self.tail
        self.calls += 1
        return value


def question(
    domain: DomainId,
    number: int,
    kind: QuestionType = "G",
    **updates: Any,
) -> Question:
    data: dict[str, Any] = {
        "id": f"{domain}-{number}",
        "domain": domain,
        "type": kind,
        "pool": "core",
        "delivery": "scripted",
        "stem": f"Synthetic selected wording {domain}-{number}",
        "strong": PRIVATE,
        "weak": PRIVATE,
        "note": PRIVATE,
    }
    data.update(updates)
    return Question.model_validate(data)


def with_questions(specialty: SpecialtyPack, items: Sequence[Question]) -> SpecialtyPack:
    fixed = tuple(q for q in specialty.questions.questions if q.fixed)
    return replace(
        specialty,
        questions=specialty.questions.model_copy(update={"questions": (*fixed, *items)}),
    )


def regular_only(specialty: SpecialtyPack) -> SpecialtyPack:
    draw = specialty.pack.random_draw
    return replace(
        specialty,
        pack=specialty.pack.model_copy(
            update={
                "random_draw": draw.model_copy(
                    update={"optional_slot": draw.optional_slot.model_copy(update={"max_items": 0})}
                )
            }
        ),
    )


def with_weights(specialty: SpecialtyPack, **weights: float) -> SpecialtyPack:
    return replace(
        specialty,
        domains=specialty.domains.model_copy(
            update={
                "domains": tuple(
                    d.model_copy(update={"weight": weights.get(d.id, 0.0)})
                    for d in specialty.domains.domains
                )
            }
        ),
    )


def with_optional(
    core: CoreInstructions,
    items: Sequence[OptionalItem],
    *,
    weights: dict[str, float] | None = None,
) -> CoreInstructions:
    selection = core.optional_items.selection
    if weights is not None:
        selection = selection.model_copy(update={"category_weights": weights})
    return replace(
        core,
        optional_items=core.optional_items.model_copy(
            update={"items": tuple(items), "selection": selection}
        ),
    )


@pytest.fixture
def bank(synthetic_pack: Path) -> tuple[SpecialtyPack, CoreInstructions]:
    bundle = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    specialty = bundle.specialties["internal-medicine"]
    items = [
        question(cast(DomainId, domain), number, ("G", "B", "S")[index % 3])
        for domain in FILL_DOMAINS
        for index, number in enumerate(range(2 if domain == "COMM" else 1, 14))
    ]
    return with_questions(specialty, items), bundle.core


def draw(
    bank: tuple[SpecialtyPack, CoreInstructions],
    *,
    rng: RandomSource | None = None,
    styles: Sequence[InterviewStyle] = STYLES,
    previous: Collection[str] = (),
) -> SelectionResult:
    specialty, core = bank
    return select_questions(
        specialty,
        core,
        styles=styles,
        previous_item_ids=previous,
        rng=rng if rng is not None else Random(19),
    )


def test_seed_and_identical_rng_state_reproduce_the_complete_selection(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    first_rng = Random(917)
    second_rng = Random()
    second_rng.setstate(first_rng.getstate())
    first = draw(bank, rng=first_rng)
    assert first == draw(bank, rng=second_rng)
    assert first_rng.getstate() == second_rng.getstate()
    assert first == draw(bank, rng=Random(917))
    assert len({draw(bank, rng=Random(seed)).random_item_ids for seed in range(12)}) > 1


def test_equivalent_container_order_and_history_sets_do_not_change_the_draw(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    reordered_specialty = replace(
        specialty,
        questions=specialty.questions.model_copy(
            update={"questions": tuple(reversed(specialty.questions.questions))}
        ),
        domains=specialty.domains.model_copy(
            update={"domains": tuple(reversed(specialty.domains.domains))}
        ),
    )
    reordered_core = with_optional(
        core,
        tuple(reversed(core.optional_items.items)),
        weights=dict(reversed(tuple(core.optional_items.selection.category_weights.items()))),
    )
    previous = ("PROF-1", "OPT-RAP-1", "COMM-2")
    assert draw(bank, rng=Random(63), styles=STYLES, previous=previous) == draw(
        (reordered_specialty, reordered_core),
        rng=Random(63),
        styles=tuple(reversed(STYLES)),
        previous=set(previous),
    )


def test_extreme_finite_weights_preserve_a_valid_draw_without_sum_overflow(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    specialty = with_weights(specialty, **dict.fromkeys(FILL_DOMAINS, 1e308))
    core = with_optional(
        core,
        core.optional_items.items,
        weights=dict.fromkeys(core.optional_items.selection.category_weights, 1e308),
    )
    result = draw((specialty, core), rng=Rolls())
    assert len(result.random_item_ids) == len(set(result.random_item_ids)) == 9
    assert result.optional_item_id is not None


@pytest.mark.parametrize("styles", [(s,) for s in STYLES] + [STYLES])
def test_many_seeded_draws_preserve_priority_styles_caps_and_distinctness(
    bank: tuple[SpecialtyPack, CoreInstructions], styles: tuple[InterviewStyle, ...]
) -> None:
    specialty, core = bank
    by_id = {q.id: q for q in specialty.questions.questions}
    permitted_types = {TYPE_FOR_STYLE[s] for s in styles}
    previous = tuple(q.id for q in specialty.questions.questions if not q.fixed)[::7]
    for seed in range(100):
        result = draw(bank, rng=Random(seed), styles=styles, previous=previous)
        ids = result.random_item_ids
        regular = [by_id[item_id] for item_id in ids if item_id in by_id]
        assert len(ids) == len(set(ids)) == 9
        assert tuple(by_id[item_id].domain for item_id in ids[:5]) == REQUIRED
        assert not set(ids) & set(previous)
        assert all(q.type in permitted_types for q in regular)
        assert all(not q.fixed and q.status == "active" for q in regular)
        assert max(Counter(q.domain for q in regular).values()) <= 3
        assert sum(item_id.startswith("OPT-") for item_id in ids) <= 1
        if result.optional_item_id is not None:
            assert ids[-1] == result.optional_item_id
            assert result.optional_item_id in {o.id for o in core.optional_items.items}


def test_required_style_fallback_prefers_fresh_other_style_before_previous_chosen_style(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    previous = tuple(q.id for q in specialty.questions.questions if q.type == "G")
    result = draw((regular_only(specialty), core), styles=("traditional",), previous=previous)
    by_id = {q.id: q for q in specialty.questions.questions}
    assert all(by_id[item_id].type != "G" for item_id in result.random_item_ids)
    assert not set(result.random_item_ids) & set(previous)


def test_required_domain_can_repeat_only_after_its_fresh_pool_is_exhausted(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    previous = tuple(q.id for q in specialty.questions.questions if q.domain == "PROF")
    result = draw((regular_only(specialty), core), previous=previous)
    assert result.random_item_ids[0] in previous
    assert set(result.random_item_ids) & set(previous) == {result.random_item_ids[0]}


def test_weighted_fill_uses_fresh_other_types_before_previous_chosen_types(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    items = [question(cast(DomainId, d), 1) for d in REQUIRED]
    fresh_fill = [question(d, 2, "B") for d in ("COMM", "TEAM", "SELF", "LEAD")]
    previous_question = question("PROF", 2)
    specialty = regular_only(with_questions(specialty, [*items, *fresh_fill, previous_question]))
    result = draw((specialty, core), styles=("traditional",), previous=(previous_question.id,))
    assert set(result.random_item_ids[5:]) == {q.id for q in fresh_fill}
    assert previous_question.id not in result.random_item_ids


def test_weighted_fill_exhaustion_restores_previous_items_without_shortening(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    items = [question(cast(DomainId, d), 1) for d in REQUIRED]
    repeated = [question(d, 2) for d in ("COMM", "TEAM", "SELF", "LEAD")]
    specialty = regular_only(with_questions(specialty, [*items, *repeated]))
    result = draw((specialty, core), previous=tuple(q.id for q in repeated))
    assert len(set(result.random_item_ids)) == 9
    assert set(result.random_item_ids[5:]) == {q.id for q in repeated}


@pytest.mark.parametrize("roll,expected", [(0.599999, "COMM"), (0.6, "PROF"), (0.999999, "LEAD")])
def test_first_fill_domain_obeys_relative_weight_boundaries(
    bank: tuple[SpecialtyPack, CoreInstructions], roll: float, expected: str
) -> None:
    specialty, core = bank
    specialty = regular_only(
        with_weights(specialty, COMM=0.6, PROF=0.08, TEAM=0.08, SELF=0.08, REAS=0.08, LEAD=0.08)
    )
    result = draw((specialty, core), rng=Rolls(*([0.0] * 5), roll))
    assert result.random_item_ids[5].split("-", 1)[0] == expected


def test_weight_change_measurably_changes_fill_distribution(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    heavy = regular_only(
        with_weights(specialty, COMM=0.6, PROF=0.08, TEAM=0.08, SELF=0.08, REAS=0.08, LEAD=0.08)
    )
    light = regular_only(
        with_weights(specialty, COMM=0.05, PROF=0.19, TEAM=0.19, SELF=0.19, REAS=0.19, LEAD=0.19)
    )
    heavy_hits = sum(
        draw((heavy, core), rng=Random(seed)).random_item_ids[5].startswith("COMM-")
        for seed in range(400)
    )
    light_hits = sum(
        draw((light, core), rng=Random(seed)).random_item_ids[5].startswith("COMM-")
        for seed in range(400)
    )
    assert 200 < heavy_hits < 285
    assert 5 < light_hits < 45
    assert heavy_hits > light_hits * 5


def test_fill_removes_a_domain_at_the_three_item_cap(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    result = draw((regular_only(specialty), core), rng=Rolls())
    domains = [item_id.split("-", 1)[0] for item_id in result.random_item_ids]
    assert domains[5:8] == ["COMM"] * 3
    assert domains[8] == "PROF"
    assert Counter(domains)["COMM"] == 3


def test_blocked_fixed_excluded_and_unapproved_pool_items_never_enter_draw(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    forbidden = [
        question("COMM", 50, status="blocked"),
        question("COMM", 52),
        question("COMM", 53, pool="extended"),
    ]
    specialty = with_questions(
        specialty, [q for q in specialty.questions.questions if not q.fixed] + forbidden
    )
    rd = specialty.pack.random_draw
    specialty = replace(
        specialty,
        pack=specialty.pack.model_copy(
            update={
                "random_draw": rd.model_copy(
                    update={
                        "exclude_ids": (*rd.exclude_ids, "COMM-52"),
                        "eligible_pools": ("core",),
                    }
                )
            }
        ),
    )
    for seed in range(50):
        result = draw((specialty, core), rng=Random(seed))
        assert not set(result.random_item_ids) & {q.id for q in forbidden}
        assert not set(result.random_item_ids) & set(rd.exclude_ids)


@pytest.mark.parametrize("mode", ["missing_required", "too_few", "domain_cap", "blocked_only"])
def test_insufficient_eligible_capacity_fails_explicitly(
    bank: tuple[SpecialtyPack, CoreInstructions], mode: str
) -> None:
    specialty, core = bank
    required = [question(cast(DomainId, d), 1) for d in REQUIRED]
    if mode == "missing_required":
        items = [q for q in specialty.questions.questions if not q.fixed and q.domain != "LEAD"]
    elif mode == "too_few":
        items = required + [question("COMM", n) for n in range(2, 5)]
    elif mode == "domain_cap":
        items = required + [question("COMM", n) for n in range(2, 18)]
    else:
        items = required + [question("COMM", n, status="blocked") for n in range(2, 18)]
    specialty = regular_only(with_questions(specialty, items))
    with pytest.raises(SelectionError) as caught:
        draw((specialty, core), previous=tuple(q.id for q in items))
    assert caught.value.code == "insufficient_items"


@pytest.mark.parametrize(
    "probability_roll,included", [(0.0, True), (0.499999, True), (0.5, False), (0.999999, False)]
)
def test_optional_probability_uses_the_approved_strict_half_boundary(
    bank: tuple[SpecialtyPack, CoreInstructions], probability_roll: float, included: bool
) -> None:
    result = draw(bank, rng=Rolls(*([0.0] * 5), probability_roll))
    assert (result.optional_item_id is not None) is included
    assert len(set(result.random_item_ids)) == 9
    if included:
        assert result.random_item_ids[-1] == result.optional_item_id


def test_optional_disabled_at_either_limit_does_not_reserve_a_slot_or_roll(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    core_disabled = replace(
        core,
        optional_items=core.optional_items.model_copy(
            update={
                "selection": core.optional_items.selection.model_copy(
                    update={"max_per_interview": 0}
                )
            }
        ),
    )
    for pair in ((regular_only(specialty), core), (specialty, core_disabled)):
        tape = Rolls()
        result = draw(pair, rng=tape)
        assert result.optional_item_id is None
        assert len(result.random_item_ids) == 9
        assert tape.calls == 13


def test_empty_optional_categories_are_filtered_before_weighted_selection(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    eligible = next(o for o in core.optional_items.items if o.category == "hidden_information")
    items = [
        o if o.id == eligible.id else o.model_copy(update={"status": "blocked"})
        for o in core.optional_items.items
    ]
    core = with_optional(
        core,
        items,
        weights={
            "rapport": 0.97,
            "hidden_information": 0.01,
            "perspective": 0.01,
            "healthcare_system": 0.01,
        },
    )
    result = draw((specialty, core), rng=Rolls())
    assert result.optional_item_id == eligible.id


@pytest.mark.parametrize(
    "category_roll,expected", [(0.59, "rapport"), (0.61, "hidden_information")]
)
def test_optional_category_weights_are_renormalized_over_nonempty_categories(
    bank: tuple[SpecialtyPack, CoreInstructions], category_roll: float, expected: str
) -> None:
    specialty, core = bank
    items = tuple(
        o for o in core.optional_items.items if o.category in {"rapport", "hidden_information"}
    )
    core = with_optional(
        core,
        items,
        weights={
            "rapport": 0.3,
            "hidden_information": 0.2,
            "perspective": 0.25,
            "healthcare_system": 0.25,
        },
    )
    result = draw((specialty, core), rng=Rolls(*([0.0] * 12), category_roll))
    optional = {o.id: o for o in core.optional_items.items}
    assert result.optional_item_id is not None
    assert optional[result.optional_item_id].category == expected


def test_optional_prefers_fresh_items_in_other_categories_before_repeats(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    previous = tuple(o.id for o in core.optional_items.items if o.category != "healthcare_system")
    result = draw((specialty, core), rng=Rolls(), previous=previous)
    assert result.optional_item_id == next(
        o.id for o in core.optional_items.items if o.category == "healthcare_system"
    )


def test_all_previous_optional_items_use_bounded_repeat_fallback(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    previous = tuple(o.id for o in core.optional_items.items)
    result = draw((specialty, core), rng=Rolls(), previous=previous)
    assert result.optional_item_id in previous
    assert len(set(result.random_item_ids)) == 9


@pytest.mark.parametrize("zero_weight", [False, True])
def test_no_usable_optional_item_restores_the_ninth_regular_slot(
    bank: tuple[SpecialtyPack, CoreInstructions], zero_weight: bool
) -> None:
    specialty, core = bank
    items = tuple(o.model_copy(update={"status": "blocked"}) for o in core.optional_items.items)
    weights = None
    if zero_weight:
        items = (core.optional_items.items[0], *items[1:])
        weights = {
            "rapport": 0.0,
            "hidden_information": 0.5,
            "perspective": 0.25,
            "healthcare_system": 0.25,
        }
    core = with_optional(core, items, weights=weights)
    result = draw((specialty, core), rng=Rolls())
    assert result.optional_item_id is None
    assert len(set(result.random_item_ids)) == 9
    assert not any(item_id.startswith("OPT-") for item_id in result.random_item_ids)


def test_optional_slot_can_supply_the_ninth_item_but_is_not_forced_after_failed_roll(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    items = [question(cast(DomainId, d), 1) for d in REQUIRED] + [
        question("COMM", n) for n in range(2, 5)
    ]
    specialty = with_questions(specialty, items)
    assert len(draw((specialty, core), rng=Rolls()).random_item_ids) == 9
    with pytest.raises(SelectionError) as caught:
        draw((specialty, core), rng=Rolls(*([0.0] * 5), 0.5))
    assert caught.value.code == "insufficient_items"


def test_fixed_contract_is_separate_and_repeats_without_entering_random_draw(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    first = draw(bank, rng=Random(1))
    second = draw(bank, rng=Random(2), previous=first.random_item_ids)
    assert first.fixed == second.fixed
    assert first.fixed.open == ("COMM-1",)
    assert first.fixed.fit == ("FIT-1", "FIT-2")
    assert first.fixed.fit_if_time == ("FIT-3",)
    assert first.fixed.applicant_questions == ("FIT-4",)
    fixed = (
        *first.fixed.open,
        *first.fixed.fit,
        *first.fixed.fit_if_time,
        *first.fixed.applicant_questions,
    )
    assert not set(fixed) & set(first.random_item_ids)
    assert not set(fixed) & set(second.random_item_ids)


@pytest.mark.parametrize(
    "styles", [(), ("traditional", "traditional"), ("unknown",), (PRIVATE,), "traditional", (1,)]
)
def test_invalid_styles_are_rejected_without_echoing_inputs_or_consuming_rng(
    bank: tuple[SpecialtyPack, CoreInstructions], styles: object
) -> None:
    specialty, core = bank
    rng = Rolls()
    with pytest.raises(SelectionError) as caught:
        select_questions(specialty, core, styles=cast(Sequence[InterviewStyle], styles), rng=rng)
    assert caught.value.code == "invalid_styles"
    assert PRIVATE not in str(caught.value)
    assert rng.calls == 0


@pytest.mark.parametrize("previous", ["PROF-1", (1,), (PRIVATE,), ("../../bank",), (None,)])
def test_invalid_previous_ids_are_content_safe(
    bank: tuple[SpecialtyPack, CoreInstructions], previous: object
) -> None:
    with pytest.raises(SelectionError) as caught:
        draw(bank, previous=cast(Collection[str], previous))
    assert caught.value.code == "invalid_previous_item_ids"
    assert PRIVATE not in str(caught.value)


def test_historical_unknown_ids_and_duplicate_history_do_not_change_selection(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    expected = draw(bank, rng=Random(51), previous=("PROF-9999", "OPT-RAP-9999"))
    assert (
        draw(bank, rng=Random(51), previous=("PROF-9999", "PROF-9999", "OPT-RAP-9999")) == expected
    )
    assert draw(bank, rng=Random(51)) == expected


@pytest.mark.parametrize(
    "value",
    [
        -0.1,
        1.0,
        float("nan"),
        float("inf"),
        True,
        PRIVATE,
        None,
        pytest.param(10**1000, id="huge-integer"),
    ],
)
def test_invalid_rng_output_fails_safely(
    bank: tuple[SpecialtyPack, CoreInstructions], value: object
) -> None:
    class InvalidRng:
        def random(self) -> float:
            return cast(float, value)

    with pytest.raises(SelectionError) as caught:
        draw(bank, rng=InvalidRng())
    assert caught.value.code == "invalid_rng"
    assert PRIVATE not in str(caught.value)


def test_rng_exception_is_replaced_by_safe_error_without_raw_traceback(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    class FailingRng:
        def random(self) -> float:
            raise RuntimeError(PRIVATE)

    with pytest.raises(SelectionError) as caught:
        draw(bank, rng=FailingRng())
    assert caught.value.code == "invalid_rng"
    assert PRIVATE not in "".join(traceback.format_exception(caught.value))


@pytest.mark.parametrize(
    "invalid", ["draw_count", "required_order", "domain_cap", "duplicate_id", "missing_fixed"]
)
def test_inconsistent_pack_input_fails_before_rng_is_used(
    bank: tuple[SpecialtyPack, CoreInstructions], invalid: str
) -> None:
    specialty, core = bank
    rd = specialty.pack.random_draw
    if invalid == "duplicate_id":
        specialty = replace(
            specialty,
            questions=specialty.questions.model_copy(
                update={
                    "questions": (*specialty.questions.questions, specialty.questions.questions[-1])
                }
            ),
        )
    elif invalid == "missing_fixed":
        specialty = replace(
            specialty,
            questions=specialty.questions.model_copy(
                update={
                    "questions": tuple(q for q in specialty.questions.questions if q.id != "FIT-2")
                }
            ),
        )
    else:
        updates: dict[str, Any]
        if invalid == "draw_count":
            updates = {"count": 8}
        elif invalid == "required_order":
            updates = {"required_domains": tuple(reversed(REQUIRED))}
        else:
            updates = {"fill": rd.fill.model_copy(update={"max_per_domain": 4})}
        specialty = replace(
            specialty,
            pack=specialty.pack.model_copy(update={"random_draw": rd.model_copy(update=updates)}),
        )
    rng = Rolls()
    with pytest.raises(SelectionError) as caught:
        draw((specialty, core), rng=rng)
    assert caught.value.code == "invalid_pack"
    assert rng.calls == 0


def test_selection_is_immutable_and_has_no_external_side_effects(
    bank: tuple[SpecialtyPack, CoreInstructions], monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object, **kwargs: object) -> NoReturn:
        raise AssertionError("Selection attempted an external side effect")

    with monkeypatch.context() as patches:
        patches.setattr("builtins.open", forbidden)
        patches.setattr(Path, "write_text", forbidden)
        patches.setattr(Path, "write_bytes", forbidden)
        patches.setattr(socket, "create_connection", forbidden)
        selected = draw(bank)
    for value, field in ((selected, "random_item_ids"), (selected.fixed, "open")):
        with pytest.raises(FrozenInstanceError):
            setattr(value, field, ())
    assert PRIVATE not in repr(selected)


def shortlist(
    bank: tuple[SpecialtyPack, CoreInstructions],
    *,
    minutes: Literal[15, 30] = 30,
    rng: RandomSource | None = None,
    styles: Sequence[InterviewStyle] = STYLES,
    previous: Collection[str] = (),
    asked: Collection[str] = (),
) -> ShortlistResult:
    return select_shortlists(
        *bank,
        target_minutes=minutes,
        styles=styles,
        previous_item_ids=previous,
        asked_item_ids=asked,
        rng=rng if rng is not None else Random(19),
    )


@pytest.mark.parametrize(("minutes", "domains"), [(15, REQUIRED[:3]), (30, REQUIRED)])
def test_v2_shortlists_have_exact_duration_domains_and_no_optional_coverage(
    bank: tuple[SpecialtyPack, CoreInstructions],
    minutes: Literal[15, 30],
    domains: tuple[str, ...],
) -> None:
    for seed in range(20):
        result = shortlist(bank, minutes=minutes, rng=Random(seed), styles=("behavioral",))
        assert tuple(group.domain for group in result.domains) == domains
        assert all(len(group.items) == 3 for group in result.domains)
        ids = [item.id for group in result.domains for item in group.items]
        assert len(ids) == len(set(ids)) == 3 * len(domains)
        by_id = {q.id: q for q in bank[0].questions.questions}
        assert all(by_id[i].type == "B" for i in ids)
        assert all(by_id[i].domain in domains and not by_id[i].fixed for i in ids)
        if result.optional:
            assert result.optional.id not in ids and result.optional.id.startswith("OPT-")


def test_v2_reordered_containers_and_identical_rng_state_are_deterministic(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    rearranged = with_questions(
        specialty, tuple(reversed([q for q in specialty.questions.questions if not q.fixed]))
    )
    core_reordered = with_optional(
        core,
        tuple(reversed(core.optional_items.items)),
        weights=dict(reversed(tuple(core.optional_items.selection.category_weights.items()))),
    )
    first, second = Random(41), Random()
    second.setstate(first.getstate())
    history, asked = ("PROF-1", "TEAM-2", "OPT-RAP-1"), ("SELF-3",)
    expected = shortlist(bank, rng=first, previous=history, asked=asked)
    assert expected == shortlist(
        (rearranged, core_reordered),
        rng=second,
        styles=tuple(reversed(STYLES)),
        previous=set(history),
        asked=set(asked),
    )
    assert first.getstate() == second.getstate()


@pytest.mark.parametrize(
    ("fresh_count", "expected_count", "repeated_count"),
    [(0, 2, 2), (1, 2, 1), (2, 2, 0), (3, 3, 0)],
)
def test_v2_prior_repeats_only_fill_the_two_item_minimum(
    bank: tuple[SpecialtyPack, CoreInstructions],
    fresh_count: int,
    expected_count: int,
    repeated_count: int,
) -> None:
    specialty, core = bank
    previous = tuple(f"PROF-{n}" for n in range(1, 14 - fresh_count))
    result = shortlist((regular_only(specialty), core), previous=previous, rng=Rolls())
    prof = result.domains[0]
    assert len(prof.items) == expected_count
    assert sum(item.id in previous for item in prof.items) == repeated_count
    if fresh_count == 2:
        assert {item.id for item in prof.items} == {"PROF-12", "PROF-13"}


def test_v2_fresh_other_style_precedes_a_previous_preferred_style(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    previous = tuple(q.id for q in specialty.questions.questions if q.type == "G")
    result = shortlist((regular_only(specialty), core), previous=previous, styles=("traditional",))
    assert all(item.id not in previous for group in result.domains for item in group.items)


def test_v2_current_items_never_return_even_when_every_item_was_in_the_prior_interview(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    previous = tuple(q.id for q in specialty.questions.questions)
    asked = tuple(f"PROF-{n}" for n in range(1, 12))
    result = shortlist((regular_only(specialty), core), previous=previous, asked=asked)
    assert {item.id for item in result.domains[0].items} == {"PROF-12", "PROF-13"}
    rng = Rolls()
    with pytest.raises(SelectionError, match="insufficient_items"):
        shortlist(bank, rng=rng, previous=previous, asked=(*asked, "PROF-12"))
    assert rng.calls == 0  # Exhaustion is checked before consuming caller-owned randomness.


def test_v2_blocked_excluded_and_wrong_pool_items_cannot_fill_a_shortage(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    items = [q for q in specialty.questions.questions if not q.fixed and q.domain != "PROF"]
    items += [
        question("PROF", 1),
        question("PROF", 2, status="blocked"),
        question("PROF", 3, pool="extended"),
        question("PROF", 4),
    ]
    specialty = with_questions(specialty, items)
    draw_config = specialty.pack.random_draw
    specialty = replace(
        specialty,
        pack=specialty.pack.model_copy(
            update={
                "random_draw": draw_config.model_copy(
                    update={
                        "eligible_pools": ("core",),
                        "exclude_ids": (*draw_config.exclude_ids, "PROF-4"),
                    }
                )
            }
        ),
    )
    with pytest.raises(SelectionError, match="insufficient_items"):
        shortlist((specialty, core))


@pytest.mark.parametrize(
    ("roll", "included"), [(0.0, True), (0.499999, True), (0.5, False), (0.999999, False)]
)
def test_v2_optional_probability_preserves_the_strict_half_boundary(
    bank: tuple[SpecialtyPack, CoreInstructions],
    roll: float,
    included: bool,
) -> None:
    result = shortlist(bank, rng=Rolls(*([0.0] * 15), roll))
    assert (result.optional is not None) is included


@pytest.mark.parametrize("asked", [("OPT-RAP-1",), ("OPT-HID-1",), ("OPT-UNKNOWN-99",)])
def test_v2_any_current_optional_consumes_the_single_optional_slot(
    bank: tuple[SpecialtyPack, CoreInstructions],
    asked: tuple[str, ...],
) -> None:
    rng = Rolls()
    result = shortlist(bank, rng=rng, asked=asked)
    assert result.optional is None and rng.calls == 15


def test_v2_optional_caps_freshness_weights_and_empty_pools(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    core_disabled = replace(
        core,
        optional_items=core.optional_items.model_copy(
            update={
                "selection": core.optional_items.selection.model_copy(
                    update={"max_per_interview": 0}
                )
            }
        ),
    )
    for pair in ((regular_only(specialty), core), (specialty, core_disabled)):
        rng = Rolls()
        assert shortlist(pair, rng=rng).optional is None and rng.calls == 15
    items = tuple(
        o for o in core.optional_items.items if o.category in {"rapport", "hidden_information"}
    )
    weighted = with_optional(
        core,
        items,
        weights={
            "rapport": 0.3,
            "hidden_information": 0.2,
            "perspective": 0.25,
            "healthcare_system": 0.25,
        },
    )
    by_id = {o.id: o for o in items}
    for roll, expected in ((0.59, "rapport"), (0.61, "hidden_information")):
        chosen = shortlist((specialty, weighted), rng=Rolls(*([0.0] * 16), roll)).optional
        assert chosen and by_id[chosen.id].category == expected
    repeated = tuple(o.id for o in items if o.category == "rapport")
    chosen = shortlist((specialty, weighted), rng=Rolls(), previous=repeated).optional
    assert chosen and chosen.id not in repeated
    all_previous = tuple(by_id)
    chosen = shortlist((specialty, weighted), rng=Rolls(), previous=all_previous).optional
    assert chosen and chosen.id in all_previous
    blocked = with_optional(core, tuple(o.model_copy(update={"status": "blocked"}) for o in items))
    assert shortlist((specialty, blocked), rng=Rolls()).optional is None


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("minutes", 15.0, "invalid_duration"),
        ("minutes", True, "invalid_duration"),
        ("minutes", 20, "invalid_duration"),
        ("styles", (), "invalid_styles"),
        ("styles", ("traditional", "traditional"), "invalid_styles"),
        ("styles", (PRIVATE,), "invalid_styles"),
        ("previous", (PRIVATE,), "invalid_previous_item_ids"),
        ("asked", "PROF-1", "invalid_asked_item_ids"),
        ("asked", (None,), "invalid_asked_item_ids"),
        ("asked", (PRIVATE,), "invalid_asked_item_ids"),
    ],
)
def test_v2_invalid_inputs_fail_safely_before_rng(
    bank: tuple[SpecialtyPack, CoreInstructions],
    field: str,
    value: Any,
    error: str,
) -> None:
    rng = Rolls()
    with pytest.raises(SelectionError) as caught:
        shortlist(bank, rng=rng, **{field: value})
    assert caught.value.code == error and rng.calls == 0
    assert PRIVATE not in "".join(traceback.format_exception(caught.value))


def test_v2_preserves_source_checks_and_sanitizes_rng_errors(
    bank: tuple[SpecialtyPack, CoreInstructions],
) -> None:
    specialty, core = bank
    invalid = replace(
        specialty,
        pack=specialty.pack.model_copy(
            update={"random_draw": specialty.pack.random_draw.model_copy(update={"count": 8})}
        ),
    )
    rng = Rolls()
    with pytest.raises(SelectionError, match="invalid_pack"):
        shortlist((invalid, core), rng=rng)
    assert rng.calls == 0

    class BrokenRandom:
        def random(self) -> float:
            raise RuntimeError(PRIVATE)

    with pytest.raises(SelectionError) as caught:
        shortlist(bank, rng=BrokenRandom())
    assert caught.value.code == "invalid_rng"
    assert PRIVATE not in "".join(traceback.format_exception(caught.value))
    with pytest.raises(SelectionError, match="invalid_rng"):
        shortlist(bank, rng=Rolls(float("nan")))
