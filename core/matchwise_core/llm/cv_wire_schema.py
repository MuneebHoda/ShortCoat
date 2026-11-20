"""Private compact planner transport and deterministic evidence compilation."""

import re
from collections.abc import Callable
from string import Formatter
from typing import Annotated, Any, Literal

import anthropic
from pydantic import Field

from matchwise_core.instructions import InstructionSets
from matchwise_core.instructions.models import RedFlagId
from matchwise_core.schemas.cv import (
    Count,
    PlannerOutput,
    PrivateModel,
    SetupConfiguration,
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


# Every transport key is required. Empty text/count arrays retain the existing
# absence conventions; redFlag uses the faculty contract's explicit null.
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
    talking_points: Annotated[tuple[_TalkingPoint, ...], Field(max_length=6)]


class _Selection(PrivateModel):
    evidence: Evidence


class _Probe(_Selection):
    probe_ref: EvidenceRef


class _Question(_Selection):
    template_ref: EvidenceRef
    bindings: Annotated[dict[str, EvidenceRef], Field(max_length=8)]
    probes: Annotated[tuple[_Probe, ...], Field(min_length=1, max_length=2)]


class _RedFlag(_Selection):
    type_id: RedFlagId
    bindings: Annotated[dict[str, EvidenceRef], Field(max_length=8)]


class _Context(_Selection):
    kind: Literal["interests", "region", "mission", "career"]


# Approved qualified interpretations, never facts or scoring evidence. The
# complete selected phrases explain the basis without inventing a destination,
# specialty, commitment or motivation.
CONTEXT_FORMS = {
    "interests": "Possible interest to explore (inference), based on: {basis}. "
    "Ask what this means to the applicant in a fit follow-up.",
    "region": "Possible regional or city tie (inference), based on: {basis}. "
    "Confirm the location and its significance in a fit follow-up.",
    "mission": "Possible service or mission fit (inference), based on: {basis}. "
    "Confirm motivation and significance in a fit follow-up.",
    "career": "Possible career direction (inference), based on: {basis}. "
    "Confirm the applicant's intended direction in a fit follow-up.",
}


class CompactPlannerOutput(PrivateModel):
    """Provider response only; never persisted, exposed or used as a reviewed profile."""

    outcome: Literal["ready", "insufficientEvidence"]
    cv_profile: _Profile
    inferred_context: Annotated[tuple[_Context, ...], Field(max_length=64)]
    cv_questions: Annotated[tuple[_Question, ...], Field(max_length=3)]
    red_flag: _RedFlag | None
    excluded_identifiers: Annotated[tuple[Text, ...], Field(max_length=64)]


def compile_planner_wire(
    value: CompactPlannerOutput,
    *,
    instructions: InstructionSets,
    configuration: SetupConfiguration | None,
    personal_statement: str | None,
    check: Callable[[], None],
) -> tuple[dict[str, Any], frozenset[str]]:
    """Compile exact selections, never infer evidence or repair invalid references.

    The registry contains only existing selectable leaves. Talking points can
    select base facts only, making their dependency graph acyclic by construction.
    All non-factual wording comes from the approved catalog or context forms.
    Bindings must belong to the passage's own explicit evidence selections.
    """
    if value.outcome != "ready" or not 2 <= len(value.cv_questions) <= 3:
        raise ValueError("insufficient_evidence")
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
    hooks: set[tuple[str, str]] = set()
    for index, point in enumerate(value.cv_profile.talking_points):
        check()
        # Lookup deliberately rejects missing, non-leaf, count, identifier and
        # derived selections. There is no path interpretation or fallback.
        text_owner, text = base[point.text_at]
        why_owner, why = base[point.why_at]
        if (text, why) in hooks:
            raise ValueError("duplicate_hook")
        hooks.add((text, why))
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

    catalog = instructions.core.cv_question_templates
    templates = {item.id: (index, item) for index, item in enumerate(catalog.templates)}
    specialty = configuration.specialty if configuration else "internal-medicine"
    defaults = instructions.specialties[specialty].pack.default_probes["G"]
    has_usce = any(
        record["category"] == "clinical"
        and any(marker in str(record).casefold() for marker in ("u.s.", "united states", "usce"))
        and not re.search(r"\b(no|not|never|without|planned)\b", str(record), re.IGNORECASE)
        for record in profile["experiences"]
    )

    def owners(item: _Selection) -> list[str]:
        check()
        if len(set(item.evidence)) != len(item.evidence):
            raise ValueError("duplicate_selection")
        return list(dict.fromkeys(registry[reference][0] for reference in item.evidence))

    def origin(reference: str) -> str:
        if reference.startswith("/cvProfile/talkingPoints/"):
            parts = reference.split("/")
            point = value.cv_profile.talking_points[int(parts[3])]
            return point.text_at if parts[4] == "text" else point.why_at
        return reference

    def experience(reference: str, category: str) -> bool:
        parts = origin(reference).split("/")
        return (
            len(parts) >= 5
            and parts[2] == "experiences"
            and profile["experiences"][int(parts[3])]["category"] == category
        )

    def eligible(field: str, ref: str) -> bool:
        path = origin(ref)
        # Fixed wording must not turn an observed/planned/negated activity into
        # an assertion that the applicant performed it or found it meaningful.
        if field in {"teaching", "leadership", "meaningful_experiences"} and re.search(
            r"\b(no|not|never|without|observed|shadowed|simulated|hypothetical|planned|hope)\b",
            registry[ref][1],
            re.IGNORECASE,
        ):
            return False
        if field in {"leadership", "teaching"}:
            return experience(ref, field)
        if field == "path":
            return experience(ref, "clinical") and any(
                marker in registry[ref][1].casefold()
                for marker in ("u.s.", "united states", "usce")
            )
        prefixes = {
            "education": "/cvProfile/education/",
            "career_goals": "/cvProfile/interests/",
            "languages": "/cvProfile/skillsAndLanguages/",
            "interests": "/cvProfile/interests/",
            "awards": "/cvProfile/awards/",
        }
        if field in prefixes:
            return path.startswith(prefixes[field])
        if field == "research_publications":
            return path.startswith("/cvProfile/research/topics/") or experience(ref, "research")
        if field == "meaningful_experiences":
            return "meaningful" in registry[ref][1].casefold()
        if field == "personal_statement":
            phrase = " ".join(registry[ref][1].split()).casefold()
            return (
                "patient" in phrase
                and personal_statement is not None
                and phrase in " ".join(personal_statement.split()).casefold()
            )
        return field == "any"

    def render(pattern: str, bindings: dict[str, str], item: _Selection) -> str:
        owners(item)
        fields = {name for _, name, _, _ in Formatter().parse(pattern) if name is not None}
        if fields != set(bindings) or not set(bindings.values()) <= set(item.evidence):
            raise ValueError("invalid_bindings")
        return pattern.format_map({key: registry[ref][1] for key, ref in bindings.items()})

    rendered: set[str] = set()

    def fragment(text: str, item: _Selection) -> dict[str, Any]:
        rendered.add(text)
        return {"text": text, "sourceFactIds": owners(item)}

    questions: list[dict[str, Any]] = []
    seen: set[str] = set()
    img_questions = 0
    for question in value.cv_questions:
        check()
        owners(question)
        if question.template_ref in templates:
            template_index, template = templates[question.template_ref]
            if template.id == "CVT-PATH" and not has_usce:
                raise ValueError("unsupported_usce")
            if not any(eligible(template.field, ref) for ref in question.evidence) or not all(
                eligible(template.field, ref) for ref in question.bindings.values()
            ):
                raise ValueError("unsupported_template")
            if template.field == "research_publications":
                research = [
                    i
                    for i, record in enumerate(profile["experiences"])
                    if record["category"] == "research"
                ]
                many = len(research) >= 5 or len(profile["research"]["topics"]) >= 5
                if many and (
                    template.id != "CVT-RESEARCH-MULTI"
                    or any(
                        origin(ref) == "/cvProfile/research/topics/0"
                        or (
                            research
                            and origin(ref).startswith(f"/cvProfile/experiences/{research[0]}/")
                        )
                        for ref in question.bindings.values()
                    )
                ):
                    raise ValueError("first_research_item")
            pattern, domains = template.question, list(template.scored_as)
            probe_catalog = {
                f"/templates/{template_index}/probes/{i}": text
                for i, text in enumerate(template.probes)
            }
        else:
            img_catalog = {
                f"/img_usce_verification/{i}": text
                for i, text in enumerate(catalog.img_usce_verification)
                if "{site}" in text
            }
            if (
                configuration is None
                or configuration.applicant_type != "img"
                or question.template_ref not in img_catalog
            ):
                raise ValueError("unknown_template")
            site = question.bindings.get("site", "")
            if not site.endswith("/organization") or not experience(site, "clinical"):
                raise ValueError("unsupported_usce")
            site_record = origin(site).rsplit("/", 1)[0] + "/"
            site_evidence = " ".join(
                registry[ref][1] for ref in question.evidence if origin(ref).startswith(site_record)
            )
            if re.search(r"\b(no|not|never|without|planned)\b", site_evidence, re.IGNORECASE):
                raise ValueError("unsupported_usce")
            if not any(
                origin(ref).startswith(site_record)
                and any(
                    marker in registry[ref][1].casefold()
                    for marker in ("u.s.", "united states", "usce")
                )
                for ref in question.evidence
            ):
                raise ValueError("unsupported_usce")
            if not has_usce:
                raise ValueError("unsupported_usce")
            img_questions += 1
            pattern, domains, probe_catalog = img_catalog[question.template_ref], ["APP"], {}
        text = render(pattern, question.bindings, question)
        normalized = " ".join(text.split()).casefold()
        if normalized in seen:
            raise ValueError("duplicate_question")
        seen.add(normalized)
        if not probe_catalog:
            probe_catalog = {
                f"/defaultProbes/{specialty}/G/{i}": text for i, text in enumerate(defaults)
            }
        probes = []
        probe_refs: set[str] = set()
        for probe in question.probes:
            if probe.probe_ref in probe_refs:
                raise ValueError("duplicate_probe")
            probe_refs.add(probe.probe_ref)
            probes.append(fragment(probe_catalog[probe.probe_ref], probe))
        result = fragment(text, question)
        result.update(
            id=f"cvq_{len(questions)}",
            templateRef=question.template_ref,
            domains=domains,
            probes=probes,
        )
        result["sourceFactIds"] = list(
            dict.fromkeys(
                [
                    *result["sourceFactIds"],
                    *(ref for probe in probes for ref in probe["sourceFactIds"]),
                ]
            )
        )
        questions.append(result)
    if configuration and configuration.applicant_type == "img" and has_usce and img_questions != 1:
        raise ValueError("missing_usce_question")
    context = []
    for item in value.inferred_context:
        owners(item)
        if any(ref not in base for ref in item.evidence):
            raise ValueError("invalid_context_evidence")
        if item.kind == "mission" and not all(
            experience(ref, "service")
            or any(word in base[ref][1].casefold() for word in ("rural", "underserved"))
            for ref in item.evidence
        ):
            raise ValueError("unsupported_context")
        if item.kind == "region" and not all(
            ref.endswith(("/institution", "/organization"))
            or ref.startswith("/cvProfile/interests/")
            for ref in item.evidence
        ):
            raise ValueError("unsupported_context")
        if item.kind in {"interests", "career"} and not all(
            eligible("interests", ref) or eligible("research_publications", ref)
            for ref in item.evidence
        ):
            raise ValueError("unsupported_context")
        text = CONTEXT_FORMS[item.kind].format(
            basis="; ".join(f"“{base[ref][1]}”" for ref in item.evidence)
        )
        context.append(fragment(text, item))
    flag = None
    if value.red_flag is not None:
        item = value.red_flag
        owners(item)
        evidence = " ".join(registry[ref][1].casefold() for ref in item.evidence)
        assertions = [
            evidence,
            *(
                " ".join(
                    registry[ref][1].casefold()
                    for ref in item.evidence
                    if registry[ref][0] == registry[binding][0]
                )
                for binding in item.bindings.values()
            ),
        ]
        for evidence in assertions:
            check()
            # These negatives explicitly establish their approved types. Other
            # negations must not become positive allegations through fixed wording.
            asserted = evidence
            if item.type_id == "RF-THIN-SCHOLARSHIP":
                asserted = asserted.replace("no research", "")
            if item.type_id == "RF-UNMATCHED":
                asserted = asserted.replace("did not match", "")
            if re.search(r"\b(no|not|never|without)\b", asserted):
                raise ValueError("unsupported_red_flag")
            if any(
                word in evidence
                for word in (
                    "medical leave",
                    "mental health",
                    "pregnan",
                    "disab",
                    "religio",
                    "marital",
                )
            ):
                raise ValueError("protected_red_flag")
            triggers = {
                "RF-GAP": re.search(r"\bgaps?\b", evidence) is not None,
                "RF-EXAM-FAIL": "fail" in evidence
                and any(word in evidence for word in ("exam", "step", "comlex")),
                "RF-LOW-SCORE": "low" in evidence and "score" in evidence,
                "RF-REPEAT-ROTATION": "repeat" in evidence and "rotation" in evidence,
                "RF-SWITCH": "switch" in evidence or "reapplicant" in evidence,
                "RF-LEFT-POSITION": "dismiss" in evidence or "left" in evidence,
                "RF-THIN-SCHOLARSHIP": "no research" in evidence or "few electives" in evidence,
                "RF-UNMATCHED": "unmatched" in evidence or "did not match" in evidence,
            }
            if not triggers.get(item.type_id, False):
                raise ValueError("unsupported_red_flag")
        pattern = next(
            flag.question for flag in catalog.red_flag_protocol.types if flag.id == item.type_id
        )
        flag = fragment(render(pattern, item.bindings, item), item)
        flag["typeId"] = item.type_id
    return {
        "cvProfile": profile,
        "inferredContext": context,
        "cvQuestions": questions,
        "redFlag": flag,
        "profileDependencies": dependencies,
        "excludedIdentifiers": list(value.excluded_identifiers),
    }, frozenset(rendered)
