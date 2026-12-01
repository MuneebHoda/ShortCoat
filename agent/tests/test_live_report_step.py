"""The live report step (#115) with a fake model transport and a fake room channel.

No provider client is created: a guard makes any real AnthropicProvider fail.
"""

import asyncio
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from matchwise_agent import report_evaluation, report_pipeline
from matchwise_agent.interview import TerminalSnapshot
from matchwise_agent.lifecycle import PostInterviewLease
from matchwise_agent.report_delivery import ReportDelivery
from matchwise_agent.report_pipeline import (
    REPORT_CONCURRENCY,
    REPORT_DEADLINE_SECONDS,
    LiveReportStep,
    SignalCode,
)
from matchwise_core.llm.contracts import REPORT_ITEM_SECONDS, REPORT_SYNTHESIS_SECONDS
from matchwise_core.report.context import CameraSupport
from matchwise_core.report.delivery import ReportAck, ReportAckResult, ReportEnvelope
from matchwise_core.report.evaluation import ReportEvaluator
from matchwise_core.report.prompts import EvaluatorPrompts
from report_fakes import ANSWER, EvaluationProvider, synthesis_candidate
from state_fixtures import FakeClock
from test_report_evaluation_adapter import _snapshot, _v2_snapshot


@pytest.fixture(autouse=True)
def no_provider_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Network guard: the production factory must never build a real client in tests."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("real provider client created in a test")

    monkeypatch.setattr(report_pipeline, "AnthropicProvider", refuse)


class Channel:
    """Fake room channel; `auto_ack` plays the student's browser."""

    def __init__(self, interview_id: UUID, *, present: bool = True, auto_ack: bool = True):
        self.interview_id = interview_id
        self.present = present
        self.auto_ack = auto_ack
        self.sent: list[ReportEnvelope] = []
        self.acks: list[ReportAckResult] = []
        self.handler: Callable[[str, str], ReportAckResult] | None = None
        self.camera_rpc: Callable[[], str] | None = None

    def bind_report_ack(self, handler: Callable[[str, str], ReportAckResult]) -> None:
        self.handler = handler

    def student_present(self) -> bool:
        return self.present

    async def send_report(self, text: str, attributes: dict[str, str]) -> None:
        envelope = ReportEnvelope.model_validate_json(text, by_alias=True)
        self.sent.append(envelope)
        if self.auto_ack and self.handler is not None:
            ack = ReportAck(
                schema_version=1,
                interview_id=envelope.interview_id,
                delivery_id=envelope.delivery_id,
            )
            self.acks.append(
                self.handler(ack.model_dump_json(by_alias=True), f"student-{self.interview_id}")
            )


def make_step(
    channel: Channel,
    evaluator: Callable[[], ReportEvaluator],
    signals: list[SignalCode],
) -> LiveReportStep:
    async def signal(code: SignalCode) -> None:
        signals.append(code)

    step = LiveReportStep(
        evaluator,
        interview_id=channel.interview_id,
        signal=signal,
        delivery=lambda transport: ReportDelivery(
            transport,
            interview_id=channel.interview_id,
            ack_wait_seconds=0.05,
            poll_seconds=0.01,
            max_sends=2,
        ),
    )
    step.attach(channel)
    return step


async def run(
    tmp_path: Path,
    *,
    v2: bool = False,
    adjust: Callable[[TerminalSnapshot], TerminalSnapshot] = lambda value: value,
    configure: Callable[[EvaluationProvider], None] = lambda provider: None,
    present: bool = True,
    auto_ack: bool = True,
    factory: Callable[[EvaluationProvider, EvaluatorPrompts], ReportEvaluator] | None = None,
) -> tuple[LiveReportStep, Channel, EvaluationProvider, list[SignalCode], PostInterviewLease]:
    snapshot, prompts = await (_v2_snapshot(tmp_path) if v2 else _snapshot(tmp_path))
    snapshot = adjust(snapshot)
    provider = EvaluationProvider(prompts)
    configure(provider)
    interview_id = UUID("6f1c2a4e-8b3d-4c5e-9f60-7a8b9c0d1e2f")
    channel = Channel(interview_id, present=present, auto_ack=auto_ack)
    signals: list[SignalCode] = []

    def evaluator() -> ReportEvaluator:
        if factory is not None:
            return factory(provider, prompts)
        return ReportEvaluator(provider.gateway(), prompts, concurrency=REPORT_CONCURRENCY)

    step = make_step(channel, evaluator, signals)
    lease = PostInterviewLease(snapshot, FakeClock())
    del snapshot
    await step.consume(lease)
    return step, channel, provider, signals, lease


def ended(reason: Any, code: Any = None) -> Callable[[TerminalSnapshot], TerminalSnapshot]:
    def adjust(snapshot: TerminalSnapshot) -> TerminalSnapshot:
        return replace(snapshot, state=replace(snapshot.state, end_reason=reason, error_code=code))

    return adjust


def assert_numbers_only(step: LiveReportStep) -> None:
    line = json.loads(step.result.numeric_line())
    assert set(line) == {"event", "reportStatus", "reportDelivered", "reportGenerationSeconds"}
    assert ANSWER not in step.result.numeric_line()
    assert ANSWER not in repr(vars(step))


@pytest.mark.parametrize(
    ("reason", "code", "status"),
    [
        ("completed", None, "complete"),
        ("user_ended", None, "partial"),
        ("hard_stop", None, "partial"),
        ("error", "technical_failure", "partial"),
    ],
)
@pytest.mark.parametrize("v2", [False, True])
def test_every_ending_is_evaluated_validated_and_delivered(
    tmp_path: Path, reason: str, code: str | None, status: str, v2: bool
) -> None:
    async def scenario() -> None:
        step, channel, provider, signals, lease = await run(
            tmp_path, adjust=ended(reason, code), v2=v2
        )
        assert [envelope.status for envelope in channel.sent] == [status]
        assert channel.sent[0].transcript and channel.sent[0].report is not None
        assert [ack.code for ack in channel.acks] == ["accepted"]
        assert step.result.delivered and step.result.status == status
        assert signals == []
        assert step.result.report_tokens is not None
        assert step.result.report_tokens.input_tokens > 0
        assert step.result.generation_seconds is not None
        assert 0 <= step.result.generation_seconds < 30
        # Memory: the lease, evaluator inputs and the step hold no content afterwards.
        assert lease.closed and lease.snapshot is None
        assert provider.closed
        assert_numbers_only(step)

    asyncio.run(scenario())


def test_report_calls_use_the_approved_bounds(tmp_path: Path) -> None:
    async def scenario() -> None:
        _, _, provider, _, _ = await run(tmp_path, adjust=ended("completed"))
        modes = [payload["mode"] for _, payload, _, _ in provider.requests]
        assert modes[-1] == "SYNTHESIS" and set(modes[:-1]) == {"ITEM"}
        for _, payload, _, timeout in provider.requests:
            limit = (
                REPORT_SYNTHESIS_SECONDS if payload["mode"] == "SYNTHESIS" else REPORT_ITEM_SECONDS
            )
            assert 0 < timeout <= min(limit, REPORT_DEADLINE_SECONDS)
        assert REPORT_CONCURRENCY == 6 and REPORT_DEADLINE_SECONDS == 120

    asyncio.run(scenario())


def test_no_completed_answer_delivers_the_insufficient_evidence_message(tmp_path: Path) -> None:
    def no_answers(snapshot: TerminalSnapshot) -> TerminalSnapshot:
        return replace(
            snapshot,
            history=tuple(turn for turn in snapshot.history if turn.role != "user"),
        )

    async def scenario() -> None:
        step, channel, provider, signals, _ = await run(tmp_path, adjust=no_answers)
        assert [envelope.status for envelope in channel.sent] == ["insufficient_evidence"]
        assert step.result.delivered and signals == []
        assert not provider.requests

    asyncio.run(scenario())


def test_a_rejected_synthesis_falls_back_to_validated_items(tmp_path: Path) -> None:
    def invalid_synthesis(provider: EvaluationProvider) -> None:
        provider.handler = lambda payload, repair: (
            "{}" if payload["mode"] == "SYNTHESIS" else provider.response(payload)
        )

    async def scenario() -> None:
        step, channel, _, signals, _ = await run(tmp_path, configure=invalid_synthesis)
        envelope = channel.sent[0]
        assert envelope.status == "validation_failed" and envelope.items
        assert step.result.delivered and signals == []

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["provider", "configuration"])
def test_evaluator_or_provider_failure_sends_unavailable_and_the_refund_signal(
    tmp_path: Path, failure: str
) -> None:
    def broken(provider: EvaluationProvider) -> None:
        provider.handler = lambda payload, repair: "not json"

    def unavailable_factory(provider: EvaluationProvider, prompts: EvaluatorPrompts) -> Any:
        raise RuntimeError("report_step: configuration")

    async def scenario() -> None:
        step, channel, _, signals, lease = await run(
            tmp_path,
            configure=broken if failure == "provider" else lambda provider: None,
            factory=unavailable_factory if failure == "configuration" else None,
        )
        envelope = channel.sent[0]
        assert envelope.status == "unavailable"
        assert envelope.report is None and not envelope.items and not envelope.transcript
        assert signals == ["report_unavailable"]
        assert step.result.status == "unavailable" and lease.closed
        assert_numbers_only(step)

    asyncio.run(scenario())


def test_no_acknowledgement_within_the_bound_sends_report_undelivered(tmp_path: Path) -> None:
    async def scenario() -> None:
        step, channel, _, signals, lease = await run(tmp_path, auto_ack=False)
        assert len(channel.sent) == 2  # the bounded resend budget in this test
        assert not step.result.delivered and signals == ["report_undelivered"]
        assert lease.closed

    asyncio.run(scenario())


def test_a_student_who_left_after_two_minutes_gets_no_evaluation(tmp_path: Path) -> None:
    async def scenario() -> None:
        step, channel, provider, signals, lease = await run(
            tmp_path, adjust=ended("error", "client_disconnected")
        )
        assert not provider.requests and not channel.sent and signals == []
        assert step.result.status is None and lease.closed

    asyncio.run(scenario())


def test_cancellation_during_evaluation_drops_everything_without_a_signal(tmp_path: Path) -> None:
    async def scenario() -> None:
        snapshot, prompts = await _snapshot(tmp_path)
        provider = EvaluationProvider(prompts)
        provider.block_mode = "ITEM"
        interview_id = UUID("6f1c2a4e-8b3d-4c5e-9f60-7a8b9c0d1e2f")
        channel = Channel(interview_id)
        signals: list[SignalCode] = []
        step = make_step(
            channel,
            lambda: ReportEvaluator(provider.gateway(), prompts, concurrency=REPORT_CONCURRENCY),
            signals,
        )
        lease = PostInterviewLease(snapshot, FakeClock())
        del snapshot
        task = asyncio.create_task(step.consume(lease))
        await provider.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert provider.cancelled >= 1 and provider.closed
        assert lease.closed and lease.snapshot is None
        assert not channel.sent and signals == []

    asyncio.run(scenario())


def _scores(envelope: ReportEnvelope) -> tuple[object, ...]:
    assert envelope.report is not None
    sheet = envelope.report.score_sheet
    return (
        tuple((domain.id, domain.score) for domain in sheet.domains),
        sheet.weighted_average,
        sheet.global_rating,
    )


def camera_sensitive(provider: EvaluationProvider) -> None:
    """A model that WOULD let camera numbers lower a domain score if it received them."""

    def handler(payload: dict[str, Any], repair: bool) -> dict[str, Any]:
        if payload["mode"] != "SYNTHESIS":
            return provider.response(payload)
        candidate = synthesis_candidate(payload, provider.prompts)
        if payload["cameraSupport"]:
            for entry in candidate["scoreSheet"]["domains"]:
                if entry["score"] == 3.0:
                    entry["score"] = 2.5
                    break
        return candidate

    provider.handler = handler


def test_camera_numbers_never_reach_scoring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Owner condition (2026-11-12): domain scores, weighted average and global rating are
    identical with and without camera input. The negative control injects camera support
    into the evaluator context (the forbidden wiring) and shows the scores then change."""

    async def scenario() -> None:
        _, without, provider_off, _, _ = await run(
            tmp_path / "off", adjust=ended("completed"), configure=camera_sensitive
        )
        # Camera on in the browser: the live step has no camera input path at all, so
        # the SYNTHESIS request and the scores are identical.
        _, with_camera, provider_on, _, _ = await run(
            tmp_path / "on", adjust=ended("completed"), configure=camera_sensitive
        )
        synthesis = [
            [p for _, p, _, _ in provider.requests if p["mode"] == "SYNTHESIS"][0]
            for provider in (provider_off, provider_on)
        ]
        assert synthesis[0]["cameraSupport"] == synthesis[1]["cameraSupport"] == []
        assert _scores(without.sent[0]) == _scores(with_camera.sent[0])

        # Negative control: wire camera numbers into the evaluator context.
        original = report_evaluation.context_from_snapshot

        def with_camera_support(snapshot: TerminalSnapshot, prompts: EvaluatorPrompts) -> Any:
            context = original(snapshot, prompts)
            student = next(s.id for s in context.segments if s.role == "user")
            return original(
                snapshot,
                prompts,
                camera_support=(
                    CameraSupport(
                        metric="eye_contact",
                        segment_ids=(student,),
                        text="Eye contact was about 64% of the interview.",
                    ),
                ),
            )

        monkeypatch.setattr(report_pipeline, "context_from_snapshot", with_camera_support)
        _, forbidden, _, _, _ = await run(
            tmp_path / "forbidden", adjust=ended("completed"), configure=camera_sensitive
        )
        assert _scores(forbidden.sent[0]) != _scores(without.sent[0])

    asyncio.run(scenario())


def test_production_factory_uses_the_report_model_and_sixty_second_ceiling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from live_fixtures import make_instructions
    from matchwise_agent.config import AgentSettings
    from test_audio_runtime import ENV

    built: list[dict[str, object]] = []

    class Recorded:
        def __init__(self, **kwargs: object) -> None:
            built.append({key: value for key, value in kwargs.items() if key != "api_key"})

        async def aclose(self) -> None:
            pass

    monkeypatch.setattr(report_pipeline, "AnthropicProvider", Recorded)
    instructions = make_instructions(tmp_path)
    evaluator = report_pipeline.build_report_evaluator(
        AgentSettings.from_environment(ENV), instructions
    )
    assert built == [{"max_timeout": 60.0}]
    assert evaluator.concurrency == REPORT_CONCURRENCY
    assert evaluator.gateway.models.report.model == "claude-sonnet-5-5"
    assert evaluator.gateway.deadline_seconds <= 10
    settings = AgentSettings.from_environment(ENV)
    for unsupported in (
        settings.model_copy(update={"anthropic_api_key": None}),
        settings.model_copy(update={"llm_report_provider": "other"}),
    ):
        with pytest.raises(RuntimeError, match="configuration"):
            report_pipeline.build_report_evaluator(unsupported, instructions)
    assert len(built) == 1


def test_runtime_waits_for_the_report_before_cleanup() -> None:
    from types import SimpleNamespace

    from matchwise_agent.bound_runtime import _finish_report

    async def scenario() -> None:
        order: list[str] = []
        state = SimpleNamespace(end_reason=None)

        async def provider_failure() -> None:
            order.append("ending")
            state.end_reason = "error"
            runtime.lease = object()

        runtime: Any = SimpleNamespace(
            coordinator=SimpleNamespace(state=state),
            provider_failure=provider_failure,
            lease=None,
        )
        signals: list[SignalCode] = []

        async def never() -> ReportEvaluator:
            raise AssertionError

        step = LiveReportStep(
            never,  # type: ignore[arg-type]
            interview_id=UUID("6f1c2a4e-8b3d-4c5e-9f60-7a8b9c0d1e2f"),
            signal=lambda code: asyncio.sleep(0),
        )
        # Not attached to a room transport (test fakes): nothing waits.
        await asyncio.wait_for(_finish_report(runtime, step), 1)
        assert order == []
        step.attach(Channel(UUID("6f1c2a4e-8b3d-4c5e-9f60-7a8b9c0d1e2f")))
        waiter = asyncio.create_task(_finish_report(runtime, step))
        await asyncio.sleep(0.05)
        assert order == ["ending"] and not waiter.done()
        step._finished.set()
        await asyncio.wait_for(waiter, 1)
        assert signals == []

    asyncio.run(scenario())
