"""Exercise a verified package's public entry rules with fictional, process-local settings."""

import argparse
import os
import secrets
import sys
import tempfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

from scripts.release.common import ReleaseError, command
from scripts.release.smoke import unpack_wheels

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from scripts.release.public_synthetic import PublicProfile
    from scripts.release.supervisor import Child

_SUCCESS = "guarded_package_verified"


def check_public_package(web: Path, sha: str, *, profile: "PublicProfile") -> None:
    """Run this reviewed probe against the extracted package, never the working tree."""
    web = web.resolve()
    if not (web / "scripts/release/public_synthetic.py").is_file():
        raise ReleaseError("missing_public_profile")
    with tempfile.TemporaryDirectory() as directory:
        site = Path(directory).resolve()
        unpack_wheels(web, site)
        if not (site / "matchwise_web/public_pilot.py").is_file():
            raise ReleaseError("missing_public_guard")
        environment = {
            "HOME": str(site),
            "PYTHONNOUSERSITE": "1",
            "PYTHONPATH": os.pathsep.join((str(site), str(web))),
        }
        result = command(
            [sys.executable, "-B", "-P", str(Path(__file__).resolve()), sha, profile],
            web,
            environment=environment,
            timeout=30,
        )
        if result != _SUCCESS:
            raise ReleaseError("public_package_unverified")


def _probe(sha: str, profile: "PublicProfile") -> None:
    # Import the package only inside the isolated subprocess. No real settings,
    # database connection or vendor access are used by this rehearsal.
    from fastapi.testclient import TestClient
    from matchwise_web import _revision, public_pilot

    from scripts.release import run

    web = Path.cwd()
    site = Path(os.environ["HOME"])
    if (
        Path(run.__file__).resolve() != web / "scripts/release/run.py"
        or Path(public_pilot.__file__).resolve() != site / "matchwise_web/public_pilot.py"
        or _revision.GIT_SHA != sha
    ):
        raise ReleaseError("public_package_source_mismatch")
    origin = "https://pilot.example.test"
    token = secrets.token_hex(32)
    # Keep expectations independent of the package under test. Use a reserved
    # domain outside the pilot allowlist to detect a synthetic-only fallback.
    domain = "example.test" if profile == "public-synthetic" else "school.example"
    os.environ.update(
        APP_ENV="production",
        MOCK_MODE="false",
        DEV_AUDIO_ENABLED="false",
        AVATAR_MODE="none",
        PUBLIC_ORIGIN=origin,
        AUTH_MODE="code",
        PILOT_ALLOWED_EMAILS=f"student@{domain},staff@{domain}",
        ADMIN_EMAILS=f"staff@{domain}",
        AGENT_SHARED_SECRET=secrets.token_hex(32),
        SHORTCOAT_HEALTH_TOKEN=token,
    )
    if profile == "public-paused":
        from scripts.release import paused

        if Path(paused.__file__).resolve() != web / "scripts/release/paused.py":
            raise ReleaseError("paused_package_source_mismatch")
        os.environ.update(
            SHORTCOAT_PUBLIC_PAUSED_SHA=sha,
            DATABASE_URL="postgresql://127.0.0.1/fictional?sslmode=verify-full",
            SESSION_SECRET=secrets.token_hex(32),
            EMAIL_HASH_SECRET=secrets.token_hex(32),
            PILOT_CODE_SECRET=secrets.token_hex(32),
        )
        # Simulate the two read-only observations only in this disposable process.
        # Running the actual CLI or factory never accepts a pause flag as evidence.
        with patch.object(paused, "check_paused", autospec=True) as observation:
            environment = _launch_environment(web, sha, profile)
            observation.assert_called_once_with(environment)
            observation.reset_mock()
            with patch.dict(os.environ, environment, clear=True):
                app = run.public_paused_app()
                observation.assert_called_once_with(environment)
                with TestClient(app, base_url=origin, follow_redirects=False) as client:
                    _check_routes(client, sha, token, profile)
        return
    production = profile == "public-production"
    pin = "SHORTCOAT_PUBLIC_PRODUCTION_SHA" if production else "SHORTCOAT_PUBLIC_SYNTHETIC_SHA"
    os.environ[pin] = sha
    environment = _launch_environment(web, sha, profile)
    with patch.dict(os.environ, environment, clear=True):
        factory = run.public_production_app if production else run.public_synthetic_app
        client = TestClient(factory(), base_url=origin, follow_redirects=False)
        try:
            _check_routes(client, sha, token, profile)
        finally:
            client.close()


def _launch_environment(
    web: Path, sha: str, profile: "PublicProfile" = "public-synthetic"
) -> dict[str, str]:
    """Check the packaged CLI all the way to process creation without binding a port."""
    from scripts.release import run
    from scripts.release.install import verify_installed

    argv = [
        "run",
        "--release",
        ".",
        "--expected-sha",
        sha,
        "--profile",
        profile,
        "--port",
        "5000",
    ]
    # Verify bytes in the disposable wheel directory. A fresh interpreter without
    # that path would inspect the operator's installation instead of the package.
    with (
        patch.object(sys, "argv", argv),
        patch.object(run, "_verify_installed", wraps=verify_installed) as installed,
        patch.object(run, "supervise") as supervise,
        redirect_stdout(StringIO()),
    ):
        status = run.main()
    if (
        status != 0
        or installed.call_count != 1
        or installed.call_args.args != (web,)
        or supervise.call_count != 1
        or len(supervise.call_args.args[0]) != 1
    ):
        raise ReleaseError("public_launcher_unverified")
    child: Child = supervise.call_args.args[0][0]
    expected = [
        sys.executable,
        "-B",
        "-m",
        "uvicorn",
        f"scripts.release.run:{profile.replace('-', '_')}_app",
        "--factory",
        "--host",
        "0.0.0.0",
        "--port",
        "5000",
        "--workers",
        "1",
        "--no-access-log",
        "--no-proxy-headers",
    ]
    if child.cwd != web or child.argv != expected:
        raise ReleaseError("public_launcher_mismatch")
    return child.environment


def _check_routes(
    client: "TestClient", sha: str, token: str, profile: "PublicProfile" = "public-synthetic"
) -> None:
    operator = {"Authorization": f"Bearer {token}"}
    for path in ("/", "/privacy.html", "/sign-in", "/admin"):
        response = client.get(path)
        if response.status_code != 200 or not response.content:
            raise ReleaseError("public_entry_unavailable")
        if path == "/" and not all(
            link in response.content
            for link in (b'href="/sign-in"', b'href="/admin"', b"practice.svg")
        ):
            raise ReleaseError("public_homepage_missing")
    denied = client.get("/api/health")
    paused = profile == "public-paused"
    private = client.get("/setup" if paused else "/interview")
    if (
        denied.status_code != 401
        or "X-ShortCoat-Revision" in denied.headers
        or "X-ShortCoat-Access" in denied.headers
        or private.status_code != 303
        or private.headers.get("location") != "/sign-in"
        or client.get("/", headers={"Host": "wrong.example.test"}).status_code != 403
        or client.post("/internal/events", headers=operator).status_code != (404 if paused else 401)
    ):
        raise ReleaseError("public_boundary_unverified")
    if paused:
        config = client.get("/api/config")
        if (
            config.status_code != 200
            or config.headers.get("X-ShortCoat-Interviews") != "paused"
            or config.headers.get("Cache-Control") != "no-store"
            or client.get("/api/auth/me").status_code != 401
            or client.get("/api/admin/admission").status_code != 401
            or client.get("/api/allowance").status_code != 404
            or client.get("/interview").status_code != 404
            or any(
                client.post(path, headers={"Origin": str(client.base_url).rstrip("/")}).status_code
                != 404
                for path in ("/api/admin/admission", "/api/cv/parse", "/api/interview/start")
            )
        ):
            raise ReleaseError("pause_unverified")
    health = client.get("/api/health", headers=operator)
    if (
        health.status_code != 200
        or health.headers.get("X-ShortCoat-Revision") != sha
        or health.headers.get("X-ShortCoat-Access") != profile
        or health.json() != {"status": "ok"}
    ):
        raise ReleaseError("public_health_unverified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("sha")
    parser.add_argument(
        "profile", choices=["public-synthetic", "public-production", "public-paused"]
    )
    args = parser.parse_args()
    _probe(args.sha, args.profile)
    print(_SUCCESS)
