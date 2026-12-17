"""Private structured interview orchestration over #5 plans and #6 transitions.

Model output is a proposal, buffered and guarded before any speech. Only actual
playback starts commit question/reply reservations; finished playback is not an
answer. The host supplies ticks, trusted input and provider/session ownership.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Literal, NoReturn

from livekit.agents import AgentSession
from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import EvaluatorInputs
from matchwise_core.selection import (
    LiveItem,
    LivePlan,
    NaturalItem,
    RandomSource,
    ScriptedItem,
    SelectionResult,
    ShortlistResult,
    project_live_plan,
)

from .control import (
    Control,
    ControlError,
    ControlParser,
    OutputGuard,
    ParsedReply,
    student_end_action,
)
from .latency import mark_reply_ready
from .live_llm import LiveInterviewLLM
from .prompts import (
    ConversationTurn,
    DirectorAuthority,
    DirectorCandidate,
    DirectorMove,
    DirectorSource,
    DirectorStamp,
    DirectorTranscript,
    LiveModelAdapter,
    ModelMetrics,
    ModelPort,
    PromptBlocks,
    PromptError,
    StudentContext,
    build_applicant_question_prompt,
    build_director_prompt,
    build_prompt,
    build_voice_prompt,
    final_note_is_current,
    project_director_facts,
    validate_director_note,
    validate_voice_bridge,
)
from .speech import LiveKitSpeech, SpeechPort
from .state import (
    Action,
    Clock,
    InterviewState,
    Transition,
    start_interview,
    transition,
)

_MODEL_SECONDS = 10.0  # Same provider timeout as the verified #28 adapter, not an interview timer.
_CLEANUP_SECONDS = 5.0
_TTS_YIELD_SECONDS = 0.1
_TECHNICAL_TROUBLE = "line:technical_trouble"
_DIRECTOR_FINAL_SECONDS = 1.0
NUDGE_LINES = ("Take your time.", "Would you like to move on?")
_CONFIRM_END = "Would you like to end the interview?"


class CoordinatorError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"interview_coordinator: {code}")


def _raise_clean(error: BaseException) -> NoReturn:
    try:
        raise error from None
    except BaseException:
        error.__cause__ = error.__context__ = None
        raise


@dataclass(frozen=True, slots=True)
class CoordinatorMetrics:
    model_calls: int = 0
    guard_rejections: int = 0
    invalid_controls: int = 0
    state_rejections: int = 0
    delivered_turns: int = 0
    cancellations: int = 0
    provider_failures: int = 0
    cleanup_failures: int = 0
    prepared_assets: int = 0


@dataclass(frozen=True, slots=True)
class TurnResult:
    code: Literal[
        "delivered",
        "rejected",
        "cancelled",
        "fallback",
        "provider_failed",
        "not_ready",
        "closed",
        "busy",
    ]
    delivered: bool = False
    item_id: str | None = None
    regenerated: bool = False
    fallback: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class TerminalSnapshot:
    """A memory-only transfer to the later evaluation/delivery lifecycle."""

    state: InterviewState
    context: StudentContext
    history: tuple[ConversationTurn, ...]
    plan: LivePlan
    application_items: tuple[NaturalItem, ...]
    metrics: CoordinatorMetrics
    evaluator_inputs: EvaluatorInputs | None = None


@dataclass(frozen=True, slots=True, repr=False)
class _Choice:
    commands: tuple[Action, ...]
    mode: Literal["question", "reply", "close", "advance"]
    text: str
    asset_key: str | None = None
    item_id: str | None = None
    ack_id: int | None = None
    director_candidate: DirectorCandidate | None = None


@dataclass(slots=True, repr=False)
class _Delivery:
    choice: _Choice
    epoch: int
    started: bool = False
    token: int | None = None
    history_index: int | None = None


class InterviewCoordinator:
    def __init__(
        self,
        instructions: InstructionSets,
        selection: SelectionResult,
        *,
        target_minutes: Literal[15, 30],
        context: StudentContext,
        clock: Clock,
        rng: RandomSource,
        model: ModelPort,
        speech: SpeechPort,
        application_items: Sequence[NaturalItem] = (),
        red_flag_id: str | None = None,
        red_flag_wording: str | None = None,
        provider_recovery: bool = False,
        conversation_version: Literal["v1", "v2"] = "v1",
        shortlists: ShortlistResult | None = None,
    ) -> None:
        failed = False
        try:
            specialty = instructions.specialties["internal-medicine"]
            plan = project_live_plan(
                selection,
                specialty,
                instructions.core,
                has_program_notes=bool(context.program_notes.strip()),
            )
            if any(
                not isinstance(i, NaturalItem) or i.block != "application"
                for i in application_items
            ):
                raise ValueError
            core = instructions.core
            duration: Literal["15", "30"] = "15" if target_minutes == 15 else "30"
            approved_red_flags = core.cv_question_templates.red_flag_protocol.types
            if red_flag_wording is not None and red_flag_id is None:
                raise ValueError
            app = tuple(application_items)
            if red_flag_id is not None:
                selected = next((r for r in approved_red_flags if r.id == red_flag_id), None)
                if selected is None:
                    raise ValueError
                wording = selected.question if red_flag_wording is None else red_flag_wording
                app += (NaturalItem(selected.id, "application", wording, wording, (), None),)
            state = start_interview(
                selection,
                specialty.pack.blocks[duration],
                target_minutes=target_minutes,
                clock=clock,
                application_item_ids=tuple(i.id for i in application_items),
                red_flag_id=red_flag_id,
                approved_red_flag_ids=tuple(r.id for r in approved_red_flags),
                acknowledgment_count=len(core.acknowledgments.phrases),
                conversation_version=conversation_version,
                shortlists=shortlists,
            )
            guard = OutputGuard(core.blocked_phrases)
            build_prompt(core, specialty, plan, state, context, (), application_items=app)
        except Exception:
            failed = True
        if failed:
            _raise_clean(CoordinatorError("invalid_source"))
        self._core = core
        self._specialty = specialty
        self._plan = plan
        self._context: StudentContext | None = context
        self._application = app
        self._items: dict[str, LiveItem] = {
            i.id: i
            for group in (
                plan.open,
                plan.random_draw,
                plan.fit,
                plan.fit_if_time,
                plan.applicant_questions,
                app,
            )
            for i in group
        }
        self._guard = guard
        self._shortlists = shortlists
        if shortlists is not None:
            self._items.update((i.id, i) for d in shortlists.domains for i in d.items)
            if shortlists.optional is not None:
                self._items[shortlists.optional.id] = shortlists.optional
        self._state = state
        self._clock = clock
        self._rng = rng
        self._model = model
        self._speech = speech
        self._provider_recovery = provider_recovery
        self._history: list[ConversationTurn] = []
        self._last_follow_up: tuple[str | None, str] | None = None
        self._metrics = CoordinatorMetrics()
        self._ready = False
        self._closed = False
        self._close_task: asyncio.Task[None] | None = None
        self._epoch = 0
        self._task: asyncio.Task[object] | None = None
        self._delivery: _Delivery | None = None
        self._speech_turn_id: int | None = None
        self._end_prompt_started = False
        self._terminal_handled = False
        self._assets: dict[str, str] = {}
        self._recovery_preparation: asyncio.Task[None] | None = None
        self._audio_observer: Callable[[], None] | None = None
        self._caption_observer: Callable[[ConversationTurn], None] | None = None
        self._terminal_observer: Callable[[TerminalSnapshot], None] | None = None
        self._ending_observer: Callable[[], None] | None = None
        self._answer_stamp: DirectorStamp | None = None
        self._authorization_revision = self._note_serial = self._eligible_revision = 0
        self._question_token = 0
        self._eligible_signature: tuple[tuple[str, ...], int] | None = None
        self._director_request: DirectorStamp | None = None
        self._director_task: asyncio.Task[DirectorCandidate | None] | None = None
        self._wording_task: asyncio.Task[str | None] | None = None
        self._final_deadline = 0.0
        self._director_candidate: DirectorCandidate | None = None
        self._director_transcript = DirectorTranscript()
        self._director_began: float | None = None
        self._director_changed = 0.0
        self._director_last_start: float | None = None
        self._director_attempts = self._director_failures = 0
        self._director_started_revision = -1
        self._director_final_attempted = False

    def _invalidate_director(self) -> None:
        self._authorization_revision += 1
        self._answer_stamp = None
        self._director_request = None
        if self._director_task is not None:
            self._director_task.cancel()
        self._cancel_wording()
        self._final_deadline = 0.0
        self._director_candidate = None
        self._director_transcript = DirectorTranscript()
        self._director_began = self._director_last_start = None
        self._director_attempts = 0
        self._director_started_revision = -1
        self._director_final_attempted = False

    @property
    def speech_turn_id(self) -> int | None:
        """The question turn at the latest actual microphone speech onset."""
        return self._speech_turn_id

    def speech_activity(self, speaking: bool) -> None:
        """Hold nudges during voice activity; a noise-only interruption can become quiet again."""
        state = self._state
        if (
            self._closed
            or state.user_speaking == speaking
            or state.paused
            or state.muted
            or state.disconnected
            or state.end_confirmation_pending
            or state.end_reason is not None
        ):
            return
        self._state = state.with_speech_activity(speaking, clock=self._clock)
        if speaking:
            self._speech_turn_id = self._state.turn_id
            self._cancel_queued_nudge()

    def _can_nudge(self) -> bool:
        return self._state.nudge_due

    def _cancel_queued_nudge(self) -> None:
        delivery = self._delivery
        if (
            self._task is not None
            and delivery is not None
            and not delivery.started
            and any(command.kind == "nudge" for command in delivery.choice.commands)
        ):
            self._task.cancel()

    def observe_transcript(self, text: str, *, is_final: bool) -> None:
        """A recognized answer stops the silence timer in every block, before finalization."""
        state = self._state
        if (
            not self._ready
            or self._closed
            or state.paused
            or state.muted
            or state.disconnected
            or state.end_confirmation_pending
            or state.end_reason is not None
            or type(text) is not str
            or not text.strip()
            or type(is_final) is not bool
        ):
            return
        if state.conversation_version == "v2" and state.block == "competency":
            self.ingest_director_transcript(text, is_final=is_final)
        elif state.stage == "waiting" and not state.answer_has_started:
            self._state = replace(state, answer_has_started=True, silence_ns=0)
        if self._state.answer_has_started:
            self._cancel_queued_nudge()

    def ingest_director_transcript(self, text: str, *, is_final: bool) -> None:
        """Public endpoint hypotheses are data; only the completed-turn hook commits an answer."""
        state = self._state
        if (
            self._closed
            or not self._ready
            or state.conversation_version != "v2"
            or state.block != "competency"
            or state.paused
            or state.disconnected
            or state.muted
            or state.stage == "answering"
            and (state.typed_answer or self._director_began is None)
            or state.end_confirmation_pending
            or state.end_reason is not None
            or state.stage not in ("waiting", "interrupted", "answering")
        ):
            return
        try:
            updated = self._director_transcript.update(text, is_final=is_final)
            if not updated.text and not updated.overlong:
                return
            if state.stage != "answering":
                started = transition(
                    state,
                    Action(
                        "answer_started", state.current_item_id, state.turn_id, source="student"
                    ),
                    clock=self._clock,
                )
                if not started.accepted:
                    return
                self._state = started.state
                self._director_began = self._clock.now()
            if updated.revision != self._director_transcript.revision:
                self._director_changed = self._clock.now()
            self._director_transcript = updated
            if updated.text is not None:
                self.capture_director_answer(updated.text, revision=updated.revision)
            else:
                self._answer_stamp = None
                self._director_candidate = None
                if self._director_task is not None:
                    self._director_task.cancel()
        except (PromptError, CoordinatorError):
            return

    def _reap_director(self) -> None:
        task = self._director_task
        if task is not None and task.done():
            candidate = None if task.cancelled() or task.cancelling() else task.result()
            self._director_candidate = (
                candidate
                if candidate is not None
                and self._answer_stamp is not None
                and candidate.stamp.identity == self._answer_stamp.identity
                else None
            )
            self._director_task = None
            self._director_request = None

    async def _collect_director(
        self,
        prompt: PromptBlocks,
        authority: DirectorAuthority,
        stamp: DirectorStamp,
        deadline: float | None = None,
    ) -> DirectorCandidate | None:
        if deadline is not None and asyncio.get_running_loop().time() >= deadline:
            return None
        self._count("model_calls")
        raw = ""
        size = 0
        try:
            async with asyncio.timeout(_MODEL_SECONDS) as budget:
                stream = self._model.stream(prompt)
                try:
                    async for part in stream:
                        if type(part) is not str:
                            raise PromptError("invalid_note")
                        size += len(part.encode("utf-8"))
                        if size > 16384:
                            raise PromptError("invalid_note")
                        raw += part
                finally:
                    close = getattr(stream, "aclose", None)
                    if close is not None:
                        await close()
            task = asyncio.current_task()
            if budget.expired():
                raise TimeoutError
            if task is None or task.cancelling():
                return None
            current = self.current_director_stamp
            if current is None or stamp.identity != current.identity:
                return None
            # A completed eligible transport resets outages even if its note is invalid.
            self._director_failures = 0
            if stamp.captured_answer != current.captured_answer:
                return None
            return validate_director_note(
                raw,
                authority=authority,
                input_stamp=stamp,
                current_stamp=current,
                guard=self._guard,
            )
        except (asyncio.CancelledError, CoordinatorError):
            return None
        except Exception as error:
            if (
                isinstance(error, (PromptError, UnicodeError))
                and getattr(error, "code", None) != "model_failed"
            ):
                self._count("invalid_controls")
                return None
            task = asyncio.current_task()
            if (
                not self._closed
                and stamp.authorization_revision == self._authorization_revision
                and task is not None
                and not task.cancelling()
            ):
                self._count("provider_failures")
                self._director_failures += 1
        return None

    @property
    def _optional_model_busy(self) -> bool:
        return any(
            task is not None and not task.done()
            for task in (self._director_task, self._wording_task)
        )

    def _start_director(self, *, final: bool = False) -> None:
        if self._optional_model_busy or self._closed or (final and self._director_final_attempted):
            return
        text = self._director_transcript.text
        if text is None:
            return
        try:
            authority = self.current_director_authority()
            prepared = build_director_prompt(
                self._core,
                authority=authority,
                state=self._state,
                answer=text,
                current_item=self.current_director_item,
            )
            if prepared is None:
                return
            stamp = self.capture_director_answer(
                text,
                revision=self._director_transcript.revision,
                final=final,
                replace_note=True,
                source=prepared.source,
            )
        except (PromptError, CoordinatorError):
            return
        self._director_candidate = None
        self._director_last_start = self._clock.now()
        self._director_started_revision = stamp.transcript_revision
        self._director_attempts += not final
        self._director_final_attempted |= final
        self._director_request = stamp
        self._director_task = asyncio.create_task(
            self._collect_director(
                prepared.prompt, authority, stamp, self._final_deadline if final else None
            )
        )

    async def _director_tick(self) -> None:
        self._reap_director()
        if self._director_failures >= (3 if self._provider_recovery else 1):
            await self.provider_failure()
            return
        began, last = self._director_began, self._director_last_start
        now = self._clock.now()
        if (
            self._state.stage != "answering"
            or began is None
            or self._director_attempts >= 4
            or self._director_started_revision == self._director_transcript.revision
        ):
            return
        # One early attempt, then changed-content checkpoints; the existing heartbeat owns time.
        if (
            last is None
            and now - began >= 3
            and (now - self._director_changed >= 0.5 or now - began >= 5)
        ) or (last is not None and now - last >= 30):
            self._start_director()

    async def _final_director_candidate(self) -> DirectorCandidate | None:
        self._reap_director()
        if self._director_failures >= (3 if self._provider_recovery else 1):
            return None
        try:
            stamp = self.current_director_stamp
        except CoordinatorError:
            return None
        candidate = self._director_candidate
        if stamp is None:
            return None
        if candidate is not None and final_note_is_current(
            candidate, current_stamp=stamp, final_answer=stamp.captured_answer
        ):
            return candidate
        deadline = self._final_deadline
        task = self._director_task
        if task is not None:
            request = self._director_request
            if request is None or not request.matches_final(stamp):
                task.cancel()
            await asyncio.wait(
                (task,), timeout=max(0, deadline - asyncio.get_running_loop().time())
            )
            if not task.done() or asyncio.get_running_loop().time() >= deadline:
                task.cancel()
                self._reap_director()
                self._director_candidate = None
                return None
            self._reap_director()
            if self._director_failures >= (3 if self._provider_recovery else 1):
                return None
        try:
            current = self.current_director_stamp
        except CoordinatorError:
            return None  # Time/authority expiry is not a provider outage.
        if stamp != current or asyncio.get_running_loop().time() >= deadline:
            return None
        candidate = self._director_candidate
        if candidate is not None and final_note_is_current(
            candidate, current_stamp=stamp, final_answer=stamp.captured_answer
        ):
            return candidate
        self._director_candidate = None
        self._start_director(final=True)
        task = self._director_task
        if task is not None:
            await asyncio.wait(
                (task,), timeout=max(0, deadline - asyncio.get_running_loop().time())
            )
            if not task.done() or asyncio.get_running_loop().time() >= deadline:
                task.cancel()
                self._reap_director()
                self._director_candidate = None
                return None
            self._reap_director()
        return self._director_candidate

    def current_director_authority(self) -> DirectorAuthority:
        """Recompute code authority; historical mentions never alter coverage."""
        # Preview time without consuming events; asynchronous delivery owns cleanup.
        state = transition(self._state, Action("tick", source="system"), clock=self._clock).state
        if (
            state.conversation_version != "v2"
            or state.block != "competency"
            or state.current_item_id is None
        ):
            raise CoordinatorError("director_not_ready")
        suspended = (
            state.paused
            or state.disconnected
            or state.end_confirmation_pending
            or state.end_reason is not None
        )
        ids = () if suspended else state.eligible_competency_ids
        remaining = (
            0
            if (
                suspended
                or state.wind_down
                or state.closing_due
                or state.block_remaining_seconds <= 0
                or state.current_item_id not in state.asked_item_ids
            )
            else 2 - state.follow_up_count
        )
        signature = (ids, remaining)
        if signature != self._eligible_signature:
            self._eligible_revision += 1
            self._eligible_signature = signature
        offered = tuple(item for i in ids if isinstance(item := self._items[i], ScriptedItem))
        assert self._context is not None
        moves: tuple[DirectorMove, ...] = ()
        if offered:
            moves += ("next_question",)
        if remaining:
            moves += ("follow_up",)
        return DirectorAuthority(
            moves,
            state.current_item_id,
            offered,
            project_director_facts(self._context),
            remaining,
            self._eligible_revision,
            self.history,
        )

    @property
    def current_director_item(self) -> ScriptedItem | None:
        item = self._items.get(self._state.current_item_id or "")
        return item if isinstance(item, ScriptedItem) else None

    @property
    def current_director_stamp(self) -> DirectorStamp | None:
        if self._answer_stamp is None:
            return None
        authority = self.current_director_authority()
        return replace(
            self._answer_stamp,
            authorization_revision=self._authorization_revision,
            eligible_revision=authority.eligible_revision,
        )

    def capture_director_answer(
        self,
        text: str,
        *,
        revision: int,
        final: bool = False,
        replace_note: bool = False,
        source: DirectorSource | None = None,
    ) -> DirectorStamp:
        """Memory-only answer snapshot; callers retain the originally considered stamp."""
        authority = self.current_director_authority()
        state = self._state
        if (
            state.stage not in ("waiting", "interrupted", "answering", "answered")
            or state.paused
            or state.disconnected
            or state.end_confirmation_pending
        ):
            raise CoordinatorError("director_not_ready")
        previous = self._answer_stamp
        if previous is not None and (
            revision < previous.transcript_revision or (previous.final and not final)
        ):
            raise CoordinatorError("invalid_answer_revision")
        if previous is None or replace_note:
            self._note_serial += 1
        stamp = DirectorStamp(
            self._note_serial,
            self._authorization_revision,
            self._question_token,
            state.answer_turn if state.stage == "answered" else state.answer_turn + 1,
            authority.parent_item_id,
            revision,
            authority.eligible_revision,
            text,
            final,
            source if previous is None or replace_note else previous.source,
        )
        self._answer_stamp = stamp
        return stamp

    async def deliver_director_candidate(self, candidate: DirectorCandidate) -> TurnResult:
        """Revalidate untrusted dataclass fields and live authority immediately before speech."""
        if (
            not self._ready
            or self._closed
            or self._task is not None
            or self._state.stage != "answered"
        ):
            return TurnResult("not_ready")
        self._task = asyncio.current_task()
        delivering = False
        try:
            ticked = self._trial((Action("tick", source="system"),))
            if ticked is None:
                return TurnResult("closed")
            self._state = ticked
            authority = self.current_director_authority()
            stamp = self.current_director_stamp
            if stamp is None or not final_note_is_current(
                candidate, current_stamp=stamp, final_answer=stamp.captured_answer
            ):
                return TurnResult("rejected")
            checked = validate_director_note(
                json.dumps(
                    {
                        "move": candidate.move,
                        "item": candidate.item,
                        "cv": candidate.cv,
                        "hook": candidate.hook,
                        "ask": candidate.ask,
                    }
                ),
                authority=authority,
                input_stamp=candidate.stamp,
                current_stamp=stamp,
                guard=self._guard,
            )
            if checked.move == "follow_up" and self._last_follow_up == (checked.item, checked.ask):
                return TurnResult("rejected")
            command = Action(
                checked.move,
                self._state.current_item_id,
                self._state.turn_id,
                source="system",
                selected_item_id=checked.item if checked.move == "next_question" else None,
            )
            planned = self._trial((command,))
            if (
                planned is None
                or planned.current_item_id != checked.item
                or planned.output_kind
                != ("main" if checked.move == "next_question" else "follow_up")
            ):
                return TurnResult("rejected")
            choice = _Choice(
                (command,),
                "question",
                checked.ask,
                item_id=checked.item,
                director_candidate=checked,
            )
            delivering = True
            delivered = await self._deliver(choice, self._epoch)
            return TurnResult("delivered" if delivered else "cancelled", delivered, checked.item)
        except asyncio.CancelledError:
            self._count("cancellations")
            await self._cancel_delivery()
            return TurnResult("cancelled")
        except Exception:
            if delivering:
                self._count("provider_failures")
                await self.provider_failure()
                return TurnResult("provider_failed")
            return TurnResult("rejected")
        finally:
            self._task = None
            if not self._closed:
                self._state = transition(
                    self._state, Action("tick", source="system"), clock=self._clock
                ).state
            if self._state.end_reason is not None:
                await self._finish_terminal()

    def bind_runtime(
        self,
        *,
        on_audio_started: Callable[[], None],
        on_caption: Callable[[ConversationTurn], None],
        on_terminal: Callable[[TerminalSnapshot], None],
        on_ending: Callable[[], None] | None = None,
    ) -> None:
        if self._ready or self._closed or self._terminal_observer is not None:
            raise CoordinatorError("runtime_already_bound")
        self._audio_observer = on_audio_started
        self._caption_observer = on_caption
        self._terminal_observer = on_terminal
        self._ending_observer = on_ending

    def _record_turn(self, turn: ConversationTurn) -> None:
        turn = replace(turn, history_index=len(self._history))
        self._history.append(turn)
        if self._caption_observer is not None:
            self._caption_observer(turn)

    @property
    def state(self) -> InterviewState:
        return self._state

    @property
    def history(self) -> tuple[ConversationTurn, ...]:
        return tuple(self._history)

    @property
    def metrics(self) -> CoordinatorMetrics:
        return self._metrics

    @property
    def model_metrics(self) -> tuple[ModelMetrics, ...]:
        """Numeric completions only; prompts and provider objects stay private."""
        return self._model.metrics if isinstance(self._model, LiveModelAdapter) else ()

    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def closed(self) -> bool:
        return self._closed and self._close_task is not None and self._close_task.done()

    def _count(self, name: str) -> None:
        self._metrics = replace(self._metrics, **{name: getattr(self._metrics, name) + 1})

    def _scope(
        self, kind: Literal["next_question", "malformed", "follow_up", "nudge", "repeat"]
    ) -> Action:
        return Action(kind, self._state.current_item_id, self._state.turn_id, source="model")

    def _trial(self, commands: tuple[Action, ...]) -> InterviewState | None:
        current = self._state
        for command in commands:
            result = transition(current, command, clock=self._clock)
            if result.state.end_reason is not None and result.reason == "ended":
                self._state = result.state  # Time is authoritative even for a rejected proposal.
                return None
            if not result.accepted:
                return None
            current = result.state
        return current

    def _source_question(
        self, commands: tuple[Action, ...], candidate: InterviewState
    ) -> _Choice | None:
        item = self._items.get(candidate.current_item_id or "")
        if item is None:
            return None
        text = item.stem if isinstance(item, ScriptedItem) else item.suggested_wording
        return _Choice(
            commands,
            "question",
            text,
            f"{item.id}:stem"
            if isinstance(item, ScriptedItem) and candidate.conversation_version == "v1"
            else None,
            item.id,
        )

    def _authorize(self, control: Control, body: str) -> _Choice | None:
        state = self._state
        current = self._items.get(state.current_item_id or "")
        verb = control.action
        if verb == "nudge" and not self._can_nudge():
            return None
        if verb in ("greet", "next_question"):
            if verb == "greet" and (state.block != "open" or state.asked_item_ids):
                return None
            commands: tuple[Action, ...] = (self._scope("next_question"),)
            candidate = self._trial(commands)
            if candidate is None or candidate.current_item_id != control.item_id:
                return None
            choice = self._source_question(commands, candidate)
            if choice is not None and not isinstance(
                self._items[choice.item_id or ""], ScriptedItem
            ):
                choice = replace(choice, text=body)
            return choice
        if verb in ("probe", "follow_up", "nudge", "repeat"):
            if current is None or control.item_id != state.current_item_id:
                return None
            if verb == "probe" and (
                not isinstance(current, ScriptedItem)
                or control.probe is None
                or not 1 <= control.probe <= len(current.probes)
            ):
                return None
            action_kind = "follow_up" if verb == "probe" else verb
            commands = (self._scope(action_kind),)
            candidate = self._trial(commands)
            if candidate is None:
                return None
            if candidate.current_item_id != state.current_item_id:
                return self._source_question(commands, candidate)
            if candidate.block == "close":
                return None
            if verb == "nudge":
                index = candidate.nudge_count - 1
                return _Choice(
                    commands, "question", NUDGE_LINES[index], f"nudge:{index}", current.id
                )
            if verb == "repeat":
                return self._source_question(commands, candidate)
            if isinstance(current, ScriptedItem):
                if verb == "probe":
                    assert control.probe is not None
                    return _Choice(
                        commands,
                        "question",
                        current.probes[control.probe - 1],
                        f"{current.id}:probe:{control.probe}",
                        current.id,
                    )
                options: tuple[tuple[str, str], ...] = (
                    ((current.behavioral_followup, "behavioral"),)
                    if current.behavioral_followup
                    else ()
                )
                options += tuple((p, f"probe:{n}") for n, p in enumerate(current.probes, 1))
                index = candidate.follow_up_count - 1
                if index >= len(options):
                    return None
                text, suffix = options[index]
                return _Choice(commands, "question", text, f"{current.id}:{suffix}", current.id)
            return _Choice(commands, "question", body, item_id=current.id)
        if verb in ("other", "answer_applicant_question"):
            if (
                current is None
                or state.stage != "answered"
                or (control.item_id is not None and control.item_id != current.id)
                or (verb == "answer_applicant_question" and state.block != "applicant_questions")
            ):
                return None
            action = Action(
                "reply_started",
                current.id,
                state.turn_id,
                source="system",
                reply_reopens=verb == "answer_applicant_question",
            )
            if self._trial((action,)) is None:
                return None
            return _Choice((action,), "reply", body, item_id=current.id)
        if verb == "wind_down":
            if not state.wind_down or (
                control.item_id is not None and control.item_id != state.current_item_id
            ):
                return None
            commands = (self._scope("next_question"),)
            candidate = self._trial(commands)
            if candidate is None:
                return None
            return self._source_question(commands, candidate)
        if verb == "close":
            if control.item_id is not None and control.item_id != state.current_item_id:
                return None
            close = Action("close", source="model")
            commands = (close,)
            if self._trial(commands) is None:
                prelude = self._scope("next_question")
                candidate = self._trial((prelude,))
                if candidate is None or candidate.block != "close":
                    return None
                commands = (prelude, close)
                if self._trial(commands) is None:
                    return None
            return _Choice(commands, "close", body)
        return None

    async def prepare(self) -> None:
        if self._closed:
            raise CoordinatorError("closed")
        if self._ready:
            return
        if self._task is not None:
            raise CoordinatorError("busy")
        self._task = asyncio.current_task()
        try:
            assets: dict[str, str] = {}
            for item in self._items.values():
                if isinstance(item, ScriptedItem) and self._state.conversation_version == "v1":
                    assets[f"{item.id}:stem"] = item.stem
                    for n, probe in enumerate(item.probes, 1):
                        assets[f"{item.id}:probe:{n}"] = probe
                    if item.behavioral_followup:
                        assets[f"{item.id}:behavioral"] = item.behavioral_followup
            for field in type(self._core.closing_lines).model_fields:
                if field != "version":
                    assets[f"line:{field}"] = getattr(self._core.closing_lines, field)
            assets["line:confirm_end"] = _CONFIRM_END
            for n, text in enumerate(NUDGE_LINES):
                assets[f"nudge:{n}"] = text
            for n, text in enumerate(self._core.acknowledgments.phrases):
                assets[f"ack:{n}"] = text
            # Validate the entire batch before the first synthesis side effect.
            for text in assets.values():
                self._guard.validate_fixed(text)
            for item in self._items.values():
                if isinstance(item, NaturalItem):
                    self._guard.validate_fixed(item.suggested_wording)
            self._assets = assets
            epoch = self._epoch
            if self._state.conversation_version == "v1":
                for key, text in assets.items():
                    await self._speech.prepare(key, text)
                    if self._closed or epoch != self._epoch:
                        raise asyncio.CancelledError
                    self._count("prepared_assets")
            # Device-check/pre-voicing is preparation, not active interview time.
            self._state = start_interview(
                self._state.selection,
                self._state.budgets,
                target_minutes=self._state.target_minutes,
                clock=self._clock,
                application_item_ids=self._state.application_item_ids,
                red_flag_id=self._state.red_flag_id,
                approved_red_flag_ids=tuple(
                    r.id for r in self._core.cv_question_templates.red_flag_protocol.types
                ),
                acknowledgment_count=self._state.acknowledgment_count,
                conversation_version=self._state.conversation_version,
                shortlists=self._shortlists,
            )
            self._ready = True
        except asyncio.CancelledError:
            await self.aclose()
            _raise_clean(asyncio.CancelledError("Interview preparation cancelled."))
        except Exception:
            await self.aclose()
            _raise_clean(CoordinatorError("prepare_failed"))
        finally:
            self._task = None

    async def _prepare_recovery_audio(self) -> None:
        try:
            await self._speech.prepare(_TECHNICAL_TROUBLE, self._assets[_TECHNICAL_TROUBLE])
            self._count("prepared_assets")
        except Exception:
            # The recovery line can still use live TTS if this idle preparation failed.
            pass

    async def _yield_tts_to_foreground(self) -> None:
        warm = self._recovery_preparation
        if warm is None or warm.done():
            return
        if not warm.cancelling():
            warm.cancel()
            await asyncio.wait((warm,), timeout=_TTS_YIELD_SECONDS)
        if not warm.done():
            # An unresponsive provider still owns this room's single TTS stream.
            raise CoordinatorError("tts_unavailable")

    async def _collect(self, retry: bool) -> ParsedReply:
        assert self._context is not None
        prompt = build_prompt(
            self._core,
            self._specialty,
            self._plan,
            self._state,
            self._context,
            self._history,
            application_items=self._application,
            retry=retry,
        )
        return await self._parse_model_reply(prompt)

    async def _parse_model_reply(self, prompt: PromptBlocks) -> ParsedReply:
        self._count("model_calls")
        parser = ControlParser()
        stream = self._model.stream(prompt)
        try:
            async for chunk in stream:
                parser.feed(chunk)
            return parser.finish()
        finally:
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()

    async def _program_coaching(self, item_id: str, answer: ConversationTurn) -> str | None:
        prompt = build_applicant_question_prompt(self._core, self._specialty, item_id, answer)
        reply = await self._parse_model_reply(prompt)
        if (
            not reply.valid
            or reply.control != Control("answer_applicant_question", item_id)
            or len(reply.text) > 600
            or not self._guard.allows(reply.text)
        ):
            return None
        return reply.text

    async def _cancel_delivery(self) -> None:
        delivery = self._delivery
        if delivery is None or not delivery.started or self._state.end_reason is not None:
            return
        if (
            self._state.turn_id != delivery.token
            or self._state.current_item_id != delivery.choice.item_id
        ):
            return
        if self._state.stage == "interrupted" or self._state.stage == "answering":
            return  # A genuine student interruption/new answer must survive late cleanup.
        kind: Literal["reply_cancelled", "output_cancelled"] = (
            "reply_cancelled" if delivery.choice.mode == "reply" else "output_cancelled"
        )
        if self._state.stage in ("speaking", "pending", "cancelled"):
            self._state = transition(
                self._state,
                Action(kind, self._state.current_item_id, self._state.turn_id, source="system"),
                clock=self._clock,
            ).state

    async def _deliver(self, choice: _Choice, epoch: int) -> bool:
        approved_question = choice.text
        if self._state.conversation_version == "v2" and choice.mode == "question":
            choice = replace(choice, asset_key=None)
            if choice.director_candidate is not None:
                choice = await self._voice_choice(choice, epoch)
            elif self._state.block == "fit" and choice.commands[0].kind == "next_question":
                # Join an eligible fixed phrase to this single guarded utterance.
                # The existing playback-start callback commits the phrase ID.
                index = self._acknowledgment_index()
                if index is not None:
                    try:
                        text = validate_voice_bridge(
                            self._assets[f"ack:{index}"], question=choice.text, guard=self._guard
                        )
                    except (ControlError, PromptError):
                        pass  # The optional prefix must never block the approved question.
                    else:
                        choice = replace(choice, text=text, ack_id=index)
        self._guard.validate_fixed(choice.text)
        if choice.asset_key is None:
            await self._yield_tts_to_foreground()
        delivery = _Delivery(choice, epoch)
        self._delivery = delivery

        async def started() -> None:
            if self._closed or epoch != self._epoch:
                raise asyncio.CancelledError
            if choice.director_candidate is not None:
                if self._trial((Action("tick", source="system"),)) is None:
                    raise asyncio.CancelledError
                try:
                    note, stamp = choice.director_candidate, self.current_director_stamp
                    authority = self.current_director_authority()
                    if stamp is None or not final_note_is_current(
                        note, current_stamp=stamp, final_answer=stamp.captured_answer
                    ):
                        raise asyncio.CancelledError
                    validate_director_note(
                        json.dumps(
                            {
                                "move": note.move,
                                "item": note.item,
                                "cv": note.cv,
                                "hook": note.hook,
                                "ask": note.ask,
                            }
                        ),
                        authority=authority,
                        input_stamp=note.stamp,
                        current_stamp=stamp,
                        guard=self._guard,
                    )
                except (PromptError, CoordinatorError):
                    raise asyncio.CancelledError from None
            if choice.ack_id is not None:
                acknowledgment = transition(
                    self._state,
                    Action(
                        "acknowledge",
                        self._state.current_item_id,
                        self._state.turn_id,
                        source="system",
                        phrase_id=choice.ack_id,
                    ),
                    clock=self._clock,
                )
                if not acknowledgment.accepted:
                    raise asyncio.CancelledError
                self._state = acknowledgment.state
            commands = choice.commands[:-1] if choice.mode == "close" else choice.commands
            candidate = self._trial(commands)
            if candidate is None:
                raise asyncio.CancelledError
            if choice.mode == "question":
                if candidate.current_item_id != choice.item_id or candidate.stage != "pending":
                    raise asyncio.CancelledError
                confirmation = transition(
                    candidate,
                    Action("question_started", choice.item_id, candidate.turn_id, source="system"),
                    clock=self._clock,
                )
                if not confirmation.accepted:
                    raise asyncio.CancelledError
                candidate = confirmation.state
                if candidate.conversation_version == "v2" and candidate.output_kind != "nudge":
                    self._invalidate_director()
                    self._question_token = candidate.turn_id
            self._state = candidate
            delivery.started = True
            if candidate.end_confirmation_pending and choice.text == _CONFIRM_END:
                self._end_prompt_started = True
            delivery.token = candidate.turn_id
            if candidate.conversation_version == "v2" and choice.mode == "question":
                # Reserve a position, not heard text. It survives interruption
                # without inventing audio evidence or changing later source spans.
                delivery.history_index = len(self._history)
                evidence_note = choice.director_candidate
                self._history.append(
                    ConversationTurn(
                        "assistant",
                        "",
                        question_turn=candidate.turn_id,
                        question_item=choice.item_id,
                        question_kind=candidate.output_kind,
                        approved_question=approved_question,
                        playback="unknown",
                        callback_source=evidence_note.stamp.source if evidence_note else None,
                    )
                )
            if self._audio_observer is not None:
                self._audio_observer()

        try:
            mark_reply_ready()
            outcome = await self._speech.play(
                choice.text, asset_key=choice.asset_key, on_started=started
            )
            if not delivery.started or not outcome.started or epoch != self._epoch:
                await self._cancel_delivery()
                return False
            completed = outcome.completed and (
                self._state.conversation_version == "v1" or outcome.evidence == "sdk_complete"
            )
            if self._state.conversation_version == "v2" and completed:
                if delivery.history_index is not None:
                    turn = replace(
                        self._history[delivery.history_index],
                        text=choice.text,
                        item_id=choice.item_id,
                        playback="complete",
                    )
                    self._history[delivery.history_index] = turn
                    if self._caption_observer is not None:
                        self._caption_observer(turn)
                else:
                    self._record_turn(
                        ConversationTurn("assistant", choice.text, item_id=choice.item_id)
                    )
            elif (
                self._state.conversation_version == "v1"
                and outcome.spoken_text
                and choice.text.startswith(outcome.spoken_text)
            ):
                self._record_turn(
                    ConversationTurn("assistant", outcome.spoken_text, item_id=choice.item_id)
                )
            elif self._state.conversation_version == "v1" and outcome.completed:
                self._record_turn(
                    ConversationTurn("assistant", choice.text, item_id=choice.item_id)
                )
            if not completed:
                if self._state.turn_id == delivery.token and self._state.stage == "speaking":
                    self._state = transition(
                        self._state,
                        Action(
                            "interrupted",
                            self._state.current_item_id,
                            self._state.turn_id,
                            source="system",
                        ),
                        clock=self._clock,
                    ).state
                return False
            if choice.mode == "question":
                event = Action("question_finished", choice.item_id, delivery.token, source="system")
            elif choice.mode == "reply":
                event = Action("reply_finished", choice.item_id, delivery.token, source="system")
            elif choice.mode == "close":
                event = choice.commands[-1]
            else:
                self._count("delivered_turns")
                return True
            result = transition(self._state, event, clock=self._clock)
            self._state = result.state
            if result.accepted:
                self._count("delivered_turns")
                # A partial utterance is not a completed probe. Compare the approved
                # question itself so a different voice bridge cannot hide a repeat.
                if choice.mode == "question":
                    if self._state.output_kind == "follow_up":
                        note = choice.director_candidate
                        self._last_follow_up = (choice.item_id, note.ask if note else choice.text)
                    elif self._state.output_kind == "main":
                        self._last_follow_up = None
                if (
                    self._provider_recovery
                    and self._state.conversation_version == "v2"
                    and self._state.output_kind == "main"
                    and self._state.stage == "waiting"
                    and self._recovery_preparation is None
                ):
                    # The opener (or the first uninterrupted main) has drained.
                    # Prepare only the emergency clip, while this room's TTS is idle.
                    self._recovery_preparation = asyncio.create_task(self._prepare_recovery_audio())
            return result.accepted
        except BaseException:
            await self._cancel_delivery()
            raise
        finally:
            self._delivery = None

    async def _voice_choice(self, choice: _Choice, epoch: int) -> _Choice:
        """Only wait for the optional bridge until this answer's original deadline."""
        note = choice.director_candidate
        assert note is not None and self._context is not None
        if self._optional_model_busy or asyncio.get_running_loop().time() >= self._final_deadline:
            return choice
        try:
            prompt = build_voice_prompt(self._core, note, self._context, self._history)
        except Exception:
            return choice
        question = choice.text

        async def bridge() -> str:
            self._count("model_calls")
            text = ""
            stream = self._model.stream(prompt)
            try:
                async for chunk in stream:
                    if type(chunk) is not str or len(text) + len(chunk) > 240:
                        raise PromptError("invalid_voice_bridge")
                    text += chunk
            finally:
                close = getattr(stream, "aclose", None)
                if close is not None:
                    await close()
            return validate_voice_bridge(text, question=question, guard=self._guard)

        utterance = await self._optional_wording(bridge, self._final_deadline)
        if self._closed or epoch != self._epoch:
            raise asyncio.CancelledError
        if utterance and utterance != question and len(self._history) >= 2:
            previous = self._history[-2]
            if (
                previous.role == "assistant"
                and previous.playback == "complete"
                and previous.approved_question
                and previous.text.removesuffix(previous.approved_question).strip().casefold()
                == utterance.removesuffix(question).strip().casefold()
            ):
                return choice
        return replace(choice, text=utterance) if utterance is not None else choice

    async def _optional_wording(
        self, generate: Callable[[], Awaitable[str | None]], deadline: float
    ) -> str | None:
        self._reap_director()
        loop = asyncio.get_running_loop()
        if self._closed or self._optional_model_busy or loop.time() >= deadline:
            return None

        async def collect() -> str | None:
            if loop.time() >= deadline:
                return None
            try:
                text = await generate()
                return text if loop.time() < deadline else None
            except Exception:
                return None

        task = asyncio.create_task(collect())
        self._wording_task = task
        try:
            await asyncio.wait((task,), timeout=max(0, deadline - loop.time()))
            if not task.done() or loop.time() >= deadline or task.cancelled() or task.cancelling():
                return None
            return task.result()
        finally:
            if self._wording_task is task:
                self._cancel_wording()
                if task.done():
                    self._wording_task = None

    def _cancel_wording(self) -> None:
        task = self._wording_task
        if task is not None and not task.done() and not task.cancelling():
            task.cancel()

    def _fixed_choice(self, key: str, *, ack_id: int | None = None) -> _Choice:
        text = self._assets[key]
        state = self._state
        audio_key = (
            key if state.conversation_version == "v1" or key in self._speech.prepared_keys else None
        )
        if (
            state.current_item_id is not None
            and state.stage in ("waiting", "answered")
            and not state.paused
            and not state.disconnected
            and not state.end_confirmation_pending
            and state.end_reason is None
        ):
            command = Action(
                "reply_started",
                state.current_item_id,
                state.turn_id,
                source="system",
                reply_reopens=False,
            )
            if self._trial((command,)) is not None:
                return _Choice((command,), "reply", text, audio_key, state.current_item_id, ack_id)
        return _Choice((), "advance", text, audio_key)

    def _acknowledgment_index(self) -> int | None:
        state = self._state
        eligible = tuple(
            n
            for n in range(state.acknowledgment_count)
            if transition(
                state,
                Action(
                    "acknowledge",
                    state.current_item_id,
                    state.turn_id,
                    source="system",
                    phrase_id=n,
                ),
                clock=self._clock,
            ).accepted
        )
        if not eligible:
            return None
        probability = self._rng.random()
        if type(probability) not in (int, float) or not 0 <= probability < 1:
            raise CoordinatorError("invalid_rng")
        if probability >= self._core.acknowledgments.probability:
            return None
        roll = self._rng.random()
        if type(roll) not in (int, float) or not 0 <= roll < 1:
            raise CoordinatorError("invalid_rng")
        return eligible[int(roll * len(eligible))]

    async def _maybe_acknowledge(self, epoch: int) -> None:
        index = self._acknowledgment_index()
        if index is None:
            return
        choice = self._fixed_choice(f"ack:{index}", ack_id=index)
        if choice.mode == "reply":
            await self._deliver(choice, epoch)

    async def _fallback(self, epoch: int, regenerated: bool) -> TurnResult:
        if not await self._deliver(self._fixed_choice("line:default_transition"), epoch):
            return TurnResult("cancelled", regenerated=regenerated, fallback=True)
        commands = (self._scope("malformed"),)
        candidate = self._trial(commands)
        if candidate is None:
            return TurnResult("rejected", regenerated=regenerated, fallback=True)
        if candidate.block == "close":
            self._state = candidate
            return TurnResult("fallback", True, regenerated=regenerated, fallback=True)
        choice = self._source_question(commands, candidate)
        if choice is None:
            return TurnResult("rejected", regenerated=regenerated, fallback=True)
        delivered = await self._deliver(choice, epoch)
        return TurnResult(
            "fallback" if delivered else "cancelled", delivered, choice.item_id, regenerated, True
        )

    async def _advance_question(self, epoch: int) -> TurnResult:
        commands = (self._scope("next_question"),)
        candidate = self._trial(commands)
        if candidate is None:
            return TurnResult("not_ready")
        if candidate.block == "close":
            self._state = candidate
            await self.handle(Action("close", source="system"))
            return TurnResult("closed")
        choice = self._source_question(commands, candidate)
        if choice is None:
            return TurnResult("rejected")
        delivered = await self._deliver(choice, epoch)
        return TurnResult("delivered" if delivered else "cancelled", delivered, choice.item_id)

    async def respond(self) -> TurnResult:
        if self._closed:
            return TurnResult("closed")
        if not self._ready:
            return TurnResult("not_ready")
        if self._task is not None:
            return TurnResult("busy")
        await self.handle(Action("tick", source="system"))
        if self._closed:
            return TurnResult("closed")
        if (
            self._state.paused
            or self._state.disconnected
            or self._state.end_confirmation_pending
            or self._state.stage in ("pending", "speaking", "answering")
        ):
            return TurnResult("not_ready")
        self._task = asyncio.current_task()
        epoch = self._epoch
        model_attempts = 0
        exhausted = False
        try:
            if self._state.conversation_version == "v2":
                if (
                    self._state.block == "applicant_questions"
                    and self._state.stage == "answered"
                    and self._state.block_remaining_seconds > 0
                    and (item_id := self._state.current_item_id) is not None
                    and self._history
                    and (answer := self._history[-1]).role == "user"
                    and len(answer.text) <= 16000
                ):
                    turn = self._state.turn_id
                    wording = await self._optional_wording(
                        lambda: self._program_coaching(item_id, answer), self._final_deadline
                    )
                    await self.handle(Action("tick", source="system"))
                    if self._closed:
                        return TurnResult("closed")
                    if epoch != self._epoch or self._state.turn_id != turn:
                        return TurnResult("cancelled")
                    if wording and (
                        choice := self._authorize(
                            Control("answer_applicant_question", item_id), wording
                        )
                    ):
                        delivered = await self._deliver(choice, epoch)
                        return TurnResult(
                            "delivered" if delivered else "cancelled", delivered, choice.item_id
                        )
                if self._state.block == "competency" and self._state.stage == "answered":
                    note = await self._final_director_candidate()
                    await self.handle(Action("tick", source="system"))
                    if self._closed:
                        return TurnResult("closed")
                    if self._director_failures >= (3 if self._provider_recovery else 1):
                        await self.provider_failure()
                        return TurnResult("provider_failed")
                    if note is not None:
                        self._task = None  # Delivery takes the existing output reservation.
                        result = await self.deliver_director_candidate(note)
                        if result.code != "rejected":
                            return result
                        self._task = asyncio.current_task()
                return await self._advance_question(epoch)
            await self._maybe_acknowledge(epoch)
            if epoch != self._epoch:
                return TurnResult("cancelled")
            for attempt in range(2):
                while True:
                    # Share the budget with guard regeneration; SDK model retries
                    # are disabled, so no hidden multiplication of provider calls.
                    if self._provider_recovery and model_attempts == 3:
                        return await self._fallback(epoch, attempt == 1)
                    model_attempts += 1
                    try:
                        parsed = await asyncio.wait_for(
                            self._collect(attempt == 1), timeout=_MODEL_SECONDS
                        )
                        break
                    except Exception:
                        self._count("provider_failures")
                        if not self._provider_recovery or model_attempts == 3:
                            exhausted = True
                            raise CoordinatorError("provider_exhausted") from None
                        if model_attempts == 2 and not await self._deliver(
                            self._fixed_choice("line:waiting_on_model"), epoch
                        ):
                            return TurnResult("cancelled")
                if epoch != self._epoch:
                    return TurnResult("cancelled")
                if not parsed.valid or parsed.control is None:
                    self._count("invalid_controls")
                    return await self._fallback(epoch, attempt == 1)
                choice = self._authorize(parsed.control, parsed.text)
                if choice is None:
                    self._count("state_rejections")
                    if attempt == 1:
                        return await self._fallback(epoch, True)
                    return TurnResult("rejected", regenerated=attempt == 1)
                if (parsed.text and not self._guard.allows(parsed.text)) or not self._guard.allows(
                    choice.text
                ):
                    self._count("guard_rejections")
                    if attempt == 0:
                        continue
                    return await self._fallback(epoch, True)
                if parsed.control.action in ("follow_up", "probe") and self._last_follow_up == (
                    choice.item_id,
                    choice.text,
                ):
                    return await self._advance_question(epoch)
                delivered = await self._deliver(choice, epoch)
                return TurnResult(
                    "delivered" if delivered else "cancelled",
                    delivered,
                    choice.item_id,
                    attempt == 1,
                )
            return TurnResult("rejected")
        except asyncio.CancelledError:
            self._count("cancellations")
            await self._cancel_delivery()
            return TurnResult("cancelled")
        except Exception:
            if not exhausted:
                self._count("provider_failures")
            await self.provider_failure()
            return TurnResult("provider_failed")
        finally:
            self._task = None
            if self._state.end_reason is not None:
                await self._finish_terminal()

    async def provider_failure(self) -> None:
        """End after the owning adapter exhausts recovery, without replaying output."""
        await self.cancel_output()
        if self._state.end_reason is not None:
            return
        try:
            if (
                self._provider_recovery
                and self._ready
                and not self._state.paused
                and not self._state.disconnected
                and (
                    self._state.conversation_version == "v1"
                    or self._recovery_preparation is not None
                )
            ):
                await asyncio.wait_for(
                    self._deliver(self._fixed_choice(_TECHNICAL_TROUBLE), self._epoch),
                    timeout=_MODEL_SECONDS,
                )
        except Exception:
            pass  # A failed recovery line never restarts the provider or question.
        finally:
            await self.handle(Action("technical_failure", source="system"))

    async def cancel_output(self, *, interrupted: bool = False) -> None:
        if interrupted and self._state.stage == "speaking":
            self._state = transition(
                self._state,
                Action(
                    "interrupted", self._state.current_item_id, self._state.turn_id, source="system"
                ),
                clock=self._clock,
            ).state
        self._epoch += 1
        task = self._task
        if task is not None and task is not asyncio.current_task():
            task.cancel()
        await self._speech.cancel()
        if task is not None and task is not asyncio.current_task():
            await asyncio.gather(task, return_exceptions=True)
            if self._task is task:
                self._task = None
        await self._cancel_delivery()

    async def record_answer(
        self, text: str, *, typed: bool = False, expected_turn_id: int | None = None
    ) -> Transition:
        if type(text) is not str or not text.strip() or type(typed) is not bool:
            return Transition(self._state, False, reason="invalid_action")
        state = self._state
        if not self._ready or self._closed:
            return Transition(state, False, reason="not_ready")
        if expected_turn_id is not None and expected_turn_id != state.turn_id:
            return Transition(state, False, reason="stale_action")
        if (
            state.conversation_version == "v2"
            and state.current_item_id is not None
            and not state.paused
            and not state.disconnected
            and state.end_reason is None
            and (typed or not state.muted)
        ):
            command = student_end_action(text, confirming=state.end_confirmation_pending)
            if state.end_confirmation_pending and not self._end_prompt_started:
                return Transition(state, False, reason="confirmation_pending")
            if command is not None:
                return await self.handle(Action(command, source="student"))
            if state.end_confirmation_pending:
                # A separate, clear affirmative is required. Repeat the approved prompt.
                if self._task is None:
                    self._ask_to_end()
                return Transition(state, False, reason="confirmation_pending")
        continuing = state.conversation_version == "v2" and state.stage == "answering"
        if continuing and not typed and (state.typed_answer or state.muted):
            return Transition(state, False, reason="not_ready")
        takeover = continuing and typed and not state.typed_answer
        # Validate against provisional state before interrupting any owned speech.
        if state.stage == "speaking":
            state = transition(
                state,
                Action("interrupted", state.current_item_id, state.turn_id, source="system"),
                clock=self._clock,
            ).state
        started = (
            Transition(state, True)
            if continuing
            else transition(
                state,
                Action(
                    "answer_started",
                    state.current_item_id,
                    state.turn_id,
                    source="student",
                    typed=typed,
                ),
                clock=self._clock,
            )
        )
        if not started.accepted:
            return replace(started, state=self._state)
        finished = transition(
            started.state,
            Action(
                "answer_finished",
                state.current_item_id,
                state.turn_id,
                source="student",
                typed=typed,
            ),
            clock=self._clock,
        )
        if finished.accepted:
            # Commit synchronously so a duplicate final cannot cancel the next prompt.
            self._state = finished.state
            if takeover:
                self._state = replace(self._state, typed_answer=True)
                finished = replace(finished, state=self._state)
                self._invalidate_director()
            if self._state.conversation_version == "v2":
                self._final_deadline = asyncio.get_running_loop().time() + _DIRECTOR_FINAL_SECONDS
            if self._state.conversation_version == "v2" and self._state.block == "competency":
                revision = self._answer_stamp.transcript_revision + 1 if self._answer_stamp else 1
                try:
                    finalized = self._director_transcript.finalize(text)
                    self._director_transcript = replace(
                        finalized, revision=max(revision, finalized.revision)
                    )
                    revision = self._director_transcript.revision
                    self.capture_director_answer(text, revision=revision, final=True)
                except PromptError:
                    # Keep the full answer; bounded planning is optional.
                    self._invalidate_director()
            item_id = self._state.current_item_id
            if (
                self._state.conversation_version == "v2"
                and item_id not in self._state.asked_item_ids
            ):
                item_id = None  # Unknown/partial delivery must not become assessed evidence later.
            self._record_turn(
                ConversationTurn(
                    "user",
                    text,
                    typed=typed,
                    item_id=item_id,
                    question_turn=self._question_token
                    if self._state.conversation_version == "v2"
                    else None,
                    question_item=self._state.current_item_id
                    if self._state.conversation_version == "v2"
                    else None,
                )
            )
            await self.cancel_output()
        return finished

    def _ask_to_end(self) -> None:
        self._end_prompt_started = False
        choice = self._fixed_choice("line:confirm_end")
        self._task = asyncio.create_task(self._play_control(choice, self._epoch))

    async def confirmed_end(self) -> Transition:
        """The authenticated UI already obtained human confirmation."""
        requested = transition(
            self._state, Action("request_end", source="student"), clock=self._clock
        )
        self._state = requested.state
        if not requested.accepted and requested.reason != "duplicate":
            return requested
        return await self.handle(Action("confirm_end", source="student"))

    async def handle(self, action: Action) -> Transition:
        if action.source == "model" and action.kind not in ("request_end", "pause"):
            return Transition(self._state, False, reason="unauthorized")
        result = transition(self._state, action, clock=self._clock)
        self._state = result.state
        if (
            result.accepted
            and action.kind in ("pause", "mute", "disconnect", "request_end")
            and self._state.user_speaking
        ):
            self._state = self._state.with_speech_activity(False, clock=self._clock)
        if self._state.conversation_version == "v2" and (
            self._state.end_reason is not None
            or result.accepted
            and action.kind
            in ("pause", "disconnect", "request_end", "technical_failure", "mute", "interrupted")
        ):
            self._invalidate_director()
        if result.accepted and action.kind not in (
            "tick",
            "question_finished",
            "output_cancelled",
            "reply_finished",
            "reply_cancelled",
        ):
            await self.cancel_output(
                interrupted=action.kind == "interrupted"
                or (action.kind == "request_end" and self._state.conversation_version == "v2")
            )
        if self._state.end_reason is not None:
            if self._ending_observer is not None:
                self._ending_observer()
            await self.cancel_output()
            await self._finish_terminal()
        elif result.accepted and self._ready:
            if action.kind == "request_end":
                if self._state.conversation_version == "v2":
                    self._ask_to_end()
                else:
                    await self._deliver(self._fixed_choice("line:confirm_end"), self._epoch)
            elif action.kind == "cancel_end" and self._state.conversation_version == "v2":
                self._end_prompt_started = False
                if self._state.stage == "waiting":
                    self._state = replace(self._state, answer_has_started=False, silence_ns=0)
                elif self._state.stage in ("cancelled", "interrupted"):
                    replay = self._authorize(Control("repeat", self._state.current_item_id), "")
                    if replay is not None:
                        self._task = asyncio.create_task(self._play_control(replay, self._epoch))
            elif action.kind == "resume":
                choice = self._fixed_choice("line:resume_after_pause")
                repeat = any(effect.kind == "repeat_needed" for effect in result.effects)
                self._task = asyncio.create_task(self._play_control(choice, self._epoch, repeat))
                await asyncio.sleep(0)
        return replace(result, state=self._state)

    async def tick(self) -> Transition:
        result = await self.handle(Action("tick", source="system"))
        if not self._closed and self._ready and self._state.conversation_version == "v2":
            await self._director_tick()
        if not self._closed and self._ready and self._task is None and self._can_nudge():
            choice = self._authorize(Control("nudge", self._state.current_item_id), "")
            if choice is not None:
                self._task = asyncio.create_task(self._play_control(choice, self._epoch))
                await asyncio.sleep(0)
        return replace(result, state=self._state)

    async def _play_control(self, choice: _Choice, epoch: int, repeat: bool = False) -> None:
        try:
            if epoch != self._epoch or (
                any(command.kind == "nudge" for command in choice.commands)
                and not self._can_nudge()
            ):
                return
            delivered = await self._deliver(choice, epoch)
            if repeat and delivered and self._epoch == epoch:
                repeated = self._authorize(Control("repeat", self._state.current_item_id), "")
                if repeated is not None:
                    await self._deliver(repeated, epoch)
        except asyncio.CancelledError:
            raise
        except Exception:
            await self.provider_failure()
        finally:
            if self._task is asyncio.current_task():
                self._task = None

    async def _finish_terminal(self) -> None:
        if self._terminal_handled or self._closed:
            return
        self._terminal_handled = True
        if self._ending_observer is not None:
            self._ending_observer()
        try:
            if self._ready:
                if self._state.end_reason == "hard_stop":
                    await self._deliver(self._fixed_choice("line:hard_stop"), self._epoch)
                elif self._state.end_reason == "user_ended":
                    await self._deliver(self._fixed_choice("line:ending_confirmed"), self._epoch)
        except Exception:
            self._count("provider_failures")
        finally:
            if self._terminal_observer is not None and self._context is not None:
                self._terminal_observer(
                    TerminalSnapshot(
                        self._state,
                        self._context,
                        self.history,
                        self._plan,
                        self._application,
                        self._metrics,
                    )
                )
            await self.aclose()

    async def aclose(self) -> None:
        if self._close_task is None:
            self._invalidate_director()
            self._closed = True
            self._epoch += 1
            task = self._task if self._task is not asyncio.current_task() else None
            if task is not None:
                task.cancel()
            self._close_task = asyncio.create_task(self._dispose(task))
        # Caller cancellation cannot strand the memory/resource owner midway through close.
        await asyncio.shield(self._close_task)

    async def _dispose(self, task: asyncio.Task[object] | None) -> None:
        try:
            warm = self._recovery_preparation
            if warm is not None and not warm.done() and not warm.cancelling():
                warm.cancel()
            for close in (self._speech.aclose, self._model.aclose):
                try:
                    async with asyncio.timeout(_CLEANUP_SECONDS):
                        await close()
                except (Exception, asyncio.CancelledError):
                    self._count("cleanup_failures")
            if warm is not None and not warm.done():
                await asyncio.wait((warm,), timeout=_CLEANUP_SECONDS)
                if not warm.done():
                    self._count("cleanup_failures")
            if task is not None:
                try:
                    async with asyncio.timeout(_CLEANUP_SECONDS):
                        await asyncio.gather(task, return_exceptions=True)
                except (Exception, asyncio.CancelledError):
                    self._count("cleanup_failures")
            planning = [t for t in (self._director_task, self._wording_task) if t is not None]
            if planning:
                completed, pending = await asyncio.wait(planning, timeout=_CLEANUP_SECONDS)
                if pending:
                    self._count("cleanup_failures")
                self._reap_director()
                if self._wording_task in completed:
                    self._wording_task = None
        finally:
            self._clear_private()

    def _clear_private(self) -> None:
        self._closed = True
        self._history.clear()
        self._last_follow_up = None
        self._assets.clear()
        self._items.clear()
        self._application = ()
        self._context = None
        self._answer_stamp = None
        self._director_transcript = DirectorTranscript()
        self._director_began = None
        self._director_candidate = None
        self._shortlists = None
        self._audio_observer = None
        self._caption_observer = None
        self._terminal_observer = None
        self._ending_observer = None
        self._ready = False


def coordinator_from_session(
    session: AgentSession[None],
    instructions: InstructionSets,
    selection: SelectionResult,
    *,
    target_minutes: Literal[15, 30],
    context: StudentContext,
    clock: Clock,
    rng: RandomSource,
    application_items: Sequence[NaturalItem] = (),
    red_flag_id: str | None = None,
    red_flag_wording: str | None = None,
    provider_recovery: bool = False,
    conversation_version: Literal["v1", "v2"] = "v1",
    shortlists: ShortlistResult | None = None,
) -> InterviewCoordinator:
    """Borrow verified #28 providers; use only with the structured, automatic-LLM-off host."""
    model = session.llm
    if not isinstance(model, LiveInterviewLLM):
        raise CoordinatorError("unsupported_runtime")
    return InterviewCoordinator(
        instructions,
        selection,
        target_minutes=target_minutes,
        context=context,
        clock=clock,
        rng=rng,
        model=LiveModelAdapter(model),
        speech=LiveKitSpeech(session, provider_recovery=provider_recovery),
        application_items=application_items,
        red_flag_id=red_flag_id,
        red_flag_wording=red_flag_wording,
        provider_recovery=provider_recovery,
        conversation_version=conversation_version,
        shortlists=shortlists,
    )
