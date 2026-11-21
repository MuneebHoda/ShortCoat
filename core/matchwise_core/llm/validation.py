"""Conservative evidence and identifier boundary for the existing private planner schema.

Names are recognized from the exclusion inventory and independent document hints,
including token/Unicode variants. This is not universal name recognition or a
verification of the truth of an applicant's source documents. Unsupported
paraphrases fail closed and may use the gateway's single schema-repair attempt.
"""

import json
import math
import re
import unicodedata
from collections.abc import Mapping
from contextvars import ContextVar
from time import monotonic
from typing import Any, NoReturn
from uuid import UUID

from matchwise_core.instructions import InstructionSets
from matchwise_core.schemas.cv import (
    PROFILE_MAX_BYTES,
    CvProcessingResult,
    LiveProjection,
    PlannerInput,
    PlannerOutput,
    ProcessingNotice,
    ProfileFacts,
    ReviewablePlannerOutput,
    SetupConfiguration,
    _bounded,
)

from .cv_wire_schema import CompactPlannerOutput, compile_planner_wire, prepare_compact


class PlannerValidationError(ValueError):
    """A content-free failure suitable for the gateway's bounded repair path."""

    def __init__(self) -> None:
        super().__init__("setup_planner: invalid_output")


_DEADLINE: ContextVar[float | None] = ContextVar("setup_validation_deadline", default=None)


def _check_deadline() -> None:
    deadline = _DEADLINE.get()
    if deadline is not None and monotonic() >= deadline:
        raise TimeoutError("setup_planner: deadline")


def _expired() -> NoReturn:
    try:
        raise TimeoutError("setup_planner: deadline") from None
    except TimeoutError as error:
        error.__cause__ = error.__context__ = None
        raise


def _invalid() -> NoReturn:
    try:
        raise PlannerValidationError() from None
    except PlannerValidationError as error:
        error.__cause__ = error.__context__ = None
        raise


def _tokens(value: str) -> tuple[tuple[str, int, int], ...]:
    # Keep original spans so normalization never changes content outside a name.
    _check_deadline()
    if value.isascii():
        result: list[tuple[str, int, int]] = []
        checked = 0
        for match in re.finditer(r"[A-Za-z0-9]+", value):
            if match.start() - checked >= 4096:
                _check_deadline()
                checked = match.start()
            result.append((match.group().lower(), match.start(), match.end()))
        return tuple(result)
    letters: list[str] = []
    positions: list[int] = []
    for position, character in enumerate(value):
        if position % 4096 == 0:
            _check_deadline()
        for letter in unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", character)):
            if unicodedata.category(letter) not in {"Mn", "Cf"}:
                for folded in letter.casefold():
                    letters.append(folded)
                    positions.append(position)
    normalized = "".join(letters)
    return tuple(
        (match.group(), positions[match.start()], positions[match.end() - 1] + 1)
        for match in re.finditer(r"[^\W_]+", normalized)
    )


def _words(value: str) -> tuple[str, ...]:
    chunks: list[str] = []
    _check_deadline()
    for start in range(0, len(value), 4096):
        _check_deadline()
        normalized = unicodedata.normalize(
            "NFKD", unicodedata.normalize("NFKC", value[start : start + 4096])
        ).casefold()
        if not normalized.isascii():
            normalized = "".join(
                letter for letter in normalized if unicodedata.category(letter) not in {"Mn", "Cf"}
            )
        chunks.append(normalized)
    result = tuple(re.findall(r"[^\W_]+", "".join(chunks)))
    _check_deadline()
    return result


_TITLES = frozenset({"dr", "doctor", "mr", "mrs", "ms", "mx", "prof", "professor"})
_NAME_SUFFIXES = frozenset({"md", "do", "phd", "mbbs", "mbchb", "jr", "sr", "ii", "iii", "iv"})
_HEADER_WORDS = frozenset(
    "curriculum vitae personal statement resume education experience clinical research "
    "service teaching leadership university college school institute hospital center "
    "publications presentations awards skills interests contact applicant name candidate".split()
)


def _name_hints(source: PlannerInput) -> tuple[str, ...]:
    hints: list[str] = []
    for document in (source.cv_text, source.personal_statement_text):
        _check_deadline()
        if not document:
            continue
        lines = [line.strip() for line in document.splitlines() if line.strip()]
        if lines:
            first = "".join(
                character
                for character in unicodedata.normalize("NFKC", lines[0])
                if unicodedata.category(character) != "Cf"
            )
            words = first.split()
            if (
                2 <= len(words) <= 4
                and all(word[0].isupper() for word in words)
                and all(
                    word.replace("-", "").replace("'", "").replace(".", "").isalpha()
                    for word in words
                )
                and not _HEADER_WORDS.intersection(_words(first))
            ):
                hints.append(first)
        # Only explicit name introductions, never an arbitrary capitalized phrase.
        for match in re.finditer(
            r"(?i:\bmy name is\s+|\b(?:name|applicant|candidate)\s*:\s*)"
            r"([^\n.!?]{1,256})",
            document,
        ):
            _check_deadline()
            parts: list[str] = []
            introduction = "".join(
                character
                for character in unicodedata.normalize("NFKC", match.group(1))
                if unicodedata.category(character) != "Cf"
            )
            for part in introduction.split():
                if (
                    len(parts) == 4
                    or not part[0].isupper()
                    or not part.replace("-", "").replace("'", "").isalpha()
                ):
                    break
                parts.append(part)
            name = " ".join(parts)
            if len(parts) >= 2 and not _HEADER_WORDS.intersection(_words(name)):
                hints.append(name)
    return tuple(dict.fromkeys(hints))


def _aliases(identifiers: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    aliases: set[tuple[str, ...]] = set()
    for identifier in identifiers:
        words = _words(identifier)
        if (
            not words
            or not all(word.isalpha() for word in words)
            or any(character in identifier for character in "@/:")
            or _QUALIFIERS.intersection(words)
        ):
            continue
        aliases.add(words)
        name = tuple(word for word in words if word not in _TITLES)
        while name and name[-1] in _NAME_SUFFIXES:
            name = name[:-1]
        if 2 <= len(name) <= 5 and all(word.isalpha() for word in name):
            first, last = name[0], name[-1]
            aliases.update({name, (first, last), (first[0], last)})
            # Conservative privacy tradeoff: a known person's standalone name may
            # also name an institution. Such occurrences are redacted as well.
            aliases.update((word,) for word in (first, last) if len(word) >= 3)
            aliases.update((title, last) for title in _TITLES)
            aliases.update((title, first[0], last) for title in _TITLES)
            aliases.update((title, *name) for title in _TITLES)
    return tuple(sorted(aliases, key=lambda item: (-len(item), item)))


def _redact(value: str, aliases: tuple[tuple[str, ...], ...]) -> str:
    if not aliases:
        return value
    tokens = _tokens(value)
    by_first: dict[str, list[tuple[str, ...]]] = {}
    for alias in aliases:
        by_first.setdefault(alias[0], []).append(alias)
    spans: list[tuple[int, int]] = []
    position = 0
    while position < len(tokens):
        _check_deadline()
        for alias in by_first.get(tokens[position][0], ()):
            if tuple(word for word, _, _ in tokens[position : position + len(alias)]) == alias:
                spans.append((tokens[position][1], tokens[position + len(alias) - 1][2]))
                position += len(alias)
                break
        else:
            position += 1
    chunks: list[str] = []
    position = 0
    for start, end in spans:
        chunks.extend((value[position:start], "[redacted]"))
        position = end
    chunks.append(value[position:])
    return "".join(chunks)


def _redact_output(value: object, aliases: tuple[tuple[str, ...], ...], key: str = "") -> object:
    _check_deadline()
    if key in {
        "excludedIdentifiers",
        "excluded_identifiers",
        "domains",
        "typeId",
        "type_id",
        "templateRef",
        "template_ref",
    }:
        # Enum/protocol metadata is validated separately and cannot be a name
        # occurrence just because an applicant's surname matches an approved ID.
        return value
    if isinstance(value, str):
        redacted = _redact(value, aliases)
        if key in {
            "id",
            "derivedFactId",
            "derived_fact_id",
            "sourceFactIds",
            "source_fact_ids",
            "evidence",
            "textAt",
            "whyAt",
            "probeRef",
        }:
            if redacted != value:
                raise ValueError("identifier_reference")
            return value
        return redacted
    if isinstance(value, list):
        return [_redact_output(item, aliases, key) for item in value]
    if isinstance(value, dict):
        return {name: _redact_output(item, aliases, name) for name, item in value.items()}
    return value


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_key")
        result[key] = value
    return result


def _content(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, int):
        return (str(value),)
    if isinstance(value, Mapping):
        return tuple(
            text
            for key, item in value.items()
            if key not in {"id", "category"}
            for text in _content(item)
        )
    if isinstance(value, (tuple, list)):
        return tuple(text for item in value for text in _content(item))
    return ()


_QUESTION_PREFIXES = tuple(
    _words(prefix)
    for prefix in (
        "",
        "tell me about",
        "describe",
        "discuss",
        "reflect on",
        "share your perspective on",
        "what did you learn from",
        "how would you approach",
    )
)
_QUALIFIERS = frozenset(
    "no not never none without observed shadowed assisted simulated fictional hypothetical "
    "plans planned planning intend intends intention hope hoped aspire aspiration "
    "would might could declined forbidden prohibited prevented denied refused unable failed "
    "didn don doesn wasn weren isn aren hasn hadn couldn wouldn shouldn won "
    "watched helped supported exposure observer learner student supervised potential "
    "aspiring if cannot".split()
)


def _normalized(value: str) -> str:
    return " " + " ".join(_words(value)) + " "


def _grounded(text: str, support: tuple[str, ...]) -> None:
    # A bag of supported words can reverse a claim ("observed" -> "performed").
    # Accept complete evidence phrases with a small neutral question wrapper.
    words = _words(text)
    for phrase in support:
        evidence = _words(phrase)
        for prefix in _QUESTION_PREFIXES:
            if words == prefix + evidence or words == prefix + evidence + ("experience",):
                return
    raise ValueError("unsupported_fact")


def _atomic_supported(content: str, clauses: tuple[tuple[str, frozenset[str]], ...]) -> bool:
    words = _words(content)
    if not words or not set(words) - {"redacted"}:
        return False
    needle, allowed = " " + " ".join(words) + " ", set(words)
    for index, (clause, qualifiers) in enumerate(clauses):
        if index % 128 == 0:
            _check_deadline()
        if needle in clause and not qualifiers - allowed:
            return True
    return False


def _record_supported(contents: tuple[str, ...], records: tuple[str, ...]) -> bool:
    needles = tuple(_normalized(content) for content in contents)
    for index, record in enumerate(records):
        if index % 128 == 0:
            _check_deadline()
        if all(needle in record for needle in needles):
            return True
    return False


def _source_support(
    source: PlannerInput,
) -> tuple[tuple[str, ...], tuple[tuple[str, frozenset[str]], ...], tuple[str, ...]]:
    texts = tuple(text for text in (source.cv_text, source.personal_statement_text) if text)
    documents = tuple(_normalized(text) for text in texts)
    clauses = tuple(
        (_normalized(clause), _QUALIFIERS.intersection(_words(clause)))
        for text in texts
        for clause in re.split(r"[;.!?\n]", text)
        if clause.strip()
    )
    records = tuple(_normalized(record) for text in texts for record in re.split(r"\n\s*\n", text))
    return documents, clauses, records


def _validate_base_fact(
    identifier: str,
    contents: tuple[str, ...],
    documents: tuple[str, ...],
    clauses: tuple[tuple[str, frozenset[str]], ...],
    records: tuple[str, ...],
) -> None:
    for content in contents:
        if not _atomic_supported(content, clauses):
            raise ValueError("unsupported_fact")
    if len(contents) > 1 and not _record_supported(contents, records):
        raise ValueError("inconsistent_record")
    if identifier in {"research_publications_count", "research_presentations_count"}:
        label = "publications" if "publications" in identifier else "presentations"
        count = contents[0]
        if not any(
            f" {count} {label} " in document
            or f" {label} {count} " in document
            or f" {label} count {count} " in document
            for document in documents
        ):
            raise ValueError("unsupported_count")


def _validate_facts(
    output: ReviewablePlannerOutput,
    source: PlannerInput,
    rendered: frozenset[str] = frozenset(),
    *,
    require_ready: bool = True,
) -> None:
    profile = output.cv_profile
    documents, clauses, records = _source_support(source)
    if profile is None:
        if output.fragments or output.profile_dependencies:
            raise ValueError("unexpected_context")
        if documents:
            raise ValueError("missing_profile")
        return
    if not documents or (require_ready and not 2 <= len(output.cv_questions) <= 3):
        raise ValueError("missing_planner_result")
    for experience in profile.experiences:
        content_words = {
            word
            for content in _content(experience.model_dump(mode="python"))
            for word in _words(content)
        }
        if experience.category != "other" and experience.category not in content_words:
            raise ValueError("unsupported_category")
    facts = ProfileFacts.build(profile, UUID(int=0))
    values = profile.model_dump(mode="python")
    dependencies = {
        item.derived_fact_id: item.source_fact_ids for item in output.profile_dependencies
    }
    contents: dict[str, tuple[str, ...]] = {}
    for fact in facts.entries:
        value: object = values
        for part in fact.path:
            if isinstance(value, dict) and isinstance(part, str):
                value = value[part]
            elif isinstance(value, (list, tuple)) and isinstance(part, int):
                value = value[part]
            else:
                raise ValueError("invalid_fact")
        contents[fact.id] = _content(value)
        if fact.id in dependencies:
            continue
        _validate_base_fact(fact.id, contents[fact.id], documents, clauses, records)

    supported: dict[str, tuple[str, ...]] = {}

    def support(identifier: str) -> tuple[str, ...]:
        if identifier in supported:
            return supported[identifier]
        if identifier in dependencies:
            phrases = tuple(
                dict.fromkeys(
                    phrase
                    for source_id in dependencies[identifier]
                    for phrase in support(source_id)
                )
            )
        else:
            phrases = contents[identifier]
            if identifier.startswith("research_"):
                phrases += ("Research",)
        supported[identifier] = phrases
        return phrases

    for identifier, references in dependencies.items():
        allowed = tuple(phrase for reference in references for phrase in support(reference))
        for text in contents[identifier]:
            _grounded(text, allowed)
    for fragment in output.fragments:
        allowed = tuple(
            phrase for reference in fragment.source_fact_ids for phrase in support(reference)
        )
        # The compact compiler renders only approved fixed language around exact
        # selected facts. Those facts still pass the source/qualifier/record
        # checks above and all original provenance validators. Legacy free prose
        # retains the conservative phrase guard; a valid reference is no waiver.
        if fragment.text not in rendered:
            _grounded(fragment.text, allowed)


def _runtime_metadata(
    output: ReviewablePlannerOutput, source: PlannerInput, instructions: InstructionSets | None
) -> None:
    configuration = source.configuration
    has_metadata = any(
        question.id is not None
        or question.template_ref is not None
        or question.domains
        or question.probes
        for question in output.cv_questions
    ) or (output.red_flag is not None and output.red_flag.type_id is not None)
    if instructions is None:
        if configuration is not None or has_metadata:
            raise ValueError("missing_setup_contract")
        return
    if (
        configuration is not None
        and configuration.specialty not in instructions.enabled_specialty_ids
    ):
        raise ValueError("missing_setup_contract")
    domains = {
        domain.id
        for specialty, pack in instructions.specialties.items()
        if configuration is None or specialty == configuration.specialty
        for domain in pack.domains.domains
    }
    red_flags = {
        item.id for item in instructions.core.cv_question_templates.red_flag_protocol.types
    }
    reserved_ids = (
        {
            item.id
            for specialty in instructions.specialties.values()
            for item in specialty.questions.questions
        }
        | {item.id for item in instructions.core.optional_items.items}
        | red_flags
    )
    reserved_ids.update(item.id for item in instructions.core.cv_question_templates.templates)
    template_domains = {
        item.id: item.scored_as for item in instructions.core.cv_question_templates.templates
    }
    template_domains.update(
        {
            f"/img_usce_verification/{index}": ("APP",)
            for index, _ in enumerate(instructions.core.cv_question_templates.img_usce_verification)
        }
    )
    for question in output.cv_questions:
        if (
            question.id in reserved_ids
            or (
                question.template_ref is not None
                and (
                    question.template_ref not in template_domains
                    or question.domains != template_domains[question.template_ref]
                )
            )
            or (
                question.id is not None
                and (
                    re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", question.id) is None
                    or question.id.startswith("RF-")
                )
            )
            or not set(question.domains) <= domains
            or (
                configuration is not None
                and (
                    question.id is None
                    or (
                        not question.domains
                        and not any(
                            template.id == question.template_ref and not template.scored_as
                            for template in instructions.core.cv_question_templates.templates
                        )
                    )
                    or not 1 <= len(question.probes) <= 2
                )
            )
        ):
            raise ValueError("incomplete_question_metadata")
    if (
        output.red_flag is not None
        and (configuration is not None or output.red_flag.type_id is not None)
        and output.red_flag.type_id not in red_flags
    ):
        raise ValueError("invalid_red_flag_type")


def _validate(
    raw: str,
    source: PlannerInput,
    instructions: InstructionSets | None,
    *,
    rendered: frozenset[str] = frozenset(),
) -> PlannerOutput:
    if type(raw) is not str or len(raw.encode("utf-8")) > PROFILE_MAX_BYTES:
        raise ValueError("invalid_size")
    if any(
        len(text.encode("utf-8")) > PROFILE_MAX_BYTES
        for text in (source.cv_text, source.personal_statement_text)
        if text
    ):
        raise ValueError("invalid_size")
    values = json.loads(raw, object_pairs_hook=_pairs)
    if not isinstance(values, dict):
        raise ValueError("invalid_shape")
    inventory = values.get("excludedIdentifiers", values.get("excluded_identifiers"))
    if (
        type(inventory) is not list
        or len(inventory) > 64
        or any(type(item) is not str or not item.strip() or len(item) > 256 for item in inventory)
    ):
        raise ValueError("invalid_identifier_inventory")
    identifiers = tuple(dict.fromkeys((*inventory, *_name_hints(source))))
    if len(identifiers) > 64:
        raise ValueError("invalid_identifier_inventory")
    aliases = _aliases(identifiers)
    sanitized = _redact_output(values, aliases)
    output = PlannerOutput.parse(sanitized)
    # Run the existing contact validators on canonical text as well. This copy
    # cannot change returned content or stable IDs, only reject obfuscated PII.
    PlannerOutput.parse(_canonical_contacts(output.model_dump(mode="json", by_alias=True)))
    sanitized_source = PlannerInput(
        cv_text=_redact(source.cv_text, aliases) if source.cv_text is not None else None,
        personal_statement_text=_redact(source.personal_statement_text, aliases)
        if source.personal_statement_text is not None
        else None,
        configuration=source.configuration,
    )
    _validate_facts(
        output, sanitized_source, frozenset(_redact(text, aliases) for text in rendered)
    )
    _runtime_metadata(output, source, instructions)
    return output


def _canonical_contacts(value: object) -> object:
    _check_deadline()
    if isinstance(value, str):
        normalized = unicodedata.normalize("NFKC", value)
        return "".join(
            character for character in normalized if unicodedata.category(character) != "Cf"
        )
    if isinstance(value, dict):
        return {key: _canonical_contacts(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_canonical_contacts(item) for item in value]
    return value


def _validate_compact(
    raw: str, source: PlannerInput, instructions: InstructionSets | None
) -> PlannerOutput:
    if instructions is None:
        raise ValueError("missing_setup_contract")
    candidate, rendered = compile_planner_wire(
        CompactPlannerOutput.parse(raw),
        instructions=instructions,
        configuration=source.configuration,
        personal_statement=source.personal_statement_text,
        check=_check_deadline,
    )
    return _validate(
        json.dumps(candidate, ensure_ascii=False), source, instructions, rendered=rendered
    )


def readiness_issues(
    projection: LiveProjection, configuration: SetupConfiguration | None
) -> tuple[ProcessingNotice, ...]:
    """Admission checks apply to the current projection, including after removal."""
    profile = projection.cv_profile
    if profile is None:
        return ()  # Explicit existing no-document workflow, never a partial fallback.
    issues: list[ProcessingNotice] = []
    if not 3 <= len(profile.talking_points) <= 6:
        issues.append("talking_points_missing")
    if not 2 <= len(projection.cv_questions) <= 3:
        issues.append("questions_missing")
    has_usce = any(
        item.category == "clinical"
        and any(
            marker in str(item.model_dump()).casefold()
            for marker in ("u.s.", "united states", "usce")
        )
        and not re.search(
            r"\b(no|not|never|without|planned)\b", str(item.model_dump()), re.IGNORECASE
        )
        for item in profile.experiences
    )
    if configuration is not None and configuration.applicant_type == "img" and has_usce:
        if (
            sum(
                (item.template_ref or "").startswith("/img_usce_verification/")
                for item in projection.cv_questions
            )
            != 1
        ):
            issues.append("img_verification_missing")
    return tuple(issues)


def _process_compact(
    raw: str, source: PlannerInput, instructions: InstructionSets
) -> CvProcessingResult:
    if type(raw) is not str or len(raw.encode("utf-8")) > PROFILE_MAX_BYTES:
        raise ValueError("invalid_size")
    if any(
        len(text.encode("utf-8")) > PROFILE_MAX_BYTES
        for text in (source.cv_text, source.personal_statement_text)
        if text
    ):
        raise ValueError("invalid_size")

    def invalid_constant(_: str) -> NoReturn:
        raise ValueError("invalid_json_constant")

    values = json.loads(raw, object_pairs_hook=_pairs, parse_constant=invalid_constant)
    _bounded(values)
    if type(values) is not dict:
        raise ValueError("invalid_shape")
    inventory = values.get("excludedIdentifiers")
    if (
        type(inventory) is not list
        or len(inventory) > 64
        or any(type(item) is not str or not item.strip() or len(item) > 256 for item in inventory)
    ):
        raise ValueError("invalid_identifier_inventory")
    identifiers = tuple(dict.fromkeys((*inventory, *_name_hints(source))))
    if len(identifiers) > 64:
        raise ValueError("invalid_identifier_inventory")
    aliases = _aliases(identifiers)
    values = _redact_output(values, aliases)
    assert isinstance(values, dict)
    sanitized_source = PlannerInput(
        cv_text=_redact(source.cv_text, aliases) if source.cv_text is not None else None,
        personal_statement_text=_redact(source.personal_statement_text, aliases)
        if source.personal_statement_text is not None
        else None,
        configuration=source.configuration,
    )
    documents, clauses, records = _source_support(sanitized_source)

    def grounded(section: str, record: dict[str, Any]) -> None:
        contents = tuple(text for text in _content(record) if text)
        if (
            section == "experiences"
            and record["category"] != "other"
            and record["category"] not in {word for text in contents for word in _words(text)}
        ):
            raise ValueError("unsupported_category")
        identifier = {
            "publicationsCount": "research_publications_count",
            "presentationsCount": "research_presentations_count",
        }.get(section, section)
        _validate_base_fact(identifier, contents, documents, clauses, records)

    notices: list[ProcessingNotice] = []
    compact, paths = prepare_compact(
        values, grounded=grounded, check=_check_deadline, notices=notices
    )
    candidate, rendered = compile_planner_wire(
        compact,
        instructions=instructions,
        configuration=source.configuration,
        personal_statement=sanitized_source.personal_statement_text,
        check=_check_deadline,
        partial=True,
        source_paths=paths,
        notices=notices,
    )
    output = ReviewablePlannerOutput.parse(candidate)
    ReviewablePlannerOutput.parse(
        _canonical_contacts(output.model_dump(mode="json", by_alias=True))
    )
    _validate_facts(output, sanitized_source, rendered, require_ready=False)
    _runtime_metadata(output, source, instructions)
    facts = ProfileFacts.build(output.cv_profile, UUID(int=0))
    if not any(not entry.id.startswith("hook_") for entry in facts.entries):
        raise ValueError("no_trustworthy_facts")
    issues = readiness_issues(facts.project((), output), source.configuration)
    notices.extend(issues)
    incomplete = bool(issues) or "red_flag_unresolved" in notices
    if not incomplete:
        # COMPLETE still traverses the unchanged strict schema, privacy, grounding
        # and runtime validation path. An omission is never a validation waiver.
        output = _validate(
            json.dumps(candidate, ensure_ascii=False), source, instructions, rendered=rendered
        )
    return CvProcessingResult(
        output, "PARTIAL" if incomplete else "COMPLETE", tuple(dict.fromkeys(notices))
    )


def process_planner(
    raw: str,
    source: PlannerInput,
    *,
    deadline: float,
    instructions: InstructionSets,
) -> CvProcessingResult:
    """One private transaction; failures expose no applicant-bearing exception frames."""
    token = _DEADLINE.set(deadline)
    result = None
    timed_out = False
    try:
        if (
            type(deadline) is not float
            or not math.isfinite(deadline)
            or type(source) is not PlannerInput
        ):
            raise ValueError("invalid_contract")
        _check_deadline()
        result = _process_compact(raw, source, instructions)
        _check_deadline()
    except TimeoutError:
        timed_out = True
        result = None
    except Exception:
        result = None
    finally:
        _DEADLINE.reset(token)
        raw, source = "", PlannerInput()
    if result is None:
        if timed_out:
            _expired()
        _invalid()
    return result


def validate_planner(
    raw: str,
    source: PlannerInput,
    *,
    deadline: float | None = None,
    instructions: InstructionSets | None = None,
    compact: bool = False,
) -> PlannerOutput:
    """Redact recognized names, then validate schema, provenance and source support.

    Original documents are never modified and remain separate evaluator inputs.
    """
    failed = timed_out = False
    result: PlannerOutput | None = None
    token = _DEADLINE.set(deadline)
    try:
        if deadline is not None and (type(deadline) is not float or not math.isfinite(deadline)):
            raise ValueError("invalid_deadline")
        _check_deadline()
        if type(source) is not PlannerInput:
            raise ValueError("invalid_input")
        if type(compact) is not bool:
            raise ValueError("invalid_contract")
        result = (_validate_compact if compact else _validate)(raw, source, instructions)
        _check_deadline()
    except TimeoutError:
        failed = timed_out = True
    except Exception:
        failed = True
    finally:
        _DEADLINE.reset(token)
    if failed:
        # A retained error's frames must not retain provider or applicant content.
        raw, source = "", PlannerInput()
        result = None
        if timed_out:
            _expired()
        _invalid()
    assert result is not None
    return result
