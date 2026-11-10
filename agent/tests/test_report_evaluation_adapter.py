"""Session-lifecycle integration of the evaluator through the report-consumer interface."""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest
from interview_fakes import ConstantRandom, FakeModel, FakeSpeech
from live_fixtures import make_instructions, make_plan
from matchwise_agent.controls import InterviewRuntime
from matchwise_agent.interview import InterviewCoordinator, TerminalSnapshot
from matchwise_agent.lifecycle import PostInterviewLease, ReportConsumer
from matchwise_agent.prompts import StudentContext
from matchwise_agent.report_evaluation import EvaluationConsumer, context_from_snapshot
from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import EvaluatorInputs
from matchwise_core.report.base import ReportValidationError
from matchwise_core.report.evaluation import EvaluationResult, ReportEvaluator
from matchwise_core.report.prompts import EvaluatorPrompts
from report_fakes import ANSWER, PRIVATE, EvaluationProvider
from state_fixtures import FakeClock
from test_controls import Consumer, Lifecycle, Transport, request


@dataclass
class Session:
    runtime: InterviewRuntime
    clock: FakeClock
    prompts: EvaluatorPrompts
    provider: EvaluationProvider
    received: list[tuple[EvaluationResult, bool]]
    done: asyncio.Event


def _runtime(
    bundle: InstructionSets,
    consumer: ReportConsumer,
    clock: FakeClock,
    evaluator_inputs: EvaluatorInputs | None = None,
) -> InterviewRuntime:
    selection, _ = make_plan(bundle)
    coordinator = InterviewCoordinator(
        bundle,
        selection,
        target_minutes=15,
        context=StudentContext(styles=("traditional",)),
        clock=clock,
        rng=ConstantRandom(),
        model=FakeModel(),
        speech=FakeSpeech(),
    )
    return InterviewRuntime(
        coordinator,
        interview_id=uuid4(),
        transport=Transport(),
        lifecycle=Lifecycle(),
        clock=clock,
        report_consumer=consumer,
        evaluator_inputs=evaluator_inputs,
    )


def make_session(tmp_path: Path, evaluator_inputs: EvaluatorInputs | None = None) -> Session:
    bundle = make_instructions(tmp_path)
    prompts = EvaluatorPrompts(bundle.core, bundle.specialties["internal-medicine"])
    provider = EvaluationProvider(prompts)
    received: list[tuple[EvaluationResult, bool]] = []
    done = asyncio.Event()

    async def receive(result: EvaluationResult, lease: PostInterviewLease) -> None:
        # #39 owns delivery; here the next stage only observes the handed-over result.
        received.append((result, lease.snapshot is None))
        done.set()

    consumer = EvaluationConsumer(
        ReportEvaluator(provider.gateway(), prompts, concurrency=2),
        deadline=lambda: time.monotonic() + 5,
        receive=receive,
    )
    clock = FakeClock()
    runtime = _runtime(bundle, consumer, clock, evaluator_inputs)
    return Session(runtime, clock, prompts, provider, received, done)


async def start(s: Session) -> None:
    await s.runtime.coordinator.prepare()
    await s.runtime.respond()
    await asyncio.sleep(0)


async def end(s: Session) -> None:
    await s.runtime.control(
        "mw.end", request(s.runtime, confirmed=True), s.runtime.student_identity
    )


def test_ended_session_evaluates_only_answered_items_and_releases_memory(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        s = make_session(tmp_path, EvaluatorInputs(cv_text=f"{PRIVATE}. Second clause."))
        await start(s)
        await s.runtime.coordinator.record_answer(ANSWER, typed=True)
        asked = s.runtime.coordinator.state.asked_item_ids
        await end(s)
        await asyncio.wait_for(s.done.wait(), 5)
        [(result, released)] = s.received
        assert not released  # The lease is still owned by the next stage during handover.
        # User-ended sessions are partial; the evaluator never upgrades them to complete.
        assert result.outcome.status == "partial" and result.outcome.partial
        modes = [payload["mode"] for _, payload, _, _ in s.provider.requests]
        assert modes == ["ITEM", "SYNTHESIS"]
        item = s.provider.requests[0][1]
        assert item["item"]["id"] in asked
        segments = item["untrustedData"]["segments"]
        assert {segment["itemId"] for segment in segments} == {item["item"]["id"]}
        assert [s["typed"] for s in segments if s["role"] == "user"] == [True]
        assert item["untrustedData"]["cv"].startswith(PRIVATE)
        refs = [fact["ref"] for fact in item["untrustedData"]["sourceFacts"]]
        assert refs == ["cv_0", "cv_1"]
        assert PRIVATE not in repr(result) + repr(result.calls)
        await asyncio.sleep(0)
        await s.runtime.poll_once()
        assert s.runtime.lease is not None and s.runtime.lease.closed
        assert s.runtime.lease.snapshot is None and s.runtime.closed
        await s.runtime.aclose()
        await s.provider.gateway().aclose()

    with caplog.at_level(logging.DEBUG):
        asyncio.run(scenario())
    assert PRIVATE not in caplog.text


def test_zero_answer_session_returns_not_assessed_without_model_calls(tmp_path: Path) -> None:
    async def scenario() -> None:
        s = make_session(tmp_path)
        await start(s)
        await end(s)
        await asyncio.wait_for(s.done.wait(), 5)
        [(result, _)] = s.received
        assert result.outcome.status == "insufficient_evidence"
        assert result.outcome.report is None and not result.outcome.items
        assert not s.provider.requests and not result.calls
        await s.runtime.aclose()

    asyncio.run(scenario())


def test_runtime_cancellation_cancels_pending_evaluation_and_skips_handover(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        s = make_session(tmp_path)
        s.provider.block_mode = "ITEM"
        await start(s)
        await s.runtime.coordinator.record_answer(ANSWER)
        await end(s)
        await asyncio.wait_for(s.provider.entered.wait(), 5)
        await s.runtime.aclose()
        assert s.provider.cancelled == 1 and s.provider.active == 0
        assert not s.received and not s.done.is_set()
        assert s.runtime.lease is not None and s.runtime.lease.snapshot is None

    asyncio.run(scenario())


def test_disposed_lease_never_starts_evaluation(tmp_path: Path) -> None:
    async def scenario() -> None:
        s = make_session(tmp_path)
        lease = PostInterviewLease(cast(TerminalSnapshot, object()), s.clock)
        lease.dispose()
        consumer = EvaluationConsumer(
            ReportEvaluator(s.provider.gateway(), s.prompts, concurrency=1),
            deadline=lambda: time.monotonic() + 5,
            receive=lambda *_: pytest.fail("unexpected handover"),
        )
        await consumer.consume(lease)
        assert not s.provider.requests and lease.closed

    asyncio.run(scenario())


async def _snapshot(tmp_path: Path) -> tuple[TerminalSnapshot, EvaluatorPrompts]:
    bundle = make_instructions(tmp_path)
    prompts = EvaluatorPrompts(bundle.core, bundle.specialties["internal-medicine"])
    capture = Consumer()
    runtime = _runtime(bundle, capture, FakeClock())
    await runtime.coordinator.prepare()
    await runtime.respond()
    await asyncio.sleep(0)
    await runtime.coordinator.record_answer(ANSWER)
    await runtime.control("mw.end", request(runtime, confirmed=True), runtime.student_identity)
    await capture.entered.wait()
    assert capture.lease is not None and capture.lease.snapshot is not None
    snapshot = capture.lease.snapshot
    capture.release.set()
    await runtime.aclose()
    return snapshot, prompts


def test_context_uses_only_code_authorized_asked_items(tmp_path: Path) -> None:
    async def scenario() -> None:
        snapshot, prompts = await _snapshot(tmp_path)
        context = context_from_snapshot(snapshot, prompts)
        asked = snapshot.state.asked_item_ids
        # Drawn-but-unasked items never reach evaluation.
        assert tuple(item.id for item in context.items) == asked
        assert set(snapshot.state.selection.random_item_ids) - set(asked)
        assert context.partial and not context.facts
        assert context.segments and all(s.item_id in asked for s in context.segments)
        forged = replace(
            snapshot,
            state=replace(
                snapshot.state,
                asked_item_ids=(*snapshot.state.asked_item_ids, "UNAUTHORIZED_ITEM"),
            ),
        )
        with pytest.raises(ReportValidationError) as error:
            context_from_snapshot(forged, prompts)
        assert str(error.value) == "report: invalid_output"
        assert ANSWER not in json.dumps(str(error.value))

    asyncio.run(scenario())
