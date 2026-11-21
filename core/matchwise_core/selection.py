"""Deterministic, server-only bank draws and an explicit live-delivery allowlist.

Consumes immutable loader objects; performs no I/O or history persistence.
Prompt Architecture §3/appendix and the approved issue #2 decisions control.
"""

from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from math import fsum, isfinite
from re import fullmatch
from typing import Literal, Protocol

from .instructions import CoreInstructions, SpecialtyPack
from .instructions.models import DomainId, OptionalCategory, OptionalItem, Question, QuestionType

InterviewStyle = Literal["traditional", "behavioral", "situational_ethics"]
Block = Literal["open", "competency", "application", "fit", "applicant_questions"]
ErrorCode = Literal[
    "invalid_styles",
    "invalid_previous_item_ids",
    "invalid_asked_item_ids",
    "invalid_duration",
    "invalid_pack",
    "invalid_rng",
    "invalid_selection",
    "insufficient_items",
]
_REQUIRED: tuple[DomainId, ...] = ("PROF", "TEAM", "SELF", "REAS", "LEAD")
_FILL: tuple[DomainId, ...] = ("COMM", *_REQUIRED)
_CATEGORIES: tuple[OptionalCategory, ...] = (
    "rapport",
    "hidden_information",
    "perspective",
    "healthcare_system",
)
_STYLES: dict[InterviewStyle, QuestionType] = {
    "traditional": "G",
    "behavioral": "B",
    "situational_ethics": "S",
}


class RandomSource(Protocol):
    def random(self) -> float:
        """Return a value in [0, 1), as random.Random does."""
        ...


class SelectionError(ValueError):
    """Fixed diagnostics: never interpolate inputs or chain private errors."""

    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(f"question_selection: {code}")


@dataclass(frozen=True, slots=True, repr=False)
class FixedSelection:
    open: tuple[str, ...]
    fit: tuple[str, ...]
    fit_if_time: tuple[str, ...]
    applicant_questions: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class SelectionResult:
    fixed: FixedSelection
    random_item_ids: tuple[str, ...]
    optional_item_id: str | None


@dataclass(frozen=True, slots=True, repr=False)
class ScriptedItem:
    id: str
    block: Block
    stem: str
    probes: tuple[str, ...]
    behavioral_followup: str | None
    delivery: Literal["scripted"] = "scripted"


@dataclass(frozen=True, slots=True, repr=False)
class NaturalItem:
    id: str
    block: Block
    intent: str
    suggested_wording: str
    probes: tuple[str, ...]
    behavioral_followup: str | None
    delivery: Literal["natural"] = "natural"
    domains: tuple[DomainId, ...] = ()


LiveItem = ScriptedItem | NaturalItem


@dataclass(frozen=True, slots=True, repr=False)
class LivePlan:
    """Private in-memory delivery data, never a public/browser API response."""

    open: tuple[LiveItem, ...]
    random_draw: tuple[LiveItem, ...]
    fit: tuple[LiveItem, ...]
    fit_if_time: tuple[LiveItem, ...]
    applicant_questions: tuple[LiveItem, ...]


@dataclass(frozen=True, slots=True, repr=False)
class DomainShortlist:
    domain: DomainId
    items: tuple[ScriptedItem, ...]


@dataclass(frozen=True, slots=True, repr=False)
class ShortlistResult:
    """Server-private alternatives; offering an item does not mark it asked."""

    domains: tuple[DomainShortlist, ...]
    optional: ScriptedItem | None


def _roll(rng: RandomSource) -> float:
    try:
        value = rng.random()
    except Exception:
        raise SelectionError("invalid_rng") from None
    if type(value) not in (int, float) or not 0 <= value < 1:
        raise SelectionError("invalid_rng")
    return value


def _choose[T](items: Sequence[T], rng: RandomSource) -> T:
    return items[int(_roll(rng) * len(items))]


def _weighted[T](items: Sequence[T], weights: Sequence[float], rng: RandomSource) -> T:
    # Ratios preserve weights without overflowing their finite sum.
    scale = max(weights)
    ratios = tuple(w / scale for w in weights)
    target = _roll(rng) * fsum(ratios)
    for index, item in enumerate(items):
        if target < fsum(ratios[: index + 1]):
            return item
    return items[-1]  # Floating-point rounding at the upper boundary.


def _fixed(specialty: SpecialtyPack) -> FixedSelection:
    fixed = specialty.pack.fixed_items
    return FixedSelection(fixed.open, fixed.fit, fixed.fit_if_time, fixed.applicant_questions)


def _bank(specialty: SpecialtyPack, core: CoreInstructions) -> tuple[Question, ...]:
    """Check selection-relevant consistency, without reloading or copying content."""
    if not isinstance(specialty, SpecialtyPack) or not isinstance(core, CoreInstructions):
        raise SelectionError("invalid_pack")
    draw = specialty.pack.random_draw
    questions = specialty.questions.questions
    by_id = {q.id: q for q in questions}
    fixed = _fixed(specialty)
    fixed_ids = (*fixed.open, *fixed.fit, *fixed.fit_if_time, *fixed.applicant_questions)
    weights = {d.id: d.weight for d in specialty.domains.domains}
    optional = core.optional_items
    if (
        draw.count != 9
        or draw.required_domains != _REQUIRED
        or not 1 <= draw.fill.max_per_domain <= 3
        or draw.avoid_repeats.lookback_interviews != 1
        or optional.selection.probability_included != 0.5
        or len(by_id) != len(questions)
        or len({o.id for o in optional.items}) != len(optional.items)
        or len(weights) != len(specialty.domains.domains)
        or not set(_FILL) <= weights.keys()
        or any(not isfinite(w) or w < 0 for w in weights.values())
        or not any(weights[d] > 0 for d in _FILL)
        or len(set(fixed_ids)) != len(fixed_ids)
        or set(fixed_ids) != {q.id for q in questions if q.fixed}
        or not set(fixed_ids) <= set(draw.exclude_ids) <= by_id.keys()
        or any(by_id[i].status != "active" for i in fixed_ids)
        or any(q.delivery != ("natural" if q.fixed else "scripted") for q in questions)
        or any(q.id.split("-", 1)[0] != q.domain for q in questions)
    ):
        raise SelectionError("invalid_pack")
    return tuple(
        sorted(
            (
                q
                for q in questions
                if not q.fixed
                and q.status == "active"
                and q.id not in draw.exclude_ids
                and q.pool in draw.eligible_pools
                and q.domain in _FILL
            ),
            key=lambda q: q.id,
        )
    )


def select_questions(
    specialty: SpecialtyPack,
    core: CoreInstructions,
    *,
    styles: Sequence[InterviewStyle],
    previous_item_ids: Collection[str] = (),
    rng: RandomSource,
) -> SelectionResult:
    """Draw nine unique IDs or fail, keeping fixed items outside the draw.

    Required domains use fresh chosen styles, fresh any style, then repeats.
    Fill applies those tiers globally before weighted domain/item selection.
    Canonical domain/category/ID order makes container iteration irrelevant.
    """
    bank = _bank(specialty, core)
    if (
        isinstance(styles, (str, bytes))
        or not isinstance(styles, Sequence)
        or not styles
        or any(not isinstance(s, str) or s not in _STYLES for s in styles)
        or len(set(styles)) != len(styles)
    ):
        raise SelectionError("invalid_styles")
    if (
        isinstance(previous_item_ids, (str, bytes))
        or not isinstance(previous_item_ids, Collection)
        or any(
            not isinstance(i, str) or not fullmatch(r"(?:[A-Z]+|OPT-[A-Z]+)-[1-9][0-9]*", i)
            for i in previous_item_ids
        )
    ):
        raise SelectionError("invalid_previous_item_ids")
    types = {_STYLES[s] for s in styles}
    previous = set(previous_item_ids)
    used: set[str] = set()
    chosen: list[Question] = []

    def pool(domain: DomainId, tier: int) -> tuple[Question, ...]:
        return tuple(
            q
            for q in bank
            if q.domain == domain
            and q.id not in used
            and (tier == 2 or q.id not in previous)
            and (tier != 0 or q.type in types)
        )

    for domain in _REQUIRED:
        candidates = next((p for tier in range(3) if (p := pool(domain, tier))), ())
        if not candidates:
            raise SelectionError("insufficient_items")
        question = _choose(candidates, rng)
        chosen.append(question)
        used.add(question.id)

    optional = core.optional_items
    optional_pool: tuple[OptionalItem, ...] = ()
    if specialty.pack.random_draw.optional_slot.max_items and optional.selection.max_per_interview:
        if _roll(rng) < optional.selection.probability_included:
            active = tuple(
                sorted(
                    (
                        o
                        for o in optional.items
                        if o.status == "active"
                        and o.id not in used
                        and optional.selection.category_weights[o.category] > 0
                    ),
                    key=lambda o: o.id,
                )
            )
            optional_pool = tuple(o for o in active if o.id not in previous) or active

    counts = Counter(q.domain for q in chosen)
    weights = {d.id: d.weight for d in specialty.domains.domains}
    while len(chosen) < 9 - bool(optional_pool):
        available: list[DomainId] = []
        for tier in range(3):
            available = [
                d
                for d in _FILL
                if weights[d] > 0
                and counts[d] < specialty.pack.random_draw.fill.max_per_domain
                and pool(d, tier)
            ]
            if available:
                break
        if not available:
            raise SelectionError("insufficient_items")
        domain = _weighted(available, [weights[d] for d in available], rng)
        question = _choose(pool(domain, tier), rng)
        chosen.append(question)
        used.add(question.id)
        counts[domain] += 1

    ids = tuple(q.id for q in chosen)
    optional_id: str | None = None
    if optional_pool:
        categories = [c for c in _CATEGORIES if any(o.category == c for o in optional_pool)]
        category = _weighted(
            categories, [optional.selection.category_weights[c] for c in categories], rng
        )
        optional_id = _choose(tuple(o for o in optional_pool if o.category == category), rng).id
        ids += (optional_id,)
    if len(ids) != 9 or len(set(ids)) != 9:
        raise SelectionError("insufficient_items")
    return SelectionResult(_fixed(specialty), ids, optional_id)


def _delivery_fields(
    question: Question, specialty: SpecialtyPack
) -> tuple[tuple[str, ...], str | None]:
    probes = question.probes or specialty.pack.default_probes[question.type]
    followup = None
    if question.type == "G":
        pairs = [p for p in specialty.pack.paired_followups if p.domain == question.domain]
        pair = next((p for p in pairs if p.g == question.stem), pairs[0] if pairs else None)
        followup = pair.b if pair else None
    return probes, followup


def select_shortlists(
    specialty: SpecialtyPack,
    core: CoreInstructions,
    *,
    target_minutes: Literal[15, 30],
    styles: Sequence[InterviewStyle],
    previous_item_ids: Collection[str] = (),
    asked_item_ids: Collection[str] = (),
    rng: RandomSource,
) -> ShortlistResult:
    """Offer 2–3 private candidates per approved v2 domain, without changing v1.

    Prefer fresh selected styles, then fresh other styles. Restore prior-interview
    repeats only to reach two; current-session repeats are never restored. Domain
    order is fixed by duration. State remains responsible for when options may be used.
    """
    bank = _bank(specialty, core)
    if type(target_minutes) is not int or target_minutes not in (15, 30):
        raise SelectionError("invalid_duration")
    if (
        isinstance(styles, (str, bytes))
        or not isinstance(styles, Sequence)
        or not styles
        or any(not isinstance(s, str) or s not in _STYLES for s in styles)
        or len(set(styles)) != len(styles)
    ):
        raise SelectionError("invalid_styles")
    histories: tuple[tuple[Collection[str], ErrorCode], ...] = (
        (previous_item_ids, "invalid_previous_item_ids"),
        (asked_item_ids, "invalid_asked_item_ids"),
    )
    for values, code in histories:
        if (
            isinstance(values, (str, bytes))
            or not isinstance(values, Collection)
            or any(
                not isinstance(i, str) or not fullmatch(r"(?:[A-Z]+|OPT-[A-Z]+)-[1-9][0-9]*", i)
                for i in values
            )
        ):
            raise SelectionError(code)
    types = {_STYLES[s] for s in styles}
    previous, used = set(previous_item_ids), set(asked_item_ids)
    domains = _REQUIRED[:3] if target_minutes == 15 else _REQUIRED
    pools = {d: tuple(q for q in bank if q.domain == d and q.id not in used) for d in domains}
    if any(len(pool) < 2 for pool in pools.values()):
        raise SelectionError("insufficient_items")
    result = []
    for domain, pool in pools.items():
        fresh = tuple(q for q in pool if q.id not in previous)
        count = min(3, len(fresh)) if len(fresh) >= 2 else 2
        items = []
        for _ in range(count):
            candidates = (
                tuple(q for q in fresh if q.id not in used and q.type in types)
                or tuple(q for q in fresh if q.id not in used)
                or tuple(q for q in pool if q.id not in used)
            )
            question = _choose(candidates, rng)
            used.add(question.id)
            items.append(
                ScriptedItem(
                    question.id, "competency", question.stem, *_delivery_fields(question, specialty)
                )
            )
        result.append(DomainShortlist(domain, tuple(items)))
    optional = core.optional_items
    optional_item = None
    if (
        specialty.pack.random_draw.optional_slot.max_items
        and optional.selection.max_per_interview
        and not any(i.startswith("OPT-") for i in asked_item_ids)
        and _roll(rng) < optional.selection.probability_included
    ):
        active = tuple(
            sorted(
                (
                    o
                    for o in optional.items
                    if o.status == "active"
                    and o.id not in used
                    and optional.selection.category_weights[o.category] > 0
                ),
                key=lambda o: o.id,
            )
        )
        available = tuple(o for o in active if o.id not in previous) or active
        if available:
            categories = [c for c in _CATEGORIES if any(o.category == c for o in available)]
            category = _weighted(
                categories, [optional.selection.category_weights[c] for c in categories], rng
            )
            selected = _choose(tuple(o for o in available if o.category == category), rng)
            optional_item = ScriptedItem(selected.id, "competency", selected.stem, (), None)
    return ShortlistResult(tuple(result), optional_item)


def project_live_plan(
    selection: SelectionResult,
    specialty: SpecialtyPack,
    core: CoreInstructions,
    *,
    has_program_notes: bool = False,
) -> LivePlan:
    """Copy only selected delivery fields. Keep this object server-side/in memory.

    Natural intent/wording reuse approved text without inference. Choose the
    first applicable Fit variant; paired wording prefers an exact G stem match,
    then the first supplied same-domain pair. Never copy rubric models wholesale.
    """
    bank = {q.id: q for q in _bank(specialty, core)}
    optional = {o.id: o for o in core.optional_items.items if o.status == "active"}
    fixed = _fixed(specialty)
    if not isinstance(selection, SelectionResult) or type(has_program_notes) is not bool:
        raise SelectionError("invalid_selection")
    ids, optional_id = selection.random_item_ids, selection.optional_item_id
    if (
        not isinstance(ids, tuple)
        or any(not isinstance(i, str) for i in ids)
        or (optional_id is not None and not isinstance(optional_id, str))
    ):
        raise SelectionError("invalid_selection")
    regular = tuple(i for i in ids if i != optional_id)
    if (
        selection.fixed != fixed
        or len(ids) != 9
        or len(set(ids)) != 9
        or any(i not in bank for i in regular)
        or (optional_id is None and len(regular) != 9)
        or (
            optional_id is not None
            and (
                optional_id not in optional
                or ids[-1] != optional_id
                or len(regular) != 8
                or not specialty.pack.random_draw.optional_slot.max_items
                or not core.optional_items.selection.max_per_interview
                or core.optional_items.selection.category_weights[optional[optional_id].category]
                <= 0
            )
        )
    ):
        raise SelectionError("invalid_selection")
    if tuple(bank[i].domain for i in regular[:5]) != _REQUIRED or any(
        n > specialty.pack.random_draw.fill.max_per_domain
        for n in Counter(bank[i].domain for i in regular).values()
    ):
        raise SelectionError("invalid_selection")
    questions = {q.id: q for q in specialty.questions.questions}

    def item(item_id: str, block: Block) -> LiveItem:
        if item_id in optional:
            return ScriptedItem(item_id, block, optional[item_id].stem, (), None)
        q = questions[item_id]
        probes, followup = _delivery_fields(q, specialty)
        if q.delivery == "scripted":
            return ScriptedItem(q.id, block, q.stem, probes, followup)
        wording = q.stem
        if q.variants_from is not None:
            variants = core.fit_bank.why_program
            wording = (
                variants.with_program_notes if has_program_notes else variants.without_program_notes
            )[0]
        return NaturalItem(q.id, block, wording, wording, probes, followup)

    return LivePlan(
        open=tuple(item(i, "open") for i in fixed.open),
        random_draw=tuple(item(i, "competency") for i in ids),
        fit=tuple(item(i, "fit") for i in fixed.fit),
        fit_if_time=tuple(item(i, "fit") for i in fixed.fit_if_time),
        applicant_questions=tuple(
            item(i, "applicant_questions") for i in fixed.applicant_questions
        ),
    )
