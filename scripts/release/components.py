"""Build or verify one independently pinned, offline release component."""

import argparse
import hashlib
import json
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from . import agent_image, build, frontend_readback, handoff
from .common import ReleaseError, digest
from .manifest import GitSha, Hash, verify
from .routing import COMPONENTS, Component, contract, sources


class ComponentMeta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    format_version: Literal[1] = 1
    component: Component
    git_sha: GitSha
    contract_sha256: Hash
    source_sha256: dict[Component, Hash]
    archive_sha256: Hash

    @field_validator("source_sha256")
    @classmethod
    def require_all_sources(cls, value: dict[Component, str]) -> dict[Component, str]:
        if set(value) != set(COMPONENTS):
            raise ValueError("invalid_component_sources")
        return value


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ReleaseError("duplicate_component_field")
    return fields


def _verify_worker(root: Path, sha: str) -> None:
    if {p.name for p in root.iterdir()} != {"agent-build.json", "context"}:
        raise ReleaseError("invalid_worker_layout")
    agent = agent_image.load_build(root / "agent-build.json")
    context = root / "context"
    for path in context.rglob("*"):
        name = path.relative_to(context).as_posix()
        if (
            path.is_file()
            and name not in {"Dockerfile", ".dockerignore"}
            and not agent_image.allowed(name)
        ):
            raise ReleaseError("forbidden_path_in_context")
    if (
        agent.format_version != 1
        or agent.instruction_scope != ("internal-medicine",)
        or agent.context_bytes > agent_image.CONTEXT_LIMIT_BYTES
        or agent_image._context_digest(context)
        != (agent.context_bytes, agent.context_sha256, agent.file_count)
    ):
        raise ReleaseError("worker_context_mismatch")
    lines = (context / "Dockerfile").read_text().splitlines()
    if (
        agent.git_sha != sha
        or not (context / ".dockerignore").is_file()
        or lines.count(f"ARG SHORTCOAT_GIT_SHA={sha}") != 2
        or lines.count(f"ARG SHORTCOAT_INSTRUCTION_VERSION={agent.instruction_version}") != 2
    ):
        raise ReleaseError("worker_identity_mismatch")


def _verify_payload(root: Path, component: Component, sha: str) -> None:
    for path in root.rglob("*"):
        if "\\" in path.name or ":" in path.name or not path.name.isprintable():
            raise ReleaseError("invalid_component_path")
    if component == "backend":
        verify(root, sha)
        if (root / "client").exists():
            raise ReleaseError("unexpected_client_tree")
    elif component == "frontend":
        # Use the same allowlist as the anonymous served-byte check.
        frontend_readback._routes(root)
    else:
        _verify_worker(root, sha)


def _new_target(target: Path) -> None:
    if target.exists() or target.is_symlink():
        raise ReleaseError("output_already_exists")
    target.parent.mkdir(parents=True, exist_ok=True)


def extract(
    directory: Path,
    target: Path,
    *,
    component: Component,
    sha: str,
    metadata_sha256: str,
) -> ComponentMeta:
    """Verify the external pin and extract only the private copy that was hashed."""
    _new_target(target)
    try:
        metadata = directory / "component.json"
        archive = directory / "component.tar"
        if (
            directory.is_symlink()
            or {p.name for p in directory.iterdir()} != {metadata.name, archive.name}
            or any(p.is_symlink() or not p.is_file() for p in (metadata, archive))
        ):
            raise ReleaseError("invalid_component_files")
        raw = metadata.read_bytes()
        if hashlib.sha256(raw).hexdigest() != metadata_sha256:
            raise ReleaseError("component_metadata_mismatch")
        fields = json.loads(raw, object_pairs_hook=_unique_fields)
        if not isinstance(fields, dict) or type(fields.get("format_version")) is not int:
            raise ReleaseError("invalid_component_format")
        meta = ComponentMeta.model_validate(fields)
        if meta.component != component or meta.git_sha != sha:
            raise ReleaseError("component_identity_mismatch")
        with tempfile.TemporaryDirectory(dir=target.parent) as directory_name:
            work = Path(directory_name)
            copy = work / "component.tar"
            shutil.copyfile(archive, copy)
            if digest(copy) != meta.archive_sha256:
                raise ReleaseError("component_archive_mismatch")
            payload = work / "payload"
            payload.mkdir(mode=0o700)
            handoff.unpack(copy, payload)
            _verify_payload(payload, component, sha)
            payload.rename(target)
        return meta
    except (OSError, ValueError, tarfile.TarError):
        raise ReleaseError("invalid_component") from None


def prepare(root: Path, sha: str, output: Path, *, component: Component) -> ComponentMeta:
    _new_target(output)
    epoch = build.checkout_epoch(root, sha)
    shared = contract(root, sha)
    tools = build.check_tools(root, frontend=component == "frontend")
    with tempfile.TemporaryDirectory(dir=output.parent) as directory_name:
        work = Path(directory_name)
        payload = work / "payload"
        if component == "worker":
            agent_image.stage(root, sha, payload)
        else:
            source = build.archived_source(root, sha, work)
            if component == "frontend":
                payload = build.build_frontend(source, epoch)
            else:
                build.build_backend(source, sha, epoch, tools, payload)
        ready = work / "ready"
        ready.mkdir(mode=0o700)
        archive = ready / "component.tar"
        build.deterministic_tar(payload, archive, epoch)
        meta = ComponentMeta(
            component=component,
            git_sha=sha,
            contract_sha256=shared,
            source_sha256=sources(root, sha),
            archive_sha256=digest(archive),
        )
        metadata = ready / "component.json"
        metadata.write_text(meta.model_dump_json(indent=2) + "\n")
        verified = extract(
            ready, work / "check", component=component, sha=sha, metadata_sha256=digest(metadata)
        )
        ready.rename(output)
    return verified


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--component", choices=COMPONENTS, required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        prepare(Path.cwd(), args.sha, args.output, component=args.component)
    except ReleaseError as error:
        print(str(error))
        return 1
    except (OSError, ValueError, tarfile.TarError):
        print("component_build_failed")
        return 1
    print("component_verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
