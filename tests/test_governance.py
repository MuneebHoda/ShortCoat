"""Synthetic negative cases for the merge gates."""

import copy
import json
import urllib.error
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from scripts.check_pr_metadata import (
    BOT,
    SECTIONS,
    changed_files,
    is_dependabot_update,
    main,
    validate_metadata,
    verify_issues,
)
from scripts.check_required_ci import REQUIRED_JOBS, validate_results
from scripts.repo_checks import REQUIRED, check_repository, validate_form


def event(body: str | None = None) -> dict[str, Any]:
    return {
        "sender": {"login": "human", "id": 1, "type": "User"},
        "pull_request": {
            "user": {"login": "human", "id": 1, "type": "User"},
            "body": body or "\n".join(f"## {heading}\nCloses #1\n" for heading in SECTIONS),
            "head": {"ref": "agent/1-test", "repo": {"full_name": "example/private"}},
            "base": {"repo": {"full_name": "example/private"}},
        },
    }


def test_complete_metadata() -> None:
    assert validate_metadata(event(), ["web/main.py"]) == [1]


def reference_event(reference: str) -> dict[str, Any]:
    return event(
        "\n".join(
            f"## {heading}\n{reference if heading == 'Issue' else 'Synthetic evidence'}\n"
            for heading in SECTIONS
        )
    )


@pytest.mark.parametrize("reference", ["Refs #123", "refs #123", "REFS #123", "Closes #123"])
def test_explicit_issue_reference(reference: str) -> None:
    assert validate_metadata(reference_event(reference), ["scripts/check_pr_metadata.py"]) == [123]


def test_mixed_references_are_deduplicated_and_sorted() -> None:
    sample = reference_event("Refs #123; Closes #2; Fixes #3; Resolves #4; Refs #2")
    assert validate_metadata(sample, ["scripts/check_pr_metadata.py"]) == [2, 3, 4, 123]


@pytest.mark.parametrize(
    "reference",
    [
        "No issue",
        "#123",
        "Refs #0",
        "Refs #-1",
        "Refs #abc",
        "Refs #123abc",
        "Refs 123",
        "Refs#123",
        "Prefs #123",
        "Refs #ISSUE_NUMBER",
        "Synthetic evidence <!-- Refs #123 -->",
    ],
)
def test_invalid_nonclosing_reference_fails(reference: str) -> None:
    with pytest.raises(ValueError, match="Reference an actual issue"):
        validate_metadata(reference_event(reference), ["scripts/check_pr_metadata.py"])


@pytest.mark.parametrize("section", SECTIONS)
def test_nonclosing_reference_still_requires_every_section(section: str) -> None:
    sample = reference_event("Refs #123")
    sample["pull_request"]["body"] = sample["pull_request"]["body"].replace(
        f"## {section}\n", "## Other heading\n"
    )
    with pytest.raises(ValueError, match="Missing or empty PR section"):
        validate_metadata(sample, ["scripts/check_pr_metadata.py"])


@pytest.mark.parametrize("outcome", ["issue", "pr", "inaccessible"])
def test_nonclosing_reference_is_verified_with_sanitized_failure(
    outcome: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    event_path = tmp_path / "event.json"
    event_path.write_text(json.dumps(reference_event("Refs #123")))
    monkeypatch.setattr("sys.argv", ["check_pr_metadata", "--event", str(event_path)])
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/private")
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-token")
    response = MagicMock()
    response.__enter__.return_value.read.return_value = (
        b'{"pull_request": {}}' if outcome == "pr" else b'{"number": 123}'
    )
    with (
        patch(
            "scripts.check_pr_metadata.changed_files", return_value=["scripts/check_pr_metadata.py"]
        ),
        patch("urllib.request.urlopen", return_value=response) as request,
    ):
        if outcome == "inaccessible":
            request.side_effect = urllib.error.URLError("synthetic private response")
        assert main() == (0 if outcome == "issue" else 1)
        request.assert_called_once()
        assert request.call_args.args[0].full_url == (
            "https://api.github.com/repos/example/private/issues/123"
        )
    output = capsys.readouterr()
    if outcome != "issue":
        assert output.out == (
            "PR metadata failed: complete every template section and link an accessible issue.\n"
        )
    assert "synthetic-token" not in output.out + output.err
    assert "synthetic private response" not in output.out + output.err


@pytest.mark.parametrize(
    "body", ["Closes #1", "<!-- Closes #1 -->", "## Issue\nCloses #ISSUE_NUMBER"]
)
def test_incomplete_metadata_fails(body: str) -> None:
    with pytest.raises(ValueError):
        validate_metadata(event(body), ["web/main.py"])


def test_empty_section_fails() -> None:
    sample = event()
    sample["pull_request"]["body"] = sample["pull_request"]["body"].replace(
        "## Verification\nCloses #1", "## Verification\n<!-- evidence needed -->"
    )
    with pytest.raises(ValueError, match="Verification"):
        validate_metadata(sample, ["web/main.py"])


def dependabot_event() -> dict[str, Any]:
    sample = event("Bumps a package from 1.0 to 1.1")
    sample["sender"] = dict(BOT)
    sample["pull_request"]["user"] = dict(BOT)
    sample["pull_request"]["head"]["ref"] = "dependabot/npm_and_yarn/client/package-1.1"
    return sample


def test_dependabot_manifest_only_exception() -> None:
    assert (
        validate_metadata(dependabot_event(), ["client/package.json", "client/package-lock.json"])
        == []
    )


@pytest.mark.parametrize(
    "paths", [[], ["web/main.py"], [".github/workflows/ci.yml"], ["uv.lock", "AGENTS.md"]]
)
def test_dependabot_non_manifest_changes_require_review_metadata(paths: list[str]) -> None:
    with pytest.raises(ValueError):
        validate_metadata(dependabot_event(), paths)


@pytest.mark.parametrize("tamper", ["id", "sender", "fork", "branch"])
def test_dependabot_impersonation_fails(tamper: str) -> None:
    sample = dependabot_event()
    if tamper == "id":
        sample["pull_request"]["user"]["id"] = 999
    elif tamper == "sender":
        sample["sender"] = {"login": "human", "type": "User", "id": 1}
    elif tamper == "fork":
        sample["pull_request"]["head"]["repo"]["full_name"] = "attacker/private"
    else:
        sample["pull_request"]["head"]["ref"] = "agent/1-not-a-bot"
    assert not is_dependabot_update(sample, ["uv.lock"])


def test_linked_pr_cannot_replace_an_issue() -> None:
    response = MagicMock()
    response.__enter__.return_value.read.return_value = b'{"pull_request": {}}'
    with patch("urllib.request.urlopen", return_value=response):
        with pytest.raises(ValueError, match="not a PR"):
            verify_issues("example/private", [1], "synthetic-token")


def test_invalid_repository_never_makes_request() -> None:
    with patch("urllib.request.urlopen") as request:
        with pytest.raises(ValueError):
            verify_issues("https://untrusted.invalid", [1], "synthetic-token")
        request.assert_not_called()


def test_required_jobs_all_succeed() -> None:
    validate_results({name: {"result": "success"} for name in REQUIRED_JOBS})


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped", "", "neutral"])
def test_required_jobs_fail_closed(result: str) -> None:
    results = {name: {"result": "success"} for name in REQUIRED_JOBS}
    results["security"]["result"] = result
    with pytest.raises(ValueError):
        validate_results(results)


def test_missing_required_job_fails() -> None:
    with pytest.raises(ValueError):
        validate_results({"python": {"result": "success"}})


def test_missing_manifest_fails(tmp_path: Path) -> None:
    for name in REQUIRED:
        if name != "uv.lock":
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
    with pytest.raises(ValueError, match="uv.lock"):
        check_repository(tmp_path)


def test_issue_form_rejects_duplicate_fields() -> None:
    field = {
        "type": "textarea",
        "id": "scope",
        "attributes": {"label": "Scope"},
        "validations": {"required": True},
    }
    form = {"name": "Task", "description": "A scoped task", "body": [field, copy.deepcopy(field)]}
    with pytest.raises(ValueError, match="unique"):
        validate_form(form)


def test_issue_form_rejects_missing_required_validation() -> None:
    form = {
        "name": "Task",
        "description": "A scoped task",
        "body": [{"type": "textarea", "id": "scope", "attributes": {"label": "Scope"}}],
    }
    with pytest.raises(ValueError, match="required"):
        validate_form(form)


def test_installer_requires_destination() -> None:
    import subprocess

    result = subprocess.run(["bash", "scripts/install_ci_tools.sh"], capture_output=True, text=True)
    assert result.returncode == 2
    assert "Usage:" in result.stderr


def test_installer_rejects_corrupt_download(tmp_path: Path) -> None:
    import os
    import subprocess

    tools = tmp_path / "bin"
    tools.mkdir()
    fake_curl = tools / "curl"
    fake_curl.write_text(
        '#!/bin/sh\nwhile [ "$1" != "--output" ]; do shift; done\nprintf corrupt > "$2"\n'
    )
    fake_curl.chmod(0o755)
    result = subprocess.run(
        ["bash", "scripts/install_ci_tools.sh", str(tmp_path / "download")],
        env={**os.environ, "PATH": f"{tools}:{os.defpath}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "FAILED" in result.stdout
    assert not (tmp_path / "download/gitleaks").exists()


def test_pr_files_exclude_unrelated_main_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    def git(*arguments: str) -> str:
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Synthetic Test",
                "-c",
                "user.email=synthetic@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *arguments,
            ],
            cwd=tmp_path,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()

    git("init", "--initial-branch=main")
    (tmp_path / "README.md").write_text("Synthetic baseline\n")
    (tmp_path / "uv.lock").write_text("Synthetic dependency version 1\n")
    git("add", ".")
    git("commit", "-m", "Common baseline")
    git("branch", "dependabot/test")
    (tmp_path / "README.md").write_text("Main-only documentation change\n")
    git("commit", "-am", "Advance main")
    base = git("rev-parse", "HEAD")
    git("switch", "dependabot/test")
    (tmp_path / "uv.lock").write_text("Synthetic dependency version 2\n")
    git("commit", "-am", "Update dependency")
    head = git("rev-parse", "HEAD")
    sample = dependabot_event()
    sample["pull_request"]["base"]["sha"] = base
    sample["pull_request"]["head"]["sha"] = head
    monkeypatch.chdir(tmp_path)

    assert changed_files(sample) == ["uv.lock"]
    assert validate_metadata(sample, changed_files(sample)) == []
