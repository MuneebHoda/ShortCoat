"""Content-free diagnostics at every private document boundary."""

from typing import Literal, NoReturn, get_args

CvCode = Literal[
    "invalid_request",
    "unsupported_format",
    "file_too_large",
    "empty_file",
    "malformed_document",
    "encrypted_pdf",
    "unsafe_document",
    "resource_limit",
    "invalid_profile",
    "planner_disabled",
    "planner_timeout",
    "planner_failed",
    "insufficient_text",
    "unavailable",
    "unauthorized",
    "forbidden",
    "expired",
    "not_found",
    "busy",
]
_CODES = frozenset(get_args(CvCode))


class CvError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code if code in _CODES else "unavailable"
        super().__init__(f"cv: {self.code}")


def fail_cv(code: str) -> NoReturn:
    try:
        raise CvError(code) from None
    except CvError as error:
        error.__cause__ = error.__context__ = None
        raise
