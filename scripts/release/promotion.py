"""Prepare reversible single-component handoffs, or verify a reviewed selection."""

import json
import re
import tarfile
import tempfile
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from . import agent_image, components, handoff, preflight, readback, rollback
from .build import deterministic_tar
from .common import ReleaseError, digest
from .frontend_readback import check_frontend
from .manifest import GitSha, Hash, Manifest, compatible, payload_files, save_manifest, verify
from .public_smoke import check_public_package
from .public_synthetic import CoordinatedProfile
from .routing import COMPONENTS, Component


class Pin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    sha: GitSha
    metadata_sha256: Hash


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    profile: CoordinatedProfile
    frontend: Pin
    backend: Pin
    worker: Pin

    def pin(self, name: Component) -> Pin:
        return {"frontend": self.frontend, "backend": self.backend, "worker": self.worker}[name]


def _evidence(store: Path, path: Path) -> bytes:
    if path.is_symlink() or not path.is_file() or path.resolve().is_relative_to(store.resolve()):
        raise ReleaseError("independent_evidence_required")
    return path.read_bytes()


def _selection(store: Path, path: Path) -> Selection:
    return Selection.model_validate(
        json.loads(_evidence(store, path), object_pairs_hook=readback._unique_fields)
    )


@dataclass(frozen=True)
class Assembly:
    pins: Selection
    metadata: dict[Component, components.ComponentMeta]
    web: Path
    manifest: Manifest
    worker: Path
    build: agent_image.AgentBuild


def _assemble(store: Path, pins: Selection, work: Path) -> Assembly:
    work.mkdir(mode=0o700)
    metadata: dict[Component, components.ComponentMeta] = {}
    for name in COMPONENTS:
        pin = pins.pin(name)
        directory = store / pin.sha / name
        if store.is_symlink() or directory.parent.is_symlink() or directory.is_symlink():
            raise ReleaseError("invalid_store")
        item = components.extract(
            directory, work / name, component=name, sha=pin.sha, metadata_sha256=pin.metadata_sha256
        )
        metadata[name] = item

    # At least one selected commit must describe this exact combination of sources.
    # A shared digest alone cannot detect a mixed push across implementation files.
    sources = {name: item.source_sha256[name] for name, item in metadata.items()}
    if len({item.contract_sha256 for item in metadata.values()}) != 1 or not any(
        item.source_sha256 == sources for item in metadata.values()
    ):
        raise ReleaseError("incompatible_components")

    worker = work / "worker"
    build = agent_image.load_build(worker / "agent-build.json")
    web = work / "backend"
    api = verify(web, pins.backend.sha)
    if (
        build.format_version != 1
        or build.git_sha != pins.worker.sha
        or not re.fullmatch(r"[A-Za-z0-9._+-]{1,64}", build.instruction_version)
        or build.instruction_scope != api.instruction_scope
        or build.instruction_version != api.instruction_version
    ):
        raise ReleaseError("incompatible_worker")
    # Preserve the API identity in the VM command, manifest and installed wheels.
    (web / "client").mkdir()
    (work / "frontend").rename(web / "client/dist")
    save_manifest(web, api.model_copy(update={"files": payload_files(web)}))
    return Assembly(pins, metadata, web, verify(web, pins.backend.sha), worker, build)


def baseline(store: Path, selection: Path, checksums: Path) -> None:
    """Prove first adoption reproduces all four coordinated candidate digests."""
    pins = _selection(store, selection)
    if len({pins.pin(name).sha for name in COMPONENTS}) != 1:
        raise ReleaseError("coordinated_baseline_required")
    expected = _evidence(store, checksums)
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        item = _assemble(store, pins, work / "baseline")
        preflight.check_agent_build(item.manifest, item.build)
        epoch = item.manifest.source_epoch
        deterministic_tar(item.web, work / "release.tar", epoch)
        deterministic_tar(item.worker / "context", work / "worker-context.tar", epoch)
        files = [
            item.worker / "agent-build.json",
            item.web / "manifest.json",
            work / "release.tar",
            work / "worker-context.tar",
        ]
        actual = "".join(f"{digest(path)}  {path.name}\n" for path in files).encode()
        if actual != expected:
            raise ReleaseError("coordinated_evidence_mismatch")


def _stage(item: Assembly, component: Component, output: Path) -> None:
    output.mkdir(mode=0o700)
    (output / "selection.json").write_text(item.pins.model_dump_json(indent=2) + "\n")
    if component == "worker":
        (item.worker / "context").rename(output / "worker-context")
        (item.worker / "agent-build.json").rename(output / "agent-build.json")
        return
    staging = output / "release-staging"
    staging.mkdir()
    archive = staging / "release.tar"
    deterministic_tar(item.web, archive, item.manifest.source_epoch)
    unpacked = item.web.parent / "check"
    handoff.unpack(archive, unpacked)
    if verify(unpacked, item.pins.backend.sha) != item.manifest:
        raise ReleaseError("web_archive_mismatch")
    (staging / "SHA256SUMS").write_text(f"{digest(archive)}  release.tar\n")
    handoff.render_vm(item.web, output, item.manifest, item.pins.profile)


def prepare(store: Path, current: Path, target: Path, component: Component, output: Path) -> None:
    old, new = _selection(store, current), _selection(store, target)
    if old.profile != new.profile or (
        new.profile == "public-production" and preflight.STAGING_BLOCKERS
    ):
        raise ReleaseError("blocked_profile")
    if (
        component not in COMPONENTS
        or old.pin(component).sha == new.pin(component).sha
        or any(old.pin(name) != new.pin(name) for name in COMPONENTS if name != component)
    ):
        raise ReleaseError("expected_one_component_change")
    if output.exists() or output.is_symlink() or output.resolve().is_relative_to(store.resolve()):
        raise ReleaseError("invalid_handoff_target")
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        work = Path(directory)
        previous = _assemble(store, old, work / "previous")
        proposed = _assemble(store, new, work / "proposed")
        compatible(previous.manifest, proposed.manifest)
        change = proposed.metadata[component]
        if (
            proposed.manifest.tools != previous.manifest.tools
            or change.source_sha256[component]
            == previous.metadata[component].source_sha256[component]
            or any(
                change.source_sha256[name] != proposed.metadata[name].source_sha256[name]
                for name in COMPONENTS
            )
        ):
            raise ReleaseError("incompatible_transition")
        for item in (proposed, previous):
            check_public_package(item.web, item.pins.backend.sha, profile=item.pins.profile)
        rollback.rehearse(
            proposed.web,
            new.backend.sha,
            previous.web,
            old.backend.sha,
            worker_contexts=(proposed.worker / "context", previous.worker / "context"),
        )
        ready = work / "ready"
        ready.mkdir(mode=0o700)
        _stage(proposed, component, ready / "forward")
        _stage(previous, component, ready / "rollback")
        ready.rename(output)


def verify_live(store: Path, selection: Path, origin: str, config: Path) -> None:
    pins = _selection(store, selection)
    with tempfile.TemporaryDirectory() as directory:
        item = _assemble(store, pins, Path(directory) / "verified")
        readback._validate_config(config)
        readback.check_web(origin, pins.backend.sha, profile=pins.profile)
        check_frontend(origin, item.web / "client/dist")
        readback.check_worker(config, item.build)


def main() -> int:
    parser = readback._Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("baseline", "prepare", "verify"):
        sub = commands.add_parser(action, allow_abbrev=False)
        sub.add_argument("--store", required=True, type=Path)
        if action == "prepare":
            sub.add_argument("--current", required=True, type=Path)
            sub.add_argument("--target", required=True, type=Path)
            sub.add_argument("--component", required=True, choices=COMPONENTS)
            sub.add_argument("--output", required=True, type=Path)
        else:
            sub.add_argument("--selection", required=True, type=Path)
            if action == "baseline":
                sub.add_argument("--checksums", required=True, type=Path)
            else:
                sub.add_argument("--origin", required=True)
                sub.add_argument("--lk-config", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.action == "baseline":
            baseline(args.store, args.selection, args.checksums)
        elif args.action == "prepare":
            prepare(args.store, args.current, args.target, args.component, args.output)
        else:
            verify_live(args.store, args.selection, args.origin, args.lk_config)
    except (ReleaseError, OSError, ValueError, RecursionError, HTTPException, tarfile.TarError):
        print("promotion: verification_failed")
        return 1
    print(f"promotion: {args.action}_passed (no deployed state changed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
