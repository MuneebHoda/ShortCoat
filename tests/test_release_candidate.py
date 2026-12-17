"""Offline candidate integrity and the boundary between verification and upload."""

import hashlib
import os
import platform
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from scripts.release import agent_image, candidate
from scripts.release.build import deterministic_tar
from scripts.release.common import ReleaseError, digest
from scripts.release.manifest import save_manifest
from scripts.repo_checks import check_workflow
from tests.test_release_manifest import release

SHA = "a" * 40
WORKFLOW = Path(".github/workflows/ci.yml")
PAYLOADS = {"release.tar", "worker-context.tar", "manifest.json", "agent-build.json"}


def fake_build(root: Path, sha: str, destination: Path) -> Path:
    destination.mkdir()
    payload = destination / "release"
    manifest = release(payload, sha)
    archive = destination / "release.tar"
    deterministic_tar(payload, archive, manifest.source_epoch)
    (destination / "SHA256SUMS").write_text(f"{digest(archive)}  release.tar\n")
    return payload


def fake_stage(root: Path, sha: str, output: Path) -> agent_image.AgentBuild:
    context = output / "context"
    context.mkdir(parents=True)
    (context / ".dockerignore").write_text("*.log\n")
    (context / "Dockerfile").write_text("FROM scratch\n")
    size, checksum, count = agent_image._context_digest(context)
    agent = agent_image.AgentBuild(
        git_sha=sha,
        instruction_version="synthetic+12345678",
        instruction_scope=("internal-medicine",),
        context_bytes=size,
        context_sha256=checksum,
        file_count=count,
    )
    (output / "agent-build.json").write_text(agent.model_dump_json())
    return agent


def test_candidate_contains_only_verified_files(tmp_path: Path) -> None:
    output = tmp_path / "candidate"
    with (
        patch.object(candidate, "build", fake_build),
        patch.object(agent_image, "stage", fake_stage),
        patch.object(candidate, "smoke") as smoke,
    ):
        candidate.prepare(tmp_path, SHA, output)
        smoke.assert_called_once()
        assert smoke.call_args.args[0].name == "unpacked-web"
        assert smoke.call_args.args[1] == SHA
        with pytest.raises(ReleaseError, match="output_already_exists"):
            candidate.prepare(tmp_path, SHA, output)
    assert {p.name for p in output.iterdir()} == PAYLOADS | {"SHA256SUMS"}
    assert (output / "SHA256SUMS").read_text().splitlines() == [
        f"{hashlib.sha256((output / name).read_bytes()).hexdigest()}  {name}"
        for name in sorted(PAYLOADS)
    ]
    with tarfile.open(output / "worker-context.tar") as archive:
        assert set(archive.getnames()) == {"Dockerfile", ".dockerignore"}


@pytest.mark.parametrize("fault", ["web", "replaced_archive", "worker", "wrong_sha", "smoke"])
def test_invalid_candidate_is_never_published(tmp_path: Path, fault: str) -> None:
    def build(root: Path, sha: str, destination: Path) -> Path:
        payload = fake_build(root, sha, destination)
        if fault == "web":
            (destination / "release.tar").write_bytes(b"corrupt")
        if fault == "replaced_archive":
            other = destination / "other"
            other_manifest = release(other, sha)
            other_manifest.schema_revision = "different_schema"
            save_manifest(other, other_manifest)
            archive = destination / "release.tar"
            deterministic_tar(other, archive, 1)
            (destination / "SHA256SUMS").write_text(f"{digest(archive)}  release.tar\n")
        return payload

    def stage(root: Path, sha: str, output: Path) -> agent_image.AgentBuild:
        agent = fake_stage(root, "c" * 40 if fault == "wrong_sha" else sha, output)
        if fault == "worker":
            (output / "context/.dockerignore").unlink()
        return agent

    with (
        patch.object(candidate, "build", build),
        patch.object(agent_image, "stage", stage),
        patch.object(candidate, "smoke", side_effect=ReleaseError() if fault == "smoke" else None),
        pytest.raises(ReleaseError),
    ):
        candidate.prepare(tmp_path, SHA, tmp_path / "candidate")
    assert not list(tmp_path.iterdir())


def test_release_job_is_gated_on_the_full_main_run() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text())
    assert workflow["concurrency"] == {
        "group": (
            "ci-${{ github.event_name }}-${{ github.event.pull_request.number || github.run_id }}"
        ),
        "cancel-in-progress": True,
    }
    job = workflow["jobs"]["release-candidate"]
    assert job["needs"] == "required-ci"
    assert job["if"] == (
        "github.event_name == 'push' && github.ref == 'refs/heads/main' && "
        "github.repository == 'MuneebHoda/ShortCoat' && needs.required-ci.result == 'success' && "
        "needs.required-ci.outputs.coordinated == 'true'"
    )
    assert job.get("permissions", workflow["permissions"]) == {"contents": "read"}
    steps = job["steps"]
    for step in steps:
        if "uses" in step:
            assert re.fullmatch(r"[^@]+@[a-f0-9]{40}", step["uses"])
    assert job["env"]["RELEASE_PYTHON"] == "3.12.12"
    setup = next(s for s in steps if s.get("uses", "").startswith("astral-sh/setup-uv@"))
    assert setup["with"]["python-version"] == "${{ env.RELEASE_PYTHON }}"
    sync, build, record, visibility, upload = steps[-5:]
    assert sync["run"] == 'uv sync --all-packages --group dev --locked --python "$RELEASE_PYTHON"'
    assert 'scripts.release.candidate --sha "$GITHUB_SHA"' in build["run"]
    assert "sha256sum --strict --check SHA256SUMS" in record["run"]
    assert visibility["id"] == "visibility"
    assert visibility["if"] == "github.event.repository.private == true"
    assert (
        upload["if"]
        == "github.event.repository.private == true && steps.visibility.outcome == 'success'"
    )
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["with"]["retention-days"] == 3
    assert upload["with"]["if-no-files-found"] == "error"
    assert set(upload["with"]["path"].splitlines()) == {
        "${{ runner.temp }}/candidate/" + name for name in PAYLOADS | {"SHA256SUMS"}
    }


@pytest.mark.parametrize("matches", [True, False])
def test_release_checks_interpreter_before_build(tmp_path: Path, matches: bool) -> None:
    build = yaml.safe_load(WORKFLOW.read_text())["jobs"]["release-candidate"]["steps"][-4]
    python = tmp_path / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    stub = tmp_path / "scripts/release/candidate.py"
    stub.parent.mkdir(parents=True)
    stub.write_text('print("packaging started")\n')
    result = subprocess.run(
        ["bash", "-e", "-c", build["run"]],
        cwd=tmp_path,
        env={
            "RELEASE_PYTHON": platform.python_version() if matches else "3.12.999",
            "GITHUB_SHA": SHA,
            "RUNNER_TEMP": str(tmp_path),
        },
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) == matches
    assert ("packaging started" in result.stdout) == matches


@pytest.mark.parametrize("fault", ["", "changed", "missing", "extra", "malformed", "truncated"])
def test_job_records_only_verified_checksums(tmp_path: Path, fault: str) -> None:
    record = yaml.safe_load(WORKFLOW.read_text())["jobs"]["release-candidate"]["steps"][-3]
    assert record["shell"] == "bash"
    directory = tmp_path / "candidate"
    directory.mkdir()
    summary = tmp_path / "summary"
    for name in PAYLOADS:
        (directory / name).write_text(f"synthetic payload {name}")
    lines = [f"{digest(directory / name)}  {name}\n" for name in sorted(PAYLOADS)]
    sums = "".join(lines)
    if fault == "changed":
        (directory / "release.tar").write_text("changed payload")
    elif fault == "missing":
        sums = "".join(lines[1:])
    elif fault == "extra":
        sums += lines[0]
    elif fault == "malformed":
        sums += "unexpected synthetic marker\n"
    elif fault == "truncated":
        sums = sums.rstrip()
    (directory / "SHA256SUMS").write_text(sums)
    # macOS ships the GNU-compatible --strict option under shasum.
    prefix = 'sha256sum() { shasum -a 256 "$@"; }\n' if sys.platform == "darwin" else ""
    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", prefix + record["run"]],
        env={
            "PATH": os.environ["PATH"],
            "GITHUB_SHA": SHA,
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_STEP_SUMMARY": str(summary),
        },
        capture_output=True,
        text=True,
    )
    if fault:
        assert result.returncode != 0
        assert not summary.exists()
        assert not result.stdout
        assert "synthetic" not in result.stderr
        return
    assert result.returncode == 0, result.stderr
    assert result.stdout == "".join(f"{name}: OK\n" for name in sorted(PAYLOADS)) + "".join(
        f"release-sha256 {SHA} {line}" for line in lines
    )
    assert summary.read_text() == f"### Offline candidate verified for {SHA}\n\n~~~\n{sums}~~~\n"


@pytest.mark.parametrize("visibility", ["private", "public", "internal", "unavailable"])
def test_visibility_check_rejects_stale_private_event(visibility: str) -> None:
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["release-candidate"]
    check = next(step for step in job["steps"] if step.get("id") == "visibility")
    fake_gh = 'gh() { if [[ "$STATE" == unavailable ]]; then return 1; fi; echo "$STATE"; }'
    result = subprocess.run(
        ["bash", "-e", "-c", fake_gh + "\n" + check["run"]],
        env={"STATE": visibility, "GITHUB_REPOSITORY": "example/repo"},
        capture_output=True,
    )
    assert (result.returncode == 0) == (visibility == "private")


@pytest.mark.parametrize("job", ["release-candidate", "component-candidate", "security"])
def test_conditional_job_exception_is_narrow(job: str) -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text())
    workflow["jobs"][job]["if"] = "always()"
    with pytest.raises(ValueError, match="conditional|main push"):
        check_workflow(workflow)
