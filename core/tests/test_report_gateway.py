"""Real gateway/validator integration using only synthetic in-memory providers."""

import asyncio
import json
import logging
import time
from collections.abc import Sequence

import pytest
from matchwise_core.instructions.models import Domains
from matchwise_core.llm import (
    Completion,
    Gateway,
    GatewayError,
    GatewayResult,
    MockProvider,
    ModelConfig,
    ModelSpec,
    TokenUsage,
)
from matchwise_core.report.context import AnswerSegment, AskedItem, ReportContext
from matchwise_core.report.models import ItemResult, Synthesis
from matchwise_core.report.validation import ReportValidator
from pydantic import BaseModel

PRACTICE = ("I clarified the plan.", "I asked for feedback.", "I reflected on the result.")
SOURCE = " ".join(PRACTICE)
PRIVATE = "SYNTHETIC_PRIVATE_REPORT_GATEWAY"
MODELS = ModelConfig(ModelSpec("test", "setup-test"), ModelSpec("test", "report-test"))


def context(*, completed: bool = True, state_available: bool = True) -> ReportContext:
    config = Domains.model_validate(
        {
            "version": "synthetic-1",
            "scale": {"min": 1, "max": 5, "step": 0.5, "best": 5},
            "weights_note": "Synthetic test weights.",
            "domains": [
                {
                    "id": "COMM",
                    "name": "Synthetic communication",
                    "weight": 1.0,
                    "judging": "Synthetic test criterion.",
                    "anchors": {str(n): "Synthetic test anchor." for n in (1, 3, 5)},
                }
            ],
            "global": {
                "id": "GLOBAL",
                "question": "Synthetic global question.",
                "labels": {str(n): f"Synthetic label {n}" for n in range(1, 6)},
                "consistency_rule": "Synthetic consistency rule.",
                "reported_separately": True,
            },
            "display_flags_default": {
                "show_domain_scores": True,
                "show_weighted_average": True,
                "show_global_rating": True,
            },
        }
    )
    return ReportContext(
        items=(AskedItem(id="q1", scored_as=("COMM",)),),
        segments=(
            AnswerSegment(id="a1", item_id="q1", role="user", text=SOURCE, completed=completed),
        ),
        domains=config,
        state_available=state_available,
    )


def candidate() -> str:
    return json.dumps(
        {
            "itemId": "q1",
            "itemScore": 3.0,
            "domainEvidence": [
                {
                    "domain": "COMM",
                    "score": 3.0,
                    "quotes": [{"segmentId": "a1", "text": SOURCE}],
                }
            ],
            "answerSummary": SOURCE,
            "whatWorked": [SOURCE],
            "whatToChange": [],
            "strongerAnswerOutline": [],
            "sampleAnswer": None,
            "cvOpportunities": [],
            "flags": [],
        }
    )


def synthesis() -> str:
    return json.dumps(
        {
            "scoreSheet": {
                "domains": [
                    {
                        "id": "COMM",
                        "score": 3.0,
                        "quotes": [{"segmentId": "a1", "text": SOURCE}],
                        "itemsAsked": ["q1"],
                    }
                ],
                "global": {"score": 3, "label": "Synthetic label 3"},
                "flags": [],
            },
            "feedback": {
                "summary": {"strongest": [], "weakest": [], "modelAnswer": None},
                "items": [json.loads(candidate())],
                "applicantQuestions": [],
                "delivery": [],
                "flagsCoaching": [],
                "practiceNext": list(PRACTICE),
            },
        }
    )


class RecordingProvider(MockProvider):
    def __init__(self, responses: Sequence[Completion | GatewayError]) -> None:
        super().__init__(responses)
        self.models: list[str] = []
        self.timeouts: list[float] = []

    async def complete(
        self,
        *,
        model: str,
        system: tuple[str, ...],
        data: str,
        schema: type[BaseModel],
        timeout: float,
        max_tokens: int = 4096,
    ) -> Completion:
        self.models.append(model)
        self.timeouts.append(timeout)
        return await super().complete(
            model=model,
            system=system,
            data=data,
            schema=schema,
            timeout=timeout,
            max_tokens=max_tokens,
        )


async def generate(gateway: Gateway, validator: ReportValidator) -> GatewayResult[ItemResult]:
    return await gateway.generate(
        purpose="report",
        system=("Synthetic trusted report instructions.",),
        data=PRIVATE,
        schema=ItemResult,
        validate=validator.validate_item,
    )


@pytest.mark.parametrize("repair", [False, True])
def test_report_item_validation_uses_existing_bounded_gateway(repair: bool) -> None:
    async def run() -> None:
        responses = [Completion(candidate(), TokenUsage(4, 5))]
        if repair:
            responses.insert(0, Completion('{"itemId":"q1"}', TokenUsage(2, 3)))
        provider = RecordingProvider(responses)
        gateway = Gateway(providers={"test": provider}, models=MODELS)
        try:
            result = await generate(gateway, ReportValidator(context()))
            assert result.content.item_id == "q1"
            assert result.content.domain_evidence[0].quotes[0].segment_id == "a1"
            assert result.content.sample_answer is None and not result.content.cv_opportunities
            assert result.attempts == provider.calls == 1 + int(repair)
            assert provider.models == ["report-test"] * provider.calls
            assert all(0 < timeout <= 10 for timeout in provider.timeouts)
            if repair:
                assert provider.timeouts[1] <= provider.timeouts[0]
            assert result.usage == (TokenUsage(6, 8) if repair else TokenUsage(4, 5))
            assert PRIVATE not in repr(result) + repr(result.content)
        finally:
            await gateway.aclose()
        assert provider.closed

    asyncio.run(run())


def test_two_invalid_outputs_only_allow_an_explicit_validated_fallback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        validator = ReportValidator(context())
        item = validator.validate_item(candidate())
        provider = RecordingProvider(
            [Completion(PRIVATE), Completion(PRIVATE), Completion(candidate())]
        )
        gateway = Gateway(providers={"test": provider}, models=MODELS)
        try:
            with pytest.raises(GatewayError) as caught:
                await generate(gateway, validator)
            error = caught.value
            assert error.code == "invalid_output" and error.attempts == provider.calls == 2
            assert error.__cause__ is None and error.__context__ is None
            assert PRIVATE not in str(error) + repr(error)
            fallback = validator.fallback((item,))
            assert fallback.status == "validation_failed"
            assert fallback.report is None and fallback.items == (item,)
            assert PRIVATE not in repr(fallback)
        finally:
            await gateway.aclose()

    with caplog.at_level(logging.DEBUG):
        asyncio.run(run())
    assert PRIVATE not in caplog.text


@pytest.mark.parametrize("repair", [False, True])
def test_synthesis_validation_reuses_the_same_gateway_without_generation_or_transport(
    repair: bool,
) -> None:
    async def run() -> None:
        validator = ReportValidator(context())
        items = (validator.validate_item(candidate()),)
        responses = [Completion(synthesis())]
        if repair:
            responses.insert(0, Completion("not JSON"))
        provider = RecordingProvider(responses)
        gateway = Gateway(providers={"test": provider}, models=MODELS)
        try:
            result = await gateway.generate(
                purpose="report",
                system=("Synthetic trusted synthesis instructions.",),
                data=PRIVATE,
                schema=Synthesis,
                validate=lambda raw: validator.validate_synthesis(raw, items),
            )
            assert result.attempts == provider.calls == 1 + int(repair)
            assert result.content.status == "complete"
            assert result.content.report is not None
            assert result.content.report.score_sheet.weighted_average == 3.0
            assert not result.content.report.feedback.items[0].cv_opportunities
            assert PRIVATE not in repr(result) + repr(result.content)
        finally:
            await gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("completed", "available", "status"),
    [
        (False, True, "insufficient_evidence"),
        (True, False, "unavailable"),
    ],
)
def test_failure_outcomes_do_not_fabricate_completed_assessments(
    completed: bool,
    available: bool,
    status: str,
) -> None:
    validator = ReportValidator(context(completed=completed, state_available=available))
    outcome = validator.fallback(())
    assert outcome.status == status and outcome.report is None and not outcome.items


class WaitingProvider(MockProvider):
    def __init__(self, *, repair: bool) -> None:
        super().__init__([])
        self.repair = repair
        self.entered = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.timeouts: list[float] = []

    async def complete(
        self,
        *,
        model: str,
        system: tuple[str, ...],
        data: str,
        schema: type[BaseModel],
        timeout: float,
        max_tokens: int = 4096,
    ) -> Completion:
        self.calls += 1
        self.timeouts.append(timeout)
        if self.repair and self.calls == 1:
            return Completion("not JSON")
        self.entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            self.cancelled.set()
        raise AssertionError("Synthetic wait must be cancelled.")


@pytest.mark.parametrize("repair", [False, True])
def test_cancellation_during_report_initial_or_repair_call_propagates(repair: bool) -> None:
    async def run() -> None:
        provider = WaitingProvider(repair=repair)
        gateway = Gateway(providers={"test": provider}, models=MODELS)
        task = asyncio.create_task(generate(gateway, ReportValidator(context())))
        try:
            await asyncio.wait_for(provider.entered.wait(), timeout=1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert provider.calls == 1 + int(repair)
            assert provider.cancelled.is_set()
        finally:
            await gateway.aclose()

    asyncio.run(run())


def test_report_schema_repair_shares_the_existing_absolute_deadline() -> None:
    async def run() -> None:
        provider = WaitingProvider(repair=True)
        gateway = Gateway(providers={"test": provider}, models=MODELS, deadline_seconds=0.04)
        started = time.monotonic()
        try:
            with pytest.raises(GatewayError) as caught:
                await generate(gateway, ReportValidator(context()))
            assert caught.value.code == "timeout" and caught.value.attempts == provider.calls == 2
            assert provider.cancelled.is_set()
            assert 0 < provider.timeouts[1] <= provider.timeouts[0] <= 0.04
            assert time.monotonic() - started < 1
        finally:
            await gateway.aclose()

    asyncio.run(run())
