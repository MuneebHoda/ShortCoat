"""Metadata-only PostgreSQL foundation, without authentication or allowance policy."""

from . import auth_schema as auth_schema
from .connection import create_metadata_engine, downgrade, metadata_transaction, migrate
from .errors import MetadataError
from .inputs import (
    EventMetadata,
    GrantMetadata,
    InterviewMetadata,
    LoginTokenMetadata,
    SurveyMetadata,
    UserMetadata,
)
from .write import insert_metadata

__all__ = [
    "MetadataError",
    "EventMetadata",
    "GrantMetadata",
    "InterviewMetadata",
    "LoginTokenMetadata",
    "SurveyMetadata",
    "UserMetadata",
    "create_metadata_engine",
    "downgrade",
    "metadata_transaction",
    "migrate",
    "insert_metadata",
]
