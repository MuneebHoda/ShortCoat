"""Conservative compatibility check and atomic-pointer rehearsal in owned temp space."""

import argparse
import os
import tempfile
from pathlib import Path

from .common import ReleaseError
from .manifest import compatible, verify
from .smoke import smoke


def rehearse(
    current: Path,
    current_sha: str,
    target: Path,
    target_sha: str,
    *,
    worker_contexts: tuple[Path, Path] | None = None,
) -> None:
    compatible(verify(current, current_sha), verify(target, target_sha))
    # Never change a deployed/current application path. No database mutation.
    with tempfile.TemporaryDirectory(prefix="shortcoat-rollback-") as directory:
        root = Path(directory)
        worker = root / "worker"
        if worker_contexts:
            worker.symlink_to(worker_contexts[0].resolve(), target_is_directory=True)
        pointer = root / "current"
        pointer.symlink_to(current.resolve(), target_is_directory=True)
        smoke(pointer.resolve(), current_sha)
        # Rehearse the runbook order on disposable pointers only. Never start a worker.
        if worker_contexts:
            previous = worker_contexts[1].resolve(strict=True)
            staged = root / "next-worker"
            staged.symlink_to(previous, target_is_directory=True)
            os.replace(staged, worker)
            if worker.resolve(strict=True) != previous:
                raise ReleaseError("rollback_worker_pointer_failed")
        replacement = root / "next"
        replacement.symlink_to(target.resolve(), target_is_directory=True)
        os.replace(replacement, pointer)
        if pointer.resolve() != target.resolve():
            raise ReleaseError("rollback_pointer_failed")
        smoke(pointer.resolve(), target_sha)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--current-sha", required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--target-sha", required=True)
    args = parser.parse_args()
    try:
        rehearse(args.current, args.current_sha, args.target, args.target_sha)
    except (ReleaseError, OSError, ValueError):
        print("release: rollback_rehearsal_failed")
        return 1
    print("release: offline_rollback_rehearsal_passed (no deployed state changed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
