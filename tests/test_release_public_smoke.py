"""Offline-only rehearsal tests. No hosted accounts or services."""

import os
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from matchwise_web import _revision
from matchwise_web.main import create_app
from pydantic import SecretStr

from scripts.release import handoff, public_smoke, run
from scripts.release.common import ReleaseError
from tests.test_public_release import ENV
from tests.test_release_handoff import bundle
from tests.test_release_manifest import release

SHA = "c" * 40
HOST = "pilot.example.test"


@pytest.mark.parametrize("fault", ["none", "unsupported", "private_child"])
def test_only_the_guarded_launcher_passes_rehearsal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    web = tmp_path / "web"
    release(web, SHA)
    monkeypatch.chdir(web)
    settings = ENV | {"SHORTCOAT_PUBLIC_SYNTHETIC_SHA": SHA}
    with patch.dict(os.environ, settings, clear=True):
        if fault == "unsupported":
            with (
                patch.object(run, "main", return_value=1),
                pytest.raises(ReleaseError, match="launcher_unverified"),
            ):
                public_smoke._launch_environment(web, SHA)
        elif fault == "private_child":
            wrong = run.web_child(web, host="0.0.0.0", port=5000, environment=settings)
            with (
                patch.object(run, "web_child", return_value=wrong),
                pytest.raises(ReleaseError, match="launcher_mismatch"),
            ):
                public_smoke._launch_environment(web, SHA)
        else:
            child = public_smoke._launch_environment(web, SHA)
            assert child["SHORTCOAT_PUBLIC_SYNTHETIC_SHA"] == SHA
            assert "SHORTCOAT_HEALTH_TOKEN" in child


@pytest.mark.parametrize("fault", ["", "role", "revision", "credential", "home", "entry"])
def test_packaged_route_expectations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    home = tmp_path / "public-site"
    home.mkdir()
    (home / "index.html").write_text(
        "unlinked"
        if fault == "home"
        else '<a href="/admin"></a><a href="/sign-in"></a>practice.svg'
    )
    (home / "privacy.html").write_text("Synthetic notice")
    if fault != "entry":
        (tmp_path / "assets").mkdir()
        (tmp_path / "assets/index-AbCd1234.js").write_text("")
        (tmp_path / "index.html").write_text('<script src="/assets/index-AbCd1234.js"></script>')
    monkeypatch.setattr(_revision, "GIT_SHA", "b" * 40 if fault == "revision" else SHA)
    guard = None if fault == "role" else (HOST, SecretStr("synthetic"))
    app = create_app(frontend_root=tmp_path, public_pilot=guard)
    client = TestClient(app, base_url=f"https://{HOST}", follow_redirects=False)
    try:
        if fault:
            with pytest.raises(ReleaseError):
                public_smoke._check_routes(
                    client, SHA, "wrong" if fault == "credential" else "synthetic"
                )
        else:
            public_smoke._check_routes(client, SHA, "synthetic")
            with pytest.raises(ReleaseError, match="public_health_unverified"):
                public_smoke._check_routes(client, SHA, "synthetic", "public-production")
    finally:
        client.close()


def test_private_only_release_fails_before_launch(tmp_path: Path) -> None:
    with patch.object(public_smoke, "command") as command:
        with pytest.raises(ReleaseError, match="missing_public_profile"):
            public_smoke.check_public_package(tmp_path, SHA, profile="public-synthetic")
        (tmp_path / "scripts/release").mkdir(parents=True)
        (tmp_path / "scripts/release/public_synthetic.py").write_text("")
        with pytest.raises(ReleaseError, match="missing_public_guard"):
            public_smoke.check_public_package(tmp_path, SHA, profile="public-synthetic")
        command.assert_not_called()


def test_rehearsal_uses_only_disposable_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "scripts/release").mkdir(parents=True)
    (tmp_path / "scripts/release/public_synthetic.py").write_text("")
    monkeypatch.setenv("SHORTCOAT_HEALTH_TOKEN", "synthetic-ambient")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://other.example.test")

    def unpack(root: Path, site: Path) -> None:
        (site / "matchwise_web").mkdir()
        (site / "matchwise_web/public_pilot.py").write_text("")

    with (
        patch.object(public_smoke, "unpack_wheels", unpack),
        patch.object(public_smoke, "command", return_value="unexpected") as command,
        pytest.raises(ReleaseError, match="unverified"),
    ):
        public_smoke.check_public_package(tmp_path, SHA, profile="public-synthetic")
    argv, cwd = command.call_args.args
    assert argv == [
        sys.executable,
        "-B",
        "-P",
        str(Path(public_smoke.__file__).resolve()),
        SHA,
        "public-synthetic",
    ]
    assert cwd == tmp_path.resolve()
    env = command.call_args.kwargs["environment"]
    assert set(env) == {"HOME", "PYTHONNOUSERSITE", "PYTHONPATH"}
    assert env["PYTHONPATH"].split(os.pathsep) == [env["HOME"], str(cwd)]
    assert not Path(env["HOME"]).exists()


@pytest.mark.parametrize("change", ["profile", "command", "port"])
def test_public_template_rejects_scope_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    template = handoff.PUBLIC_TEMPLATE
    copy = tmp_path / template.name
    private = "replit-staging.toml.example"
    shutil.copyfile(template.with_name(private), tmp_path / private)
    text = template.read_text()
    if change == "profile":
        text = text.replace("--profile public-synthetic", "--profile synthetic")
    elif change == "command":
        text = text.replace("sha256sum -c SHA256SUMS", "echo unchecked")
    else:
        text += "\n[[ports]]\nlocalPort = 4000\nexternalPort = 81\n"
    copy.write_text(text)
    monkeypatch.setattr(handoff, "PUBLIC_TEMPLATE", copy)
    output = tmp_path / "out"
    with pytest.raises(ReleaseError, match="template|deployment"):
        handoff.prepare(
            bundle(tmp_path, "a"), bundle(tmp_path, "b"), output, profile="public-synthetic"
        )
    assert not output.exists()
