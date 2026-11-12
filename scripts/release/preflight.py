"""Read-only release/database checks. Staging admission intentionally fails closed."""

import argparse
import json
from pathlib import Path

from sqlalchemy import Connection, inspect, text

from .common import ReleaseError
from .manifest import compatible, verify

# Fixed codes only; docs/RELEASE_RUNBOOK.md section 1 maps each to its owner decision.
STAGING_BLOCKERS = (
    "production_worker_enablement_not_approved",
    "private_staging_permissions_unverified",
    "managed_schema_and_alembic_ownership_unresolved",
    "privacy_and_end_to_end_release_gates_incomplete",
    "hosting_target_unresolved",
    "rollout_order_not_approved",
)


def check_database(connection: Connection, revision: str) -> None:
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
    parser.add_argument("--staging", action="store_true")
    args = parser.parse_args()
    try:
        current = verify(args.release, args.expected_sha)
        if args.peer is not None:
            if args.peer_sha is None:
                raise ReleaseError("peer_sha_required")
            compatible(current, verify(args.peer, args.peer_sha))
        if args.staging:
            print(json.dumps({"ready": False, "blockers": STAGING_BLOCKERS}))
            return 2
    except (ReleaseError, OSError, ValueError):
        print("release: preflight_failed")
        return 1
    print("release: offline_integrity_and_compatibility_passed (not staging approval)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
