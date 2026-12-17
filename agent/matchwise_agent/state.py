"""Pure ID-only interview transitions; no speech, applicant content, I/O or timers.

Call transition on events/ticks using one injected monotonic clock. Effects are
instructions for later #34/#38 orchestration, not vendor calls or heartbeats.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from math import isfinite
from re import fullmatch
from typing import Literal, Protocol, cast, get_args

from matchwise_core.instructions.models import BlockBudget
from matchwise_core.selection import ScriptedItem, SelectionResult, ShortlistResult

ActionKind = Literal[
    "tick",
    "next_question",
    "question_started",
    "question_finished",
    "reply_started",
    "reply_finished",
    "reply_cancelled",
    "answer_started",
    "answer_finished",
    "follow_up",
    "nudge",
    "repeat",
    "interrupted",
    "false_interruption",
    "output_resumed",
    "output_cancelled",
    "pause",
    "resume",
    "mute",
    "unmute",
    "disconnect",
    "reconnect",
    "request_end",
    "confirm_end",
    "cancel_end",
    "close",
    "technical_failure",
    "acknowledge",
    "malformed",
]
ActionSource = Literal["system", "student", "model"]
Block = Literal["open", "competency", "application", "fit", "applicant_questions", "close", "ended"]
Phase = Block | Literal["wind_down"]
Stage = Literal[
    "idle", "pending", "speaking", "waiting", "answering", "answered", "interrupted", "cancelled"
]
EndReason = Literal["completed", "user_ended", "hard_stop", "error"]
ErrorCode = Literal["client_disconnected", "technical_failure"]
OutputKind = Literal["main", "follow_up", "nudge", "repeat", "reply"]
EffectKind = Literal[
    "ask_question",
    "ask_follow_up",
    "nudge",
    "repeat_question",
    "stop_output",
    "resume_output",
    "repeat_needed",
    "phase_changed",
    "close_ready",
    "wind_down",
    "close_warmly",
    "hard_stop_closing",
    "offer_move_on",
    "confirm_end",
    "ended",
    "pause",
    "resume",
    "fallback_next",
]
Rejection = Literal[
    "ended",
    "invalid_action",
    "stale_action",
    "unauthorized",
    "duplicate",
    "not_paused",
    "not_disconnected",
    "confirmation_required",
    "confirmation_pending",
    "not_ready",
    "suspended",
    "not_pending",
    "red_flag_limit",
    "not_speaking",
    "not_answering",
]
_NS = 1_000_000_000
NO_ANSWER_SECONDS = 20
_ORDER: tuple[Block, ...] = (
    "open",
    "competency",
    "application",
    "fit",
    "applicant_questions",
    "close",
)
_V2_ORDER: tuple[Block, ...] = (
    "open",
    "fit",
    "competency",
    "application",
    "applicant_questions",
    "close",
)
_KINDS = frozenset(get_args(ActionKind))
_ITEM_ACTIONS = frozenset(
    (
        "next_question",
        "question_started",
        "question_finished",
        "reply_started",
        "reply_finished",
        "reply_cancelled",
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
    )
)
_SYSTEM_ACTIONS = frozenset(
    (
        "tick",
        "question_started",
        "question_finished",
        "reply_started",
        "reply_finished",
        "reply_cancelled",
        "interrupted",
        "false_interruption",
        "output_resumed",
        "output_cancelled",
        "disconnect",
        "reconnect",
        "technical_failure",
        "acknowledge",
    )
)


class Clock(Protocol):
    def now(self) -> float:
        """Monotonic seconds; no production clock is implicitly selected."""
        ...


class StateError(ValueError):
    def __init__(self, code: Literal["invalid_plan", "invalid_clock"]) -> None:
        self.code = code
        super().__init__(f"interview_state: {code}")


@dataclass(frozen=True, slots=True, repr=False)
class Action:
    kind: ActionKind
    item_id: str | None = None
    turn_id: int | None = None
    source: ActionSource = "model"
    typed: bool = False
    phrase_id: int | None = None
    # Coaching reopens applicant questions; fixed lines restore their prior state.
    reply_reopens: bool = True
    selected_item_id: str | None = None


@dataclass(frozen=True, slots=True)
class Effect:
    kind: EffectKind
    item_id: str | None = None
    turn_id: int | None = None


@dataclass(frozen=True, slots=True, repr=False)
class InterviewState:
    selection: SelectionResult
    budgets: BlockBudget
    target_minutes: Literal[15, 30]
    application_item_ids: tuple[str, ...]
    red_flag_id: str | None
    acknowledgment_count: int
    last_clock_ns: int
    block: Block = "open"
    block_started_active_ns: int = 0
    active_elapsed_ns: int = 0
    paused_at_ns: int | None = None
    disconnected_at_ns: int | None = None
    muted: bool = False
    position: int = -1
    current_item_id: str | None = None
    turn_id: int = 0
    stage: Stage = "idle"
    output_kind: OutputKind = "main"
    reply_from_stage: Stage | None = None
    reply_reopens: bool = False
    follow_up_count: int = 0
    nudge_count: int = 0
    silence_ns: int = 0
    # A voice edge can fall between heartbeats. None holds the timer during speech.
    silence_from_ns: int | None = 0
    answer_has_started: bool = False
    red_flag_asked: bool = False
    asked_item_ids: tuple[str, ...] = ()
    completed_item_ids: tuple[str, ...] = ()
    wind_down: bool = False
    closing_due: bool = False
    interrupted: bool = False
    false_interrupted_at_ns: int | None = None
    typed_answer: bool = False
    acknowledgment_played: bool = False
    answer_turn: int = 0
    last_acknowledgment_turn: int = -1
    used_acknowledgment_ids: tuple[int, ...] = ()
    end_confirmation_pending: bool = False
    invalid_action_count: int = 0
    end_reason: EndReason | None = None
    error_code: ErrorCode | None = None
    conversation_version: Literal["v1", "v2"] = "v1"
    shortlist_domains: tuple[tuple[str, tuple[str, ...]], ...] = ()
    optional_item_id: str | None = None
    reserved_item_ids: tuple[str, ...] = ()

    @property
    def covered_domains(self) -> tuple[str, ...]:
        return tuple(
            d for d, ids in self.shortlist_domains if any(i in self.asked_item_ids for i in ids)
        )

    @property
    def eligible_competency_ids(self) -> tuple[str, ...]:
        """Unreserved alternatives; only completed main playback establishes coverage."""
        pressure = self.wind_down or self.block_remaining_seconds <= 0
        minimum = 2 if self.target_minutes == 15 and pressure else len(self.shortlist_domains)
        if self.closing_due or len(self.covered_domains) >= minimum:
            return (
                (self.optional_item_id,)
                if (
                    not pressure
                    and not self.closing_due
                    and self.optional_item_id is not None
                    and self.optional_item_id not in self.reserved_item_ids
                )
                else ()
            )
        return tuple(
            i
            for domain, ids in self.shortlist_domains
            if domain not in self.covered_domains
            for i in ids
            if i not in self.reserved_item_ids
        )

    @property
    def phase(self) -> Phase:
        return (
            "wind_down" if self.wind_down and self.block not in ("close", "ended") else self.block
        )

    @property
    def paused(self) -> bool:
        return self.paused_at_ns is not None

    @property
    def disconnected(self) -> bool:
        return self.disconnected_at_ns is not None

    @property
    def active_elapsed_seconds(self) -> float:
        return self.active_elapsed_ns / _NS

    @property
    def block_elapsed_seconds(self) -> float:
        return (self.active_elapsed_ns - self.block_started_active_ns) / _NS

    @property
    def block_remaining_seconds(self) -> float:
        if self.block == "ended":
            return 0.0
        return max(
            0.0, cast(int, getattr(self.budgets, self.block)) * 60 - self.block_elapsed_seconds
        )

    @property
    def silence_seconds(self) -> float:
        return self.silence_ns / _NS

    @property
    def user_speaking(self) -> bool:
        return self.silence_from_ns is None

    def with_speech_activity(self, speaking: bool, *, clock: Clock) -> "InterviewState":
        """Restart quiet time independently of the interview clock and its pending effects."""
        return replace(self, silence_ns=0, silence_from_ns=None if speaking else _now(clock))

    @property
    def nudge_due(self) -> bool:
        return (
            self.stage == "waiting"
            and not self.user_speaking
            and not self.answer_has_started
            and self.nudge_count < 2
            and not self.paused
            and not self.muted
            and not self.disconnected
            and not self.end_confirmation_pending
            and self.silence_ns >= NO_ANSWER_SECONDS * _NS
        )

    @property
    def move_on_available(self) -> bool:
        return self.nudge_count == 2 and self.stage in ("waiting", "answered")

    @property
    def unasked_item_ids(self) -> tuple[str, ...]:
        return tuple(
            i for block in _order(self) for i in _items(self, block) if i not in self.asked_item_ids
        )

    @property
    def unasked_random_item_ids(self) -> tuple[str, ...]:
        return tuple(i for i in _items(self, "competency") if i not in self.asked_item_ids)


@dataclass(frozen=True, slots=True, repr=False)
class Transition:
    state: InterviewState
    accepted: bool
    effects: tuple[Effect, ...] = ()
    reason: Rejection | None = None


def _now(clock: Clock) -> int:
    try:
        value = clock.now()
        if type(value) not in (int, float) or value < 0 or not isfinite(value):
            raise ValueError
        return round(value * _NS)
    except Exception:
        raise StateError("invalid_clock") from None


def _identifier(value: object) -> bool:
    return isinstance(value, str) and bool(fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value))


def start_interview(
    selection: SelectionResult,
    budgets: BlockBudget,
    *,
    target_minutes: Literal[15, 30],
    clock: Clock,
    application_item_ids: Sequence[str] = (),
    red_flag_id: str | None = None,
    approved_red_flag_ids: Collection[str] = (),
    acknowledgment_count: int = 0,
    conversation_version: Literal["v1", "v2"] = "v1",
    shortlists: ShortlistResult | None = None,
) -> InterviewState:
    """Consume #5 IDs and pack.blocks[str(target_minutes)] metadata only.

    Application IDs come from the future approved setup planner, never answer
    text. Pass red-flag IDs/acknowledgment count from validated core instructions.
    Event provenance is assigned by trusted orchestration, not by model output.
    """
    if (
        not isinstance(selection, SelectionResult)
        or not isinstance(budgets, BlockBudget)
        or type(target_minutes) is not int
        or target_minutes not in (15, 30)
        or isinstance(application_item_ids, (str, bytes))
        or not isinstance(application_item_ids, Sequence)
        or not 0 <= len(application_item_ids) <= 3
        or any(not _identifier(i) or i.startswith("RF-") for i in application_item_ids)
        or isinstance(approved_red_flag_ids, (str, bytes))
        or not isinstance(approved_red_flag_ids, Collection)
        or any(not _identifier(i) for i in approved_red_flag_ids)
        or (
            red_flag_id is not None
            and (not _identifier(red_flag_id) or red_flag_id not in approved_red_flag_ids)
        )
        or type(acknowledgment_count) is not int
        or acknowledgment_count < 0
    ):
        raise StateError("invalid_plan")
    try:
        if conversation_version not in ("v1", "v2") or (conversation_version == "v2") != (
            shortlists is not None
        ):
            raise ValueError
        domains: tuple[tuple[str, tuple[str, ...]], ...] = ()
        optional = None
        if shortlists is not None:
            expected = (
                ("PROF", "TEAM", "SELF")
                if target_minutes == 15
                else ("PROF", "TEAM", "SELF", "REAS", "LEAD")
            )
            domains = tuple((d.domain, tuple(i.id for i in d.items)) for d in shortlists.domains)
            offered = tuple(i for d in shortlists.domains for i in d.items)
            if shortlists.optional is not None:
                offered += (shortlists.optional,)
                optional = shortlists.optional.id
            if (
                tuple(d for d, _ in domains) != expected
                or any(not 2 <= len(ids) <= 3 for _, ids in domains)
                or any(
                    not isinstance(i, ScriptedItem)
                    or i.block != "competency"
                    or not _identifier(i.id)
                    for i in offered
                )
                or len({i.id for i in offered}) != len(offered)
            ):
                raise ValueError
        fixed = selection.fixed
        groups = (
            fixed.open,
            selection.random_item_ids,
            fixed.fit,
            fixed.fit_if_time,
            fixed.applicant_questions,
        )
        ids = tuple(i for group in groups for i in group) + tuple(application_item_ids)
        if red_flag_id is not None:
            ids += (red_flag_id,)
        if (
            any(not isinstance(group, tuple) for group in groups)
            or any(not _identifier(i) for i in ids)
            or len(set(ids)) != len(ids)
            or len(selection.random_item_ids) != 9
            or not fixed.open
            or not fixed.fit
            or not fixed.applicant_questions
            or sum(getattr(budgets, name) for name in type(budgets).model_fields) != target_minutes
            or (
                shortlists is not None
                and (
                    len(fixed.fit) != 2
                    or any(
                        i.id
                        in (
                            *fixed.open,
                            *fixed.fit,
                            *fixed.fit_if_time,
                            *fixed.applicant_questions,
                            *application_item_ids,
                        )
                        for i in offered
                    )
                )
            )
        ):
            raise ValueError
    except (AttributeError, TypeError, ValueError):
        raise StateError("invalid_plan") from None
    return InterviewState(
        selection,
        budgets,
        target_minutes,
        tuple(application_item_ids),
        red_flag_id,
        acknowledgment_count,
        _now(clock),
        conversation_version=conversation_version,
        shortlist_domains=domains,
        optional_item_id=optional,
    )


def _order(state: InterviewState) -> tuple[Block, ...]:
    return _V2_ORDER if state.conversation_version == "v2" else _ORDER


def _items(state: InterviewState, block: Block) -> tuple[str, ...]:
    fixed = state.selection.fixed
    match block:
        case "open":
            return fixed.open
        case "competency":
            if state.conversation_version == "v2":
                return tuple(i for _, ids in state.shortlist_domains for i in ids) + (
                    (state.optional_item_id,) if state.optional_item_id else ()
                )
            return state.selection.random_item_ids
        case "application":
            return state.application_item_ids + ((state.red_flag_id,) if state.red_flag_id else ())
        case "fit":
            if state.conversation_version == "v2":
                return fixed.fit[:2]
            return fixed.fit + fixed.fit_if_time
        case "applicant_questions":
            return fixed.applicant_questions
        case _:
            return ()


def _effect(kind: EffectKind, state: InterviewState) -> Effect:
    return Effect(kind, state.current_item_id, state.turn_id)


def _end(
    state: InterviewState, reason: EndReason, error: ErrorCode | None = None
) -> InterviewState:
    return replace(
        state,
        block="ended",
        stage="idle",
        end_reason=reason,
        error_code=error,
        false_interrupted_at_ns=None,
        end_confirmation_pending=False,
        reply_from_stage=None,
        reply_reopens=False,
    )


def _advance_time(state: InterviewState, now: int) -> tuple[InterviewState, tuple[Effect, ...]]:
    if now < state.last_clock_ns:
        raise StateError("invalid_clock")
    deadlines: list[tuple[int, int, EndReason, ErrorCode | None]] = []
    if state.paused_at_ns is not None:
        deadlines.append((state.paused_at_ns + 300 * _NS, 1, "user_ended", None))
    if state.disconnected_at_ns is not None:
        deadlines.append((state.disconnected_at_ns + 120 * _NS, 0, "error", "client_disconnected"))
    running = not state.paused and not state.disconnected
    if running:
        deadlines.append(
            (
                state.last_clock_ns + state.target_minutes * 120 * _NS - state.active_elapsed_ns,
                2,
                "hard_stop",
                None,
            )
        )
    deadline = min(deadlines) if deadlines else None
    until = min(now, deadline[0]) if deadline else now
    delta = until - state.last_clock_ns
    waiting = (
        running
        and not state.muted
        and state.stage == "waiting"
        and not state.answer_has_started
        and not state.end_confirmation_pending
    )
    quiet_delta = 0
    if waiting and state.silence_from_ns is not None:
        quiet_delta = max(0, until - max(state.last_clock_ns, state.silence_from_ns))
    updated = replace(
        state,
        last_clock_ns=now,
        active_elapsed_ns=state.active_elapsed_ns + (delta if running else 0),
        silence_ns=state.silence_ns + quiet_delta,
    )
    if deadline is not None and deadline[0] <= now:
        ended = _end(updated, deadline[2], deadline[3])
        effects = (
            (Effect("hard_stop_closing"), Effect("ended"))
            if deadline[2] == "hard_stop"
            else (Effect("ended"),)
        )
        return ended, effects
    effects_list: list[Effect] = []
    if updated.active_elapsed_ns >= updated.target_minutes * 60 * _NS and not updated.wind_down:
        updated = replace(updated, wind_down=True)
        effects_list.append(Effect("wind_down"))
    if (
        updated.active_elapsed_ns >= (updated.target_minutes * 120 - 120) * _NS
        and not updated.closing_due
    ):
        updated = replace(updated, closing_due=True)
        effects_list.append(Effect("close_warmly"))
    return updated, tuple(effects_list)


def _schedule(state: InterviewState, item_id: str, kind: OutputKind) -> InterviewState:
    return replace(
        state,
        current_item_id=item_id,
        turn_id=state.turn_id + 1,
        stage="pending",
        output_kind=kind,
        silence_ns=0,
        answer_has_started=False,
        interrupted=False,
        false_interrupted_at_ns=None,
        reply_from_stage=None,
        reply_reopens=False,
    )


def _enter(state: InterviewState, block: Block) -> InterviewState:
    return replace(
        state,
        block=block,
        position=-1,
        current_item_id=None,
        stage="idle",
        block_started_active_ns=state.active_elapsed_ns,
        follow_up_count=0,
        nudge_count=0,
        silence_ns=0,
        answer_has_started=False,
        false_interrupted_at_ns=None,
        reply_from_stage=None,
        reply_reopens=False,
    )


def _next(
    state: InterviewState, selected: str | None = None
) -> tuple[InterviewState, tuple[Effect, ...], Rejection | None]:
    incoming = state
    if state.paused or state.disconnected:
        return state, (), "suspended"
    pacing = state.wind_down or (
        state.block in ("competency", "application") and state.block_remaining_seconds <= 0
    )
    if state.current_item_id is not None and not (
        state.stage == "answered"
        or state.move_on_available
        or (
            state.block == "applicant_questions"
            and state.stage == "waiting"
            and state.output_kind == "reply"
            and state.current_item_id in state.completed_item_ids
            and state.block_remaining_seconds <= 0
        )
        or (pacing and state.stage in ("waiting", "cancelled", "interrupted"))
        or (
            state.current_item_id == state.red_flag_id
            and state.red_flag_asked
            and state.stage in ("interrupted", "cancelled")
        )
    ):
        return state, (), "not_ready"
    effects: list[Effect] = []
    if state.stage == "interrupted":
        effects.append(_effect("stop_output", state))
    fixed = state.selection.fixed
    mandatory = (*fixed.open, *fixed.fit, *fixed.applicant_questions)
    if state.current_item_id in mandatory and state.current_item_id not in (
        state.reserved_item_ids if state.conversation_version == "v2" else state.asked_item_ids
    ):
        assert state.current_item_id is not None
        updated = _schedule(state, state.current_item_id, "main")
        return updated, (*effects, _effect("ask_question", updated)), None
    order = _order(state)
    for _ in order:
        if state.block == "close":
            return state, tuple(effects), "not_ready"
        items = _items(state, state.block)
        index = state.position + 1
        expired = state.block_remaining_seconds <= 0
        skip = state.block in ("competency", "application") and (expired or state.wind_down)
        if state.conversation_version == "v2" and state.block == "competency":
            items = state.eligible_competency_ids
            if selected is not None:
                if selected not in items:
                    return incoming, (), "unauthorized"
                items = (selected,)
            index, skip = 0, False
        elif selected is not None and items and index < len(items):
            return incoming, (), "unauthorized"
        if not skip:
            while index < len(items):
                item_id = items[index]
                if (
                    state.block == "fit"
                    and item_id in state.selection.fixed.fit_if_time
                    and (expired or state.wind_down)
                ):
                    index += 1
                    continue
                if item_id == state.red_flag_id and state.red_flag_asked:
                    index += 1
                    continue
                state = _schedule(
                    replace(state, position=index, follow_up_count=0, nudge_count=0),
                    item_id,
                    "main",
                )
                return state, (*effects, _effect("ask_question", state)), None
        block = order[order.index(state.block) + 1]
        state = _enter(state, block)
        effects.append(Effect("phase_changed"))
        if block == "close":
            return state, (*effects, Effect("close_ready")), None
    return state, tuple(effects), "not_ready"


def transition(state: InterviewState, action: object, *, clock: Clock) -> Transition:
    """Apply time first, then one scoped action. Never mutate the input state.

    Wall-time timeout precedence is earliest deadline, with disconnect winning
    exact ties. Nanosecond accounting makes the documented boundaries exact.
    A malformed model control is represented by a scoped 'malformed' action;
    arbitrary objects fail closed and expose fallback_next without executing it.
    Trusted reply events track auxiliary speech without asking another question.
    Use reply_reopens=False for fixed lines so listening silence stays suspended
    only during actual speech and an answered item remains ready to advance.
    """
    if state.end_reason is not None:
        return Transition(state, False, reason="ended")
    state, timed_effects = _advance_time(state, _now(clock))
    if state.end_reason is not None:
        return Transition(state, False, timed_effects, "ended")

    def result(
        updated: InterviewState = state,
        *,
        effects: tuple[Effect, ...] = (),
        reason: Rejection | None = None,
    ) -> Transition:
        return Transition(updated, reason is None, timed_effects + effects, reason)

    if (
        not isinstance(action, Action)
        or not isinstance(action.kind, str)
        or action.source not in ("system", "student", "model")
        or (action.item_id is not None and not isinstance(action.item_id, str))
        or (action.turn_id is not None and type(action.turn_id) is not int)
        or type(action.typed) is not bool
        or type(action.reply_reopens) is not bool
        or (action.phrase_id is not None and type(action.phrase_id) is not int)
        or (action.selected_item_id is not None and not _identifier(action.selected_item_id))
    ):
        return result(
            replace(state, invalid_action_count=state.invalid_action_count + 1),
            effects=(Effect("fallback_next"),),
            reason="invalid_action",
        )
    if action.kind not in _KINDS:
        action = replace(action, kind="malformed")
    if action.kind in _ITEM_ACTIONS and (
        action.item_id != state.current_item_id
        or (state.current_item_id is not None and action.turn_id != state.turn_id)
    ):
        return result(reason="stale_action")
    if action.kind in _SYSTEM_ACTIONS and action.source != "system":
        return result(reason="unauthorized")
    if action.selected_item_id is not None and (
        action.source != "system"
        or action.kind != "next_question"
        or state.conversation_version != "v2"
    ):
        return result(reason="unauthorized")
    if (
        action.kind
        in (
            "resume",
            "mute",
            "unmute",
            "cancel_end",
            "confirm_end",
            "answer_started",
            "answer_finished",
        )
        and action.source == "model"
    ):
        return result(reason="unauthorized")
    if (
        state.end_confirmation_pending
        and (action.kind in _ITEM_ACTIONS or action.kind == "close")
        and action.kind
        not in ("output_cancelled", "question_finished", "reply_finished", "reply_cancelled")
    ):
        if action.kind == "malformed":
            state = replace(state, invalid_action_count=state.invalid_action_count + 1)
        return result(state, reason="confirmation_pending")
    match action.kind:
        case "tick":
            return result()
        case "pause":
            if state.paused:
                return result(reason="duplicate")
            return result(
                replace(state, paused_at_ns=state.last_clock_ns), effects=(Effect("pause"),)
            )
        case "resume":
            if not state.paused:
                return result(reason="not_paused")
            effects: tuple[Effect, ...] = (Effect("resume"),)
            if state.current_item_id and state.stage in ("cancelled", "interrupted"):
                effects += (_effect("repeat_needed", state),)
            return result(replace(state, paused_at_ns=None), effects=effects)
        case "mute" | "unmute":
            muted = action.kind == "mute"
            if state.muted == muted:
                return result(reason="duplicate")
            return result(replace(state, muted=muted))
        case "disconnect":
            if state.disconnected:
                return result(reason="duplicate")
            return result(replace(state, disconnected_at_ns=state.last_clock_ns))
        case "reconnect":
            if not state.disconnected:
                return result(reason="not_disconnected")
            return result(replace(state, disconnected_at_ns=None))
        case "request_end":
            if state.end_confirmation_pending:
                return result(reason="duplicate")
            return result(
                replace(state, end_confirmation_pending=True), effects=(Effect("confirm_end"),)
            )
        case "confirm_end":
            if action.source != "student" or not state.end_confirmation_pending:
                return result(reason="confirmation_required")
            return result(_end(state, "user_ended"), effects=(Effect("ended"),))
        case "cancel_end":
            if not state.end_confirmation_pending:
                return result(reason="confirmation_required")
            return result(replace(state, end_confirmation_pending=False))
        case "technical_failure":
            return result(_end(state, "error", "technical_failure"), effects=(Effect("ended"),))
        case "close":
            if state.paused or state.disconnected or state.block != "close":
                return result(reason="not_ready")
            return result(_end(state, "completed"), effects=(Effect("ended"),))
        case "malformed":
            state = replace(state, invalid_action_count=state.invalid_action_count + 1)
            updated, effects, reason = _next(state)
            return result(updated, effects=(Effect("fallback_next"), *effects), reason=reason)
        case "next_question":
            updated, effects, reason = _next(state, action.selected_item_id)
            return result(updated, effects=effects, reason=reason)

    if state.current_item_id is None:
        return result(reason="not_ready")
    if (state.paused or state.disconnected) and action.kind not in (
        "output_cancelled",
        "question_finished",
        "reply_finished",
        "reply_cancelled",
    ):
        return result(reason="suspended")
    if (
        action.kind in ("follow_up", "nudge", "repeat")
        and state.stage in ("waiting", "answered", "cancelled", "interrupted")
        and (
            (state.block in ("competency", "application") and state.block_remaining_seconds <= 0)
            or (state.wind_down and state.block in ("open", "competency", "application"))
        )
    ):
        updated, effects, reason = _next(state)
        return result(updated, effects=effects, reason=reason)
    match action.kind:
        case "reply_started":
            if (
                state.stage != "answered"
                and not (state.stage == "waiting" and not action.reply_reopens)
                or (
                    state.block in ("competency", "application", "applicant_questions")
                    and state.block_remaining_seconds <= 0
                )
                or (state.wind_down and state.block in ("open", "competency", "application"))
            ):
                return result(reason="not_ready")
            return result(
                replace(
                    state,
                    turn_id=state.turn_id + 1,
                    stage="speaking",
                    output_kind="reply",
                    reply_from_stage=state.stage,
                    reply_reopens=action.reply_reopens,
                    interrupted=False,
                    false_interrupted_at_ns=None,
                )
            )
        case "reply_finished" | "reply_cancelled":
            allowed_stages = (
                ("speaking",)
                if action.kind == "reply_finished"
                else ("speaking", "interrupted", "cancelled")
            )
            if (
                state.output_kind != "reply"
                or state.reply_from_stage is None
                or state.stage not in allowed_stages
            ):
                return result(reason="not_ready")
            if state.block == "applicant_questions" and state.reply_reopens:
                return result(
                    replace(
                        state,
                        stage="waiting",
                        answer_has_started=False,
                        silence_ns=0,
                        reply_from_stage=None,
                        reply_reopens=False,
                        false_interrupted_at_ns=None,
                    )
                )
            return result(
                replace(
                    state,
                    stage=state.reply_from_stage,
                    reply_from_stage=None,
                    reply_reopens=False,
                    false_interrupted_at_ns=None,
                )
            )
        case "question_started":
            if state.stage != "pending" or state.output_kind == "reply":
                return result(reason="not_pending")
            item_id = state.current_item_id
            if (
                item_id == state.red_flag_id
                and state.red_flag_asked
                and state.output_kind != "nudge"
            ):
                return result(reason="red_flag_limit")
            asked = state.asked_item_ids
            if item_id not in asked and state.conversation_version == "v1":
                asked += (item_id,)
            return result(
                replace(
                    state,
                    stage="speaking",
                    asked_item_ids=asked,
                    reserved_item_ids=state.reserved_item_ids
                    + ((item_id,) if item_id not in state.reserved_item_ids else ()),
                    red_flag_asked=state.red_flag_asked or item_id == state.red_flag_id,
                )
            )
        case "question_finished":
            if state.stage != "speaking" or state.output_kind == "reply":
                return result(reason="not_speaking")
            effects = (
                (_effect("offer_move_on", state),)
                if state.nudge_count == 2 and not state.paused and not state.disconnected
                else ()
            )
            asked = state.asked_item_ids
            if (
                state.conversation_version == "v2"
                and state.output_kind in ("main", "repeat")
                and state.current_item_id not in asked
            ):
                asked += (state.current_item_id,)
            return result(
                replace(state, stage="waiting", silence_ns=0, asked_item_ids=asked), effects=effects
            )
        case "answer_started":
            if (
                state.stage != "waiting"
                and not (state.stage == "interrupted" and state.interrupted)
                or state.current_item_id
                not in (
                    state.reserved_item_ids
                    if state.conversation_version == "v2"
                    else state.asked_item_ids
                )
                or (state.muted and not action.typed)
            ):
                return result(reason="not_ready")
            return result(
                replace(
                    state,
                    stage="answering",
                    answer_has_started=True,
                    silence_ns=0,
                    typed_answer=action.typed,
                    acknowledgment_played=False,
                    reply_from_stage=None,
                    reply_reopens=False,
                )
            )
        case "answer_finished":
            if state.stage != "answering":
                return result(reason="not_answering")
            completed = state.completed_item_ids
            if state.current_item_id not in completed and (
                state.conversation_version == "v1" or state.current_item_id in state.asked_item_ids
            ):
                completed += (state.current_item_id,)
            return result(
                replace(
                    state,
                    stage="answered",
                    completed_item_ids=completed,
                    answer_turn=state.answer_turn + 1,
                )
            )
        case "follow_up":
            if state.stage != "answered":
                return result(reason="not_ready")
            if state.current_item_id == state.red_flag_id:
                return result(reason="red_flag_limit")
            if (
                state.follow_up_count == 2
                or (
                    state.block_remaining_seconds <= 0
                    and state.block in ("competency", "application")
                )
                or state.wind_down
            ):
                updated, effects, reason = _next(state)
                return result(updated, effects=effects, reason=reason)
            updated = _schedule(
                replace(state, follow_up_count=state.follow_up_count + 1),
                state.current_item_id,
                "follow_up",
            )
            return result(updated, effects=(_effect("ask_follow_up", updated),))
        case "nudge":
            if not state.nudge_due:
                return result(reason="not_ready")
            updated = _schedule(
                replace(state, nudge_count=state.nudge_count + 1), state.current_item_id, "nudge"
            )
            return result(updated, effects=(_effect("nudge", updated),))
        case "repeat":
            if state.stage not in ("waiting", "answered", "interrupted", "cancelled"):
                return result(reason="not_ready")
            if state.current_item_id == state.red_flag_id and state.red_flag_asked:
                return result(reason="red_flag_limit")
            updated = _schedule(state, state.current_item_id, "repeat")
            return result(updated, effects=(_effect("repeat_question", updated),))
        case "interrupted" | "false_interruption":
            if state.stage != "speaking":
                return result(reason="not_speaking")
            genuine = action.kind == "interrupted"
            return result(
                replace(
                    state,
                    stage="interrupted",
                    interrupted=genuine,
                    false_interrupted_at_ns=None if genuine else state.last_clock_ns,
                ),
                effects=(_effect("stop_output", state),),
            )
        case "output_resumed":
            if (
                state.stage != "interrupted"
                or state.false_interrupted_at_ns is None
                or state.last_clock_ns - state.false_interrupted_at_ns < 2 * _NS
            ):
                return result(reason="not_ready")
            return result(
                replace(state, stage="speaking", false_interrupted_at_ns=None),
                effects=(_effect("resume_output", state),),
            )
        case "output_cancelled":
            if state.stage not in ("pending", "speaking", "interrupted"):
                return result(reason="not_ready")
            return result(replace(state, stage="cancelled", false_interrupted_at_ns=None))
        case "acknowledge":
            if (
                state.stage != "answered"
                or state.output_kind != "main"
                or state.block == "open"
                or state.acknowledgment_played
                or state.last_acknowledgment_turn == state.answer_turn - 1
                or action.phrase_id is None
                or not 0 <= action.phrase_id < state.acknowledgment_count
                or action.phrase_id in state.used_acknowledgment_ids
            ):
                return result(reason="not_ready")
            return result(
                replace(
                    state,
                    acknowledgment_played=True,
                    last_acknowledgment_turn=state.answer_turn,
                    used_acknowledgment_ids=(*state.used_acknowledgment_ids, action.phrase_id),
                )
            )
    return result(reason="invalid_action")
