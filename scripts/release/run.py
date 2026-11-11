"""Start a verified localhost-only mock web process; live staging stays blocked."""

import argparse
import sys
import urllib.error
import urllib.request
from pathlib import Path

from .common import ReleaseError, command
from .manifest import verify
from .preflight import STAGING_BLOCKERS
from .supervisor import Child, process_environment, supervise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--profile", choices=["mock-web", "staging"], required=True)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        root = args.release.resolve()
        verify(root, args.expected_sha)
        if args.profile == "staging":
            print("release: staging_blocked " + ",".join(STAGING_BLOCKERS))
            return 2
        if not 1024 <= args.port <= 65535:
            raise ReleaseError("invalid_port")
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
        origin = f"http://127.0.0.1:{args.port}"
        env = process_environment(
            "web",
            {
                "APP_ENV": "development",
                "MOCK_MODE": "true",
                "DEV_AUDIO_ENABLED": "false",
                "AVATAR_MODE": "none",
                "PUBLIC_ORIGIN": origin,
            },
        )
        child = Child(
            [
                sys.executable,
                "-B",
                "-m",
                "uvicorn",
                "matchwise_web.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(args.port),
                "--workers",
                "1",
                "--no-access-log",
                "--no-proxy-headers",
            ],
            root,
            env,
        )

        def ready() -> bool:
            try:
                with urllib.request.urlopen(origin + "/api/health", timeout=0.5) as response:
                    return bool(response.status == 200)
            except (urllib.error.URLError, TimeoutError):
                return False

        supervise([child], ready)
    except (ReleaseError, OSError, ValueError):
        print("release: startup_failed")
        return 1
    print("release: stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
