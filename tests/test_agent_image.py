"""Agent image staging, Dockerfile contract and agent identity checks (#48 follow-up)."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from matchwise_core.instructions import PRODUCTION_SPECIALTIES, load_instruction_sets

from scripts.release import agent_image, preflight
from scripts.release.common import ReleaseError
from scripts.release.manifest import Manifest, payload_files, save_manifest

ROOT = Path(__file__).parents[1]
DOCKERFILE = (ROOT / "agent" / "Dockerfile").read_text()
SHA = "c" * 40
# Dockerfile instructions without comments (comments explain the rules they cite).
INSTRUCTIONS = "\n".join(
    line for line in DOCKERFILE.splitlines() if not line.lstrip().startswith("#")
)


def release(root: Path, sha: str) -> None:
    """A synthetic verified release with identical contracts for any SHA."""
    root.mkdir()
    (root / "synthetic.txt").write_text("Synthetic public test payload.")
    save_manifest(
        root,
        Manifest(
            git_sha=sha,
            source_epoch=1,
            instruction_version="synthetic+12345678",
            schema_revision="synthetic_revision",
            tools={"python": "3.12.12", "uv": "0.13.7", "node": "24.15.0", "npm": "11.12.1"},
            dependency_lock="b" * 64,
            locked_dependencies=["synthetic==1"],
            files=payload_files(root),
        ),
    )


def _source(tmp_path: Path) -> Path:
    """A copy of the committed tree's relevant parts plus hostile extras."""
    source = tmp_path / "source"
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode()
    for name in filter(None, listed.split("\0")):
        if name.startswith(("core/", "agent/", "web/", "client/", "instruction-sets/")) or name in {
            "pyproject.toml",
            "uv.lock",
            "README.md",
        }:
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if (ROOT / name).is_file():
                shutil.copyfile(ROOT / name, target)
    for name in ("agent/Dockerfile", "agent/.dockerignore"):
        shutil.copyfile(ROOT / name, source / name)
    # Things that must never reach the build context.
    (source / ".env").write_text("SYNTHETIC_SECRET=never")
    (source / "agent" / "matchwise_agent" / ".env.local").write_text("SYNTHETIC=never")
    (source / "core" / "matchwise_core" / "fixtures").mkdir()
    (source / "core" / "matchwise_core" / "fixtures" / "sample.json").write_text("{}")
    (source / "agent" / "matchwise_agent" / "secret.pem").write_text("synthetic")
    return source


def test_staged_context_holds_only_agent_runtime_inputs(tmp_path: Path) -> None:
    build = agent_image.assemble(_source(tmp_path), tmp_path / "out", SHA)
    context = tmp_path / "out" / "context"
    names = sorted(p.relative_to(context).as_posix() for p in context.rglob("*") if p.is_file())
    assert "Dockerfile" in names and ".dockerignore" in names
    roots = {name.split("/")[0] for name in names}
    assert roots == {
        "Dockerfile",
        ".dockerignore",
        "pyproject.toml",
        "uv.lock",
        "core",
        "agent",
        "web",
        "instruction-sets",
    }
    assert [name for name in names if name.startswith("web/")] == ["web/pyproject.toml"]
    for name in names:
        assert "/tests/" not in f"/{name}" and "fixtures" not in name
        assert not name.startswith("client/") and ".env" not in name
        assert not name.endswith((".pem", ".key", ".pyc"))
    assert "README.md" not in names
    # The instruction packs are copied byte for byte.
    for path in (ROOT / "instruction-sets").rglob("*"):
        if path.is_file():
            relative = path.relative_to(ROOT).as_posix()
            assert (context / relative).read_bytes() == path.read_bytes()
    expected = load_instruction_sets(
        ROOT / "instruction-sets", enabled_specialties=PRODUCTION_SPECIALTIES
    ).instruction_version
    assert build.instruction_version == expected
    assert build.instruction_scope == PRODUCTION_SPECIALTIES
    assert build.context_bytes < agent_image.CONTEXT_LIMIT_BYTES
    recorded = json.loads((tmp_path / "out" / "agent-build.json").read_text())
    assert recorded["git_sha"] == SHA and recorded["instruction_version"] == expected
    staged = (context / "Dockerfile").read_text()
    assert staged.count(f"ARG SHORTCOAT_GIT_SHA={SHA}") == 2
    assert staged.count(f"ARG SHORTCOAT_INSTRUCTION_VERSION={expected}") == 2
    assert "=unset" not in staged


def test_staging_is_deterministic(tmp_path: Path) -> None:
    source = _source(tmp_path)
    first = agent_image.assemble(source, tmp_path / "one", SHA)
    second = agent_image.assemble(source, tmp_path / "two", SHA)
    assert first == second


def test_context_over_the_documented_limit_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ReleaseError, match="build_context_too_large"):
        agent_image.assemble(_source(tmp_path), tmp_path / "out", SHA, limit=1024)
    assert agent_image.CONTEXT_LIMIT_BYTES == 1_000_000_000


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("remove_lock", "agent_input_missing"),
        ("remove_placeholder", "dockerfile_identity_placeholder_missing"),
        ("existing_output", "output_already_exists"),
        ("bad_sha", "invalid_git_sha"),
    ],
)
def test_staging_failures_use_fixed_codes(tmp_path: Path, change: str, code: str) -> None:
    source, output, sha = _source(tmp_path), tmp_path / "out", SHA
    if change == "remove_lock":
        (source / "uv.lock").unlink()
    elif change == "remove_placeholder":
        dockerfile = source / "agent" / "Dockerfile"
        dockerfile.write_text(dockerfile.read_text().replace("SHORTCOAT_GIT_SHA=unset", "X=1"))
    elif change == "existing_output":
        output.mkdir()
    else:
        sha = "not-a-sha"
    with pytest.raises(ReleaseError, match=code):
        agent_image.assemble(source, output, sha)


@pytest.mark.parametrize(
    "name",
    [
        "agent/tests/test_x.py",
        "core/matchwise_core/fixtures/x.json",
        "client/src/App.tsx",
        "web/matchwise_web/main.py",
        ".env",
        "agent/matchwise_agent/.env.local",
        "agent/matchwise_agent/key.pem",
        "../escape.py",
        "/abs/path.py",
        "agent/matchwise_agent/__pycache__/x.pyc",
        "README.md",
    ],
)
def test_allowlist_rejects_everything_else(name: str) -> None:
    assert agent_image.allowed(name) is False


def test_dockerfile_meets_the_documented_hosting_contract() -> None:
    final = DOCKERFILE.rsplit("\nFROM ${PYTHON_IMAGE}\n", 1)[1]
    # Pinned base images (tag plus digest) and locked, non-development dependencies.
    assert re.search(
        r"ARG PYTHON_IMAGE=python:3\.12\.\d+-slim-bookworm@sha256:[0-9a-f]{64}", DOCKERFILE
    )
    assert re.search(r"ARG UV_IMAGE=ghcr\.io/astral-sh/uv:0\.13\.7@sha256:[0-9a-f]{64}", DOCKERFILE)
    assert "uv sync --locked --no-dev --package matchwise-agent" in DOCKERFILE
    # Unprivileged user and the fixed `start` command (LiveKit Cloud requirements).
    assert re.search(r"^USER appuser$", final, re.M)
    assert final.rstrip().endswith('CMD ["python", "-m", "matchwise_agent.main", "start"]')
    assert "AGENT_RUN_MODE=production" in final
    # No secrets or LiveKit credentials in the image; no client, web code or tests.
    for forbidden in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "SECRET=", "KEY="):
        assert forbidden not in INSTRUCTIONS.replace("ARG ", "")
    for path in ("client", "web/matchwise_web", "tests", ".env"):
        assert f"COPY {path}" not in INSTRUCTIONS
    # Identity carried as labels and environment.
    assert 'org.opencontainers.image.revision="${SHORTCOAT_GIT_SHA}"' in final
    assert 'io.shortcoat.instruction-version="${SHORTCOAT_INSTRUCTION_VERSION}"' in final
    assert 'SHORTCOAT_GIT_SHA="${SHORTCOAT_GIT_SHA}"' in final


def test_dockerignore_is_an_allowlist() -> None:
    lines = [
        line
        for line in (ROOT / "agent" / ".dockerignore").read_text().splitlines()
        if line and not line.startswith("#")
    ]
    assert lines[0] == "*"
    assert "**/tests/" in lines and "**/.env*" in lines


def test_deploy_attributes_record_the_reviewed_identity(tmp_path: Path) -> None:
    build = agent_image.assemble(_source(tmp_path), tmp_path / "out", SHA)
    flags = agent_image.deploy_attributes(build)
    assert flags == [
        "--no-default-attributes",
        "--attribute",
        f"git_commit={SHA}",
        "--attribute",
        f"instruction_version={build.instruction_version}",
    ]


def test_preflight_requires_the_same_sha_for_web_and_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    web, agent = tmp_path / "web", tmp_path / "agent"
    release(web, "a" * 40)
    release(agent, "b" * 40)
    monkeypatch.setattr(
        "sys.argv",
        [
            "preflight",
            "--release",
            str(web),
            "--expected-sha",
            "a" * 40,
            "--peer",
            str(agent),
            "--peer-sha",
            "b" * 40,
        ],
    )
    # Contracts are identical, so only the SHA rule refuses this pair.
    assert preflight.main() == 1
    assert capsys.readouterr().out.strip() == "release: preflight_failed"
    same = tmp_path / "same"
    release(same, "a" * 40)
    monkeypatch.setattr(
        "sys.argv",
        [
            "preflight",
            "--release",
            str(web),
            "--expected-sha",
            "a" * 40,
            "--peer",
            str(same),
            "--peer-sha",
            "a" * 40,
        ],
    )
    assert preflight.main() == 0


def _write_build(path: Path, **changes: object) -> None:
    value = {
        "format_version": 1,
        "git_sha": "a" * 40,
        "instruction_version": "synthetic+12345678",
        "instruction_scope": ["internal-medicine"],
        "context_bytes": 10,
        "context_sha256": "d" * 64,
        "file_count": 1,
    }
    value.update(changes)
    path.write_text(json.dumps(value))


@pytest.mark.parametrize(
    ("changes", "exit_code"),
    [
        ({}, 0),
        ({"git_sha": "b" * 40}, 1),
        ({"instruction_version": "synthetic+87654321"}, 1),
        ({"instruction_scope": ["general-surgery"]}, 1),
        ({"unexpected": True}, 1),
    ],
)
def test_preflight_checks_the_staged_agent_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, object], exit_code: int
) -> None:
    web = tmp_path / "web"
    release(web, "a" * 40)
    build = tmp_path / "agent-build.json"
    _write_build(build, **changes)
    monkeypatch.setattr(
        "sys.argv",
        [
            "preflight",
            "--release",
            str(web),
            "--expected-sha",
            "a" * 40,
            "--agent-build",
            str(build),
        ],
    )
    assert preflight.main() == exit_code


def test_stage_refuses_a_checkout_other_than_the_reviewed_sha(tmp_path: Path) -> None:
    with pytest.raises(ReleaseError, match="checkout_mismatch"):
        agent_image.stage(ROOT, "0" * 40, tmp_path / "out")


@pytest.mark.skipif(sys.platform != "linux", reason="release tooling is Linux-only")
def test_docker_build_when_a_daemon_is_available(tmp_path: Path) -> None:
    """Builds the staged context when Docker is usable; otherwise asserts why not."""
    docker = shutil.which("docker")
    usable = docker is not None and (
        subprocess.run([docker, "info"], capture_output=True, check=False).returncode == 0
    )
    if not usable:
        # Recorded in the PR: no daemon here; CI has none either. Not a pass claim.
        assert (
            docker is None
            or subprocess.run([docker, "info"], capture_output=True, check=False).returncode != 0
        )
        return
    assert docker is not None
    agent_image.assemble(_source(tmp_path), tmp_path / "out", SHA)
    result = subprocess.run(
        [docker, "build", "-q", str(tmp_path / "out" / "context")],
        capture_output=True,
        check=False,
        timeout=600,
    )
    assert result.returncode == 0
