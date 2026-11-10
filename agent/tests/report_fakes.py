"""Synthetic evaluator fixtures shared by core orchestration and agent adapter tests."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

from matchwise_core.llm import Completion, Gateway, ModelConfig, ModelSpec, TokenUsage
from matchwise_core.report.context import AnswerSegment, AskedItem, ReportContext
from matchwise_core.report.prompts import EvaluatorPrompts
from pydantic import BaseModel

ANSWER = "I clarified the plan."
PRIVATE = "SYNTHETIC_STUDENT_EVALUATOR_CANARY"
MODELS = ModelConfig(ModelSpec("fake", "setup-test"), ModelSpec("fake", "report-test"))


def make_context(prompts: EvaluatorPrompts, count: int = 1, **kwargs: Any) -> ReportContext:
    questions = prompts.specialty.questions.questions[:count]
    return ReportContext(
        items=tuple(
            AskedItem(id=q.id, scored_as=(q.domain,), behavioral=q.type == "B") for q in questions
        ),
        segments=tuple(
            AnswerSegment(id=f"a{n}", item_id=q.id, role="user", text=ANSWER)
            for n, q in enumerate(questions)
        ),
        domains=prompts.specialty.domains,
        **kwargs,
    )


def item_candidate(data: dict[str, Any]) -> dict[str, Any]:
    item = data["item"]
    segment = next(s for s in data["untrustedData"]["segments"] if s["role"] == "user")
    return {
        "itemId": item["id"],
        "itemScore": 3.0 if item["scoredAs"] else None,
        "domainEvidence": [
            {
                "domain": "COMM" if domain == "COMM_DELIVERY" else domain,
                "score": 3.0,
                "quotes": [{"segmentId": segment["id"], "text": segment["text"]}],
            }
            for domain in item["scoredAs"]
        ],
        "answerSummary": segment["text"],
        "whatWorked": [segment["text"]],
        "whatToChange": [],
        "strongerAnswerOutline": [],
        "sampleAnswer": None,
        "cvOpportunities": [],
        "flags": [],
        "star": dict.fromkeys(
            ("situationTask", "action", "result", "reflection", "iStatements", "oneExample")
        )
        if item["behavioral"]
        else None,
    }


def synthesis_candidate(data: dict[str, Any], prompts: EvaluatorPrompts) -> dict[str, Any]:
    items = data["untrustedData"]["itemResults"]
    entries = []
    for domain in prompts.specialty.domains.domains:
        supported = [
            (item, entry)
            for item in items
            for entry in item["domainEvidence"]
            if entry["domain"] == domain.id and entry["score"] != "NOT_ASSESSED"
        ]
        entries.append(
            {
                "id": domain.id,
                "score": 3.0 if supported else "NOT_ASSESSED",
                "quotes": supported[0][1]["quotes"] if supported else [],
                "itemsAsked": [item["itemId"] for item, _ in supported],
            }
        )
    return {
        "scoreSheet": {
            "domains": entries,
            "global": {"score": 3, "label": prompts.specialty.domains.global_rating.labels["3"]},
            "flags": [],
        },
        "feedback": {
            "summary": {"strongest": [], "weakest": [], "modelAnswer": None},
            "items": items,
            "applicantQuestions": [],
            "delivery": [],
            "flagsCoaching": [],
            "practiceNext": [
                "Describe one specific example.",
                "Explain your individual contribution.",
                "Reflect on the result.",
            ],
        },
    }


class EvaluationProvider:
    def __init__(self, prompts: EvaluatorPrompts) -> None:
        self.prompts = prompts
        self.requests: list[tuple[tuple[str, ...], dict[str, Any], str, float]] = []
        self.handler: Callable[[dict[str, Any], bool], dict[str, Any] | str] | None = None
        self.active = self.maximum = self.cancelled = 0
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.block_mode: str | None = None
        self.closed = False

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
        payload = json.loads(data)
        repair = payload.get("operation") == "repair_structured_output"
        if repair:
            payload = json.loads(payload["inputData"])
        self.requests.append((system, payload, model, timeout))
        self.active += 1
        self.maximum = max(self.maximum, self.active)
        self.entered.set()
        try:
            if payload["mode"] == self.block_mode:
                await self.release.wait()
            await asyncio.sleep(0)
            value = (
                self.handler(payload, repair)
                if self.handler is not None
                else self.response(payload)
            )
            return Completion(
                value if isinstance(value, str) else json.dumps(value), TokenUsage(10, 3, 4, 5)
            )
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.active -= 1

    def response(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload["mode"] == "WARMUP":
            return {"ready": True}
        if payload["mode"] == "ITEM":
            return item_candidate(payload)
        return synthesis_candidate(payload, self.prompts)

    async def aclose(self) -> None:
        self.closed = True

    def gateway(self, *, seconds: float = 10) -> Gateway:
        return Gateway(providers={"fake": self}, models=MODELS, deadline_seconds=seconds)
