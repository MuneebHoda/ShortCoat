"""Synthetic local Git histories and workflow mutation checks for component builds."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts.release import routing
from scripts.release.common import ReleaseError
from scripts.repo_checks import check_workflow

WORKFLOW = Path(".github/workflows/ci.yml")
UI = "client/src/admin/Insights.tsx"
API = "web/matchwise_web/admin/service.py"
WORKER = "agent/matchwise_agent/interview.py"


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", *args],
        cwd=root,
        text=True,
        env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull},
    ).strip()


def commit(root: Path, *paths: str) -> str:
    for name in paths:
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("fixture")
    git(root, "add", "-A")
    git(
        root,
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "user.name=Test",
        "commit",
        "-qm",
        "test",
    )
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def history(tmp_path: Path) -> Path:
    root = tmp_path / "history"
    git(tmp_path, "init", "-q", str(root))
    commit(root, "README.md", "uv.lock")
    return root


@pytest.mark.parametrize(
    ("path", "lane"),
    [
        (UI, "frontend"),
        ("public-site/home.html", "frontend"),
        ("client/src/style.css", "frontend"),
        (API, "backend"),
        (WORKER, "worker"),
        ("agent/matchwise_agent/latency.py", "worker"),
        ("docs/PRD.md", "ignore"),
        ("tests/test_release_manifest.py", "ignore"),
        ("client/src/admin/Insights.test.tsx", "ignore"),
        ("client/tests/browser/flows.ts", "ignore"),
    ],
)
def test_isolated_change(history: Path, path: str, lane: str) -> None:
    before = git(history, "rev-parse", "HEAD")
    head = commit(history, path, "docs/RELEASE_RUNBOOK.md")
    assert routing.plan(history, before, head) == (() if lane == "ignore" else (lane,))
    assert routing.contract(history, before) == routing.contract(history, head)
    start, end = routing.sources(history, before), routing.sources(history, head)
    assert set(start) == set(end) == set(routing.COMPONENTS)
    assert {c for c in start if start[c] != end[c]} == ({lane} if lane != "ignore" else set())


@pytest.mark.parametrize(
    "name",
    [
        "docs/PRIVACY_NOTICE.md",
        "client/package-lock.json",
        "client/src/analytics/client.ts",
        "client/src/setup/api.ts",
        "client/src/interview/protocol.ts",
        "client/src/ui/protocol.ts",
        "client/public/document.md",
        "client/src/access/controller.ts",
        "web/matchwise_web/auth/service.py",
        "web/matchwise_web/config.py",
        "web/matchwise_web/admin/routes.py",
        "web/matchwise_web/db/schema.py",
        "agent/matchwise_agent/web_client.py",
        "agent/matchwise_agent/config.py",
        "core/matchwise_core/controls.py",
        "packaging/toolchain.json",
        "instruction-sets/RELEASE",
        ".github/workflows/ci.yml",
        "scripts/release/build.py",
        "unrecognized",
        "client/src/ui/a\ncomponents=oops.css",
    ],
)
def test_contract_change_is_coordinated(history: Path, name: str) -> None:
    before = git(history, "rev-parse", "HEAD")
    head = commit(history, name)
    assert routing.plan(history, before, head) == routing.COMPONENTS
    assert routing.contract(history, before) != routing.contract(history, head)


def test_track_both_sides_and_whole_push(history: Path) -> None:
    first = commit(history, UI)
    second = commit(history, WORKER)
    (history / UI).unlink()
    third = commit(history)
    assert routing.plan(history, second, third) == ("frontend",)
    assert routing.plan(history, first, third) == routing.COMPONENTS
    new = history / API
    new.parent.mkdir(parents=True)
    (history / WORKER).rename(new)
    moved = commit(history)
    assert routing.plan(history, third, moved) == routing.COMPONENTS
    for missing in ("", "0" * 40, "1" * 40, "--not-a-commit", moved):
        assert routing.plan(history, missing, first) == routing.COMPONENTS
    with pytest.raises(ReleaseError):
        routing.plan(history, first, "HEAD")


def test_modes_and_symlinks_affect_contract(history: Path) -> None:
    before = git(history, "rev-parse", "HEAD")
    git(history, "config", "core.fileMode", "true")
    (history / "uv.lock").chmod(0o755)
    changed = commit(history)
    assert routing.contract(history, before) != routing.contract(history, changed)
    assert routing.plan(history, before, changed) == routing.COMPONENTS
    (history / "tests").mkdir()
    (history / "tests/link").symlink_to("fixture")
    assert routing.plan(history, changed, commit(history)) == routing.COMPONENTS


def test_output_is_fixed_and_bound_to_checkout(
    history: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    before = git(history, "rev-parse", "HEAD")
    head = commit(history, UI)
    monkeypatch.chdir(history)
    monkeypatch.setenv("BEFORE_SHA", before)
    monkeypatch.setenv("GITHUB_SHA", head)
    monkeypatch.setattr(sys, "argv", ["routing", "plan"])
    assert routing.main() == 0
    assert capsys.readouterr().out == 'components=["frontend"]\ncoordinated=false\n'
    monkeypatch.setenv("GITHUB_SHA", before)
    assert routing.main() == 1
    assert capsys.readouterr().out == "release: routing_failed\n"


@pytest.mark.parametrize(
    "fault",
    [
        "",
        "archive",
        "missing",
        "component",
        "git_sha",
        "contract_sha256",
        "source_sha256",
        "invalid",
        "untrusted",
    ],
)
def test_record_only_after_checking_both_files(
    history: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fault: str,
) -> None:
    head = git(history, "rev-parse", "HEAD")
    monkeypatch.chdir(history)
    monkeypatch.setenv("GITHUB_SHA", head)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("COMPONENT", "bogus" if fault == "untrusted" else "frontend")
    monkeypatch.setattr(sys, "argv", ["routing", "record"])
    directory = tmp_path / "component"
    directory.mkdir()
    data = b"fixture archive"
    fields: dict[str, object] = {
        "component": "frontend",
        "git_sha": head,
        "format_version": 1,
        "contract_sha256": routing.contract(history, head),
        "source_sha256": routing.sources(history, head),
        "archive_sha256": hashlib.sha256(data).hexdigest(),
    }
    if fault in fields:
        fields[fault] = "unexpected marker"
    raw = b"invalid" if fault == "invalid" else json.dumps(fields).encode()
    (directory / "component.json").write_bytes(raw)
    if fault != "missing":
        (directory / "component.tar").write_bytes(b"wrong" if fault == "archive" else data)
    assert routing.main() == int(bool(fault))
    assert capsys.readouterr().out == (
        "release: routing_failed\n"
        if fault
        else f"component-sha256 {head} frontend {hashlib.sha256(raw).hexdigest()}\n"
    )


def test_component_job_is_read_only_and_pinned() -> None:
    spec = yaml.safe_load(WORKFLOW.read_text())
    check_workflow(spec)
    job = spec["jobs"]["component-candidate"]
    assert job["needs"] == "required-ci"
    assert job["env"] == {"COMPONENT": "${{ matrix.component }}", "RELEASE_PYTHON": "3.12.12"}
    assert "secrets." not in str(job)
    checkout, uv, node, sync, build, record = job["steps"]
    for step in (checkout, uv, node):
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", step["uses"])
    assert checkout["with"]["persist-credentials"] is False
    assert node["if"] == "matrix.component == 'frontend'"
    assert '--locked --python "$RELEASE_PYTHON"' in sync["run"]
    assert 'scripts.release.components --component "$COMPONENT" --sha "$GITHUB_SHA"' in build["run"]
    assert "scripts.release.routing record" in record["run"] and record["shell"] == "bash"


@pytest.mark.parametrize(
    "fault", ["if", "upload", "needs", "write", "matrix", "plan", "before", "skip", "continue"]
)
def test_guard_rejects_unsafe_workflow(fault: str) -> None:
    spec = yaml.safe_load(WORKFLOW.read_text())
    candidate = spec["jobs"]["component-candidate"]
    if fault == "upload":
        candidate["steps"].append({"uses": "actions/upload-artifact@v7"})
    elif fault == "needs":
        candidate["needs"] = "client"
    elif fault == "write":
        candidate["permissions"] = {"contents": "write"}
    elif fault == "matrix":
        candidate["strategy"]["fail-fast"] = True
    elif fault == "plan":
        spec["jobs"]["required-ci"]["steps"][-1]["if"] = "always()"
    elif fault == "before":
        spec["jobs"]["required-ci"]["steps"][-1]["env"]["BEFORE_SHA"] = "${{ github.sha }}"
    elif fault == "skip":
        spec["jobs"]["required-ci"]["steps"][-2]["if"] = "false"
    elif fault == "continue":
        candidate["steps"][-1]["continue-on-error"] = True
    else:
        candidate["if"] = "always()"
    with pytest.raises(ValueError):
        check_workflow(spec)
