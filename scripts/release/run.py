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

from .common import ReleaseError, clean_environment, command
from .manifest import verify
from .preflight import STAGING_BLOCKERS
from .public_synthetic import REVISION_KEYS, PublicProfile, probe_headers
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

# This process serves invitations and aggregate metrics. It has no agent, model,
# planner or room credentials and cannot be upgraded by changing a feature flag.
_PAUSED_SETTINGS = {
    *_LIVE_REQUIRED,
    "DATABASE_URL",
    "PUBLIC_ORIGIN",
    "AUTH_MODE",
    "SESSION_SECRET",
    "EMAIL_HASH_SECRET",
    "PILOT_CODE_SECRET",
    "PILOT_CODE_VERSION",
    "PILOT_ALLOWED_EMAILS",
    "ADMIN_EMAILS",
    "MAX_CONCURRENT_INTERVIEWS",
}


def web_child(
    root: Path,
    *,
    host: str,
    port: int,
    environment: dict[str, str],
    profile: PublicProfile | None = None,
) -> Child:
    """Exactly one uvicorn process with one worker; tickets live in this process."""
    if not 1024 <= port <= 65535:
        raise ReleaseError("invalid_port")
    # Loopback for the offline mock; all interfaces only for the single VM web process.
    if host not in {"127.0.0.1", "0.0.0.0"}:
        raise ReleaseError("invalid_host")
    target = ["matchwise_web.main:app"]
    if profile is not None:
        if profile not in REVISION_KEYS:
            raise ReleaseError("invalid_public_profile")
        target = [f"scripts.release.run:{profile.replace('-', '_')}_app", "--factory"]
    return Child(
        [
            sys.executable,
            "-B",
            "-m",
            "uvicorn",
            *target,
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


def public_web_environment(
    source: Mapping[str, str], sha: str, *, profile: PublicProfile
) -> dict[str, str]:
    from matchwise_web.auth.codes import normalize_email

    environment = live_web_environment(source)
    if (
        source.get("SHORTCOAT_PRIVATE_SYNTHETIC")
        or environment.get("AUTH_MODE", "code") != "code"
        or (profile != "public-paused" and not environment.get("AGENT_SHARED_SECRET", "").strip())
    ):
        raise ReleaseError("conflicting_pilot_configuration")
    if profile == "public-synthetic":
        _check_synthetic_accounts(environment)
    try:
        invited = {
            normalize_email(e) for e in environment.get("PILOT_ALLOWED_EMAILS", "").split(",")
        }
        staff = {normalize_email(e) for e in environment.get("ADMIN_EMAILS", "").split(",")}
    except ValueError:
        raise ReleaseError("invalid_invitation_configuration") from None
    if profile != "public-synthetic" and not staff.issubset(invited):
        raise ReleaseError("uninvited_staff")
    if not (invited & staff) or not (invited - staff):
        raise ReleaseError("invited_student_and_staff_required")
    probe_headers(source, sha, environment.get("PUBLIC_ORIGIN", ""), profile=profile)
    if profile == "public-paused":
        environment = clean_environment() | {
            key: environment[key] for key in _PAUSED_SETTINGS if key in environment
        }
        environment.update(SETUP_PLANNER_ENABLED="false", EYE_TRACKING_ENABLED="false")
    environment[REVISION_KEYS[profile]] = sha
    environment["SHORTCOAT_HEALTH_TOKEN"] = source["SHORTCOAT_HEALTH_TOKEN"]
    return environment


def public_synthetic_app() -> "FastAPI":
    return _public_app("public-synthetic")


def public_production_app() -> "FastAPI":
    return _public_app("public-production")


def public_paused_app() -> "FastAPI":
    return _public_app("public-paused")


def _public_app(profile: PublicProfile) -> "FastAPI":
    """Revalidate the actual wheel and child environment before opening any route."""
    if profile == "public-production" and STAGING_BLOCKERS:
        raise ReleaseError("public_production_blocked")

    from matchwise_web import _revision
    from matchwise_web.main import create_app
    from pydantic import SecretStr

    if _revision.GIT_SHA is None:
        raise ReleaseError("missing_public_pilot_revision")
    env = public_web_environment(os.environ, _revision.GIT_SHA, profile=profile)
    if profile == "public-paused":
        from .paused import check_paused

        check_paused(env)
    host = env["PUBLIC_ORIGIN"].removeprefix("https://")
    return create_app(
        public_pilot=(host, SecretStr(env["SHORTCOAT_HEALTH_TOKEN"])),
        public_profile=profile,
        environ=env if profile == "public-paused" else None,
    )


def web_ready(
    port: int,
    expected_sha: str,
    *,
    headers: dict[str, str] | None = None,
    profile: PublicProfile | None = None,
) -> bool:
    """Probe the local child directly, without following redirects or using proxies."""
    if (profile is None) != (headers is None):
        raise ReleaseError("web_probe_profile_required")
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
            if profile is not None and reply.headers.get_all("X-ShortCoat-Access") != [profile]:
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
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument(
        "--profile", choices=["mock-web", "staging", "synthetic", *REVISION_KEYS], required=True
    )
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        root = args.release.resolve()
        manifest = verify(root, args.expected_sha)
        if args.profile != "public-paused" and REVISION_KEYS["public-paused"] in os.environ:
            raise ReleaseError("conflicting_paused_configuration")
        # Clear these fixed codes only by reviewed changes (runbook section 1).
        if args.profile in {"staging", "public-production"} and STAGING_BLOCKERS:
            reason = "staging_blocked" if args.profile == "staging" else "public_production_blocked"
            print(f"release: {reason} " + ",".join(STAGING_BLOCKERS))
            return 2
        headers = None
        profile: PublicProfile | None = args.profile if args.profile in REVISION_KEYS else None
        if profile is not None:
            _verify_installed(root)
            environment = public_web_environment(os.environ, manifest.git_sha, profile=profile)
            if profile == "public-paused":
                from .paused import check_paused

                check_paused(environment)
            headers = probe_headers(
                environment, manifest.git_sha, environment["PUBLIC_ORIGIN"], profile=profile
            )
            child = web_child(
                root, host="0.0.0.0", port=args.port, environment=environment, profile=profile
            )
        elif args.profile in {"staging", "synthetic"}:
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
        supervise(
            [child],
            lambda: web_ready(args.port, manifest.git_sha, headers=headers, profile=profile),
        )
    except (ReleaseError, OSError, ValueError):
        print("release: startup_failed")
        return 1
    print("release: stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
