"""Synthetic ranking and reference regressions for independently validated reports."""

import json
from dataclasses import replace
from typing import Any

import pytest
from matchwise_core.instructions.models import DomainId
from matchwise_core.report import ReportValidationError
from matchwise_core.report.context import AnswerSegment, AskedItem
from matchwise_core.report.models import ItemResult
from matchwise_core.report.validation import ReportValidator
from test_report_gateway import SOURCE, candidate, context, synthesis

DOMAINS: tuple[DomainId, ...] = ("COMM", "TEAM", "LEAD")
QUESTION = "What feedback should I seek?"
ADVICE = "Describe your role."


def interview(
    scores: tuple[float, ...] = (1.0, 3.0, 5.0),
) -> tuple[ReportValidator, tuple[ItemResult, ...], dict[str, Any]]:
    base = context()
    definitions = tuple(
        base.domains.domains[0].model_copy(update={"id": domain}) for domain in DOMAINS
    )
    ctx = replace(
        base,
        domains=base.domains.model_copy(update={"domains": definitions}),
        items=tuple(
            AskedItem(id=f"q{index}", scored_as=(domain,))
            for index, domain in enumerate(DOMAINS, 1)
        ),
        segments=tuple(
            AnswerSegment(id=f"a{index}", item_id=f"q{index}", role="user", text=SOURCE)
            for index in range(1, 4)
        ),
    )
    validator = ReportValidator(ctx)
    items = []
    rows = []
    for index, (domain, score) in enumerate(zip(DOMAINS, scores, strict=True), 1):
        raw = json.loads(candidate())
        raw["itemId"] = f"q{index}"
        raw["itemScore"] = score
        raw["domainEvidence"][0].update(domain=domain, score=score)
        quote = {"segmentId": f"a{index}", "text": SOURCE}
        raw["domainEvidence"][0]["quotes"] = [quote]
        items.append(validator.validate_item(raw))
        rows.append({"id": domain, "score": score, "quotes": [quote], "itemsAsked": [f"q{index}"]})
    data = json.loads(synthesis())
    data["scoreSheet"]["domains"] = rows
    data["feedback"]["items"] = [item.model_dump(mode="json", by_alias=True) for item in items]
    return validator, tuple(items), data


@pytest.mark.parametrize("kind", ["strongest", "weakest"])
def test_summary_cannot_select_the_wrong_assessed_extreme(kind: str) -> None:
    validator, items, data = interview()
    if kind == "strongest":
        entry = {
            "domain": "COMM",
            "quote": {"segmentId": "a1", "text": SOURCE},
            "why": SOURCE,
        }
    else:
        entry = {"domain": "LEAD", "fix": ADVICE}
    data["feedback"]["summary"][kind] = [entry]
    with pytest.raises(ReportValidationError):
        validator.validate_synthesis(data, items)


@pytest.mark.parametrize("kind", ["strongest", "weakest"])
@pytest.mark.parametrize("count", [1, 2])
def test_tied_supported_domains_do_not_require_fabricated_tie_breakers(
    kind: str, count: int
) -> None:
    validator, items, data = interview((5.0, 5.0, 1.0) if kind == "strongest" else (1.0, 1.0, 5.0))
    selected = []
    for index, domain in enumerate(DOMAINS[:count], 1):
        selected.append(
            {"domain": domain, "quote": {"segmentId": f"a{index}", "text": SOURCE}, "why": SOURCE}
            if kind == "strongest"
            else {"domain": domain, "fix": ADVICE}
        )
    data["feedback"]["summary"][kind] = selected
    outcome = validator.validate_synthesis(data, items)
    assert outcome.status == "complete" and outcome.report is not None
    assert len(getattr(outcome.report.feedback.summary, kind)) == count


@pytest.mark.parametrize("item_id,accepted", [("q1", True), ("q3", False)])
def test_grounded_model_answer_is_bound_to_the_lowest_scored_item(
    item_id: str,
    accepted: bool,
) -> None:
    validator, items, data = interview()
    data["feedback"]["summary"]["modelAnswer"] = {"itemId": item_id, "answer": SOURCE}
    if not accepted:
        with pytest.raises(ReportValidationError):
            validator.validate_synthesis(data, items)
    else:
        outcome = validator.validate_synthesis(data, items)
        assert (
            outcome.report is not None and outcome.report.feedback.summary.model_answer is not None
        )
        assert outcome.report.feedback.summary.model_answer.item_id == "q1"


@pytest.mark.parametrize("segment_id,accepted", [("a1", True), ("a2", False)])
def test_flag_evidence_cannot_be_borrowed_from_an_identical_unrelated_answer(
    segment_id: str,
    accepted: bool,
) -> None:
    validator, items, _ = interview()
    raw = items[0].model_dump(mode="json", by_alias=True)
    raw["flags"] = [
        {
            "type": "credibility",
            "quote": {"segmentId": segment_id, "text": SOURCE},
            "coaching": ADVICE,
        }
    ]
    if not accepted:
        with pytest.raises(ReportValidationError):
            validator.validate_item(raw)
    else:
        assert validator.validate_item(raw).flags[0].quote.segment_id == "a1"


def applicant_interview(
    *,
    applicant_question: bool,
) -> tuple[ReportValidator, tuple[ItemResult, ...], dict[str, Any]]:
    original, items, data = interview()
    ctx = replace(
        original.context,
        items=(
            *original.context.items,
            AskedItem(id="q4", scored_as=(), applicant_question=applicant_question),
        ),
        segments=(
            *original.context.segments,
            AnswerSegment(id="a4", item_id="q4", role="user", text=QUESTION),
        ),
    )
    validator = ReportValidator(ctx)
    raw = json.loads(candidate())
    raw.update(
        itemId="q4", itemScore=None, domainEvidence=[], answerSummary=QUESTION, whatWorked=[]
    )
    item = validator.validate_item(raw)
    data["feedback"]["items"].append(item.model_dump(mode="json", by_alias=True))
    data["feedback"]["applicantQuestions"] = [
        {
            "question": QUESTION,
            "strength": "fair",
            "why": QUESTION,
        }
    ]
    return validator, (*items, item), data


@pytest.mark.parametrize("applicant_question", [False, True])
def test_applicant_question_coaching_requires_the_host_owned_item_designation(
    applicant_question: bool,
) -> None:
    validator, items, data = applicant_interview(applicant_question=applicant_question)
    if not applicant_question:
        with pytest.raises(ReportValidationError):
            validator.validate_synthesis(data, items)
    else:
        outcome = validator.validate_synthesis(data, items)
        assert outcome.report is not None
        assert outcome.report.feedback.applicant_questions[0].question == QUESTION


@pytest.mark.parametrize("change", ["duplicate", "unrelated_answer"])
def test_applicant_question_references_cannot_duplicate_or_use_general_transcript_text(
    change: str,
) -> None:
    validator, items, data = applicant_interview(applicant_question=True)
    if change == "duplicate":
        data["feedback"]["applicantQuestions"] *= 2
    else:
        data["feedback"]["applicantQuestions"][0]["question"] = SOURCE
    with pytest.raises(ReportValidationError):
        validator.validate_synthesis(data, items)
