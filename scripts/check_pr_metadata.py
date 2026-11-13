"""Validate PR metadata without executing any event or description text."""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SECTIONS = (
    "Issue",
    "Summary",
    "Scope",
    "Specification",
    "Verification",
    "Privacy impact",
    "Risk and rollout",
    "Agent contribution",
)
DEPENDENCY_FILES = {
    "pyproject.toml",
    "uv.lock",
    "core/pyproject.toml",
    "web/pyproject.toml",
    "agent/pyproject.toml",
    "client/package.json",
    "client/package-lock.json",
}
BOT = {"login": "dependabot[bot]", "id": 49699333, "type": "Bot"}


def is_dependabot_update(event: dict[str, Any], files: list[str]) -> bool:
    """Only genuine bot-originated, same-repository manifest updates are exempt."""
    pr = event["pull_request"]
    return (
        all(pr["user"].get(key) == value for key, value in BOT.items())
        and all(event.get("sender", {}).get(key) == value for key, value in BOT.items())
        and pr["head"]["ref"].startswith("dependabot/")
        and pr["head"]["repo"]["full_name"] == pr["base"]["repo"]["full_name"]
        and bool(files)
        and set(files) <= DEPENDENCY_FILES
    )


def validate_metadata(event: dict[str, Any], files: list[str]) -> list[int]:
    if "pull_request" not in event:
        raise ValueError("A pull_request event is required")
    if is_dependabot_update(event, files):
        return []
    body = re.sub(r"<!--.*?-->", "", event["pull_request"].get("body") or "", flags=re.S)
    for section in SECTIONS:
        match = re.search(
            r"^##\s+" + re.escape(section) + r"\s*\n(.*?)(?=^##\s|\Z)",
            body,
            re.I | re.M | re.S,
        )
        if not match or not match[1].strip():
            raise ValueError(f"Missing or empty PR section: {section}")
    issues = re.findall(
        r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs)\s+#([1-9]\d*)\b", body, re.I
    )
    if not issues or "#ISSUE_NUMBER" in body:
        raise ValueError("Reference an actual issue using Closes #123 or Refs #123")
    return sorted({int(number) for number in issues})


def verify_issues(repository: str, numbers: list[int], token: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Invalid GitHub repository")
    for number in numbers:
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repository}/issues/{number}",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
            issue = json.load(response)
        if "pull_request" in issue:
            raise ValueError("The linked work item must be an issue, not a PR")


def changed_files(event: dict[str, Any]) -> list[str]:
    pr = event["pull_request"]
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    if not all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha in (base, head)):
        raise ValueError("Invalid PR commit identifier")
    output = subprocess.check_output(
        ["git", "diff", "--name-only", "--no-renames", "-z", f"{base}...{head}"], text=True
    )
    return [path for path in output.split("\0") if path]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--event", type=Path, required=True)
    args = parser.parse_args()
    try:
        event = json.loads(args.event.read_text())
        issues = validate_metadata(event, changed_files(event))
        if issues:
            verify_issues(os.environ["GITHUB_REPOSITORY"], issues, os.environ["GITHUB_TOKEN"])
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError, urllib.error.URLError):
        # Never echo untrusted PR text, credentials, or GitHub response bodies.
        print("PR metadata failed: complete every template section and link an accessible issue.")
        return 1
    print("PR metadata valid (or eligible manifest-only Dependabot update).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
