"""Metadata-only interview plans and fake time shared by pure state tests."""

from collections.abc import Collection, Sequence
from typing import Literal

from matchwise_agent.state import (
    Action,
    ActionKind,
    ActionSource,
    InterviewState,
    Transition,
    start_interview,
    transition,
)
from matchwise_core.instructions.models import BlockBudget, DomainId
from matchwise_core.selection import (
    DomainShortlist,
    FixedSelection,
    ScriptedItem,
    SelectionResult,
    ShortlistResult,
)


class FakeClock:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def now(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def make_selection() -> SelectionResult:
    return SelectionResult(
        fixed=FixedSelection(
            open=("COMM-1",),
            fit=("FIT-1", "FIT-2"),
            fit_if_time=("FIT-3",),
            applicant_questions=("FIT-4",),
        ),
        random_item_ids=(
            "PROF-1",
            "TEAM-1",
            "SELF-1",
            "REAS-1",
            "LEAD-1",
            "COMM-2",
            "PROF-2",
            "TEAM-2",
            "SELF-2",
        ),
        optional_item_id=None,
    )


def make_budget(target_minutes: Literal[15, 30]) -> BlockBudget:
    if target_minutes == 15:
        return BlockBudget(open=2, competency=6, application=3, fit=2, applicant_questions=2)
    return BlockBudget(open=3, competency=13, application=6, fit=3, applicant_questions=3, close=2)


def make_shortlists(
    target_minutes: Literal[15, 30] = 15, *, optional: bool = False
) -> ShortlistResult:
    domains: tuple[DomainId, ...] = (
        ("PROF", "TEAM", "SELF")
        if target_minutes == 15
        else ("PROF", "TEAM", "SELF", "REAS", "LEAD")
    )
    return ShortlistResult(
        tuple(
            DomainShortlist(
                domain,
                tuple(
                    ScriptedItem(
                        f"{domain}-{i}", "competency", f"Synthetic {domain} question {i}?", (), None
                    )
                    for i in (1, 2)
                ),
            )
            for domain in domains
        ),
        ScriptedItem("OPT-RAP-1", "competency", "Synthetic optional question?", (), None)
        if optional
        else None,
    )


def make_state(
    clock: FakeClock,
    target_minutes: Literal[15, 30] = 15,
    *,
    application_item_ids: Sequence[str] = ("CV-1", "CV-2"),
    red_flag_id: str | None = None,
    approved_red_flag_ids: Collection[str] = ("RF-GAP",),
    acknowledgment_count: int = 3,
    conversation_version: Literal["v1", "v2"] = "v1",
    optional: bool = False,
) -> InterviewState:
    return start_interview(
        make_selection(),
        make_budget(target_minutes),
        target_minutes=target_minutes,
        clock=clock,
        application_item_ids=application_item_ids,
        red_flag_id=red_flag_id,
        approved_red_flag_ids=approved_red_flag_ids,
        acknowledgment_count=acknowledgment_count,
        conversation_version=conversation_version,
        shortlists=make_shortlists(target_minutes, optional=optional)
        if conversation_version == "v2"
        else None,
    )


_ITEM_ACTIONS = {
    "next_question",
    "question_started",
    "question_finished",
    "answer_started",
    "answer_finished",
    "follow_up",
    "nudge",
    "repeat",
    "interrupted",
    "false_interruption",
    "output_resumed",
    "output_cancelled",
    "acknowledge",
    "malformed",
}


def apply(
    state: InterviewState,
    clock: FakeClock,
    kind: ActionKind,
    *,
    source: ActionSource = "system",
    item_id: str | None = None,
    turn_id: int | None = None,
    typed: bool = False,
    phrase_id: int | None = None,
    scoped: bool = True,
) -> Transition:
    if scoped and kind in _ITEM_ACTIONS and state.current_item_id is not None:
        item_id = state.current_item_id if item_id is None else item_id
        turn_id = state.turn_id if turn_id is None else turn_id
    return transition(
        state,
        Action(
            kind=kind,
            item_id=item_id,
            turn_id=turn_id,
            source=source,
            typed=typed,
            phrase_id=phrase_id,
        ),
        clock=clock,
    )


def begin_question(state: InterviewState, clock: FakeClock) -> InterviewState:
    if state.stage != "pending":
        scheduled = apply(state, clock, "next_question")
        assert scheduled.accepted
        state = scheduled.state
    started = apply(state, clock, "question_started")
    assert started.accepted
    return started.state


def finish_question(state: InterviewState, clock: FakeClock) -> InterviewState:
    finished = apply(state, clock, "question_finished")
    assert finished.accepted
    return finished.state


def answer_question(
    state: InterviewState, clock: FakeClock, *, typed: bool = False
) -> InterviewState:
    if state.stage == "speaking":
        state = finish_question(state, clock)
    started = apply(state, clock, "answer_started", source="student", typed=typed)
    assert started.accepted
    finished = apply(started.state, clock, "answer_finished", source="student", typed=typed)
    assert finished.accepted
    return finished.state
