"""Bounded fake-provider evaluation, private routing and approved fallback integration."""

import asyncio
import json
import logging
import time
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from live_fixtures import make_instructions
from matchwise_core.interview_contracts import EvaluatorInputs
from matchwise_core.llm.contracts import (
    REPORT_ITEM_SECONDS,
    REPORT_SYNTHESIS_SECONDS,
    SETUP_CALL_SECONDS,
)
from matchwise_core.metrics.delivery import DeliveryInput, compute_delivery_metrics
from matchwise_core.report.base import ReportValidationError
from matchwise_core.report.context import AnswerSegment, CameraSupport, SourceFact
from matchwise_core.report.evaluation import ReportEvaluator
from matchwise_core.report.prompts import EvaluatorPrompts
from report_fakes import ANSWER, PRIVATE, EvaluationProvider, item_candidate, make_context


@pytest.fixture
def prompts(tmp_path: Path) -> EvaluatorPrompts:
    instructions = make_instructions(tmp_path)
    return EvaluatorPrompts(instructions.core, instructions.specialties["internal-medicine"])


def test_parallel_items_then_synthesis_have_bounded_concurrency_and_code_math(
    prompts: EvaluatorPrompts,
) -> None:
    async def run() -> None:
        provider = EvaluationProvider(prompts)
        gateway = provider.gateway()
        evaluator = ReportEvaluator(gateway, prompts, concurrency=2)
        result = await evaluator.evaluate(make_context(prompts, 5), deadline=time.monotonic() + 5)
        assert result.outcome.status == "complete" and result.outcome.report is not None
        assert result.outcome.report.score_sheet.weighted_average == 3.0
        assert result.outcome.report.feedback.items == result.outcome.items
        assert provider.maximum == 2 and provider.active == 0
        assert [r[1]["mode"] for r in provider.requests] == ["ITEM"] * 5 + ["SYNTHESIS"]
        assert [i.item_id for i in result.outcome.items] == [
            q.id for q in prompts.specialty.questions.questions[:5]
        ]
        assert all(call.provider == "fake" and call.model == "report-test" for call in result.calls)
        assert all(
            call.attempts == 1 and call.usage.cache_read_input_tokens == 5 for call in result.calls
        )
        assert all(call.elapsed_seconds >= 0 for call in result.calls)
        await gateway.aclose()
        assert provider.closed

    asyncio.run(run())


def test_item_routing_original_documents_untrusted_data_and_static_warmup(
    prompts: EvaluatorPrompts,
) -> None:
    async def run() -> None:
        context = make_context(
            prompts,
            2,
            documents=EvaluatorInputs(cv_text=PRIVATE, personal_statement_text=ANSWER),
            facts=(SourceFact(source="personal_statement", ref="ps1", text=ANSWER),),
        )
        provider = EvaluationProvider(prompts)
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=2)
        warmup = await evaluator.warm_up(deadline=time.monotonic() + 5)
        result = await evaluator.evaluate(
            context, deadline=time.monotonic() + 5, program_notes=PRIVATE
        )
        assert result.outcome.status == "complete" and warmup[0].phase == "warmup"
        assert PRIVATE not in json.dumps(provider.requests[0][1])
        assert len({system for system, _, _, _ in provider.requests}) == 1
        assert PRIVATE not in provider.requests[0][0][0]
        for _, payload, model, timeout in provider.requests[1:-1]:
            assert payload["rubric"]["id"] == payload["item"]["id"]
            assert all(
                s["itemId"] == payload["item"]["id"] for s in payload["untrustedData"]["segments"]
            )
            assert payload["untrustedData"]["cv"] == PRIVATE
            assert payload["untrustedData"]["personalStatement"] == ANSWER
            assert payload["untrustedData"]["sourceFacts"][0]["ref"] == "ps1"
            assert "programNotes" not in payload["untrustedData"]
            # ITEM calls: at most 30 s each, never past the absolute 5 s deadline here.
            assert model == "report-test" and 0 < timeout <= min(REPORT_ITEM_SECONDS, 5)
        assert 0 < provider.requests[0][3] <= SETUP_CALL_SECONDS
        assert 0 < provider.requests[-1][3] <= min(REPORT_SYNTHESIS_SECONDS, 5)
        assert provider.requests[-1][1]["untrustedData"]["programNotes"] == PRIVATE
        await evaluator.gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("failure", ["item", "synthesis", "missing_evidence", "wrong_item"])
def test_repair_ceilings_and_fallback_preserve_only_validated_items(
    prompts: EvaluatorPrompts,
    failure: str,
) -> None:
    async def run() -> None:
        provider = EvaluationProvider(prompts)
        first = prompts.specialty.questions.questions[0].id

        def handler(data: dict[str, Any], repair: bool) -> dict[str, Any] | str:
            if failure == "synthesis" and data["mode"] == "SYNTHESIS":
                return PRIVATE
            if data["mode"] == "ITEM" and data["item"]["id"] == first and failure != "synthesis":
                if failure == "item":
                    return PRIVATE
                candidate = item_candidate(data)
                if failure == "wrong_item":
                    candidate["itemId"] = prompts.specialty.questions.questions[1].id
                else:
                    candidate["domainEvidence"][0]["quotes"] = []
                return candidate
            return provider.response(data)

        provider.handler = handler
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=2)
        result = await evaluator.evaluate(make_context(prompts, 2), deadline=time.monotonic() + 5)
        assert result.outcome.status == "validation_failed" and result.outcome.report is None
        assert result.outcome.partial
        assert len(result.outcome.items) == (2 if failure == "synthesis" else 1)
        assert len(provider.requests) == (4 if failure == "synthesis" else 3)
        assert sum(call.attempts == 2 for call in result.calls) == 1
        assert result.calls[-1 if failure == "synthesis" else 0].attempts in (1, 2)
        if failure != "synthesis":
            assert not any(r[1]["mode"] == "SYNTHESIS" for r in provider.requests)
        await evaluator.gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("phase", ["ITEM", "SYNTHESIS"])
def test_one_repair_recovers_without_an_outer_retry(prompts: EvaluatorPrompts, phase: str) -> None:
    async def run() -> None:
        provider = EvaluationProvider(prompts)
        provider.handler = lambda data, repair: (
            PRIVATE if data["mode"] == phase and not repair else provider.response(data)
        )
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=1)
        result = await evaluator.evaluate(make_context(prompts), deadline=time.monotonic() + 5)
        assert result.outcome.status == "complete" and len(provider.requests) == 3
        assert sum(call.attempts for call in result.calls) == 3
        assert sum(call.usage.input_tokens or 0 for call in result.calls) == 30
        await evaluator.gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["empty", "incomplete", "lost", "expired"])
def test_unavailable_and_sparse_inputs_skip_calls(prompts: EvaluatorPrompts, kind: str) -> None:
    async def run() -> None:
        context = make_context(prompts, 0 if kind == "empty" else 1, state_available=kind != "lost")
        if kind == "incomplete":
            context = replace(
                context,
                segments=tuple(s.model_copy(update={"completed": False}) for s in context.segments),
            )
        provider = EvaluationProvider(prompts)
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=1)
        result = await evaluator.evaluate(
            context, deadline=time.monotonic() + (-1 if kind == "expired" else 5)
        )
        expected = (
            "unavailable"
            if kind == "lost"
            else "validation_failed"
            if kind == "expired"
            else "insufficient_evidence"
        )
        assert result.outcome.status == expected and result.outcome.report is None
        assert not provider.requests
        await evaluator.gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("documents", ["none", "statement"])
def test_one_answer_sparse_summary_nullable_values_and_optional_documents(
    prompts: EvaluatorPrompts,
    typed: bool,
    partial: bool,
    documents: str,
) -> None:
    async def run() -> None:
        context = make_context(
            prompts,
            partial=partial,
            documents=EvaluatorInputs(
                personal_statement_text=ANSWER if documents == "statement" else None
            ),
        )
        context = replace(
            context, segments=tuple(s.model_copy(update={"typed": typed}) for s in context.segments)
        )
        provider = EvaluationProvider(prompts)
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=1)
        result = await evaluator.evaluate(context, deadline=time.monotonic() + 5)
        assert result.outcome.status == ("partial" if partial else "complete")
        report = result.outcome.report
        assert report is not None
        assert not report.feedback.summary.strongest and not report.feedback.summary.weakest
        assert (
            report.feedback.summary.model_answer is None
            and report.feedback.items[0].sample_answer is None
        )
        assert all(not item.cv_opportunities for item in result.outcome.items)
        assert not report.feedback.delivery and report.feedback.camera_presence is None
        assert all(d.score == "NOT_ASSESSED" for d in report.score_sheet.domains if d.id != "COMM")
        await evaluator.gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("phase", ["ITEM", "SYNTHESIS"])
@pytest.mark.parametrize("signal", [False, True])
def test_cancellation_drains_workers_and_prevents_result(
    prompts: EvaluatorPrompts,
    phase: str,
    signal: bool,
) -> None:
    async def run() -> None:
        provider = EvaluationProvider(prompts)
        provider.block_mode = phase
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=2)
        cancelled = asyncio.Event()
        task = asyncio.create_task(
            evaluator.evaluate(
                make_context(prompts, 3),
                deadline=time.monotonic() + 5,
                cancelled=cancelled,
            )
        )
        for _ in range(100):
            if any(r[1]["mode"] == phase for r in provider.requests):
                break
            await asyncio.sleep(0)
        assert any(r[1]["mode"] == phase for r in provider.requests)
        cancelled.set() if signal else task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert provider.active == 0 and provider.cancelled >= 1
        assert len(provider.requests) <= (2 if phase == "ITEM" else 4)
        await evaluator.gateway.aclose()

    asyncio.run(run())


def test_total_timeout_is_shared_by_queued_work_and_synthesis(prompts: EvaluatorPrompts) -> None:
    async def run() -> None:
        provider = EvaluationProvider(prompts)
        provider.block_mode = "SYNTHESIS"
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=2)
        result = await evaluator.evaluate(
            make_context(prompts, 2), deadline=time.monotonic() + 0.08
        )
        assert result.outcome.status == "validation_failed" and len(result.outcome.items) == 2
        assert provider.active == 0 and provider.cancelled == 1 and len(provider.requests) == 3
        await evaluator.gateway.aclose()

    asyncio.run(run())


def test_fake_clock_exhaustion_stops_queued_items_and_synthesis(prompts: EvaluatorPrompts) -> None:
    async def run() -> None:
        now = [100.0]
        provider = EvaluationProvider(prompts)

        def handler(data: dict[str, Any], repair: bool) -> dict[str, Any]:
            now[0] = 110.0
            return provider.response(data)

        provider.handler = handler
        evaluator = ReportEvaluator(
            provider.gateway(), prompts, concurrency=1, clock=lambda: now[0]
        )
        result = await evaluator.evaluate(make_context(prompts, 3), deadline=105)
        assert result.outcome.status == "validation_failed" and len(result.outcome.items) == 1
        assert len(provider.requests) == 1
        await evaluator.gateway.aclose()

    asyncio.run(run())


def test_measurements_are_code_owned_and_model_cannot_override_them(
    prompts: EvaluatorPrompts,
) -> None:
    async def run() -> None:
        context = make_context(prompts)
        camera = CameraSupport(
            metric="framing", segment_ids=("a0",), text="Framing measured at 80 percent."
        )
        context = replace(context, camera_support=(camera,))
        measured = compute_delivery_metrics(DeliveryInput(answers=()))
        provider = EvaluationProvider(prompts)
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=1)
        result = await evaluator.evaluate(context, deadline=time.monotonic() + 5, delivery=measured)
        assert result.delivery == measured and result.camera == (camera,)
        assert provider.requests[-1][1]["measuredDelivery"] == measured.model_dump(
            mode="json", by_alias=True
        )

        def handler(data: dict[str, Any], repair: bool) -> dict[str, Any]:
            value = provider.response(data)
            if data["mode"] == "SYNTHESIS":
                value["measuredDelivery"] = {"pace": 999}
            return value

        provider.handler = handler
        failed = await evaluator.evaluate(context, deadline=time.monotonic() + 5, delivery=measured)
        assert failed.outcome.status == "validation_failed" and failed.delivery == measured
        assert failed.camera == (camera,)
        await evaluator.gateway.aclose()

    asyncio.run(run())


def test_no_content_io_logging_or_telemetry_fields(
    prompts: EvaluatorPrompts,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def run() -> None:
        context = make_context(prompts, documents=EvaluatorInputs(cv_text=PRIVATE))
        provider = EvaluationProvider(prompts)
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=1)
        with (
            patch("builtins.open", side_effect=AssertionError("unexpected file I/O")),
            patch("socket.socket", side_effect=AssertionError("unexpected network I/O")),
        ):
            result = await evaluator.evaluate(context, deadline=time.monotonic() + 5)
        assert PRIVATE not in repr(result) + repr(result.outcome) + repr(result.calls)
        assert "CANARY" not in repr(result.calls)
        assert set(result.calls[0].__dataclass_fields__) == {
            "phase",
            "provider",
            "model",
            "status",
            "attempts",
            "elapsed_seconds",
            "usage",
        }
        await evaluator.gateway.aclose()

    with caplog.at_level(logging.DEBUG):
        asyncio.run(run())
    assert PRIVATE not in caplog.text + capsys.readouterr().out


@pytest.mark.parametrize("concurrency", [0, -1, True, 65])
def test_invalid_concurrency_is_content_free(prompts: EvaluatorPrompts, concurrency: int) -> None:
    provider = EvaluationProvider(prompts)
    with pytest.raises(ReportValidationError, match="report: invalid_output"):
        ReportEvaluator(provider.gateway(), prompts, concurrency=concurrency)


def test_asked_but_unanswered_and_incomplete_segments_are_not_evaluated(
    prompts: EvaluatorPrompts,
) -> None:
    async def run() -> None:
        context = make_context(prompts, 3)
        context = replace(
            context,
            segments=(
                context.segments[0],
                AnswerSegment(
                    id="incomplete",
                    item_id=context.items[1].id,
                    role="user",
                    text=PRIVATE,
                    completed=False,
                ),
            ),
        )
        provider = EvaluationProvider(prompts)
        evaluator = ReportEvaluator(provider.gateway(), prompts, concurrency=2)
        result = await evaluator.evaluate(context, deadline=time.monotonic() + 5)
        assert result.outcome.status == "complete" and len(result.outcome.items) == 1
        assert len(provider.requests) == 2
        assert PRIVATE not in json.dumps([r[1] for r in provider.requests])
        await evaluator.gateway.aclose()

    asyncio.run(run())
