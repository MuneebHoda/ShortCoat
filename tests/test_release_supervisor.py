"""Real synthetic children only; no application worker or vendor is started."""

import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from scripts.release.common import ReleaseError, clean_environment
from scripts.release.supervisor import Child, supervise


@pytest.mark.parametrize("mode", ["exit", "timeout", "spawn"])
def test_failures_stop_all_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    processes: list[subprocess.Popen[bytes]] = []
    original = subprocess.Popen

    def track(*args: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        process: subprocess.Popen[bytes] = original(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", track)
    children = [
        Child([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, clean_environment())
    ]
    if mode != "timeout":
        argv = (
            ["/nonexistent/synthetic-child"] if mode == "spawn" else [sys.executable, "-c", "pass"]
        )
        children.append(Child(argv, tmp_path, clean_environment()))
    with pytest.raises(ReleaseError):
        supervise(children, lambda: False, startup_seconds=0.3, shutdown_seconds=0.2)
    assert processes and all(process.poll() is not None for process in processes)


def test_stop_kills_child_that_ignores_term(tmp_path: Path) -> None:
    ready = tmp_path / "ready"
    child = Child(
        [
            sys.executable,
            "-c",
            "import signal,time,pathlib;"
            "signal.signal(signal.SIGTERM,signal.SIG_IGN);"
            f"pathlib.Path({str(ready)!r}).touch();time.sleep(30)",
        ],
        tmp_path,
        clean_environment(),
    )
    stop = threading.Event()

    def check() -> bool:
        if ready.exists():
            stop.set()
            return True
        return False

    supervise([child], check, stop=stop, startup_seconds=3, shutdown_seconds=0.1)
    assert ready.exists()


def test_real_sigterm_stops_supervisor_without_restart(tmp_path: Path) -> None:
    script = """
import os, signal, sys, threading
from pathlib import Path
from scripts.release.supervisor import Child, supervise
from scripts.release.common import clean_environment
timer = threading.Timer(.3, lambda: os.kill(os.getpid(), signal.SIGTERM))
timer.start()
try:
    supervise([Child([sys.executable, '-c', 'import time; time.sleep(30)'],
                     Path.cwd(), clean_environment())], lambda: True, shutdown_seconds=.2)
finally:
    timer.cancel()
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=Path(__file__).parents[1],
        env=clean_environment(),
        capture_output=True,
        timeout=5,
    )
    assert result.returncode == 0
