"""Deterministic score math; no inference, report transport or persistence."""

from __future__ import annotations

import math
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from typing import TYPE_CHECKING, Annotated, Literal, cast

from pydantic import AfterValidator, Field

from matchwise_core.instructions.models import DomainId, Domains, ScoreKey

from .base import invalid

if TYPE_CHECKING:
    from .models import ScoreSheet


def _half_point(value: float) -> float:
    if not (value * 2).is_integer():
        raise ValueError("invalid_score_increment")
    return value


Score = Annotated[
    float,
    Field(strict=True, ge=1, le=5, allow_inf_nan=False),
    AfterValidator(_half_point),
]
GlobalScore = Annotated[int, Field(strict=True, ge=1, le=5)]
ScoreValue = float | Literal["NOT_ASSESSED"]


def _checked_score(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        invalid()
    if not 1 <= value <= 5 or not math.isfinite(value):
        invalid()
    number = float(value)
    if not (number * 2).is_integer():
        invalid()
    return number


def weighted_average(scores: Mapping[DomainId, ScoreValue], config: Domains) -> float | None:
    """Renormalize supplied weights over assessed domains; round midpoint upward.

    Omitted configured domains and NOT_ASSESSED values contribute neither score
    nor weight. Unknown domains and assessed domains with no total weight fail.
    """
    if not isinstance(scores, Mapping) or not isinstance(config, Domains):
        invalid()
    weights = {domain.id: domain.weight for domain in config.domains}
    if len(weights) != len(config.domains) or set(scores) - weights.keys():
        invalid()
    if any(
        type(weight) not in (int, float) or not math.isfinite(weight) or weight < 0
        for weight in weights.values()
    ):
        invalid()
    assessed = {
        domain: _checked_score(score)
        for domain, score in scores.items()
        if not (type(score) is str and score == "NOT_ASSESSED")
    }
    if not assessed:
        return None
    # Covers the full finite-float exponent span without losing small weights
    # at a rounding midpoint. No input value is rounded before aggregation.
    with localcontext(Context(prec=1024, rounding=ROUND_HALF_UP)):
        denominator = sum((Decimal(str(weights[domain])) for domain in assessed), Decimal(0))
        if denominator == 0:
            invalid()
        numerator = sum(
            (
                Decimal(str(score)) * Decimal(str(weights[domain]))
                for domain, score in assessed.items()
            ),
            Decimal(0),
        )
        half_steps = (numerator * 2 / denominator).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return float(half_steps / 2)


def validate_score_math(sheet: ScoreSheet, config: Domains) -> ScoreSheet:
    """Fill the server-owned mean; reject forged means or inconsistent globals."""
    from .models import ScoreSheet

    if not isinstance(sheet, ScoreSheet):
        invalid()
    domains = {domain.id: domain.score for domain in sheet.domains}
    if len(domains) != len(sheet.domains):
        invalid()
    computed = weighted_average(domains, config)
    if sheet.weighted_average is not None and sheet.weighted_average != computed:
        invalid()
    global_rating = sheet.global_rating
    if global_rating is not None:
        if (
            type(global_rating.score) is not int
            or not 1 <= global_rating.score <= 5
            or global_rating.label
            != config.global_rating.labels[cast(ScoreKey, str(global_rating.score))]
            or computed is None
            or abs(global_rating.score - computed) > 1
            and (global_rating.justification is None or not global_rating.justification.strip())
        ):
            invalid()
    return sheet.model_copy(update={"weighted_average": computed})
