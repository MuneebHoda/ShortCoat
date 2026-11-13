"""One explicitly authorized development request; never invoked by the application."""

import argparse
import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncGenerator
from typing import TypedDict

import httpx2
from matchwise_core.instructions.models import Domains
from matchwise_core.llm import AnthropicProvider, GatewayError
from matchwise_core.report.context import AnswerSegment, AskedItem, ReportContext
from matchwise_core.report.evaluation import validate_synthesis_judgments
from matchwise_core.report.models import ReportJudgments, Synthesis
from matchwise_core.report.validation import ReportValidator

from .anthropic_errors import ERROR_BODY_LIMIT, RejectionCategory, classify_error_bytes

CONFIRMATION = "--i-confirm-one-synthesis-request"
DEADLINE = 10.0
MODEL = "claude-sonnet-5-5"


class Outcome(TypedDict):
    http_status: int
    category: str
    duration_s: float
    request_count: int
    validation_pass: bool


def fictional_fixture() -> tuple[ReportValidator, str, str]:
    """Validated item and report-level judgments; no instruction packs or files."""
    answer = "I clarified the plan. I asked for feedback. I reflected on the result."
    domains = Domains.model_validate(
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
    validator = ReportValidator(
        ReportContext(
            items=(AskedItem(id="q1", scored_as=("COMM",)),),
            segments=(AnswerSegment(id="a1", item_id="q1", role="user", text=answer),),
            domains=domains,
        )
    )
    quote = {"segmentId": "a1", "text": answer}
    item = json.dumps(
        {
            "itemId": "q1",
            "itemScore": 3.0,
            "domainEvidence": [{"domain": "COMM", "score": 3.0, "quotes": [quote]}],
            "answerSummary": answer,
            "whatWorked": [answer],
            "whatToChange": [],
            "strongerAnswerOutline": [],
            "sampleAnswer": None,
            "cvOpportunities": [],
            "flags": [],
        }
    )
    report = json.dumps(
        {
            "scoreSheet": {
                "domains": [{"id": "COMM", "score": 3.0, "quotes": [quote], "itemsAsked": ["q1"]}],
                "global": {"score": 3, "label": "Synthetic label 3"},
                "flags": [],
            },
            "feedback": {
                "summary": {"strongest": [], "weakest": [], "modelAnswer": None},
                "items": [json.loads(item)],
                "applicantQuestions": [],
                "delivery": [],
                "flagsCoaching": [],
                "practiceNext": [
                    "Use a specific example.",
                    "Explain your individual actions.",
                    "Reflect on the result.",
                ],
            },
        }
    )
    Synthesis.model_validate_json(report)
    validator.validate_synthesis(report, (validator.validate_item(item),))
    judgments = json.loads(report)
    del judgments["feedback"]["items"]
    return validator, item, json.dumps(judgments)


class _ErrorStream(httpx2.AsyncByteStream):
    """Tee a bounded 400 body; pass bytes unchanged through the provider's size cap."""

    def __init__(
        self, inner: httpx2.AsyncByteStream, observed: "OneRequestTransport", encoding: str
    ) -> None:
        self.inner = inner
        self.observed = observed
        self.buffer = bytearray()
        self.encoding = (
            encoding if encoding in ("", "identity", "gzip", "deflate") else "unsupported"
        )

    async def __aiter__(self) -> AsyncGenerator[bytes]:
        try:
            async for chunk in self.inner:
                if self.observed.rejection != "error_body_too_large":
                    if len(self.buffer) + len(chunk) > ERROR_BODY_LIMIT:
                        self.buffer.clear()
                        self.observed.rejection = "error_body_too_large"
                    else:
                        self.buffer.extend(chunk)
                yield chunk
            if self.observed.rejection != "error_body_too_large":
                self.observed.rejection = classify_error_bytes(self.buffer, self.encoding)
        finally:
            self.buffer.clear()

    async def aclose(self) -> None:
        self.buffer.clear()
        await self.inner.aclose()


class OneRequestTransport(httpx2.AsyncBaseTransport):
    """Keep status/count/fixed rejection only; prohibit a second transport attempt."""

    def __init__(self, inner: httpx2.AsyncBaseTransport) -> None:
        self.inner = inner
        self.count = 0
        self.status = 0
        self.rejection: RejectionCategory = "error_body_incomplete"

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if self.count:
            raise RuntimeError("request_limit")
        self.count += 1
        response = await self.inner.handle_async_request(request)
        self.status = response.status_code
        if self.status == 400 and isinstance(response.stream, httpx2.AsyncByteStream):
            return httpx2.Response(
                response.status_code,
                headers=response.headers,
                stream=_ErrorStream(
                    response.stream,
                    self,
                    response.headers.get("content-encoding", "").strip().lower(),
                ),
                extensions=response.extensions,
            )
        return response

    async def aclose(self) -> None:
        await self.inner.aclose()


async def run_acceptance(
    api_key: str, *, transport: httpx2.AsyncBaseTransport | None = None
) -> Outcome:
    observed = OneRequestTransport(
        transport if transport is not None else httpx2.AsyncHTTPTransport(trust_env=False)
    )
    provider: AnthropicProvider | None = None
    started = time.monotonic()
    category = "other_error"
    valid = False
    raw = ""
    item = ""
    report = ""
    try:
        validator, item, report = fictional_fixture()
        validated_item = validator.validate_item(item)
        provider = AnthropicProvider(api_key=api_key, transport=observed, max_timeout=DEADLINE)
        async with asyncio.timeout_at(started + DEADLINE):
            completion = await provider.complete(
                model=MODEL,
                system=(
                    "Synthetic schema acceptance only. Return only ReportJudgments, not full "
                    "Synthesis, using the supplied fictional report-level JSON without changing "
                    "values. Do not include feedback.items; Python inserts validated ItemResults "
                    "afterward. Add only schema-required default fields.",
                ),
                data=report,
                schema=ReportJudgments,
                timeout=DEADLINE,
                max_tokens=4096,
            )
            raw = completion.raw_json
            del completion
            outcome = validate_synthesis_judgments(validator, (validated_item,), raw)
            valid = outcome.status == "complete" and outcome.report is not None
            category = "success" if valid else "validation_failed"
    except TimeoutError:
        category = "timeout"
    except GatewayError as error:
        category = observed.rejection if observed.status == 400 else error.code
    except Exception:
        category = "validation_failed" if observed.status == 200 else "other_error"
    finally:
        duration = round(time.monotonic() - started, 3)
        raw = item = report = api_key = ""
        try:
            if provider is not None:
                await provider.aclose()
            else:
                await observed.aclose()
        except Exception:
            category, valid = "cleanup_failed", False
    return {
        "http_status": observed.status,
        "category": category,
        "duration_s": duration,
        "request_count": observed.count,
        "validation_pass": valid,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(CONFIRMATION, action="store_true", dest="confirmed")
    args = parser.parse_args(argv)
    # CLI fails closed; importing the module never reads credentials or sends requests.
    if (
        not args.confirmed
        or os.environ.get("APP_ENV") != "development"
        or os.environ.get("LLM_REPORT_PROVIDER") != "anthropic"
        or os.environ.get("LLM_REPORT_MODEL") != MODEL
        or not os.environ.get("ANTHROPIC_API_KEY", "").strip()
        or os.environ.get("ANTHROPIC_CUSTOM_HEADERS")
    ):
        print(
            json.dumps(
                {
                    "http_status": 0,
                    "category": "prerequisite_failed",
                    "duration_s": 0.0,
                    "request_count": 0,
                    "validation_pass": False,
                }
            )
        )
        return 2
    logging.disable(logging.CRITICAL)
    outcome = asyncio.run(run_acceptance(os.environ["ANTHROPIC_API_KEY"]))
    print(json.dumps(outcome))
    return 0 if outcome["validation_pass"] and outcome["request_count"] == 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
