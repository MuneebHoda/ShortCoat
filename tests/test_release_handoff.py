"""Synthetic candidate pairs, with release evidence held outside their directories."""

import os
import shutil
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.release import agent_image, handoff, rollback
from scripts.release.build import deterministic_tar
from scripts.release.common import ReleaseError, digest
from scripts.release.manifest import payload_files, save_manifest
from tests.test_release_candidate import fake_stage
from tests.test_release_manifest import release


def seal(inputs: handoff.Candidate) -> None:
    sums = "".join(f"{digest(inputs.directory / name)}  {name}\n" for name in handoff.FILES)
    (inputs.directory / "SHA256SUMS").write_text(sums)
    inputs.checksums.write_text(sums)


def bundle(tmp: Path, tag: str, fault: str = "") -> handoff.Candidate:
    sha = tag * 40
    root = tmp / tag
    web = tmp / f"web-{tag}"
    manifest = release(web, sha)
    (web / "packaging").mkdir()
    template = Path("packaging/replit-staging.toml.example")
    (web / template).write_text("invalid = true" if fault == "template" else template.read_text())
    manifest.files = payload_files(web)
    if fault == "schema":
        manifest.schema_revision = "incompatible"
    save_manifest(web, manifest)
    worker = fake_stage(tmp, "c" * 40 if fault == "worker_sha" else sha, root)
    context = root / "context"
    if fault != "dockerfile":
        (context / "Dockerfile").write_text(
            (
                f"ARG SHORTCOAT_GIT_SHA={sha}\n"
                f"ARG SHORTCOAT_INSTRUCTION_VERSION={worker.instruction_version}\n"
            )
            * 2
        )
    worker.context_bytes, worker.context_sha256, worker.file_count = agent_image._context_digest(
        context
    )
    (root / "agent-build.json").write_text(worker.model_dump_json())
    if fault == "context":
        (context / ".dockerignore").write_text("changed")
    deterministic_tar(context, root / "worker-context.tar", 1)
    deterministic_tar(web, root / "release.tar", 1)
    shutil.copyfile(web / "manifest.json", root / "manifest.json")
    if fault == "manifest":
        (root / "manifest.json").write_text("{}")
    inputs = handoff.Candidate(root, sha, tmp / f"{tag}.checksums")
    seal(inputs)
    return inputs


def test_handoff_switches_worker_first_and_pins_both_revisions(tmp_path: Path) -> None:
    current, previous = bundle(tmp_path, "a"), bundle(tmp_path, "b")
    output = tmp_path / "out"
    order: list[str] = []

    def record(source: Path, target: Path) -> None:
        order.append(target.name)
        os.rename(source, target)

    with patch.object(rollback, "smoke") as smoke, patch.object(os, "replace", record):
        handoff.prepare(current, previous, output)
    assert order == ["worker", "current"]
    assert [call.args[1] for call in smoke.call_args_list] == [current.sha, previous.sha]
    assert output.stat().st_mode & 0o077 == 0
    for name, pin in (("forward", current), ("rollback", previous)):
        root = output / name
        staging = root / "release-staging"
        assert (
            staging / "SHA256SUMS"
        ).read_text() == f"{digest(staging / 'release.tar')}  release.tar\n"
        assert (root / "worker-context/.dockerignore").is_file()
        assert agent_image.load_build(root / "agent-build.json").git_sha == pin.sha
        config = (root / "replit-deployment.toml").read_text()
        assert f"sha={pin.sha}\n" in config and f"--expected-sha {pin.sha}" in config
    with pytest.raises(ReleaseError, match="invalid_handoff_target"):
        handoff.prepare(current, previous, output)


@pytest.mark.parametrize(
    "fault",
    [
        "digest",
        "untrusted",
        "same",
        "schema",
        "manifest",
        "worker_sha",
        "context",
        "dockerfile",
        "template",
        "symlink",
        "smoke",
    ],
)
def test_failed_handoff_never_publishes(tmp_path: Path, fault: str) -> None:
    current, previous = bundle(tmp_path, "a"), bundle(tmp_path, "b", fault)
    if fault == "same":
        previous = current
    elif fault == "digest":
        (previous.directory / "release.tar").write_bytes(b"corrupt")
    elif fault == "untrusted":
        previous = handoff.Candidate(
            previous.directory, previous.sha, previous.directory / "SHA256SUMS"
        )
    elif fault == "symlink":
        with tarfile.open(previous.directory / "worker-context.tar", "w") as archive:
            entry = tarfile.TarInfo("link")
            entry.type = tarfile.SYMTYPE
            entry.linkname = "Dockerfile"
            archive.addfile(entry)
        seal(previous)
    with (
        patch.object(rollback, "smoke", side_effect=[None, ReleaseError("mock")]) as smoke,
        pytest.raises(ReleaseError),
    ):
        handoff.prepare(current, previous, tmp_path / "out")
    assert smoke.call_count == (2 if fault == "smoke" else 0)
    assert not (tmp_path / "out").exists()
