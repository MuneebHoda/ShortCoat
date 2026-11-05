"""Fixed diagnostics at the metadata persistence boundary."""

from typing import Literal, NoReturn

ErrorCode = Literal[
    "invalid_metadata",
    "invalid_database",
    "database_unavailable",
    "write_failed",
    "transaction_failed",
    "migration_failed",
]


class MetadataError(ValueError):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(f"metadata: {code}")


def fail(code: ErrorCode) -> NoReturn:
    # A contextmanager can still be handling the caller's exception after except.
    try:
        raise MetadataError(code) from None
    except MetadataError as error:
        error.__cause__ = error.__context__ = None
        raise
