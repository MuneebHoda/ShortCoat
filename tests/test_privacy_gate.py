"""Negative controls for the privacy gate itself."""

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
    assert gate.omitted == {REQUIRED[0]}


def test_critical_membership_does_not_depend_on_parameter_content() -> None:
    assert critical(REQUIRED[0] + "::test_synthetic[private synthetic payload]")
    assert not critical("tests/test_unrelated.py::test_synthetic")


def test_deselecting_a_critical_flow_fails_gate() -> None:
    gate = PrivacyGate()
    gate.pytest_deselected([cast(pytest.Item, SimpleNamespace(nodeid=REQUIRED[0] + "::test_flow"))])
    assert gate.omitted == {REQUIRED[0]}


def test_default_run_requires_all_implemented_privacy_suites() -> None:
    gate = PrivacyGate()
    session = SimpleNamespace(
        config=SimpleNamespace(invocation_params=SimpleNamespace(args=("--cov",))), items=[]
    )
    gate.pytest_collection_finish(cast(pytest.Session, session))
    assert gate.omitted == set(REQUIRED)


@pytest.mark.parametrize("behavior", ["fail", "skip", "xfail"])
def test_real_pytest_gate_fails_and_keeps_diagnostics(tmp_path: Path, behavior: str) -> None:
    root = Path(__file__).resolve().parents[1]
    suite = tmp_path / "tests/test_privacy_boundaries.py"
    suite.parent.mkdir()
    reason = "SYNTHETIC_DIAGNOSTIC_REASON"
    suite.write_text(
        f'import pytest\ndef test_canary():\n    pytest.{behavior}("{reason}")\n',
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
            "-rA",
            str(suite.relative_to(tmp_path)),
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(root), "PYTEST_ADDOPTS": ""},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    output = result.stdout + result.stderr
    # Failure details stay visible so CI failures can be diagnosed.
    assert reason in output
    if behavior != "fail":
        assert "Privacy gate failed" in output
        assert "  tests/test_privacy_boundaries.py" in output
