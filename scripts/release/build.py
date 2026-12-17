"""Build one private, coordinated web/worker bundle from committed source only."""

import argparse
import ast
import json
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path
from typing import Any, get_args

from matchwise_core.instructions import DEVELOPMENT_SPECIALTIES, load_instruction_sets
from matchwise_core.interview_contracts import PRIVATE_CONTEXT_SCHEMA_VERSION, SCHEMA_VERSION
from matchwise_core.report.delivery import ReportEnvelope

from .common import ReleaseError, clean_environment, command, digest
from .manifest import Manifest, payload_files, save_manifest, verify


def check_tools(root: Path, *, frontend: bool = True) -> dict[str, str]:
    pins: dict[str, str] = json.loads((root / "packaging/toolchain.json").read_text())
    actual = {
        "python": platform.python_version(),
        "uv": command(["uv", "--version"], root).split()[1],
        # The backend manifest carries the required client pins for composition.
        # Only a build producing UI bytes needs an installed JS toolchain.
        "node": pins["node"],
        "npm": pins["npm"],
    }
    if frontend:
        actual["node"] = command(["node", "--version"], root).removeprefix("v")
        actual["npm"] = command(["npm", "--version"], root)
    if (
        not actual["python"].startswith(pins["python"] + ".")
        or any(actual[key] != pins[key] for key in ("uv", "node", "npm"))
        or json.loads((root / "client/package.json").read_text()).get("packageManager")
        != "npm@" + pins["npm"]
    ):
        raise ReleaseError("toolchain_mismatch")
    return actual


def schema_head(root: Path) -> str:
    revisions: set[str] = set()
    parents: set[str] = set()
    for path in (root / "web/matchwise_web/db/migrations/versions").glob("*.py"):
        values: dict[str, Any] = {}
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id in {"revision", "down_revision"} and node.value is not None:
                    values[node.target.id] = ast.literal_eval(node.value)
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in {"revision", "down_revision"}:
                        values[target.id] = ast.literal_eval(node.value)
        if "revision" in values:
            revisions.add(values["revision"])
            if values.get("down_revision"):
                parents.add(values["down_revision"])
    heads = revisions - parents
    if len(heads) != 1:
        raise ReleaseError("schema_head_ambiguous")
    return next(iter(heads))


def check_public_assets(dist: Path, packs: Path) -> None:
    files = [path for path in dist.rglob("*") if path.is_file()]
    if not (dist / "index.html").is_file():
        raise ReleaseError("frontend_missing")
    # Inspect original fixed source lines, not merely filenames; never print them.
    markers: set[bytes] = set()
    for path in packs.rglob("*"):
        if path.suffix in {".md", ".yaml", ".yml"}:
            markers.update(
                line.strip() for line in path.read_bytes().splitlines() if len(line.strip()) >= 100
            )
    for path in files:
        if path.is_symlink() or path.suffix in {".yaml", ".yml", ".map"}:
            raise ReleaseError("private_asset_in_frontend")
        data = path.read_bytes()
        if b"instruction-sets/" in data or any(marker in data for marker in markers):
            raise ReleaseError("private_asset_in_frontend")


def deterministic_tar(root: Path, output: Path, epoch: int) -> None:
    with tarfile.open(output, "w", format=tarfile.PAX_FORMAT) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ReleaseError("unsafe_archive_input")
            if not path.is_file():
                continue
            info = archive.gettarinfo(str(path), path.relative_to(root).as_posix())
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = epoch
            info.mode = 0o644
            with path.open("rb") as stream:
                archive.addfile(info, stream)


def checkout_epoch(root: Path, sha: str) -> int:
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ReleaseError("invalid_git_sha")
    if command(["git", "rev-parse", "HEAD"], root) != sha:
        raise ReleaseError("checkout_mismatch")
    command(["git", "diff", "--exit-code", "HEAD", "--"], root)
    return int(command(["git", "show", "-s", "--format=%ct", sha], root))


def archived_source(root: Path, sha: str, temp: Path) -> Path:
    source = temp / "source"
    source.mkdir()
    command(["git", "archive", "--format=tar", "-o", str(temp / "source.tar"), sha], root)
    with tarfile.open(temp / "source.tar") as archive:
        if any(not (item.isdir() or item.isfile()) for item in archive):
            raise ReleaseError("unsafe_source_member")
        archive.extractall(source, filter="data")
    return source


def build_frontend(source: Path, epoch: int) -> Path:
    environment = clean_environment() | {"SOURCE_DATE_EPOCH": str(epoch)}
    command(["npm", "ci", "--ignore-scripts"], source / "client", environment=environment)
    command(["npm", "run", "build"], source / "client", environment=environment)
    # Generate from the same archived commit as the client, before scanning and hashing.
    command(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.build_public_site",
            "--for-app",
            "client/dist/public-site",
        ],
        source,
        environment=environment,
    )
    command(
        ["node", "scripts/check-production-build.mjs"],
        source / "client",
        environment=environment,
    )
    check_public_assets(source / "client/dist", source / "instruction-sets")
    return source / "client/dist"


def build_backend(
    source: Path,
    sha: str,
    epoch: int,
    tools: dict[str, str],
    payload: Path,
    *,
    frontend: Path | None = None,
) -> None:
    environment = clean_environment() | {"SOURCE_DATE_EPOCH": str(epoch)}
    # Stamp the wheel itself so a stale installation cannot echo the expected SHA.
    revision = source / "web/matchwise_web/_revision.py"
    revision.write_text(f'GIT_SHA: str | None = "{sha}"\n')
    payload.mkdir()
    command(
        [
            "uv",
            "build",
            "--all-packages",
            "--wheel",
            "--no-create-gitignore",
            "--out-dir",
            str(payload / "wheels"),
            "--python",
            sys.executable,
        ],
        source,
        environment=environment,
    )
    command(
        [
            "uv",
            "export",
            "--all-packages",
            "--no-dev",
            "--no-editable",
            "--no-emit-workspace",
            "--no-header",
            "--no-annotate",
            "--locked",
            "--output-file",
            str(payload / "runtime-requirements.txt"),
        ],
        source,
        environment=environment,
    )
    for name in ("instruction-sets", "scripts/release"):
        shutil.copytree(source / name, payload / name)
    (payload / "scripts/__init__.py").write_text("")
    if frontend is not None:
        shutil.copytree(frontend, payload / "client/dist")
    shutil.copytree(source / "packaging", payload / "packaging")
    lock = tomllib.loads((source / "uv.lock").read_text())
    instructions = load_instruction_sets(
        source / "instruction-sets", enabled_specialties=DEVELOPMENT_SPECIALTIES
    )
    protocols = (
        SCHEMA_VERSION,
        PRIVATE_CONTEXT_SCHEMA_VERSION,
        get_args(ReportEnvelope.model_fields["schema_version"].annotation)[0],
    )
    if protocols != (1, 2, 1):
        raise ReleaseError("protocol_contract_changed")
    manifest = Manifest(
        git_sha=sha,
        source_epoch=epoch,
        instruction_version=instructions.instruction_version,
        schema_revision=schema_head(source),
        tools=tools,
        dependency_lock=digest(source / "uv.lock"),
        locked_dependencies=sorted(
            f"{package['name']}=={package['version']}" for package in lock["package"]
        ),
        files=payload_files(payload),
    )
    save_manifest(payload, manifest)
    verify(payload, sha)


def build(root: Path, sha: str, destination: Path) -> Path:
    epoch = checkout_epoch(root, sha)
    tools = check_tools(root)
    if destination.exists():
        raise ReleaseError("output_already_exists")
    with tempfile.TemporaryDirectory(prefix="shortcoat-build-") as directory:
        temp = Path(directory)
        source = archived_source(root, sha, temp)
        frontend = build_frontend(source, epoch)
        payload = temp / "payload"
        build_backend(source, sha, epoch, tools, payload, frontend=frontend)
        destination.mkdir(parents=True)
        shutil.copytree(payload, destination / "release")
        deterministic_tar(payload, destination / "release.tar", epoch)
        (destination / "SHA256SUMS").write_text(
            f"{digest(destination / 'release.tar')}  release.tar\n"
        )
    return destination / "release"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        build(Path.cwd(), args.sha, args.output.resolve())
    except (ReleaseError, OSError, ValueError):
        print("release: build_failed (check pinned tools, clean SHA and output path)")
        return 1
    print("release: built_private_offline_candidate")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
