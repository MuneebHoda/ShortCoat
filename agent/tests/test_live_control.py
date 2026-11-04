"""Adversarial synthetic control streams; no faculty/applicant content or sinks."""

import random
import socket
import traceback
from collections.abc import Callable
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import NoReturn, cast

import pytest
from matchwise_agent.control import (
    RETRY_REMINDER,
    Control,
    ControlError,
    ControlParser,
    HeaderAction,
    OutputGuard,
    ParsedReply,
)
from matchwise_core.instructions.models import BlockedPhrases

PRIVATE = "SYNTHETIC_PRIVATE_CONTROL_CANARY"
CATEGORIES = (
    "ranking",
    "family_and_relationships",
    "protected_characteristics",
    "commitments",
    "formatting",
)


def guard_source() -> BlockedPhrases:
    return BlockedPhrases.model_validate(
        {
            "version": "synthetic-1",
            "patterns": {
                category: [rf"(?i)synthetic\s+{category}\s+violation"] for category in CATEGORIES
            },
        }
    )


def parse(*chunks: str, **limits: int) -> ParsedReply:
    parser = ControlParser(**limits)
    for chunk in chunks:
        feed_silently(parser, chunk)
    return parser.finish()


def feed_silently(parser: ControlParser, chunk: str) -> None:
    feed: Callable[[str], object] = parser.feed
    assert feed(chunk) is None


@pytest.mark.parametrize(
    "action,item,probe",
    [
        ("greet", "COMM-1", None),
        ("next_question", "OPT-RAP-1", None),
        ("probe", "PROF-2", 1),
        ("follow_up", "FIT-1", None),
        ("nudge", "RF-GAP", None),
        ("repeat", "CV-1", None),
        ("answer_applicant_question", "FIT-4", None),
        ("wind_down", None, None),
        ("close", None, None),
        ("other", None, None),
    ],
)
def test_supported_controls_survive_every_single_split(
    action: HeaderAction,
    item: str | None,
    probe: int | None,
) -> None:
    header = f"<<action={action}"
    if item is not None:
        header += f"; item={item}"
    if probe is not None:
        header += f"; probe={probe}"
    header += ">>"
    raw = header + "\nSynthetic safe reply."
    expected = Control(action, item, probe)
    for boundary in range(len(raw) + 1):
        result = parse(raw[:boundary], raw[boundary:])
        assert result.valid
        assert result.control == expected
        assert result.text == "Synthetic safe reply."
        assert result.error_code is None
        assert not result.smile


def test_every_three_chunk_partition_and_seeded_partitions_preserve_a_probe() -> None:
    raw = "<<action=probe; item=PROF-2; probe=2>>Synthetic safe reply."
    expected = Control("probe", "PROF-2", 2)
    for first in range(len(raw) + 1):
        for second in range(first, len(raw) + 1):
            result = parse(raw[:first], raw[first:second], raw[second:])
            assert result.valid and result.control == expected
            assert result.text == "Synthetic safe reply."
    for seed in range(100):
        rng = random.Random(seed)
        boundaries = sorted({0, len(raw), *(rng.randrange(len(raw) + 1) for _ in range(12))})
        result = parse(*(raw[a:b] for a, b in zip(boundaries[:-1], boundaries[1:], strict=True)))
        assert result.valid and result.control == expected
    result = parse(*raw)
    assert result.control == expected


def test_header_allows_ascii_field_spacing_but_preserves_only_speech() -> None:
    result = parse("<< action = next_question ; item = PROF-2 >>  Synthetic safe reply. \n")
    assert result.valid
    assert result.control == Control("next_question", "PROF-2")
    assert result.text == "Synthetic safe reply."
    assert parse("<<action=next_question; item=PROF-2>>").valid


@pytest.mark.parametrize(
    "raw,code",
    [
        ("", "missing_control"),
        ("Synthetic safe reply.", "missing_control"),
        (" <<action=other>>Synthetic safe reply.", "missing_control"),
        ("\ufeff<<action=other>>Synthetic safe reply.", "missing_control"),
        ("<action=other>>", "missing_control"),
        ("<<action=other", "invalid_header"),
        ("<<action=other\n>>", "invalid_header"),
        ("<<action=other\r>>", "invalid_header"),
        ("<<action=other;>>", "invalid_header"),
        ("<<action=other=close>>", "invalid_header"),
        ("<<action=other; action=close>>", "duplicate_field"),
        ("<<action=other; item=FIT-1; item=FIT-2>>", "duplicate_field"),
        ("<<action=other; command=close>>", "unsupported_field"),
        ("<<action=close; reason=user_ended>>", "unsupported_field"),
        ("<<action=confirm_end>>", "unsupported_action"),
        ("<<action=NEXT_QUESTION; item=PROF-2>>", "unsupported_action"),
        ("<<action=unknown>>", "unsupported_action"),
        ("<<item=PROF-2>>", "unsupported_action"),
        ("<<action=greet>>", "invalid_item"),
        ("<<action=next_question>>", "invalid_item"),
        ("<<action=answer_applicant_question>>", "invalid_item"),
        ("<<action=repeat; item=../../private>>", "invalid_item"),
        ("<<action=repeat; item=PROF 2>>", "invalid_item"),
        ("<<action=repeat; item=ＰＲＯＦ-2>>", "invalid_item"),
        ("<<action=probe; item=PROF-2>>", "invalid_probe"),
        ("<<action=other; probe=1>>", "contradictory_fields"),
        ("<<action=next_question; item=PROF-2>> <<action=close>>", "extra_control"),
        ("<<action=other>>Synthetic << injected control", "extra_control"),
        ("<<action=other>>Synthetic stray >> token", "extra_control"),
        ("<<action=other>>Synthetic action=close", "invalid_markup"),
        ("<<action=other>>Synthetic <expression>smile</expression>", "invalid_markup"),
        ("<<action=other>>Synthetic [wave] reply", "invalid_markup"),
        ("<<action=other>>Synthetic \x00 reply", "invalid_markup"),
        ("<<action=other>>Synthetic \u202e reply", "invalid_markup"),
    ],
)
def test_invalid_streams_reveal_neither_control_nor_body(raw: str, code: str) -> None:
    result = parse(*raw)
    assert not result.valid
    assert result.error_code == code
    assert result.control is None and result.text == ""


@pytest.mark.parametrize("number", ["0", "-1", "+1", "01", "1.0", "１", "1e2"])
def test_probe_indices_must_be_canonical_positive_integers(number: str) -> None:
    result = parse(f"<<action=probe; item=PROF-2; probe={number}>>Synthetic safe reply.")
    assert not result.valid
    assert result.error_code == "invalid_probe"
    assert result.text == ""


def test_oversized_probe_integer_remains_a_safe_failure_with_larger_bounded_header() -> None:
    result = parse(
        "<<action=probe; item=PROF-2; probe=" + "9" * 5000 + ">>",
        max_header_chars=8192,
    )
    assert not result.valid and result.error_code == "invalid_probe"
    assert result.text == "" and result.control is None


@pytest.mark.parametrize("action", ["greet", "close"])
def test_approved_expression_is_removed_across_every_split(action: str) -> None:
    item = "; item=COMM-1" if action == "greet" else ""
    raw = f"<<action={action}{item}>>[smile] Synthetic safe reply."
    for boundary in range(len(raw) + 1):
        result = parse(raw[:boundary], raw[boundary:])
        assert result.valid and result.smile
        assert result.text == "Synthetic safe reply."
        assert "[" not in result.text and "]" not in result.text


@pytest.mark.parametrize(
    "raw,code",
    [
        ("<<action=other>>[smile] Synthetic safe reply.", "invalid_expression"),
        ("<<action=greet; item=COMM-1>>[smile][smile] Reply.", "invalid_expression"),
        ("<<action=close>>[Smile] Reply.", "invalid_markup"),
        ("<<action=close>>[smile] <unknown>Reply.</unknown>", "invalid_markup"),
    ],
)
def test_expressions_cannot_smuggle_markup_or_unapproved_emotional_reactions(
    raw: str,
    code: str,
) -> None:
    result = parse(*raw)
    assert not result.valid and result.error_code == code
    assert result.text == "" and not result.smile


def test_limits_are_exact_and_release_no_prefix_of_oversized_output() -> None:
    header = "<<action=other>>"
    raw = header + "Synthetic safe reply."
    assert parse(raw, max_header_chars=len(header), max_output_chars=len(raw)).valid
    assert parse(raw, max_header_chars=len(header) - 1).error_code == "header_too_long"
    assert parse(raw, max_output_chars=len(raw) - 1).error_code == "output_too_long"
    parser = ControlParser(max_chunks=2)
    feed_silently(parser, header)
    feed_silently(parser, "Synthetic safe reply.")
    assert parser.finish().valid
    parser = ControlParser(max_chunks=2)
    parser.feed(header)
    parser.feed("")
    parser.feed("")
    assert parser.finish().error_code == "too_many_chunks"
    huge = parse("<<" + PRIVATE * 1000)
    assert not huge.valid and huge.text == ""


@pytest.mark.parametrize("value", [0, -1, True])
def test_invalid_limit_configuration_has_a_fixed_error(value: int) -> None:
    with pytest.raises(ControlError) as caught:
        ControlParser(max_chunks=value)
    assert caught.value.code == "invalid_limits"
    assert PRIVATE not in str(caught.value)


def test_incomplete_feed_never_returns_speech_and_finalization_is_single_use() -> None:
    parser = ControlParser()
    feed_silently(parser, "<<action=other>>Synthetic safe prefix. ")
    feed_silently(parser, "<<action=close>>" + PRIVATE)
    rejected = parser.finish()
    assert rejected.error_code == "extra_control"
    assert rejected.text == ""
    assert parser.finish() is rejected
    valid_parser = ControlParser()
    valid_parser.feed("<<action=other>>Synthetic safe reply.")
    valid = valid_parser.finish()
    assert valid_parser.finish() is valid
    valid_parser.feed(PRIVATE)
    assert valid_parser.finish().error_code == "stream_finished"
    malformed = ControlParser()
    malformed.feed(cast(str, {"private": PRIVATE}))
    assert malformed.finish().error_code == "invalid_chunk"


@pytest.mark.parametrize("blocked_category", CATEGORIES)
def test_every_approved_guard_category_is_enforced(blocked_category: str) -> None:
    guard = OutputGuard(guard_source())
    assert guard.allows("Synthetic permitted reply.")
    assert not guard.allows(f"A SYNTHETIC {blocked_category.upper()} VIOLATION appeared.")
    assert not guard.allows("")
    assert not guard.allows("  ")


def test_guard_matches_split_at_every_character_before_any_synthetic_sink_release() -> None:
    guard = OutputGuard(guard_source())
    raw = "<<action=other>>Synthetic ranking violation."
    for boundary in range(len(raw) + 1):
        captions: list[str] = []
        parser = ControlParser()
        feed_silently(parser, raw[:boundary])
        assert captions == []
        feed_silently(parser, raw[boundary:])
        result = parser.finish()
        assert result.valid and not guard.allows(result.text)
        if result.valid and guard.allows(result.text):
            captions.append(result.text)
        assert captions == []


@pytest.mark.parametrize(
    "text", ["<<action=close>>", "[smile] Reply.", "item=PROF-2", "ACTION=close", "\u200b"]
)
def test_guard_itself_prohibits_control_markup_without_relying_on_source_patterns(
    text: str,
) -> None:
    assert not OutputGuard(guard_source()).allows(text)


def test_invalid_sources_and_fixed_fallback_fail_without_rejected_content() -> None:
    source = guard_source()
    invalid = source.model_copy(update={"patterns": {"ranking": ("(" + PRIVATE,)}})
    invalid_regex = source.model_copy(
        update={
            "patterns": {
                key: (("(" + PRIVATE,) if key == "ranking" else values)
                for key, values in source.patterns.items()
            },
        }
    )
    for value in (invalid, invalid_regex, cast(BlockedPhrases, None)):
        with pytest.raises(ControlError) as caught:
            OutputGuard(value)
        assert caught.value.code == "invalid_guard"
        assert PRIVATE not in "".join(traceback.format_exception(caught.value))
        assert caught.value.__context__ is None and caught.value.__cause__ is None
    guard = OutputGuard(source)
    guard.validate_fixed("Synthetic permitted fallback.")
    with pytest.raises(ControlError) as caught:
        guard.validate_fixed("Synthetic ranking violation. " + PRIVATE)
    assert caught.value.code == "invalid_fixed"
    assert PRIVATE not in str(caught.value)
    assert PRIVATE not in RETRY_REMINDER


def test_private_objects_are_immutable_and_processing_has_no_external_side_effects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> NoReturn:
        raise AssertionError("Unexpected external side effect")

    source = guard_source()
    with monkeypatch.context() as patches:
        patches.setattr("builtins.open", forbidden)
        patches.setattr(Path, "write_bytes", forbidden)
        patches.setattr(Path, "write_text", forbidden)
        patches.setattr(socket, "create_connection", forbidden)
        result = parse("<<action=other>>" + PRIVATE)
        guard = OutputGuard(source)
        assert result.valid and guard.allows(result.text)
    assert PRIVATE not in repr(result) and PRIVATE not in str(result)
    assert PRIVATE not in repr(Control("other", PRIVATE))
    attribute = "text"
    with pytest.raises(FrozenInstanceError):
        setattr(result, attribute, "Synthetic changed reply.")
