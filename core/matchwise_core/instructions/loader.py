"""Read and validate a server-only instruction snapshot without content diagnostics."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from re import fullmatch
from types import MappingProxyType
from typing import Literal

import yaml
from pydantic import BaseModel, ValidationError
from yaml.nodes import MappingNode, Node

from . import models

DEVELOPMENT_SPECIALTIES = ("internal-medicine",)
# Owner decision D2 (docs/DECISIONS.md, 2026-11-12): production enables exactly
# Internal Medicine until an owner-approved General Surgery pack exists (#24).
PRODUCTION_SPECIALTIES = ("internal-medicine",)
_DOCUMENTATION = {"README.md", "AGENTS.md"}
_DOMAIN_IDS = {"COMM", "PROF", "TEAM", "SELF", "REAS", "LEAD", "FIT", "APP"}
_REQUIRED_DOMAINS = ("PROF", "TEAM", "SELF", "REAS", "LEAD")
_SAFE_FIELDS = (
    {
        name
        for value in vars(models).values()
        if isinstance(value, type) and issubclass(value, BaseModel)
        for name, field in value.model_fields.items()
        for name in (name, field.alias or name)
    }
    | _DOMAIN_IDS
    | {"yaml", "1", "2", "3", "4", "5", "15", "30", "G", "B", "S"}
)


class InstructionLoadError(ValueError):
    """A stable, content-free file/field error safe for startup diagnostics."""

    def __init__(self, file: str, field: str, code: str) -> None:
        self.file = file
        self.field = field
        self.code = code
        super().__init__(f"{file}: {field}: {code}")


class _DuplicateKeyError(ValueError):
    def __init__(self, key: object) -> None:
        self.key = key
        super().__init__("duplicate YAML key")


class _UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node: Node, deep: bool = False) -> dict[object, object]:
        if not isinstance(node, MappingNode):
            raise ValueError("invalid mapping")
        self.flatten_mapping(node)
        result: dict[object, object] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in result:
                raise _DuplicateKeyError(key)
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def _safe_field(location: Sequence[object]) -> str:
    return (
        ".".join(
            part
            if isinstance(part, str) and part in _SAFE_FIELDS
            else "<index>"
            if isinstance(part, int)
            else "<key>"
            for part in location
        )
        or "<root>"
    )


@dataclass(frozen=True, slots=True, repr=False)
class CoreInstructions:
    acknowledgments: models.Acknowledgments
    blocked_phrases: models.BlockedPhrases
    closing_lines: models.ClosingLines
    cv_question_templates: models.CvQuestionTemplates
    fit_bank: models.FitBank
    generic_anchors: models.GenericAnchors
    optional_items: models.OptionalItems
    interviewer: str
    evaluator: str
    setup_planner: str
    director_v2: str
    voice_v2: str


@dataclass(frozen=True, slots=True, repr=False)
class SpecialtyPack:
    pack: models.PackConfig
    domains: models.Domains
    questions: models.Questions
    vocabulary: models.Vocabulary
    interviewer: str
    evaluator: str


class PublicSpecialty(models.FrozenModel):
    """The explicit metadata allowlist for a future public configuration API."""

    id: str
    name: str
    status: Literal["active", "coming_soon"]


@dataclass(frozen=True, slots=True, repr=False)
class InstructionSets:
    release: str
    instruction_version: str
    runtime_files: tuple[str, ...]
    registry: models.SpecialtyRegistry
    core: CoreInstructions
    specialties: Mapping[str, SpecialtyPack]
    enabled_specialty_ids: tuple[str, ...]
    disabled_active_specialty_ids: tuple[str, ...]
    public_specialties: tuple[PublicSpecialty, ...]


class _Snapshot:
    def __init__(self, root: Path) -> None:
        try:
            self.root = root.resolve()
        except (OSError, RuntimeError):
            raise InstructionLoadError(
                "instruction-sets", "<root>", "unreadable_directory"
            ) from None
        self.content: dict[str, str] = {}

    def text(self, relative: str) -> str:
        path = self.root / relative
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(self.root):
                raise InstructionLoadError(relative, "<file>", "unsupported_symlink")
            value = path.read_bytes().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeError:
            raise InstructionLoadError(relative, "<file>", "invalid_utf8") from None
        except (OSError, RuntimeError):
            raise InstructionLoadError(relative, "<file>", "unreadable_file") from None
        self.content[relative] = value
        return value

    def yaml[T: models.FrozenModel](self, relative: str, model: type[T]) -> T:
        text = self.text(relative)
        try:
            value = yaml.load(text, Loader=_UniqueKeyLoader)
        except _DuplicateKeyError as error:
            raise InstructionLoadError(
                relative, _safe_field(("yaml", error.key)), "duplicate_key"
            ) from None
        except (yaml.YAMLError, ValueError, TypeError, RecursionError):
            raise InstructionLoadError(relative, "yaml", "invalid_yaml") from None
        try:
            return model.model_validate(value)
        except ValidationError as error:
            detail = error.errors(include_input=False, include_context=False, include_url=False)[0]
            raise InstructionLoadError(
                relative, _safe_field(detail["loc"]), detail["type"]
            ) from None
        except (ValueError, TypeError, RecursionError):
            raise InstructionLoadError(relative, "<root>", "invalid_value") from None

    def markdown(self, relative: str) -> str:
        value = self.text(relative)
        if not value.strip():
            raise InstructionLoadError(relative, "<file>", "empty_markdown")
        return value

    def check_files(self, directory: str, expected: set[str]) -> None:
        try:
            paths = tuple((self.root / directory).rglob("*"))
        except OSError:
            raise InstructionLoadError(directory, "runtime_files", "unreadable_directory") from None
        for path in paths:
            relative = path.relative_to(self.root).as_posix()
            if path.name not in _DOCUMENTATION and path.suffix in {".yaml", ".yml", ".md"}:
                if relative not in expected:
                    raise InstructionLoadError(directory, "runtime_files", "unexpected_file")


def _require(condition: bool, file: str, field: str) -> None:
    if not condition:
        raise InstructionLoadError(file, field, "inconsistent_reference")


def _validate_references(core: CoreInstructions, specialty: SpecialtyPack) -> None:
    pack, domains, questions = specialty.pack, specialty.domains, specialty.questions.questions
    prefix = f"specialties/{pack.id}/"
    domain_ids = {domain.id for domain in domains.domains}
    _require(domain_ids == _DOMAIN_IDS, prefix + "domains.yaml", "domains")
    _require(
        sum(domain.weight for domain in domains.domains) > 0, prefix + "domains.yaml", "domains"
    )
    _require(core.generic_anchors.scale == domains.scale, prefix + "domains.yaml", "scale")
    by_id = {question.id: question for question in questions}
    for index, question in enumerate(questions):
        _require(
            question.domain in domain_ids and question.id.split("-", 1)[0] == question.domain,
            prefix + "questions.yaml",
            f"questions.{index}.domain",
        )
        _require(
            question.delivery == ("natural" if question.fixed else "scripted"),
            prefix + "questions.yaml",
            f"questions.{index}.delivery",
        )
    fixed = tuple(
        item_id
        for field in type(pack.fixed_items).model_fields
        for item_id in getattr(pack.fixed_items, field)
    )
    _require(len(fixed) == len(set(fixed)), prefix + "pack.yaml", "fixed_items")
    _require(
        set(fixed) == {question.id for question in questions if question.fixed},
        prefix + "pack.yaml",
        "fixed_items",
    )
    _require(
        all(by_id[item_id].status != "blocked" for item_id in fixed),
        prefix + "pack.yaml",
        "fixed_items",
    )
    draw = pack.random_draw
    _require(
        len(draw.exclude_ids) == len(set(draw.exclude_ids))
        and set(fixed) <= set(draw.exclude_ids) <= by_id.keys(),
        prefix + "pack.yaml",
        "random_draw.exclude_ids",
    )
    _require(draw.count == 9, prefix + "pack.yaml", "random_draw.count")
    _require(
        draw.required_domains == _REQUIRED_DOMAINS,
        prefix + "pack.yaml",
        "random_draw.required_domains",
    )
    _require(draw.fill.max_per_domain <= 3, prefix + "pack.yaml", "random_draw.fill.max_per_domain")
    _require(
        draw.avoid_repeats.lookback_interviews == 1,
        prefix + "pack.yaml",
        "random_draw.avoid_repeats.lookback_interviews",
    )
    _require(draw.log_item_ids, prefix + "pack.yaml", "random_draw.log_item_ids")
    _require(
        len(draw.eligible_pools) == len(set(draw.eligible_pools)),
        prefix + "pack.yaml",
        "random_draw.eligible_pools",
    )
    _require(
        pack.application_block.red_flag.ask_once,
        prefix + "pack.yaml",
        "application_block.red_flag.ask_once",
    )
    _require(
        2
        <= pack.application_block.cv_questions.min
        <= pack.application_block.cv_questions.max
        <= 3,
        prefix + "pack.yaml",
        "application_block.cv_questions",
    )
    for index, pair in enumerate(pack.paired_followups):
        _require(
            pair.domain in domain_ids, prefix + "pack.yaml", f"paired_followups.{index}.domain"
        )
    for index, template in enumerate(core.cv_question_templates.templates):
        _require(
            set(template.scored_as) <= domain_ids,
            "core/cv_question_templates.yaml",
            f"templates.{index}.scored_as",
        )
    _require(
        core.cv_question_templates.red_flag_protocol.ask_once,
        "core/cv_question_templates.yaml",
        "red_flag_protocol.ask_once",
    )
    for index, item in enumerate(core.optional_items.items):
        _require(
            set(item.scored_as) <= domain_ids | {"COMM_DELIVERY"},
            "core/optional_items.yaml",
            f"items.{index}.scored_as",
        )
    _require(
        draw.optional_slot.max_items <= core.optional_items.selection.max_per_interview,
        prefix + "pack.yaml",
        "random_draw.optional_slot.max_items",
    )


def _version(release: str, content: Mapping[str, str]) -> str:
    digest = sha256()
    for name in sorted(content):
        if name == "RELEASE":
            continue
        path, data = name.encode("utf-8"), content[name].encode("utf-8")
        digest.update(len(path).to_bytes(8, "big"))
        digest.update(path)
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return f"{release}+{digest.hexdigest()[:8]}"


def load_instruction_sets(
    root: Path, *, enabled_specialties: Sequence[str] | None = None
) -> InstructionSets:
    """Validate all registry-active packs, or an explicit approved runtime subset.

    Use DEVELOPMENT_SPECIALTIES explicitly for the approved IM-only development
    contract. Omitted availability remains strict and currently fails for Surgery.
    """
    snapshot = _Snapshot(root)
    release = snapshot.text("RELEASE").strip()
    if not fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", release):
        raise InstructionLoadError("RELEASE", "release", "invalid_release")
    registry = snapshot.yaml("specialties.yaml", models.SpecialtyRegistry)
    source_by_id = {item.id: item for item in registry.specialties}
    active = {item.id for item in registry.specialties if item.status == "active"}
    if enabled_specialties is None:
        enabled = tuple(sorted(active))
    else:
        if isinstance(enabled_specialties, (str, bytes)):
            raise InstructionLoadError("specialties.yaml", "enabled_specialties", "invalid_type")
        enabled = tuple(enabled_specialties)
        if any(not isinstance(item, str) for item in enabled):
            raise InstructionLoadError("specialties.yaml", "enabled_specialties", "invalid_type")
    if not enabled or len(enabled) != len(set(enabled)):
        raise InstructionLoadError("specialties.yaml", "enabled_specialties", "invalid_selection")
    if not set(enabled) <= active:
        raise InstructionLoadError(
            "specialties.yaml", "enabled_specialties", "unavailable_specialty"
        )
    enabled = tuple(sorted(enabled))
    core = CoreInstructions(
        acknowledgments=snapshot.yaml("core/acknowledgments.yaml", models.Acknowledgments),
        blocked_phrases=snapshot.yaml("core/blocked_phrases.yaml", models.BlockedPhrases),
        closing_lines=snapshot.yaml("core/closing_lines.yaml", models.ClosingLines),
        cv_question_templates=snapshot.yaml(
            "core/cv_question_templates.yaml", models.CvQuestionTemplates
        ),
        fit_bank=snapshot.yaml("core/fit_bank.yaml", models.FitBank),
        generic_anchors=snapshot.yaml("core/generic_anchors.yaml", models.GenericAnchors),
        optional_items=snapshot.yaml("core/optional_items.yaml", models.OptionalItems),
        interviewer=snapshot.markdown("core/interviewer.md"),
        evaluator=snapshot.markdown("core/evaluator.md"),
        setup_planner=snapshot.markdown("core/setup_planner.md"),
        director_v2=snapshot.markdown("core/director_v2.md"),
        voice_v2=snapshot.markdown("core/voice_v2.md"),
    )
    snapshot.check_files("core", set(snapshot.content))
    packs: dict[str, SpecialtyPack] = {}
    for specialty_id in enabled:
        prefix = f"specialties/{specialty_id}/"
        pack = SpecialtyPack(
            pack=snapshot.yaml(prefix + "pack.yaml", models.PackConfig),
            domains=snapshot.yaml(prefix + "domains.yaml", models.Domains),
            questions=snapshot.yaml(prefix + "questions.yaml", models.Questions),
            vocabulary=snapshot.yaml(prefix + "vocabulary.yaml", models.Vocabulary),
            interviewer=snapshot.markdown(prefix + "interviewer.md"),
            evaluator=snapshot.markdown(prefix + "evaluator.md"),
        )
        source = source_by_id[specialty_id]
        _require(pack.pack.id == specialty_id, prefix + "pack.yaml", "id")
        _require(pack.pack.name == source.name, prefix + "pack.yaml", "name")
        _require(pack.pack.status == source.status, prefix + "pack.yaml", "status")
        _validate_references(core, pack)
        snapshot.check_files(prefix, set(snapshot.content))
        packs[specialty_id] = pack
    return InstructionSets(
        release=release,
        instruction_version=_version(release, snapshot.content),
        runtime_files=tuple(sorted(name for name in snapshot.content if name != "RELEASE")),
        registry=registry,
        core=core,
        specialties=MappingProxyType(packs),
        enabled_specialty_ids=enabled,
        disabled_active_specialty_ids=tuple(sorted(active - set(enabled))),
        public_specialties=tuple(
            PublicSpecialty(
                id=item.id,
                name=item.name,
                status="active" if item.id in enabled else "coming_soon",
            )
            for item in registry.specialties
        ),
    )
