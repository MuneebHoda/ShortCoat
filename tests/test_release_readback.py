"""Synthetic release evidence only. Neither the website nor the CLI is contacted."""

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.release import readback
from scripts.release.agent_image import AgentBuild
from scripts.release.common import ReleaseError

SHA = "a" * 40
VERSION = "synthetic+12345678"
ACTIVE = {
    "active": True,
    "current": True,
    "status": "Available",
    "version": "synthetic",
    "attributes": {"git_commit": SHA, "instruction_version": VERSION},
}
FAILED = "readback: verification_failed\n"


@pytest.fixture
def services(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[MagicMock, MagicMock]]:
    build = AgentBuild(
        git_sha=SHA,
        instruction_version=VERSION,
        instruction_scope=("synthetic",),
        context_bytes=1,
        context_sha256="b" * 64,
        file_count=1,
    )
    metadata = tmp_path / "agent-build.json"
    metadata.write_text(build.model_dump_json())
    config = tmp_path / "private.toml"
    config.write_text('[project]\nsubdomain = "synthetic"\n[agent]\nid = "synthetic"\n')
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "readback",
            "--sha",
            SHA,
            "--origin",
            "https://synthetic.invalid:8443/",
            "--lk-config",
            str(config),
            "--agent-build",
            str(metadata),
        ],
    )
    with patch.object(readback, "HTTPSConnection") as tls, patch.object(readback, "command") as lk:
        response = tls.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.getheader.return_value = SHA
        response.read.return_value = b'{"status":"ok"}'
        lk.return_value = json.dumps({"versions": [{"version": "old"}, ACTIVE]})
        yield tls, lk


def test_readback_uses_only_expected_requests(
    services: tuple[MagicMock, MagicMock], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tls, lk = services
    assert readback.main() == 0
    tls.assert_called_once_with("synthetic.invalid", 8443, timeout=10)
    tls.return_value.request.assert_called_once_with(
        "GET", "/api/health", headers={"Cache-Control": "no-cache"}
    )
    response = tls.return_value.getresponse.return_value.__enter__.return_value
    response.getheader.assert_called_once_with("X-ShortCoat-Revision")
    tls.return_value.close.assert_called_once()
    lk.assert_called_once_with(
        ["lk", "--config", "private.toml", "--yes", "--quiet", "agent", "versions", "--json"],
        tmp_path,
        timeout=30,
    )
    assert capsys.readouterr() == ("readback: web_and_worker_verified\n", "")


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--sha", "a" * 7),
        ("--sha", "b" * 40),
        ("--origin", "http://synthetic.invalid"),
        ("--origin", "https://private@synthetic.invalid"),
        ("--origin", "https://synthetic.invalid/private"),
        ("--origin", "https://synthetic.invalid?private"),
        ("--origin", "https://synthetic.invalid#private"),
        ("--origin", "https://synthetic.invalid:65536"),
        ("--origin", "https://synthetic.invalid\n"),
    ],
)
def test_invalid_input_never_contacts_services(
    services: tuple[MagicMock, MagicMock],
    capsys: pytest.CaptureFixture[str],
    option: str,
    value: str,
) -> None:
    sys.argv[sys.argv.index(option) + 1] = value
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")
    for service in services:
        service.assert_not_called()


@pytest.mark.parametrize(
    ("status", "revision", "body"),
    [
        (302, SHA, b'{"status":"ok"}'),
        (200, None, b'{"status":"ok"}'),
        (200, "b" * 40, b'{"status":"ok"}'),
        (200, f"{SHA}, {SHA}", b'{"status":"ok"}'),
        (200, SHA, b'{"status":"ok","private":true}'),
        (200, SHA, b'{"status":"stale","status":"ok"}'),
        (200, SHA, b"private"),
        (200, SHA, b'{"status":"ok"}' + b" " * 1024),
    ],
)
def test_web_rejects_redirects_or_invalid_evidence(
    services: tuple[MagicMock, MagicMock],
    capsys: pytest.CaptureFixture[str],
    status: int,
    revision: str | None,
    body: bytes,
) -> None:
    tls, lk = services
    response = tls.return_value.getresponse.return_value.__enter__.return_value
    response.status = status
    response.getheader.return_value = revision
    response.read.return_value = body
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")
    tls.return_value.request.assert_called_once()
    tls.return_value.close.assert_called_once()
    lk.assert_not_called()


@pytest.mark.parametrize(
    "versions",
    [
        [],
        [ACTIVE, ACTIVE],
        [ACTIVE, {"active": True}],
        [ACTIVE, {"current": True}],
        [ACTIVE, None],
        [{**ACTIVE, "current": 1}],
        [{**ACTIVE, "active": False}],
        [{**ACTIVE, "status": "pending"}],
        [{**ACTIVE, "version": ""}],
        [{**ACTIVE, "attributes": None}],
        [{**ACTIVE, "attributes": {"git_commit": SHA, "instruction_version": "stale"}}],
        [{**ACTIVE, "attributes": {"git_commit": "b" * 40, "instruction_version": VERSION}}],
    ],
)
def test_worker_requires_one_available_current_match(
    services: tuple[MagicMock, MagicMock], capsys: pytest.CaptureFixture[str], versions: object
) -> None:
    _, lk = services
    lk.return_value = json.dumps({"versions": versions})
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")


@pytest.mark.parametrize(
    "settings", ['[agent]\nid = "private"', '[project]\nsubdomain = "private"', "malformed"]
)
def test_no_default_project_or_agent(
    services: tuple[MagicMock, MagicMock],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    settings: str,
) -> None:
    (tmp_path / "private.toml").write_text(settings)
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")
    for service in services:
        service.assert_not_called()


def test_no_private_diagnostics(
    services: tuple[MagicMock, MagicMock], capsys: pytest.CaptureFixture[str]
) -> None:
    tls, lk = services
    lk.side_effect = ReleaseError("private")
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")
    tls.side_effect = OSError("private")
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")
    sys.argv.append("private")
    with pytest.raises(SystemExit) as error:
        readback.main()
    assert error.value.code == 2
    assert capsys.readouterr() == ("", "readback: invalid_arguments\n")
