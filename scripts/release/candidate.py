"""Prepare a verified, offline web release and worker build context for one commit."""

import argparse
import shutil
import tarfile
import tempfile
from pathlib import Path

from . import agent_image
from .build import build, deterministic_tar
from .common import ReleaseError, digest
from .manifest import verify
from .preflight import check_agent_build
from .smoke import smoke


def prepare(root: Path, sha: str, output: Path) -> None:
    if output.exists():
        raise ReleaseError("output_already_exists")
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        work = Path(directory)
        web = work / "web"
        worker = work / "worker"
        release = build(root, sha, web)
        agent_image.stage(root, sha, worker)
        manifest = verify(release, sha)
        agent = agent_image.load_build(worker / "agent-build.json")
        check_agent_build(manifest, agent)
        web_archive = web / "release.tar"
        if (web / "SHA256SUMS").read_text() != f"{digest(web_archive)}  release.tar\n":
            raise ReleaseError("web_checksum_mismatch")
        unpacked_web = work / "unpacked-web"
        with tarfile.open(web_archive) as archive:
            archive.extractall(unpacked_web, filter="data")
        if verify(unpacked_web, sha) != manifest:
            raise ReleaseError("web_manifest_mismatch")
        smoke(unpacked_web, sha)

        # Publish only the verified files, never the build workspace.
        ready = work / "ready"
        ready.mkdir()
        web_archive.rename(ready / "release.tar")
        shutil.copyfile(unpacked_web / "manifest.json", ready / "manifest.json")
        shutil.copyfile(worker / "agent-build.json", ready / "agent-build.json")

        # Tar preserves the worker's .dockerignore through the artifact uploader.
        worker_archive = ready / "worker-context.tar"
        deterministic_tar(worker / "context", worker_archive, manifest.source_epoch)
        unpacked = work / "unpacked"
        with tarfile.open(worker_archive) as archive:
            archive.extractall(unpacked, filter="data")
        if agent_image._context_digest(unpacked) != (
            agent.context_bytes,
            agent.context_sha256,
            agent.file_count,
        ):
            raise ReleaseError("worker_checksum_mismatch")

        checksums = "".join(f"{digest(path)}  {path.name}\n" for path in sorted(ready.iterdir()))
        (ready / "SHA256SUMS").write_text(checksums)
        ready.rename(output)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        prepare(Path.cwd(), args.sha, args.output.resolve())
    except (ReleaseError, OSError, ValueError, tarfile.TarError):
        print("release: offline_candidate_failed")
        return 1
    print("release: offline_candidate_verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
