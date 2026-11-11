"""Fail closed on omitted privacy flows; suppress private failure diagnostics."""

from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

# These are implemented flows, not placeholders or vendor-console evidence.
REQUIRED = (
    "tests/test_interview_flow.py",
    "tests/test_privacy_boundaries.py",
    "web/tests/test_cv_http.py",
    "web/tests/test_cv_parser.py",
    "web/tests/test_cv_service.py",
    "web/tests/test_setup_gateway_http.py",
    "web/tests/test_composed_interview.py",
    "web/tests/test_http_security.py",
    "web/tests/test_db_inputs.py",
    "web/tests/test_db_postgres.py",
    "web/tests/test_analytics_http.py",
    "web/tests/test_analytics_store.py",
    "web/tests/test_surveys.py",
    "agent/tests/test_audio_runtime.py",
    "agent/tests/test_audio_observability.py",
    "agent/tests/test_report_evaluation_adapter.py",
    "agent/tests/test_report_delivery.py",
    "core/tests/test_report_evaluation.py",
    "core/tests/test_selection_projection.py",
)


def critical(nodeid: str) -> bool:
    return nodeid.split("::", 1)[0].replace("\\", "/") in REQUIRED


class PrivacyGate:
    def __init__(self) -> None:
        self.omitted = False

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        # Focused developer runs are supported. The normal no-path CI invocation
        # must collect every critical suite, even if -k/-m or ignore rules change.
        if session.config.invocation_params.args and any(
            Path(str(arg).split("::", 1)[0]).exists()
            for arg in session.config.invocation_params.args
            if not str(arg).startswith("-")
        ):
            return
        collected = {item.nodeid.split("::", 1)[0].replace("\\", "/") for item in session.items}
        if not set(REQUIRED) <= collected:
            self.omitted = True

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if critical(report.nodeid) and (report.skipped or hasattr(report, "wasxfail")):
            self.omitted = True

    def pytest_deselected(self, items: list[pytest.Item]) -> None:
        if any(critical(item.nodeid) for item in items):
            self.omitted = True

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        if self.omitted:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
            reporter = session.config.pluginmanager.get_plugin("terminalreporter")
            if reporter is not None:
                reporter.write_line(
                    "Privacy gate failed: an implemented critical flow was omitted."
                )


def pytest_configure(config: pytest.Config) -> None:
    config.pluginmanager.register(PrivacyGate(), "privacy-no-omissions")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[Any]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    if critical(report.nodeid):
        # Pytest's assertion rewriting and captured logs may echo the very leak
        # being detected. CI retains only the static file/test name and outcome.
        report.sections = []
        report.nodeid = report.nodeid.split("[", 1)[0]
        if hasattr(report, "wasxfail"):
            report.wasxfail = "Privacy flow must not be expected to fail."
        if report.skipped:
            report.longrepr = (report.nodeid.split("::", 1)[0], 0, "Privacy flow omitted.")
        elif report.failed:
            report.longrepr = (
                "Privacy regression failed or omitted; private diagnostics suppressed."
            )
    return report
