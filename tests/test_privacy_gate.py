"""Negative controls for the gate itself, using only deliberately synthetic leaks."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from scripts.privacy_gate import REQUIRED, PrivacyGate, critical


def test_critical_flow_sources_exist() -> None:
    root = Path(__file__).resolve().parents[1]
    assert all((root / path).is_file() for path in REQUIRED)


@pytest.mark.parametrize("skipped,xfail", [(True, False), (False, True)])
def test_gate_rejects_skipped_and_expected_failure_privacy_flows(
    skipped: bool, xfail: bool
) -> None:
    gate = PrivacyGate()
    values: dict[str, object] = {"nodeid": REQUIRED[0] + "::test_synthetic", "skipped": skipped}
    if xfail:
        values["wasxfail"] = "synthetic"
    gate.pytest_runtest_logreport(cast(pytest.TestReport, SimpleNamespace(**values)))
    assert gate.omitted


def test_critical_membership_does_not_depend_on_parameter_content() -> None:
    assert critical(REQUIRED[0] + "::test_synthetic[private synthetic payload]")
    assert not critical("tests/test_unrelated.py::test_synthetic")


def test_deselecting_a_critical_flow_fails_gate() -> None:
    gate = PrivacyGate()
    gate.pytest_deselected([cast(pytest.Item, SimpleNamespace(nodeid=REQUIRED[0] + "::test_flow"))])
    assert gate.omitted


def test_default_run_requires_all_implemented_privacy_suites() -> None:
    gate = PrivacyGate()
    session = SimpleNamespace(
        config=SimpleNamespace(invocation_params=SimpleNamespace(args=("--cov",))), items=[]
    )
    gate.pytest_collection_finish(cast(pytest.Session, session))
    assert gate.omitted


@pytest.mark.parametrize("behavior", ["fail", "skip", "xfail"])
def test_real_pytest_gate_fails_without_retaining_payload(tmp_path: Path, behavior: str) -> None:
    root = Path(__file__).resolve().parents[1]
    suite = tmp_path / "tests/test_privacy_boundaries.py"
    suite.parent.mkdir()
    payload = "SYNTHETIC_PRIVATE_NEGATIVE_LOG_CANARY"
    suite.write_text(
        f'import pytest\ndef test_canary():\n    print("{payload}")\n'
        f'    pytest.{behavior}("{payload}")\n',
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.privacy_gate",
            "-q",
            str(suite.relative_to(tmp_path)),
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(root), "PYTEST_ADDOPTS": ""},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert payload not in result.stdout + result.stderr
