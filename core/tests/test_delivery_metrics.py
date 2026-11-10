"""Fictional timings only: no audio, recordings, applicant text or provider calls."""

import json
import logging
import random
from dataclasses import fields, replace
from typing import Any, cast

import pytest
from matchwise_core.metrics import (
    DEFAULT_GUIDE,
    AnswerLength,
    AnswerTiming,
    DeliveryGuide,
    DeliveryInput,
    DeliveryInputError,
    DeliveryMetrics,
    Duration,
    GuideFlag,
    LongPauses,
    Pace,
    SessionLongPauses,
    SessionPace,
    SpeechInterval,
    Suspension,
    Unavailable,
    UnavailableReason,
    compute_delivery_metrics,
)
from pydantic import ValidationError

CANARY = "SYNTHETIC_TRANSCRIPT_CANARY"
Span = tuple[float, float]


def transcript(word_count: int) -> str:
    return " ".join(["synthetic"] * word_count)


HUNDRED_WORDS = transcript(100)
BASE_VAD: tuple[Span, ...] = ((101.5, 111.5), (115.0, 135.0), (136.0, 146.0))
WORDS: tuple[Span, ...] = (
    (101.0, 101.5),
    (101.5, 102.0),
    (102.25, 102.75),
    (106.0, 106.5),
    (106.5, 107.0),
    (107.0, 107.5),
)
SPEECH_METRICS = ("answer_length", "speaking_duration", "long_pauses", "pace")
ALL_METRICS = ("response_start", *SPEECH_METRICS, "fillers")


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self._now = start

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> float:
        self._now += seconds
        return self._now


class ScriptedAnswer:
    """Records fictional VAD timing on a fake clock after a prompt finishes."""

    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self.prompt_ended_at = clock.now()
        self.segments: list[SpeechInterval] = []

    def silence(self, seconds: float) -> None:
        self._clock.advance(seconds)

    def speak(self, seconds: float) -> None:
        start = self._clock.now()
        self.segments.append(SpeechInterval(start, self._clock.advance(seconds)))

    def finish(self, answer_id: int, word_count: int) -> AnswerTiming:
        return AnswerTiming(
            answer_id=answer_id,
            input_mode="spoken",
            completed=True,
            window_start=self.prompt_ended_at,
            window_end=self._clock.now(),
            prompt_ended_at=self.prompt_ended_at,
            vad_segments=tuple(self.segments),
            final_transcript=transcript(word_count),
            item_id=f"PROF-{answer_id}",
        )


def intervals(spans: tuple[Span, ...] | None) -> tuple[SpeechInterval, ...] | None:
    return None if spans is None else tuple(SpeechInterval(lo, hi) for lo, hi in spans)


def spoken(
    answer_id: int = 1,
    *,
    window: Span = (100.0, 160.0),
    prompt: float | None = 100.0,
    vad: tuple[Span, ...] | None = BASE_VAD,
    words: tuple[Span, ...] | None = None,
    text: str | None = HUNDRED_WORDS,
    completed: bool = True,
    preserved: bool = False,
    item_id: str | None = "PROF-1",
) -> AnswerTiming:
    return AnswerTiming(
        answer_id=answer_id,
        input_mode="spoken",
        completed=completed,
        window_start=window[0],
        window_end=window[1],
        prompt_ended_at=prompt,
        vad_segments=intervals(vad),
        word_timings=intervals(words),
        final_transcript=text,
        disfluencies_preserved=preserved,
        item_id=item_id,
    )


def measure(*answers: AnswerTiming, suspensions: tuple[Suspension, ...] = ()) -> DeliveryMetrics:
    return compute_delivery_metrics(DeliveryInput(answers, suspensions))


def only(*answers: AnswerTiming, suspensions: tuple[Suspension, ...] = ()) -> Any:
    result = measure(*answers, suspensions=suspensions)
    assert len(result.answers) == 1
    return result.answers[0]


def reasons(answer: Any, names: tuple[str, ...] = ALL_METRICS) -> dict[str, str | None]:
    return {
        name: value.reason if isinstance(value := getattr(answer, name), Unavailable) else None
        for name in names
    }


def test_fallback_path_computes_exact_spec_metrics() -> None:
    answer = only(spoken())

    assert answer.response_start == Duration(seconds=1.5, source="vad_segments")
    assert answer.answer_length == AnswerLength(
        seconds=44.5, source="vad_segments", guide_flag=None
    )
    assert answer.speaking_duration == Duration(seconds=40.0, source="vad_segments")
    assert answer.long_pauses == LongPauses(count=1, longest_seconds=3.5, source="vad_segments")
    assert answer.pace == Pace(words_per_minute=150.0, word_source="final_transcript")
    assert answer.fillers == Unavailable(reason="not_preserved")
    assert (answer.answer_id, answer.item_id, answer.input_mode) == (1, "PROF-1", "spoken")


def test_word_timestamps_are_preferred_for_span_metrics() -> None:
    answer = only(spoken(vad=((100.75, 103.0), (105.75, 108.0)), words=WORDS))

    # VAD would report 0.75 s and a 6.0 s span; the first word is authoritative.
    assert answer.response_start == Duration(seconds=1.0, source="word_timestamps")
    assert answer.answer_length == AnswerLength(
        seconds=6.5, source="word_timestamps", guide_flag="under_guide"
    )
    assert answer.long_pauses == LongPauses(count=1, longest_seconds=3.25, source="word_timestamps")
    # Approved pace denominator stays VAD speaking time; words come from timings.
    assert answer.speaking_duration == Duration(seconds=4.5, source="vad_segments")
    assert answer.pace == Pace(words_per_minute=80.0, word_source="word_timestamps")


def test_word_timestamps_without_vad_leave_speaking_time_pending() -> None:
    answer = only(spoken(vad=None, words=WORDS))

    assert reasons(answer) == {
        "response_start": None,
        "answer_length": None,
        "speaking_duration": "definition_pending",
        "long_pauses": None,
        "pace": "definition_pending",
        "fillers": "not_preserved",
    }


@pytest.mark.parametrize(
    ("second_start", "count", "longest"),
    [(105.0, 0, None), (105.25, 1, 3.25), (105.0000001, 1, 105.0000001 - 102.0)],
)
def test_long_pause_threshold_is_strictly_greater_than_three_seconds(
    second_start: float, count: int, longest: float | None
) -> None:
    answer = only(spoken(vad=((101.0, 102.0), (second_start, 106.0))))

    # A fully observed answer without long pauses is a measured zero.
    assert answer.long_pauses == LongPauses(
        count=count, longest_seconds=longest, source="vad_segments"
    )


@pytest.mark.parametrize(
    ("length", "flag"),
    [(29.5, "under_guide"), (30.0, None), (180.0, None), (180.5, "over_guide")],
)
def test_answer_length_flags_use_configured_boundaries(
    length: float, flag: GuideFlag | None
) -> None:
    answer = only(spoken(window=(100.0, 400.0), vad=((101.0, 101.0 + length),)))

    assert answer.answer_length == AnswerLength(
        seconds=length, source="vad_segments", guide_flag=flag
    )


def test_guide_is_configuration_and_validated() -> None:
    guide = DeliveryGuide(long_pause_seconds=0.5)
    result = compute_delivery_metrics(DeliveryInput((spoken(),)), guide)

    assert result.guide == guide
    assert result.answers[0].long_pauses == LongPauses(
        count=2, longest_seconds=3.5, source="vad_segments"
    )
    assert DEFAULT_GUIDE.model_dump() == {
        "pace_min_wpm": 120.0,
        "pace_max_wpm": 160.0,
        "filler_max_per_minute": 3.0,
        "long_pause_seconds": 3.0,
        "answer_typical_min_seconds": 60.0,
        "answer_typical_max_seconds": 150.0,
        "answer_flag_under_seconds": 30.0,
        "answer_flag_over_seconds": 180.0,
    }
    for invalid in (
        {"pace_min_wpm": 170.0},
        {"answer_flag_under_seconds": 90.0},
        {"answer_typical_max_seconds": 200.0},
        {"long_pause_seconds": 0.0},
        {"long_pause_seconds": float("nan")},
        {"long_pause_seconds": "3"},
    ):
        with pytest.raises(ValidationError):
            DeliveryGuide(**cast(dict[str, Any], invalid))


@pytest.mark.parametrize(("mode", "reason"), [("typed", "typed_answer"), ("mixed", "mixed_input")])
def test_typed_and_mixed_answers_are_skipped(mode: str, reason: UnavailableReason) -> None:
    answer = replace(spoken(words=WORDS), input_mode=cast(Any, mode))
    result = measure(answer)

    assert reasons(result.answers[0]) == dict.fromkeys(ALL_METRICS, reason)
    assert result.summary.pace == Unavailable(reason=reason)
    assert result.summary.fillers == Unavailable(reason=reason)


def test_mixed_session_pools_only_spoken_answers_on_a_fake_clock() -> None:
    clock = FakeClock()
    first = ScriptedAnswer(clock)
    first.silence(2.0)
    first.speak(10.0)
    first.silence(4.0)
    first.speak(20.0)
    spoken_first = first.finish(1, 75)
    clock.advance(5.0)
    typed_start = clock.now()
    clock.advance(30.0)
    typed = AnswerTiming(
        answer_id=2,
        input_mode="typed",
        completed=True,
        window_start=typed_start,
        window_end=clock.now(),
        prompt_ended_at=typed_start,
        vad_segments=(SpeechInterval(typed_start, clock.now()),),
        final_transcript=transcript(500),
        item_id="TEAM-1",
    )
    clock.advance(5.0)
    third = ScriptedAnswer(clock)
    third.silence(1.0)
    third.speak(12.0)
    third.silence(3.5)
    third.speak(12.0)
    spoken_third = third.finish(3, 48)

    result = measure(spoken_third, typed, spoken_first)

    assert [answer.answer_id for answer in result.answers] == [1, 2, 3]
    assert result.answers[0].pace == Pace(words_per_minute=150.0, word_source="final_transcript")
    assert result.answers[2].pace == Pace(words_per_minute=120.0, word_source="final_transcript")
    assert result.answers[1].pace == Unavailable(reason="typed_answer")
    summary = result.summary
    assert (summary.answer_count, summary.spoken_answer_count) == (3, 2)
    assert (summary.typed_answer_count, summary.mixed_answer_count) == (1, 0)
    assert summary.pace == SessionPace(words_per_minute=123 * 60 / 54, answer_count=2)
    assert summary.long_pauses == SessionLongPauses(count=2, longest_seconds=4.0, answer_count=2)
    assert summary.fillers == Unavailable(reason="not_preserved")


def test_empty_and_zero_duration_answers_never_divide_or_report_zero() -> None:
    zero_window = only(spoken(window=(100.0, 100.0), prompt=100.0))
    assert reasons(zero_window) == dict.fromkeys(ALL_METRICS, "zero_duration")

    for silent in (spoken(vad=()), spoken(vad=((120.0, 120.0),))):
        assert reasons(only(silent)) == {
            **dict.fromkeys(("response_start", *SPEECH_METRICS), "no_speech"),
            "fillers": "not_preserved",
        }

    for text in ("", "  -- ... ,  "):
        answer = only(spoken(text=text))
        assert answer.pace == Unavailable(reason="no_words")
        assert answer.speaking_duration == Duration(seconds=40.0, source="vad_segments")

    assert only(spoken(text=None)).pace == Unavailable(reason="missing_transcript")
    assert only(spoken(vad=((100.75, 103.0),), words=())).pace == Unavailable(reason="no_words")
    instant = only(spoken(vad=None, words=((101.0, 101.0),)))
    assert instant.response_start == Duration(seconds=1.0, source="word_timestamps")
    assert reasons(instant, ("answer_length", "long_pauses")) == dict.fromkeys(
        ("answer_length", "long_pauses"), "zero_duration"
    )


def test_word_count_uses_letter_or_digit_tokens() -> None:
    answer = only(spoken(vad=((101.0, 107.0),), text="One, two -- don't 3 steps... _ !"))

    assert answer.pace == Pace(words_per_minute=50.0, word_source="final_transcript")


def test_missing_sources_are_unavailable_not_zero() -> None:
    assert reasons(only(spoken(vad=None, words=None))) == {
        **dict.fromkeys(("response_start", *SPEECH_METRICS), "missing_timing"),
        "fillers": "not_preserved",
    }
    no_prompt = only(spoken(prompt=None))
    assert no_prompt.response_start == Unavailable(reason="missing_timing")
    assert no_prompt.pace == Pace(words_per_minute=150.0, word_source="final_transcript")


def test_response_start_can_be_a_measured_zero() -> None:
    answer = only(spoken(vad=((100.0, 110.0),), text=transcript(25)))

    assert answer.response_start == Duration(seconds=0.0, source="vad_segments")


@pytest.mark.parametrize(
    ("suspension", "prompt", "suspended"),
    [
        (Suspension(120.0, 125.0), 100.0, True),
        (Suspension(100.5, 101.0), 100.0, True),
        (Suspension(150.0, None), 100.0, True),
        (Suspension(96.0, 97.0), 95.0, True),
        (Suspension(90.0, 100.0), 100.0, False),
        (Suspension(160.0, 170.0), 100.0, False),
        (Suspension(120.0, 120.0), 100.0, False),
        (Suspension(96.0, 97.0), 100.0, False),
    ],
)
def test_pauses_and_disconnects_withhold_overlapping_answers(
    suspension: Suspension, prompt: float, suspended: bool
) -> None:
    answer = only(spoken(prompt=prompt), suspensions=(suspension,))

    if suspended:
        assert reasons(answer) == dict.fromkeys(ALL_METRICS, "suspended")
    else:
        assert answer.pace == Pace(words_per_minute=150.0, word_source="final_transcript")
        assert isinstance(answer.response_start, Duration)


def test_incomplete_answers_report_only_response_start() -> None:
    result = measure(spoken(completed=False))
    answer = result.answers[0]

    assert answer.response_start == Duration(seconds=1.5, source="vad_segments")
    assert reasons(answer) == {
        "response_start": None,
        **dict.fromkeys(SPEECH_METRICS, "incomplete_answer"),
        "fillers": "not_preserved",
    }
    assert result.summary.pace == Unavailable(reason="incomplete_answer")
    assert result.summary.long_pauses == Unavailable(reason="incomplete_answer")


def test_duplicate_delayed_and_overlapping_events_are_normalized() -> None:
    clean = only(spoken(vad=((100.75, 103.0), (105.75, 108.0)), words=WORDS))
    shuffled_words = list(WORDS) + [WORDS[0], WORDS[3]]
    random.Random(25).shuffle(shuffled_words)
    noisy = only(
        spoken(
            vad=((105.75, 108.0), (100.75, 103.0), (105.75, 108.0), (101.0, 102.5)),
            words=tuple(shuffled_words),
        )
    )

    assert noisy == clean
    overlapping = only(spoken(vad=((101.5, 111.5), (110.0, 113.0)), text=transcript(23)))
    assert overlapping.speaking_duration == Duration(seconds=11.5, source="vad_segments")
    assert overlapping.pace == Pace(words_per_minute=120.0, word_source="final_transcript")


BAD_VALUES: list[Any] = [float("nan"), float("inf"), -1.0, True, "101.0", None]


@pytest.mark.parametrize("bad", BAD_VALUES)
def test_malformed_vad_withholds_vad_metrics(bad: Any) -> None:
    malformed = (SpeechInterval(101.5, 111.5), SpeechInterval(cast(float, bad), 120.0))
    vad_only = only(replace(spoken(), vad_segments=malformed))
    assert reasons(vad_only) == {
        **dict.fromkeys(("response_start", *SPEECH_METRICS), "invalid_timing"),
        "fillers": "not_preserved",
    }

    with_words = only(replace(spoken(words=WORDS), vad_segments=malformed))
    assert reasons(with_words) == {
        "response_start": None,
        "answer_length": None,
        "speaking_duration": "invalid_timing",
        "long_pauses": None,
        "pace": "invalid_timing",
        "fillers": "not_preserved",
    }


def test_reversed_word_timing_withholds_word_metrics() -> None:
    answer = only(spoken(words=(*WORDS, (110.0, 109.0))))

    assert reasons(answer) == {
        "response_start": "invalid_timing",
        "answer_length": "invalid_timing",
        "speaking_duration": None,
        "long_pauses": "invalid_timing",
        "pace": "invalid_timing",
        "fillers": "not_preserved",
    }


@pytest.mark.parametrize("window", [(160.0, 100.0), (float("nan"), 160.0), (-5.0, 160.0)])
def test_inconsistent_windows_are_invalid(window: Span) -> None:
    assert reasons(only(spoken(window=window))) == dict.fromkeys(ALL_METRICS, "invalid_timing")


@pytest.mark.parametrize("prompt", [161.0, float("nan"), -1.0])
def test_invalid_prompt_end_only_affects_response_start(prompt: float) -> None:
    answer = only(spoken(prompt=prompt))

    assert answer.response_start == Unavailable(reason="invalid_timing")
    assert answer.pace == Pace(words_per_minute=150.0, word_source="final_transcript")


def test_malformed_suspensions_invalidate_spoken_timing() -> None:
    typed = replace(spoken(2, window=(200.0, 220.0)), input_mode="typed")
    result = measure(spoken(), typed, suspensions=(Suspension(130.0, 120.0),))

    assert reasons(result.answers[0]) == dict.fromkeys(ALL_METRICS, "invalid_timing")
    assert reasons(result.answers[1]) == dict.fromkeys(ALL_METRICS, "typed_answer")
    assert result.summary.pace == Unavailable(reason="invalid_timing")


def test_overlapping_answer_windows_are_inconsistent() -> None:
    later = spoken(2, window=(150.0, 200.0), prompt=150.0, vad=((151.0, 161.0),))
    touching = spoken(3, window=(200.0, 230.0), prompt=200.0, vad=((201.0, 211.0),))
    typed = replace(spoken(4, window=(205.0, 215.0)), input_mode="typed")
    result = measure(spoken(), later, touching, typed)

    assert reasons(result.answers[0]) == dict.fromkeys(ALL_METRICS, "invalid_timing")
    assert reasons(result.answers[1]) == dict.fromkeys(ALL_METRICS, "invalid_timing")
    assert isinstance(result.answers[2].pace, Pace)


def test_non_answer_audio_and_prompt_overlap_are_excluded() -> None:
    answer = only(spoken(vad=((90.0, 99.0), (101.0, 111.0), (160.0, 170.0)), text=transcript(20)))
    assert answer.response_start == Duration(seconds=1.0, source="vad_segments")
    assert answer.speaking_duration == Duration(seconds=10.0, source="vad_segments")
    assert answer.pace == Pace(words_per_minute=120.0, word_source="final_transcript")

    # Speech under way before the prompt ended is not a measured zero start.
    straddling = only(spoken(vad=((99.5, 110.0),), text=transcript(20)))
    assert straddling.response_start == Unavailable(reason="overlapped_prompt")
    assert straddling.speaking_duration == Duration(seconds=10.0, source="vad_segments")

    barge_in = only(spoken(window=(98.0, 160.0), vad=((98.5, 108.5),), text=transcript(20)))
    assert barge_in.response_start == Unavailable(reason="overlapped_prompt")
    assert barge_in.answer_length == AnswerLength(
        seconds=10.0, source="vad_segments", guide_flag="under_guide"
    )


def test_fillers_are_unavailable_rather_than_zero() -> None:
    result = measure(spoken(1), spoken(2, window=(200.0, 260.0), prompt=200.0, vad=()))
    assert [answer.fillers for answer in result.answers] == [
        Unavailable(reason="not_preserved")
    ] * 2
    assert result.summary.fillers == Unavailable(reason="not_preserved")

    preserved = measure(spoken(preserved=True))
    assert preserved.answers[0].fillers == Unavailable(reason="definition_pending")
    assert preserved.summary.fillers == Unavailable(reason="definition_pending")

    mixed = measure(spoken(1), spoken(2, window=(200.0, 260.0), prompt=200.0, preserved=True))
    assert mixed.summary.fillers == Unavailable(reason="no_measured_answers")


def test_empty_session_is_unavailable() -> None:
    result = compute_delivery_metrics(DeliveryInput(()))

    assert result.summary.answer_count == 0
    assert result.summary.pace == Unavailable(reason="no_measured_answers")
    assert result.summary.long_pauses == Unavailable(reason="no_measured_answers")
    assert result.answers == ()

    skipped = measure(
        replace(spoken(1), input_mode="typed"),
        replace(spoken(2, window=(200.0, 260.0), prompt=200.0), input_mode="mixed"),
    )
    assert skipped.summary.pace == Unavailable(reason="no_measured_answers")
    assert (skipped.summary.typed_answer_count, skipped.summary.mixed_answer_count) == (1, 1)


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _keys(item)}
    return set()


def test_output_crosses_only_aggregates_and_states(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    answer = spoken(words=WORDS, text=f"{CANARY} synthetic words", preserved=True)
    timing = DeliveryInput((answer,))
    result = compute_delivery_metrics(timing)
    encoded = result.model_dump_json(by_alias=True)

    assert CANARY not in encoded
    assert CANARY not in repr(answer) and CANARY not in repr(timing)
    assert CANARY not in repr(result)
    assert not caplog.records
    assert capsys.readouterr() == ("", "")
    assert _keys(json.loads(encoded)) == {
        "schemaVersion",
        "guide",
        "paceMinWpm",
        "paceMaxWpm",
        "fillerMaxPerMinute",
        "longPauseSeconds",
        "answerTypicalMinSeconds",
        "answerTypicalMaxSeconds",
        "answerFlagUnderSeconds",
        "answerFlagOverSeconds",
        "summary",
        "answerCount",
        "spokenAnswerCount",
        "typedAnswerCount",
        "mixedAnswerCount",
        "answers",
        "answerId",
        "itemId",
        "inputMode",
        "responseStart",
        "answerLength",
        "speakingDuration",
        "longPauses",
        "pace",
        "fillers",
        "status",
        "reason",
        "seconds",
        "source",
        "guideFlag",
        "count",
        "longestSeconds",
        "wordsPerMinute",
        "timingSource",
        "wordSource",
    }


def _schema_names(value: object) -> set[str]:
    if isinstance(value, dict):
        names = set(value.get("properties", {})) | set(value.get("$defs", {}))
        return names | {name for item in value.values() for name in _schema_names(item)}
    if isinstance(value, list):
        return {name for item in value for name in _schema_names(item)}
    return set()


def test_no_accent_pronunciation_or_trait_assessment() -> None:
    names = {name.lower() for name in _schema_names(DeliveryMetrics.model_json_schema())}
    names |= {field.name for field in fields(AnswerTiming)}
    forbidden = (
        "accent",
        "pronunciation",
        "ethnic",
        "personality",
        "emotion",
        "audio",
        "score",
        "grade",
        "rating",
        "competenc",
    )

    assert not [name for name in names if any(term in name for term in forbidden)]
    assert {field.name for field in fields(AnswerTiming)} == {
        "answer_id",
        "input_mode",
        "completed",
        "window_start",
        "window_end",
        "prompt_ended_at",
        "vad_segments",
        "word_timings",
        "final_transcript",
        "disfluencies_preserved",
        "item_id",
    }


STRUCTURE_ERRORS: list[Any] = [
    lambda: DeliveryInput(cast(Any, [spoken()])),
    lambda: DeliveryInput((spoken(), spoken())),
    lambda: DeliveryInput((replace(spoken(), answer_id=cast(Any, True)),)),
    lambda: DeliveryInput((replace(spoken(), answer_id=-1),)),
    lambda: DeliveryInput((replace(spoken(), input_mode=cast(Any, "voice")),)),
    lambda: DeliveryInput((replace(spoken(), completed=cast(Any, "yes")),)),
    lambda: DeliveryInput((replace(spoken(), disfluencies_preserved=cast(Any, 1)),)),
    lambda: DeliveryInput((replace(spoken(), item_id=f"{CANARY} item"),)),
    lambda: DeliveryInput((replace(spoken(), final_transcript=cast(Any, CANARY.encode())),)),
    lambda: DeliveryInput((replace(spoken(), vad_segments=cast(Any, [(101.0, 102.0)])),)),
    lambda: DeliveryInput((replace(spoken(), word_timings=cast(Any, ((101.0, 102.0),))),)),
    lambda: DeliveryInput((spoken(),), cast(Any, ((120.0, 125.0),))),
    lambda: DeliveryInput((cast(Any, {"answer_id": 1}),)),
    lambda: cast(Any, (spoken(),)),
]


@pytest.mark.parametrize("build", STRUCTURE_ERRORS)
def test_runtime_assembly_errors_raise_without_content(build: Any) -> None:
    with pytest.raises(DeliveryInputError) as error:
        compute_delivery_metrics(build())

    assert str(error.value) == "delivery_metrics: invalid_input"
    assert error.value.__cause__ is None and error.value.__context__ is None


def test_guide_type_is_checked() -> None:
    with pytest.raises(DeliveryInputError):
        compute_delivery_metrics(DeliveryInput((spoken(),)), cast(Any, {"long_pause_seconds": 3}))


def test_output_contract_round_trips_and_is_deterministic() -> None:
    answers = (spoken(1), replace(spoken(2, window=(200.0, 220.0)), input_mode="typed"))
    result = compute_delivery_metrics(DeliveryInput(answers))
    encoded = result.model_dump_json(by_alias=True)

    assert DeliveryMetrics.model_validate_json(encoded) == result
    assert compute_delivery_metrics(DeliveryInput(answers[::-1])) == result
    assert json.loads(encoded)["answers"][0]["pace"] == {
        "status": "measured",
        "wordsPerMinute": 150.0,
        "timingSource": "vad_segments",
        "wordSource": "final_transcript",
    }


def test_output_models_reject_inconsistent_measurements() -> None:
    with pytest.raises(ValidationError):
        LongPauses(count=0, longest_seconds=1.0, source="vad_segments")
    with pytest.raises(ValidationError):
        SessionLongPauses(count=1, longest_seconds=None, answer_count=1)
    with pytest.raises(ValidationError):
        Pace(words_per_minute=0.0, word_source="final_transcript")
    with pytest.raises(ValidationError):
        Unavailable(reason=cast(Any, "zero"))
