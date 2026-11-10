"""Report arithmetic over fictional configuration; no faculty pack is read."""

import json
from collections.abc import Mapping
from decimal import ROUND_DOWN, Decimal, Inexact, localcontext
from typing import Any

import pytest
from matchwise_core.instructions.models import DomainId, Domains
from matchwise_core.report.base import ReportValidationError
from matchwise_core.report.scoring import (
    GlobalScore,
    Score,
    ScoreValue,
    validate_score_math,
    weighted_average,
)
from pydantic import TypeAdapter, ValidationError


def config(weights: Mapping[DomainId, float]) -> Domains:
    return Domains.model_validate(
        {
            "version": "synthetic",
            "scale": {"min": 1, "max": 5, "step": 0.5, "best": 5},
            "weights_note": "Fictional test weights, not a faculty rubric.",
            "domains": [
                {
                    "id": domain,
                    "name": f"Synthetic {domain}",
                    "weight": weight,
                    "judging": "Synthetic test only.",
                    "anchors": {key: "Synthetic anchor." for key in ("1", "3", "5")},
                }
                for domain, weight in weights.items()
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


@pytest.mark.parametrize("value", [1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5])
def test_score_accepts_only_approved_half_point_values(value: float) -> None:
    assert TypeAdapter(Score).validate_python(value) == value


@pytest.mark.parametrize(
    "value",
    [0, 0.5, 5.5, -1, 1.25, 3.01, True, False, "3", None, float("nan"), float("inf")],
)
def test_score_rejects_out_of_range_off_step_or_coerced_values(value: Any) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(Score).validate_python(value)


@pytest.mark.parametrize("value", [1, 2, 3, 4, 5])
def test_global_categories_are_exact_integers(value: int) -> None:
    assert TypeAdapter(GlobalScore).validate_python(value) == value


@pytest.mark.parametrize("value", [0, 6, 3.0, 3.5, True, False, "3", None, float("nan")])
def test_global_categories_reject_fractional_and_coerced_values(value: Any) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(GlobalScore).validate_python(value)


def test_average_renormalizes_only_assessed_domains() -> None:
    settings = config({"COMM": 3.0, "TEAM": 1.0, "APP": 20.0})
    scores: dict[DomainId, ScoreValue] = {"COMM": 4.0, "TEAM": 2.0, "APP": "NOT_ASSESSED"}
    assert weighted_average(scores, settings) == 3.5
    assert weighted_average({"COMM": 4.0, "TEAM": 2.0}, settings) == 3.5


def test_exact_midpoint_rounds_up_and_decimal_weights_are_not_pre_rounded() -> None:
    assert weighted_average({"COMM": 3.0, "TEAM": 3.5}, config({"COMM": 1.0, "TEAM": 1.0})) == 3.5
    assert weighted_average({"COMM": 1.0, "TEAM": 4.0}, config({"COMM": 0.1, "TEAM": 0.3})) == 3.5


def test_immediately_below_midpoint_rounds_down() -> None:
    settings = config({"COMM": 0.5000000000000001, "TEAM": 0.5})
    assert weighted_average({"COMM": 3.0, "TEAM": 3.5}, settings) == 3.0


def test_extreme_finite_weight_ranges_preserve_midpoint_direction_and_order() -> None:
    settings = config({"COMM": 1e300, "TEAM": 1e300, "APP": 1e-300})
    scores: dict[DomainId, ScoreValue] = {"COMM": 3.0, "TEAM": 3.5, "APP": 1.0}
    assert weighted_average(scores, settings) == 3.0
    assert weighted_average(dict(reversed(tuple(scores.items()))), settings) == 3.0
    assert weighted_average({**scores, "APP": 5.0}, settings) == 3.5


def test_average_ignores_and_preserves_the_callers_decimal_context() -> None:
    settings = config({"COMM": 1e300, "TEAM": 1e300})
    with localcontext() as caller:
        caller.prec = 2
        caller.rounding = ROUND_DOWN
        caller.Emax = 2
        caller.traps[Inexact] = True
        assert weighted_average({"COMM": 3.0, "TEAM": 3.5}, settings) == 3.5
        assert caller.prec == 2 and caller.rounding == ROUND_DOWN and caller.Emax == 2
        assert caller.traps[Inexact] is True


def test_no_assessed_domains_return_null_including_zero_weights() -> None:
    settings = config({"COMM": 0.0, "TEAM": 0.0})
    assert weighted_average({}, settings) is None
    assert weighted_average({"COMM": "NOT_ASSESSED", "TEAM": "NOT_ASSESSED"}, settings) is None


def test_assessed_zero_weight_domains_do_not_invent_default_weights() -> None:
    settings = config({"COMM": 0.0, "TEAM": 1.0})
    with pytest.raises(ReportValidationError, match="^report: invalid_output$"):
        weighted_average({"COMM": 3.0, "TEAM": "NOT_ASSESSED"}, settings)
    assert weighted_average({"COMM": 1.0, "TEAM": 4.0}, settings) == 4.0


def test_unknown_configured_domain_reference_is_rejected() -> None:
    with pytest.raises(ReportValidationError, match="^report: invalid_output$"):
        weighted_average({"PROF": 3.0}, config({"COMM": 1.0}))


@pytest.mark.parametrize(
    "value", [0, 5.5, 3.1, True, "3.0", "not_assessed", None, Decimal("3.0"), float("nan")]
)
def test_direct_math_boundary_rejects_invalid_scores_without_echo(value: Any) -> None:
    with pytest.raises(ReportValidationError) as caught:
        weighted_average({"COMM": value}, config({"COMM": 1.0}))
    assert str(caught.value) == "report: invalid_output"


def sheet(
    scores: Mapping[DomainId, ScoreValue],
    *,
    weighted: float | None = None,
    global_score: int | None = None,
    label: str | None = None,
    justification: str | None = None,
) -> Any:
    from matchwise_core.report.models import ScoreSheet

    return ScoreSheet.model_validate_json(
        json.dumps(
            {
                "domains": [
                    {
                        "id": domain,
                        "score": score,
                        "quotes": []
                        if score == "NOT_ASSESSED"
                        else [{"segmentId": "segment_1", "text": "Synthetic evidence."}],
                        "itemsAsked": [] if score == "NOT_ASSESSED" else ["SYN-1"],
                    }
                    for domain, score in scores.items()
                ],
                "global": None
                if global_score is None
                else {
                    "score": global_score,
                    "label": label or f"Synthetic category {global_score}",
                    "justification": justification,
                },
                "weightedAverage": weighted,
                "flags": [],
            }
        )
    )


def test_server_computes_average_and_retains_the_immutable_input() -> None:
    original = sheet({"COMM": 3.0, "TEAM": 3.5}, global_score=3)
    result = validate_score_math(original, config({"COMM": 1.0, "TEAM": 1.0}))
    assert original.weighted_average is None
    assert result.weighted_average == 3.5


def test_matching_average_is_accepted_and_a_forged_average_is_rejected() -> None:
    settings = config({"COMM": 1.0})
    assert validate_score_math(sheet({"COMM": 4.0}, weighted=4.0), settings).weighted_average == 4.0
    with pytest.raises(ReportValidationError):
        validate_score_math(sheet({"COMM": 4.0}, weighted=5.0), settings)


def test_nullable_unsupported_global_does_not_erase_supported_domain_average() -> None:
    result = validate_score_math(sheet({"COMM": 3.0}), config({"COMM": 1.0}))
    assert result.global_rating is None
    assert result.weighted_average == 3.0


def test_global_rating_requires_the_configured_label() -> None:
    with pytest.raises(ReportValidationError):
        validate_score_math(
            sheet({"COMM": 3.0}, global_score=3, label="Fabricated category"),
            config({"COMM": 1.0}),
        )


@pytest.mark.parametrize("justification", [None, "   "])
def test_global_discrepancy_over_one_requires_nonblank_justification(
    justification: str | None,
) -> None:
    with pytest.raises(ReportValidationError):
        validate_score_math(
            sheet({"COMM": 2.0}, global_score=4, justification=justification),
            config({"COMM": 1.0}),
        )


def test_global_discrepancy_exactly_one_is_allowed_and_larger_can_be_justified() -> None:
    settings = config({"COMM": 1.0})
    assert (
        validate_score_math(sheet({"COMM": 2.0}, global_score=3), settings).global_rating
        is not None
    )
    assert (
        validate_score_math(
            sheet(
                {"COMM": 2.0}, global_score=4, justification="Synthetic supported justification."
            ),
            settings,
        ).global_rating
        is not None
    )


def test_no_assessed_domains_require_null_average_and_null_global() -> None:
    settings = config({"COMM": 1.0})
    result = validate_score_math(sheet({"COMM": "NOT_ASSESSED"}), settings)
    assert result.weighted_average is None and result.global_rating is None
    with pytest.raises(ReportValidationError):
        validate_score_math(sheet({"COMM": "NOT_ASSESSED"}, weighted=3.0), settings)
    with pytest.raises(ReportValidationError):
        validate_score_math(sheet({"COMM": "NOT_ASSESSED"}, global_score=3), settings)
