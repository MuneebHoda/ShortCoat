"""Synthetic lifecycle checks for auxiliary speech without question advancement."""

from dataclasses import replace
from typing import cast

import pytest
from matchwise_agent.state import (
    Action,
    ActionKind,
    ActionSource,
    InterviewState,
    Transition,
    transition,
)
from state_fixtures import FakeClock, answer_question, apply, begin_question, make_state


def reply_event(
    state: InterviewState,
    clock: FakeClock,
    kind: ActionKind,
    *,
    source: ActionSource = "system",
    item_id: str | None = None,
    turn_id: int | None = None,
    reply_reopens: bool = True,
) -> Transition:
    return transition(
        state,
        Action(
            kind,
            item_id=state.current_item_id if item_id is None else item_id,
            turn_id=state.turn_id if turn_id is None else turn_id,
            source=source,
            reply_reopens=reply_reopens,
        ),
        clock=clock,
    )


def answered_item(item_id: str, clock: FakeClock) -> InterviewState:
    state = make_state(clock)
    for _ in range(len(state.unasked_item_ids)):
        state = answer_question(begin_question(state, clock), clock)
        if state.current_item_id == item_id:
            return state
    raise AssertionError("Synthetic item was not reached")


def test_auxiliary_reply_preserves_question_ids_allowances_and_active_timing() -> None:
    clock = FakeClock()
    state = answered_item("PROF-1", clock)
    state = apply(state, clock, "follow_up").state
    state = begin_question(state, clock)
    state = apply(state, clock, "question_finished").state
    clock.advance(20)
    state = apply(state, clock, "nudge").state
    state = answer_question(begin_question(state, clock), clock)
    before = state
    started = reply_event(state, clock, "reply_started")
    assert started.accepted
    state = started.state
    assert state.stage == "speaking" and state.output_kind == "reply"
    assert state.reply_from_stage == "answered"
    assert state.turn_id == before.turn_id + 1
    assert state.current_item_id == before.current_item_id and state.position == before.position
    assert state.asked_item_ids == before.asked_item_ids
    assert state.completed_item_ids == before.completed_item_ids
    assert (state.follow_up_count, state.nudge_count) == (1, 1)
    assert state.active_elapsed_seconds == before.active_elapsed_seconds
    assert started.effects == ()
    clock.advance(3)
    finished = reply_event(state, clock, "reply_finished")
    assert finished.accepted
    assert finished.state.stage == "answered" and finished.state.output_kind == "reply"
    assert finished.state.reply_from_stage is None
    assert finished.state.active_elapsed_seconds == before.active_elapsed_seconds + 3
    assert finished.state.asked_item_ids == before.asked_item_ids
    assert finished.state.completed_item_ids == before.completed_item_ids
    assert (finished.state.follow_up_count, finished.state.nudge_count) == (1, 1)


def test_applicant_question_replies_allow_multiple_student_questions_without_new_item_ids() -> None:
    clock = FakeClock()
    state = answered_item("FIT-4", clock)
    initial_turn = state.answer_turn
    asked = state.asked_item_ids
    completed = state.completed_item_ids
    for _ in range(3):
        started = reply_event(state, clock, "reply_started")
        assert started.accepted
        finished = reply_event(started.state, clock, "reply_finished")
        assert finished.accepted
        state = finished.state
        assert state.block == "applicant_questions" and state.current_item_id == "FIT-4"
        assert state.stage == "waiting" and not state.answer_has_started
        assert state.silence_seconds == 0
        assert state.reply_from_stage is None
        assert state.asked_item_ids == asked and state.completed_item_ids == completed
        assert state.asked_item_ids.count("FIT-4") == state.completed_item_ids.count("FIT-4") == 1
        clock.advance(1)
        state = answer_question(state, clock)
    assert state.answer_turn == initial_turn + 3
    assert state.follow_up_count == 0 and state.nudge_count == 0


@pytest.mark.parametrize("completion", ["reply_finished", "reply_cancelled"])
@pytest.mark.parametrize("reopens", [False, True])
def test_applicant_coaching_and_fixed_lines_have_distinct_return_stages(
    completion: ActionKind,
    reopens: bool,
) -> None:
    clock = FakeClock()
    before = answered_item("FIT-4", clock)
    started = reply_event(before, clock, "reply_started", reply_reopens=reopens)
    assert started.accepted and started.state.reply_reopens is reopens
    finished = reply_event(started.state, clock, completion)
    assert finished.accepted
    assert finished.state.stage == ("waiting" if reopens else "answered")
    assert finished.state.reply_from_stage is None and not finished.state.reply_reopens
    assert finished.state.asked_item_ids == before.asked_item_ids
    assert finished.state.completed_item_ids == before.completed_item_ids
    assert finished.state.follow_up_count == before.follow_up_count
    assert finished.state.nudge_count == before.nudge_count
    assert finished.state.active_elapsed_seconds == before.active_elapsed_seconds
    if not reopens:
        advanced = apply(finished.state, clock, "next_question")
        assert advanced.accepted and advanced.state.block == "close"


@pytest.mark.parametrize("completion", ["reply_finished", "reply_cancelled"])
def test_fixed_reply_during_listening_preserves_silence_while_active_time_continues(
    completion: ActionKind,
) -> None:
    clock = FakeClock()
    state = begin_question(make_state(clock), clock)
    state = apply(state, clock, "question_finished").state
    clock.advance(10)
    state = apply(state, clock, "tick").state
    before = state
    started = reply_event(state, clock, "reply_started", reply_reopens=False)
    assert started.accepted
    assert started.state.reply_from_stage == "waiting"
    clock.advance(5)
    finished = reply_event(started.state, clock, completion)
    assert finished.accepted
    assert finished.state.stage == "waiting"
    assert finished.state.silence_seconds == 10
    assert finished.state.active_elapsed_seconds == 15
    assert finished.state.asked_item_ids == before.asked_item_ids
    assert finished.state.completed_item_ids == before.completed_item_ids
    assert finished.state.follow_up_count == before.follow_up_count
    assert finished.state.nudge_count == before.nudge_count
    assert finished.state.reply_from_stage is None and not finished.state.reply_reopens


@pytest.mark.parametrize("invalid", [1, "true", None])
def test_reply_reopening_option_is_a_strict_boolean(invalid: object) -> None:
    clock = FakeClock()
    state = answered_item("PROF-1", clock)
    rejected = reply_event(state, clock, "reply_started", reply_reopens=cast(bool, invalid))
    assert not rejected.accepted and rejected.reason == "invalid_action"
    assert rejected.state.current_item_id == state.current_item_id
    assert rejected.state.stage == state.stage
    assert rejected.state.reply_from_stage is None


@pytest.mark.parametrize("item_id", ["PROF-1", "FIT-4"])
def test_interrupted_reply_can_be_canceled_without_new_evidence(item_id: str) -> None:
    clock = FakeClock()
    before = answered_item(item_id, clock)
    state = reply_event(before, clock, "reply_started").state
    state = apply(state, clock, "interrupted").state
    assert state.stage == "interrupted" and state.reply_from_stage == "answered"
    canceled = reply_event(state, clock, "reply_cancelled")
    assert canceled.accepted
    state = canceled.state
    assert state.stage == ("waiting" if item_id == "FIT-4" else "answered")
    assert state.reply_from_stage is None
    assert state.asked_item_ids == before.asked_item_ids
    assert state.completed_item_ids == before.completed_item_ids
    assert state.follow_up_count == before.follow_up_count
    assert state.nudge_count == before.nudge_count


def test_student_interruption_invalidates_late_reply_cleanup_and_ack_eligibility() -> None:
    clock = FakeClock()
    state = answered_item("FIT-4", clock)
    state = reply_event(state, clock, "reply_started").state
    state = apply(state, clock, "interrupted").state
    state = apply(state, clock, "answer_started", source="student").state
    assert state.stage == "answering" and state.reply_from_stage is None
    for kind in ("reply_finished", "reply_cancelled"):
        late = reply_event(state, clock, kind)
        assert not late.accepted
        assert late.state.stage == "answering"
        assert late.state.reply_from_stage is None
    state = apply(state, clock, "answer_finished", source="student").state
    assert state.stage == "answered" and state.output_kind == "reply"
    ack = apply(state, clock, "acknowledge", phrase_id=0)
    assert not ack.accepted


def test_false_interruption_resumes_same_reply_without_question_completion() -> None:
    clock = FakeClock()
    before = answered_item("PROF-1", clock)
    state = reply_event(before, clock, "reply_started").state
    token = state.turn_id
    state = apply(state, clock, "false_interruption").state
    clock.advance(2)
    resumed = apply(state, clock, "output_resumed")
    assert resumed.accepted
    assert resumed.state.reply_from_stage == "answered" and resumed.state.turn_id == token
    finished = reply_event(resumed.state, clock, "reply_finished")
    assert finished.accepted and finished.state.stage == "answered"
    assert finished.state.completed_item_ids == before.completed_item_ids


def test_generic_output_cancellation_retains_reply_context_until_cleanup() -> None:
    clock = FakeClock()
    before = answered_item("PROF-1", clock)
    state = reply_event(before, clock, "reply_started").state
    state = apply(state, clock, "output_cancelled").state
    assert state.stage == "cancelled" and state.reply_from_stage == "answered"
    rejected_finish = reply_event(state, clock, "reply_finished")
    assert not rejected_finish.accepted
    canceled = reply_event(state, clock, "reply_cancelled")
    assert canceled.accepted and canceled.state.stage == "answered"
    assert canceled.state.reply_from_stage is None
    assert canceled.state.completed_item_ids == before.completed_item_ids


@pytest.mark.parametrize("item_id", ["PROF-1", "FIT-4"])
@pytest.mark.parametrize("suspend", ["pause", "disconnect"])
@pytest.mark.parametrize("completion", ["reply_finished", "reply_cancelled"])
def test_trusted_reply_cleanup_remains_allowed_during_suspension(
    item_id: str,
    suspend: ActionKind,
    completion: ActionKind,
) -> None:
    clock = FakeClock()
    before = answered_item(item_id, clock)
    state = reply_event(before, clock, "reply_started").state
    state = apply(state, clock, suspend).state
    active = state.active_elapsed_seconds
    clock.advance(10)
    cleanup = reply_event(state, clock, completion)
    assert cleanup.accepted
    state = cleanup.state
    assert state.paused if suspend == "pause" else state.disconnected
    assert state.active_elapsed_seconds == active
    assert state.silence_seconds == 0 and state.reply_from_stage is None
    assert state.stage == ("waiting" if item_id == "FIT-4" else "answered")
    assert state.completed_item_ids == before.completed_item_ids
    assert state.asked_item_ids == before.asked_item_ids
    duplicate = reply_event(state, clock, completion)
    assert not duplicate.accepted


@pytest.mark.parametrize("completion", ["reply_finished", "reply_cancelled"])
def test_confirmation_allows_old_reply_cleanup_but_not_new_speech(completion: ActionKind) -> None:
    clock = FakeClock()
    before = answered_item("PROF-1", clock)
    state = reply_event(before, clock, "reply_started").state
    state = apply(state, clock, "request_end", source="student").state
    cleanup = reply_event(state, clock, completion)
    assert cleanup.accepted and cleanup.state.end_confirmation_pending
    assert cleanup.state.completed_item_ids == before.completed_item_ids
    restarted = reply_event(cleanup.state, clock, "reply_started")
    assert not restarted.accepted and restarted.reason == "confirmation_pending"


@pytest.mark.parametrize("source", ["model", "student"])
@pytest.mark.parametrize("kind", ["reply_started", "reply_finished", "reply_cancelled"])
def test_reply_events_require_trusted_playback_source(
    source: ActionSource, kind: ActionKind
) -> None:
    clock = FakeClock()
    state = answered_item("PROF-1", clock)
    if kind != "reply_started":
        state = reply_event(state, clock, "reply_started").state
    result = reply_event(state, clock, kind, source=source)
    assert not result.accepted and result.reason == "unauthorized"
    assert result.state == state


@pytest.mark.parametrize("stage", ["idle", "pending", "speaking", "waiting", "answering"])
def test_reply_cannot_start_without_an_answered_current_item(stage: str) -> None:
    clock = FakeClock()
    state = make_state(clock)
    if stage != "idle":
        state = apply(state, clock, "next_question").state
    if stage in ("speaking", "waiting", "answering"):
        state = begin_question(state, clock)
    if stage in ("waiting", "answering"):
        state = apply(state, clock, "question_finished").state
    if stage == "answering":
        state = apply(state, clock, "answer_started", source="student").state
    assert state.stage == stage
    result = reply_event(state, clock, "reply_started")
    assert not result.accepted
    assert result.state == state


@pytest.mark.parametrize("control", ["pause", "disconnect", "request_end"])
def test_reply_start_respects_suspension_and_pending_confirmation(control: ActionKind) -> None:
    clock = FakeClock()
    state = answered_item("PROF-1", clock)
    state = apply(state, clock, control).state
    result = reply_event(state, clock, "reply_started")
    assert not result.accepted
    assert result.state == state


def test_expired_applicant_budget_rejects_reply_start_and_allows_code_owned_next() -> None:
    clock = FakeClock()
    state = answered_item("FIT-4", clock)
    clock.advance(state.block_remaining_seconds)
    refused = reply_event(state, clock, "reply_started")
    assert not refused.accepted and refused.state.block_remaining_seconds == 0
    advanced = apply(refused.state, clock, "next_question")
    assert advanced.accepted and advanced.state.block == "close"


@pytest.mark.parametrize("item_id", ["PROF-1", "CV-1"])
def test_expired_optional_block_rejects_auxiliary_reply(item_id: str) -> None:
    clock = FakeClock()
    state = answered_item(item_id, clock)
    clock.advance(state.block_remaining_seconds)
    refused = reply_event(state, clock, "reply_started")
    assert not refused.accepted
    assert refused.state.block_remaining_seconds == 0
    advanced = apply(refused.state, clock, "next_question")
    assert advanced.accepted and advanced.state.block != state.block


def test_wind_down_rejects_old_application_reply_before_its_budget_expires() -> None:
    clock = FakeClock()
    state = answered_item("PROF-1", clock)
    clock.advance(850)
    state = apply(state, clock, "next_question").state
    state = answer_question(begin_question(state, clock), clock)
    assert state.block == "application" and state.block_remaining_seconds == 180
    clock.advance(50)
    refused = reply_event(state, clock, "reply_started")
    assert refused.state.wind_down and refused.state.block_remaining_seconds == 130
    assert not refused.accepted
    advanced = apply(refused.state, clock, "next_question")
    assert advanced.accepted and advanced.state.block == "fit"


def test_wind_down_rejects_auxiliary_opening_reply() -> None:
    clock = FakeClock()
    state = answered_item("COMM-1", clock)
    clock.advance(900)
    refused = reply_event(state, clock, "reply_started")
    assert refused.state.wind_down
    assert not refused.accepted
    advanced = apply(refused.state, clock, "next_question")
    assert advanced.accepted and advanced.state.block == "fit"


def test_reply_finishing_after_applicant_budget_can_advance_without_a_fabricated_answer() -> None:
    clock = FakeClock()
    before = answered_item("FIT-4", clock)
    state = reply_event(before, clock, "reply_started").state
    clock.advance(state.block_remaining_seconds)
    finished = reply_event(state, clock, "reply_finished")
    assert finished.accepted and finished.state.stage == "waiting"
    assert finished.state.completed_item_ids == before.completed_item_ids
    refused = reply_event(finished.state, clock, "reply_started")
    assert not refused.accepted
    advanced = apply(refused.state, clock, "next_question")
    assert advanced.accepted and advanced.state.block == "close"
    assert advanced.state.completed_item_ids == before.completed_item_ids
    assert advanced.state.reply_from_stage is None


def test_expired_unanswered_initial_applicant_question_is_not_skipped_as_an_auxiliary_reply() -> (
    None
):
    clock = FakeClock()
    state = answered_item("FIT-3", clock)
    state = begin_question(apply(state, clock, "next_question").state, clock)
    state = apply(state, clock, "question_finished").state
    assert state.current_item_id == "FIT-4" and "FIT-4" not in state.completed_item_ids
    clock.advance(state.block_remaining_seconds)
    skipped = apply(state, clock, "next_question")
    assert not skipped.accepted
    assert skipped.state.block == "applicant_questions"
    assert "FIT-4" not in skipped.state.completed_item_ids


def test_new_reply_token_rejects_stale_question_and_reply_callbacks() -> None:
    clock = FakeClock()
    before = answered_item("PROF-1", clock)
    started = reply_event(before, clock, "reply_started")
    state = started.state
    old_question = apply(state, clock, "question_finished", turn_id=before.turn_id)
    assert not old_question.accepted and old_question.reason == "stale_action"
    wrong_item = reply_event(state, clock, "reply_finished", item_id="FIT-4")
    assert not wrong_item.accepted and wrong_item.reason == "stale_action"
    state = reply_event(state, clock, "reply_finished").state
    newer = reply_event(state, clock, "reply_started").state
    late_reply = reply_event(newer, clock, "reply_cancelled", turn_id=state.turn_id)
    assert not late_reply.accepted and late_reply.reason == "stale_action"
    assert late_reply.state.stage == "speaking"


@pytest.mark.parametrize("kind", ["question_started", "question_finished"])
def test_question_delivery_events_cannot_complete_an_auxiliary_reply(kind: ActionKind) -> None:
    clock = FakeClock()
    before = answered_item("PROF-1", clock)
    state = reply_event(before, clock, "reply_started").state
    wrong = apply(state, clock, kind)
    assert not wrong.accepted
    assert wrong.state.stage == "speaking" and wrong.state.reply_from_stage == "answered"
    assert wrong.state.asked_item_ids == before.asked_item_ids
    pending_reply = replace(state, stage="pending")
    assert not apply(pending_reply, clock, "question_started").accepted


def test_new_question_and_ending_clear_pending_reply_context() -> None:
    clock = FakeClock()
    state = answered_item("PROF-1", clock)
    state = reply_event(state, clock, "reply_started").state
    state = apply(state, clock, "interrupted").state
    repeated = apply(state, clock, "repeat")
    assert repeated.accepted
    assert repeated.state.reply_from_stage is None and repeated.state.output_kind == "repeat"
    finished = apply(state, clock, "technical_failure")
    assert finished.accepted and finished.state.reply_from_stage is None
    assert finished.state.end_reason == "error"
    terminal_cleanup = reply_event(finished.state, clock, "reply_cancelled")
    assert not terminal_cleanup.accepted and terminal_cleanup.state is finished.state
