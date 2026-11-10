"""Private report context built only from synthetic existing contract instances."""

import logging
import os
import sqlite3
import tempfile
from dataclasses import FrozenInstanceError
from typing import Any
from unittest.mock import patch

import pytest
from matchwise_core.instructions.models import Domains
from matchwise_core.interview_contracts import EvaluatorInputs
from matchwise_core.report.base import ReportValidationError
from matchwise_core.report.context import (
    AnswerSegment,
    AskedItem,
    CameraSupport,
    DeliverySupport,
    ReportContext,
    SourceFact,
)
from matchwise_core.report.grounding import ExtractiveIndex, extractive_supported
from pydantic import ValidationError

CANARY = "SYNTHETIC_PRIVATE_REPORT_CONTEXT"


def domains() -> Domains:
    return Domains.model_validate(
        {
            "version": "synthetic",
            "scale": {"min": 1, "max": 5, "step": 0.5, "best": 5},
            "weights_note": "Synthetic test weights only.",
            "domains": [
                {
                    "id": identifier,
                    "name": f"Synthetic {identifier}",
                    "weight": 1.0,
                    "judging": "Synthetic test only.",
                    "anchors": {key: "Synthetic anchor." for key in ("1", "3", "5")},
                }
                for identifier in ("COMM", "TEAM", "APP")
            ],
            "global": {
                "id": "GLOBAL",
                "question": "Synthetic global rating.",
                "labels": {str(i): f"Synthetic category {i}" for i in range(1, 6)},
                "consistency_rule": "Synthetic consistency note.",
                "reported_separately": True,
            },
            "display_flags_default": {
                "show_domain_scores": True,
                "show_weighted_average": True,
                "show_global_rating": True,
            },
        }
    )


def context(**updates: Any) -> ReportContext:
    values: dict[str, Any] = {
        "items": (AskedItem(id="q1", scored_as=("COMM", "TEAM")),),
        "segments": (
            AnswerSegment(id="a1", item_id="q1", role="user", text="I clarified the plan."),
        ),
        "domains": domains(),
    }
    values.update(updates)
    return ReportContext(**values)


def test_context_reuses_validated_domains_and_keeps_content_private_and_immutable() -> None:
    value = context(
        segments=(AnswerSegment(id="a1", item_id="q1", role="user", text=CANARY),),
        documents=EvaluatorInputs(cv_text=CANARY),
        facts=(SourceFact(source="cv", ref="fact1", text=CANARY),),
    )
    assert CANARY not in str(value) + repr(value) + repr(value.segments) + repr(value.facts)
    assert value.item_ids == {"q1"}
    assert value.segment_ids == {"a1"}
    assert value.domain_ids == {"COMM", "TEAM", "APP"}
    assert value.item("q1").scored_as == ("COMM", "TEAM")
    assert value.fact("cv", "fact1").text == CANARY
    assert not hasattr(value, "model_dump")
    with pytest.raises(FrozenInstanceError):
        value.partial = True  # type: ignore[misc]
    with pytest.raises(ValidationError):
        value.segments[0].text = "changed"
    with pytest.raises(TypeError):
        value.domains.global_rating.labels["1"] = "changed"  # type: ignore[index]


def test_only_owned_completed_student_answers_support_assessments() -> None:
    value = context(
        items=(AskedItem(id="q1", scored_as=("COMM",)), AskedItem(id="q2", scored_as=("TEAM",))),
        segments=(
            AnswerSegment(id="a1", item_id="q1", role="user", text="I clarified the plan."),
            AnswerSegment(id="p1", item_id="q1", role="assistant", text="I led the team."),
            AnswerSegment(
                id="p2", item_id="q1", role="user", text="I led the team.", completed=False
            ),
            AnswerSegment(id="a2", item_id="q2", role="user", text="I led the team."),
        ),
    )
    assert tuple(segment.id for segment in value.completed_segments("q1")) == ("a1",)
    assert value.factual_sources("q1") == ("I clarified the plan.",)
    assert value.factual_sources("q2") == ("I led the team.",)
    assert not extractive_supported("I led the team.", value.factual_sources("q1"))


def test_typed_answers_retain_content_communication_but_never_delivery_only_scoring() -> None:
    typed = (
        AnswerSegment(id="a1", item_id="q1", role="user", text="I clarified the plan.", typed=True),
    )
    only_delivery = context(
        items=(AskedItem(id="q1", scored_as=("COMM_DELIVERY",)),), segments=typed
    )
    assert only_delivery.eligible_domains("q1") == frozenset()
    content_and_delivery = context(
        items=(AskedItem(id="q1", scored_as=("COMM", "COMM_DELIVERY", "TEAM")),),
        segments=typed,
    )
    assert content_and_delivery.eligible_domains("q1") == {"COMM", "TEAM"}
    spoken = context(items=(AskedItem(id="q1", scored_as=("COMM_DELIVERY",)),))
    assert spoken.eligible_domains("q1") == {"COMM"}


def test_missing_and_incomplete_answers_have_no_eligible_domains() -> None:
    assert not context(segments=()).eligible_domains("q1")
    incomplete = AnswerSegment(id="a1", item_id="q1", role="user", text="I began.", completed=False)
    assert not context(segments=(incomplete,)).eligible_domains("q1")


def test_lost_state_never_recovers_sources_from_retained_values() -> None:
    value = context(
        state_available=False,
        documents=EvaluatorInputs(cv_text=CANARY),
        facts=(SourceFact(source="cv", ref="fact1", text=CANARY),),
    )
    assert value.completed_segments() == ()
    assert value.factual_sources(include_documents=True) == ()
    assert value.eligible_domains("q1") == frozenset()


def test_statement_only_uses_only_explicitly_authorized_facts() -> None:
    value = context(
        documents=EvaluatorInputs(
            personal_statement_text="I observed the clinic. I taught students."
        ),
        facts=(SourceFact(source="personal_statement", ref="ps1", text="I observed the clinic."),),
    )
    assert value.documents.cv_text is None
    assert value.fact("personal_statement", "ps1").text == "I observed the clinic."
    assert value.factual_sources(include_documents=True) == (
        "I clarified the plan.",
        "I observed the clinic.",
    )
    assert not extractive_supported(
        "I taught students.", value.factual_sources(include_documents=True)
    )


@pytest.mark.parametrize(
    "fact",
    [
        SourceFact(source="cv", ref="f1", text="I observed the clinic."),
        SourceFact(source="personal_statement", ref="f1", text="I led the clinic."),
        SourceFact(source="personal_statement", ref="f1", text="I did lead the clinic."),
        SourceFact(source="personal_statement", ref="f1", text="lead the clinic."),
    ],
)
def test_fact_refs_cannot_claim_wrong_document_or_drop_qualifiers(fact: SourceFact) -> None:
    with pytest.raises(ReportValidationError):
        context(
            documents=EvaluatorInputs(personal_statement_text="I did not lead the clinic."),
            facts=(fact,),
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"items": (AskedItem(id="q1", scored_as=("COMM",)),) * 2},
        {"segments": (AnswerSegment(id="a1", item_id="q1", role="user", text=CANARY),) * 2},
        {"segments": (AnswerSegment(id="a1", item_id="unknown", role="user", text=CANARY),)},
        {"items": (AskedItem(id="q1", scored_as=("PROF",)),)},
        {"items": []},
        {"segments": []},
        {"documents": {}},
        {"partial": 1},
        {"state_available": "false"},
    ],
)
def test_context_rejects_duplicate_invalid_references_and_coercion(updates: dict[str, Any]) -> None:
    with pytest.raises(ReportValidationError) as caught:
        context(**updates)
    assert CANARY not in str(caught.value) + repr(caught.value)
    assert caught.value.__cause__ is caught.value.__context__ is None


def test_context_revalidates_unsafe_constructed_models() -> None:
    invalid_segment = AnswerSegment.model_construct(
        id="a1",
        item_id="q1",
        role="assistant",
        text=CANARY,
        typed=True,
        completed=True,
    )
    with pytest.raises(ReportValidationError):
        context(segments=(invalid_segment,))
    invalid_documents = EvaluatorInputs.model_construct(cv_text=123)
    with pytest.raises(ReportValidationError):
        context(documents=invalid_documents)


def test_context_constructor_failure_frames_release_private_arguments() -> None:
    with pytest.raises(ReportValidationError) as caught:
        context(
            segments=(AnswerSegment(id="a1", item_id="unknown", role="user", text=CANARY),),
            documents=EvaluatorInputs(cv_text=CANARY),
        )
    trace = caught.value.__traceback__
    while trace is not None:
        if trace.tb_frame.f_code.co_filename.endswith("report/context.py"):
            locals_ = trace.tb_frame.f_locals
            assert not {"self", "documents", "segments", "facts"} & locals_.keys()
            assert CANARY not in repr(locals_)
        trace = trace.tb_next


def test_context_text_size_limit_cannot_be_bypassed_with_many_small_segments() -> None:
    segments = tuple(
        AnswerSegment(id=f"a{index}", item_id="q1", role="user", text="A" * 32768)
        for index in range(65)
    )
    with pytest.raises(ReportValidationError):
        context(segments=segments)


def test_context_takes_validated_copies_of_mutable_caller_handles() -> None:
    item = AskedItem(id="q1", scored_as=("COMM",))
    segment = AnswerSegment(id="a1", item_id="q1", role="user", text="I clarified the plan.")
    value = context(items=(item,), segments=(segment,))
    object.__setattr__(item, "id", "mutated")
    object.__setattr__(segment, "text", "SYNTHETIC_MUTATED_SOURCE")
    assert value.item_ids == {"q1"}
    assert value.factual_sources() == ("I clarified the plan.",)


def test_context_validation_performs_no_persistence_or_logging() -> None:
    settings = domains()
    item = AskedItem(id="q1", scored_as=("COMM",))
    segment = AnswerSegment(id="a1", item_id="q1", role="user", text=CANARY)

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Synthetic persistence/logging boundary reached")

    with (
        patch("builtins.open", side_effect=forbidden),
        patch.object(os, "open", side_effect=forbidden),
        patch.object(sqlite3, "connect", side_effect=forbidden),
        patch.object(tempfile, "TemporaryFile", side_effect=forbidden),
        patch.object(logging.Logger, "_log", side_effect=forbidden),
    ):
        value = ReportContext(items=(item,), segments=(segment,), domains=settings)
        assert value.factual_sources() == (CANARY,)


def test_metrics_require_explicit_completed_segment_support() -> None:
    support = DeliverySupport(metric="pace", segment_ids=("a1",), text="Synthetic measured pace.")
    camera = CameraSupport(
        metric="framing", segment_ids=("a1",), text="Synthetic measured framing."
    )
    value = context(delivery_support=(support,), camera_support=(camera,))
    assert value.delivery_support == (support,)
    assert value.camera_support == (camera,)
    bad = DeliverySupport(metric="pace", segment_ids=("missing",), text="Synthetic measured pace.")
    with pytest.raises(ReportValidationError):
        context(delivery_support=(bad,))
    with pytest.raises(ReportValidationError):
        context(delivery_support=(support, support))
    with pytest.raises(ReportValidationError):
        context(
            segments=(
                AnswerSegment(id="a1", item_id="q1", role="user", text="I typed.", typed=True),
            ),
            delivery_support=(support,),
        )


@pytest.mark.parametrize(
    ("text", "sources", "supported"),
    [
        ("I observed the clinic.", ("I observed the clinic.",), True),
        ("I observed the clinic!", ("I observed the clinic.",), True),
        ("I did not lead the clinic.", ("I did not lead the clinic.",), True),
        ("I did lead the clinic.", ("I did not lead the clinic.",), False),
        ("lead the clinic.", ("I did not lead the clinic.",), False),
        ("I performed surgery.", ("I observed surgery.",), False),
        ("I led the clinic and won an award.", ("I led the clinic.", "I won an award."), False),
        ("Clinic led I the.", ("I led the clinic.",), False),
        ("I led the clinic.", ("I led the clinic?",), False),
        ("I led the clinic.", ("I led the clinic 🙅.",), False),
        ("I led the clinic.", ("I led + observed the clinic.",), False),
        (" ", (" ",), False),
    ],
)
def test_extractive_grounding_preserves_complete_clauses(
    text: str, sources: tuple[str, ...], supported: bool
) -> None:
    assert extractive_supported(text, sources) is supported


def test_request_owned_extractive_index_reuses_private_immutable_support() -> None:
    index = ExtractiveIndex((CANARY, "I did not lead the clinic."))
    assert CANARY not in repr(index) + str(index)
    assert index.supports(CANARY)
    assert index.supports("I did not lead the clinic.")
    assert not index.supports("I did lead the clinic.")
    with pytest.raises(FrozenInstanceError):
        index._supported = frozenset({"changed"})  # type: ignore[misc]
    with patch("matchwise_core.report.grounding._clauses", wraps=None) as split:
        split.return_value = (CANARY.lower(),)
        assert index.supports(CANARY)
        assert index.supports(CANARY)
        # Only the candidate is normalized per query; sources were indexed once.
        assert split.call_count == 2


def test_extractive_index_rejects_oversized_or_untyped_sources_safely() -> None:
    from matchwise_core.report.grounding import MAX_INDEX_BYTES

    for sources in ((CANARY, "A" * (MAX_INDEX_BYTES + 1)), [CANARY], (CANARY, 3)):
        with pytest.raises(ReportValidationError) as caught:
            ExtractiveIndex(sources)  # type: ignore[arg-type]
        assert CANARY not in str(caught.value) + repr(caught.value)
        assert caught.value.__cause__ is caught.value.__context__ is None
