"""Verify a coordinated release or the web-only paused handoff."""

import argparse
import json
import os
import re
import tarfile
import tempfile
import tomllib
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from typing import Never
from urllib.parse import urlsplit

from .agent_image import AgentBuild, load_build
from .common import ReleaseError, command
from .frontend_readback import check_frontend
from .handoff import Candidate, stage
from .public_synthetic import PublicProfile, add_public_profiles, probe_headers


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ReleaseError("ambiguous_evidence")
    return fields


def check_web(origin: str, sha: str, *, profile: PublicProfile | None = None) -> None:
    # Validate the raw input first. URL parsing alone may discard control characters.
    if not re.fullmatch(r"https://(?:[A-Za-z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]{1,5})?/?", origin):
        raise ReleaseError("invalid_origin")
    url = urlsplit(origin)
    if not url.hostname or url.port == 0:
        raise ReleaseError("invalid_origin")
    # Bind the credential to the independent origin and revision before opening TLS.
    # The default request never looks up a credential.
    headers = (
        probe_headers(os.environ, sha, origin, profile=profile)
        if profile is not None
        else {"Cache-Control": "no-cache"}
    )
    if profile is not None:
        anonymous = HTTPSConnection(url.hostname, url.port, timeout=10)
        try:
            anonymous.request("GET", "/api/health", headers={"Cache-Control": "no-cache"})
            with anonymous.getresponse() as rejected:
                if (
                    rejected.status != 401
                    or rejected.getheader("X-ShortCoat-Revision") is not None
                    or rejected.getheader("X-ShortCoat-Access") is not None
                ):
                    raise ReleaseError("anonymous_health_not_denied")
        finally:
            anonymous.close()
    connection = HTTPSConnection(url.hostname, url.port, timeout=10)
    try:
        connection.request("GET", "/api/health", headers=headers)
        with connection.getresponse() as response:
            if profile is not None and response.getheader("X-ShortCoat-Access") != profile:
                raise ReleaseError("web_profile_unverified")
            if response.status != 200 or response.getheader("X-ShortCoat-Revision") != sha:
                raise ReleaseError("web_revision_unverified")
            body = response.read(1025)
            if len(body) > 1024 or json.loads(body, object_pairs_hook=_unique_fields) != {
                "status": "ok"
            }:
                raise ReleaseError("web_health_unverified")
    finally:
        connection.close()


def check_paused_web(origin: str, candidate: Candidate) -> None:
    """Recheck independent evidence, exact site bytes and anonymous access only."""
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        web = work / "web"
        stage(candidate, web, work / "verified", profile="public-paused")
        # Bind the origin to the configured host before opening a network connection.
        check_web(origin, candidate.sha, profile="public-paused")
        check_frontend(origin, web / "client/dist")
        for path, status in (
            ("/api/config", 200),
            ("/setup", 303),
            ("/api/admin/admission", 401),
            ("/api/allowance", 404),
        ):
            connection = HTTPSConnection(origin.removeprefix("https://"), timeout=10)
            try:
                connection.request("GET", path, headers={"Cache-Control": "no-cache"})
                with connection.getresponse() as response:
                    if (
                        response.status != status
                        or response.getheader("X-ShortCoat-Revision") is not None
                        or response.getheader("X-ShortCoat-Access") is not None
                        or (path == "/setup" and response.getheader("Location") != "/sign-in")
                        or (
                            path == "/api/config"
                            and (
                                response.getheader("X-ShortCoat-Interviews") != "paused"
                                or response.getheader("Cache-Control") != "no-store"
                            )
                        )
                    ):
                        raise ReleaseError("paused_access_unverified")
            finally:
                connection.close()


def _validate_config(config: Path) -> None:
    # Never let the CLI fall back to interactive selection or a default target.
    if not config.is_file() or config.name.startswith("-"):
        raise ReleaseError("invalid_worker_config")
    with config.open("rb") as source:
        settings = tomllib.load(source)
    for section, key in (("project", "subdomain"), ("agent", "id")):
        group = settings.get(section)
        value = group.get(key) if isinstance(group, dict) else None
        if not isinstance(value, str) or not value.strip():
            raise ReleaseError("invalid_worker_config")


def check_worker(config: Path, build: AgentBuild) -> None:
    output = command(
        ["lk", "--config", config.name, "--yes", "--quiet", "agent", "versions", "--json"],
        config.parent,
        timeout=30,
    )
    data = json.loads(output, object_pairs_hook=_unique_fields)
    if not isinstance(data, dict) or not isinstance(data.get("versions"), list):
        raise ReleaseError("invalid_versions")
    active = []
    for row in data["versions"]:
        if not isinstance(row, dict):
            raise ReleaseError("invalid_version")
        # Historical rows can omit both flags. Reject conflicting or non-boolean markers.
        if row.get("active", False) is False and row.get("current", False) is False:
            continue
        if row.get("active") is not True or row.get("current") is not True:
            raise ReleaseError("ambiguous_worker")
        active.append(row)
    if len(active) != 1:
        raise ReleaseError("ambiguous_worker")
    worker = active[0]
    attributes = worker.get("attributes")
    version = worker.get("version")
    if (
        worker.get("status") != "Available"
        or not isinstance(version, str)
        or not version.strip()
        or not isinstance(attributes, dict)
        or attributes.get("git_commit") != build.git_sha
        or attributes.get("instruction_version") != build.instruction_version
    ):
        raise ReleaseError("worker_revision_unverified")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # argparse otherwise echoes unexpected arguments, including private URLs.
        self.exit(2, "readback: invalid_arguments\n")


def main() -> int:
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--lk-config", type=Path)
    parser.add_argument("--agent-build", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--checksums", type=Path)
    add_public_profiles(parser)
    args = parser.parse_args()
    paused = args.profile == "public-paused"
    required = (args.candidate, args.checksums)
    forbidden = (args.lk_config, args.agent_build)
    if not paused:
        required, forbidden = forbidden, required
    if not all(required) or any(forbidden):
        parser.error("conflicting_readback_evidence")
    try:
        if paused:
            check_paused_web(args.origin, Candidate(args.candidate, args.sha, args.checksums))
            print("readback: paused_web_verified (worker unverified)")
            return 0
        build = load_build(args.agent_build)
        if (
            build.format_version != 1
            or build.git_sha != args.sha
            or not re.fullmatch(r"[A-Za-z0-9._+-]{1,64}", build.instruction_version)
        ):
            raise ReleaseError("invalid_build")
        _validate_config(args.lk_config)
        check_web(args.origin, build.git_sha, profile=args.profile)
        check_worker(args.lk_config, build)
    except (ReleaseError, HTTPException, OSError, ValueError, RecursionError, tarfile.TarError):
        print("readback: verification_failed")
        return 1
    print("readback: web_and_worker_verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
