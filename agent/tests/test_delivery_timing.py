"""Delivery-metric inputs (#120): numbers only, computed by the existing core function."""

import asyncio
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from matchwise_agent.delivery_timing import DeliveryTimingCollector
from matchwise_agent.lifecycle import PostInterviewLease
from matchwise_agent.prompts import ConversationTurn
from matchwise_agent.report_evaluation import context_from_snapshot
from matchwise_agent.report_pipeline import REPORT_CONCURRENCY, SignalCode
from matchwise_core.report.evaluation import ReportEvaluator
from report_fakes import EvaluationProvider
from state_fixtures import FakeClock
from test_live_report_step import Channel, ended, make_step, no_provider_client
from test_report_evaluation_adapter import _snapshot, _v2_snapshot

assert no_provider_client  # The network guard fixture applies to this module too.

CANARY = "SYNTHETIC_PRIVATE_ANSWER_TEXT"


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def answer(
    collector: DeliveryTimingCollector,
    clock: Clock,
    *,
    item: str,
    speech: list[tuple[float, float]],
    end: float,
    words: int = 30,
    typed: bool = False,
    identity: int | None = 0,
) -> None:
    """Interviewer stops speaking at clock.now, then the student speaks."""
    collector.agent_state("speaking", "listening")
    for start, stop in speech:
        clock.now = start
        collector.user_state("speaking")
        clock.now = stop
        collector.user_state("listening")
    clock.now = end
    text = " ".join([CANARY] * words)
    collector.turn(
        ConversationTurn("user", text, typed=typed, item_id=item, history_index=identity)
    )
    collector.turn(ConversationTurn("assistant", "Synthetic next question.", item_id=item))


def test_spoken_answer_timing_becomes_delivery_numbers() -> None:
    clock = Clock()
    collector = DeliveryTimingCollector(clock)
    clock.now = 10.0
    answer(collector, clock, item="ITEM_A", speech=[(11.0, 20.0), (24.0, 30.0)], end=31.0)
    assert CANARY not in repr(vars(collector))  # only a word count is kept
    metrics = collector.metrics({0: ("ITEM_A", False)})
    assert metrics is not None
    value = metrics.model_dump(mode="json", by_alias=True)
    (first,) = value["answers"]
    assert first["itemId"] == "ITEM_A" and first["inputMode"] == "spoken"
    assert first["responseStart"]["seconds"] == 1.0
    assert first["answerLength"]["seconds"] == 19.0
    assert first["speakingDuration"]["seconds"] == 15.0
    assert first["longPauses"]["count"] == 1 and first["longPauses"]["longestSeconds"] == 4.0
    assert first["pace"]["wordsPerMinute"] == 120.0
    assert first["fillers"]["status"] == "unavailable"
    assert CANARY not in metrics.model_dump_json()


def test_only_the_reports_own_answers_are_measured() -> None:
    clock = Clock()
    collector = DeliveryTimingCollector(clock)
    clock.now = 1.0
    answer(collector, clock, item="ITEM_A", speech=[(2.0, 12.0)], end=13.0)
    clock.now = 20.0
    answer(collector, clock, item="NOT_ASKED", speech=[(21.0, 30.0)], end=31.0, identity=1)
    clock.now = 40.0
    answer(collector, clock, item="TYPED_ITEM", speech=[(41.0, 45.0)], end=46.0, identity=2)
    metrics = collector.metrics({0: ("ITEM_A", False), 2: ("TYPED_ITEM", True)})
    assert metrics is not None
    # Unknown items and spoken answers to an item answered by typing are dropped.
    assert [a.item_id for a in metrics.answers] == ["ITEM_A"]
    # Closed after computing: later events and a second request change nothing.
    collector.user_state("speaking")
    assert collector.metrics({0: ("ITEM_A", False)}) is None


def test_typed_only_or_empty_interviews_have_no_delivery_numbers() -> None:
    clock = Clock()
    collector = DeliveryTimingCollector(clock)
    answer(collector, clock, item="ITEM_A", speech=[], end=5.0, typed=True)
    assert collector.metrics({0: ("ITEM_A", True)}) is None
    assert DeliveryTimingCollector(clock).metrics({}) is None


def test_a_pause_during_an_answer_withholds_its_timing() -> None:
    clock = Clock()
    collector = DeliveryTimingCollector(clock)
    clock.now = 1.0
    collector.agent_state("speaking", "listening")
    clock.now = 2.0
    collector.user_state("speaking")
    clock.now = 5.0
    collector.suspended(True)
    collector.user_state("listening")
    clock.now = 25.0
    collector.suspended(False)
    collector.user_state("speaking")
    clock.now = 30.0
    collector.user_state("listening")
    collector.turn(ConversationTurn("user", "word " * 20, item_id="ITEM_A", history_index=0))
    metrics = collector.metrics({0: ("ITEM_A", False)})
    assert metrics is not None
    value = metrics.answers[0].model_dump(mode="json", by_alias=True)
    assert value["longPauses"]["status"] == "unavailable"
    assert value["longPauses"]["reason"] == "suspended"


def test_report_step_delivers_delivery_numbers_the_evaluator_accepts(tmp_path: Path) -> None:
    async def scenario() -> None:
        snapshot, prompts = await _snapshot(tmp_path)
        snapshot = ended("completed")(snapshot)
        clock = Clock()
        collector = DeliveryTimingCollector(clock)
        for turn in snapshot.history:
            if turn.role == "user":
                answer(
                    collector,
                    clock,
                    item=turn.item_id or "",
                    speech=[(clock.now + 1, clock.now + 9)],
                    end=clock.now + 10,
                    identity=turn.history_index,
                )
                clock.now += 20
        # An answer the report does not contain must not break evaluation.
        answer(
            collector,
            clock,
            item="UNKNOWN_ITEM",
            speech=[(clock.now + 1, clock.now + 5)],
            end=clock.now + 6,
            identity=999,
        )
        provider = EvaluationProvider(prompts)
        channel = Channel(UUID("6f1c2a4e-8b3d-4c5e-9f60-7a8b9c0d1e2f"))
        signals: list[SignalCode] = []
        step = make_step(
            channel,
            lambda: ReportEvaluator(provider.gateway(), prompts, concurrency=REPORT_CONCURRENCY),
            signals,
        )
        step._timing = collector.metrics  # as wired by run_bound_session
        await step.consume(PostInterviewLease(replace(snapshot), FakeClock()))
        envelope = channel.sent[0]
        assert envelope.status == "complete" and envelope.delivery is not None
        assert {a.item_id for a in envelope.delivery.answers} <= {
            t.item_id for t in snapshot.history if t.role == "user"
        }
        synthesis: Any = [p for _, p, _, _ in provider.requests if p["mode"] == "SYNTHESIS"][0]
        assert synthesis["measuredDelivery"] is not None
        assert step.result.delivered and signals == []

    asyncio.run(scenario())


def test_report_step_still_reports_when_timing_fails(tmp_path: Path) -> None:
    async def scenario() -> None:
        snapshot, prompts = await _snapshot(tmp_path)
        provider = EvaluationProvider(prompts)
        channel = Channel(UUID("6f1c2a4e-8b3d-4c5e-9f60-7a8b9c0d1e2f"))
        signals: list[SignalCode] = []

        def broken(eligible: object) -> None:
            raise RuntimeError("SYNTHETIC_PRIVATE_FAILURE")

        step = make_step(
            channel,
            lambda: ReportEvaluator(provider.gateway(), prompts, concurrency=REPORT_CONCURRENCY),
            signals,
        )
        step._timing = broken
        await step.consume(PostInterviewLease(snapshot, FakeClock()))
        assert channel.sent[0].status == "partial" and channel.sent[0].delivery is None
        assert signals == []

    asyncio.run(scenario())


@pytest.mark.parametrize("interrupted", [False, True])
def test_v2_same_item_uses_exact_evaluator_answer_identity(
    tmp_path: Path, interrupted: bool
) -> None:
    async def scenario() -> None:
        snapshot, prompts = await _v2_snapshot(tmp_path, interrupted=interrupted)
        context = context_from_snapshot(snapshot, prompts)
        clock = Clock()
        collector = DeliveryTimingCollector(clock)
        for turn in snapshot.history:
            if turn.role == "user":
                answer(
                    collector,
                    clock,
                    item=turn.item_id or "",
                    speech=[(clock.now + 1, clock.now + 5)],
                    end=clock.now + 6,
                    identity=turn.history_index,
                )
                clock.now += 10
        captured: list[int] = []

        def timing(eligible: Mapping[int, tuple[str, bool]]) -> Any:
            metrics = collector.metrics(eligible)
            assert metrics is not None
            captured.append(sum(a.item_id == "PROF-1" for a in metrics.answers))
            return metrics

        provider = EvaluationProvider(prompts)
        channel = Channel(UUID("6f1c2a4e-8b3d-4c5e-9f60-7a8b9c0d1e2f"))
        step = make_step(
            channel,
            lambda: ReportEvaluator(provider.gateway(), prompts, concurrency=REPORT_CONCURRENCY),
            [],
        )
        step._timing = timing
        await step.consume(PostInterviewLease(snapshot, FakeClock()))
        assert captured == [len(context.completed_segments("PROF-1"))]
        assert captured == ([1] if interrupted else [3])
        assert channel.sent[0].delivery is not None

    asyncio.run(scenario())


@pytest.mark.parametrize("fault", ["missing", "unmatched", "duplicate", "wrong_item", "wrong_mode"])
def test_identity_must_be_unique_and_match_evaluator(fault: str) -> None:
    clock = Clock()
    collector = DeliveryTimingCollector(clock)
    identity = None if fault == "missing" else 4
    answer(collector, clock, item="ITEM_A", speech=[(1, 3)], end=4, identity=identity)
    if fault == "duplicate":
        answer(collector, clock, item="ITEM_A", speech=[(5, 7)], end=8, identity=4)
    eligible = {4: ("ITEM_A", False)}
    if fault == "unmatched":
        eligible = {5: ("ITEM_A", False)}
    elif fault == "wrong_item":
        eligible = {4: ("ITEM_B", False)}
    elif fault == "wrong_mode":
        eligible = {4: ("ITEM_A", True)}
    assert collector.metrics(eligible) is None
    assert not collector._answers and not collector._duplicates


def test_excluded_typed_answer_cannot_suppress_valid_spoken_answer() -> None:
    clock = Clock()
    collector = DeliveryTimingCollector(clock)
    answer(collector, clock, item="ITEM_A", speech=[(1, 3)], end=4, identity=1)
    answer(collector, clock, item="ITEM_A", speech=[], end=8, identity=2, typed=True)
    result = collector.metrics({1: ("ITEM_A", False)})
    assert result is not None and [a.answer_id for a in result.answers] == [1]


def test_eligible_typed_answer_preserves_existing_mixed_mode_exclusion() -> None:
    clock = Clock()
    collector = DeliveryTimingCollector(clock)
    answer(collector, clock, item="ITEM_A", speech=[(1, 3)], end=4, identity=1)
    answer(collector, clock, item="ITEM_A", speech=[], end=8, identity=2, typed=True)
    assert collector.metrics({1: ("ITEM_A", False), 2: ("ITEM_A", True)}) is None
