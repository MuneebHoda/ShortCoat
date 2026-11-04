"""Exact fake-clock boundaries; no sleep, transport, content or real devices."""

from random import Random
from typing import Literal, cast

import pytest
from matchwise_agent.state import Action, ActionKind, StateError, transition
from state_fixtures import (
    FakeClock,
    answer_question,
    apply,
    begin_question,
    finish_question,
    make_state,
)


def test_initial_time_is_relative_to_the_injected_clock() -> None:
    clock = FakeClock(123_456.0)
    state = make_state(clock)
    assert state.active_elapsed_seconds == 0
    assert state.block_elapsed_seconds == 0
    assert state.block_remaining_seconds == 120
    clock.advance(12.345)
    state = apply(state, clock, "tick").state
    assert state.active_elapsed_seconds == 12.345
    assert state.block_elapsed_seconds == 12.345
    assert state.block_remaining_seconds == 107.655


def test_nudge_waits_for_finished_question_then_exact_twenty_seconds() -> None:
    clock = FakeClock()
    state = begin_question(make_state(clock), clock)
    clock.advance(60)
    state = apply(state, clock, "tick").state
    assert not state.nudge_due
    assert state.silence_seconds == 0
    state = finish_question(state, clock)
    clock.advance(19.999)
    rejected = apply(state, clock, "nudge")
    assert not rejected.accepted
    assert rejected.state.nudge_count == 0
    assert rejected.state.silence_seconds == 19.999
    clock.advance(0.001)
    state = apply(rejected.state, clock, "tick").state
    assert state.silence_seconds == 20
    assert state.nudge_due
    nudged = apply(state, clock, "nudge")
    assert nudged.accepted
    assert nudged.state.nudge_count == 1
    assert nudged.state.silence_seconds == 0
    assert not nudged.state.nudge_due


def test_second_nudge_waits_for_new_finished_output_and_exposes_move_on() -> None:
    clock = FakeClock()
    state = finish_question(begin_question(make_state(clock), clock), clock)
    for count in (1, 2):
        clock.advance(20)
        state = apply(state, clock, "nudge").state
        assert state.nudge_count == count
        assert not apply(state, clock, "nudge").accepted
        state = begin_question(state, clock)
        clock.advance(7)
        state = apply(state, clock, "tick").state
        assert state.silence_seconds == 0
        state = finish_question(state, clock)
    assert state.move_on_available
    clock.advance(20)
    third = apply(state, clock, "nudge")
    assert not third.accepted
    assert third.state.nudge_count == 2
    assert not third.state.nudge_due
    assert third.state.move_on_available


def test_answer_beginning_stops_silence_without_marking_completion() -> None:
    clock = FakeClock()
    state = finish_question(begin_question(make_state(clock), clock), clock)
    clock.advance(19.999)
    state = apply(state, clock, "answer_started", source="student").state
    clock.advance(100)
    state = apply(state, clock, "tick").state
    assert not state.nudge_due
    assert state.current_item_id not in state.completed_item_ids
    state = apply(state, clock, "answer_finished", source="student").state
    assert state.current_item_id in state.completed_item_ids
    assert not state.nudge_due


def test_red_flag_nudge_delivery_does_not_reask_or_deadlock_the_question() -> None:
    clock = FakeClock()
    state = make_state(clock, red_flag_id="RF-GAP")
    for _ in range(20):
        state = finish_question(begin_question(state, clock), clock)
        if state.current_item_id == "RF-GAP":
            break
        state = answer_question(state, clock)
    else:
        pytest.fail("Synthetic red-flag question was not reached")
    assert state.red_flag_asked
    for count in (1, 2):
        clock.advance(20)
        requested = apply(state, clock, "nudge")
        assert requested.accepted
        state = begin_question(requested.state, clock)
        state = finish_question(state, clock)
        assert state.nudge_count == count
        assert state.red_flag_asked
        assert state.asked_item_ids.count("RF-GAP") == 1
        assert "RF-GAP" not in state.completed_item_ids
    assert state.move_on_available


def test_mute_suspends_only_silence_not_active_or_block_time() -> None:
    clock = FakeClock()
    state = finish_question(begin_question(make_state(clock), clock), clock)
    clock.advance(10)
    state = apply(state, clock, "mute").state
    clock.advance(45)
    state = apply(state, clock, "tick").state
    assert state.muted
    assert state.silence_seconds == 10
    assert state.active_elapsed_seconds == 55
    assert state.block_elapsed_seconds == 55
    assert not state.nudge_due
    state = apply(state, clock, "unmute").state
    clock.advance(10)
    state = apply(state, clock, "tick").state
    assert state.silence_seconds == 20
    assert state.active_elapsed_seconds == 65
    assert state.nudge_due


def test_pause_suspends_active_and_silence_time_then_resumes_exactly() -> None:
    clock = FakeClock()
    state = finish_question(begin_question(make_state(clock), clock), clock)
    clock.advance(10)
    state = apply(state, clock, "pause").state
    clock.advance(299.999)
    state = apply(state, clock, "tick").state
    assert state.paused
    assert state.active_elapsed_seconds == state.silence_seconds == 10
    assert state.block_elapsed_seconds == 10
    resumed = apply(state, clock, "resume")
    assert resumed.accepted
    clock.advance(10)
    state = apply(resumed.state, clock, "tick").state
    assert state.active_elapsed_seconds == state.silence_seconds == 20
    assert state.nudge_due


@pytest.mark.parametrize("action", ["tick", "resume"])
def test_five_minute_pause_timeout_precedes_action_at_boundary(action: str) -> None:
    clock = FakeClock()
    state = apply(make_state(clock), clock, "pause").state
    clock.advance(300)
    result = transition(state, Action(kind=cast(ActionKind, action), source="system"), clock=clock)
    assert result.state.phase == "ended"
    assert result.state.end_reason == "user_ended"
    assert result.state.active_elapsed_seconds == 0


def test_duplicate_pause_does_not_restart_its_wall_timeout() -> None:
    clock = FakeClock()
    state = apply(make_state(clock), clock, "pause").state
    clock.advance(299)
    duplicate = apply(state, clock, "pause")
    assert not duplicate.accepted
    clock.advance(1)
    state = apply(duplicate.state, clock, "tick").state
    assert state.end_reason == "user_ended"
    assert state.active_elapsed_seconds == 0


def test_reconnect_just_before_two_minutes_restores_remaining_silence() -> None:
    clock = FakeClock()
    state = finish_question(begin_question(make_state(clock), clock), clock)
    clock.advance(10)
    state = apply(state, clock, "disconnect").state
    clock.advance(119.999)
    state = apply(state, clock, "tick").state
    assert state.disconnected
    assert state.active_elapsed_seconds == state.silence_seconds == 10
    assert not state.nudge_due
    result = apply(state, clock, "reconnect")
    assert result.accepted
    assert not result.state.disconnected
    clock.advance(10)
    state = apply(result.state, clock, "tick").state
    assert state.active_elapsed_seconds == state.silence_seconds == 20
    assert state.nudge_due


@pytest.mark.parametrize("action", ["tick", "reconnect"])
def test_reconnect_at_exact_timeout_cannot_restore_ended_session(action: str) -> None:
    clock = FakeClock()
    state = apply(make_state(clock), clock, "disconnect").state
    clock.advance(120)
    result = transition(state, Action(kind=cast(ActionKind, action), source="system"), clock=clock)
    assert result.state.phase == "ended"
    assert result.state.end_reason == "error"
    assert result.state.error_code == "client_disconnected"
    assert result.state.active_elapsed_seconds == 0
    assert not apply(result.state, clock, "reconnect").accepted


def test_duplicate_disconnect_does_not_restart_timeout() -> None:
    clock = FakeClock()
    state = apply(make_state(clock), clock, "disconnect").state
    clock.advance(119)
    duplicate = apply(state, clock, "disconnect")
    assert not duplicate.accepted
    clock.advance(1)
    state = apply(duplicate.state, clock, "tick").state
    assert state.end_reason == "error"
    assert state.error_code == "client_disconnected"


def test_overlapping_pause_disconnect_intervals_are_counted_only_once() -> None:
    clock = FakeClock()
    state = make_state(clock)
    clock.advance(10)
    state = apply(state, clock, "pause").state
    clock.advance(20)
    state = apply(state, clock, "disconnect").state
    clock.advance(30)
    state = apply(state, clock, "resume").state
    assert not state.paused
    assert state.disconnected
    assert state.active_elapsed_seconds == 10
    clock.advance(40)
    state = apply(state, clock, "reconnect").state
    assert state.active_elapsed_seconds == 10
    clock.advance(15)
    state = apply(state, clock, "tick").state
    assert state.active_elapsed_seconds == 25
    assert state.block_elapsed_seconds == 25


@pytest.mark.parametrize("suspend,resume", [("pause", "resume"), ("disconnect", "reconnect")])
def test_trusted_output_cancellation_is_recorded_during_suspension(
    suspend: ActionKind, resume: ActionKind
) -> None:
    clock = FakeClock()
    state = begin_question(make_state(clock), clock)
    state = apply(state, clock, suspend).state
    clock.advance(10)
    cancelled = apply(state, clock, "output_cancelled")
    assert cancelled.accepted
    assert cancelled.state.stage == "cancelled"
    assert cancelled.state.active_elapsed_seconds == 0
    assert cancelled.state.completed_item_ids == ()
    resumed = apply(cancelled.state, clock, resume)
    assert resumed.accepted
    assert (
        any(effect.kind == "repeat_needed" for effect in resumed.effects) or suspend == "disconnect"
    )
    repeated = apply(resumed.state, clock, "repeat")
    assert repeated.accepted
    assert repeated.state.follow_up_count == 0
    assert repeated.state.nudge_count == 0


@pytest.mark.parametrize("suspend,resume", [("pause", "resume"), ("disconnect", "reconnect")])
def test_trusted_output_finish_during_suspension_does_not_count_silence(
    suspend: ActionKind, resume: ActionKind
) -> None:
    clock = FakeClock()
    state = begin_question(make_state(clock), clock)
    state = apply(state, clock, suspend).state
    clock.advance(10)
    finished = apply(state, clock, "question_finished")
    assert finished.accepted
    assert finished.state.stage == "waiting"
    assert finished.state.completed_item_ids == ()
    clock.advance(20)
    state = apply(finished.state, clock, "tick").state
    assert state.active_elapsed_seconds == state.silence_seconds == 0
    assert not state.nudge_due
    state = apply(state, clock, resume).state
    clock.advance(20)
    state = apply(state, clock, "tick").state
    assert state.active_elapsed_seconds == state.silence_seconds == 20
    assert state.nudge_due


@pytest.mark.parametrize(
    "disconnect_at,expected_reason,expected_code",
    [
        (100, "error", "client_disconnected"),
        (180, "error", "client_disconnected"),
        (200, "user_ended", None),
    ],
)
def test_earliest_overlapping_wall_timeout_wins_with_disconnect_tie_break(
    disconnect_at: int, expected_reason: str, expected_code: str | None
) -> None:
    clock = FakeClock()
    state = apply(make_state(clock), clock, "pause").state
    clock.advance(disconnect_at)
    state = apply(state, clock, "disconnect").state
    clock.advance(500)
    state = apply(state, clock, "tick").state
    assert state.end_reason == expected_reason
    assert state.error_code == expected_code
    assert state.active_elapsed_seconds == 0


def test_mute_pause_flags_are_independent() -> None:
    clock = FakeClock()
    state = apply(make_state(clock), clock, "mute").state
    state = apply(state, clock, "pause").state
    clock.advance(5)
    state = apply(state, clock, "resume").state
    assert state.muted
    assert not state.paused
    clock.advance(5)
    state = apply(state, clock, "tick").state
    assert state.active_elapsed_seconds == 5
    state = apply(state, clock, "pause").state
    state = apply(state, clock, "unmute").state
    clock.advance(5)
    state = apply(state, clock, "tick").state
    assert state.paused
    assert not state.muted
    assert state.active_elapsed_seconds == 5


@pytest.mark.parametrize("target_minutes", [15, 30])
def test_target_closing_warning_and_hard_stop_boundaries(target_minutes: Literal[15, 30]) -> None:
    clock = FakeClock()
    state = make_state(clock, target_minutes)
    target = target_minutes * 60
    hard = target * 2
    clock.advance(target - 0.001)
    state = apply(state, clock, "tick").state
    assert not state.wind_down
    assert state.phase == "open"
    clock.advance(0.001)
    state = apply(state, clock, "tick").state
    assert state.wind_down
    assert state.phase == "wind_down"
    assert state.active_elapsed_seconds == target
    assert not state.closing_due
    clock.advance(hard - 120 - target - 0.001)
    state = apply(state, clock, "tick").state
    assert not state.closing_due
    clock.advance(0.001)
    state = apply(state, clock, "tick").state
    assert state.closing_due
    assert state.end_reason is None
    clock.advance(119.999)
    state = apply(state, clock, "tick").state
    assert state.end_reason is None
    clock.advance(0.001)
    state = apply(state, clock, "tick").state
    assert state.phase == "ended"
    assert state.end_reason == "hard_stop"
    assert state.active_elapsed_seconds == hard


def test_pause_shifts_hard_stop_by_wall_time_without_changing_active_limit() -> None:
    clock = FakeClock()
    state = make_state(clock)
    clock.advance(1799)
    state = apply(state, clock, "pause").state
    clock.advance(200)
    state = apply(state, clock, "tick").state
    assert state.active_elapsed_seconds == 1799
    assert state.end_reason is None
    assert clock.value > 1800
    state = apply(state, clock, "resume").state
    clock.advance(1)
    state = apply(state, clock, "tick").state
    assert state.end_reason == "hard_stop"
    assert state.active_elapsed_seconds == 1800


def test_late_tick_clamps_elapsed_at_the_actual_hard_stop() -> None:
    clock = FakeClock()
    state = make_state(clock)
    clock.advance(10_000)
    state = apply(state, clock, "tick").state
    assert state.end_reason == "hard_stop"
    assert state.active_elapsed_seconds == 1800


def test_terminal_state_does_not_consume_clock_or_change_after_elapsed_time() -> None:
    clock = FakeClock()
    state = make_state(clock)
    clock.advance(1800)
    state = apply(state, clock, "tick").state

    class ForbiddenClock:
        def now(self) -> float:
            raise AssertionError("An ended session must not read a new clock value")

    result = transition(state, Action(kind="tick", source="system"), clock=ForbiddenClock())
    assert result.state is state
    assert not result.accepted


def test_multiple_pause_reconnect_cycles_preserve_exact_active_accounting() -> None:
    for seed in range(100):
        rng = Random(seed)
        clock = FakeClock()
        state = make_state(clock)
        expected_milliseconds = 0
        for _ in range(8):
            active_ms = rng.randint(1, 9999)
            clock.advance(active_ms / 1000)
            expected_milliseconds += active_ms
            state = apply(state, clock, "pause").state
            clock.advance(rng.randint(1, 20))
            state = apply(state, clock, "disconnect").state
            clock.advance(rng.randint(1, 20))
            state = apply(state, clock, "resume").state
            clock.advance(rng.randint(1, 50))
            state = apply(state, clock, "reconnect").state
            assert state.active_elapsed_seconds == expected_milliseconds / 1000
            assert state.block_elapsed_seconds == expected_milliseconds / 1000
            assert state.end_reason is None


@pytest.mark.parametrize(
    "value",
    [
        -1.0,
        float("nan"),
        float("inf"),
        True,
        "SYNTHETIC_PRIVATE_CLOCK",
        pytest.param(10**1000, id="huge-integer"),
    ],
)
def test_invalid_clock_values_produce_a_safe_error(value: object) -> None:
    class InvalidClock:
        def now(self) -> float:
            return cast(float, value)

    with pytest.raises(StateError) as caught:
        make_state(cast(FakeClock, InvalidClock()))
    assert caught.value.code == "invalid_clock"
    assert "SYNTHETIC_PRIVATE_CLOCK" not in str(caught.value)


def test_backwards_clock_is_rejected_without_mutating_previous_state() -> None:
    clock = FakeClock(10)
    state = make_state(clock)
    clock.value = 9
    with pytest.raises(StateError) as caught:
        apply(state, clock, "tick")
    assert caught.value.code == "invalid_clock"
    assert state.active_elapsed_seconds == 0
    assert state.end_reason is None


def test_clock_exception_is_replaced_without_private_error_text() -> None:
    class FailingClock:
        def now(self) -> float:
            raise RuntimeError("SYNTHETIC_PRIVATE_CLOCK_ERROR")

    with pytest.raises(StateError) as caught:
        make_state(cast(FakeClock, FailingClock()))
    assert caught.value.code == "invalid_clock"
    assert "SYNTHETIC_PRIVATE_CLOCK_ERROR" not in str(caught.value)
    assert caught.value.__cause__ is None
