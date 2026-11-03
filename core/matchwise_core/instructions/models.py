"""Typed, immutable representations of the supplied server-only pack formats."""

from collections.abc import Mapping
from re import compile as compile_pattern
from re import error as PatternError
from types import MappingProxyType
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_serializer,
    field_validator,
    model_validator,
)


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("must be nonempty")
    return value


Text = Annotated[str, StringConstraints(strict=True, min_length=1), AfterValidator(_nonblank)]
SpecialtyId = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
]
BankId = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Z]+-[1-9][0-9]*$")]
OptionalId = Annotated[str, StringConstraints(strict=True, pattern=r"^OPT-[A-Z]+-[1-9][0-9]*$")]
TemplateId = Annotated[str, StringConstraints(strict=True, pattern=r"^CVT-[A-Z]+(?:-[A-Z]+)*$")]
RedFlagId = Annotated[str, StringConstraints(strict=True, pattern=r"^RF-[A-Z]+(?:-[A-Z]+)*$")]
PositiveInt = Annotated[int, Field(strict=True, ge=1)]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]
NonNegativeNumber = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
Probability = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
DomainId = Literal["COMM", "PROF", "TEAM", "SELF", "REAS", "LEAD", "FIT", "APP"]
ScoredAs = DomainId | Literal["COMM_DELIVERY"]
QuestionType = Literal["G", "B", "S"]
Pool = Literal["core", "extended"]
DeliveryMode = Literal["scripted", "natural"]
ItemStatus = Literal["active", "blocked"]
SpecialtyStatus = Literal["active", "coming_soon"]
OptionalCategory = Literal["rapport", "hidden_information", "perspective", "healthcare_system"]
ProgramType = Literal["university", "university_affiliated_community", "community"]
ScoreKey = Literal["1", "2", "3", "4", "5"]
AnchorKey = Literal["1", "3", "5"]
DurationKey = Literal["15", "30"]


def _tuples(value: object) -> object:
    """Accept YAML sequences while retaining strict scalar validation."""
    if isinstance(value, list):
        return tuple(_tuples(item) for item in value)
    if isinstance(value, dict):
        return {key: _tuples(item) for key, item in value.items()}
    return value


def _freeze(value: object) -> object:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, tuple):
        return tuple(_freeze(item) for item in value)
    return value


def _serializable(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _serializable(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return tuple(_serializable(item) for item in value)
    return value


class FrozenModel(BaseModel):
    """Reject coercion/unknown fields and keep loaded values deeply immutable."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
        validate_default=True,
    )

    @model_validator(mode="before")
    @classmethod
    def accept_yaml_sequences(cls, value: object) -> object:
        return _tuples(value)

    @model_validator(mode="after")
    def freeze_mappings(self) -> Self:
        for name in type(self).model_fields:
            object.__setattr__(self, name, _freeze(getattr(self, name)))
        return self

    @field_serializer("*")
    def serialize_value(self, value: object) -> object:
        # Serialization creates copies; it cannot mutate the loaded runtime value.
        return _serializable(value)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<confidential>)"

    def __str__(self) -> str:
        return repr(self)


class Specialty(FrozenModel):
    id: SpecialtyId
    name: Text
    status: SpecialtyStatus


class SpecialtyRegistry(FrozenModel):
    specialties: Annotated[tuple[Specialty, ...], Field(min_length=1)]

    @field_validator("specialties")
    @classmethod
    def unique_ids(cls, value: tuple[Specialty, ...]) -> tuple[Specialty, ...]:
        if len({item.id for item in value}) != len(value):
            raise ValueError("duplicate identifier")
        return value


class Acknowledgments(FrozenModel):
    version: Text
    probability: Probability
    phrases: Annotated[tuple[Text, ...], Field(min_length=1)]


PatternCategory = Literal[
    "ranking", "family_and_relationships", "protected_characteristics", "commitments", "formatting"
]


class BlockedPhrases(FrozenModel):
    version: Text
    patterns: Mapping[PatternCategory, Annotated[tuple[Text, ...], Field(min_length=1)]]

    @field_validator("patterns")
    @classmethod
    def valid_patterns(
        cls, value: Mapping[PatternCategory, tuple[str, ...]]
    ) -> Mapping[PatternCategory, tuple[str, ...]]:
        if set(value) != {
            "ranking",
            "family_and_relationships",
            "protected_characteristics",
            "commitments",
            "formatting",
        }:
            raise ValueError("missing pattern category")
        try:
            for patterns in value.values():
                for pattern in patterns:
                    compile_pattern(pattern)
        except PatternError:
            raise ValueError("invalid regular expression") from None
        return value


class ClosingLines(FrozenModel):
    version: Text
    hard_stop: Text
    resume_after_pause: Text
    pause_offer: Text
    technical_trouble: Text
    waiting_on_model: Text
    patient_privacy_reminder: Text
    ending_confirmed: Text
    default_transition: Text


class CvTemplate(FrozenModel):
    id: TemplateId
    field: Literal[
        "research_publications",
        "meaningful_experiences",
        "leadership",
        "teaching",
        "personal_statement",
        "career_goals",
        "languages",
        "path",
        "interests",
        "education",
        "awards",
        "any",
    ]
    trigger: Text
    question: Text
    probes: tuple[Text, ...]
    scored_as: tuple[DomainId, ...]
    note: Text | None = None


class RedFlagType(FrozenModel):
    id: RedFlagId
    label: Text
    question: Text
    strong: Text
    weak: Text


class RedFlagProtocol(FrozenModel):
    ask_once: bool
    listen_for: Annotated[tuple[Text, ...], Field(min_length=1)]
    never: Text
    types: Annotated[tuple[RedFlagType, ...], Field(min_length=1)]

    @field_validator("types")
    @classmethod
    def unique_ids(cls, value: tuple[RedFlagType, ...]) -> tuple[RedFlagType, ...]:
        if len({item.id for item in value}) != len(value):
            raise ValueError("duplicate identifier")
        return value


class CvQuestionTemplates(FrozenModel):
    version: Text
    templates: Annotated[tuple[CvTemplate, ...], Field(min_length=1)]
    red_flag_protocol: RedFlagProtocol
    img_usce_verification: Annotated[tuple[Text, ...], Field(min_length=1)]

    @field_validator("templates")
    @classmethod
    def unique_ids(cls, value: tuple[CvTemplate, ...]) -> tuple[CvTemplate, ...]:
        if len({item.id for item in value}) != len(value):
            raise ValueError("duplicate identifier")
        return value


class WhyProgram(FrozenModel):
    with_program_notes: Annotated[tuple[Text, ...], Field(min_length=1)]
    without_program_notes: Annotated[tuple[Text, ...], Field(min_length=1)]
    probes: tuple[Text, ...]


class ProgramEmphasis(FrozenModel):
    note: Text


CityRegion = Literal[
    "large_coastal_city", "midsize_or_midwest", "rural_or_regional_mission", "home_program"
]


class FitBank(FrozenModel):
    version: Text
    why_program: WhyProgram
    blocked_wording: Annotated[tuple[Text, ...], Field(min_length=1)]
    program_type_emphasis: Mapping[ProgramType, ProgramEmphasis]
    city_region: Mapping[CityRegion, Annotated[tuple[Text, ...], Field(min_length=1)]]
    mission_question: Text
    track_question: Text
    img_allowed: Annotated[tuple[Text, ...], Field(min_length=1)]

    @field_validator("program_type_emphasis")
    @classmethod
    def program_types(
        cls, value: Mapping[ProgramType, ProgramEmphasis]
    ) -> Mapping[ProgramType, ProgramEmphasis]:
        if set(value) != {"university", "university_affiliated_community", "community"}:
            raise ValueError("missing program type")
        return value

    @field_validator("city_region")
    @classmethod
    def city_regions(
        cls, value: Mapping[CityRegion, tuple[str, ...]]
    ) -> Mapping[CityRegion, tuple[str, ...]]:
        if set(value) != {
            "large_coastal_city",
            "midsize_or_midwest",
            "rural_or_regional_mission",
            "home_program",
        }:
            raise ValueError("missing city or region category")
        return value


class ScoreScale(FrozenModel):
    min: Annotated[int, Field(strict=True, ge=1, le=1)]
    max: Annotated[int, Field(strict=True, ge=5, le=5)]
    step: Annotated[float, Field(strict=True, ge=0.5, le=0.5)]
    best: Annotated[int, Field(strict=True, ge=5, le=5)]


class GenericAnchor(FrozenModel):
    label: Text
    evidence: Text


class GenericAnchors(FrozenModel):
    scale: ScoreScale
    anchors: Mapping[ScoreKey, GenericAnchor]
    not_assessed: Text

    @field_validator("anchors")
    @classmethod
    def complete_scale(
        cls, value: Mapping[ScoreKey, GenericAnchor]
    ) -> Mapping[ScoreKey, GenericAnchor]:
        if set(value) != {"1", "2", "3", "4", "5"}:
            raise ValueError("incomplete anchors")
        return value


class OptionalSelection(FrozenModel):
    max_per_interview: Annotated[int, Field(strict=True, ge=0, le=1)]
    probability_included: Probability
    category_weights: Mapping[OptionalCategory, NonNegativeNumber]

    @field_validator("category_weights")
    @classmethod
    def categories(
        cls, value: Mapping[OptionalCategory, float]
    ) -> Mapping[OptionalCategory, float]:
        if set(value) != {"rapport", "hidden_information", "perspective", "healthcare_system"}:
            raise ValueError("missing optional category")
        if sum(value.values()) <= 0:
            raise ValueError("invalid category weights")
        return value


class OptionalItem(FrozenModel):
    id: OptionalId
    category: OptionalCategory
    scored_as: tuple[ScoredAs, ...]
    delivery: Literal["scripted"]
    stem: Text
    status: ItemStatus = "active"
    note: Text | None = None


class OptionalItems(FrozenModel):
    version: Text
    selection: OptionalSelection
    items: Annotated[tuple[OptionalItem, ...], Field(min_length=1)]

    @field_validator("items")
    @classmethod
    def unique_ids(cls, value: tuple[OptionalItem, ...]) -> tuple[OptionalItem, ...]:
        if len({item.id for item in value}) != len(value):
            raise ValueError("duplicate identifier")
        return value


class BlockBudget(FrozenModel):
    open: PositiveInt
    competency: PositiveInt
    application: PositiveInt
    fit: PositiveInt
    applicant_questions: PositiveInt
    close: NonNegativeInt = 0


class FixedItems(FrozenModel):
    open: Annotated[tuple[BankId, ...], Field(min_length=1)]
    fit: Annotated[tuple[BankId, ...], Field(min_length=1)]
    fit_if_time: tuple[BankId, ...]
    applicant_questions: Annotated[tuple[BankId, ...], Field(min_length=1)]


class QuestionRange(FrozenModel):
    min: NonNegativeInt
    max: PositiveInt

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if self.min > self.max:
            raise ValueError("invalid question range")
        return self


class RedFlagLimit(FrozenModel):
    max: Annotated[int, Field(strict=True, ge=0, le=1)]
    ask_once: bool


class ImgQuestion(FrozenModel):
    max: Annotated[int, Field(strict=True, ge=0, le=1)]
    applicant_type: Literal["img"]


class ApplicationBlock(FrozenModel):
    cv_questions: QuestionRange
    red_flag: RedFlagLimit
    img_usce_question: ImgQuestion


class DrawFill(FrozenModel):
    method: Literal["weighted_by_domain_weight"]
    max_per_domain: PositiveInt


class OptionalSlot(FrozenModel):
    source: Literal["core/optional_items.yaml"]
    max_items: Annotated[int, Field(strict=True, ge=0, le=1)]


class StylesFilter(FrozenModel):
    traditional: Literal["G"]
    behavioral: Literal["B"]
    situational_ethics: Literal["S"]
    fallback: Text


class AvoidRepeats(FrozenModel):
    scope: Literal["random_draw_only"]
    lookback_interviews: PositiveInt
    fallback: Text


class RandomDraw(FrozenModel):
    count: PositiveInt
    eligible_pools: Annotated[tuple[Pool, ...], Field(min_length=1)]
    exclude_ids: tuple[BankId, ...]
    required_domains: Annotated[tuple[DomainId, ...], Field(min_length=1)]
    fill: DrawFill
    optional_slot: OptionalSlot
    styles_filter: StylesFilter
    avoid_repeats: AvoidRepeats
    log_item_ids: bool


class Delivery(FrozenModel):
    scripted: Text
    natural: Text


class PairedFollowup(FrozenModel):
    domain: DomainId
    g: Text
    b: Text


class ProgramTypeEffects(FrozenModel):
    # No numeric adjustment contract is supplied; owner approved the defaults.
    weight_adjustments: None


class PackSettings(FrozenModel):
    blinded_mode: bool
    format: Literal["traditional_structured_hybrid"]
    interviewer_subspecialty: Text | None


class PackConfig(FrozenModel):
    id: SpecialtyId
    name: Text
    status: Literal["active"]
    version: Text
    interviewer_role: Text
    blocks: Mapping[DurationKey, BlockBudget]
    fixed_items: FixedItems
    application_block: ApplicationBlock
    random_draw: RandomDraw
    delivery: Delivery
    default_probes: Mapping[QuestionType, tuple[Text, ...]]
    paired_followups: tuple[PairedFollowup, ...]
    program_type_effects: ProgramTypeEffects
    settings: PackSettings

    @field_validator("blocks")
    @classmethod
    def block_durations(
        cls, value: Mapping[DurationKey, BlockBudget]
    ) -> Mapping[DurationKey, BlockBudget]:
        if set(value) != {"15", "30"}:
            raise ValueError("missing target duration")
        for duration, budget in value.items():
            total = sum(getattr(budget, name) for name in type(budget).model_fields)
            if total != int(duration):
                raise ValueError("invalid block budget")
        return value

    @field_validator("default_probes")
    @classmethod
    def probe_types(
        cls, value: Mapping[QuestionType, tuple[str, ...]]
    ) -> Mapping[QuestionType, tuple[str, ...]]:
        if set(value) != {"G", "B", "S"}:
            raise ValueError("missing question type")
        return value


class Domain(FrozenModel):
    id: DomainId
    name: Text
    weight: NonNegativeNumber
    judging: Text
    anchors: Mapping[AnchorKey, Text]

    @field_validator("anchors")
    @classmethod
    def complete_anchors(cls, value: Mapping[AnchorKey, str]) -> Mapping[AnchorKey, str]:
        if set(value) != {"1", "3", "5"}:
            raise ValueError("incomplete anchors")
        return value


class GlobalRating(FrozenModel):
    id: Literal["GLOBAL"]
    question: Text
    labels: Mapping[ScoreKey, Text]
    consistency_rule: Text
    reported_separately: bool

    @field_validator("labels")
    @classmethod
    def complete_labels(cls, value: Mapping[ScoreKey, str]) -> Mapping[ScoreKey, str]:
        if set(value) != {"1", "2", "3", "4", "5"}:
            raise ValueError("incomplete labels")
        return value


class DisplayFlags(FrozenModel):
    show_domain_scores: bool
    show_weighted_average: bool
    show_global_rating: bool


class Domains(FrozenModel):
    version: Text
    scale: ScoreScale
    weights_note: Text
    domains: Annotated[tuple[Domain, ...], Field(min_length=1)]
    global_rating: GlobalRating = Field(alias="global")
    display_flags_default: DisplayFlags

    @field_validator("domains")
    @classmethod
    def unique_ids(cls, value: tuple[Domain, ...]) -> tuple[Domain, ...]:
        if len({item.id for item in value}) != len(value):
            raise ValueError("duplicate identifier")
        return value


class Question(FrozenModel):
    id: BankId
    domain: DomainId
    type: QuestionType
    pool: Pool
    delivery: DeliveryMode
    stem: Text
    strong: Text
    weak: Text
    fixed: bool = False
    if_time: bool = False
    status: ItemStatus = "active"
    alt_stems: tuple[Text, ...] = ()
    probes: tuple[Text, ...] = ()
    variants_from: Literal["core/fit_bank.yaml#why_program"] | None = None
    note: Text | None = None


class Questions(FrozenModel):
    version: Text
    questions: Annotated[tuple[Question, ...], Field(min_length=1)]

    @field_validator("questions")
    @classmethod
    def unique_ids(cls, value: tuple[Question, ...]) -> tuple[Question, ...]:
        if len({item.id for item in value}) != len(value):
            raise ValueError("duplicate identifier")
        return value


class GeneralContext(FrozenModel):
    key: Text
    value: Text


class Vocabulary(FrozenModel):
    version: Text
    terms: Annotated[tuple[Text, ...], Field(min_length=1)]
    general: tuple[GeneralContext, ...]
