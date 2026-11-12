"""Read-only Neon staging checks using ShortCoat's existing PostgreSQL engine."""

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

from pydantic import SecretStr
from sqlalchemy import text

from .build import schema_head
from .common import ReleaseError
from .preflight import check_database


def verify_staging(
    database_url: SecretStr,
    *,
    endpoint_id: str,
    database: str,
    expected_revision: str,
    demo_host: str | None = None,
    reference: dict[str, Any] | None = None,
) -> None:
    """Expected identity comes from the owner, never from the URL being tested.

    Endpoint matching proves connection identity, not its organizational purpose.
    The owner must independently attest that this endpoint is staging-only.
    No migration, session creation, reservation or admission change occurs here.
    """
    from matchwise_web.db import create_metadata_engine

    if not re.fullmatch(r"ep-[a-z0-9-]+", endpoint_id) or endpoint_id.endswith("-pooler"):
        raise ReleaseError("invalid_expected_endpoint")
    if not database or len(database) > 63:
        raise ReleaseError("invalid_expected_database")
    engine = create_metadata_engine(database_url)
    try:
        host = (engine.url.host or "").lower()
        if not host.endswith(".neon.tech") or host.split(".")[0] not in {
            endpoint_id,
            endpoint_id + "-pooler",
        }:
            raise ReleaseError("staging_endpoint_mismatch")
        if demo_host and host == demo_host.lower():
            raise ReleaseError("demo_target_rejected")
        if engine.url.database != database:
            raise ReleaseError("staging_database_mismatch")
        if engine.url.query.get("sslmode") != "verify-full":
            raise ReleaseError("certificate_verification_required")
        with engine.connect() as connection:
            with connection.begin():
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
                if connection.execute(text("SELECT 1")).scalar_one() != 1:
                    raise ReleaseError("connection_check_failed")
                if connection.execute(text("SELECT current_database()")).scalar_one() != database:
                    raise ReleaseError("connected_database_mismatch")
                raw = connection.connection.driver_connection
                if raw is None or not raw.pgconn.ssl_in_use:
                    raise ReleaseError("encrypted_connection_required")
        with engine.connect() as connection:
            if reference is None:
                check_database(connection, expected_revision)
            else:
                check_database(connection, expected_revision, reference)
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint-id", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--schema-reference", type=Path)
    args = parser.parse_args()
    try:
        revision = schema_head(Path(__file__).resolve().parents[2])
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise ReleaseError("database_url_missing")
        verify_staging(
            SecretStr(url),
            endpoint_id=args.endpoint_id,
            database=args.database,
            expected_revision=revision,
            demo_host=os.environ.get("PGHOST"),
            reference=(
                json.loads(args.schema_reference.read_text()) if args.schema_reference else None
            ),
        )
    except ReleaseError as error:
        print(json.dumps({"ready": False, "code": str(error)}))
        return 1
    except Exception:
        # Raw SQLAlchemy/Psycopg exceptions can contain connection details.
        print(json.dumps({"ready": False, "code": "staging_database_check_failed"}))
        return 1
    print(
        json.dumps(
            {
                "ready": True,
                "schema_revision": revision,
                "migrations_executed": False,
                "constraint_definitions_verified": args.schema_reference is not None,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
