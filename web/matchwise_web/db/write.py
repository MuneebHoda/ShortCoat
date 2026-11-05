"""Insert validated records without exposing driver errors or accepting content."""

from sqlalchemy import Connection, Table

from . import schema
from .errors import fail
from .inputs import (
    EventMetadata,
    GrantMetadata,
    InterviewMetadata,
    LoginTokenMetadata,
    MetadataModel,
    SurveyMetadata,
    UserMetadata,
)

_TABLES: dict[type[MetadataModel], Table] = {
    UserMetadata: schema.users,
    GrantMetadata: schema.grants,
    InterviewMetadata: schema.interviews,
    EventMetadata: schema.events,
    SurveyMetadata: schema.surveys,
    LoginTokenMetadata: schema.login_tokens,
}


def insert_metadata(connection: Connection, record: MetadataModel) -> None:
    """Join the caller's transaction; uniqueness/refund/auth policy stays with its owner."""
    failed = False
    try:
        record_type = type(record)
        if record_type not in _TABLES or connection.dialect.name != "postgresql":
            raise ValueError
        # Revalidation also rejects mutation or model_construct() bypasses.
        validated = record_type.parse(record.model_dump_json(warnings="error"))
        values = validated.model_dump(mode="python")
        connection.execute(_TABLES[record_type].insert().values(**values))
    except Exception:
        failed = True
    if failed:
        fail("write_failed")
