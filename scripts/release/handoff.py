"""Prepare a private, reversible release handoff. Never publish or change live state."""

import argparse
import re
import shutil
import tarfile
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import agent_image, rollback
from .common import ReleaseError, digest
from .manifest import Manifest, verify
from .preflight import STAGING_BLOCKERS, check_agent_build
from .public_smoke import check_public_package
from .public_synthetic import REVISION_KEYS, PublicProfile, add_public_profiles

FILES = ("agent-build.json", "manifest.json", "release.tar", "worker-context.tar")
PUBLIC_TEMPLATE = (
    Path(__file__).resolve().parents[2] / "packaging/replit-public-synthetic.toml.example"
)


@dataclass(frozen=True)
class Candidate:
    directory: Path
    sha: str
    checksums: Path  # Independently recorded from the successful main run.


def unpack(archive: Path, target: Path) -> None:
    with tarfile.open(archive, "r:") as stream:
        for member in stream:
            # The deterministic archives contain only regular files with canonical names.
            name = Path(member.name)
            if (
                not member.isfile()
                or member.name != name.as_posix()
                or name.is_absolute()
                or ".." in name.parts
                or (target / name).exists()
            ):
                raise ReleaseError("invalid_candidate_member")
            stream.extract(member, target, filter="data")


def stage(
    source: Candidate, web: Path, output: Path, *, profile: PublicProfile | None
) -> tuple[Path, dict[str, str]]:
    # Work on a private copy so inputs cannot change between hashing and use.
    original = source.directory
    if source.checksums.resolve().is_relative_to(original.resolve()) or source.checksums.samefile(
        original / "SHA256SUMS"
    ):
        raise ReleaseError("independent_checksums_required")
    output.mkdir(mode=0o700)
    for name in FILES:
        path = original / name
        if path.is_symlink() or not path.is_file():
            raise ReleaseError("invalid_candidate_file")
        shutil.copyfile(path, output / name)
    sums = "".join(f"{digest(output / name)}  {name}\n" for name in FILES)
    if sums != source.checksums.read_text() or sums != (original / "SHA256SUMS").read_text():
        raise ReleaseError("candidate_digest_mismatch")

    staging = output / "release-staging"
    staging.mkdir()
    archive = (output / "release.tar").rename(staging / "release.tar")
    unpack(archive, web)
    manifest = verify(web, source.sha)
    if (web / "manifest.json").read_bytes() != (output / "manifest.json").read_bytes():
        raise ReleaseError("candidate_manifest_mismatch")
    (staging / "SHA256SUMS").write_text(f"{digest(archive)}  release.tar\n")
    agent = agent_image.load_build(output / "agent-build.json")
    check_agent_build(manifest, agent)
    worker = output / "worker-context"
    worker_tar = output / "worker-context.tar"
    unpack(worker_tar, worker)
    if agent_image._context_digest(worker) != (
        agent.context_bytes,
        agent.context_sha256,
        agent.file_count,
    ):
        raise ReleaseError("worker_context_mismatch")
    lines = (worker / "Dockerfile").read_text().splitlines()
    if (
        not (worker / ".dockerignore").is_file()
        or lines.count(f"ARG SHORTCOAT_GIT_SHA={agent.git_sha}") != 2
        or lines.count(f"ARG SHORTCOAT_INSTRUCTION_VERSION={agent.instruction_version}") != 2
    ):
        raise ReleaseError("worker_identity_mismatch")
    worker_tar.unlink()
    render_vm(web, output, manifest, profile)
    return worker, manifest.tools


def render_vm(web: Path, output: Path, manifest: Manifest, profile: PublicProfile | None) -> None:
    """Render the same checked VM reference for coordinated and composed web targets."""
    python = manifest.tools["python"]
    if profile is not None:
        # The first guarded build predates the new template. Use the same reviewed
        # reference in both directions, never a private command from an older archive.
        if not re.fullmatch(r"3\.12\.(?:0|[1-9][0-9]?)", python):
            raise ReleaseError("invalid_public_interpreter")
        template = (
            PUBLIC_TEMPLATE.read_text()
            .replace("REVIEWED_PYTHON_VERSION", python)
            .replace("--profile public-synthetic ", f"--profile {profile} ")
        )
    else:
        template = (web / "packaging/replit-staging.toml.example").read_text()
    rendered = template.replace("REVIEWED_40_CHARACTER_SHA", manifest.git_sha)
    config = tomllib.loads(rendered)
    deployment = config.get("deployment", {})
    if (
        not isinstance(deployment, dict)
        or deployment.get("deploymentTarget") != "vm"
        or not all(
            isinstance(deployment.get(key), list)
            and any(isinstance(arg, str) and needle in arg for arg in deployment[key])
            for key, needle in (
                ("build", f"sha={manifest.git_sha}\n"),
                ("run", f"--expected-sha {manifest.git_sha} --profile {profile or 'synthetic'}"),
            )
        )
    ):
        raise ReleaseError("invalid_release_template")
    if profile is not None:
        # Only the profile and exact Python patch may differ from the reviewed
        # private VM commands. Do not accept extra ports, flags or shell commands.
        baseline = PUBLIC_TEMPLATE.with_name("replit-staging.toml.example").read_text()
        expected = (
            baseline.replace("REVIEWED_40_CHARACTER_SHA", manifest.git_sha)
            .replace("--profile synthetic ", f"--profile {profile} ")
            .replace("uv venv --python 3.12 python", f"uv venv --python {python} python")
        )
        if config != tomllib.loads(expected):
            raise ReleaseError("public_deployment_mismatch")
    (output / "replit-deployment.toml").write_text(rendered)


def prepare(
    current: Candidate, previous: Candidate, output: Path, *, profile: PublicProfile | None = None
) -> None:
    if profile is not None and profile not in REVISION_KEYS:
        raise ReleaseError("invalid_public_profile")
    if profile == "public-production" and STAGING_BLOCKERS:
        raise ReleaseError("public_production_blocked")
    if current.sha == previous.sha or output.exists() or output.is_symlink():
        raise ReleaseError("invalid_handoff_target")
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        work = Path(directory)
        ready = work / "ready"
        ready.mkdir(mode=0o700)
        web, old_web = work / "web", work / "previous-web"
        worker, tools = stage(current, web, ready / "forward", profile=profile)
        old_worker, old_tools = stage(previous, old_web, ready / "rollback", profile=profile)
        if profile is not None:
            if tools["python"] != old_tools["python"]:
                raise ReleaseError("public_interpreter_mismatch")
            if tools["uv"] != old_tools["uv"]:
                raise ReleaseError("public_installer_mismatch")
            check_public_package(web, current.sha, profile=profile)
            check_public_package(old_web, previous.sha, profile=profile)
        if profile == "public-paused":
            # Verify the complete candidate evidence above. Neither direction of
            # this web-only handoff can supply a worker update.
            for path in (worker, old_worker):
                (path.parent / "agent-build.json").unlink()
                path.rename(work / f"{path.parent.name}-worker")
            rollback.rehearse(web, current.sha, old_web, previous.sha)
        else:
            rollback.rehearse(
                web, current.sha, old_web, previous.sha, worker_contexts=(worker, old_worker)
            )
        ready.rename(output)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for prefix in ("", "previous-"):
        parser.add_argument(f"--{prefix}candidate", required=True, type=Path)
        parser.add_argument(f"--{prefix}sha", required=True)
        parser.add_argument(f"--{prefix}checksums", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    add_public_profiles(parser)
    args = parser.parse_args()
    try:
        prepare(
            Candidate(args.candidate, args.sha, args.checksums),
            Candidate(args.previous_candidate, args.previous_sha, args.previous_checksums),
            args.output,
            profile=args.profile,
        )
    except (ReleaseError, OSError, ValueError, tarfile.TarError):
        print("release: handoff_failed")
        return 1
    print("release: offline_handoff_verified (publication remains gated)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
