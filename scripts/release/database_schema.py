"""Content-free schema signatures; never migrate the inspected connection."""

import json
from typing import Any

from sqlalchemy import Connection, inspect

from .common import ReleaseError


def schema_signature(connection: Connection) -> dict[str, Any]:
    """Call inside a read-only transaction on a reviewed PostgreSQL database."""
    from matchwise_web.db.schema import metadata

    inspector = inspect(connection)
    result: dict[str, Any] = {"__tables__": sorted(inspector.get_table_names())}
    for table in metadata.sorted_tables:
        name = table.name
        columns = [
            {
                "name": c["name"],
                "type": str(c["type"].compile(dialect=connection.dialect)),
                "nullable": c["nullable"],
                "default": c.get("default"),
            }
            for c in inspector.get_columns(name)
        ]
        result[name] = {
            "columns": sorted(columns, key=lambda c: str(c["name"])),
            "primary_key": inspector.get_pk_constraint(name),
            "foreign_keys": inspector.get_foreign_keys(name),
            "unique_constraints": inspector.get_unique_constraints(name),
            "check_constraints": inspector.get_check_constraints(name),
            "indexes": inspector.get_indexes(name),
        }
        # Inspector ordering is not a schema property. Preserve column order
        # inside each key/index, but sort the collection of definitions.
        for key in ("foreign_keys", "unique_constraints", "check_constraints", "indexes"):
            result[name][key] = sorted(
                result[name][key], key=lambda item: json.dumps(item, sort_keys=True)
            )
    return result


def verify_signature(connection: Connection, reference: dict[str, Any]) -> None:
    if schema_signature(connection) != reference:
        # Never print reflected definitions, raw driver errors or database URLs.
        raise ReleaseError("schema_definition_mismatch")
