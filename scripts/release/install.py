"""Install a verified private bundle into an explicitly selected managed interpreter."""

import argparse
import importlib.util
import sys
import zipfile
from pathlib import Path

from .common import ReleaseError, command
from .manifest import verify


def install_commands(root: Path, python: str) -> list[list[str]]:
    wheels = sorted(root.glob("wheels/*.whl"))
    if len(wheels) != 3:
        raise ReleaseError("workspace_wheels_missing")
    return [
        [
            "uv",
            "pip",
            "install",
            "--python",
            python,
            "--require-hashes",
            "-r",
            str(root / "runtime-requirements.txt"),
        ],
        ["uv", "pip", "install", "--python", python, "--no-deps", "--reinstall", *map(str, wheels)],
    ]


def verify_installed(root: Path) -> None:
    """All three wheels currently share version 0.1.0; version checks alone lie."""
    for wheel in root.glob("wheels/*.whl"):
        with zipfile.ZipFile(wheel) as archive:
            for name in archive.namelist():
                parts = Path(name).parts
                if len(parts) < 2 or parts[0] not in {
                    "matchwise_core",
                    "matchwise_web",
                    "matchwise_agent",
                }:
                    continue
                if name.endswith("/"):
                    continue
                spec = importlib.util.find_spec(parts[0])
                if spec is None or spec.origin is None:
                    raise ReleaseError("installed_package_missing")
                installed = Path(spec.origin).parent.joinpath(*parts[1:])
                if not installed.is_file() or installed.read_bytes() != archive.read(name):
                    raise ReleaseError("installed_package_mismatch")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--python", required=True)
    args = parser.parse_args()
    try:
        root = args.release.resolve()
        manifest = verify(root, args.expected_sha)
        if command(["uv", "--version"], root).split()[1] != manifest.tools["uv"]:
            raise ReleaseError("toolchain_mismatch")
        version = command(
            [args.python, "-c", "import platform; print(platform.python_version())"], root
        )
        if version != manifest.tools["python"]:
            raise ReleaseError("python_version_mismatch")
        for argv in install_commands(root, args.python):
            command(argv, root)
    except (ReleaseError, OSError, ValueError):
        print("release: install_failed")
        return 1
    print("release: installed (no services started or databases changed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
