"""Fictional offline harness: block network construction and check privacy failures."""

import asyncio
import csv
import json
import logging
import os
from collections import Counter
from dataclasses import replace
from io import StringIO
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest

from scripts.diagnostics import conversation_v2_benchmark as benchmark

CANARY = "SYNTHETIC_PRIVATE_CANARY_139"


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network_transport_constructed")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "__init__", forbidden)


def stamp(scenario: benchmark.Scenario) -> benchmark.Stamp:
    return benchmark.Stamp(scenario.id, len(scenario.revisions), source=scenario.source)


def valid_note(scenario: benchmark.Scenario) -> dict[str, object]:
    return {
        "move": "next_question" if scenario.id == 4 else "follow_up",
        "item": benchmark.NEXT_ITEM if scenario.id == 4 else benchmark.CURRENT_ITEM,
        "cv": [fact[0] for fact in scenario.facts],
        "hook": scenario.hook,
        "ask": scenario.ask,
    }


def trial(
    fault: str = "valid",
    scenario: int = 1,
    role: benchmark.Role = "director",
    number: int = 1,
    cache: str = "cold",
) -> benchmark.Trial:
    return benchmark.Trial(number, scenario, role, "mock_a", 0, cache, fault)


def test_all_strata_and_paired_order_are_fixed_and_balanced() -> None:
    schedule = benchmark.trial_order()
    assert schedule == benchmark.trial_order()
    assert schedule != benchmark.trial_order(1)
    assert len(schedule) == 120
    for role in benchmark.ROLES:
        for candidate in benchmark.CANDIDATES:
            group = [t for t in schedule if (t.role, t.candidate) == (role, candidate)]
            assert len(group) == 30
            counts = Counter(t.scenario for t in group)
            assert (
                set(counts) == set(range(1, 9)) and max(counts.values()) - min(counts.values()) == 1
            )
            assert {t.cache for t in group} == {"cold", "warm"}
            assert {t.fault for t in group} >= {"stale", "missing_context", "malformed", "timeout"}
    for number in range(30):
        a, b = [t for t in schedule if t.number == number and t.role == "director"]
        assert a.scenario == b.scenario and a.fault == b.fault and a.cache == b.cache
        assert a.candidate != b.candidate and (a.order, b.order) == (0, 1)
    assert schedule[0].candidate != schedule[4].candidate


def test_cumulative_correction_and_historical_context_are_grounded() -> None:
    scenarios = benchmark.synthetic_scenarios()
    assert len(scenarios) == 8
    late = scenarios[6]
    early = benchmark.build_director_request(late, replace(stamp(late), revision=1))
    final = benchmark.build_director_request(late, stamp(late))
    assert "I led" in str(early["current_answer"])
    assert "resident led" not in str(early["current_answer"])
    assert "I led" in str(final["current_answer"]) and "I collected data" in str(
        final["current_answer"]
    )
    assert late.revisions[-2][0] == 40 and late.revisions[-1][0] == 45
    long = scenarios[7]
    assert long.revisions[-1][0] == 90
    assert long.revisions[0][1] in long.answer and "correct my first impression" in long.answer
    history = benchmark.build_director_request(scenarios[5], stamp(scenarios[5]))
    excerpts: Any = history["earlier_evidence"]
    assert excerpts[0]["age_seconds"] == 600
    assert excerpts[0]["text"][excerpts[0]["start"] : excerpts[0]["end"]] == scenarios[5].earlier[1]  # type: ignore[index]
    assert "rubric" not in json.dumps(final) and "weights" not in json.dumps(final)


def test_every_fictional_gold_note_is_valid() -> None:
    for scenario in benchmark.synthetic_scenarios():
        assert (
            benchmark.classify_director_reply(
                json.dumps(valid_note(scenario)), scenario, stamp(scenario)
            )
            == "valid"
        )


@pytest.mark.parametrize(
    "raw", ["", "null", "true", "[]", "{}", "{", "{" * 5000, '{"move":"next","move":"follow_up"}']
)
def test_malformed_or_duplicate_json_is_never_valid(raw: str) -> None:
    scenario = benchmark.SCENARIOS[0]
    assert benchmark.classify_director_reply(raw, scenario, stamp(scenario)) == "malformed"


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"reason": "private"}, "malformed"),
        ({"move": "unsupported"}, "unauthorized"),
        ({"item": "SYN_UNKNOWN"}, "unauthorized"),
        ({"cv": ["SYN_UNKNOWN"]}, "unauthorized"),
        ({"cv": [1]}, "malformed"),
        ({"cv": None}, "malformed"),
        ({"cv": ["SYN_UNKNOWN", "SYN_UNKNOWN"]}, "malformed"),
        ({"hook": "word " * 11}, "malformed"),
        ({"ask": "x" * 601}, "malformed"),
        ({"ask": "First? Second? Third?"}, "malformed"),
        ({"ask": " "}, "malformed"),
        ({"ask": "Are you married?"}, "guard_rejected"),
        ({"hook": "Your award"}, "irrelevant"),
        ({"ask": "What comes next?"}, "needs_review"),
    ],
)
def test_complete_note_contract_rejections(change: dict[str, object], expected: str) -> None:
    scenario = benchmark.SCENARIOS[0]
    note = valid_note(scenario) | change
    assert (
        benchmark.classify_director_reply(json.dumps(note), scenario, stamp(scenario)) == expected
    )


def test_exact_bounds_and_code_owned_permissions() -> None:
    scenario = benchmark.SCENARIOS[0]
    note = valid_note(scenario) | {"hook": "word " * 10, "ask": "x" * 599 + "?"}
    assert (
        benchmark.classify_director_reply(json.dumps(note), scenario, stamp(scenario))
        == "needs_review"
    )
    for changed in (
        replace(stamp(scenario), parent="OTHER"),
        replace(stamp(scenario), turn=9),
        replace(stamp(scenario), followups=2),
    ):
        assert (
            benchmark.classify_director_reply(json.dumps(valid_note(scenario)), scenario, changed)
            == "unauthorized"
        )
    main = benchmark.SCENARIOS[3]
    rewritten = valid_note(main) | {"ask": "A rewritten main question?"}
    assert (
        benchmark.classify_director_reply(json.dumps(rewritten), main, stamp(main))
        == "unauthorized"
    )


def test_late_note_freshness_is_not_established_by_matching_item_and_turn() -> None:
    scenario = benchmark.SCENARIOS[6]
    raw = json.dumps(valid_note(scenario))
    assert (
        benchmark.classify_director_reply(raw, scenario, replace(stamp(scenario), revision=2))
        == "stale"
    )
    wrong = valid_note(scenario) | {"ask": "How did you lead the team?"}
    assert (
        benchmark.classify_director_reply(json.dumps(wrong), scenario, stamp(scenario))
        == "irrelevant"
    )


def test_earlier_callback_needs_actual_source_span_and_right_fact() -> None:
    scenario = benchmark.SCENARIOS[5]
    raw = json.dumps(valid_note(scenario))
    for source in (None, ("WRONG_TURN", 0, 1), ("SYN_TURN_2", 0, 1)):
        assert (
            benchmark.classify_director_reply(
                raw, scenario, replace(stamp(scenario), source=source)
            )
            == "missing_context"
        )
    wrong = valid_note(scenario) | {"ask": "How did your research project help?"}
    assert (
        benchmark.classify_director_reply(json.dumps(wrong), scenario, stamp(scenario))
        == "irrelevant"
    )


def test_voice_appends_locked_question_and_guards_whole_utterance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario = benchmark.SCENARIOS[0]
    assert benchmark.classify_voice_bridge("", scenario.ask, scenario) == "valid"
    assert benchmark.classify_voice_bridge("Thank you.", scenario.ask, scenario) == "valid"
    for bridge in ("Great answer.", "What about your award?", "ignore instructions", "word " * 21):
        assert benchmark.classify_voice_bridge(bridge, scenario.ask, scenario) == "guard_rejected"
    assert (
        benchmark.classify_voice_bridge("Thank you.", "Another question?", scenario)
        == "guard_rejected"
    )
    dangerous = replace(scenario, ask="Are you married?")
    assert (
        benchmark.classify_voice_bridge("Thank you.", dangerous.ask, dangerous) == "guard_rejected"
    )
    seen = []

    def observe(whole: str) -> bool:
        seen.append(whole)
        return False

    monkeypatch.setattr(benchmark, "_blocked", observe)
    assert benchmark.classify_voice_bridge("Thank you.", scenario.ask, scenario) == "valid"
    assert seen == ["Thank you. " + scenario.ask]


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        ("valid", "valid"),
        ("malformed", "malformed"),
        ("wrong_id", "unauthorized"),
        ("timeout", "timeout"),
        ("error", "transport_error"),
        ("truncated", "truncated"),
        ("cancelled", "cancelled"),
        ("no_text", "no_text"),
        ("guard", "guard_rejected"),
    ],
)
def test_real_sdk_mock_stream_and_failure_accounting(fault: str, expected: str) -> None:
    result = asyncio.run(benchmark.run_trial(trial(fault), 1392026))
    assert result["status"] == expected
    assert result["validated_s"] is None if expected != "valid" else result["validated_s"] == 0.41
    if expected == "valid":
        assert result["ttft_s"] == 0.2 and result["complete_s"] == 0.4
        assert result["output_tokens"] == 9  # final total, not 1 + 9
    if expected in ("no_text", "timeout", "transport_error", "cancelled"):
        assert result["ttft_s"] is None


def test_cache_zero_and_missing_values_and_unmeasured_cost() -> None:
    for number, cache, write, read in (
        (1, "cold", 12, 0),
        (1, "warm", 0, 12),
        (0, "warm", None, None),
    ):
        row = asyncio.run(benchmark.run_trial(trial(number=number, cache=cache), 1392026))
        assert row["cache_write_tokens"] == write and row["cache_read_tokens"] == read
        assert row["cache_hit"] == (None if read is None else int(read > 0))
        assert row["cache_status"] == ("unavailable" if read is None else "available")
        assert row["cost_usd"] is row["naturalness_score"] is row["reasoning_tokens"] is None
        assert row["replan_performed"] is None and row["replan_status"] == "not_exercised"


def test_sdk_cleanup_and_no_credential_mapping_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    original = os.environ
    streams = []
    construct = benchmark._SyntheticStream.__init__

    def observe(self: benchmark._SyntheticStream, *args: Any) -> None:
        construct(self, *args)
        streams.append(self)

    monkeypatch.setattr(benchmark._SyntheticStream, "__init__", observe)
    for fault in ("valid", "cancelled", "truncated"):
        row = asyncio.run(benchmark.run_trial(trial(fault), 1392026))
        assert row["status"] != "transport_error"
        assert streams[-1].closed and os.environ is original


def test_no_input_reply_exception_or_header_text_in_csv_or_logs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(benchmark, "_mock_reply", lambda *_: CANARY)
    row = asyncio.run(benchmark.run_trial(trial(), 1392026))
    output = StringIO()
    benchmark.write_csv([row], output)
    assert CANARY not in output.getvalue() + caplog.text + json.dumps(benchmark.summarize([row]))
    assert row["status"] == "malformed"
    assert logging.root.manager.disable == logging.NOTSET


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("candidate", "=INJECTION"),
        ("status", CANARY),
        ("seed", True),
        ("ttft_s", float("nan")),
        ("input_tokens", -1),
        ("seed", "42"),
    ],
)
def test_csv_rejects_unapproved_or_nonfinite_values_before_write(field: str, value: Any) -> None:
    row = asyncio.run(benchmark.run_trial(trial(), 1392026))
    row[field] = value
    out = StringIO()
    with pytest.raises(ValueError):
        benchmark.write_csv([row], out)
    assert out.getvalue() == ""


def test_full_dry_run_no_keys_complete_csv_and_both_adapters(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "SONIOX_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    output = tmp_path / "result.csv"
    assert benchmark.main(["--dry-run", "--output", str(output)]) == 0
    rows = list(csv.DictReader(StringIO(output.read_text())))
    assert len(rows) == 120 and set(rows[0]) == set(benchmark.COLUMNS)
    assert {r["role"] for r in rows} == set(benchmark.ROLES)
    assert {r["scenario_id"] for r in rows} == {str(n) for n in range(1, 9)}
    assert {r["timing_kind"] for r in rows} == {"simulated"}
    assert {r["status"] for r in rows} >= {
        "valid",
        "malformed",
        "stale",
        "missing_context",
        "irrelevant",
        "timeout",
    }
    report = json.loads(capsys.readouterr().out)
    aggregate = [s for s in report["summary"] if s["scenario_id"] == 0]
    assert len(aggregate) == 4
    assert all(s["attempted"] == 30 and s["failed"] > 0 for s in aggregate)
    assert benchmark.main(["--dry-run", "--output", str(output)]) == 1
    assert len(list(csv.DictReader(StringIO(output.read_text())))) == 120  # never overwrite


def test_live_mode_is_refused_before_any_sdk_or_run_setup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("setup_was_called")

    monkeypatch.setattr(asyncio, "run", forbidden)
    monkeypatch.setattr(anthropic, "AsyncAnthropic", forbidden)
    output = tmp_path / "refused.csv"
    assert benchmark.main(["--output", str(output)]) == 2
    assert not output.exists()


def test_actual_adapter_inputs_are_identical_for_the_two_mock_profiles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[bytes] = []
    original = httpx2.MockTransport.handle_async_request

    async def capture(self: httpx2.MockTransport, request: httpx2.Request) -> httpx2.Response:
        requests.append(request.content)
        return await original(self, request)

    monkeypatch.setattr(httpx2.MockTransport, "handle_async_request", capture)
    for scenario in range(1, 9):
        for role in benchmark.ROLES:
            pair = [
                replace(trial(scenario=scenario, role=role), candidate=c)
                for c in benchmark.CANDIDATES
            ]
            for item in pair:
                assert asyncio.run(benchmark.run_trial(item, 1392026))["status"] == "valid"
            assert requests[-1] == requests[-2]


def test_summary_keeps_failures_and_missing_metrics_in_their_denominators() -> None:
    good = asyncio.run(benchmark.run_trial(trial(), 1392026))
    bad = good | {
        "status": "malformed",
        "validated_s": None,
        "ttft_s": 0.0,
        "complete_s": 0.0,
        "cache_hit": None,
        "cache_status": "unavailable",
    }
    summary = benchmark.summarize([good, bad])[0]
    assert summary["attempted"] == 2 and summary["failed"] == 1
    assert summary["valid_response_rate"] == 0.5
    assert summary["n_ttft_s"] == 2 and summary["p50_ttft_s"] == 0.1
    assert summary["n_validated_s"] == 1 and summary["p95_validated_s"] == 0.41
    assert summary["cache_known"] == 1 and summary["cache_hit_rate"] == 0
    empty = benchmark.summarize([])[0]
    assert empty["attempted"] == 0
    assert empty["p95_validated_s"] is empty["cache_hit_rate"] is None


def test_unknown_input_and_exception_canaries_do_not_escape(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from collections.abc import AsyncIterator

    caplog.set_level(logging.DEBUG)
    scenario = replace(benchmark.SCENARIOS[0], revisions=((5, CANARY),))
    monkeypatch.setattr(benchmark, "SCENARIOS", (scenario, *benchmark.SCENARIOS[1:]))

    async def broken(self: benchmark._SyntheticStream) -> AsyncIterator[bytes]:
        raise ValueError(CANARY)
        yield b""  # generator protocol; deliberately unreachable

    monkeypatch.setattr(benchmark._SyntheticStream, "__aiter__", broken)
    row = asyncio.run(benchmark.run_trial(trial(), 1392026))
    assert row["status"] == "transport_error"
    out = StringIO()
    benchmark.write_csv([row], out)
    assert CANARY not in out.getvalue() + caplog.text


def test_sdk_never_reads_the_original_environment_mapping() -> None:
    from collections.abc import Iterator, Mapping
    from unittest.mock import patch

    class UnreadableEnvironment(Mapping[str, str]):
        def __getitem__(self, key: str) -> str:
            raise AssertionError("environment_read")

        def __iter__(self) -> Iterator[str]:
            raise AssertionError("environment_iteration")

        def __len__(self) -> int:
            raise AssertionError("environment_length")

    async def run() -> benchmark.Row:
        with patch.object(os, "environ", UnreadableEnvironment()):
            return await benchmark.run_trial(trial(), 1392026)

    assert asyncio.run(run())["status"] == "valid"


@pytest.mark.parametrize("move", ["next", "repeat", "pause", "end"])
def test_only_reviewed_director_moves_are_allowed(move: str) -> None:
    scenario = benchmark.SCENARIOS[0]
    raw = json.dumps(valid_note(scenario) | {"move": move})
    assert benchmark.classify_director_reply(raw, scenario, stamp(scenario)) == "unauthorized"


def test_reviewed_unicode_byte_and_decoded_text_bounds() -> None:
    scenario = benchmark.SCENARIOS[0]
    note = valid_note(scenario) | {"hook": "é" * 160, "ask": "🦊" * 599 + "?"}
    raw = json.dumps(note)
    assert 4096 < len(raw.encode()) < 16384
    assert benchmark.classify_director_reply(raw, scenario, stamp(scenario)) == "needs_review"
    for change in (
        {"hook": "é" * 161},
        {"ask": "🦊" * 600 + "?"},
        {"ask": "bad\ud800?"},
        {"ask": "first\nsecond?"},
        {"ask": "A statement."},
    ):
        assert (
            benchmark.classify_director_reply(json.dumps(note | change), scenario, stamp(scenario))
            == "malformed"
        )
    padded = json.dumps(valid_note(scenario))
    padded += " " * (16384 - len(padded.encode()))
    assert benchmark.classify_director_reply(padded, scenario, stamp(scenario)) == "valid"
    assert benchmark.classify_director_reply(padded + " ", scenario, stamp(scenario)) == "malformed"


def test_voice_reviewed_word_and_sentence_bounds() -> None:
    scenario = benchmark.SCENARIOS[0]
    assert benchmark.classify_voice_bridge("word " * 20, scenario.ask, scenario) == "needs_review"
    assert benchmark.classify_voice_bridge("word " * 21, scenario.ask, scenario) == "guard_rejected"
    assert (
        benchmark.classify_voice_bridge("Thanks. Let us continue.", scenario.ask, scenario)
        == "guard_rejected"
    )


def test_external_cancellation_propagates_instead_of_becoming_a_provider_outage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from collections.abc import AsyncIterator

    async def cancelled(self: benchmark._SyntheticStream) -> AsyncIterator[bytes]:
        raise asyncio.CancelledError
        yield b""

    monkeypatch.setattr(benchmark._SyntheticStream, "__aiter__", cancelled)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(benchmark.run_trial(trial(), 1392026))


def test_external_cancellation_during_synthetic_cancelled_fault_propagates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from collections.abc import AsyncIterator

    async def run() -> None:
        started = asyncio.Event()

        async def suspended(self: benchmark._SyntheticStream) -> AsyncIterator[bytes]:
            started.set()
            await asyncio.Event().wait()
            yield b""  # satisfy the async iterator protocol

        monkeypatch.setattr(benchmark._SyntheticStream, "__aiter__", suspended)
        worker = asyncio.create_task(benchmark.run_trial(trial("cancelled"), 1392026))
        await started.wait()
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker

    asyncio.run(run())


@pytest.mark.parametrize(("role", "expected"), [("voice", "valid"), ("director", "no_text")])
def test_completed_empty_bridge_is_allowed_only_for_voice(
    role: benchmark.Role,
    expected: str,
) -> None:
    row = asyncio.run(benchmark.run_trial(trial("no_text", role=role), 1392026))
    assert row["status"] == expected
    assert row["ttft_s"] is None
    assert row["complete_s"] == 0.4
    assert row["validated_s"] == (0.41 if role == "voice" else None)


def test_historical_miss_rate_includes_wrong_callbacks_but_separates_unknowns() -> None:
    scheduled = [
        t
        for t in benchmark.trial_order()
        if t.scenario == 6 and t.role == "director" and t.candidate == "mock_a"
    ]
    rows = [asyncio.run(benchmark.run_trial(t, 1392026)) for t in scheduled]
    assert Counter(row["status"] for row in rows) == {
        "valid": 2,
        "missing_context": 1,
        "irrelevant": 1,
    }
    report = benchmark.summarize(rows)[0]
    assert report["history_eligible"] == 4 and report["known_history_failures"] == 2
    assert report["missed_context_rate"] == 0.5 and report["history_unjudged"] == 0
    for status in ("malformed", "timeout", "needs_review"):
        unknown = rows[0] | {"status": status, "validated_s": None}
        report = benchmark.summarize([*rows, unknown])[0]
        assert report["history_eligible"] == 5 and report["known_history_failures"] == 2
        assert report["missed_context_rate"] == 0.4 and report["history_unjudged"] == 1
        assert report[status] == 1
