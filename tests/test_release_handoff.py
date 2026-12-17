"""Synthetic candidate pairs, with release evidence held outside their directories."""

import os
import shutil
import sys
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.release import agent_image, handoff, rollback
from scripts.release.build import deterministic_tar
from scripts.release.common import ReleaseError, digest
from scripts.release.manifest import payload_files, save_manifest, verify
from scripts.release.public_synthetic import PublicProfile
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
    if fault == "interpreter":
        manifest.tools["python"] = "3.12.11"
    if fault == "installer":
        manifest.tools["uv"] = "0.13.6"
    if fault == "invalid_interpreter":
        manifest.tools["python"] = "3.12.12 --extra-option"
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
        assert "--profile synthetic " in config and "--profile public-synthetic" not in config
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


def test_production_handoff_stops_before_writing_with_open_blockers(tmp_path: Path) -> None:
    output = tmp_path / "out"
    with (
        patch.object(handoff, "stage") as stage,
        pytest.raises(ReleaseError, match="production_blocked"),
    ):
        handoff.prepare(
            bundle(tmp_path, "a"), bundle(tmp_path, "b"), output, profile="public-production"
        )
    stage.assert_not_called()
    assert not output.exists()


@pytest.mark.parametrize("expected", ["public-synthetic", "public-production"])
def test_public_cli_checks_and_pins_both_packages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expected: PublicProfile
) -> None:
    current, previous = bundle(tmp_path, "a"), bundle(tmp_path, "b")
    output = tmp_path / "out"
    args = ["handoff", f"--{expected}", "--output", str(output)]
    for prefix, candidate in (("", current), ("previous-", previous)):
        args.extend(
            [
                f"--{prefix}candidate",
                str(candidate.directory),
                f"--{prefix}sha",
                candidate.sha,
                f"--{prefix}checksums",
                str(candidate.checksums),
            ]
        )
    monkeypatch.setattr(sys, "argv", ["handoff", "--public-syn", *args[2:]])
    with patch.object(handoff, "prepare") as prepare, pytest.raises(SystemExit) as rejected:
        handoff.main()
    assert rejected.value.code == 2
    prepare.assert_not_called()

    monkeypatch.setattr(sys, "argv", args)
    checked: list[str] = []
    if expected == "public-production":
        monkeypatch.setattr(handoff, "STAGING_BLOCKERS", ())

    def check(web: Path, sha: str, *, profile: PublicProfile) -> None:
        assert profile == expected
        assert not output.exists()
        checked.append(verify(web, sha).git_sha)

    with (
        patch.object(handoff, "check_public_package", check),
        patch.object(rollback, "smoke") as smoke,
    ):
        assert handoff.main() == 0
    assert sorted(checked) == [current.sha, previous.sha]
    assert [call.args[1] for call in smoke.call_args_list] == [current.sha, previous.sha]
    for direction, pin in (("forward", current), ("rollback", previous)):
        root = output / direction
        config = (root / "replit-deployment.toml").read_text()
        assert f"sha={pin.sha}\n" in config
        assert f"--expected-sha {pin.sha} --profile {expected} --port 5000" in config
        assert "uv venv --python 3.12.12 python" in config
        assert "SHORTCOAT_PRIVATE_SYNTHETIC" not in config and "--profile synthetic" not in config
        assert agent_image.load_build(root / "agent-build.json").git_sha == pin.sha


@pytest.mark.parametrize("expected", ["public-synthetic", "public-production"])
@pytest.mark.parametrize("direction", ["forward", "rollback"])
def test_public_handoff_cannot_fall_back_to_a_private_only_package(
    tmp_path: Path, direction: str, expected: PublicProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    if expected == "public-production":
        monkeypatch.setattr(handoff, "STAGING_BLOCKERS", ())
    current, previous = bundle(tmp_path, "a"), bundle(tmp_path, "b")
    unavailable = current if direction == "forward" else previous
    output = tmp_path / "out"

    def check(web: Path, sha: str, *, profile: PublicProfile) -> None:
        assert profile == expected
        if verify(web, sha).git_sha == unavailable.sha:
            raise ReleaseError("mock_profile_unavailable")

    with (
        patch.object(handoff, "check_public_package", check),
        patch.object(rollback, "smoke"),
        pytest.raises(ReleaseError, match="mock_profile_unavailable"),
    ):
        handoff.prepare(current, previous, output, profile=expected)
    assert not output.exists()


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("same", "invalid_handoff_target"),
        ("interpreter", "public_interpreter_mismatch"),
        ("installer", "public_installer_mismatch"),
        ("invalid_interpreter", "invalid_public_interpreter"),
        ("untrusted", "independent_checksums_required"),
        ("schema", "incompatible_release"),
        ("worker_sha", "agent_build_sha_mismatch"),
    ],
)
def test_public_handoff_preserves_pair_and_integrity_checks(
    tmp_path: Path, fault: str, reason: str
) -> None:
    current, previous = bundle(tmp_path, "a"), bundle(tmp_path, "b", fault)
    if fault == "same":
        previous = current
    elif fault == "untrusted":
        previous = handoff.Candidate(
            previous.directory, previous.sha, previous.directory / "SHA256SUMS"
        )
    output = tmp_path / "out"
    with (
        patch.object(handoff, "check_public_package"),
        patch.object(rollback, "smoke"),
        pytest.raises(ReleaseError, match=reason),
    ):
        handoff.prepare(current, previous, output, profile="public-synthetic")
    assert not output.exists()
