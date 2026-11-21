"""Private setup data and review provenance; no planner or prompt composition.

These validators reject structural identifiers and recognizable identifier forms.
The future planner must also supply its known identifier inventory and complete
provenance; schemas cannot discover every person's name in arbitrary prose.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Literal, NoReturn, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator
from pydantic.alias_generators import to_camel

from matchwise_core.instructions.models import DomainId, ProgramType, RedFlagId
from matchwise_core.selection import InterviewStyle

PROFILE_MAX_BYTES = 524288
FactId = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]
Text = Annotated[str, Field(min_length=1, max_length=4000)]
ShortText = Annotated[str, Field(min_length=1, max_length=256)]
Strings = Annotated[tuple[Text, ...], Field(max_length=64)]
Count = Annotated[int, Field(ge=0, le=9007199254740991)]


class CvSchemaError(ValueError):
    def __init__(self) -> None:
        super().__init__("cv_schema: invalid_profile")


def _invalid() -> NoReturn:
    try:
        raise CvSchemaError() from None
    except CvSchemaError as error:
        error.__cause__ = error.__context__ = None
        raise


def _pairs(values: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in values:
        if key in result:
            raise ValueError("duplicate_key")
        result[key] = value
    return result


def _bounded(value: object) -> None:
    pending, nodes, text_size = [value], 0, 0
    while pending:
        current = pending.pop()
        nodes += 1
        if nodes > 8192:
            _invalid()
        if isinstance(current, str):
            if len(current) > PROFILE_MAX_BYTES:
                _invalid()
            text_size += len(current.encode("utf-8"))
        elif isinstance(current, Mapping):
            if len(current) > 8192 - nodes:
                _invalid()
            pending.extend(current.keys())
            pending.extend(current.values())
        elif isinstance(current, (tuple, list)):
            if len(current) > 8192 - nodes:
                _invalid()
            pending.extend(current)
        if text_size > PROFILE_MAX_BYTES:
            _invalid()


class PrivateModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
        alias_generator=to_camel,
        populate_by_name=True,
    )

    def __repr__(self) -> str:
        return f"{type(self).__name__}()"

    def __str__(self) -> str:
        return repr(self)

    @classmethod
    def parse(cls, value: object) -> Self:
        failed = False
        try:
            if isinstance(value, BaseModel):
                value = value.model_dump(
                    mode="json", by_alias=True, exclude_unset=True, warnings="error"
                )
            if isinstance(value, Mapping):
                _bounded(value)
                value = json.dumps(value, allow_nan=False)
            if not isinstance(value, (str, bytes)):
                raise ValueError("invalid_type")
            if len(value.encode("utf-8") if isinstance(value, str) else value) > PROFILE_MAX_BYTES:
                raise ValueError("too_large")
            json.loads(value, object_pairs_hook=_pairs)
            result = cls.model_validate_json(value)
        except Exception:
            failed = True
        if failed:
            # A retained safe exception must not retain this frame's private input.
            value = None
            _invalid()
        return result


_IDENTIFIERS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
        r"https?://|www\.|mailto:|data:image/|\b(?:linkedin|facebook|instagram)\.com\b",
        r"(?<!\w)(?:\+?\d{1,3}[- .]?)?(?:\(\d{3}\)|\d{3})[- .]?\d{3}[- .]?\d{4}(?!\w)",
        r"\b\d{3}-\d{2}-\d{4}\b",
        r"\b(?:dob|date\s+of\s+birth|birth\s*date|social\s+security|passport\s*(?:number|no))\b",
        r"\b\d{1,6}\s+(?:[\w'-]+\s+){0,5}(?:street|st\.?|road|rd\.?|avenue|ave\.?|lane|ln\.?|drive|dr\.?|boulevard|blvd\.?|court|ct\.?)\b",
    )
)


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Mapping):
        return tuple(text for item in value.values() for text in _strings(item))
    if isinstance(value, (tuple, list)):
        return tuple(text for item in value for text in _strings(item))
    return ()


def _safe_text(value: object, excluded_identifiers: tuple[str, ...] = ()) -> None:
    for text in _strings(value):
        if not text.strip() or any(pattern.search(text) for pattern in _IDENTIFIERS):
            raise ValueError("direct_identifier")
        normalized = " ".join(text.casefold().split())
        for identifier in excluded_identifiers:
            pattern = r"(?<!\w)" + re.escape(" ".join(identifier.casefold().split())) + r"(?!\w)"
            if re.search(pattern, normalized):
                raise ValueError("direct_identifier")


class Education(PrivateModel):
    id: FactId
    degree: Text
    institution: Text
    years: ShortText | None = None
    honors: Strings = ()


class Experience(PrivateModel):
    id: FactId
    category: Literal["clinical", "research", "leadership", "service", "teaching", "work", "other"]
    title: Text
    organization: Text | None = None
    timeframe: ShortText | None = None
    highlights: Strings


class Research(PrivateModel):
    publications_count: Count | None = None
    presentations_count: Count | None = None
    topics: Strings


class Award(PrivateModel):
    id: FactId
    name: Text
    year: ShortText | None = None


class Gap(PrivateModel):
    id: FactId
    description: Text


class TalkingPoint(PrivateModel):
    id: FactId
    text: Text
    why: Text


class ReviewedCvProfile(PrivateModel):
    """The source shape after removal, including zero retained talking points."""

    education: Annotated[tuple[Education, ...], Field(max_length=64)]
    experiences: Annotated[tuple[Experience, ...], Field(max_length=64)]
    research: Research
    awards: Annotated[tuple[Award, ...], Field(max_length=64)]
    skills_and_languages: Strings
    interests: Strings
    gaps_or_transitions: Annotated[tuple[Gap, ...], Field(max_length=64)]
    talking_points: Annotated[tuple[TalkingPoint, ...], Field(max_length=6)]

    @model_validator(mode="after")
    def identifiers(self) -> Self:
        entries = _entries(self)
        if len({entry.id for entry in entries}) != len(entries):
            raise ValueError("duplicate_fact_id")
        _safe_text(self.model_dump(mode="python"))
        return self


class CvProfile(ReviewedCvProfile):
    """Technical Specification §7.4; absent uploads use profile=None instead."""

    talking_points: Annotated[tuple[TalkingPoint, ...], Field(min_length=3, max_length=6)]


class DerivedFragment(PrivateModel):
    text: Text
    source_fact_ids: Annotated[tuple[FactId, ...], Field(min_length=1, max_length=128)]

    @model_validator(mode="after")
    def valid_fragment(self) -> Self:
        if len(set(self.source_fact_ids)) != len(self.source_fact_ids):
            raise ValueError("duplicate_reference")
        _safe_text(self.text)
        return self


class FactDependency(PrivateModel):
    derived_fact_id: FactId
    source_fact_ids: Annotated[tuple[FactId, ...], Field(min_length=1, max_length=128)]


class SetupConfiguration(PrivateModel):
    """Student-supplied setup choices and notes; never trusted prompt instructions."""

    specialty: Literal["internal-medicine"] = "internal-medicine"
    applicant_type: Literal["us_md", "us_do", "img"]
    program_type: ProgramType
    styles: Annotated[tuple[InterviewStyle, ...], Field(min_length=1, max_length=3)]
    target_minutes: Literal[15, 30]
    program_name: Annotated[str, Field(max_length=256)] = ""
    program_notes: Annotated[str, Field(max_length=16000)] = ""

    @field_validator("target_minutes", mode="before")
    @classmethod
    def strict_minutes(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("invalid_minutes")
        return value

    @model_validator(mode="after")
    def unique_styles(self) -> Self:
        if len(set(self.styles)) != len(self.styles):
            raise ValueError("duplicate_style")
        return self


def _fragment_input(value: object, info: ValidationInfo) -> object:
    if type(value) is DerivedFragment:
        return value.model_dump()
    if info.mode == "json" and isinstance(value, dict):
        # A model-before validator exposes JSON arrays as Python lists; restore
        # only the tuple fields that strict JSON validation would otherwise accept.
        value = dict(value)
        for key in ("sourceFactIds", "source_fact_ids", "domains", "probes"):
            if isinstance(value.get(key), list):
                value[key] = tuple(value[key])
        if isinstance(value.get("probes"), tuple):
            value["probes"] = tuple(_fragment_input(probe, info) for probe in value["probes"])
    return value


class PlannedCvQuestion(DerivedFragment):
    """The supplied planner's question metadata, absent only in legacy snapshots."""

    id: FactId | None = None
    # Private planner/handoff metadata; public review responses expose only the
    # profile and fact inventory, never questions or their template catalog.
    template_ref: ShortText | None = None
    domains: Annotated[tuple[DomainId, ...], Field(max_length=8)] = ()
    probes: Annotated[tuple[DerivedFragment, ...], Field(max_length=2)] = ()

    @model_validator(mode="before")
    @classmethod
    def legacy_fragment(cls, value: object, info: ValidationInfo) -> object:
        return _fragment_input(value, info)

    @model_validator(mode="after")
    def valid_question(self) -> Self:
        if len(set(self.domains)) != len(self.domains) or any(
            not set(probe.source_fact_ids) <= set(self.source_fact_ids) for probe in self.probes
        ):
            raise ValueError("invalid_question_provenance")
        return self


class PlannedRedFlag(DerivedFragment):
    type_id: RedFlagId | None = None

    @model_validator(mode="before")
    @classmethod
    def legacy_fragment(cls, value: object, info: ValidationInfo) -> object:
        return _fragment_input(value, info)


@dataclass(frozen=True, slots=True, repr=False)
class PlannerInput:
    """Untrusted documents/setup choices; never a system message, tool or destination."""

    cv_text: str | None = None
    personal_statement_text: str | None = None
    configuration: SetupConfiguration | None = None

    def __post_init__(self) -> None:
        if any(
            value is not None and type(value) is not str
            for value in (self.cv_text, self.personal_statement_text)
        ):
            _invalid()
        if self.configuration is not None:
            validated = SetupConfiguration.parse(self.configuration)
            object.__setattr__(self, "configuration", validated)


class ReviewablePlannerOutput(PrivateModel):
    """Validated private content; completeness is checked separately before admission."""

    cv_profile: ReviewedCvProfile | None
    inferred_context: Annotated[tuple[DerivedFragment, ...], Field(max_length=64)] = ()
    cv_questions: Annotated[tuple[PlannedCvQuestion, ...], Field(max_length=3)] = ()
    red_flag: PlannedRedFlag | None = None
    profile_dependencies: Annotated[tuple[FactDependency, ...], Field(max_length=512)] = ()
    excluded_identifiers: Annotated[tuple[ShortText, ...], Field(max_length=64)] = ()

    @property
    def public_profile(self) -> ReviewedCvProfile | None:
        return self.cv_profile

    @model_validator(mode="after")
    def valid_provenance(self) -> Self:
        if self.cv_profile is not None and "excluded_identifiers" not in self.model_fields_set:
            raise ValueError("missing_identifier_inventory")
        ids = frozenset(entry.id for entry in _entries(self.cv_profile))
        question_ids = tuple(item.id for item in self.cv_questions if item.id is not None)
        if len(set(question_ids)) != len(question_ids) or set(question_ids).intersection(ids):
            raise ValueError("duplicate_question_identifier")
        dependencies: dict[str, tuple[str, ...]] = {}
        for dependency in self.profile_dependencies:
            if (
                dependency.derived_fact_id not in ids
                or dependency.derived_fact_id in dependencies
                or not set(dependency.source_fact_ids) <= ids
                or len(set(dependency.source_fact_ids)) != len(dependency.source_fact_ids)
            ):
                raise ValueError("invalid_provenance")
            dependencies[dependency.derived_fact_id] = dependency.source_fact_ids
        hooks = {point.id for point in self.cv_profile.talking_points} if self.cv_profile else set()
        if not hooks <= dependencies.keys():
            raise ValueError("missing_hook_provenance")
        for identifier in dependencies:
            pending, visited = list(dependencies[identifier]), set()
            while pending:
                source = pending.pop()
                if source == identifier:
                    raise ValueError("cyclic_provenance")
                if source not in visited:
                    visited.add(source)
                    pending.extend(dependencies.get(source, ()))
        for fragment in self.fragments:
            if not set(fragment.source_fact_ids) <= ids:
                raise ValueError("invalid_provenance")
        values = self.cv_profile.model_dump(mode="python") if self.cv_profile else None
        _safe_text(values, self.excluded_identifiers)
        _safe_text(tuple(fragment.text for fragment in self.fragments), self.excluded_identifiers)
        if any(not value.strip() for value in self.excluded_identifiers):
            raise ValueError("invalid_identifier_inventory")
        return self

    @property
    def fragments(self) -> tuple[DerivedFragment, ...]:
        return (
            self.inferred_context
            + self.cv_questions
            + tuple(probe for question in self.cv_questions for probe in question.probes)
            + ((self.red_flag,) if self.red_flag is not None else ())
        )


class PlannerOutput(ReviewablePlannerOutput):
    """Private planner boundary; only public_profile may be returned for review."""

    cv_profile: CvProfile | None


ProcessingNotice = Literal[
    "optional_values_normalized",
    "facts_excluded",
    "personalization_excluded",
    "context_excluded",
    "red_flag_unresolved",
    "talking_points_missing",
    "questions_missing",
    "img_verification_missing",
]


@dataclass(frozen=True, slots=True, repr=False)
class CvProcessingResult:
    output: ReviewablePlannerOutput
    outcome: Literal["COMPLETE", "PARTIAL"]
    notices: tuple[ProcessingNotice, ...] = ()

    def __post_init__(self) -> None:
        if self.outcome not in {"COMPLETE", "PARTIAL"}:
            _invalid()
        validated = (
            PlannerOutput.parse(self.output)
            if self.outcome == "COMPLETE"
            else ReviewablePlannerOutput.parse(self.output)
        )
        object.__setattr__(self, "output", validated)


@dataclass(frozen=True, slots=True)
class ProfileFact:
    id: str
    path: tuple[str | int, ...]


def _entries(profile: ReviewedCvProfile | None) -> tuple[ProfileFact, ...]:
    if profile is None:
        return ()
    entries = [
        ProfileFact(item.id, (section, index))
        for section in (
            "education",
            "experiences",
            "awards",
            "gaps_or_transitions",
            "talking_points",
        )
        for index, item in enumerate(getattr(profile, section))
    ]
    for name in ("publications_count", "presentations_count"):
        if getattr(profile.research, name) is not None:
            entries.append(ProfileFact(f"research_{name}", ("research", name)))
    for prefix, path, values in (
        ("research_topic", ("research", "topics"), profile.research.topics),
        ("skill", ("skills_and_languages",), profile.skills_and_languages),
        ("interest", ("interests",), profile.interests),
    ):
        entries.extend(
            ProfileFact(f"{prefix}_{index}", (*path, index)) for index in range(len(values))
        )
    return tuple(entries)


class LiveProjection(PrivateModel):
    cv_profile: ReviewedCvProfile | None
    inferred_context: tuple[DerivedFragment, ...]
    cv_questions: tuple[PlannedCvQuestion, ...]
    red_flag: PlannedRedFlag | None

    @property
    def public_profile(self) -> ReviewedCvProfile | None:
        return self.cv_profile


@dataclass(frozen=True, slots=True, repr=False)
class ProfileFacts:
    """IDs refer to original snapshot paths, never renumbered filtered arrays."""

    profile: ReviewedCvProfile | None
    snapshot_id: UUID
    entries: tuple[ProfileFact, ...]

    @classmethod
    def build(cls, profile: ReviewedCvProfile | None, snapshot_id: UUID) -> Self:
        if not isinstance(snapshot_id, UUID):
            _invalid()
        validated = ReviewedCvProfile.parse(profile) if profile is not None else None
        return cls(validated, snapshot_id, _entries(validated))

    @property
    def fact_ids(self) -> frozenset[str]:
        return frozenset(entry.id for entry in self.entries)

    @property
    def public_profile(self) -> ReviewedCvProfile | None:
        return self.profile

    def _review(
        self, removed_ids: tuple[str, ...], output: ReviewablePlannerOutput
    ) -> tuple[ReviewablePlannerOutput, frozenset[str]]:
        output = ReviewablePlannerOutput.parse(output)
        if (
            type(removed_ids) is not tuple
            or len(removed_ids) > len(self.entries)
            or any(type(value) is not str for value in removed_ids)
            or len(set(removed_ids)) != len(removed_ids)
            or not set(removed_ids) <= self.fact_ids
            or output.cv_profile != self.profile
        ):
            _invalid()
        removed = set(removed_ids)
        changed = True
        while changed:
            changed = False
            for dependency in output.profile_dependencies:
                if dependency.derived_fact_id not in removed and removed.intersection(
                    dependency.source_fact_ids
                ):
                    removed.add(dependency.derived_fact_id)
                    changed = True
        return output, frozenset(removed)

    def suppressed_fact_ids(
        self, removed_ids: tuple[str, ...], output: ReviewablePlannerOutput
    ) -> frozenset[str]:
        """The same validated transitive closure used for all live projections."""
        return self._review(removed_ids, output)[1]

    def project(
        self, removed_ids: tuple[str, ...], output: ReviewablePlannerOutput
    ) -> LiveProjection:
        output, removed = self._review(removed_ids, output)
        profile = None
        if self.profile is not None:
            values = self.profile.model_dump(mode="python")
            for section in (
                "education",
                "experiences",
                "awards",
                "gaps_or_transitions",
                "talking_points",
            ):
                values[section] = tuple(
                    value for value in values[section] if value["id"] not in removed
                )
            for name in ("publications_count", "presentations_count"):
                if f"research_{name}" in removed:
                    values["research"][name] = None
            for prefix, container_section, field in (
                ("research_topic", "research", "topics"),
                ("skill", None, "skills_and_languages"),
                ("interest", None, "interests"),
            ):
                container = values if container_section is None else values[container_section]
                container[field] = tuple(
                    value
                    for index, value in enumerate(container[field])
                    if f"{prefix}_{index}" not in removed
                )
            profile = ReviewedCvProfile.parse(values)

        def retained(fragment: DerivedFragment) -> bool:
            return not removed.intersection(fragment.source_fact_ids)

        return LiveProjection(
            cv_profile=profile,
            inferred_context=tuple(item for item in output.inferred_context if retained(item)),
            cv_questions=tuple(item for item in output.cv_questions if retained(item)),
            red_flag=output.red_flag
            if output.red_flag is not None and retained(output.red_flag)
            else None,
        )
