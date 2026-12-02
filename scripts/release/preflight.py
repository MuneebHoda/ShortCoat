"""Read-only release/database checks. Staging admission intentionally fails closed."""

import argparse
import json
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, inspect, text

from .agent_image import AgentBuild, load_build
from .common import ReleaseError
from .manifest import Manifest, compatible, verify

# Fixed codes only; docs/RELEASE_RUNBOOK.md section 1 maps each to what clears it.
# Owner decisions D1 (hosting, B2) and D4 (Alembic schema authority, B4) are recorded
# in docs/DECISIONS.md, so those two codes are cleared. A code is removed only by a
# reviewed change once its decision is recorded and no required code is missing.
STAGING_BLOCKERS = (
    # B1: production runtime/image are merged; hosted deployment is not verified.
    "production_worker_deployment_unverified",
    # B5: private access readback.
    "private_staging_permissions_unverified",
    # B6: privacy, provider readback and end-to-end journey evidence.
    "privacy_and_end_to_end_release_gates_incomplete",
)


def check_agent_build(release: Manifest, build: AgentBuild) -> None:
    """The staged LiveKit agent context must match the reviewed web release."""
    if build.git_sha != release.git_sha:
        raise ReleaseError("agent_build_sha_mismatch")
    if (
        build.instruction_version != release.instruction_version
        or build.instruction_scope != release.instruction_scope
    ):
        raise ReleaseError("agent_build_instruction_mismatch")


def check_database(
    connection: Connection, revision: str, reference: dict[str, Any] | None = None
) -> None:
    """Caller supplies a connection; no URL lookup, DDL, stamping or migration."""
    if connection.dialect.name != "postgresql" or connection.in_transaction():
        raise ReleaseError("explicit_idle_postgresql_connection_required")
    try:
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            versions = connection.execute(text("SELECT version_num FROM alembic_version")).scalars()
            if list(versions) != [revision]:
                raise ReleaseError("schema_revision_mismatch")
            from matchwise_web.db.schema import metadata

            inspector = inspect(connection)
            for table in metadata.sorted_tables:
                columns = {column["name"] for column in inspector.get_columns(table.name)}
                if columns != set(table.columns.keys()):
                    raise ReleaseError("schema_shape_mismatch")
            if reference is not None:
                from .database_schema import verify_signature

                verify_signature(connection, reference)
    except ReleaseError:
        raise
    except Exception:
        raise ReleaseError("schema_preflight_failed") from None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--peer", type=Path)
    parser.add_argument("--peer-sha")
    parser.add_argument("--agent-build", type=Path)
    parser.add_argument("--staging", action="store_true", help="require acceptance evidence")
    args = parser.parse_args()
    try:
        current = verify(args.release, args.expected_sha)
        if args.peer is not None:
            if args.peer_sha is None:
                raise ReleaseError("peer_sha_required")
            # Runbook 5.2: web and agent come from the same reviewed SHA. compatible()
            # compares contracts only, so the SHA equality is enforced here.
            if args.peer_sha != args.expected_sha:
                raise ReleaseError("peer_sha_mismatch")
            compatible(current, verify(args.peer, args.peer_sha))
        if args.agent_build is not None:
            # Option A: the agent artifact is a LiveKit build staged from the same SHA.
            check_agent_build(current, load_build(args.agent_build))
        if args.staging:
            print(json.dumps({"ready": not STAGING_BLOCKERS, "blockers": STAGING_BLOCKERS}))
            return 2 if STAGING_BLOCKERS else 0
    except (ReleaseError, OSError, ValueError):
        print("release: preflight_failed")
        return 1
    print("release: offline_integrity_and_compatibility_passed (not staging approval)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
