"""Local synthetic configuration and pinned readiness checks. No external requests."""

import hashlib
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from matchwise_web import _revision
from matchwise_web.main import create_app

from scripts.release import preflight, public_smoke, run
from scripts.release.common import ReleaseError
from scripts.release.public_synthetic import probe_headers
from scripts.release.supervisor import process_environment
from tests.test_release_manifest import release

SHA = "a" * 40
ORIGIN = "https://pilot.example.test"
TOKEN = hashlib.sha256(b"synthetic health credential").hexdigest()
ENV = {
    "APP_ENV": "production",
    "MOCK_MODE": "false",
    "DEV_AUDIO_ENABLED": "false",
    "AVATAR_MODE": "none",
    "AGENT_SHARED_SECRET": "synthetic worker only",
    "PILOT_ALLOWED_EMAILS": "student@example.test, Staff@example.invalid",
    "ADMIN_EMAILS": "staff@example.invalid",
    "PUBLIC_ORIGIN": ORIGIN,
    "SHORTCOAT_PUBLIC_SYNTHETIC_SHA": SHA,
    "SHORTCOAT_HEALTH_TOKEN": TOKEN,
}
PRODUCTION = {
    **{key: value for key, value in ENV.items() if key != "SHORTCOAT_PUBLIC_SYNTHETIC_SHA"},
    "SHORTCOAT_PUBLIC_PRODUCTION_SHA": SHA,
    "PILOT_ALLOWED_EMAILS": "student@school.example, Staff@school.example",
    "ADMIN_EMAILS": "staff@school.example",
}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("SHORTCOAT_PRIVATE_SYNTHETIC", "true"),
        ("SHORTCOAT_PUBLIC_SYNTHETIC_SHA", SHA),
        ("SHORTCOAT_PUBLIC_PRODUCTION_SHA", "b" * 40),
        ("PUBLIC_ORIGIN", "http://pilot.example.test"),
        ("SHORTCOAT_HEALTH_TOKEN", ""),
        ("AGENT_SHARED_SECRET", TOKEN),
        ("AGENT_SHARED_SECRET", " "),
        ("PILOT_CODE_SECRET", TOKEN),
        ("AUTH_MODE", "email_link"),
        ("APP_ENV", "development"),
        ("MOCK_MODE", "true"),
        ("DEV_AUDIO_ENABLED", "true"),
        ("AVATAR_MODE", "other"),
        ("PILOT_ALLOWED_EMAILS", ""),
        ("PILOT_ALLOWED_EMAILS", "staff@school.example, staff@school.example"),
        ("PILOT_ALLOWED_EMAILS", "staff@school.example,malformed"),
        ("PILOT_ALLOWED_EMAILS", "staff@school.example,student@school.example,"),
        ("ADMIN_EMAILS", ""),
        ("ADMIN_EMAILS", "staff@school.example,other@school.example"),
        ("ADMIN_EMAILS", "staff@school.example,invalid@@school.example"),
    ],
)
def test_production_rejects_unsafe_or_incomplete_invitations(key: str, value: str) -> None:
    with pytest.raises(ReleaseError) as caught:
        run.public_web_environment(PRODUCTION | {key: value}, SHA, profile="public-production")
    assert "@" not in str(caught.value) and TOKEN not in str(caught.value)


def test_public_profiles_do_not_share_pins_or_relax_pilot_domains() -> None:
    with pytest.raises(ReleaseError, match="synthetic_accounts_required"):
        run.public_web_environment(
            ENV | {"PILOT_ALLOWED_EMAILS": PRODUCTION["PILOT_ALLOWED_EMAILS"]},
            SHA,
            profile="public-synthetic",
        )
    with pytest.raises(ReleaseError, match="target_invalid"):
        probe_headers(ENV, SHA, ORIGIN, profile="public-production")
    with pytest.raises(ReleaseError, match="target_invalid"):
        probe_headers(ENV | {"SHORTCOAT_PUBLIC_PRODUCTION_SHA": SHA}, SHA, ORIGIN)
    with pytest.raises(ValueError, match="public_guard_required"):
        create_app(public_profile="public-production")


def test_production_gate_stops_parent_and_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    web = tmp_path / "web"
    release(web, SHA)
    monkeypatch.setattr(_revision, "GIT_SHA", SHA)
    monkeypatch.setattr(
        sys,
        "argv",
        ["run", "--release", str(web), "--expected-sha", SHA, "--profile", "public-production"],
    )
    with (
        patch.dict(os.environ, PRODUCTION, clear=True),
        patch.object(run, "_verify_installed") as installed,
        patch.object(run, "supervise") as supervise,
    ):
        assert run.main() == 2
        assert (
            capsys.readouterr().out
            == "release: public_production_blocked " + ",".join(preflight.STAGING_BLOCKERS) + "\n"
        )
        with pytest.raises(ReleaseError, match="public_production_blocked"):
            run.public_production_app()
        installed.assert_not_called()
        supervise.assert_not_called()


def test_production_launch_contract_with_simulated_future_clearance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web = tmp_path / "web"
    release(web, SHA)
    monkeypatch.chdir(web)
    # Only this in-process unit test simulates a future reviewed release.
    # _launch_environment intercepts supervision, so no listener can start.
    with patch.object(run, "STAGING_BLOCKERS", ()), patch.dict(os.environ, PRODUCTION, clear=True):
        child = public_smoke._launch_environment(web, SHA, "public-production")
        assert child["SHORTCOAT_PUBLIC_PRODUCTION_SHA"] == SHA
        assert "SHORTCOAT_PUBLIC_SYNTHETIC_SHA" not in child
        monkeypatch.setattr(_revision, "GIT_SHA", "b" * 40)
        with pytest.raises(ReleaseError, match="target_invalid"):
            run.public_production_app()
        monkeypatch.setattr(_revision, "GIT_SHA", SHA)
        with patch.dict(os.environ, child, clear=True):
            client = TestClient(run.public_production_app(), base_url=ORIGIN)
            try:
                assert client.get("/api/health").status_code == 401
                headers = probe_headers(child, SHA, ORIGIN, profile="public-production")
                response = client.get("/api/health", headers=headers)
                assert response.status_code == 200
                assert response.headers["X-ShortCoat-Revision"] == SHA
                assert response.headers["X-ShortCoat-Access"] == "public-production"
                assert response.headers["cache-control"] == "no-store"
            finally:
                client.close()
    with patch.object(run, "HTTPConnection") as http:
        reply = http.return_value.getresponse.return_value.__enter__.return_value
        reply.status = 200
        reply.headers.get_all.side_effect = [[SHA], ["public-synthetic"]]
        with pytest.raises(ReleaseError, match="web_profile_mismatch"):
            run.web_ready(5000, SHA, headers=headers, profile="public-production")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("SHORTCOAT_PRIVATE_SYNTHETIC", "true"),
        ("APP_ENV", "development"),
        ("MOCK_MODE", "true"),
        ("DEV_AUDIO_ENABLED", "true"),
        ("AVATAR_MODE", "other"),
        ("AUTH_MODE", "link"),
        ("AGENT_SHARED_SECRET", ""),
        ("AGENT_SHARED_SECRET", TOKEN),
        ("SESSION_SECRET", TOKEN),
        ("PILOT_ALLOWED_EMAILS", "student@example.test,someone@example.com"),
        ("ADMIN_EMAILS", "staff@example.com"),
        ("ADMIN_EMAILS", "uninvited@example.test"),
        ("PILOT_ALLOWED_EMAILS", "staff@example.invalid"),
        ("PILOT_ALLOWED_EMAILS", ""),
        ("SHORTCOAT_PUBLIC_SYNTHETIC_SHA", "b" * 40),
        ("SHORTCOAT_HEALTH_TOKEN", ""),
        ("SHORTCOAT_HEALTH_TOKEN", "bad"),
        ("PUBLIC_ORIGIN", "http://pilot.example.test"),
        ("PUBLIC_ORIGIN", ORIGIN + "/other"),
    ],
)
def test_reject_unsafe_configuration(key: str, value: str) -> None:
    with pytest.raises(ReleaseError) as caught:
        run.public_web_environment(ENV | {key: value}, SHA, profile="public-synthetic")
    assert TOKEN not in str(caught.value)


def test_credentials_are_scoped_and_existing_profiles_do_not_opt_in() -> None:
    with pytest.raises(ReleaseError, match="bundled_worker_development_only"):
        process_environment("worker", ENV)
    worker = process_environment("worker", ENV | {"APP_ENV": "development"})
    assert "SHORTCOAT_HEALTH_TOKEN" not in worker
    assert "SHORTCOAT_HEALTH_TOKEN" not in run.live_web_environment(ENV)
    with pytest.raises(ReleaseError, match="private_synthetic_deployment_required"):
        run.synthetic_web_environment(ENV)
    assert "SHORTCOAT_HEALTH_TOKEN" not in run.synthetic_web_environment(
        ENV | {"SHORTCOAT_PRIVATE_SYNTHETIC": "true"}
    )


def test_public_launcher_uses_verified_factory_and_authenticated_readiness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "release"
    release(root, SHA)
    monkeypatch.setattr(
        sys,
        "argv",
        ["run", "--release", str(root), "--expected-sha", SHA, "--profile", "public-synthetic"],
    )
    with (
        patch.dict(os.environ, ENV, clear=True),
        patch.object(run, "_verify_installed") as verify,
        patch.object(run, "supervise") as supervise,
        patch.object(run, "HTTPConnection") as http,
    ):
        assert run.main() == 0
        verify.assert_called_once_with(root.resolve())
        children, check = supervise.call_args.args
        assert len(children) == 1
        child = children[0]
        assert "scripts.release.run:public_synthetic_app" in child.argv
        assert "--factory" in child.argv and "--no-access-log" in child.argv
        if any(TOKEN in arg for arg in child.argv):
            pytest.fail("Unexpected credential in process arguments")
        response = http.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.headers.get_all.side_effect = [[SHA], ["public-synthetic"]]
        assert check()
        http.assert_called_once_with("127.0.0.1", 8000, timeout=0.5)
        if http.return_value.request.call_args.kwargs.get("headers") != probe_headers(
            ENV, SHA, ORIGIN
        ):
            pytest.fail("Wrong readiness authorization")


def test_child_rechecks_stamp_and_uses_guarded_health(monkeypatch: pytest.MonkeyPatch) -> None:
    with patch.dict(os.environ, ENV, clear=True):
        for stamp in (None, "b" * 40):
            monkeypatch.setattr(_revision, "GIT_SHA", stamp)
            with pytest.raises(ReleaseError):
                run.public_synthetic_app()
        monkeypatch.setattr(_revision, "GIT_SHA", SHA)
        # Do not start the production lifespan or any provider. Exercise the ASGI route directly.
        client = TestClient(run.public_synthetic_app(), base_url=ORIGIN)
        try:
            assert client.get("/api/health").status_code == 401
            response = client.get("/api/health", headers=probe_headers(ENV, SHA, ORIGIN))
            assert response.status_code == 200
            assert response.headers["X-ShortCoat-Revision"] == SHA
            assert response.headers["X-ShortCoat-Access"] == "public-synthetic"
            assert response.headers["cache-control"] == "no-store"
        finally:
            client.close()
