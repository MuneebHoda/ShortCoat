"""Synthetic release integrity, packaging, configuration and rollback regressions."""

import json
import tarfile
import zipfile
from importlib.machinery import ModuleSpec
from pathlib import Path

import pytest
from matchwise_agent.config import AgentSettings
from matchwise_agent.runtime import AudioRuntimeError, require_development_audio
from matchwise_core.config import ConfigurationError
from test_agent_config import LIVE_ENV

from scripts.release import build, preflight, rollback, run
from scripts.release.build import check_public_assets, deterministic_tar, schema_head
from scripts.release.common import ReleaseError, clean_environment, digest
from scripts.release.install import install_commands, verify_installed
from scripts.release.manifest import Manifest, compatible, payload_files, save_manifest, verify
from scripts.release.smoke import unpack_wheels
from scripts.release.supervisor import Child, process_environment


def release(root: Path, sha: str = "a" * 40) -> Manifest:
    root.mkdir()
    (root / "synthetic.txt").write_text("Synthetic public test payload.")
    value = Manifest(
        git_sha=sha,
        source_epoch=1,
        instruction_version="synthetic+12345678",
        schema_revision="synthetic_revision",
        tools={"python": "3.12.12", "uv": "0.13.7", "node": "24.15.0", "npm": "11.12.1"},
        dependency_lock="b" * 64,
        locked_dependencies=["synthetic==1"],
        files=payload_files(root),
    )
    save_manifest(root, value)
    return value


def test_integrity_checks_expected_sha_extra_files_and_tampering(tmp_path: Path) -> None:
    root = tmp_path / "release"
    expected = release(root)
    assert verify(root, "a" * 40) == expected
    with pytest.raises(ReleaseError, match="integrity"):
        verify(root, "c" * 40)
    (root / "extra.txt").write_text("unexpected")
    with pytest.raises(ReleaseError, match="integrity"):
        verify(root, "a" * 40)
    (root / "extra.txt").unlink()
    (root / "synthetic.txt").write_text("altered")
    with pytest.raises(ReleaseError, match="integrity"):
        verify(root, "a" * 40)


@pytest.mark.parametrize("bad_path", ["../escape", "/absolute", "x/../y", ".env", "x\\y"])
def test_manifest_rejects_unsafe_paths(tmp_path: Path, bad_path: str) -> None:
    root = tmp_path / "release"
    value = release(root).model_dump(mode="json")
    value["files"] = {bad_path: "b" * 64}
    (root / "manifest.json").write_text(json.dumps(value))
    with pytest.raises(ReleaseError):
        verify(root, "a" * 40)


def test_symlinks_and_unknown_manifest_fields_fail(tmp_path: Path) -> None:
    root = tmp_path / "release"
    value = release(root)
    (root / "leak").symlink_to(root / "synthetic.txt")
    with pytest.raises(ReleaseError):
        verify(root, "a" * 40)
    (root / "leak").unlink()
    changed = value.model_dump(mode="json") | {"secret": "synthetic-private"}
    (root / "manifest.json").write_text(json.dumps(changed))
    with pytest.raises(ReleaseError):
        verify(root, "a" * 40)


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_revision", "different"),
        ("instruction_version", "different+12345678"),
        ("dependency_lock", "c" * 64),
        ("configuration_version", 2),
        ("context_protocol", 3),
        ("public_protocol", 2),
        ("report_protocol", 2),
    ],
)
def test_rollback_rejects_incompatible_contracts(
    tmp_path: Path, field: str, value: str | int
) -> None:
    current = release(tmp_path / "release")
    with pytest.raises(ReleaseError, match="incompatible"):
        compatible(current, current.model_copy(update={field: value}))


def test_archive_is_stable_across_directories_and_mtimes(tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    release(one)
    release(two)
    deterministic_tar(one, tmp_path / "one.tar", 100)
    deterministic_tar(two, tmp_path / "two.tar", 100)
    assert digest(tmp_path / "one.tar") == digest(tmp_path / "two.tar")
    with tarfile.open(tmp_path / "one.tar") as archive:
        assert all(member.uid == 0 and member.mtime == 100 for member in archive)


def test_public_assets_reject_private_source_canary_without_echo(tmp_path: Path) -> None:
    dist, packs = tmp_path / "dist", tmp_path / "packs"
    dist.mkdir()
    packs.mkdir()
    canary = "SYNTHETIC_PRIVATE_CANARY_" * 8
    (packs / "fake.md").write_text(canary)
    (dist / "index.html").write_text("Synthetic public shell.")
    check_public_assets(dist, packs)
    (dist / "bundle.js").write_text(canary)
    with pytest.raises(ReleaseError) as error:
        check_public_assets(dist, packs)
    assert canary not in str(error.value)


def test_unsafe_wheel_paths_are_rejected(tmp_path: Path) -> None:
    (tmp_path / "wheels").mkdir()
    with zipfile.ZipFile(tmp_path / "wheels/fake.whl", "w") as archive:
        archive.writestr("../escape", "synthetic")
    with pytest.raises(ReleaseError, match="unsafe_wheel"):
        unpack_wheels(tmp_path, tmp_path / "site")
    assert not (tmp_path / "escape").exists()


def test_install_forces_same_version_workspace_replacement(tmp_path: Path) -> None:
    (tmp_path / "wheels").mkdir()
    for role in ("core", "web", "agent"):
        (tmp_path / f"wheels/matchwise_{role}-0.1.0-py3-none-any.whl").touch()
    commands = install_commands(tmp_path, "/synthetic/python")
    assert "--require-hashes" in commands[0]
    assert "--reinstall" in commands[1]
    assert "--no-deps" in commands[1]


def test_installed_bytes_check_skips_distribution_metadata_and_detects_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "wheels").mkdir()
    package = tmp_path / "site/matchwise_core"
    package.mkdir(parents=True)
    installed = package / "__init__.py"
    installed.write_text("synthetic")
    with zipfile.ZipFile(tmp_path / "wheels/core.whl", "w") as archive:
        archive.writestr("matchwise_core/__init__.py", "synthetic")
        archive.writestr("matchwise_core-0.1.0.dist-info/METADATA", "synthetic metadata")

    def find(name: str) -> ModuleSpec:
        assert name == "matchwise_core"
        return ModuleSpec(name, loader=None, origin=str(installed))

    monkeypatch.setattr("importlib.util.find_spec", find)
    verify_installed(tmp_path)
    installed.write_text("old-code-with-same-package-version")
    with pytest.raises(ReleaseError, match="installed_package_mismatch"):
        verify_installed(tmp_path)


def test_process_credentials_are_separated_and_not_inherited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "synthetic-untrusted-url")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-untrusted-key")
    assert "DATABASE_URL" not in clean_environment()
    assert "ANTHROPIC_API_KEY" not in clean_environment()
    values = {
        "SESSION_SECRET": "synthetic-web",
        "SONIOX_API_KEY": "synthetic-worker",
        "AGENT_SHARED_SECRET": "synthetic-shared",
        "UNAPPROVED": "synthetic",
    }
    web, worker = process_environment("web", values), process_environment("worker", values)
    assert "SONIOX_API_KEY" not in web and "SESSION_SECRET" not in worker
    assert "AGENT_SHARED_SECRET" in web and "AGENT_SHARED_SECRET" in worker
    assert "UNAPPROVED" not in web and "UNAPPROVED" not in worker


def test_web_profile_passes_the_camera_feedback_switch_to_the_web_only() -> None:
    values = {"EYE_TRACKING_ENABLED": "false"}
    assert process_environment("web", values)["EYE_TRACKING_ENABLED"] == "false"
    assert "EYE_TRACKING_ENABLED" not in process_environment("worker", values)


def test_web_profile_passes_the_report_display_settings_to_the_web_only() -> None:
    values = {
        "SHOW_DOMAIN_SCORES": "false",
        "SHOW_WEIGHTED_AVERAGE": "true",
        "SHOW_GLOBAL_RATING": "true",
    }
    web = process_environment("web", values)
    worker = process_environment("worker", values)
    assert {key: web[key] for key in values} == values
    assert not set(values) & set(worker)


def test_original_worker_production_and_loopback_guards_remain() -> None:
    settings = AgentSettings.from_environment(LIVE_ENV | {"APP_ENV": "production"})
    with pytest.raises(AudioRuntimeError, match="disabled"):
        require_development_audio(settings)
    with pytest.raises(ConfigurationError):
        AgentSettings.from_environment(
            LIVE_ENV | {"APP_ENV": "production", "WEB_API_BASE_URL": "http://127.0.0.1:5000"}
        )


def test_schema_head_uses_reviewed_annotated_revisions() -> None:
    assert schema_head(Path(__file__).parents[1]) == "0006_privacy_and_specialty_taps"


def test_rollback_rehearsal_restores_previous_compatible_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    current, previous = tmp_path / "current", tmp_path / "previous"
    release(current, "a" * 40)
    release(previous, "b" * 40)
    observed: list[tuple[Path, str]] = []
    monkeypatch.setattr(rollback, "smoke", lambda path, sha: observed.append((path, sha)))
    rollback.rehearse(current, "a" * 40, previous, "b" * 40)
    assert observed == [(current, "a" * 40), (previous, "b" * 40)]
    assert not current.is_symlink() and not previous.is_symlink()


def test_staging_entrypoints_refuse_before_starting_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "release"
    release(root)
    args = ["command", "--release", str(root), "--expected-sha", "a" * 40]
    monkeypatch.setattr("sys.argv", args + ["--staging"])
    assert preflight.main() == 2
    monkeypatch.setattr("sys.argv", args + ["--profile", "staging"])
    assert run.main() == 2


def test_staging_blockers_name_every_unresolved_release_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "release"
    release(root)
    args = ["command", "--release", str(root), "--expected-sha", "a" * 40]
    monkeypatch.setattr("sys.argv", args + ["--staging"])
    assert preflight.main() == 2
    reported = json.loads(capsys.readouterr().out)
    assert reported["ready"] is False
    # Merged runtime and admission controls do not prove hosted deployment,
    # private access or privacy/E2E acceptance.
    assert set(reported["blockers"]) == {
        "production_worker_deployment_unverified",
        "private_staging_permissions_unverified",
        "privacy_and_end_to_end_release_gates_incomplete",
    }
    monkeypatch.setattr("sys.argv", args + ["--profile", "staging"])
    assert run.main() == 2
    printed = capsys.readouterr().out
    assert "production_worker_deployment_unverified" in printed
    assert "rollout_order_not_approved" not in printed


def test_recorded_owner_decisions_clear_only_their_own_blockers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # D1 (hosting) and D4 (Alembic) are recorded decisions with no missing code.
    assert "hosting_target_unresolved" not in preflight.STAGING_BLOCKERS
    assert "managed_schema_and_alembic_ownership_unresolved" not in preflight.STAGING_BLOCKERS
    assert "production_worker_enablement_not_approved" not in preflight.STAGING_BLOCKERS
    assert "rollout_order_not_approved" not in preflight.STAGING_BLOCKERS
    # Negative control: clearing them does not open staging while others remain.
    assert preflight.STAGING_BLOCKERS
    root = tmp_path / "release"
    release(root)
    monkeypatch.setattr(
        "sys.argv", ["command", "--release", str(root), "--expected-sha", "a" * 40, "--staging"]
    )
    assert preflight.main() == 2
    assert json.loads(capsys.readouterr().out)["ready"] is False


def test_staging_preflight_reports_ready_after_all_reviewed_blockers_clear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "release"
    release(root)
    monkeypatch.setattr(preflight, "STAGING_BLOCKERS", ())
    monkeypatch.setattr(
        "sys.argv", ["command", "--release", str(root), "--expected-sha", "a" * 40, "--staging"]
    )
    assert preflight.main() == 0
    assert json.loads(capsys.readouterr().out) == {"ready": True, "blockers": []}


def test_live_web_profile_is_one_uvicorn_worker_without_migrations_or_agent(
    tmp_path: Path,
) -> None:
    source = {
        "APP_ENV": "production",
        "MOCK_MODE": "false",
        "DEV_AUDIO_ENABLED": "false",
        "AVATAR_MODE": "none",
        "PUBLIC_ORIGIN": "https://synthetic.invalid",
        "SESSION_SECRET": "synthetic-web",
        "SONIOX_API_KEY": "synthetic-worker",
        "WEB_API_BASE_URL": "https://synthetic.invalid",
    }
    environment = run.live_web_environment(source)
    # Agent-only secrets never reach the web process.
    assert "SONIOX_API_KEY" not in environment and "WEB_API_BASE_URL" not in environment
    child = run.web_child(tmp_path, host="0.0.0.0", port=5000, environment=environment)
    argv = child.argv
    assert argv[argv.index("-m") + 1] == "uvicorn"
    assert argv[argv.index("--workers") + 1] == "1"
    assert argv[argv.index("--port") + 1] == "5000"
    joined = " ".join(argv)
    assert "alembic" not in joined and "upgrade" not in joined
    assert "matchwise_agent" not in joined
    assert sum(part == "matchwise_web.main:app" for part in argv) == 1


_SYNTHETIC_ENV = {
    "APP_ENV": "production",
    "MOCK_MODE": "false",
    "DEV_AUDIO_ENABLED": "false",
    "AVATAR_MODE": "none",
    "SHORTCOAT_PRIVATE_SYNTHETIC": "true",
    "PILOT_ALLOWED_EMAILS": " Tester@example.test , second@example.invalid",
    "ADMIN_EMAILS": "operator@example.test",
}


@pytest.mark.parametrize(
    ("override", "starts"),
    [
        ({}, True),
        ({"SHORTCOAT_PRIVATE_SYNTHETIC": ""}, False),
        ({"PILOT_ALLOWED_EMAILS": "tester@example.test,student@example.com"}, False),
        ({"PILOT_ALLOWED_EMAILS": ""}, False),
        ({"ADMIN_EMAILS": "operator@example.com"}, False),
        ({"DEV_AUDIO_ENABLED": "true"}, False),
    ],
)
def test_synthetic_startup_with_open_acceptance_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, override: dict[str, str], starts: bool
) -> None:
    root = tmp_path / "release"
    release(root)
    assert preflight.STAGING_BLOCKERS
    for key, value in (_SYNTHETIC_ENV | override).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(run, "_verify_installed", lambda _: None)
    children: list[Child] = []
    monkeypatch.setattr(run, "supervise", lambda incoming, _: children.extend(incoming))
    monkeypatch.setattr(
        "sys.argv",
        ["command", "--release", str(root), "--expected-sha", "a" * 40, "--profile", "synthetic"],
    )
    assert run.main() == (0 if starts else 1)
    if starts:
        assert len(children) == 1
        invited = children[0].environment["PILOT_ALLOWED_EMAILS"]
        assert invited == _SYNTHETIC_ENV["PILOT_ALLOWED_EMAILS"]
        assert "SHORTCOAT_PRIVATE_SYNTHETIC" not in children[0].environment
    else:
        assert not children


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("APP_ENV", "development"),
        ("MOCK_MODE", "true"),
        ("DEV_AUDIO_ENABLED", "true"),
        ("AVATAR_MODE", "boston_health_ai"),
    ],
)
def test_live_web_profile_refuses_unsafe_settings(name: str, value: str) -> None:
    source = {
        "APP_ENV": "production",
        "MOCK_MODE": "false",
        "DEV_AUDIO_ENABLED": "false",
        "AVATAR_MODE": "none",
    }
    run.live_web_environment(source)
    with pytest.raises(ReleaseError, match="unsafe_live_settings"):
        run.live_web_environment(source | {name: value})
    missing = dict(source)
    del missing[name]
    with pytest.raises(ReleaseError, match="unsafe_live_settings"):
        run.live_web_environment(missing)


@pytest.mark.parametrize(("host", "port"), [("192.0.2.1", 5000), ("0.0.0.0", 80)])
def test_web_child_rejects_unapproved_bind(tmp_path: Path, host: str, port: int) -> None:
    with pytest.raises(ReleaseError):
        run.web_child(tmp_path, host=host, port=port, environment={})


def test_replit_reference_configuration_is_web_only_without_migrations() -> None:
    import tomllib

    path = Path(__file__).parents[1] / "packaging" / "replit-staging.toml.example"
    deployment = tomllib.loads(path.read_text())
    run_argv = deployment["deployment"]["run"]
    build_argv = deployment["deployment"]["build"]
    sha = "REVIEWED_40_CHARACTER_SHA"
    assert deployment["deployment"]["deploymentTarget"] == "vm"
    assert run_argv[:2] == ["sh", "-ec"]
    assert "cd release-staging/installed" in run_argv[2]
    assert f"--expected-sha {sha} --profile synthetic" in run_argv[2]
    assert "-m scripts.release.run --release ." in run_argv[2]
    assert build_argv[:2] == ["sh", "-ec"]
    assert f"sha={sha}\n" in build_argv[2]
    assert "sha256sum -c SHA256SUMS" in build_argv[2]
    assert "--require-hashes -r runtime-requirements.txt" in build_argv[2]
    assert 'scripts.release.preflight --release . --expected-sha "$sha"' in build_argv[2]
    assert 'scripts.release.install --release . --expected-sha "$sha"' in build_argv[2]
    commands = " ".join(build_argv + run_argv)
    # D4: no schema mutation at build or start. D1: no agent worker on the VM.
    for forbidden in ("git ", "scripts.release.build", "alembic", "matchwise_agent", "--workers"):
        assert forbidden not in commands
    assert deployment["ports"] == [{"localPort": 5000, "externalPort": 80}]


def test_bundled_worker_environment_is_development_only() -> None:
    assert "SONIOX_API_KEY" in process_environment(
        "worker", {"APP_ENV": "development", "SONIOX_API_KEY": "synthetic-worker"}
    )
    for value in ("production", "Production ", "staging"):
        with pytest.raises(ReleaseError, match="bundled_worker_development_only"):
            process_environment("worker", {"APP_ENV": value})
    # The web role is unaffected by the worker restriction.
    assert process_environment("web", {"APP_ENV": "production"})["APP_ENV"] == "production"


def test_staging_blockers_are_checked_after_integrity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "release"
    release(root)
    (root / "synthetic.txt").write_text("Tampered synthetic payload.")
    monkeypatch.setattr(
        "sys.argv", ["command", "--release", str(root), "--expected-sha", "a" * 40, "--staging"]
    )
    # Integrity failure wins: a tampered artifact never reaches the blocker report.
    assert preflight.main() == 1
    assert capsys.readouterr().out.strip() == "release: preflight_failed"


def test_toolchain_mismatch_stops_before_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "packaging").mkdir()
    (tmp_path / "client").mkdir()
    pins = {"python": "3.12", "uv": "0.13.7", "node": "24.15.0", "npm": "11.12.1"}
    (tmp_path / "packaging/toolchain.json").write_text(json.dumps(pins))
    (tmp_path / "client/package.json").write_text('{"packageManager":"npm@11.12.1"}')
    outputs = {"uv": "uv 0.13.4", "node": "v24.15.0", "npm": "11.12.1"}
    monkeypatch.setattr(build, "command", lambda argv, cwd: outputs[argv[0]])
    with pytest.raises(ReleaseError, match="toolchain_mismatch"):
        build.check_tools(tmp_path)


def test_checkout_mismatch_refuses_to_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build, "command", lambda argv, cwd: "b" * 40)
    with pytest.raises(ReleaseError, match="checkout_mismatch"):
        build.build(tmp_path, "a" * 40, tmp_path / "output")
    assert not (tmp_path / "output").exists()
