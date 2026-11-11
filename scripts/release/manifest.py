"""Deterministic payload integrity and conservative release compatibility."""

import json
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import ReleaseError, digest

Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
GitSha = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    format_version: Literal[1] = 1
    profile: Literal["offline-preparation"] = "offline-preparation"
    git_sha: GitSha
    source_epoch: Annotated[int, Field(ge=0)]
    configuration_version: Literal[1] = 1
    instruction_version: str
    instruction_scope: tuple[Literal["internal-medicine"], ...] = ("internal-medicine",)
    schema_revision: str
    public_protocol: Literal[1] = 1
    context_protocol: Literal[2] = 2
    report_protocol: Literal[1] = 1
    tools: dict[str, str]
    dependency_lock: Hash
    locked_dependencies: list[str]
    files: dict[str, Hash]

    @model_validator(mode="after")
    def safe_paths(self) -> "Manifest":
        if not self.files or set(self.tools) != {"python", "uv", "node", "npm"}:
            raise ValueError("invalid_manifest")
        for name in self.files:
            path = PurePosixPath(name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or str(path) != name
                or "\\" in name
                or name == "manifest.json"
                or any(part.startswith(".") for part in path.parts)
            ):
                raise ValueError("invalid_path")
        return self


def payload_files(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ReleaseError("symlink_in_payload")
        if path.is_file() and path != root / "manifest.json":
            result[path.relative_to(root).as_posix()] = digest(path)
    return result


def save_manifest(root: Path, manifest: Manifest) -> None:
    (root / "manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"
    )


def verify(root: Path, expected_sha: str) -> Manifest:
    try:
        manifest_path = root / "manifest.json"
        if manifest_path.is_symlink():
            raise ValueError
        manifest = Manifest.model_validate_json(manifest_path.read_bytes())
        if manifest.git_sha != expected_sha or manifest.files != payload_files(root):
            raise ValueError
    except (OSError, ValueError):
        raise ReleaseError("release_integrity_failed") from None
    return manifest


def compatible(current: Manifest, target: Manifest) -> None:
    # Conservative: never promise that a schema or instruction downgrade is safe.
    fields = (
        "profile",
        "configuration_version",
        "instruction_version",
        "instruction_scope",
        "schema_revision",
        "public_protocol",
        "context_protocol",
        "report_protocol",
        "dependency_lock",
    )
    if any(getattr(current, key) != getattr(target, key) for key in fields):
        raise ReleaseError("incompatible_release")
