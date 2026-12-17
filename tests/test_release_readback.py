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
PUBLIC_ORIGIN = "https://pilot.example.test"
HEALTH_TOKEN = "ab" * 32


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


def _public_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    sys.argv[sys.argv.index("--origin") + 1] = PUBLIC_ORIGIN
    monkeypatch.setenv("PUBLIC_ORIGIN", PUBLIC_ORIGIN)
    monkeypatch.setenv("SHORTCOAT_PUBLIC_SYNTHETIC_SHA", SHA)
    monkeypatch.setenv("SHORTCOAT_HEALTH_TOKEN", HEALTH_TOKEN)


@pytest.mark.parametrize("profile", [None, "public-synthetic", "public-production"])
def test_authenticated_probe_requires_explicit_opt_in(
    services: tuple[MagicMock, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    profile: str | None,
) -> None:
    _public_settings(monkeypatch)
    tls, lk = services
    headers = {"Cache-Control": "no-cache"}
    if profile == "public-production":
        monkeypatch.delenv("SHORTCOAT_PUBLIC_SYNTHETIC_SHA")
        monkeypatch.setenv("SHORTCOAT_PUBLIC_PRODUCTION_SHA", SHA)
    if profile:
        sys.argv.append(f"--{profile}")
        headers.update({"Host": "pilot.example.test", "Authorization": f"Bearer {HEALTH_TOKEN}"})
        anonymous = MagicMock()
        denied = anonymous.getresponse.return_value.__enter__.return_value
        denied.status = 401
        denied.getheader.return_value = None
        tls.side_effect = [anonymous, tls.return_value]
        verified = tls.return_value.getresponse.return_value.__enter__.return_value
        verified.getheader.side_effect = [profile, SHA]
    assert readback.main() == 0
    if profile:
        anonymous.request.assert_called_once_with(
            "GET", "/api/health", headers={"Cache-Control": "no-cache"}
        )
        anonymous.close.assert_called_once()
    assert tls.call_count == (2 if profile else 1)
    tls.assert_called_with("pilot.example.test", None, timeout=10)
    tls.return_value.request.assert_called_once_with("GET", "/api/health", headers=headers)
    lk.assert_called_once()
    assert HEALTH_TOKEN not in repr(lk.call_args)
    assert capsys.readouterr() == ("readback: web_and_worker_verified\n", "")


@pytest.mark.parametrize("fault", ["conflict", "wrong_pin", "both_flags", "pilot_header", "worker"])
def test_production_readback_rejects_profile_or_identity_mismatch(
    services: tuple[MagicMock, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fault: str,
) -> None:
    _public_settings(monkeypatch)
    sys.argv.append("--public-production")
    tls, lk = services
    if fault == "both_flags":
        sys.argv.append("--public-synthetic")
        with pytest.raises(SystemExit) as rejected:
            readback.main()
        assert rejected.value.code == 2
        tls.assert_not_called()
        lk.assert_not_called()
        return
    if fault != "conflict":
        monkeypatch.delenv("SHORTCOAT_PUBLIC_SYNTHETIC_SHA")
    monkeypatch.setenv("SHORTCOAT_PUBLIC_PRODUCTION_SHA", "b" * 40 if fault == "wrong_pin" else SHA)
    first = MagicMock()
    denied = first.getresponse.return_value.__enter__.return_value
    denied.status = 401
    denied.getheader.return_value = None
    tls.side_effect = [first, tls.return_value]
    verified = tls.return_value.getresponse.return_value.__enter__.return_value
    verified.getheader.side_effect = [
        "public-synthetic" if fault == "pilot_header" else "public-production",
        SHA,
    ]
    if fault == "worker":
        lk.return_value = json.dumps({"versions": []})
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")
    assert tls.call_count == (0 if fault in {"conflict", "wrong_pin"} else 2)
    assert lk.call_count == (1 if fault == "worker" else 0)


@pytest.mark.parametrize("status,stamp", [(200, SHA), (302, None), (401, SHA), (401, None)])
def test_public_readback_rejects_wrong_profile_or_leaked_stamp(
    services: tuple[MagicMock, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status: int,
    stamp: str | None,
) -> None:
    _public_settings(monkeypatch)
    sys.argv.append("--public-synthetic")
    tls, lk = services
    first = MagicMock()
    denied = first.getresponse.return_value.__enter__.return_value
    denied.status = status
    denied.getheader.return_value = stamp
    tls.side_effect = [first, tls.return_value]
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")
    first.request.assert_called_once_with(
        "GET", "/api/health", headers={"Cache-Control": "no-cache"}
    )
    assert tls.call_count == (2 if status == 401 and stamp is None else 1)
    lk.assert_not_called()


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("PUBLIC_ORIGIN", None),
        ("PUBLIC_ORIGIN", "https://different.example.test"),
        ("SHORTCOAT_PUBLIC_SYNTHETIC_SHA", "b" * 40),
        ("SHORTCOAT_HEALTH_TOKEN", None),
        ("SHORTCOAT_HEALTH_TOKEN", "invalid"),
        ("AGENT_SHARED_SECRET", HEALTH_TOKEN),
    ],
)
def test_authenticated_probe_rejects_bad_binding_before_tls(
    services: tuple[MagicMock, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setting: str,
    value: str | None,
) -> None:
    _public_settings(monkeypatch)
    sys.argv.append("--public-synthetic")
    if value is None:
        monkeypatch.delenv(setting)
    else:
        monkeypatch.setenv(setting, value)
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")
    for service in services:
        service.assert_not_called()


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


@pytest.mark.parametrize("authenticated", [False, True])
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
    monkeypatch: pytest.MonkeyPatch,
    authenticated: bool,
    status: int,
    revision: str | None,
    body: bytes,
) -> None:
    tls, lk = services
    if authenticated:
        _public_settings(monkeypatch)
        sys.argv.append("--public-synthetic")
        anonymous = MagicMock()
        denied = anonymous.getresponse.return_value.__enter__.return_value
        denied.status = 401
        denied.getheader.return_value = None
        tls.side_effect = [anonymous, tls.return_value]
    response = tls.return_value.getresponse.return_value.__enter__.return_value
    response.status = status
    response.getheader.side_effect = ["public-synthetic", revision] if authenticated else [revision]
    response.read.return_value = body
    assert readback.main() == 1
    assert capsys.readouterr() == (FAILED, "")
    assert tls.call_count == (2 if authenticated else 1)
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
