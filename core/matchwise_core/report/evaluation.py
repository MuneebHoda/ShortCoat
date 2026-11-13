"""Memory-only, bounded ITEM -> SYNTHESIS orchestration through the existing gateway."""

import asyncio
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Literal

from pydantic import BaseModel

from matchwise_core.llm import Gateway, GatewayError, TokenUsage
from matchwise_core.llm.contracts import REPORT_ITEM_SECONDS, REPORT_SYNTHESIS_SECONDS
from matchwise_core.metrics.delivery import DeliveryMetrics
from matchwise_core.selection import NaturalItem

from .base import ReportModel, invalid, parse
from .context import CameraSupport, ReportContext
from .models import ItemResult, ReportJudgments
from .prompts import EvaluatorPrompts
from .validation import ReportOutcome, ReportValidator


class _Warmup(ReportModel):
    ready: Literal[True]


@dataclass(frozen=True, slots=True)
class EvaluationCall:
    """Allowlisted attribution only; no item IDs, prompts, results or exception text."""

    phase: Literal["warmup", "item", "synthesis"]
    provider: str
    model: str
    status: str
    attempts: int
    elapsed_seconds: float
    usage: TokenUsage


@dataclass(frozen=True, slots=True, repr=False)
class EvaluationResult:
    outcome: ReportOutcome
    delivery: DeliveryMetrics | None
    camera: tuple[CameraSupport, ...]
    calls: tuple[EvaluationCall, ...]

    def __repr__(self) -> str:
        return f"EvaluationResult(status={self.outcome.status!r})"


def validate_synthesis_judgments(
    validator: ReportValidator, items: tuple[ItemResult, ...], raw: str
) -> ReportOutcome:
    judgments: ReportJudgments | None = None
    feedback: dict[str, object] = {}
    try:
        judgments = parse(ReportJudgments, raw)
        feedback = judgments.feedback.model_dump(mode="json", by_alias=True)
        feedback["items"] = [item.model_dump(mode="json", by_alias=True) for item in items]
        return validator.validate_synthesis(
            {
                "scoreSheet": judgments.score_sheet.model_dump(mode="json", by_alias=True),
                "feedback": feedback,
            },
            items,
        )
    finally:
        raw, items, judgments = "", (), None
        feedback.clear()
        del validator


class ReportEvaluator:
    """Caller owns the gateway and chooses concurrency and an absolute job deadline.

    No new generation-time policy is implied by the 180s delivery lease. Each
    gateway unit retains its existing <=10s deadline and one repair. The outer
    job deadline also bounds queued calls, all repairs and synthesis together.
    """

    def __init__(
        self,
        gateway: Gateway,
        prompts: EvaluatorPrompts,
        *,
        concurrency: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if type(concurrency) is not int or not 1 <= concurrency <= 64 or not callable(clock):
            invalid()
        self.gateway = gateway
        self.prompts = prompts
        self.concurrency = concurrency
        self.clock = clock

    def _remaining(self, deadline: float) -> float:
        if type(deadline) not in (int, float) or not math.isfinite(deadline):
            invalid()
        now = self.clock()
        if type(now) not in (int, float) or not math.isfinite(now):
            invalid()
        return max(0.0, deadline - now)

    async def _call[T](
        self,
        phase: Literal["warmup", "item", "synthesis"],
        data: str,
        schema: type[BaseModel],
        validate: Callable[[str], T],
        calls: list[EvaluationCall],
        deadline: float | None = None,
    ) -> T | None:
        spec = self.gateway.models.report
        # Per-call ceilings (owner decision, #115), never past the absolute report
        # deadline; warm-up keeps the gateway default.
        limit = {"item": REPORT_ITEM_SECONDS, "synthesis": REPORT_SYNTHESIS_SECONDS}.get(phase)
        if limit is not None and deadline is not None:
            remaining = self._remaining(deadline)
            if not remaining:
                return None
            limit = min(limit, remaining)
        try:
            result = await self.gateway.generate(
                purpose="report",
                system=self.prompts.system,
                data=data,
                schema=schema,
                validate=validate,
                deadline_seconds=limit,
            )
            calls.append(
                EvaluationCall(
                    phase,
                    spec.provider,
                    spec.model,
                    "ok",
                    result.attempts,
                    result.elapsed_seconds,
                    result.usage,
                )
            )
            return result.content
        except GatewayError as error:
            calls.append(
                EvaluationCall(
                    phase,
                    spec.provider,
                    spec.model,
                    error.code,
                    error.attempts,
                    error.elapsed_seconds,
                    error.usage,
                )
            )
            return None
        finally:
            data = ""
            del validate

    @staticmethod
    def _item(validator: ReportValidator, identifier: str, raw: str) -> ItemResult:
        result = validator.validate_item(raw)
        if result.item_id != identifier:
            del validator, raw, result
            invalid()
        return result

    async def warm_up(self, *, deadline: float) -> tuple[EvaluationCall, ...]:
        """Call during wind-down. Static rubric only; never cache student content here."""
        calls: list[EvaluationCall] = []
        remaining = self._remaining(deadline)
        if remaining:
            try:
                async with asyncio.timeout(remaining):
                    await self._call(
                        "warmup",
                        '{"mode":"WARMUP","return":{"ready":true}}',
                        _Warmup,
                        lambda raw: parse(_Warmup, raw),
                        calls,
                    )
            except TimeoutError:
                pass
        return tuple(calls)

    async def evaluate(
        self,
        context: ReportContext,
        *,
        deadline: float,
        application: tuple[NaturalItem, ...] = (),
        program_notes: str = "",
        delivery: DeliveryMetrics | None = None,
        cancelled: asyncio.Event | None = None,
    ) -> EvaluationResult:
        calls: list[EvaluationCall] = []
        kept: dict[str, ItemResult] = {}
        tasks: list[asyncio.Task[ReportOutcome] | asyncio.Task[bool]] = []
        validator: ReportValidator | None = None
        was_cancelled = False
        failed = False
        outcome: ReportOutcome | None = None
        try:
            self._remaining(deadline)
            if type(program_notes) is not str or len(program_notes.encode()) > 65536:
                invalid()
            self.prompts.check(context, application)
            if delivery is not None:
                if type(delivery) is not DeliveryMetrics:
                    invalid()
                delivery = DeliveryMetrics.model_validate_json(delivery.model_dump_json())
                for answer in delivery.answers:
                    if answer.item_id not in {
                        segment.item_id for segment in context.completed_segments()
                    }:
                        invalid()
                    segments = context.completed_segments(answer.item_id)
                    if any(segment.typed for segment in segments) and answer.input_mode == "spoken":
                        invalid()
            validator = ReportValidator(context)
            if cancelled is not None and cancelled.is_set():
                raise asyncio.CancelledError
            if not context.completed_segments():
                outcome = validator.fallback(())
            elif not self._remaining(deadline):
                outcome = validator.fallback(())
            else:
                active_validator = validator
                active_context = context
                identifiers = tuple(
                    item.id for item in context.items if context.completed_segments(item.id)
                )

                async def pipeline() -> ReportOutcome:
                    queue = iter(identifiers)

                    async def worker() -> None:
                        for identifier in queue:
                            if not self._remaining(deadline):
                                return

                            # Bind the ID per call (B023); no loop-variable closure can
                            # accidentally validate a neighbouring item's result.
                            validate = partial(self._item, active_validator, identifier)

                            result = await self._call(
                                "item",
                                self.prompts.item_data(active_context, identifier, application),
                                ItemResult,
                                validate,
                                calls,
                                deadline,
                            )
                            if result is not None:
                                kept[identifier] = result

                    async with asyncio.TaskGroup() as group:
                        for _ in range(min(self.concurrency, len(identifiers))):
                            group.create_task(worker())
                    items = tuple(kept[item_id] for item_id in identifiers if item_id in kept)
                    if len(items) != len(identifiers) or not self._remaining(deadline):
                        return active_validator.fallback(items)
                    result = await self._call(
                        "synthesis",
                        self.prompts.synthesis_data(
                            active_context,
                            items,
                            program_notes=program_notes,
                            delivery=delivery.model_dump(mode="json", by_alias=True)
                            if delivery is not None
                            else None,
                        ),
                        ReportJudgments,
                        partial(validate_synthesis_judgments, active_validator, items),
                        calls,
                        deadline,
                    )
                    return (
                        result
                        if result is not None and self._remaining(deadline)
                        else active_validator.fallback(items)
                    )

                async with asyncio.timeout(self._remaining(deadline)):
                    job = asyncio.create_task(pipeline())
                    tasks.append(job)
                    if cancelled is not None:
                        signal = asyncio.create_task(cancelled.wait())
                        tasks.append(signal)
                        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                        if cancelled.is_set():
                            raise asyncio.CancelledError
                    outcome = await job
        except TimeoutError:
            assert validator is not None
            # Keep asked order; completion order depends on worker scheduling.
            outcome = validator.fallback(
                tuple(kept[item.id] for item in context.items if item.id in kept)
            )
        except asyncio.CancelledError:
            was_cancelled = True
        except Exception:
            failed = True
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            tasks.clear()
            # Only the returned, validated result crosses this request's ownership boundary.
            camera = context.camera_support if not was_cancelled else ()
            del context, validator
            # Completed task frames and local closures must not retain private inputs.
            if "active_validator" in locals():
                del active_validator, active_context, pipeline
            if "job" in locals():
                del job
            application, program_notes = (), ""
            kept.clear()
        if was_cancelled:
            delivery = None
            outcome = None
            raise asyncio.CancelledError
        if failed:
            delivery = outcome = None
            invalid()
        assert outcome is not None
        return EvaluationResult(outcome, delivery, camera, tuple(calls))
