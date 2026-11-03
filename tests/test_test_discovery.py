"""Package-local failures must reach the normal repository test command."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("package", ["core", "agent"])
def test_standard_invocation_discovers_package_failure(tmp_path: Path, package: str) -> None:
    root = Path(__file__).resolve().parents[1]
    shutil.copyfile(root / "pyproject.toml", tmp_path / "pyproject.toml")
    for directory in ("core", "web", "agent", "tests"):
        (tmp_path / directory).mkdir()
    for source in ("core/matchwise_core", "web/matchwise_web", "agent/matchwise_agent", "scripts"):
        source_path = tmp_path / source
        source_path.mkdir()
        (source_path / "__init__.py").touch()
    # A passing root test prevents pytest's no-tests fallback from hiding an omission.
    (tmp_path / "tests/test_synthetic_governance.py").write_text("def test_baseline():\n    pass\n")
    package_tests = tmp_path / package / "tests"
    package_tests.mkdir()
    (package_tests / "test_synthetic_failure.py").write_text(
        'def test_package_failure():\n    assert False, "synthetic package-local failure"\n'
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov",
            "--cov-report=term-missing",
            "--cov-report=xml",
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTEST_ADDOPTS": "", "COVERAGE_FILE": str(tmp_path / ".coverage")},
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == pytest.ExitCode.TESTS_FAILED, result.stdout + result.stderr
    assert f"{package}/tests/test_synthetic_failure.py::test_package_failure" in result.stdout
    assert "1 failed, 1 passed" in result.stdout
