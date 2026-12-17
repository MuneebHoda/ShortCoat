"""Fail closed when an implemented privacy flow is skipped, deselected or omitted.

Failure diagnostics are left intact: every critical suite uses synthetic data
only, and hiding assertion or setup errors would make CI failures (including a
missing disposable PostgreSQL server) impossible to diagnose.
"""

from pathlib import Path

import pytest

# These are implemented flows, not placeholders or vendor-console evidence.
REQUIRED = (
    "tests/test_e2e_boundaries.py",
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


def suite(nodeid: str) -> str:
    """The static file part of a node id; parameter values are never reported."""
    return nodeid.split("::", 1)[0].replace("\\", "/")


def critical(nodeid: str) -> bool:
    return suite(nodeid) in REQUIRED


class PrivacyGate:
    def __init__(self) -> None:
        self.omitted: set[str] = set()

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        # Focused developer runs are supported. The normal no-path CI invocation
        # must collect every critical suite, even if -k/-m or ignore rules change.
        if session.config.invocation_params.args and any(
            Path(str(arg).split("::", 1)[0]).exists()
            for arg in session.config.invocation_params.args
            if not str(arg).startswith("-")
        ):
            return
        collected = {suite(item.nodeid) for item in session.items}
        self.omitted.update(set(REQUIRED) - collected)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if critical(report.nodeid) and (report.skipped or hasattr(report, "wasxfail")):
            self.omitted.add(suite(report.nodeid))

    def pytest_deselected(self, items: list[pytest.Item]) -> None:
        self.omitted.update(suite(item.nodeid) for item in items if critical(item.nodeid))

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: object) -> None:
        # xdist forwards individual test reports, but collection and deselection
        # happen on the workers. A missing worker summary cannot certify the run.
        output = getattr(node, "workeroutput", {})
        omitted = output.get("privacy_omissions")
        if not isinstance(omitted, list) or any(path not in REQUIRED for path in omitted):
            self.omitted.update(REQUIRED)
        else:
            self.omitted.update(omitted)

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        output = getattr(session.config, "workeroutput", None)
        if output is not None:
            output["privacy_omissions"] = sorted(self.omitted)
        if self.omitted:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
            reporter = session.config.pluginmanager.get_plugin("terminalreporter")
            if reporter is not None:
                reporter.write_line(
                    "Privacy gate failed: implemented critical flows were skipped, "
                    "expected to fail, deselected or not collected:"
                )
                for path in sorted(self.omitted):
                    reporter.write_line(f"  {path}")


def pytest_configure(config: pytest.Config) -> None:
    config.pluginmanager.register(PrivacyGate(), "privacy-no-omissions")
