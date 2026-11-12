"""Stage the LiveKit Cloud agent build context from one reviewed commit (decision D1).

`lk agent deploy DIR` uploads DIR as the build context and builds DIR/Dockerfile
(docs.livekit.io/deploy/agents/builds and reference/.../agent/deployment, read
2026-11-12). Staging copies only the agent's runtime inputs from `git archive` of
the reviewed SHA into a fresh directory, fills the image identity into the
Dockerfile, checks LiveKit's documented build-context size limit and records an
identity file next to (not inside) the context. It never builds, uploads, deploys
or contacts LiveKit.
"""

import argparse
import hashlib
import json
import re
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ConfigDict, Field

from .common import ReleaseError, command

# LiveKit Cloud build limits (docs.livekit.io/deploy/agents/builds, read 2026-11-12):
# "The build context upload has a maximum size of 1 GB" and builds have a maximum
# duration of 10 minutes. The size is checked here; build time is checked at deploy.
CONTEXT_LIMIT_BYTES = 1_000_000_000

# Runtime inputs only. web/pyproject.toml is the workspace manifest uv needs to
# verify the lock; no web code, client, tests or fixtures are copied.
ALLOWED_FILES = (
    "pyproject.toml",
    "uv.lock",
    "web/pyproject.toml",
    "core/pyproject.toml",
    "agent/pyproject.toml",
)
ALLOWED_TREES = ("core/matchwise_core/", "agent/matchwise_agent/", "instruction-sets/")
_FORBIDDEN_PARTS = {"tests", "test", "fixtures", "__pycache__", "node_modules", "client"}
_FORBIDDEN_SUFFIXES = (".pyc", ".pyo", ".pem", ".key", ".log")
_SHA = re.compile(r"[0-9a-f]{40}")
_PLACEHOLDERS = ("ARG SHORTCOAT_GIT_SHA=unset", "ARG SHORTCOAT_INSTRUCTION_VERSION=unset")


class AgentBuild(BaseModel):
    """Identity of one staged context; record it against the reviewed SHA."""

    model_config = ConfigDict(extra="forbid", strict=True)

    format_version: int = 1
    git_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    instruction_version: str
    instruction_scope: tuple[str, ...]
    context_bytes: int = Field(ge=0)
    context_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    file_count: int = Field(ge=1)


def allowed(name: str) -> bool:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name:
        return False
    if any(part in _FORBIDDEN_PARTS or part.startswith(".") for part in path.parts):
        return False
    if name.endswith(_FORBIDDEN_SUFFIXES):
        return False
    return name in ALLOWED_FILES or name.startswith(ALLOWED_TREES)


def _fill_identity(dockerfile: str, sha: str, instruction_version: str) -> str:
    if any(dockerfile.count(placeholder) != 2 for placeholder in _PLACEHOLDERS):
        raise ReleaseError("dockerfile_identity_placeholder_missing")
    if not re.fullmatch(r"[A-Za-z0-9._+-]{1,64}", instruction_version):
        raise ReleaseError("invalid_instruction_version")
    return dockerfile.replace(_PLACEHOLDERS[0], f"ARG SHORTCOAT_GIT_SHA={sha}").replace(
        _PLACEHOLDERS[1], f"ARG SHORTCOAT_INSTRUCTION_VERSION={instruction_version}"
    )


def _context_digest(context: Path) -> tuple[int, str, int]:
    total, count = 0, 0
    digest = hashlib.sha256()
    for path in sorted(p for p in context.rglob("*") if p.is_file()):
        if path.is_symlink():
            raise ReleaseError("symlink_in_context")
        data = path.read_bytes()
        name = path.relative_to(context).as_posix().encode()
        digest.update(len(name).to_bytes(8, "big") + name)
        digest.update(len(data).to_bytes(8, "big") + data)
        total += len(data)
        count += 1
    return total, digest.hexdigest(), count


def assemble(
    source: Path, output: Path, sha: str, *, limit: int = CONTEXT_LIMIT_BYTES
) -> AgentBuild:
    """Copy allowlisted files from an extracted commit into output/context."""
    from matchwise_core.instructions import PRODUCTION_SPECIALTIES, load_instruction_sets

    if not _SHA.fullmatch(sha):
        raise ReleaseError("invalid_git_sha")
    if output.exists():
        raise ReleaseError("output_already_exists")
    context = output / "context"
    context.mkdir(parents=True)
    for path in sorted(p for p in source.rglob("*") if p.is_file() or p.is_symlink()):
        name = path.relative_to(source).as_posix()
        if not allowed(name):
            continue
        if path.is_symlink():
            raise ReleaseError("symlink_in_source")
        target = context / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    for required in (*ALLOWED_FILES, "instruction-sets/RELEASE"):
        if not (context / required).is_file():
            raise ReleaseError("agent_input_missing")
    instructions = load_instruction_sets(
        context / "instruction-sets", enabled_specialties=PRODUCTION_SPECIALTIES
    )
    template = (source / "agent" / "Dockerfile").read_text()
    (context / "Dockerfile").write_text(
        _fill_identity(template, sha, instructions.instruction_version)
    )
    shutil.copyfile(source / "agent" / ".dockerignore", context / ".dockerignore")
    for path in context.rglob("*"):
        name = path.relative_to(context).as_posix()
        if path.is_file() and name not in {"Dockerfile", ".dockerignore"} and not allowed(name):
            raise ReleaseError("forbidden_path_in_context")
    size, context_hash, count = _context_digest(context)
    if size > limit:
        raise ReleaseError("build_context_too_large")
    build = AgentBuild(
        git_sha=sha,
        instruction_version=instructions.instruction_version,
        instruction_scope=tuple(PRODUCTION_SPECIALTIES),
        context_bytes=size,
        context_sha256=context_hash,
        file_count=count,
    )
    (output / "agent-build.json").write_text(
        json.dumps(build.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"
    )
    return build


def load_build(path: Path) -> AgentBuild:
    try:
        return AgentBuild.model_validate_json(path.read_bytes())
    except (OSError, ValueError):
        raise ReleaseError("agent_build_invalid") from None


def stage(root: Path, sha: str, output: Path) -> AgentBuild:
    """Stage from committed source at the reviewed SHA only (never editor state)."""
    if not _SHA.fullmatch(sha):
        raise ReleaseError("invalid_git_sha")
    if command(["git", "rev-parse", "HEAD"], root) != sha:
        raise ReleaseError("checkout_mismatch")
    command(["git", "diff", "--exit-code", "HEAD", "--"], root)
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        command(["git", "archive", "--format=tar", "-o", str(temp / "source.tar"), sha], root)
        source = temp / "source"
        source.mkdir()
        with tarfile.open(temp / "source.tar") as archive:
            archive.extractall(source, filter="data")
        return assemble(source, output, sha)


def deploy_attributes(build: AgentBuild) -> list[str]:
    """`lk agent deploy` flags that record the identity on the LiveKit version."""
    return [
        "--no-default-attributes",
        "--attribute",
        f"git_commit={build.git_sha}",
        "--attribute",
        f"instruction_version={build.instruction_version}",
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    subcommands = parser.add_subparsers(dest="command", required=True)
    staged = subcommands.add_parser("stage")
    staged.add_argument("--sha", required=True)
    staged.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        build = stage(Path.cwd(), args.sha, args.output.resolve())
    except (ReleaseError, OSError, ValueError):
        print("agent_image: stage_failed")
        return 1
    print(json.dumps(build.model_dump(mode="json"), sort_keys=True))
    context = args.output.resolve() / "context"
    print("deploy: lk agent deploy " + " ".join(deploy_attributes(build)) + f" {context}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
