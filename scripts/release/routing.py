"""Classify committed inputs for component builds and verify their CI evidence."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Literal

from .common import ReleaseError, clean_environment

Component = Literal["frontend", "backend", "worker"]
COMPONENTS: tuple[Component, ...] = ("frontend", "backend", "worker")
_SHA = re.compile(r"[0-9a-f]{40}")


def classify(path: str) -> Component | Literal["shared", "ignore"]:
    """Allowlist implementation files. Unknown and boundary changes stay coordinated."""
    if not re.fullmatch(r"[A-Za-z0-9_./+-]+", path) or path.startswith("/"):
        return "shared"
    if path == "docs/PRIVACY_NOTICE.md":
        return "shared"
    if (
        path in {"README.md", "public-site/README.md", "conftest.py"}
        or (path.startswith(("docs/", "drafts/", "client/design-system/")) and path.endswith(".md"))
        or (path.startswith("client/") and path.count("/") == 1 and path.endswith(".md"))
        or path.startswith(("tests/", "agent/tests/", "core/tests/", "web/tests/", "client/tests/"))
        or (path.startswith("client/src/") and path.endswith((".test.ts", ".test.tsx")))
    ):
        return "ignore"
    if path in {
        "client/index.html",
        "client/public/favicon.svg",
        "public-site/home.html",
        "public-site/page.html",
        "public-site/privacy.html",
        "public-site/site.css",
        "public-site/practice.svg",
    }:
        return "frontend"
    if path.startswith("client/src/") and (
        path.endswith(".css")
        or path in {"client/src/access/LandingStudio.tsx", "client/src/access/views.tsx"}
        or (
            path.startswith(
                (
                    "client/src/admin/",
                    "client/src/setup/",
                    "client/src/ui/",
                    "client/src/interview/",
                    "client/src/report/",
                    "client/src/surveys/",
                )
            )
            and path.endswith(".tsx")
        )
        or path in {"client/src/ui/sculpture.ts", "client/src/ui/useMotion.ts"}
    ):
        return "frontend"
    if path in {
        "web/matchwise_web/admin/service.py",
        "web/matchwise_web/admin/queries.py",
        "web/matchwise_web/analytics/service.py",
        "web/matchwise_web/analytics/pricing.py",
        "web/matchwise_web/surveys/store.py",
    }:
        return "backend"
    if Path(path).parent == Path("agent/matchwise_agent") and Path(path).name in {
        "interview.py",
        "state.py",
        "latency.py",
        "delivery_timing.py",
        "prompts.py",
        "report_evaluation.py",
        "speech.py",
        "live_llm.py",
    }:
        return "worker"
    return "shared"


def _git(root: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        env=clean_environment(),
        capture_output=True,
        check=True,
        timeout=60,
    ).stdout


def _tree(root: Path, sha: str) -> dict[bytes, bytes]:
    if not _SHA.fullmatch(sha):
        raise ReleaseError("invalid_git_sha")
    try:
        raw = _git(root, "ls-tree", "--full-tree", "-rz", sha)
    except (subprocess.SubprocessError, OSError):
        raise ReleaseError("release_tree_unavailable") from None
    # Include the mode, object type and object id for every path, with no quoting.
    return {entry.partition(b"\t")[2]: entry for entry in raw.split(b"\0") if entry}


def _kind(path: bytes, entry: bytes) -> Component | Literal["shared", "ignore"]:
    if not entry.startswith((b"100644 blob ", b"100755 blob ")):
        return "shared"
    return classify(os.fsdecode(path))


def _digests(root: Path, sha: str) -> dict[str, str]:
    hashes = {kind: hashlib.sha256() for kind in (*COMPONENTS, "shared")}
    for path, entry in sorted(_tree(root, sha).items()):
        kind = _kind(path, entry)
        if kind != "ignore":
            hashes[kind].update(entry + b"\0")
    return {key: value.hexdigest() for key, value in hashes.items()}


def contract(root: Path, sha: str) -> str:
    """Hash the shared Git tree, independent of checkout contents and commit time."""
    return _digests(root, sha)["shared"]


def sources(root: Path, sha: str) -> dict[Component, str]:
    """Track each implementation separately so a reused build cannot omit a change."""
    digests = _digests(root, sha)
    return {name: digests[name] for name in COMPONENTS}


def plan(root: Path, before: str, sha: str) -> tuple[Component, ...]:
    """Compare both trees of the entire push. Never infer deployment state from it."""
    current = _tree(root, sha)
    if not _SHA.fullmatch(before) or before == "0" * 40:
        return COMPONENTS
    try:
        _git(root, "merge-base", "--is-ancestor", before, sha)
        previous = _tree(root, before)
    except (subprocess.SubprocessError, OSError, ReleaseError):
        return COMPONENTS
    # Comparing both sides covers moves, deletes, mode changes and symlinks.
    touched = {
        _kind(path, entry)
        for path in current.keys() | previous.keys()
        if current.get(path) != previous.get(path)
        for entry in (current.get(path), previous.get(path))
        if entry is not None
    }
    touched.discard("ignore")
    if "shared" in touched or len(touched) > 1:
        return COMPONENTS
    return tuple(name for name in COMPONENTS if name in touched)


def record(root: Path, sha: str, component: str, directory: Path) -> str:
    """Only emit the metadata digest after independently checking its archive."""
    metadata = directory / "component.json"
    archive = directory / "component.tar"
    if component not in COMPONENTS or any(
        path.is_symlink() or not path.is_file() or not path.stat().st_size
        for path in (metadata, archive)
    ):
        raise ReleaseError("component_files_invalid")
    raw = metadata.read_bytes()
    fields = json.loads(raw)
    with archive.open("rb") as source:
        archive_digest = hashlib.file_digest(source, "sha256").hexdigest()
    if (
        not isinstance(fields, dict)
        or type(fields.get("format_version")) is not int
        or fields.get("format_version") != 1
        or fields.get("component") != component
        or fields.get("git_sha") != sha
        or fields.get("archive_sha256") != archive_digest
        or fields.get("contract_sha256") != contract(root, sha)
        or fields.get("source_sha256") != sources(root, sha)
    ):
        raise ReleaseError("component_evidence_invalid")
    return f"component-sha256 {sha} {component} {hashlib.sha256(raw).hexdigest()}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("plan", "record"))
    args = parser.parse_args()
    try:
        sha = os.environ["GITHUB_SHA"]
        root = Path.cwd()
        if _git(root, "rev-parse", "HEAD").strip() != sha.encode():
            raise ReleaseError("checkout_mismatch")
        if args.action == "plan":
            selected = plan(root, os.environ.get("BEFORE_SHA", ""), sha)
            print(f"components={json.dumps(selected)}")
            print(f"coordinated={json.dumps(selected == COMPONENTS)}")
        else:
            print(
                record(
                    root,
                    sha,
                    os.environ["COMPONENT"],
                    Path(os.environ["RUNNER_TEMP"]) / "component",
                )
            )
    except (KeyError, OSError, ValueError, subprocess.SubprocessError, ReleaseError):
        print("release: routing_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
