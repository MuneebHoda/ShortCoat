"""Fictional, offline evidence for a web-only release. No provider connections."""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest
from fastapi.testclient import TestClient
from matchwise_web import _revision

from scripts.release import handoff, paused, promotion, public_smoke, readback, rollback, run
from scripts.release.common import ReleaseError
from scripts.release.public_synthetic import probe_headers
from tests.test_public_release import ORIGIN, PRODUCTION, SHA, TOKEN
from tests.test_release_handoff import bundle
from tests.test_release_manifest import release

PIN = "SHORTCOAT_PUBLIC_PAUSED_SHA"
PROFILE = "public-paused"
ENV = {
    **{key: value for key, value in PRODUCTION.items() if key != "SHORTCOAT_PUBLIC_PRODUCTION_SHA"},
    PIN: SHA,
}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        (PIN, ""),
        (PIN, "c" * 40),
        ("SHORTCOAT_PRIVATE_SYNTHETIC", "true"),
        ("SHORTCOAT_PUBLIC_PRODUCTION_SHA", SHA),
        ("SHORTCOAT_PUBLIC_SYNTHETIC_SHA", SHA),
        ("SHORTCOAT_HEALTH_TOKEN", ""),
        ("LIVEKIT_API_SECRET", TOKEN),
        ("SONIOX_API_KEY", TOKEN),
        ("SESSION_SECRET", TOKEN),
        ("PUBLIC_ORIGIN", "http://pilot.example.test"),
        ("AUTH_MODE", "email_link"),
        ("ADMIN_EMAILS", "staff@school.example,extra@school.example"),
        ("PILOT_ALLOWED_EMAILS", "staff@school.example"),
        ("ADMIN_EMAILS", ""),
        ("DEV_AUDIO_ENABLED", "true"),
        ("MOCK_MODE", "true"),
    ],
)
def test_locked_launch_requires_production_invites_and_new_pin(key: str, value: str) -> None:
    with pytest.raises(ReleaseError) as exc:
        run.public_web_environment(ENV | {key: value}, SHA, profile="public-paused")
    assert TOKEN not in str(exc.value) and "@" not in str(exc.value)


def test_pins_and_credential_are_bound_to_one_host_and_launch_mode() -> None:
    with pytest.raises(ReleaseError):
        probe_headers(ENV, SHA, "https://other.example.test", profile="public-paused")
    for profile in ("public-production", "public-synthetic"):
        with pytest.raises(ReleaseError):
            probe_headers(ENV, SHA, ORIGIN, profile=profile)
    source = ENV | {
        "ANTHROPIC_API_KEY": "fixture",
        "LIVEKIT_API_SECRET": "fixture",
        "SETUP_PLANNER_ENABLED": "true",
        "EYE_TRACKING_ENABLED": "true",
    }
    child = run.public_web_environment(source, SHA, profile="public-paused")
    assert child[PIN] == SHA
    assert child["SETUP_PLANNER_ENABLED"] == child["EYE_TRACKING_ENABLED"] == "false"
    assert not {"ANTHROPIC_API_KEY", "AGENT_SHARED_SECRET", "LIVEKIT_API_SECRET"} & child.keys()
    assert run.public_web_environment(child, SHA, profile="public-paused") == child
    # Component promotion must never turn the paused profile into a worker rollout.
    pin = {"sha": SHA, "metadata_sha256": "c" * 64}
    with pytest.raises(ValueError, match="profile"):
        promotion.Selection.model_validate(
            {"profile": PROFILE, "frontend": pin, "backend": pin, "worker": pin}
        )


@pytest.mark.parametrize("profile", [PROFILE, "synthetic", "staging", "public-production"])
def test_failed_evidence_or_mixed_mode_never_spawns_child(tmp_path: Path, profile: str) -> None:
    web = tmp_path / "web"
    release(web, SHA)
    argv = ["run", "--release", str(web), "--expected-sha", SHA, "--profile", profile]
    with (
        patch.dict(os.environ, ENV, clear=True),
        patch.object(sys, "argv", argv),
        patch.object(run, "_verify_installed"),
        patch.object(paused, "check_paused", side_effect=ReleaseError("unavailable")) as check,
        patch.object(run, "supervise") as start,
    ):
        assert run.main() != 0
        start.assert_not_called()
        assert check.call_count == int(profile == PROFILE)


def test_child_rechecks_after_successful_parent_observation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web = tmp_path / "web"
    release(web, SHA)
    monkeypatch.chdir(web)
    monkeypatch.setattr(_revision, "GIT_SHA", SHA)
    with (
        patch.dict(os.environ, ENV, clear=True),
        patch.object(paused, "check_paused", side_effect=[None, ReleaseError("changed")]) as check,
    ):
        child = public_smoke._launch_environment(web, SHA, "public-paused")
        with (
            patch.dict(os.environ, child, clear=True),
            pytest.raises(ReleaseError, match="changed"),
        ):
            run.public_paused_app()
        assert check.call_args_list == [call(child), call(child)]


def test_packaged_routes_and_private_boundaries_are_required(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from matchwise_web.main import create_app

    pages = tmp_path / "public-site"
    pages.mkdir()
    (pages / "index.html").write_text('<a href="/admin"></a><a href="/sign-in"></a>practice.svg')
    (pages / "privacy.html").write_text("Synthetic notice")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/index-AbCd1234.js").write_text("synthetic")
    (tmp_path / "index.html").write_text('<script src="/assets/index-AbCd1234.js"></script>')
    environment = ENV | {
        "DATABASE_URL": "postgresql://127.0.0.1/fictional",
        "SESSION_SECRET": "synthetic session",
        "PILOT_CODE_SECRET": "synthetic code",
        "EMAIL_HASH_SECRET": "synthetic hash",
    }
    monkeypatch.setattr(_revision, "GIT_SHA", SHA)
    with (
        patch.dict(os.environ, environment, clear=True),
        patch.object(paused, "check_paused") as observation,
        patch(
            "matchwise_web.main.create_app",
            side_effect=lambda **kwargs: create_app(frontend_root=tmp_path, **kwargs),
        ),
        TestClient(run.public_paused_app(), base_url=ORIGIN, follow_redirects=False) as client,
    ):
        observation.assert_called_once()
        public_smoke._check_routes(client, SHA, TOKEN, "public-paused")
        get = client.get
        for path in ("/api/admin/admission", "/api/allowance", "/interview"):
            with (
                patch.object(
                    client,
                    "get",
                    side_effect=lambda url, target=path, **kw: get(
                        "/" if url == target else url, **kw
                    ),
                ),
                pytest.raises(ReleaseError, match="pause_unverified"),
            ):
                public_smoke._check_routes(client, SHA, TOKEN, "public-paused")


def test_paused_handoff_verifies_both_packages_and_exports_web_only(tmp_path: Path) -> None:
    cur, old = bundle(tmp_path, "a"), bundle(tmp_path, "b")
    output = tmp_path / "out"
    with (
        patch.object(handoff, "check_public_package") as guard,
        patch.object(rollback, "smoke") as smoke,
        patch.object(rollback, "rehearse", wraps=rollback.rehearse) as rehearsal,
    ):
        handoff.prepare(cur, old, output, profile="public-paused")
    assert [item.args[1] for item in guard.call_args_list] == [cur.sha, old.sha]
    assert all(item.kwargs == {"profile": PROFILE} for item in guard.call_args_list)
    assert [item.args[1] for item in smoke.call_args_list] == [cur.sha, old.sha]
    assert rehearsal.call_args.kwargs.get("worker_contexts") is None
    for directory, item in (("forward", cur), ("rollback", old)):
        target = output / directory
        assert {p.name for p in target.iterdir()} == {
            "manifest.json",
            "replit-deployment.toml",
            "release-staging",
        }
        config = (target / "replit-deployment.toml").read_text()
        assert f"--expected-sha {item.sha} --profile public-paused --port 5000" in config
        assert TOKEN not in config and ORIGIN not in config


@pytest.mark.parametrize("fault", ["forward", "rollback", "evidence", "untrusted", "schema"])
def test_no_partial_paused_handoff(tmp_path: Path, fault: str) -> None:
    current, old = bundle(tmp_path, "a"), bundle(tmp_path, "b", fault)
    if fault == "evidence":
        old.checksums.write_text("")
    if fault == "untrusted":
        old = handoff.Candidate(old.directory, old.sha, old.directory / "SHA256SUMS")
    output = tmp_path / "out"
    errors: dict[str, list[Exception | None]] = {
        "forward": [ReleaseError("unsupported")],
        "rollback": [None, ReleaseError("unsupported")],
    }
    with (
        patch.object(handoff, "check_public_package", side_effect=errors.get(fault)),
        patch.object(rollback, "smoke"),
        pytest.raises(ReleaseError),
    ):
        handoff.prepare(current, old, output, profile="public-paused")
    assert not output.exists()


@pytest.mark.parametrize("fault", ["", "digest", "pin", "access", "visible", "config", "redirect"])
def test_web_only_readback_never_calls_the_worker(
    tmp_path: Path, fault: str, capsys: pytest.CaptureFixture[str]
) -> None:
    candidate = bundle(tmp_path, "a")
    if fault == "digest":
        candidate.checksums.write_text("wrong")
    argv = [
        "readback",
        "--public-paused",
        "--origin",
        ORIGIN,
        "--sha",
        SHA,
        "--candidate",
        str(candidate.directory),
        "--checksums",
        str(candidate.checksums),
    ]
    headers = [
        {},
        {"X-ShortCoat-Revision": SHA, "X-ShortCoat-Access": PROFILE},
        {"X-ShortCoat-Interviews": "paused", "Cache-Control": "no-store"},
        {"Location": "/sign-in"},
        {},
        {},
    ]
    if fault == "config":
        headers[2].clear()
    if fault == "access":
        headers[1]["X-ShortCoat-Access"] = "public-production"
    if fault == "redirect":
        headers[3]["Location"] = "https://other.example.test"
    statuses = [401, 200, 200, 303, 200 if fault == "visible" else 401, 404]
    connections = []
    for status, values in zip(statuses, headers, strict=True):
        connection = MagicMock()
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = status
        response.getheader.side_effect = values.get
        response.read.return_value = b'{"status":"ok"}'
        connections.append(connection)
    with (
        patch.object(sys, "argv", argv),
        patch.dict(os.environ, ENV | {PIN: "" if fault == "pin" else SHA}, clear=True),
        patch.object(readback, "HTTPSConnection", side_effect=connections) as tls,
        patch.object(readback, "check_worker") as worker,
        patch.object(readback, "check_frontend") as assets,
    ):
        assert readback.main() == int(bool(fault))
        worker.assert_not_called()
        if fault in {"pin", "digest"}:
            tls.assert_not_called()
        if not fault:
            assets.assert_called_once()
            assert assets.call_args.args[0] == ORIGIN
            assert tls.call_count == 6
            for i, client in enumerate(connections):
                assert ("Authorization" in client.request.call_args.kwargs["headers"]) == (i == 1)
                client.close.assert_called_once()
        result = capsys.readouterr().out
        assert TOKEN not in result and ORIGIN not in result and "web_and_worker" not in result
        assert ("paused_web_verified" in result) == (not fault)
        sys.argv.extend(["--lk-config", "fixture"])
        with pytest.raises(SystemExit):
            readback.main()
        worker.assert_not_called()
