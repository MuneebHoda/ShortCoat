"""Start one verified web process; release acceptance and synthetic startup are separate.

Decision D1 (docs/DECISIONS.md): the web API and built client run as one process on
one Replit Reserved VM; the agent runs on LiveKit Cloud. No profile here starts an
agent worker or runs a database migration (decision D4: Alembic by hand, drained).
"""

import argparse
import os
import re
import sys
from collections.abc import Mapping
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import TYPE_CHECKING

from .common import ReleaseError, command
from .manifest import verify
from .preflight import STAGING_BLOCKERS
from .public_synthetic import probe_headers
from .supervisor import Child, process_environment, supervise

if TYPE_CHECKING:
    from fastapi import FastAPI

# The live web profile must run with the production safety settings.
_LIVE_REQUIRED = {
    "APP_ENV": "production",
    "MOCK_MODE": "false",
    "DEV_AUDIO_ENABLED": "false",
    "AVATAR_MODE": "none",
}


def web_child(
    root: Path, *, host: str, port: int, environment: dict[str, str], public_pilot: bool = False
) -> Child:
    """Exactly one uvicorn process with one worker; tickets live in this process."""
    if not 1024 <= port <= 65535:
        raise ReleaseError("invalid_port")
    # Loopback for the offline mock; all interfaces only for the single VM web process.
    if host not in {"127.0.0.1", "0.0.0.0"}:
        raise ReleaseError("invalid_host")
    return Child(
        [
            sys.executable,
            "-B",
            "-m",
            "uvicorn",
            *(
                ["scripts.release.run:public_synthetic_app", "--factory"]
                if public_pilot
                else ["matchwise_web.main:app"]
            ),
            "--host",
            host,
            "--port",
            str(port),
            "--workers",
            "1",
            "--no-access-log",
            "--no-proxy-headers",
        ],
        root,
        environment,
    )


def live_web_environment(source: Mapping[str, str]) -> dict[str, str]:
    """Allowlisted web settings from the operator's secret store; never worker keys."""
    for name, expected in _LIVE_REQUIRED.items():
        if source.get(name, "").strip().lower() != expected:
            raise ReleaseError("unsafe_live_settings")
    return process_environment("web", dict(source))


def synthetic_web_environment(source: Mapping[str, str]) -> dict[str, str]:
    environment = live_web_environment(source)
    # Replit enforces private ingress. This is an operator assertion, not evidence
    # of a successful access readback, and it is never forwarded to the app.
    if source.get("SHORTCOAT_PRIVATE_SYNTHETIC") != "true":
        raise ReleaseError("private_synthetic_deployment_required")
    _check_synthetic_accounts(environment)
    return environment


def _check_synthetic_accounts(environment: Mapping[str, str]) -> None:
    for name in ("PILOT_ALLOWED_EMAILS", "ADMIN_EMAILS"):
        emails = environment.get(name, "").split(",")
        if not all(
            len(email.strip()) <= 254
            and re.fullmatch(r"[a-z0-9_.+\-]+@example\.(test|invalid)", email.strip().lower())
            for email in emails
        ):
            raise ReleaseError("synthetic_accounts_required")


def public_synthetic_environment(source: Mapping[str, str], sha: str) -> dict[str, str]:
    environment = live_web_environment(source)
    if (
        source.get("SHORTCOAT_PRIVATE_SYNTHETIC")
        or environment.get("AUTH_MODE", "code") != "code"
        or not environment.get("AGENT_SHARED_SECRET", "").strip()
    ):
        raise ReleaseError("conflicting_pilot_configuration")
    _check_synthetic_accounts(environment)
    invited = {email.strip().lower() for email in environment["PILOT_ALLOWED_EMAILS"].split(",")}
    staff = {email.strip().lower() for email in environment["ADMIN_EMAILS"].split(",")}
    if not (invited & staff) or not (invited - staff):
        raise ReleaseError("invited_student_and_staff_required")
    probe_headers(source, sha, environment.get("PUBLIC_ORIGIN", ""))
    environment["SHORTCOAT_PUBLIC_SYNTHETIC_SHA"] = sha
    environment["SHORTCOAT_HEALTH_TOKEN"] = source["SHORTCOAT_HEALTH_TOKEN"]
    return environment


def public_synthetic_app() -> "FastAPI":
    """Revalidate the actual wheel and child environment before opening any route."""
    from matchwise_web import _revision
    from matchwise_web.main import create_app
    from pydantic import SecretStr

    if _revision.GIT_SHA is None:
        raise ReleaseError("missing_public_pilot_revision")
    env = public_synthetic_environment(os.environ, _revision.GIT_SHA)
    host = env["PUBLIC_ORIGIN"].removeprefix("https://")
    return create_app(public_pilot=(host, SecretStr(env["SHORTCOAT_HEALTH_TOKEN"])))


def web_ready(port: int, expected_sha: str, *, headers: dict[str, str] | None = None) -> bool:
    """Probe the local child directly, without following redirects or using proxies."""
    connection = HTTPConnection("127.0.0.1", port, timeout=0.5)
    try:
        if headers is None:
            connection.request("GET", "/api/health")
        else:
            connection.request("GET", "/api/health", headers=headers)
        with connection.getresponse() as reply:
            if reply.status != 200:
                return False
            if reply.headers.get_all("X-ShortCoat-Revision") != [expected_sha]:
                raise ReleaseError("web_revision_mismatch")
            if headers and reply.headers.get_all("X-ShortCoat-Access") != ["public-synthetic"]:
                raise ReleaseError("web_profile_mismatch")
            return True
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


def _verify_installed(root: Path) -> None:
    # Match the child's sanitized import environment, not the caller's PYTHONPATH.
    command(
        [
            sys.executable,
            "-B",
            "-c",
            "from pathlib import Path;"
            "from scripts.release.install import verify_installed;"
            "verify_installed(Path.cwd())",
        ],
        root,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument(
        "--profile", choices=["mock-web", "staging", "synthetic", "public-synthetic"], required=True
    )
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        root = args.release.resolve()
        manifest = verify(root, args.expected_sha)
        headers = None
        if args.profile == "public-synthetic":
            environment = public_synthetic_environment(os.environ, manifest.git_sha)
            headers = probe_headers(environment, manifest.git_sha, environment["PUBLIC_ORIGIN"])
            _verify_installed(root)
            child = web_child(
                root, host="0.0.0.0", port=args.port, environment=environment, public_pilot=True
            )
        elif args.profile in {"staging", "synthetic"}:
            # Fixed blocker codes; cleared only by reviewed changes (runbook section 1).
            if args.profile == "staging" and STAGING_BLOCKERS:
                print("release: staging_blocked " + ",".join(STAGING_BLOCKERS))
                return 2
            environment = (
                synthetic_web_environment(os.environ)
                if args.profile == "synthetic"
                else live_web_environment(os.environ)
            )
            _verify_installed(root)
            child = web_child(root, host="0.0.0.0", port=args.port, environment=environment)
        else:
            _verify_installed(root)
            environment = process_environment(
                "web",
                {
                    "APP_ENV": "development",
                    "MOCK_MODE": "true",
                    "DEV_AUDIO_ENABLED": "false",
                    "AVATAR_MODE": "none",
                    "PUBLIC_ORIGIN": f"http://127.0.0.1:{args.port}",
                },
            )
            child = web_child(root, host="127.0.0.1", port=args.port, environment=environment)
        supervise([child], lambda: web_ready(args.port, manifest.git_sha, headers=headers))
    except (ReleaseError, OSError, ValueError):
        print("release: startup_failed")
        return 1
    print("release: stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
