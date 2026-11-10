"""Deterministic speech-delivery measurements (PRD FR-25/FR-37, Technical Spec §13).

The audio runtime assembles one ``AnswerTiming`` per student answer from its own
VAD/user-state events, optional word timings and the final transcript, all in
monotonic seconds from one injected clock. ``compute_delivery_metrics`` is pure:
no I/O, logging, persistence, inference or provider SDK. Its output carries only
aggregate numbers, their sources and availability reasons; transcript text and
per-word timing stay in caller memory and never cross the output boundary.

Approved rules (Spec §13):

- Pace: words ÷ total speaking time, where speaking time is the union of the
  student's VAD segments inside the answer window. Words come from word timings
  when supplied, otherwise from the final transcript (whitespace-delimited tokens
  containing a letter or digit).
- Long pauses: silences strictly longer than ``guide.long_pause_seconds`` (3 s)
  between speech inside one answer; the count and the longest such pause.
- Answer length: first speech to last speech, flagged under 30 s or over 3 min.
- Response start: end of the interviewer's prompt to the first speech; context only.
- Typed answers are skipped (FR-25). Accent and pronunciation are never measured.

Undecided measurements are withheld instead of invented:

- Fillers are ``not_preserved`` unless the transcription preserves disfluencies,
  and otherwise ``definition_pending``: no operational rule is approved for the
  listed "standalone like" or for abbreviations that collide with fillers.
- Speaking time (and so pace) from word timings alone is ``definition_pending``.

Conservative inclusion rules for cases the sources do not settle:

- Mixed typed/spoken answers are skipped like typed answers.
- Speech outside ``[window_start, window_end]`` is non-answer audio and is clipped
  away. Response start uses the unclipped onset, so speech already under way
  before the prompt ended is ``overlapped_prompt``, never a measured zero.
  Interviewer speech is not an input; only its prompt end time is used.
- A pause or disconnect overlapping an answer's measured range withholds that
  answer's timing (``suspended``) rather than subtracting the gap.
- Interrupted or incomplete answers report only response start.
- Malformed timing withholds the affected metrics (``invalid_timing``). Exact
  duplicates are ignored, overlapping speech is merged and order is normalized.
- Unavailable is never reported as zero. A measured zero (for example, no long
  pauses in a fully observed answer) means the source observed that outcome.

No value here is a competency score, and guide values are configuration only.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations, pairwise
from math import inf, isfinite
from re import compile as compile_pattern
from typing import Annotated, Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

SCHEMA_VERSION: Literal[1] = 1

InputMode = Literal["spoken", "typed", "mixed"]
TimingSource = Literal["word_timestamps", "vad_segments"]
WordSource = Literal["word_timestamps", "final_transcript"]
GuideFlag = Literal["under_guide", "over_guide"]
UnavailableReason = Literal[
    "typed_answer",
    "mixed_input",
    "incomplete_answer",
    "suspended",
    "missing_timing",
    "invalid_timing",
    "missing_transcript",
    "zero_duration",
    "no_speech",
    "no_words",
    "overlapped_prompt",
    "not_preserved",
    "definition_pending",
    "no_measured_answers",
]

_INPUT_MODES = frozenset(get_args(InputMode))
_SKIPPED: frozenset[UnavailableReason] = frozenset(("typed_answer", "mixed_input"))
_IDENTIFIER = compile_pattern(r"[A-Za-z0-9_-]{1,128}")
_LETTER_OR_DIGIT = compile_pattern(r"[^\W_]")
_Intervals = list[tuple[float, float]]


class DeliveryInputError(ValueError):
    """The runtime-assembled structure is invalid. Never carries input values."""

    def __init__(self) -> None:
        super().__init__("delivery_metrics: invalid_input")


# Inputs: ephemeral, caller-owned memory. Timing values are validated per metric.


@dataclass(frozen=True, slots=True)
class SpeechInterval:
    """One student VAD speech segment or one timed word, in monotonic seconds."""

    start: float
    end: float


@dataclass(frozen=True, slots=True)
class Suspension:
    """A paused or disconnected interval; ``end=None`` means it never ended."""

    start: float
    end: float | None


@dataclass(frozen=True, slots=True, repr=False)
class AnswerTiming:
    """Timing for one student answer, assembled by the audio runtime.

    ``window_start``/``window_end`` bound the student's answer turn (opened at the
    earlier of prompt playout end and a student barge-in). ``prompt_ended_at`` is
    when the interviewer turn preceding this answer finished playing.
    ``vad_segments`` and ``word_timings`` come from the student's microphone track
    only: ``None`` means the source was not supplied, ``()`` means it observed no
    speech. ``final_transcript`` is used only to count words in the fallback path.
    """

    answer_id: int
    input_mode: InputMode
    completed: bool
    window_start: float
    window_end: float
    prompt_ended_at: float | None = None
    vad_segments: tuple[SpeechInterval, ...] | None = None
    word_timings: tuple[SpeechInterval, ...] | None = None
    final_transcript: str | None = None
    disfluencies_preserved: bool = False
    item_id: str | None = None


@dataclass(frozen=True, slots=True)
class DeliveryInput:
    answers: tuple[AnswerTiming, ...]
    suspensions: tuple[Suspension, ...] = ()


# Outputs: aggregate measurements and availability states only.

NonNegativeSeconds = Annotated[float, Field(ge=0, allow_inf_nan=False)]
PositiveNumber = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0)]
AnswerCount = Annotated[int, Field(ge=1)]
Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]


class DeliveryModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
        alias_generator=to_camel,
        populate_by_name=True,
    )


class Unavailable(DeliveryModel):
    """No supported measurement; never a substitute for a measured zero."""

    status: Literal["unavailable"] = "unavailable"
    reason: UnavailableReason


class Duration(DeliveryModel):
    """Seconds measured from ``source``."""

    status: Literal["measured"] = "measured"
    seconds: NonNegativeSeconds
    source: TimingSource


class AnswerLength(Duration):
    """First speech to last speech; ``guide_flag`` applies the configured flags."""

    guide_flag: GuideFlag | None


class LongPauses(DeliveryModel):
    """Silences over the configured threshold between speech inside one answer."""

    status: Literal["measured"] = "measured"
    count: Count
    longest_seconds: PositiveNumber | None
    source: TimingSource

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.count == 0) != (self.longest_seconds is None):
            raise ValueError("invalid_pauses")
        return self


class Pace(DeliveryModel):
    """Words per minute of VAD speaking time; words from ``word_source``."""

    status: Literal["measured"] = "measured"
    words_per_minute: PositiveNumber
    timing_source: Literal["vad_segments"] = "vad_segments"
    word_source: WordSource


class SessionPace(DeliveryModel):
    """Pooled words ÷ pooled VAD speaking time over answers with measured pace."""

    status: Literal["measured"] = "measured"
    words_per_minute: PositiveNumber
    answer_count: AnswerCount


class SessionLongPauses(DeliveryModel):
    """Total long pauses and the longest, over answers with measured pauses."""

    status: Literal["measured"] = "measured"
    count: Count
    longest_seconds: PositiveNumber | None
    answer_count: AnswerCount

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.count == 0) != (self.longest_seconds is None):
            raise ValueError("invalid_pauses")
        return self


class DeliveryGuide(DeliveryModel):
    """Spec §13 guide values: configuration for display and flags, not grades."""

    pace_min_wpm: PositiveNumber = 120.0
    pace_max_wpm: PositiveNumber = 160.0
    filler_max_per_minute: PositiveNumber = 3.0
    long_pause_seconds: PositiveNumber = 3.0
    answer_typical_min_seconds: PositiveNumber = 60.0
    answer_typical_max_seconds: PositiveNumber = 150.0
    answer_flag_under_seconds: PositiveNumber = 30.0
    answer_flag_over_seconds: PositiveNumber = 180.0

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if not (
            self.pace_min_wpm < self.pace_max_wpm
            and self.answer_flag_under_seconds
            <= self.answer_typical_min_seconds
            < self.answer_typical_max_seconds
            <= self.answer_flag_over_seconds
        ):
            raise ValueError("invalid_guide")
        return self


DurationResult = Annotated[Duration | Unavailable, Field(discriminator="status")]
LengthResult = Annotated[AnswerLength | Unavailable, Field(discriminator="status")]
PausesResult = Annotated[LongPauses | Unavailable, Field(discriminator="status")]
PaceResult = Annotated[Pace | Unavailable, Field(discriminator="status")]


class AnswerDelivery(DeliveryModel):
    answer_id: Count
    item_id: Identifier | None
    input_mode: InputMode
    response_start: DurationResult
    answer_length: LengthResult
    speaking_duration: DurationResult
    long_pauses: PausesResult
    pace: PaceResult
    fillers: Unavailable


class DeliverySummary(DeliveryModel):
    answer_count: Count
    spoken_answer_count: Count
    typed_answer_count: Count
    mixed_answer_count: Count
    pace: Annotated[SessionPace | Unavailable, Field(discriminator="status")]
    long_pauses: Annotated[SessionLongPauses | Unavailable, Field(discriminator="status")]
    fillers: Unavailable


class DeliveryMetrics(DeliveryModel):
    schema_version: Literal[1]
    guide: DeliveryGuide
    summary: DeliverySummary
    answers: tuple[AnswerDelivery, ...]


DEFAULT_GUIDE = DeliveryGuide()


@dataclass(frozen=True, slots=True)
class _Result:
    delivery: AnswerDelivery
    pooled_pace: tuple[int, float] | None


@dataclass(frozen=True, slots=True)
class _Speech:
    intervals: _Intervals  # clipped to the answer window, sorted
    onset: float | None  # unclipped start of the earliest kept interval


def _time(value: object) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    moment = float(value)
    return moment if isfinite(moment) and moment >= 0 else None


def _window(answer: AnswerTiming) -> tuple[float, float] | None:
    start, end = _time(answer.window_start), _time(answer.window_end)
    return None if start is None or end is None or end < start else (start, end)


def _intervals(
    raw: tuple[SpeechInterval, ...] | None, start: float, end: float, *, instants: bool
) -> _Speech | UnavailableReason:
    """Validate, de-duplicate and clip speech to the answer window, sorted by time."""
    if raw is None:
        return "missing_timing"
    seen: set[tuple[float, float]] = set()
    clipped: _Intervals = []
    onset: float | None = None
    for item in raw:
        lo, hi = _time(item.start), _time(item.end)
        if lo is None or hi is None or hi < lo:
            return "invalid_timing"
        if (lo, hi) in seen:
            continue
        seen.add((lo, hi))
        if lo == hi:
            # A timed word can be instantaneous; a VAD segment of no length is not speech.
            if not (instants and start <= lo <= end):
                continue
            clipped.append((lo, hi))
        elif max(lo, start) < min(hi, end):
            clipped.append((max(lo, start), min(hi, end)))
        else:
            continue
        onset = lo if onset is None else min(onset, lo)
    return _Speech(sorted(clipped), onset)


def _merge(intervals: _Intervals) -> _Intervals:
    merged: _Intervals = []
    for lo, hi in intervals:
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def _count_words(text: str) -> int:
    return sum(1 for token in text.split() if _LETTER_OR_DIGIT.search(token))


def _prompt_end(value: float | None, window_end: float) -> float | UnavailableReason:
    if value is None:
        return "missing_timing"
    moment = _time(value)
    return "invalid_timing" if moment is None or moment > window_end else moment


def _suspensions(raw: tuple[Suspension, ...]) -> _Intervals | None:
    result: _Intervals = []
    for item in raw:
        start = _time(item.start)
        end = inf if item.end is None else _time(item.end)
        if start is None or end is None or end < start:
            return None
        if end > start:
            result.append((start, end))
    return result


def _conflicting_windows(answers: list[AnswerTiming]) -> set[int]:
    """Spoken answers whose windows overlap cannot both own the same speech."""
    windows = [
        (answer.answer_id, window)
        for answer in answers
        if answer.input_mode == "spoken" and (window := _window(answer)) is not None
    ]
    conflicts: set[int] = set()
    for (first, (start_a, end_a)), (second, (start_b, end_b)) in combinations(windows, 2):
        if start_a < end_b and start_b < end_a:
            conflicts.update((first, second))
    return conflicts


def _delivery(
    answer: AnswerTiming,
    *,
    response_start: Duration | Unavailable,
    answer_length: AnswerLength | Unavailable,
    speaking_duration: Duration | Unavailable,
    long_pauses: LongPauses | Unavailable,
    pace: Pace | Unavailable,
    fillers: Unavailable,
) -> AnswerDelivery:
    return AnswerDelivery(
        answer_id=answer.answer_id,
        item_id=answer.item_id,
        input_mode=answer.input_mode,
        response_start=response_start,
        answer_length=answer_length,
        speaking_duration=speaking_duration,
        long_pauses=long_pauses,
        pace=pace,
        fillers=fillers,
    )


def _withheld(answer: AnswerTiming, reason: UnavailableReason) -> _Result:
    missing = Unavailable(reason=reason)
    return _Result(
        _delivery(
            answer,
            response_start=missing,
            answer_length=missing,
            speaking_duration=missing,
            long_pauses=missing,
            pace=missing,
            fillers=missing,
        ),
        None,
    )


def _response_start(
    prompt: float | UnavailableReason,
    speech: _Speech | UnavailableReason,
    source: TimingSource,
) -> Duration | Unavailable:
    if isinstance(prompt, str):
        return Unavailable(reason=prompt)
    if isinstance(speech, str):
        return Unavailable(reason=speech)
    if speech.onset is None:
        return Unavailable(reason="no_speech")
    # The unclipped onset: speech already under way when the window opened did not
    # start at the window edge, so it must not become a measured zero.
    if speech.onset < prompt:
        return Unavailable(reason="overlapped_prompt")
    return Duration(seconds=speech.onset - prompt, source=source)


def _span_metrics(
    speech: _Speech | UnavailableReason, source: TimingSource, guide: DeliveryGuide
) -> tuple[AnswerLength | Unavailable, LongPauses | Unavailable]:
    if isinstance(speech, str) or not speech.intervals:
        missing = Unavailable(reason=speech if isinstance(speech, str) else "no_speech")
        return missing, missing
    merged = _merge(speech.intervals)
    seconds = merged[-1][1] - merged[0][0]
    if seconds == 0:
        missing = Unavailable(reason="zero_duration")
        return missing, missing
    flag: GuideFlag | None = (
        "under_guide"
        if seconds < guide.answer_flag_under_seconds
        else "over_guide"
        if seconds > guide.answer_flag_over_seconds
        else None
    )
    long = [
        after[0] - before[1]
        for before, after in pairwise(merged)
        if after[0] - before[1] > guide.long_pause_seconds
    ]
    return (
        AnswerLength(seconds=seconds, source=source, guide_flag=flag),
        LongPauses(count=len(long), longest_seconds=max(long, default=None), source=source),
    )


def _speaking_seconds(
    segments: _Speech | UnavailableReason, *, word_timings_supplied: bool
) -> float | UnavailableReason:
    if segments == "missing_timing" and word_timings_supplied:
        return "definition_pending"
    if isinstance(segments, str):
        return segments
    total = sum(hi - lo for lo, hi in _merge(segments.intervals))
    return total if total > 0 else "no_speech"


def _pace(
    speaking: float | UnavailableReason,
    words: _Speech | UnavailableReason,
    transcript: str | None,
) -> tuple[Pace | Unavailable, tuple[int, float] | None]:
    if isinstance(speaking, str):
        return Unavailable(reason=speaking), None
    source: WordSource
    if words != "missing_timing":
        if isinstance(words, str):
            return Unavailable(reason=words), None
        count, source = len(words.intervals), "word_timestamps"
    elif transcript is None:
        return Unavailable(reason="missing_transcript"), None
    else:
        count, source = _count_words(transcript), "final_transcript"
    if count == 0:
        return Unavailable(reason="no_words"), None
    return Pace(words_per_minute=count * 60 / speaking, word_source=source), (count, speaking)


def _measure(
    answer: AnswerTiming,
    suspensions: _Intervals | None,
    conflicted: bool,
    guide: DeliveryGuide,
) -> _Result:
    if answer.input_mode != "spoken":
        return _withheld(answer, "typed_answer" if answer.input_mode == "typed" else "mixed_input")
    window = _window(answer)
    if window is None or suspensions is None or conflicted:
        return _withheld(answer, "invalid_timing")
    start, end = window
    if end == start:
        return _withheld(answer, "zero_duration")
    prompt = _prompt_end(answer.prompt_ended_at, end)
    earliest = min(start, prompt) if isinstance(prompt, float) else start
    if any(lo < end and earliest < hi for lo, hi in suspensions):
        return _withheld(answer, "suspended")

    words = _intervals(answer.word_timings, start, end, instants=True)
    segments = _intervals(answer.vad_segments, start, end, instants=False)
    # Word timings are the preferred span source; VAD segments are the fallback.
    source: TimingSource = "word_timestamps" if answer.word_timings is not None else "vad_segments"
    speech = words if source == "word_timestamps" else segments
    response_start = _response_start(prompt, speech, source)
    fillers = Unavailable(
        reason="definition_pending" if answer.disfluencies_preserved else "not_preserved"
    )
    if not answer.completed:
        incomplete = Unavailable(reason="incomplete_answer")
        return _Result(
            _delivery(
                answer,
                response_start=response_start,
                answer_length=incomplete,
                speaking_duration=incomplete,
                long_pauses=incomplete,
                pace=incomplete,
                fillers=fillers,
            ),
            None,
        )

    answer_length, long_pauses = _span_metrics(speech, source, guide)
    speaking = _speaking_seconds(segments, word_timings_supplied=answer.word_timings is not None)
    pace, pooled = _pace(speaking, words, answer.final_transcript)
    return _Result(
        _delivery(
            answer,
            response_start=response_start,
            answer_length=answer_length,
            speaking_duration=(
                Unavailable(reason=speaking)
                if isinstance(speaking, str)
                else Duration(seconds=speaking, source="vad_segments")
            ),
            long_pauses=long_pauses,
            pace=pace,
            fillers=fillers,
        ),
        pooled,
    )


def _common_reason(results: Sequence[BaseModel]) -> UnavailableReason:
    """One shared reason, else generic. Skipped typed/mixed answers do not mask why
    spoken answers are unavailable."""
    reasons = {result.reason for result in results if isinstance(result, Unavailable)}
    if reasons - _SKIPPED:
        reasons -= _SKIPPED
    return reasons.pop() if len(reasons) == 1 else "no_measured_answers"


def _summary(answers: list[AnswerTiming], results: list[_Result]) -> DeliverySummary:
    deliveries = [result.delivery for result in results]
    pooled = [result.pooled_pace for result in results if result.pooled_pace is not None]
    pace: SessionPace | Unavailable = (
        SessionPace(
            words_per_minute=sum(words for words, _ in pooled)
            * 60
            / sum(seconds for _, seconds in pooled),
            answer_count=len(pooled),
        )
        if pooled
        else Unavailable(reason=_common_reason([item.pace for item in deliveries]))
    )
    measured = [item.long_pauses for item in deliveries if isinstance(item.long_pauses, LongPauses)]
    long_pauses: SessionLongPauses | Unavailable = (
        SessionLongPauses(
            count=sum(item.count for item in measured),
            longest_seconds=max(
                (item.longest_seconds for item in measured if item.longest_seconds is not None),
                default=None,
            ),
            answer_count=len(measured),
        )
        if measured
        else Unavailable(reason=_common_reason([item.long_pauses for item in deliveries]))
    )
    modes = [answer.input_mode for answer in answers]
    return DeliverySummary(
        answer_count=len(answers),
        spoken_answer_count=modes.count("spoken"),
        typed_answer_count=modes.count("typed"),
        mixed_answer_count=modes.count("mixed"),
        pace=pace,
        long_pauses=long_pauses,
        fillers=Unavailable(reason=_common_reason([item.fillers for item in deliveries])),
    )


def _check_structure(timing: object, guide: object) -> list[AnswerTiming]:
    """Reject runtime assembly errors; provider timing values are judged per metric."""
    if (
        not isinstance(timing, DeliveryInput)
        or not isinstance(guide, DeliveryGuide)
        or not isinstance(timing.answers, tuple)
        or not isinstance(timing.suspensions, tuple)
        or not all(isinstance(item, Suspension) for item in timing.suspensions)
    ):
        raise DeliveryInputError()
    seen: set[int] = set()
    for answer in timing.answers:
        if (
            not isinstance(answer, AnswerTiming)
            or type(answer.answer_id) is not int
            or answer.answer_id < 0
            or answer.answer_id in seen
            or answer.input_mode not in _INPUT_MODES
            or type(answer.completed) is not bool
            or type(answer.disfluencies_preserved) is not bool
            or not (answer.item_id is None or _is_identifier(answer.item_id))
            or not (answer.final_transcript is None or isinstance(answer.final_transcript, str))
            or not _is_interval_tuple(answer.vad_segments)
            or not _is_interval_tuple(answer.word_timings)
        ):
            raise DeliveryInputError()
        seen.add(answer.answer_id)
    return sorted(timing.answers, key=lambda answer: answer.answer_id)


def _is_identifier(value: object) -> bool:
    return isinstance(value, str) and _IDENTIFIER.fullmatch(value) is not None


def _is_interval_tuple(value: object) -> bool:
    return value is None or (
        isinstance(value, tuple) and all(isinstance(item, SpeechInterval) for item in value)
    )


def compute_delivery_metrics(
    timing: DeliveryInput, guide: DeliveryGuide = DEFAULT_GUIDE
) -> DeliveryMetrics:
    """Measure delivery for one interview; pure and deterministic.

    Raises ``DeliveryInputError`` only for runtime assembly errors (wrong types,
    duplicate answer IDs). Malformed provider timing never raises; it yields
    ``Unavailable`` results for the affected metrics.
    """
    answers = _check_structure(timing, guide)
    suspensions = _suspensions(timing.suspensions)
    conflicts = _conflicting_windows(answers)
    results = [
        _measure(answer, suspensions, answer.answer_id in conflicts, guide) for answer in answers
    ]
    return DeliveryMetrics(
        schema_version=SCHEMA_VERSION,
        guide=guide,
        summary=_summary(answers, results),
        answers=tuple(result.delivery for result in results),
    )
