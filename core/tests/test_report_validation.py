"""Synthetic report provenance, assessment guards, sparse results and privacy."""

import json
import logging
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from matchwise_core.interview_contracts import EvaluatorInputs
from matchwise_core.report import REPORT_MAX_BYTES, ReportValidationError
from matchwise_core.report.context import (
    AnswerSegment,
    AskedItem,
    CameraSupport,
    DeliverySupport,
    ReportContext,
    SourceFact,
)
from matchwise_core.report.validation import ReportValidator
from test_report_gateway import SOURCE, candidate, context, synthesis


def item_data() -> dict[str, Any]:
    result: dict[str, Any] = json.loads(candidate())
    return result


def synthesis_data() -> dict[str, Any]:
    result: dict[str, Any] = json.loads(synthesis())
    result["feedback"]["practiceNext"] = [
        "Use a specific example.",
        "Explain your individual actions.",
        "Reflect on the result.",
    ]
    return result


def check(raw: object, ctx: ReportContext | None = None) -> None:
    with pytest.raises(ReportValidationError, match="^report: invalid_output$") as raised:
        ReportValidator(ctx or context()).validate_item(raw)
    assert raised.value.__cause__ is raised.value.__context__ is None


def report(ctx: ReportContext | None = None, data: dict[str, Any] | None = None) -> Any:
    validator = ReportValidator(ctx or context())
    return validator.validate_synthesis(
        data or synthesis_data(), (validator.validate_item(candidate()),)
    )


def test_complete_report_has_computed_math_and_abstract_advice_without_fabrication() -> None:
    outcome = report()
    assert outcome.status == "complete" and not outcome.partial
    assert outcome.report.score_sheet.weighted_average == 3
    assert outcome.report.feedback.practice_next[0] == "Use a specific example."
    assert outcome.items[0].item_id == "q1"
    with pytest.raises(FrozenInstanceError):
        outcome.partial = True


@pytest.mark.parametrize(
    "field",
    [
        "answerSummary",
        "sampleAnswer",
        "whatWorked",
        "whatToChange",
        "strongerAnswerOutline",
    ],
)
def test_fabricated_factual_claims_are_rejected_in_all_item_narratives(field: str) -> None:
    data = item_data()
    invented = "I independently performed a complex operation and won a national award."
    data[field] = [invented] if isinstance(data[field], list) else invented
    check(data)


@pytest.mark.parametrize("claim", ["Missing response.", "Missing reflection.", "Limited actions."])
def test_unverified_absence_judgments_are_not_generic_advice(claim: str) -> None:
    data = item_data()
    data["whatWorked"] = [claim]
    check(data)


@pytest.mark.parametrize("score", [True, False, "3", 0, 5.5, 3.25, float("nan"), float("inf")])
def test_invalid_item_and_domain_score_values_fail(score: object) -> None:
    data = item_data()
    data["itemScore"] = score
    check(data)
    data = item_data()
    data["domainEvidence"][0]["score"] = score
    check(data)


@pytest.mark.parametrize(
    "mutation",
    [
        {"itemId": "missing"},
        {"unknown": "SYNTHETIC_PRIVATE"},
        {"answerSummary": " "},
        {"domainEvidence": []},
        {"domainEvidence": [{"domain": "COMM", "score": 3.0, "quotes": []}]},
    ],
)
def test_invalid_or_inconsistent_item_structure(mutation: dict[str, Any]) -> None:
    data = item_data()
    data.update(mutation)
    check(data)


def test_quote_owner_is_required_even_when_identical_text_exists_in_both_answers() -> None:
    base = context()
    ctx = replace(
        base,
        items=(*base.items, AskedItem(id="q2", scored_as=("COMM",))),
        segments=(*base.segments, AnswerSegment(id="a2", item_id="q2", role="user", text=SOURCE)),
    )
    assert ReportValidator(ctx).validate_item(candidate()).item_id == "q1"
    data = item_data()
    data["domainEvidence"][0]["quotes"][0]["segmentId"] = "a2"
    check(data, ctx)


@pytest.mark.parametrize("role,completed", [("assistant", True), ("user", False)])
def test_non_answer_segments_cannot_supply_evidence(role: str, completed: bool) -> None:
    base = context()
    ctx = replace(
        base,
        segments=(
            *base.segments,
            AnswerSegment.model_validate(
                {
                    "id": "other",
                    "itemId": "q1",
                    "role": role,
                    "text": "A fabricated quote.",
                    "completed": completed,
                }
            ),
        ),
    )
    data = item_data()
    data["domainEvidence"][0]["quotes"] = [{"segmentId": "other", "text": "A fabricated quote."}]
    check(data, ctx)


def test_unsupported_unknown_duplicate_and_oversized_quotes() -> None:
    for quote in (
        {"segmentId": "unknown", "text": SOURCE},
        {"segmentId": "a1", "text": "Invented."},
        {"segmentId": "a1", "text": "word " * 31},
    ):
        data = item_data()
        data["domainEvidence"][0]["quotes"] = [quote]
        check(data)
    data = item_data()
    data["domainEvidence"][0]["quotes"] *= 2
    check(data)
    data = item_data()
    data["domainEvidence"] *= 2
    check(data)


@pytest.mark.parametrize(
    "source,quote",
    [
        ("I was unprepared.", "prepared"),
        ("I was preparedness.", "prepared"),
        ("I was un\u200bprepared.", "prepared"),
        ("I kept a concern_private.", "private"),
    ],
)
def test_quotes_cannot_invent_a_word_by_slicing_its_prefix_or_suffix(
    source: str, quote: str
) -> None:
    ctx = replace(
        context(), segments=(AnswerSegment(id="a1", item_id="q1", role="user", text=source),)
    )
    data = item_data()
    data["answerSummary"], data["whatWorked"] = source, []
    data["domainEvidence"][0]["quotes"][0]["text"] = quote
    check(data, ctx)


def test_whole_word_quote_excerpts_remain_supported() -> None:
    data = item_data()
    data["domainEvidence"][0]["quotes"][0]["text"] = "clarified the plan"
    assert ReportValidator(context()).validate_item(data).item_score == 3


def test_validator_constructor_releases_rejected_private_arguments() -> None:
    with pytest.raises(ReportValidationError) as raised:
        ReportValidator("SYNTHETIC_PRIVATE_INVALID_CONTEXT")  # type: ignore[arg-type]
    tb = raised.value.__traceback__
    while tb is not None:
        if (
            tb.tb_frame.f_code.co_name == "__init__"
            and "report/validation.py" in tb.tb_frame.f_code.co_filename
        ):
            assert "self" not in tb.tb_frame.f_locals
            assert "context" not in tb.tb_frame.f_locals
        tb = tb.tb_next


def test_unelicited_domains_and_unscored_items_cannot_receive_scores() -> None:
    data = item_data()
    data["domainEvidence"][0]["domain"] = "TEAM"
    check(data)
    check(item_data(), replace(context(), items=(AskedItem(id="q1", scored_as=()),)))


def test_not_assessed_zero_domains_and_nullable_unsupported_results() -> None:
    validator = ReportValidator(context())
    item = item_data()
    item["itemScore"] = None
    item["domainEvidence"][0].update(score="NOT_ASSESSED", quotes=[])
    parsed = validator.validate_item(item)
    data = synthesis_data()
    data["feedback"]["items"] = [item]
    data["scoreSheet"]["domains"][0].update(score="NOT_ASSESSED", quotes=[], itemsAsked=[])
    data["scoreSheet"]["global"] = None
    outcome = validator.validate_synthesis(data, (parsed,))
    assert outcome.report is not None
    assert outcome.report.score_sheet.weighted_average is None
    assert outcome.report.score_sheet.global_rating is None
    assert outcome.report.feedback.summary.model_answer is None
    assert outcome.report.feedback.summary.strongest == ()
    assert outcome.report.feedback.summary.weakest == ()


def test_partial_retains_only_completed_answers_and_host_controls_status() -> None:
    base = context()
    ctx = replace(
        base,
        partial=True,
        items=(*base.items, AskedItem(id="unfinished", scored_as=("COMM",))),
        segments=(
            *base.segments,
            AnswerSegment(
                id="a2",
                item_id="unfinished",
                role="user",
                text="Unfinished private text.",
                completed=False,
            ),
        ),
    )
    outcome = report(ctx)
    assert outcome.status == "partial" and outcome.partial
    assert tuple(item.item_id for item in outcome.items) == ("q1",)
    data = item_data()
    data["partial"] = False
    check(data, ctx)


@pytest.mark.parametrize(
    "state,completed,status",
    [
        (True, False, "insufficient_evidence"),
        (False, True, "unavailable"),
        (False, False, "unavailable"),
    ],
)
def test_no_or_lost_answers_never_produce_a_recoverable_report(
    state: bool, completed: bool, status: str
) -> None:
    validator = ReportValidator(context(state_available=state, completed=completed))
    outcome = validator.validate_synthesis("untrusted invalid output", ())
    assert outcome.status == status and outcome.report is None and not outcome.items
    assert validator.fallback(()).status == status
    check(candidate(), validator.context)


@pytest.mark.parametrize("source", ["cv", "personal_statement"])
def test_original_document_facts_support_opportunities_and_model_answers(source: str) -> None:
    fact = "I volunteered at a synthetic community center."
    documents = EvaluatorInputs(
        **{"cv_text" if source == "cv" else "personal_statement_text": fact}
    )
    ctx = replace(
        context(),
        documents=documents,
        facts=(
            SourceFact.model_validate(
                {
                    "source": source,
                    "ref": "fact_1",
                    "text": fact,
                }
            ),
        ),
    )
    data = item_data()
    data["cvOpportunities"] = [
        {"source": source, "ref": "fact_1", "howToUse": "Describe your role."}
    ]
    data["sampleAnswer"] = fact
    assert ReportValidator(ctx).validate_item(data).sample_answer == fact
    data["cvOpportunities"][0]["source"] = (
        "cv" if source == "personal_statement" else "personal_statement"
    )
    check(data, ctx)


def test_missing_cv_does_not_enable_opportunities_or_invent_facts() -> None:
    data = item_data()
    data["cvOpportunities"] = [{"source": "cv", "ref": "missing", "howToUse": SOURCE}]
    check(data)
    assert not ReportValidator(context()).validate_item(candidate()).cv_opportunities


def test_typed_content_keeps_communication_but_excludes_delivery_only_scoring() -> None:
    typed = context().segments[0].model_copy(update={"typed": True})
    ctx = replace(context(), segments=(typed,))
    assert ReportValidator(ctx).validate_item(candidate()).domain_evidence[0].score == 3
    check(candidate(), replace(ctx, items=(AskedItem(id="q1", scored_as=("COMM_DELIVERY",)),)))


def test_typed_delivery_item_remains_asked_but_not_assessed_in_score_sheet() -> None:
    base = context()
    ctx = replace(
        base,
        items=(AskedItem(id="q1", scored_as=("COMM_DELIVERY",)),),
        segments=(base.segments[0].model_copy(update={"typed": True}),),
    )
    validator = ReportValidator(ctx)
    item = item_data()
    item["itemScore"] = None
    item["domainEvidence"][0].update(score="NOT_ASSESSED", quotes=[])
    parsed = validator.validate_item(item)
    data = synthesis_data()
    data["feedback"]["items"] = [item]
    data["scoreSheet"]["global"] = None
    data["scoreSheet"]["domains"][0].update(score="NOT_ASSESSED", quotes=[])
    outcome = validator.validate_synthesis(data, (parsed,))
    assert outcome.report is not None
    row = outcome.report.score_sheet.domains[0]
    assert row.items_asked == ("q1",) and row.score == "NOT_ASSESSED"


def test_spoken_segment_cannot_launder_typed_delivery_evidence_for_same_item() -> None:
    base = context()
    ctx = replace(
        base,
        items=(AskedItem(id="q1", scored_as=("COMM_DELIVERY",)),),
        segments=(
            *base.segments,
            AnswerSegment(id="typed", item_id="q1", role="user", text=SOURCE, typed=True),
        ),
    )
    assert ReportValidator(ctx).validate_item(candidate()).item_score == 3
    item = item_data()
    item["domainEvidence"][0]["quotes"][0]["segmentId"] = "typed"
    check(item, ctx)


def test_behavioral_star_is_boolean_or_null_and_excluded_from_other_items() -> None:
    data = item_data()
    data["star"] = dict.fromkeys(
        ("situationTask", "action", "result", "reflection", "iStatements", "oneExample")
    )
    check(data)
    ctx = replace(context(), items=(AskedItem(id="q1", scored_as=("COMM",), behavioral=True),))
    result = ReportValidator(ctx).validate_item(data)
    assert result.star is not None and result.star.reflection is None
    data["star"]["action"] = "yes"
    check(data, ctx)
    check(candidate(), ctx)


@pytest.mark.parametrize(
    "text",
    [
        "Your accent lowers the score.",
        "Your áccent is strong.",
        "Your gender improves your rating.",
        "Your religion makes you a better applicant.",
        "Your age is a concern.",
        "You will match into residency.",
        "This is an official faculty evaluation.",
        "You are dishonest.",
        "You sound foreign.",
        "Your disability affected your score.",
    ],
)
def test_inappropriate_assessments_never_enter_coaching(text: str) -> None:
    data = item_data()
    data["whatToChange"] = [text]
    check(data)


def test_synthesis_cannot_invent_change_or_drop_prevalidated_item_results() -> None:
    validator = ReportValidator(context())
    item = validator.validate_item(candidate())
    for field, value in (("itemScore", 4), ("answerSummary", "Invented experience.")):
        data = synthesis_data()
        data["feedback"]["items"][0][field] = value
        with pytest.raises(ReportValidationError):
            validator.validate_synthesis(data, (item,))
    with pytest.raises(ReportValidationError):
        validator.validate_synthesis(synthesis_data(), ())
    with pytest.raises(ReportValidationError):
        validator.validate_synthesis(synthesis_data(), (item, item))


@pytest.mark.parametrize(
    "change", ["unknown_item", "wrong_owner", "duplicate_domain", "missing_domain", "invented_flag"]
)
def test_synthesis_references_are_bound_to_validated_domain_evidence(change: str) -> None:
    data = synthesis_data()
    row = data["scoreSheet"]["domains"][0]
    if change == "unknown_item":
        row["itemsAsked"] = ["unknown"]
    elif change == "wrong_owner":
        row["quotes"][0]["segmentId"] = "other"
    elif change == "duplicate_domain":
        data["scoreSheet"]["domains"] *= 2
    elif change == "missing_domain":
        data["scoreSheet"]["domains"] = []
    else:
        data["feedback"]["flagsCoaching"] = ["A fabricated warning."]
    with pytest.raises(ReportValidationError):
        report(data=data)


def test_sparse_summary_allows_one_supported_domain_and_null_model_answer() -> None:
    data = synthesis_data()
    quote = data["scoreSheet"]["domains"][0]["quotes"][0]
    data["feedback"]["summary"].update(
        strongest=[{"domain": "COMM", "quote": quote, "why": SOURCE}],
        weakest=[{"domain": "COMM", "fix": "Use a specific example."}],
    )
    outcome = report(data=data)
    assert len(outcome.report.feedback.summary.strongest) == 1
    assert len(outcome.report.feedback.summary.weakest) == 1
    data["feedback"]["summary"]["strongest"] *= 2
    with pytest.raises(ReportValidationError):
        report(data=data)


def test_unsupported_summary_domains_model_answers_and_factual_tips_fail() -> None:
    data = synthesis_data()
    data["feedback"]["summary"]["weakest"] = [{"domain": "TEAM", "fix": "Use a specific example."}]
    with pytest.raises(ReportValidationError):
        report(data=data)
    data = synthesis_data()
    data["feedback"]["summary"]["modelAnswer"] = {
        "itemId": "q1",
        "answer": "I won a synthetic marathon.",
    }
    with pytest.raises(ReportValidationError):
        report(data=data)
    data = synthesis_data()
    data["feedback"]["practiceNext"][0] = "I completed an invented fellowship."
    with pytest.raises(ReportValidationError):
        report(data=data)


def test_measured_comments_require_explicit_support_and_no_typed_delivery() -> None:
    base = context()
    delivery = DeliverySupport(metric="pace", segment_ids=("a1",), text="120 words per minute.")
    camera = CameraSupport(metric="framing", segment_ids=("a1",), text="The frame remained stable.")
    ctx = replace(base, delivery_support=(delivery,), camera_support=(camera,))
    data = synthesis_data()
    data["feedback"]["delivery"] = [
        {"metric": "pace", "observation": delivery.text, "tip": "Pause before your answer."}
    ]
    data["feedback"]["cameraPresence"] = [
        {"metric": "framing", "observation": camera.text, "tip": "Focus on your answer."}
    ]
    assert report(ctx, data).status == "complete"
    with pytest.raises(ReportValidationError):
        report(data=data)
    data["feedback"]["delivery"][0]["observation"] = "300 words per minute."
    with pytest.raises(ReportValidationError):
        report(ctx, data)
    with pytest.raises(ReportValidationError):
        replace(ctx, segments=(base.segments[0].model_copy(update={"typed": True}),))


def test_duplicate_json_keys_oversize_and_deep_output_are_safe_failures() -> None:
    check('{"itemId":"q1","itemId":"q1"}')
    check(" " * (REPORT_MAX_BYTES + 1))
    check("[" * 20 + "0" + "]" * 20)


def test_fallback_preserves_only_valid_items_and_never_claims_completed_assessment() -> None:
    validator = ReportValidator(context())
    item = validator.validate_item(candidate())
    bad = item.model_copy(update={"answer_summary": "An invented private experience."})
    outcome = validator.fallback((item, bad))
    assert outcome.status == "validation_failed" and outcome.report is None and outcome.partial
    assert outcome.items == (item,)
    assert validator.fallback(()).items == ()


@pytest.mark.parametrize(
    "invalid_items", [("SYNTHETIC_PRIVATE_FALLBACK",) * 65, ["SYNTHETIC_PRIVATE_FALLBACK"]]
)
def test_fallback_rejected_arguments_do_not_remain_in_exception_owned_frames(
    invalid_items: Any,
) -> None:
    with pytest.raises(ReportValidationError) as raised:
        ReportValidator(context()).fallback(invalid_items)
    tb = raised.value.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_name == "fallback":
            assert "self" not in tb.tb_frame.f_locals
            assert tb.tb_frame.f_locals["items"] == ()
        tb = tb.tb_next


def test_content_is_not_logged_persisted_or_retained_in_public_error_frames(
    caplog: pytest.LogCaptureFixture,
) -> None:
    private = "SYNTHETIC_PRIVATE_REPORT_SENTINEL"
    validator = ReportValidator(context())
    with (
        patch.object(Path, "open", side_effect=AssertionError("disk I/O")),
        patch.object(Path, "write_text", side_effect=AssertionError("disk I/O")),
        caplog.at_level(logging.DEBUG),
    ):
        assert validator.validate_item(candidate()).item_id == "q1"
        with pytest.raises(ReportValidationError) as raised:
            validator.validate_item(private)
        failed_synthesis = synthesis_data()
        failed_synthesis["feedback"]["summary"]["modelAnswer"] = {"itemId": "q1", "answer": private}
        with pytest.raises(ReportValidationError) as synthesis_error:
            validator.validate_synthesis(failed_synthesis, (validator.validate_item(candidate()),))
        fallback = validator.fallback(())
    for error in (raised.value, synthesis_error.value):
        assert private not in repr(error) + str(error)
        assert error.__cause__ is error.__context__ is None
        tb = error.__traceback__
        while tb is not None:
            if tb.tb_frame.f_code.co_name in {"validate_item", "validate_synthesis"}:
                assert "self" not in tb.tb_frame.f_locals
                assert tb.tb_frame.f_locals.get("raw") is None
            tb = tb.tb_next
    assert private not in caplog.text + repr(validator) + repr(fallback)
