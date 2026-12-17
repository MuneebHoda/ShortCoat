"""Offline single-component builds, integrity boundaries and failure isolation."""

import json
import sys
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.release import agent_image, build, components
from scripts.release.common import ReleaseError, digest
from scripts.release.manifest import payload_files, save_manifest
from scripts.release.routing import COMPONENTS, Component
from tests.test_release_candidate import fake_stage
from tests.test_release_manifest import release

SHA = "a" * 40
SOURCES = {name: "e" * 64 for name in COMPONENTS}


def _frontend(source: Path, epoch: int) -> Path:
    dist = source / "dist"
    pages = dist / "public-site"
    pages.mkdir(parents=True)
    (dist / "assets").mkdir()
    for name in ("index.html", "privacy.html", "site.css", "practice.svg", "favicon.svg"):
        (pages / name).write_text("synthetic")
    (dist / "favicon.svg").write_text("synthetic")
    (dist / "assets/index-AbCd1234.js").write_text("synthetic")
    (dist / "index.html").write_text('<script src="/assets/index-AbCd1234.js"></script>')
    return dist


def _backend(source: Path, sha: str, epoch: int, tools: dict[str, str], payload: Path) -> None:
    release(payload, sha)


def _worker(root: Path, sha: str, output: Path) -> None:
    agent = fake_stage(root, sha, output)
    context = output / "context"
    (context / "Dockerfile").write_text(
        (
            f"ARG SHORTCOAT_GIT_SHA={sha}\n"
            f"ARG SHORTCOAT_INSTRUCTION_VERSION={agent.instruction_version}\n"
        )
        * 2
    )
    agent.context_bytes, agent.context_sha256, agent.file_count = agent_image._context_digest(
        context
    )
    (output / "agent-build.json").write_text(agent.model_dump_json())


@pytest.mark.parametrize("name", COMPONENTS)
def test_only_requested_component_is_built(tmp_path: Path, name: Component) -> None:
    outputs = [tmp_path / "one", tmp_path / "two"]
    for output in outputs:
        argv = ["components", "--component", name, "--sha", SHA, "--output", str(output)]
        with (
            patch.object(sys, "argv", argv),
            patch.object(build, "checkout_epoch", return_value=1),
            patch.object(components, "contract", return_value="b" * 64),
            patch.object(components, "sources", return_value=SOURCES),
            patch.object(build, "check_tools", return_value={}) as tools,
            patch.object(build, "archived_source") as source,
            patch.object(build, "build_frontend", side_effect=_frontend) as frontend,
            patch.object(build, "build_backend", side_effect=_backend) as backend,
            patch.object(agent_image, "stage", side_effect=_worker) as worker,
        ):
            source.return_value = tmp_path / f"{output.name}-src"
            assert components.main() == 0
            tools.assert_called_once_with(Path.cwd(), frontend=name == "frontend")
            assert source.call_count == int(name != "worker")
            for lane, builder in zip(COMPONENTS, (frontend, backend, worker), strict=True):
                assert builder.call_count == int(lane == name)
        assert {p.name for p in output.iterdir()} == {"component.json", "component.tar"}
    for filename in ("component.tar", "component.json"):
        assert digest(outputs[0] / filename) == digest(outputs[1] / filename)
    target = tmp_path / "unpacked"
    meta = components.extract(
        outputs[0],
        target,
        component=name,
        sha=SHA,
        metadata_sha256=digest(outputs[0] / "component.json"),
    )
    assert meta.source_sha256 == SOURCES and meta.contract_sha256 == "b" * 64
    expected = {
        "backend": "manifest.json",
        "frontend": "index.html",
        "worker": "context/Dockerfile",
    }
    assert (target / expected[name]).is_file() and not (target / "client").exists()
    with pytest.raises(ReleaseError, match="output_already_exists"):
        components.prepare(tmp_path, SHA, outputs[0], component=name)


def _package(root: Path, name: Component, payload: Path) -> Path:
    package = root / "output"
    package.mkdir()
    archive = package / "component.tar"
    build.deterministic_tar(payload, archive, 1)
    meta = components.ComponentMeta(
        git_sha=SHA,
        component=name,
        contract_sha256="b" * 64,
        source_sha256=SOURCES,
        archive_sha256=digest(archive),
    )
    (package / "component.json").write_text(meta.model_dump_json())
    return package


@pytest.mark.parametrize(
    "fault",
    [
        "pin",
        "name",
        "commit",
        "archive",
        "symlink",
        "traversal",
        "linked_member",
        "format",
        "unexpected",
        "duplicate",
        "source",
        "missing",
        "contract",
    ],
)
def test_untrusted_component_fails_closed(tmp_path: Path, fault: str) -> None:
    payload = tmp_path / "payload"
    release(payload)
    package = _package(tmp_path, "backend", payload)
    archive = package / "component.tar"
    metadata = package / "component.json"
    fields = json.loads(metadata.read_bytes())
    if fault == "archive":
        archive.write_bytes(b"changed")
    elif fault == "symlink":
        archive.symlink_to(archive.rename(tmp_path / "outside"))
    elif fault in {"traversal", "linked_member"}:
        with tarfile.open(archive, "a") as stream:
            member = tarfile.TarInfo("../escape" if fault == "traversal" else "link")
            if fault == "linked_member":
                member.type = tarfile.SYMTYPE
                member.linkname = "synthetic.txt"
            stream.addfile(member)
        fields["archive_sha256"] = digest(archive)
    elif fault == "format":
        fields["format_version"] = True
    elif fault == "unexpected":
        fields["unknown"] = False
    elif fault == "source":
        del fields["source_sha256"]["worker"]
    elif fault == "contract":
        fields["contract_sha256"] = "INVALID"
    elif fault == "missing":
        del fields["format_version"]
    raw = json.dumps(fields)
    metadata.write_text(raw if fault != "duplicate" else '{"format_version":1,' + raw[1:])
    target = tmp_path / "unpacked"
    with pytest.raises(ReleaseError):
        components.extract(
            package,
            target,
            component="frontend" if fault == "name" else "backend",
            sha="f" * 40 if fault == "commit" else SHA,
            metadata_sha256="0" * 64 if fault == "pin" else digest(metadata),
        )
    assert not target.exists()


@pytest.mark.parametrize("fault", ["context", "dockerfile", "ui", "client", "manifest"])
def test_invalid_payload_fails_before_publishing(tmp_path: Path, fault: str) -> None:
    payload = tmp_path / "payload"
    component: Component
    if fault in {"context", "dockerfile"}:
        component = "worker"
        if fault == "context":
            _worker(tmp_path, SHA, payload)
            (payload / "context/.dockerignore").write_text("changed")
        else:
            fake_stage(tmp_path, SHA, payload)
    elif fault == "ui":
        component = "frontend"
        payload = _frontend(tmp_path, 1)
        (payload / "assets/index-AbCd1234.js.map").write_text("unexpected")
    else:
        component = "backend"
        manifest = release(payload)
        if fault == "client":
            (payload / "client").mkdir()
            (payload / "client/index.html").write_text("unexpected")
            manifest.files = payload_files(payload)
            save_manifest(payload, manifest)
        else:
            (payload / "synthetic.txt").write_text("changed")
    package = _package(tmp_path, component, payload)
    target = tmp_path / "verified"
    with pytest.raises(ReleaseError):
        components.extract(
            package,
            target,
            component=component,
            sha=SHA,
            metadata_sha256=digest(package / "component.json"),
        )
    assert not target.exists()


def test_backend_tools_do_not_call_node_or_npm() -> None:
    pins = json.loads(Path("packaging/toolchain.json").read_text())
    with patch.object(build, "command", return_value="uv " + pins["uv"]) as command:
        build.check_tools(Path.cwd(), frontend=False)
        command.assert_called_once_with(["uv", "--version"], Path.cwd())


def test_failed_component_preparation_leaves_no_artifact(tmp_path: Path) -> None:
    output = tmp_path / "incomplete"
    with (
        patch.object(build, "checkout_epoch", return_value=1),
        patch.object(components, "contract", return_value="b" * 64),
        patch.object(components, "sources", return_value=SOURCES),
        patch.object(build, "check_tools", return_value={}),
        patch.object(agent_image, "stage", side_effect=fake_stage),
        pytest.raises(ReleaseError, match="worker_identity_mismatch"),
    ):
        components.prepare(tmp_path, SHA, output, component="worker")
    assert not list(tmp_path.iterdir())


def test_deterministic_archive_rejects_symlinks(tmp_path: Path) -> None:
    source = tmp_path / "payload"
    source.mkdir()
    (source / "link").symlink_to(tmp_path / "outside")
    with pytest.raises(ReleaseError, match="unsafe_archive_input"):
        build.deterministic_tar(source, tmp_path / "artifact.tar", 1)
