"""Pure lifecycle regressions over synthetic identifiers, never interview content."""

import json
import logging
import socket
from dataclasses import FrozenInstanceError, asdict, replace
from pathlib import Path
from typing import Literal, NoReturn, get_args

import pytest
from matchwise_agent.state import (
    Action,
    ActionKind,
    InterviewState,
    StateError,
    transition,
)
from state_fixtures import (
    FakeClock,
    answer_question,
    apply,
    begin_question,
    finish_question,
    make_selection,
    make_state,
)

PRIVATE = "SYNTHETIC_APPLICANT_OR_FACULTY_CONTENT"


@pytest.mark.parametrize("target_minutes", [15, 30])
def test_v2_early_fit_and_coverage_only_from_completed_questions(
    target_minutes: Literal[15, 30],
) -> None:
    clock = FakeClock()
    state = make_state(clock, target_minutes, conversation_version="v2", optional=True)
    seen: list[str] = []
    for _ in range(20):
        result = apply(state, clock, "next_question")
        assert result.accepted
        state = result.state
        if state.block == "close":
            break
        assert state.current_item_id is not None
        seen.append(state.current_item_id)
        before = state.covered_domains
        state = begin_question(state, clock)
        assert state.current_item_id in state.reserved_item_ids
        assert state.current_item_id not in state.asked_item_ids
        assert state.covered_domains == before
        state = answer_question(state, clock)
    assert seen[:3] == ["COMM-1", "FIT-1", "FIT-2"]
    assert "FIT-3" not in seen
    assert state.covered_domains == (
        ("PROF", "TEAM", "SELF")
        if target_minutes == 15
        else ("PROF", "TEAM", "SELF", "REAS", "LEAD")
    )
    assert seen.index("OPT-RAP-1") > seen.index("SELF-1")
    assert not any(i.endswith("-2") for i in seen if i.split("-")[0] in state.covered_domains)


def test_v2_pressure_keeps_minimum_two_and_cuts_optional_and_followups() -> None:
    clock = FakeClock()
    state = _pending_item(
        make_state(clock, conversation_version="v2", optional=True), clock, "PROF-1"
    )
    state = answer_question(begin_question(state, clock), clock)
    clock.advance(state.block_remaining_seconds)
    state = apply(state, clock, "follow_up").state
    assert state.current_item_id == "TEAM-1" and state.output_kind == "main"
    state = answer_question(begin_question(state, clock), clock)
    state = apply(state, clock, "next_question").state
    assert state.block == "application" and state.covered_domains == ("PROF", "TEAM")
    assert "OPT-RAP-1" not in state.reserved_item_ids


def test_v2_partial_reserved_answer_is_unassessed_and_alternative_is_authorized() -> None:
    clock = FakeClock()
    state = _pending_item(make_state(clock, conversation_version="v2"), clock, "PROF-1")
    state = begin_question(state, clock)
    state = apply(state, clock, "interrupted").state
    state = apply(state, clock, "answer_started", source="student", typed=True).state
    result = apply(state, clock, "answer_finished", source="student", typed=True)
    assert result.accepted
    state = result.state
    assert "PROF-1" not in state.asked_item_ids and "PROF-1" not in state.completed_item_ids
    assert state.covered_domains == ()
    bad = Action(
        "next_question",
        state.current_item_id,
        state.turn_id,
        source="system",
        selected_item_id="LEAD-1",
    )
    assert not transition(state, bad, clock=clock).accepted
    assert not transition(
        state, replace(bad, selected_item_id="PROF-2", source="model"), clock=clock
    ).accepted
    state = transition(state, replace(bad, selected_item_id="PROF-2"), clock=clock).state
    assert state.current_item_id == "PROF-2"
    clock.advance(30 * 60)
    assert apply(state, clock, "tick").state.end_reason == "hard_stop"


def test_v2_rejected_selection_does_not_advance_block() -> None:
    clock = FakeClock()
    state = _pending_item(make_state(clock, conversation_version="v2"), clock, "FIT-2")
    state = answer_question(begin_question(state, clock), clock)
    result = transition(
        state,
        Action(
            "next_question",
            state.current_item_id,
            state.turn_id,
            source="system",
            selected_item_id="LEAD-1",
        ),
        clock=clock,
    )
    assert not result.accepted and result.reason == "unauthorized"
    assert result.state == state and not result.effects


def _pending_item(state: InterviewState, clock: FakeClock, item_id: str) -> InterviewState:
    """Advance completed synthetic questions until the requested item is scheduled."""
    for _ in range(30):
        result = apply(state, clock, "next_question")
        assert result.accepted
        state = result.state
        if state.current_item_id == item_id:
            assert state.stage == "pending"
            return state
        assert state.block not in {"close", "ended"}
        state = answer_question(begin_question(state, clock), clock)
    raise AssertionError("Synthetic item was not reached in the bounded plan")


def _answered_first(state: InterviewState, clock: FakeClock) -> InterviewState:
    return answer_question(begin_question(state, clock), clock)


@pytest.mark.parametrize("target_minutes", [15, 30])
def test_complete_normal_plan_preserves_every_phase_and_can_end_before_target(
    target_minutes: Literal[15, 30],
) -> None:
    clock = FakeClock()
    state = make_state(clock, target_minutes)
    seen = [state.phase]
    scheduled: list[str] = []
    for _ in range(25):
        result = apply(state, clock, "next_question")
        assert result.accepted
        state = result.state
        if state.phase != seen[-1]:
            seen.append(state.phase)
        if state.block == "close":
            break
        assert state.current_item_id is not None
        scheduled.append(state.current_item_id)
        state = begin_question(state, clock)
        assert state.current_item_id in state.asked_item_ids
        assert state.current_item_id not in state.completed_item_ids
        clock.advance(2)
        state = answer_question(state, clock)
        assert state.current_item_id in state.completed_item_ids
    else:
        raise AssertionError("Normal progression failed to reach planned closing")
    assert seen == ["open", "competency", "application", "fit", "applicant_questions", "close"]
    expected = (
        "COMM-1",
        *make_selection().random_item_ids,
        "CV-1",
        "CV-2",
        "FIT-1",
        "FIT-2",
        "FIT-3",
        "FIT-4",
    )
    assert tuple(scheduled) == expected
    assert state.asked_item_ids == expected
    assert state.completed_item_ids == expected
    assert not state.unasked_item_ids
    assert state.active_elapsed_seconds == 2 * len(expected)
    assert state.active_elapsed_seconds < target_minutes * 60
    ended = apply(state, clock, "close")
    assert ended.accepted
    assert ended.state.phase == ended.state.block == "ended"
    assert ended.state.end_reason == "completed"
    assert ended.state.error_code is None


@pytest.mark.parametrize("target_minutes", [15, 30])
def test_single_surviving_cv_question_preserves_existing_phase_progression(
    target_minutes: Literal[15, 30],
) -> None:
    clock = FakeClock()
    state = make_state(clock, target_minutes, application_item_ids=("CV-2",))
    for _ in range(25):
        result = apply(state, clock, "next_question")
        assert result.accepted
        state = result.state
        if state.block == "close":
            break
        state = begin_question(state, clock)
        clock.advance(2)
        state = answer_question(state, clock)
    else:
        raise AssertionError("Singleton application did not reach normal closing")
    assert state.asked_item_ids.count("CV-2") == 1
    assert "CV-1" not in state.asked_item_ids
    assert state.completed_item_ids == state.asked_item_ids
    assert apply(state, clock, "close").state.end_reason == "completed"


def test_surviving_application_limit_remains_three() -> None:
    with pytest.raises(StateError, match="invalid_plan"):
        make_state(FakeClock(), application_item_ids=("CV-1", "CV-2", "CV-3", "CV-4"))


def test_scheduling_is_not_actual_asking_or_completed_answer_evidence() -> None:
    clock = FakeClock()
    initial = make_state(clock)
    scheduled = apply(initial, clock, "next_question").state
    assert scheduled.current_item_id == "COMM-1"
    assert scheduled.stage == "pending"
    assert not scheduled.asked_item_ids
    assert not scheduled.completed_item_ids
    started = begin_question(scheduled, clock)
    assert started.asked_item_ids == ("COMM-1",)
    assert not started.completed_item_ids
    finished = finish_question(started, clock)
    assert finished.asked_item_ids == ("COMM-1",)
    assert not finished.completed_item_ids
    answer_start = apply(finished, clock, "answer_started", source="student").state
    assert not answer_start.completed_item_ids
    answer_end = apply(answer_start, clock, "answer_finished", source="student").state
    assert answer_end.completed_item_ids == ("COMM-1",)
    assert initial.current_item_id is None
    assert not initial.asked_item_ids


def test_block_expiry_skips_unasked_competency_items_without_completing_them() -> None:
    clock = FakeClock()
    state = _answered_first(make_state(clock), clock)
    state = apply(state, clock, "next_question").state
    assert state.block == "competency"
    assert state.current_item_id == "PROF-1"
    state = answer_question(begin_question(state, clock), clock)
    clock.advance(6 * 60)
    moved = apply(state, clock, "next_question")
    assert moved.accepted
    state = moved.state
    assert state.block == "application"
    assert state.current_item_id == "CV-1"
    random_ids = set(make_selection().random_item_ids)
    assert random_ids & set(state.asked_item_ids) == {"PROF-1"}
    assert random_ids & set(state.completed_item_ids) == {"PROF-1"}
    assert random_ids & set(state.unasked_item_ids) == random_ids - {"PROF-1"}


def _held_question(
    clock: FakeClock,
    item_id: str,
    stage: Literal["pending", "speaking", "waiting", "answering", "cancelled", "interrupted"],
) -> InterviewState:
    state = _pending_item(make_state(clock), clock, item_id)
    if stage == "pending":
        return state
    if stage == "cancelled":
        return apply(state, clock, "output_cancelled").state
    state = begin_question(state, clock)
    if stage == "speaking":
        return state
    if stage == "interrupted":
        return apply(state, clock, "interrupted").state
    state = finish_question(state, clock)
    if stage == "answering":
        return apply(state, clock, "answer_started", source="student").state
    return state


@pytest.mark.parametrize(
    "item_id,next_block,next_item", [("PROF-1", "application", "CV-1"), ("CV-1", "fit", "FIT-1")]
)
@pytest.mark.parametrize("stage", ["waiting", "cancelled", "interrupted"])
@pytest.mark.parametrize("kind", ["next_question", "follow_up", "nudge", "repeat"])
def test_expired_optional_blocks_advance_on_turn_requests_without_fabricating_answers(
    item_id: str,
    next_block: str,
    next_item: str,
    stage: Literal["waiting", "cancelled", "interrupted"],
    kind: ActionKind,
) -> None:
    clock = FakeClock()
    state = _held_question(clock, item_id, stage)
    before_asked = state.asked_item_ids
    before_completed = state.completed_item_ids
    clock.advance(state.block_remaining_seconds)
    moved = apply(state, clock, kind)
    assert moved.accepted
    assert moved.state.block == next_block
    assert moved.state.current_item_id == next_item
    assert moved.state.stage == "pending"
    assert moved.state.asked_item_ids == before_asked
    assert moved.state.completed_item_ids == before_completed
    assert item_id not in moved.state.completed_item_ids
    if stage == "cancelled":
        assert item_id in moved.state.unasked_item_ids


@pytest.mark.parametrize("stage", ["waiting", "cancelled", "interrupted"])
def test_target_wind_down_skips_unfinished_draws_at_next_turn_and_preserves_fixed_fit(
    stage: Literal["waiting", "cancelled", "interrupted"],
) -> None:
    clock = FakeClock()
    state = _held_question(clock, "PROF-1", stage)
    clock.advance(15 * 60)
    moved = apply(state, clock, "next_question")
    assert moved.accepted
    assert moved.state.wind_down
    assert moved.state.phase == "wind_down"
    assert moved.state.block == "fit"
    assert moved.state.current_item_id == "FIT-1"
    assert "PROF-1" not in moved.state.completed_item_ids
    assert "CV-1" not in moved.state.asked_item_ids


@pytest.mark.parametrize("item_id", ["COMM-1", "FIT-2"])
def test_wind_down_reschedules_canceled_mandatory_item_before_its_actual_ask(item_id: str) -> None:
    clock = FakeClock()
    state = _pending_item(make_state(clock), clock, item_id)
    old_turn = state.turn_id
    assert item_id not in state.asked_item_ids
    state = apply(state, clock, "output_cancelled").state
    before_asked = state.asked_item_ids
    before_completed = state.completed_item_ids
    clock.advance(15 * 60)
    rescheduled = apply(state, clock, "next_question")
    assert rescheduled.accepted
    state = rescheduled.state
    assert state.wind_down
    assert state.phase == "wind_down"
    assert state.current_item_id == item_id
    assert state.stage == "pending"
    assert state.turn_id != old_turn
    assert state.asked_item_ids == before_asked
    assert state.completed_item_ids == before_completed
    stale = apply(state, clock, "question_finished", turn_id=old_turn)
    assert not stale.accepted
    assert stale.state.stage == "pending"
    assert stale.state.asked_item_ids == before_asked
    assert stale.state.completed_item_ids == before_completed
    started = apply(stale.state, clock, "question_started")
    assert started.accepted
    assert started.state.asked_item_ids.count(item_id) == 1
    assert item_id not in started.state.completed_item_ids


@pytest.mark.parametrize("stage", ["pending", "speaking", "answering"])
@pytest.mark.parametrize("kind", ["next_question", "follow_up", "nudge", "repeat"])
def test_block_expiry_does_not_force_interrupt_output_or_an_active_answer(
    stage: Literal["pending", "speaking", "answering"], kind: ActionKind
) -> None:
    clock = FakeClock()
    state = _held_question(clock, "PROF-1", stage)
    clock.advance(state.block_remaining_seconds)
    rejected = apply(state, clock, kind)
    assert not rejected.accepted
    assert rejected.state.block == "competency"
    assert rejected.state.current_item_id == "PROF-1"
    assert rejected.state.stage == stage
    assert "PROF-1" not in rejected.state.completed_item_ids


def test_expired_open_and_fit_budgets_preserve_mandatory_fixed_questions() -> None:
    clock = FakeClock()
    state = make_state(clock)
    clock.advance(2 * 60)
    state = apply(state, clock, "next_question").state
    assert state.current_item_id == "COMM-1"
    state = answer_question(begin_question(state, clock), clock)
    state = _pending_item(state, clock, "FIT-1")
    state = answer_question(begin_question(state, clock), clock)
    clock.advance(2 * 60)
    state = apply(state, clock, "next_question").state
    assert state.current_item_id == "FIT-2"
    state = answer_question(begin_question(state, clock), clock)
    state = apply(state, clock, "next_question").state
    assert state.block == "applicant_questions"
    assert state.current_item_id == "FIT-4"
    assert "FIT-3" not in state.asked_item_ids
    assert "FIT-3" not in state.completed_item_ids


@pytest.mark.parametrize("count", [0, 1, 2])
def test_follow_up_allowance_counts_only_the_current_main_question(count: int) -> None:
    clock = FakeClock()
    state = _answered_first(make_state(clock), clock)
    for expected in range(1, count + 1):
        followup = apply(state, clock, "follow_up")
        assert followup.accepted
        assert followup.state.current_item_id == "COMM-1"
        assert followup.state.follow_up_count == expected
        state = answer_question(begin_question(followup.state, clock), clock)
        assert state.follow_up_count == expected
        assert state.completed_item_ids == ("COMM-1",)
    assert state.follow_up_count == count


def test_third_current_follow_up_falls_back_to_next_question_and_resets_allowance() -> None:
    clock = FakeClock()
    state = _answered_first(make_state(clock), clock)
    for _ in range(2):
        state = apply(state, clock, "follow_up").state
        state = answer_question(begin_question(state, clock), clock)
    assert state.follow_up_count == 2
    moved = apply(state, clock, "follow_up")
    assert moved.accepted
    assert moved.state.block == "competency"
    assert moved.state.current_item_id == "PROF-1"
    assert moved.state.follow_up_count == 0
    assert moved.state.nudge_count == 0
    assert not any(
        effect.kind == "ask_follow_up" and effect.item_id == "COMM-1" for effect in moved.effects
    )


def test_stale_follow_up_cannot_advance_or_consume_the_new_item_allowance() -> None:
    clock = FakeClock()
    state = _answered_first(make_state(clock), clock)
    stale_id, stale_turn = state.current_item_id, state.turn_id
    state = apply(state, clock, "next_question").state
    state = answer_question(begin_question(state, clock), clock)
    result = apply(state, clock, "follow_up", item_id=stale_id, turn_id=stale_turn, scoped=False)
    assert not result.accepted
    assert result.state.current_item_id == "PROF-1"
    assert result.state.follow_up_count == 0
    assert result.state.asked_item_ids == state.asked_item_ids
    assert result.state.completed_item_ids == state.completed_item_ids


def test_repeat_and_interruption_preserve_follow_up_count_and_reject_old_output_token() -> None:
    clock = FakeClock()
    state = _answered_first(make_state(clock), clock)
    state = apply(state, clock, "follow_up").state
    state = answer_question(begin_question(state, clock), clock)
    old_turn = state.turn_id
    state = apply(state, clock, "repeat").state
    assert state.follow_up_count == 1
    assert state.turn_id != old_turn
    assert state.current_item_id == "COMM-1"
    stale = apply(state, clock, "question_finished", turn_id=old_turn)
    assert not stale.accepted
    assert stale.state.stage == "pending"
    state = begin_question(state, clock)
    state = apply(state, clock, "interrupted").state
    assert state.interrupted
    assert state.stage == "interrupted"
    assert state.follow_up_count == 1
    state = apply(state, clock, "repeat").state
    assert state.follow_up_count == 1


@pytest.mark.parametrize("started", [False, True])
def test_canceled_output_does_not_create_completed_answer_evidence(started: bool) -> None:
    clock = FakeClock()
    state = apply(make_state(clock), clock, "next_question").state
    if started:
        state = begin_question(state, clock)
    token = state.turn_id
    canceled = apply(state, clock, "output_cancelled")
    assert canceled.accepted
    assert canceled.state.stage == "cancelled"
    assert not canceled.state.completed_item_ids
    assert ("COMM-1" in canceled.state.asked_item_ids) is started
    late = apply(canceled.state, clock, "question_finished", turn_id=token)
    assert not late.accepted
    assert not late.state.completed_item_ids
    repeated = apply(canceled.state, clock, "repeat")
    assert repeated.accepted
    assert repeated.state.turn_id != token
    assert repeated.state.follow_up_count == canceled.state.follow_up_count


def test_genuine_interruption_stops_question_without_fabricating_a_completed_answer() -> None:
    clock = FakeClock()
    state = begin_question(make_state(clock), clock)
    interrupted = apply(state, clock, "interrupted")
    assert interrupted.accepted
    assert interrupted.state.stage == "interrupted"
    assert interrupted.state.interrupted
    assert interrupted.state.asked_item_ids == ("COMM-1",)
    assert not interrupted.state.completed_item_ids
    late_finish = apply(interrupted.state, clock, "question_finished")
    assert not late_finish.accepted
    state = apply(interrupted.state, clock, "answer_started", source="student").state
    assert not state.completed_item_ids
    state = apply(state, clock, "answer_finished", source="student").state
    assert state.completed_item_ids == ("COMM-1",)


def test_false_interruption_resumes_only_at_two_seconds_without_completing_question() -> None:
    clock = FakeClock()
    state = begin_question(make_state(clock), clock)
    state = apply(state, clock, "false_interruption").state
    clock.advance(1.999)
    early = apply(state, clock, "output_resumed")
    assert not early.accepted
    assert not early.state.completed_item_ids
    clock.advance(0.001)
    resumed = apply(early.state, clock, "output_resumed")
    assert resumed.accepted
    assert resumed.state.stage == "speaking"
    assert not resumed.state.completed_item_ids
    state = finish_question(resumed.state, clock)
    assert state.stage == "waiting"
    assert not state.completed_item_ids


def test_red_flag_selection_and_cancellation_are_not_an_actual_ask() -> None:
    clock = FakeClock()
    state = make_state(clock, red_flag_id="RF-GAP")
    assert not state.red_flag_asked
    state = _pending_item(state, clock, "RF-GAP")
    assert state.block == "application"
    assert not state.red_flag_asked
    assert "RF-GAP" not in state.asked_item_ids
    state = apply(state, clock, "output_cancelled").state
    assert not state.red_flag_asked
    state = apply(state, clock, "repeat").state
    assert not state.red_flag_asked
    state = begin_question(state, clock)
    assert state.red_flag_asked
    assert state.asked_item_ids.count("RF-GAP") == 1
    duplicate = apply(state, clock, "question_started")
    assert not duplicate.accepted
    assert duplicate.state.asked_item_ids.count("RF-GAP") == 1


def test_interrupted_red_flag_cannot_be_reasked_or_probed_again() -> None:
    clock = FakeClock()
    state = _pending_item(make_state(clock, red_flag_id="RF-GAP"), clock, "RF-GAP")
    state = begin_question(state, clock)
    state = apply(state, clock, "interrupted").state
    assert state.red_flag_asked
    assert "RF-GAP" not in state.completed_item_ids
    repeat = apply(state, clock, "repeat")
    assert not repeat.accepted
    assert repeat.state.asked_item_ids.count("RF-GAP") == 1
    state = apply(state, clock, "answer_started", source="student").state
    state = apply(state, clock, "answer_finished", source="student").state
    followup = apply(state, clock, "follow_up")
    assert not any(
        effect.item_id == "RF-GAP" and effect.kind in {"ask_question", "ask_follow_up"}
        for effect in followup.effects
    )
    assert followup.state.asked_item_ids.count("RF-GAP") == 1


@pytest.mark.parametrize("red_flag_id", ["RF-UNKNOWN", PRIVATE])
def test_unapproved_red_flag_is_rejected_without_echoing_content(red_flag_id: str) -> None:
    with pytest.raises(StateError) as caught:
        make_state(FakeClock(), red_flag_id=red_flag_id)
    assert caught.value.code == "invalid_plan"
    assert PRIVATE not in str(caught.value)


def test_model_cannot_close_early_or_confirm_its_own_ending_request() -> None:
    clock = FakeClock()
    state = make_state(clock)
    premature_close = apply(state, clock, "close", source="model")
    assert not premature_close.accepted
    assert premature_close.state.end_reason is None
    unrequested = apply(state, clock, "confirm_end", source="student")
    assert not unrequested.accepted
    requested = apply(state, clock, "request_end", source="model")
    assert requested.accepted
    model_confirmation = apply(requested.state, clock, "confirm_end", source="model")
    assert not model_confirmation.accepted
    assert model_confirmation.state.end_reason is None
    confirmed = apply(model_confirmation.state, clock, "confirm_end", source="student")
    assert confirmed.accepted
    assert confirmed.state.phase == "ended"
    assert confirmed.state.end_reason == "user_ended"


def test_canceled_ending_request_requires_a_new_confirmation_request() -> None:
    clock = FakeClock()
    state = apply(make_state(clock), clock, "request_end", source="student").state
    canceled = apply(state, clock, "cancel_end", source="student")
    assert canceled.accepted
    confirm = apply(canceled.state, clock, "confirm_end", source="student")
    assert not confirm.accepted
    assert confirm.state.end_reason is None
    requested = apply(confirm.state, clock, "request_end", source="student").state
    ended = apply(requested, clock, "confirm_end", source="student")
    assert ended.accepted
    assert ended.state.end_reason == "user_ended"


@pytest.mark.parametrize("stage", ["waiting", "answered"])
@pytest.mark.parametrize(
    "kind", ["answer_started", "answer_finished", "follow_up", "next_question", "nudge", "repeat"]
)
def test_pending_end_confirmation_rejects_ordinary_item_events_without_creating_evidence(
    stage: Literal["waiting", "answered"], kind: ActionKind
) -> None:
    clock = FakeClock()
    state = finish_question(begin_question(make_state(clock), clock), clock)
    if stage == "answered":
        state = answer_question(state, clock)
    state = apply(state, clock, "request_end", source="student").state
    before_asked = state.asked_item_ids
    before_completed = state.completed_item_ids
    clock.advance(20)
    attempted = apply(state, clock, kind, source="student")
    assert not attempted.accepted
    assert attempted.state.current_item_id == "COMM-1"
    assert attempted.state.stage == stage
    assert attempted.state.asked_item_ids == before_asked
    assert attempted.state.completed_item_ids == before_completed
    assert attempted.state.follow_up_count == 0
    assert attempted.state.nudge_count == 0
    assert attempted.state.end_reason is None
    confirmed = apply(attempted.state, clock, "confirm_end", source="student")
    assert confirmed.accepted
    assert confirmed.state.end_reason == "user_ended"
    assert confirmed.state.completed_item_ids == before_completed


def test_canceling_confirmation_resumes_silence_without_pausing_active_time() -> None:
    clock = FakeClock()
    state = finish_question(begin_question(make_state(clock), clock), clock)
    clock.advance(10)
    state = apply(state, clock, "tick").state
    assert state.silence_seconds == 10
    state = apply(state, clock, "request_end", source="student").state
    clock.advance(20)
    state = apply(state, clock, "tick").state
    assert state.active_elapsed_seconds == 30
    assert state.silence_seconds == 10
    assert not state.nudge_due
    canceled = apply(state, clock, "cancel_end", source="student")
    assert canceled.accepted
    assert canceled.state.stage == "waiting"
    assert canceled.state.current_item_id == "COMM-1"
    assert canceled.state.silence_seconds == 10
    assert not canceled.state.completed_item_ids
    clock.advance(9.999)
    state = apply(canceled.state, clock, "tick").state
    assert state.silence_seconds == 19.999
    assert not state.nudge_due
    clock.advance(0.001)
    state = apply(state, clock, "tick").state
    assert state.active_elapsed_seconds == 40
    assert state.silence_seconds == 20
    assert state.nudge_due


def test_system_technical_failure_is_distinct_from_normal_or_student_completion() -> None:
    clock = FakeClock()
    state = _answered_first(make_state(clock), clock)
    model_failure = apply(state, clock, "technical_failure", source="model")
    assert not model_failure.accepted
    ended = apply(model_failure.state, clock, "technical_failure", source="system")
    assert ended.accepted
    assert ended.state.end_reason == "error"
    assert ended.state.error_code == "technical_failure"
    assert ended.state.completed_item_ids == ("COMM-1",)


def test_ended_state_is_identical_after_every_possible_action_even_when_clock_advances() -> None:
    clock = FakeClock()
    state = apply(make_state(clock), clock, "technical_failure").state
    clock.advance(10_000)
    for kind in get_args(ActionKind):
        result = apply(state, clock, kind, source="student", typed=True, phrase_id=0)
        assert not result.accepted
        assert result.state is state
        assert result.state.active_elapsed_seconds == 0
    malformed = transition(state, {"content": PRIVATE}, clock=clock)
    assert not malformed.accepted
    assert malformed.state is state


def test_wrong_phase_item_and_duplicate_callbacks_cannot_skip_or_complete_items() -> None:
    clock = FakeClock()
    state = begin_question(make_state(clock), clock)
    duplicate = apply(state, clock, "question_started")
    assert not duplicate.accepted
    assert duplicate.state.asked_item_ids == ("COMM-1",)
    wrong = apply(state, clock, "question_finished", item_id="FIT-1")
    assert not wrong.accepted
    assert wrong.state.current_item_id == "COMM-1"
    assert wrong.state.stage == "speaking"
    state = answer_question(state, clock)
    duplicate_answer = apply(state, clock, "answer_finished", source="student")
    assert not duplicate_answer.accepted
    assert duplicate_answer.state.completed_item_ids == ("COMM-1",)
    wrong_next = apply(state, clock, "next_question", item_id="FIT-1")
    assert not wrong_next.accepted
    assert wrong_next.state.current_item_id == "COMM-1"
    correct = apply(wrong_next.state, clock, "next_question")
    assert correct.accepted
    assert correct.state.current_item_id == "PROF-1"


def test_malformed_control_uses_counted_next_fallback_but_cannot_bypass_busy_question() -> None:
    clock = FakeClock()
    initial = make_state(clock)
    raw = transition(initial, {"kind": "invented", "content": PRIVATE}, clock=clock)
    assert not raw.accepted
    assert raw.state.current_item_id is None
    assert raw.state.invalid_action_count == initial.invalid_action_count + 1
    assert any(effect.kind == "fallback_next" for effect in raw.effects)
    state = apply(raw.state, clock, "malformed").state
    assert state.current_item_id == "COMM-1"
    assert state.stage == "pending"
    state = begin_question(state, clock)
    busy = apply(state, clock, "malformed")
    assert not busy.accepted
    assert busy.state.current_item_id == "COMM-1"
    assert busy.state.invalid_action_count == state.invalid_action_count + 1
    state = answer_question(busy.state, clock)
    before = state.invalid_action_count
    fallback = apply(state, clock, "malformed")
    assert fallback.accepted
    assert fallback.state.invalid_action_count == before + 1
    assert fallback.state.current_item_id == "PROF-1"


def test_muted_typed_answer_is_marked_without_accepting_audio_input() -> None:
    clock = FakeClock()
    state = finish_question(begin_question(make_state(clock), clock), clock)
    state = apply(state, clock, "mute", source="student").state
    audio = apply(state, clock, "answer_started", source="student")
    assert not audio.accepted
    assert audio.state.stage == "waiting"
    typed = apply(audio.state, clock, "answer_started", source="student", typed=True)
    assert typed.accepted
    assert typed.state.typed_answer
    completed = apply(typed.state, clock, "answer_finished", source="student", typed=True)
    assert completed.accepted
    assert completed.state.completed_item_ids == ("COMM-1",)
    assert completed.state.typed_answer
    state = apply(completed.state, clock, "unmute", source="student").state
    state = apply(state, clock, "next_question").state
    state = answer_question(begin_question(state, clock), clock)
    assert not state.typed_answer


def test_acknowledgments_require_actual_main_answers_and_never_repeat_or_run_consecutively() -> (
    None
):
    clock = FakeClock()
    state = _answered_first(make_state(clock), clock)
    opener_ack = apply(state, clock, "acknowledge", phrase_id=0)
    assert not opener_ack.accepted
    state = _pending_item(opener_ack.state, clock, "PROF-1")
    state = answer_question(begin_question(state, clock), clock)
    model_ack = apply(state, clock, "acknowledge", phrase_id=0, source="model")
    assert not model_ack.accepted
    ack = apply(model_ack.state, clock, "acknowledge", phrase_id=0)
    assert ack.accepted
    assert ack.state.acknowledgment_played
    same_answer = apply(ack.state, clock, "acknowledge", phrase_id=1)
    assert not same_answer.accepted
    state = apply(same_answer.state, clock, "next_question").state
    state = answer_question(begin_question(state, clock), clock)
    consecutive = apply(state, clock, "acknowledge", phrase_id=1)
    assert not consecutive.accepted
    state = apply(consecutive.state, clock, "next_question").state
    state = answer_question(begin_question(state, clock), clock)
    reused = apply(state, clock, "acknowledge", phrase_id=0)
    assert not reused.accepted
    invalid_phrase = apply(reused.state, clock, "acknowledge", phrase_id=99)
    assert not invalid_phrase.accepted
    fresh = apply(invalid_phrase.state, clock, "acknowledge", phrase_id=1)
    assert fresh.accepted
    state = apply(fresh.state, clock, "follow_up").state
    state = answer_question(begin_question(state, clock), clock)
    followup_ack = apply(state, clock, "acknowledge", phrase_id=2)
    assert not followup_ack.accepted


def test_state_and_effects_are_content_free_immutable_and_have_no_external_side_effects(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def forbidden(*args: object, **kwargs: object) -> NoReturn:
        raise AssertionError("Pure state transition attempted an external side effect")

    clock = FakeClock()
    with monkeypatch.context() as patches:
        patches.setattr("builtins.open", forbidden)
        patches.setattr(Path, "write_text", forbidden)
        patches.setattr(Path, "write_bytes", forbidden)
        patches.setattr(socket, "create_connection", forbidden)
        with caplog.at_level(logging.DEBUG):
            state = make_state(clock)
            state = _answered_first(state, clock)
            malformed = transition(state, {"content": PRIVATE}, clock=clock)
    assert PRIVATE not in repr(malformed)
    assert not caplog.records
    payload = asdict(malformed.state)
    payload["budgets"] = malformed.state.budgets.model_dump()
    serialized = json.dumps(payload)
    assert PRIVATE not in serialized
    for forbidden_field in ("stem", "transcript", "rubric", "strong", "weak", "report", "audio"):
        assert f'"{forbidden_field}"' not in serialized
    field = "block"
    with pytest.raises(FrozenInstanceError):
        setattr(state, field, "fit")
    initial = make_state(FakeClock())
    assert not initial.asked_item_ids
    assert initial.current_item_id is None
    assert replace(initial) == initial
