"""Offline composition, rollback, pin and target isolation tests."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.release import agent_image, handoff, promotion, readback, rollback
from scripts.release.build import deterministic_tar
from scripts.release.common import ReleaseError, digest
from scripts.release.components import ComponentMeta
from scripts.release.manifest import Manifest, payload_files, save_manifest, verify
from scripts.release.promotion import Pin, Selection, baseline, prepare
from scripts.release.routing import COMPONENTS, Component
from tests.test_release_components import _frontend, _worker
from tests.test_release_manifest import release

OLD = "a" * 40
NEW = "b" * 40


def package(store: Path, component: Component, sha: str, *, fault: str = "") -> Pin:
    path = store / sha / component
    path.mkdir(parents=True)
    root = store.parent / f"{component}-{sha}"
    if component == "worker":
        _worker(store, sha, root)
    elif component == "frontend":
        root = _frontend(root, 1)
        (root / "public-site/index.html").write_text(sha)
    else:
        api = release(root, sha)
        if fault == "instruction":
            api.instruction_version = "changed"
        if fault == "lock":
            api.dependency_lock = "c" * 64
        if fault == "tools":
            api.tools["python"] = "3.12.11"
        save_manifest(root, api)
    archive = path / "component.tar"
    deterministic_tar(root, archive, 1)
    sources = {name: "a" * 64 for name in COMPONENTS}
    if sha == NEW and fault != "unchanged":
        sources[component] = "b" * 64
    if fault == "mixed":
        sources["worker"] = "b" * 64
    metadata = ComponentMeta(
        component=component,
        git_sha=sha,
        archive_sha256=digest(archive),
        source_sha256=sources,
        contract_sha256=("c" if fault == "contract" else "d") * 64,
    )
    record = path / "component.json"
    record.write_text(metadata.model_dump_json())
    return Pin(sha=sha, metadata_sha256=digest(record))


@pytest.fixture
def current(tmp_path: Path) -> Selection:
    store = tmp_path / "store"
    pins = Selection(
        profile="public-synthetic",
        frontend=package(store, "frontend", OLD),
        backend=package(store, "backend", OLD),
        worker=package(store, "worker", OLD),
    )
    (tmp_path / "current").write_text(pins.model_dump_json())
    return pins


def drill(root: Path, target: Selection, name: Component) -> Path:
    (root / "next").write_text(target.model_dump_json())
    output = root / "out"
    prepare(root / "store", root / "current", root / "next", name, output)
    return output


@pytest.mark.parametrize("name", COMPONENTS)
def test_reversible_single_change(tmp_path: Path, current: Selection, name: Component) -> None:
    target = current.model_copy(update={name: package(tmp_path / "store", name, NEW)})
    with (
        patch.object(promotion, "check_public_package") as guard,
        patch.object(rollback, "smoke") as smoke,
    ):
        output = drill(tmp_path, target, name)
        assert [c.args[1] for c in smoke.call_args_list] == [target.backend.sha, OLD]
        assert [c.kwargs for c in guard.call_args_list] == [{"profile": current.profile}] * 2
    for direction, expected in (("forward", target), ("rollback", current)):
        folder = output / direction
        assert Selection.model_validate_json((folder / "selection.json").read_bytes()) == expected
        files = {file.name for file in folder.iterdir()} - {"selection.json"}
        if name == "worker":
            assert files == {"agent-build.json", "worker-context"}
            build = agent_image.load_build(folder / "agent-build.json")
            assert build.git_sha == expected.worker.sha
            assert agent_image._context_digest(folder / "worker-context")[1] == build.context_sha256
        else:
            assert files == {"release-staging", "replit-deployment.toml"}
            vm = (folder / "replit-deployment.toml").read_text()
            assert f"--expected-sha {expected.backend.sha} --profile public-synthetic" in vm
            staging = folder / "release-staging"
            archive = staging / "release.tar"
            assert (staging / "SHA256SUMS").read_text() == f"{digest(archive)}  release.tar\n"
            web = tmp_path / direction
            handoff.unpack(archive, web)
            verify(web, expected.backend.sha)
            assert (web / "client/dist/public-site/index.html").read_text() == expected.frontend.sha
    with pytest.raises(ReleaseError, match="handoff_target"):
        drill(tmp_path, target, name)


@pytest.mark.parametrize(
    "fault", ["mixed", "contract", "instruction", "lock", "tools", "unchanged"]
)
def test_incompatible_changes_do_not_stage(tmp_path: Path, current: Selection, fault: str) -> None:
    api = package(tmp_path / "store", "backend", NEW, fault=fault)
    with pytest.raises(ReleaseError, match="incompatible"):
        drill(tmp_path, current.model_copy(update={"backend": api}), "backend")
    assert not (tmp_path / "out").exists()


def test_only_one_new_pin_allowed_and_production_blockers_apply(
    tmp_path: Path, current: Selection
) -> None:
    ui = Pin(sha=NEW, metadata_sha256="f" * 64)
    drift = current.backend.model_copy(update={"metadata_sha256": "0" * 64})
    for change in ({}, {"worker": ui}, {"frontend": ui, "backend": drift}, {"frontend": drift}):
        with pytest.raises(ReleaseError, match="one_component"):
            drill(tmp_path, current.model_copy(update=change), "frontend")
    production = current.model_copy(update={"profile": "public-production", "worker": ui})
    with pytest.raises(ReleaseError, match="blocked_profile"):
        drill(tmp_path, production, "worker")
    (tmp_path / "current").write_text(
        current.model_copy(update={"profile": "public-production"}).model_dump_json()
    )
    with pytest.raises(ReleaseError, match="blocked_profile"):
        drill(tmp_path, production, "worker")
    assert not (tmp_path / "out").exists()


def test_rollback_failure_leaves_no_output(tmp_path: Path, current: Selection) -> None:
    target = current.model_copy(update={"worker": package(tmp_path / "store", "worker", NEW)})
    with (
        patch.object(promotion, "check_public_package"),
        patch.object(rollback, "smoke", side_effect=[None, ReleaseError("old_failed")]),
        pytest.raises(ReleaseError, match="old_failed"),
    ):
        drill(tmp_path, target, "worker")
    assert not (tmp_path / "out").exists()


def test_first_baseline_matches_coordinated_evidence(tmp_path: Path, current: Selection) -> None:
    store = tmp_path / "store"
    prior = tmp_path / "current"
    proof = tmp_path / "proof"
    web = tmp_path / f"backend-{OLD}"
    (web / "client").mkdir()
    (tmp_path / f"frontend-{OLD}/dist").rename(web / "client/dist")
    api = Manifest.model_validate_json((web / "manifest.json").read_bytes())
    save_manifest(web, api.model_copy(update={"files": payload_files(web)}))
    worker = tmp_path / f"worker-{OLD}"
    deterministic_tar(web, tmp_path / "release.tar", 1)
    deterministic_tar(worker / "context", tmp_path / "worker-context.tar", 1)
    files = [
        worker / "agent-build.json",
        web / "manifest.json",
        tmp_path / "release.tar",
        tmp_path / "worker-context.tar",
    ]
    proof.write_text("".join(f"{digest(path)}  {path.name}\n" for path in files))
    baseline(store, prior, proof)
    proof.write_text("untrusted")
    with pytest.raises(ReleaseError, match="evidence_mismatch"):
        baseline(store, prior, proof)
    prior.write_text(
        current.model_copy(update={"worker": package(store, "worker", NEW)}).model_dump_json()
    )
    with pytest.raises(ReleaseError, match="coordinated_baseline"):
        baseline(store, prior, proof)


def test_evidence_validation_fails_before_access(tmp_path: Path, current: Selection) -> None:
    store = tmp_path / "store"
    record = tmp_path / "current"
    with patch.object(readback, "_validate_config") as config:
        for invalid in (store / "bad", record):
            invalid.write_text('{"profile":"public-production",' + current.model_dump_json()[1:])
            with pytest.raises(ReleaseError, match="independent|ambiguous"):
                promotion.verify_live(store, invalid, "private", tmp_path)
        record.write_text(current.model_dump_json())
        (store / OLD / "worker/component.tar").write_bytes(b"changed")
        with pytest.raises(ReleaseError, match="archive_mismatch"):
            promotion.verify_live(store, record, "private", tmp_path)
        config.assert_not_called()


@pytest.mark.parametrize("name", COMPONENTS)
def test_live_check_binds_all_identities(
    tmp_path: Path, current: Selection, name: Component
) -> None:
    store = tmp_path / "store"
    target = current.model_copy(update={name: package(store, name, NEW)})
    record = tmp_path / "next"
    record.write_text(target.model_dump_json())
    config = tmp_path / "config"
    origin = "https://pilot.example.test"

    def check_dist(host: str, dist: Path) -> None:
        assert host == origin
        assert (dist / "public-site/index.html").read_text() == target.frontend.sha

    with (
        patch.object(readback, "_validate_config") as validate,
        patch.object(readback, "check_web") as web,
        patch.object(promotion, "check_frontend", side_effect=check_dist) as ui,
        patch.object(readback, "check_worker") as worker,
    ):
        promotion.verify_live(store, record, origin, config)
        validate.assert_called_once_with(config)
        web.assert_called_once_with(origin, target.backend.sha, profile=target.profile)
        ui.assert_called_once()
        worker.assert_called_once()
        assert worker.call_args.args[1].git_sha == target.worker.sha
        ui.side_effect = ReleaseError("stale_ui")
        with pytest.raises(ReleaseError, match="stale_ui"):
            promotion.verify_live(store, record, origin, config)
        worker.assert_called_once()


def test_cli_does_not_print_private_arguments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = [
        "promotion",
        "verify",
        "--origin",
        "private",
        "--selection",
        "missing",
        "--store",
        str(tmp_path),
        "--lk-config",
        "private",
    ]
    with patch.object(sys, "argv", args):
        assert promotion.main() == 1
    assert capsys.readouterr().out == "promotion: verification_failed\n"
    with patch.object(sys, "argv", args + ["--unexpected", "private"]), pytest.raises(SystemExit):
        promotion.main()
    assert "private" not in capsys.readouterr().err
