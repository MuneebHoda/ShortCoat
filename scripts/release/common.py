"""Small, content-free tooling boundary shared by release commands."""

import hashlib
import os
import subprocess
from pathlib import Path


class ReleaseError(RuntimeError):
    """Only fixed codes may cross the command-line boundary."""


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def clean_environment() -> dict[str, str]:
    # Never inherit app credentials, database URLs, npm tokens or vendor flags.
    result = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    result.update(
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONHASHSEED="0",
        UV_PYTHON_DOWNLOADS="never",
        TZ="UTC",
        LC_ALL="C.UTF-8",
    )
    return result


def command(
    args: list[str], cwd: Path, *, environment: dict[str, str] | None = None, timeout: int = 300
) -> str:
    try:
        result = subprocess.run(
            args,
            cwd=cwd,
            env=environment if environment is not None else clean_environment(),
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        raise ReleaseError("command_failed") from None
