"""The live report step (#115): evaluate, validate and deliver every interview's report.

At each ending the bound runtime hands a `PostInterviewLease` to this consumer. It
runs the existing ITEM and SYNTHESIS evaluation (#35) and validation (#12) with
the owner-approved bounds (concurrency 6, an absolute deadline 120 s after the
ending, per-call limits in `matchwise_core.llm.contracts`), then delivers the
envelope with the acknowledged `mw.report` protocol (#39) and its 180 s handover
ceiling.

Signals are content-free: `report_unavailable` when nothing could be produced
(evaluator or provider failure; refunded, decision D6) and `report_undelivered`
when a produced report was not acknowledged (the interview stays counted). Camera
numbers are never passed to the evaluator: the SYNTHESIS request also produces the
scores, so keeping them out is the only code-level guarantee that they cannot
affect domain scores, the weighted average or the global rating (owner condition,
2026-11-12). The browser shows its own camera totals (#42).

Evaluator inputs, the transcript and the report are dropped when the step ends,
fails or is cancelled. Only fixed codes and numbers leave this module.
"""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import TokenUsage
from matchwise_core.llm import AnthropicProvider, Gateway, ModelConfig, ModelSpec
from matchwise_core.llm import TokenUsage as CallUsage
from matchwise_core.llm.contracts import REPORT_CALL_MAX_SECONDS
from matchwise_core.metrics.delivery import DeliveryMetrics
from matchwise_core.report.delivery import EnvelopeStatus, ReportAckResult
from matchwise_core.report.evaluation import ReportEvaluator
from matchwise_core.report.prompts import EvaluatorPrompts
from matchwise_core.report.validation import ReportOutcome

from .config import AgentSettings
from .lifecycle import PostInterviewLease
from .prompts import ConversationTurn
from .report_delivery import ReportChannel, ReportDelivery, build_envelope
from .report_evaluation import context_from_snapshot

REPORT_CONCURRENCY = 6
REPORT_DEADLINE_SECONDS = 120.0
# The runtime waits for the whole step: generation, the 180 s handover ceiling and
# a margin for the final sends. Nothing waits longer than this after an ending.
REPORT_STEP_CEILING_SECONDS = REPORT_DEADLINE_SECONDS + 180.0 + 30.0

SignalCode = Literal["report_unavailable", "report_undelivered"]


class ReportTransport(ReportChannel, Protocol):
    def bind_report_ack(self, handler: Callable[[str, str], ReportAckResult]) -> None: ...


@dataclass(slots=True)
class ReportResult:
    """Numbers and fixed codes only; safe to post and print."""

    status: EnvelopeStatus | None = None
    delivered: bool = False
    generation_seconds: float | None = None
    report_tokens: TokenUsage | None = None

    def numeric_line(self) -> str:
        return json.dumps(
            {
                "event": "report",
                "reportStatus": self.status,
                "reportDelivered": self.delivered,
                "reportGenerationSeconds": self.generation_seconds,
            },
            sort_keys=True,
            allow_nan=False,
        )


def build_report_evaluator(
    settings: AgentSettings, instructions: InstructionSets
) -> ReportEvaluator:
    """The production evaluator: Anthropic, the configured report model, 60 s ceiling.

    Built only at an ending, so no provider client exists during the interview.
    """
    if settings.llm_report_provider != "anthropic" or settings.anthropic_api_key is None:
        raise RuntimeError("report_step: configuration")
    provider = AnthropicProvider(
        api_key=settings.anthropic_api_key.get_secret_value(),
        max_timeout=REPORT_CALL_MAX_SECONDS,
    )
    gateway = Gateway(
        providers={"anthropic": provider},
        models=ModelConfig(
            setup=ModelSpec(settings.llm_live_provider, settings.llm_live_model),
            report=ModelSpec("anthropic", settings.llm_report_model),
        ),
    )
    prompts = EvaluatorPrompts(instructions.core, instructions.specialties["internal-medicine"])
    return ReportEvaluator(gateway, prompts, concurrency=REPORT_CONCURRENCY)


def _total(usages: list[CallUsage]) -> TokenUsage | None:
    """Sum the evaluator calls' numeric usage into the wire form (unknown counts as 0)."""
    if not usages:
        return None
    total = CallUsage()
    for usage in usages:
        total = total.plus(usage)
    return TokenUsage(
        input_tokens=total.input_tokens or 0,
        output_tokens=total.output_tokens or 0,
        cache_read_tokens=total.cache_read_input_tokens or 0,
        cache_write_tokens=total.cache_creation_input_tokens or 0,
    )


class LiveReportStep:
    """One interview's report owner. Inject `consume` as the runtime's report consumer."""

    def __init__(
        self,
        evaluator: Callable[[], ReportEvaluator],
        *,
        interview_id: UUID,
        signal: Callable[[SignalCode], Awaitable[None]],
        clock: Callable[[], float] = time.monotonic,
        delivery: Callable[[ReportChannel], ReportDelivery] | None = None,
        timing: Callable[[Mapping[int, tuple[str, bool]]], DeliveryMetrics | None] | None = None,
    ) -> None:
        # #120: numbers-only delivery timing, computed for the report's own answers.
        self._timing = timing
        self._evaluator = evaluator
        self._interview_id = interview_id
        self._signal = signal
        self._clock = clock
        self._make_delivery = delivery or (
            lambda channel: ReportDelivery(channel, interview_id=interview_id)
        )
        self._delivery: ReportDelivery | None = None
        self._finished = asyncio.Event()
        self._started = False
        self.result = ReportResult()

    def attach(self, transport: ReportTransport) -> None:
        """Bind delivery and the `mw.reportAck` RPC once the room transport exists."""
        if self._delivery is not None:
            raise RuntimeError("report_step: attached")
        self._delivery = self._make_delivery(transport)
        transport.bind_report_ack(self._delivery.acknowledge)

    @property
    def started(self) -> bool:
        return self._started

    @property
    def attached(self) -> bool:
        return self._delivery is not None

    async def wait(self) -> None:
        await self._finished.wait()

    async def _send_signal(self, code: SignalCode) -> None:
        try:
            async with asyncio.timeout(31):
                await self._signal(code)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass  # Best effort; the reaper and later posts remain authoritative.

    async def consume(self, lease: PostInterviewLease) -> None:
        self._started = True
        started = self._clock()
        snapshot = lease.snapshot
        context = evaluation = outcome = envelope = None
        metrics: DeliveryMetrics | None = None
        evaluator: ReportEvaluator | None = None
        history: tuple[ConversationTurn, ...] = ()
        evaluation_delivery: DeliveryMetrics | None = None
        try:
            if snapshot is None or lease.poll() or self._delivery is None:
                return
            if snapshot.state.error_code == "client_disconnected":
                # The student has been gone for two minutes; no report can be handed
                # over (Technical Specification 4.9). The ending is already refunded.
                return
            history = snapshot.history
            try:
                evaluator = self._evaluator()
                context = context_from_snapshot(snapshot, evaluator.prompts)
                if self._timing is not None:
                    eligible: dict[int, tuple[str, bool]] = {}
                    for segment in context.completed_segments():
                        eligible[int(segment.id.removeprefix("turn_"))] = (
                            segment.item_id,
                            segment.typed,
                        )
                    try:
                        metrics = self._timing(eligible)
                    except Exception:
                        metrics = None  # Delivery numbers are optional for a report.
                application = snapshot.application_items
                notes = snapshot.context.program_notes
                snapshot = None
                evaluation = await evaluator.evaluate(
                    context,
                    deadline=started + REPORT_DEADLINE_SECONDS,
                    application=application,
                    program_notes=notes,
                    delivery=metrics,
                )
                application, notes = (), ""
                outcome = evaluation.outcome
                evaluation_delivery = evaluation.delivery
                self.result.report_tokens = _total([call.usage for call in evaluation.calls])
            except asyncio.CancelledError:
                raise
            except Exception:
                outcome = ReportOutcome("unavailable")
            finally:
                context = evaluation = None
                snapshot = None
            if outcome.status == "validation_failed" and not outcome.items:
                # Every evaluator call failed: nothing was produced (decision D6).
                outcome = ReportOutcome("unavailable")
            produced = outcome.status != "unavailable"
            try:
                envelope = build_envelope(
                    self._interview_id,
                    outcome,
                    history=history if produced else (),
                    delivery=evaluation_delivery if produced else None,
                )
            except Exception:
                # An envelope that cannot be built (for example over the size bound)
                # is treated as nothing produced; the unavailable form always builds.
                produced = False
                envelope = build_envelope(
                    self._interview_id, ReportOutcome("unavailable"), history=()
                )
            history = ()
            outcome = None
            self.result.status = envelope.status
            self.result.generation_seconds = round(max(0.0, self._clock() - started), 1)
            if not produced:
                # Refund first, so a long or failed handover cannot delay it.
                await self._send_signal("report_unavailable")
            delivered = await self._delivery.deliver(envelope, lease) == "delivered"
            envelope = None
            self.result.delivered = delivered
            if produced and not delivered:
                await self._send_signal("report_undelivered")
        finally:
            snapshot = context = evaluation = outcome = envelope = None
            metrics = evaluation_delivery = None
            history = ()
            lease.dispose()
            if evaluator is not None:
                try:
                    async with asyncio.timeout(10):
                        await evaluator.gateway.aclose()
                except (Exception, asyncio.CancelledError):
                    pass  # The owned HTTP client is closed best effort; no detail kept.
            evaluator = None
            self._finished.set()
