"""Behavior and privacy regressions using disposable synthetic packs only."""

import json
import shutil
import traceback
from dataclasses import fields
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from matchwise_core.instructions import (
    DEVELOPMENT_SPECIALTIES,
    InstructionLoadError,
    load_instruction_sets,
)

PRIVATE = "SYNTHETIC_PRIVATE_CANARY"
NUMERIC_PRIVATE = 918273645546372819
PACK = "specialties/internal-medicine/pack.yaml"
QUESTIONS = "specialties/internal-medicine/questions.yaml"
DOMAINS = "specialties/internal-medicine/domains.yaml"
YAML_FILES = (
    "specialties.yaml",
    "core/acknowledgments.yaml",
    "core/blocked_phrases.yaml",
    "core/closing_lines.yaml",
    "core/cv_question_templates.yaml",
    "core/fit_bank.yaml",
    "core/generic_anchors.yaml",
    "core/optional_items.yaml",
    PACK,
    QUESTIONS,
    DOMAINS,
    "specialties/internal-medicine/vocabulary.yaml",
)
MARKDOWN_FILES = (
    "core/interviewer.md",
    "core/evaluator.md",
    "core/setup_planner.md",
    "core/director_v2.md",
    "core/voice_v2.md",
    "specialties/internal-medicine/interviewer.md",
    "specialties/internal-medicine/evaluator.md",
)
RUNTIME_FILES = tuple(sorted((*YAML_FILES, *MARKDOWN_FILES)))


def _data(root: Path, relative: str) -> dict[str, Any]:
    return cast(dict[str, Any], yaml.safe_load((root / relative).read_text(encoding="utf-8")))


def _write(root: Path, relative: str, document: dict[str, Any]) -> None:
    (root / relative).write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def _replace(root: Path, relative: str, location: tuple[str | int, ...], value: Any) -> None:
    document = _data(root, relative)
    target: Any = document
    for part in location[:-1]:
        target = target[part]
    target[location[-1]] = value
    _write(root, relative, document)


def test_valid_pack_loads_with_explicit_development_availability(synthetic_pack: Path) -> None:
    loaded = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)

    assert loaded.enabled_specialty_ids == ("internal-medicine",)
    assert loaded.disabled_active_specialty_ids == ("general-surgery",)
    assert tuple(loaded.specialties) == ("internal-medicine",)
    assert loaded.release == "synthetic-release"
    assert loaded.runtime_files == RUNTIME_FILES
    assert loaded.core.acknowledgments.phrases == (PRIVATE,)
    assert loaded.specialties["internal-medicine"].pack.id == "internal-medicine"
    assert (
        next(s for s in loaded.registry.specialties if s.id == "general-surgery").status == "active"
    )


def test_default_loading_remains_strict_for_all_registry_active_specialties(
    synthetic_pack: Path,
) -> None:
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack)
    assert caught.value.file.startswith("specialties/general-surgery/")


@pytest.mark.parametrize(
    "enabled",
    [(), ("missing-specialty",), ("family-medicine",), ("internal-medicine", "internal-medicine")],
)
def test_invalid_enabled_specialty_selection_is_rejected(
    synthetic_pack: Path, enabled: tuple[str, ...]
) -> None:
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=enabled)
    assert caught.value.file == "specialties.yaml"
    assert caught.value.field


@pytest.mark.parametrize(
    "enabled", [("general-surgery",), DEVELOPMENT_SPECIALTIES + ("general-surgery",)]
)
def test_explicitly_enabled_missing_surgery_is_not_waived(
    synthetic_pack: Path, enabled: tuple[str, ...]
) -> None:
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=enabled)
    assert caught.value.file.startswith("specialties/general-surgery/")


@pytest.mark.parametrize("relative", (*YAML_FILES, *MARKDOWN_FILES, "RELEASE"))
def test_every_required_runtime_file_and_release_must_exist(
    synthetic_pack: Path, relative: str
) -> None:
    (synthetic_pack / relative).unlink()
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert caught.value.file == relative
    assert caught.value.field


@pytest.mark.parametrize("relative", MARKDOWN_FILES)
def test_required_markdown_cannot_be_blank(synthetic_pack: Path, relative: str) -> None:
    (synthetic_pack / relative).write_text(" \n\t\n", encoding="utf-8")
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert caught.value.file == relative


@pytest.mark.parametrize(
    ("relative", "location", "value"),
    [
        ("core/acknowledgments.yaml", ("probability",), "0.5"),
        ("core/acknowledgments.yaml", ("probability",), True),
        ("core/acknowledgments.yaml", ("probability",), float("nan")),
        ("core/acknowledgments.yaml", ("phrases",), "not-a-list"),
        (QUESTIONS, ("questions", 0, "stem"), 123),
        (QUESTIONS, ("questions", 0, "fixed"), "false"),
        (QUESTIONS, ("questions", 0, "domain"), "UNKNOWN"),
        (QUESTIONS, ("questions", 0, "type"), "X"),
        (QUESTIONS, ("questions", 0, "pool"), "unknown"),
        (QUESTIONS, ("questions", 0, "delivery"), "unknown"),
        (QUESTIONS, ("questions", 0, "status"), "unknown"),
        (QUESTIONS, ("questions", 0, "id"), "../invalid"),
        (QUESTIONS, ("questions", 2, "variants_from"), "core/missing.yaml#why_program"),
        (PACK, ("random_draw", "optional_slot", "source"), "core/missing.yaml"),
        (PACK, ("blocks", "15", "open"), 99),
        (PACK, ("application_block", "cv_questions", "min"), 4),
        (PACK, ("application_block", "red_flag", "max"), 2),
        ("core/optional_items.yaml", ("items", 0, "category"), "unknown"),
        ("core/optional_items.yaml", ("items", 0, "scored_as"), ["UNKNOWN"]),
        ("specialties.yaml", ("specialties", 0, "status"), "unknown"),
        (DOMAINS, ("scale", "step"), 1.0),
        (DOMAINS, ("domains", 0, "anchors"), {"1": "synthetic"}),
    ],
)
def test_invalid_types_enums_identifiers_and_local_constraints_are_rejected(
    synthetic_pack: Path, relative: str, location: tuple[str | int, ...], value: Any
) -> None:
    _replace(synthetic_pack, relative, location, value)
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert caught.value.file == relative
    assert caught.value.field


@pytest.mark.parametrize(
    ("relative", "location", "value"),
    [
        (PACK, ("id",), "general-surgery"),
        (PACK, ("fixed_items", "open"), ["COMM-99"]),
        (PACK, ("random_draw", "exclude_ids"), ["COMM-99"]),
        (QUESTIONS, ("questions", 0, "domain"), "PROF"),
        (QUESTIONS, ("questions", 0, "fixed"), False),
        (QUESTIONS, ("questions", 0, "delivery"), "scripted"),
        (QUESTIONS, ("questions", 0, "status"), "blocked"),
    ],
)
def test_cross_file_inconsistencies_are_rejected(
    synthetic_pack: Path, relative: str, location: tuple[str | int, ...], value: Any
) -> None:
    _replace(synthetic_pack, relative, location, value)
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert caught.value.file in (relative, PACK)
    assert caught.value.field


@pytest.mark.parametrize(
    ("location", "value"),
    [
        (("random_draw", "count"), 8),
        (("random_draw", "required_domains"), ["TEAM", "PROF", "SELF", "REAS", "LEAD"]),
        (("random_draw", "fill", "max_per_domain"), 4),
        (("random_draw", "avoid_repeats", "lookback_interviews"), 2),
        (("random_draw", "log_item_ids"), False),
        (("application_block", "cv_questions", "min"), 1),
        (("application_block", "cv_questions", "max"), 4),
        (("application_block", "red_flag", "ask_once"), False),
    ],
)
def test_approved_policy_limits_cannot_drift_silently(
    synthetic_pack: Path, location: tuple[str | int, ...], value: Any
) -> None:
    _replace(synthetic_pack, PACK, location, value)
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert caught.value.file == PACK


def test_domain_weights_cannot_all_be_zero(synthetic_pack: Path) -> None:
    document = _data(synthetic_pack, DOMAINS)
    for domain in document["domains"]:
        domain["weight"] = 0.0
    _write(synthetic_pack, DOMAINS, document)
    with pytest.raises(InstructionLoadError):
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)


def test_zero_weight_for_one_domain_is_supported(synthetic_pack: Path) -> None:
    document = _data(synthetic_pack, DOMAINS)
    next(domain for domain in document["domains"] if domain["id"] == "APP")["weight"] = 0.0
    _write(synthetic_pack, DOMAINS, document)
    loaded = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert (
        next(
            d for d in loaded.specialties["internal-medicine"].domains.domains if d.id == "APP"
        ).weight
        == 0.0
    )


@pytest.mark.parametrize(
    ("relative", "field"),
    [(QUESTIONS, "questions"), (PACK, "fixed_items"), ("core/generic_anchors.yaml", "scale")],
)
def test_required_fields_cannot_be_omitted(synthetic_pack: Path, relative: str, field: str) -> None:
    document = _data(synthetic_pack, relative)
    del document[field]
    _write(synthetic_pack, relative, document)
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert caught.value.file == relative
    assert field in caught.value.field


@pytest.mark.parametrize(
    ("relative", "collection"),
    [
        ("specialties.yaml", "specialties"),
        (QUESTIONS, "questions"),
        (DOMAINS, "domains"),
        ("core/optional_items.yaml", "items"),
        ("core/cv_question_templates.yaml", "templates"),
    ],
)
def test_duplicate_identifiers_are_rejected(
    synthetic_pack: Path, relative: str, collection: str
) -> None:
    document = _data(synthetic_pack, relative)
    document[collection].append(document[collection][0].copy())
    _write(synthetic_pack, relative, document)
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert caught.value.file == relative


def test_required_domain_references_must_exist(synthetic_pack: Path) -> None:
    document = _data(synthetic_pack, DOMAINS)
    document["domains"] = [d for d in document["domains"] if d["id"] != "PROF"]
    _write(synthetic_pack, DOMAINS, document)
    with pytest.raises(InstructionLoadError):
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)


def test_duplicate_yaml_mapping_keys_are_not_silently_overwritten(synthetic_pack: Path) -> None:
    path = synthetic_pack / "core/acknowledgments.yaml"
    path.write_text(path.read_text() + f"version: {PRIVATE}\n", encoding="utf-8")
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert caught.value.file == "core/acknowledgments.yaml"
    assert PRIVATE not in str(caught.value)


@pytest.mark.parametrize(
    "payload",
    [
        f"phrases: [{PRIVATE}\n",
        "!!python/name:os.system",
        "&recursive [*recursive]",
        "",
        "null",
        "[]",
    ],
)
def test_malformed_unsafe_and_recursive_yaml_fail_safely(
    synthetic_pack: Path, payload: str
) -> None:
    (synthetic_pack / "core/acknowledgments.yaml").write_text(payload, encoding="utf-8")
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert PRIVATE not in str(caught.value)


def test_invalid_utf8_fails_with_safe_file_error(synthetic_pack: Path) -> None:
    (synthetic_pack / "core/interviewer.md").write_bytes(b"\xff\xfe")
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert caught.value.file == "core/interviewer.md"


@pytest.mark.parametrize(
    "relative", ["core/unexpected.yaml", "specialties/internal-medicine/extra.md"]
)
def test_unknown_runtime_files_are_not_silently_unversioned(
    synthetic_pack: Path, relative: str
) -> None:
    (synthetic_pack / relative).write_text(PRIVATE, encoding="utf-8")
    with pytest.raises(InstructionLoadError):
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)


def test_runtime_symlink_cannot_read_content_outside_the_pack(
    synthetic_pack: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text(PRIVATE, encoding="utf-8")
    target = synthetic_pack / "core/interviewer.md"
    target.unlink()
    target.symlink_to(outside)
    with pytest.raises(InstructionLoadError):
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)


def test_loaded_runtime_values_are_deeply_immutable(synthetic_pack: Path) -> None:
    loaded = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    with pytest.raises((AttributeError, ValueError)):
        cast(Any, loaded).release = "changed"
    with pytest.raises(ValueError):
        loaded.core.acknowledgments.probability = 0.9
    with pytest.raises(AttributeError):
        cast(list[str], loaded.core.acknowledgments.phrases).append("changed")
    with pytest.raises(TypeError):
        cast(dict[str, object], loaded.specialties)["changed"] = object()
    with pytest.raises(TypeError):
        cast(dict[str, float], loaded.core.optional_items.selection.category_weights)["rapport"] = (
            1.0
        )
    with pytest.raises(TypeError):
        del cast(dict[str, object], loaded.core.generic_anchors.anchors)["1"]


def test_metadata_projection_and_repr_do_not_expose_private_runtime_content(
    synthetic_pack: Path,
) -> None:
    loaded = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    public = [item.model_dump(mode="json") for item in loaded.public_specialties]
    assert public == [
        {"id": "internal-medicine", "name": "Synthetic Medicine", "status": "active"},
        {"id": "general-surgery", "name": "Synthetic Surgery", "status": "coming_soon"},
        {"id": "family-medicine", "name": "Synthetic Family", "status": "coming_soon"},
    ]
    assert all(set(item) == {"id", "name", "status"} for item in public)
    assert PRIVATE not in json.dumps(public)
    for value in (
        loaded,
        loaded.core,
        loaded.specialties["internal-medicine"],
        loaded.core.optional_items,
    ):
        assert PRIVATE not in repr(value)
        assert PRIVATE not in str(value)


def test_errors_and_tracebacks_do_not_expose_values_or_unknown_keys(
    synthetic_pack: Path, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _data(synthetic_pack, "core/acknowledgments.yaml")
    document[PRIVATE] = PRIVATE
    _write(synthetic_pack, "core/acknowledgments.yaml", document)
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    error = caught.value
    assert error.file == "core/acknowledgments.yaml"
    assert error.field
    assert error.code
    assert PRIVATE not in str(error)
    assert PRIVATE not in repr(error)
    assert PRIVATE not in "".join(traceback.format_exception(error))
    assert PRIVATE not in caplog.text
    output = capsys.readouterr()
    assert PRIVATE not in output.out + output.err


@pytest.mark.parametrize("nested", [False, True])
def test_numeric_mapping_keys_are_redacted_from_errors(synthetic_pack: Path, nested: bool) -> None:
    relative = "core/optional_items.yaml" if nested else "core/acknowledgments.yaml"
    document = _data(synthetic_pack, relative)
    if nested:
        document["selection"]["category_weights"][NUMERIC_PRIVATE] = 0.1
    else:
        cast(dict[object, Any], document)[NUMERIC_PRIVATE] = PRIVATE
    _write(synthetic_pack, relative, document)
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert str(NUMERIC_PRIVATE) not in str(caught.value)
    assert str(NUMERIC_PRIVATE) not in repr(caught.value)
    assert str(NUMERIC_PRIVATE) not in "".join(traceback.format_exception(caught.value))


def test_duplicate_numeric_yaml_keys_are_redacted_from_errors(synthetic_pack: Path) -> None:
    relative = "core/acknowledgments.yaml"
    path = synthetic_pack / relative
    path.write_text(f"{NUMERIC_PRIVATE}: first\n{NUMERIC_PRIVATE}: second\n", encoding="utf-8")
    with pytest.raises(InstructionLoadError) as caught:
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert str(NUMERIC_PRIVATE) not in str(caught.value)
    assert str(NUMERIC_PRIVATE) not in repr(caught.value)
    assert str(NUMERIC_PRIVATE) not in "".join(traceback.format_exception(caught.value))


def test_serialization_copy_cannot_mutate_loaded_content(synthetic_pack: Path) -> None:
    loaded = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    value = loaded.core.optional_items.model_dump(mode="json")
    value["selection"]["category_weights"]["rapport"] = 0.99
    assert loaded.core.optional_items.selection.category_weights["rapport"] == 0.25


def test_instruction_version_matches_the_documented_golden_contract(synthetic_pack: Path) -> None:
    loaded = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert loaded.instruction_version == "synthetic-release+3d02f008"


@pytest.mark.parametrize("role", ["director_v2", "voice_v2"])
def test_v2_role_content_is_private_versioned_and_does_not_change_v1_content(
    synthetic_pack: Path, role: str
) -> None:
    before = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    text = f"Synthetic {role} role. {PRIVATE}\n"
    (synthetic_pack / f"core/{role}.md").write_text(text, encoding="utf-8")
    after = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)

    assert getattr(after.core, role) == text
    assert after.instruction_version != before.instruction_version
    assert after.release == before.release
    assert after.specialties == before.specialties
    for field in fields(after.core):
        if field.name != role:
            assert getattr(after.core, field.name) == getattr(before.core, field.name)
    assert text not in repr(after.core)
    assert text not in repr(after)
    assert text not in json.dumps([item.model_dump() for item in after.public_specialties])


def test_version_is_independent_of_root_creation_order_and_line_endings(
    synthetic_pack: Path, tmp_path: Path
) -> None:
    original = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    other = tmp_path / "other" / "pack"
    for source in reversed(sorted(synthetic_pack.rglob("*"))):
        if source.is_file():
            target = other / source.relative_to(synthetic_pack)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes().replace(b"\n", b"\r\n"))
    copied = load_instruction_sets(other, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert copied.instruction_version == original.instruction_version
    assert copied.runtime_files == original.runtime_files


@pytest.mark.parametrize("relative", RUNTIME_FILES)
def test_every_runtime_file_contributes_to_the_version(synthetic_pack: Path, relative: str) -> None:
    before = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    path = synthetic_pack / relative
    suffix = "\n# synthetic runtime edit\n" if path.suffix == ".yaml" else "\nSynthetic edit\n"
    path.write_text(path.read_text(encoding="utf-8") + suffix, encoding="utf-8")
    after = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert after.instruction_version != before.instruction_version


@pytest.mark.parametrize("directory", ["", "core", "specialties/internal-medicine"])
@pytest.mark.parametrize("name", ["README.md", "AGENTS.md"])
def test_excluded_documentation_does_not_affect_version_or_validation(
    synthetic_pack: Path, directory: str, name: str
) -> None:
    before = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    (synthetic_pack / directory / name).write_text(f"unparseable: [{PRIVATE}\n", encoding="utf-8")
    after = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert after.instruction_version == before.instruction_version
    assert name not in {Path(relative).name for relative in after.runtime_files}


def test_release_is_the_prefix_not_duplicate_digest_input(synthetic_pack: Path) -> None:
    before = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    (synthetic_pack / "RELEASE").write_text("synthetic-next\n", encoding="utf-8")
    after = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert after.instruction_version.startswith("synthetic-next+")
    assert after.instruction_version.split("+", 1)[1] == before.instruction_version.split("+", 1)[1]


def test_unselected_pack_content_is_outside_the_selected_version(synthetic_pack: Path) -> None:
    before = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    unavailable = synthetic_pack / "specialties/general-surgery"
    unavailable.mkdir()
    (unavailable / "pack.yaml").write_text(f"unparseable: [{PRIVATE}\n", encoding="utf-8")
    after = load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
    assert after.instruction_version == before.instruction_version


def test_required_missing_file_never_yields_a_version(synthetic_pack: Path) -> None:
    shutil.rmtree(synthetic_pack / "specialties/internal-medicine")
    with pytest.raises(InstructionLoadError):
        load_instruction_sets(synthetic_pack, enabled_specialties=DEVELOPMENT_SPECIALTIES)
