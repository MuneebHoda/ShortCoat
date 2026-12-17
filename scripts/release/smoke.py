"""Exercise packaged code on localhost with mock configuration and no credentials."""

import argparse
import json
import re
import socket
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from .common import ReleaseError
from .manifest import verify
from .run import web_ready
from .supervisor import Child, process_environment, supervise


def unpack_wheels(root: Path, site: Path) -> None:
    for wheel in sorted(root.glob("wheels/*.whl")):
        with zipfile.ZipFile(wheel) as archive:
            for info in archive.infolist():
                path = PurePosixPath(info.filename)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in info.filename
                    or (info.external_attr >> 16) & 0o170000 == 0o120000
                    or info.file_size > 20_000_000
                ):
                    raise ReleaseError("unsafe_wheel")
            archive.extractall(site)


def smoke(root: Path, sha: str) -> None:
    manifest = verify(root, sha)
    with tempfile.TemporaryDirectory(prefix="shortcoat-smoke-") as directory:
        site = Path(directory)
        unpack_wheels(root, site)
        with socket.socket() as bound:
            bound.bind(("127.0.0.1", 0))
            port = bound.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        environment = process_environment(
            "web",
            {
                "APP_ENV": "development",
                "MOCK_MODE": "true",
                "AVATAR_MODE": "none",
                "DEV_AUDIO_ENABLED": "false",
                "PUBLIC_ORIGIN": origin,
            },
        )
        # This extraction is a disposable test, NOT the deployment install method.
        environment["PYTHONPATH"] = str(site) + ":" + str(root)
        stop = threading.Event()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def get(path: str, *, bad_origin: bool = False) -> tuple[int, bytes]:
            request = urllib.request.Request(origin + path)
            if bad_origin:
                request = urllib.request.Request(
                    origin + path,
                    data=b"{}",
                    headers={
                        "Origin": "https://unapproved.invalid",
                        "Content-Type": "application/json",
                    },
                )
            try:
                with opener.open(request, timeout=1) as response:
                    return response.status, response.read()
            except urllib.error.HTTPError as error:
                return error.code, error.read()

        def ready() -> bool:
            if not web_ready(port, manifest.git_sha):
                return False
            for route, expected in (
                ("/api/config", 200),
                ("/api/auth/me", 503),
                ("/privacy", 200),
                ("/admin", 200),
                ("/sign-in", 200),
                ("/setup/device-check", 200),
                ("/interview", 200),
                ("/instruction-sets/RELEASE", 404),
                ("/public-site/index.html", 404),
            ):
                if get(route)[0] != expected:
                    raise ReleaseError("mock_route_failed")
            if get("/api/auth/code", bad_origin=True)[0] != 403:
                raise ReleaseError("origin_guard_failed")
            config = json.loads(get("/api/config")[1])
            if any(key in config for key in ("databaseUrl", "apiKey", "sessionSecret")):
                raise ReleaseError("unsafe_public_configuration")
            html = get("/sign-in")[1].decode()
            # Rollback also smokes verified older packages whose root was the client shell.
            if any(name.startswith("client/dist/public-site/") for name in manifest.files):
                pages = root / "client/dist/public-site"
                for name in (
                    "index.html",
                    "privacy.html",
                    "site.css",
                    "practice.svg",
                    "favicon.svg",
                ):
                    status, content = get("/" if name == "index.html" else f"/{name}")
                    if status != 200 or not content or content != (pages / name).read_bytes():
                        raise ReleaseError("public_page_failed")
            elif get("/") != (200, html.encode()):
                raise ReleaseError("legacy_homepage_failed")
            assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
            if not assets or any(get(asset)[0] != 200 for asset in assets):
                raise ReleaseError("static_asset_failed")
            stop.set()
            return True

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
                str(port),
                "--workers",
                "1",
                "--no-access-log",
                "--no-proxy-headers",
            ],
            root,
            environment,
        )
        supervise([child], ready, stop=stop)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--expected-sha", required=True)
    args = parser.parse_args()
    try:
        smoke(args.release.resolve(), args.expected_sha)
    except (ReleaseError, OSError, ValueError):
        print("release: offline_smoke_failed")
        return 1
    print("release: packaged_web_mock_smoke_passed (no live worker tested)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
