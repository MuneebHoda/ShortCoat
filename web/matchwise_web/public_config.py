"""Explicit browser-facing metadata; never serialize private runtime settings."""

from collections.abc import Sequence
from typing import Literal

from matchwise_core.instructions import PublicSpecialty
from pydantic import BaseModel, ConfigDict, Field

from .config import WebSettings


class _PublicModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, populate_by_name=True)


class PublicStyle(_PublicModel):
    id: Literal["traditional", "behavioral", "situational_ethics"]
    name: str


class PublicFeatures(_PublicModel):
    mock_mode: bool = Field(alias="mockMode")
    eye_tracking_enabled: bool = Field(alias="eyeTrackingEnabled")
    show_domain_scores: bool = Field(alias="showDomainScores")
    show_weighted_average: bool = Field(alias="showWeightedAverage")
    show_global_rating: bool = Field(alias="showGlobalRating")


class PublicConfig(_PublicModel):
    app_name: str = Field(alias="appName")
    persona_name: str = Field(alias="personaName")
    specialties: tuple[PublicSpecialty, ...]
    styles: tuple[PublicStyle, ...]
    target_minutes_options: tuple[Literal[15, 30], ...] = Field(alias="targetMinutesOptions")
    features: PublicFeatures


_STYLES = (
    PublicStyle(id="traditional", name="Traditional"),
    PublicStyle(id="behavioral", name="Behavioral"),
    PublicStyle(id="situational_ethics", name="Situational/Ethics"),
)


def build_public_config(
    settings: WebSettings, specialties: Sequence[PublicSpecialty]
) -> PublicConfig:
    """Copy only reviewed public fields from validated settings and pack metadata."""
    return PublicConfig(
        appName=settings.app_name,
        personaName=settings.persona_name,
        specialties=tuple(
            PublicSpecialty(id=item.id, name=item.name, status=item.status) for item in specialties
        ),
        styles=_STYLES,
        targetMinutesOptions=settings.target_minutes_options,
        features=PublicFeatures(
            mockMode=settings.mock_mode,
            eyeTrackingEnabled=settings.eye_tracking_enabled,
            showDomainScores=settings.show_domain_scores,
            showWeightedAverage=settings.show_weighted_average,
            showGlobalRating=settings.show_global_rating,
        ),
    )
