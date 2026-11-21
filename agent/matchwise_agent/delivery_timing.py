"""Delivery-metric inputs for the live agent (#120, FR-37). Numbers only.

The collector keeps, in one monotonic clock: the student's speaking intervals
(from the SDK's user-state events), when each interviewer turn stopped playing
(agent-state events), pause and disconnect intervals (runtime state), and per
finalized student answer its window, item ID, typed flag and **word count**. It
never keeps transcript text: words are counted when the turn is finalized and the
text is not stored. At the ending, `metrics()` runs the existing pure
`compute_delivery_metrics` (Technical Specification 13). Filler words are always
reported unavailable by that function; Soniox disfluency preservation is not
assumed. Accent and pronunciation are never measured.
"""

import re
import time
from collections.abc import Callable, Mapping

from matchwise_core.metrics.delivery import (
    AnswerTiming,
    DeliveryInput,
    DeliveryMetrics,
    SpeechInterval,
    Suspension,
    compute_delivery_metrics,
)

from .prompts import ConversationTurn

MAX_ANSWERS = 64
MAX_INTERVALS = 4096
_WORD = re.compile(r"\S*[A-Za-z0-9]\S*")


class DeliveryTimingCollector:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._speaking_since: float | None = None
        self._speech: list[SpeechInterval] = []
        self._prompt_ended_at: float | None = None
        self._window_start: float | None = None
        self._suspended_since: float | None = None
        self._suspensions: list[Suspension] = []
        self._answers: list[AnswerTiming] = []
        self._duplicates: set[int] = set()
        self._closed = False

    # SDK events -----------------------------------------------------------------

    def user_state(self, state: str) -> None:
        if self._closed:
            return
        now = self._clock()
        if state == "speaking":
            if self._speaking_since is None:
                self._speaking_since = now
        elif self._speaking_since is not None:
            if len(self._speech) < MAX_INTERVALS:
                self._speech.append(SpeechInterval(self._speaking_since, now))
            self._speaking_since = None

    def agent_state(self, old: str, new: str) -> None:
        if self._closed:
            return
        if old == "speaking" and new != "speaking":
            # The interviewer's turn finished playing: the student's window opens.
            self._prompt_ended_at = self._window_start = self._clock()

    # Runtime observations --------------------------------------------------------

    def suspended(self, value: bool) -> None:
        """Paused or disconnected (from the runtime's authoritative state)."""
        if self._closed:
            return
        now = self._clock()
        if value and self._suspended_since is None:
            self._suspended_since = now
        elif not value and self._suspended_since is not None:
            if len(self._suspensions) < MAX_INTERVALS:
                self._suspensions.append(Suspension(self._suspended_since, now))
            self._suspended_since = None

    def turn(self, turn: ConversationTurn) -> None:
        """A finalized turn. Only a student turn's window, ID, mode and word count stay."""
        if self._closed or turn.role != "user":
            return
        now = self._clock()
        identity = turn.history_index
        if identity is None:
            self._window_start = now
            return
        if any(answer.answer_id == identity for answer in self._answers):
            self._duplicates.add(identity)
            self._window_start = now
            return
        if len(self._answers) >= MAX_ANSWERS:
            self._window_start = now
            return
        words = len(_WORD.findall(turn.text))
        start = self._window_start if self._window_start is not None else now
        self._answers.append(
            AnswerTiming(
                answer_id=identity,
                input_mode="typed" if turn.typed else "spoken",
                completed=True,
                window_start=start,
                window_end=max(start, now),
                prompt_ended_at=self._prompt_ended_at,
                vad_segments=None if turn.typed else (),
                # The core function only counts tokens; the text itself is not kept.
                final_transcript=" ".join(["w"] * words),
                item_id=turn.item_id,
            )
        )
        self._window_start = now

    # Ending -----------------------------------------------------------------------

    def metrics(self, eligible: Mapping[int, tuple[str, bool]]) -> DeliveryMetrics | None:
        """Close the collector and compute for the report's own answers.

        `eligible` maps the exact history index to its approved item ID and typed
        flag. Unknown, duplicate or mismatched answers, and spoken
        answers to an item that was answered by typing, are dropped, so the delivery
        numbers always match what the evaluator accepts. `None` when no spoken answer
        remains.
        """
        if self._closed:
            return None
        now = self._clock()
        self.user_state("listening")
        if self._suspended_since is not None:
            self._suspensions.append(Suspension(self._suspended_since, None))
        self._closed = True
        typed_items = {item for item, typed in eligible.values() if typed}
        speech = tuple(self._speech)
        answers = tuple(
            answer
            if answer.input_mode == "typed"
            else AnswerTiming(
                answer_id=answer.answer_id,
                input_mode=answer.input_mode,
                completed=answer.completed,
                window_start=answer.window_start,
                window_end=answer.window_end,
                prompt_ended_at=answer.prompt_ended_at,
                vad_segments=tuple(
                    interval
                    for interval in speech
                    if interval.end > answer.window_start and interval.start < answer.window_end
                ),
                final_transcript=answer.final_transcript,
                item_id=answer.item_id,
            )
            for answer in self._answers
            if answer.answer_id not in self._duplicates
            and eligible.get(answer.answer_id) == (answer.item_id, answer.input_mode == "typed")
            and not (answer.item_id in typed_items and answer.input_mode == "spoken")
            and answer.window_end <= now
        )
        suspensions = tuple(self._suspensions)
        self._speech.clear()
        self._answers.clear()
        self._duplicates.clear()
        self._suspensions.clear()
        if not any(answer.input_mode == "spoken" for answer in answers):
            return None
        try:
            return compute_delivery_metrics(DeliveryInput(answers, suspensions))
        except Exception:
            return None
