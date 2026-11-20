"""Private compact planner transport and deterministic evidence compilation."""

from collections.abc import Callable
from typing import Annotated, Any, Literal

import anthropic
from pydantic import Field

from matchwise_core.instructions.models import DomainId, RedFlagId
from matchwise_core.schemas.cv import (
    Count,
    PlannerOutput,
    PrivateModel,
    Strings,
    Text,
)


def planner_wire_schema() -> dict[str, Any]:
    schema = anthropic.transform_schema(PlannerOutput)

    def explicit_properties(value: object) -> None:
        if isinstance(value, dict):
            if value.get("type") == "object" and isinstance(value.get("properties"), dict):
                value["required"] = list(value["properties"])
            for child in value.values():
                explicit_properties(child)
        elif isinstance(value, list):
            for child in value:
                explicit_properties(child)

    # Optional properties multiply compiled grammar states. Require their explicit
    # nullable/default values on the wire; preserve all original value constraints.
    # The gateway still validates replies against the original PlannerOutput.
    explicit_properties(schema)
    return schema


# This private transport has no optional keys or unions. Empty strings encode
# absent optional text; a zero-or-one array distinguishes absent counts from zero.
OptionalText = Annotated[str, Field(max_length=4000)]
OptionalShortText = Annotated[str, Field(max_length=256)]
EvidenceRef = Annotated[str, Field(min_length=1, max_length=128)]
Evidence = Annotated[tuple[EvidenceRef, ...], Field(min_length=1, max_length=128)]


class _Education(PrivateModel):
    degree: Text
    institution: Text
    years: OptionalShortText
    honors: Strings


class _Experience(PrivateModel):
    category: Literal["clinical", "research", "leadership", "service", "teaching", "work", "other"]
    title: Text
    organization: OptionalText
    timeframe: OptionalShortText
    highlights: Strings


class _Research(PrivateModel):
    publications_count: Annotated[tuple[Count, ...], Field(max_length=1)]
    presentations_count: Annotated[tuple[Count, ...], Field(max_length=1)]
    topics: Strings


class _Award(PrivateModel):
    name: Text
    year: OptionalShortText


class _Gap(PrivateModel):
    description: Text


class _TalkingPoint(PrivateModel):
    text_at: EvidenceRef
    why_at: EvidenceRef


class _Profile(PrivateModel):
    education: Annotated[tuple[_Education, ...], Field(max_length=64)]
    experiences: Annotated[tuple[_Experience, ...], Field(max_length=64)]
    research: _Research
    awards: Annotated[tuple[_Award, ...], Field(max_length=64)]
    skills_and_languages: Strings
    interests: Strings
    gaps_or_transitions: Annotated[tuple[_Gap, ...], Field(max_length=64)]
    talking_points: Annotated[tuple[_TalkingPoint, ...], Field(min_length=3, max_length=6)]


class _Fragment(PrivateModel):
    text: Text
    evidence: Evidence


class _Question(_Fragment):
    domains: Annotated[tuple[DomainId, ...], Field(max_length=8)]
    probes: Annotated[tuple[_Fragment, ...], Field(max_length=2)]


class _RedFlag(_Fragment):
    type_id: RedFlagId


class CompactPlannerOutput(PrivateModel):
    """Provider response only; never persisted, exposed or used as a reviewed profile."""

    cv_profile: _Profile
    inferred_context: Annotated[tuple[EvidenceRef, ...], Field(max_length=64)]
    cv_questions: Annotated[tuple[_Question, ...], Field(min_length=2, max_length=3)]
    red_flag: Annotated[tuple[_RedFlag, ...], Field(max_length=1)]
    excluded_identifiers: Annotated[tuple[Text, ...], Field(max_length=64)]


def compile_planner_wire(
    value: CompactPlannerOutput, *, check: Callable[[], None]
) -> tuple[dict[str, Any], dict[str, tuple[str, ...]]]:
    """Compile exact selections, never infer evidence or repair invalid references.

    The registry contains only existing selectable leaves. Talking points can
    select base facts only, making their dependency graph acyclic by construction.
    The second result keeps each proposed passage's own selections for validation
    after identifier sanitization, before parent/probe evidence unions can mask it.
    """
    profile = value.cv_profile.model_dump(mode="json", by_alias=True)
    profile.pop("talkingPoints")
    registry: dict[str, tuple[str, str]] = {}

    def register(item: object, path: str, owner: str) -> None:
        check()
        if isinstance(item, str) and item:
            registry[path] = (owner, item)
        elif isinstance(item, dict):
            for key, child in item.items():
                if key not in {"id", "category"}:
                    register(child, f"{path}/{key}", owner)
        elif isinstance(item, list):
            for index, child in enumerate(item):
                register(child, f"{path}/{index}", owner)

    for section, prefix, absent in (
        ("education", "edu", ("years",)),
        ("experiences", "exp", ("organization", "timeframe")),
        ("awards", "award", ("year",)),
        ("gapsOrTransitions", "gap", ()),
    ):
        for index, record in enumerate(profile[section]):
            check()
            record["id"] = f"{prefix}_{index}"
            for field in absent:
                if record[field] == "":
                    record[field] = None
            register(record, f"/cvProfile/{section}/{index}", record["id"])
    for field in ("publicationsCount", "presentationsCount"):
        counts = profile["research"][field]
        profile["research"][field] = counts[0] if counts else None
    for section, items, prefix in (
        ("research/topics", profile["research"]["topics"], "research_topic"),
        ("skillsAndLanguages", profile["skillsAndLanguages"], "skill"),
        ("interests", profile["interests"], "interest"),
    ):
        for index, item in enumerate(items):
            register(item, f"/cvProfile/{section}/{index}", f"{prefix}_{index}")

    base = dict(registry)
    dependencies: list[dict[str, object]] = []
    profile["talkingPoints"] = []
    for index, point in enumerate(value.cv_profile.talking_points):
        check()
        # Lookup deliberately rejects missing, non-leaf, count, identifier and
        # derived selections. There is no path interpretation or fallback.
        text_owner, text = base[point.text_at]
        why_owner, why = base[point.why_at]
        identifier = f"hook_{index}"
        record = {"id": identifier, "text": text, "why": why}
        profile["talkingPoints"].append(record)
        dependencies.append(
            {
                "derivedFactId": identifier,
                "sourceFactIds": list(dict.fromkeys((text_owner, why_owner))),
            }
        )
        register(record, f"/cvProfile/talkingPoints/{index}", identifier)

    selections: dict[str, tuple[str, ...]] = {}

    def fragment(item: _Fragment, path: str) -> dict[str, Any]:
        check()
        if len(set(item.evidence)) != len(item.evidence):
            raise ValueError("duplicate_selection")
        owners = [registry[reference][0] for reference in item.evidence]
        selections[path + "/text"] = item.evidence
        return {"text": item.text, "sourceFactIds": list(dict.fromkeys(owners))}

    questions = []
    for index, question in enumerate(value.cv_questions):
        path = f"/cvQuestions/{index}"
        result = fragment(question, path)
        probes = [
            fragment(probe, f"{path}/probes/{probe_index}")
            for probe_index, probe in enumerate(question.probes)
        ]
        result.update(id=f"cvq_{index}", domains=list(question.domains), probes=probes)
        result["sourceFactIds"] = list(
            dict.fromkeys(
                reference for part in (result, *probes) for reference in part["sourceFactIds"]
            )
        )
        questions.append(result)
    context = []
    for reference in value.inferred_context:
        check()
        owner, text = registry[reference]
        context.append({"text": text, "sourceFactIds": [owner]})
    flag = None
    if value.red_flag:
        flag = fragment(value.red_flag[0], "/redFlag")
        flag["typeId"] = value.red_flag[0].type_id
    return {
        "cvProfile": profile,
        "inferredContext": context,
        "cvQuestions": questions,
        "redFlag": flag,
        "profileDependencies": dependencies,
        "excludedIdentifiers": list(value.excluded_identifiers),
    }, selections
