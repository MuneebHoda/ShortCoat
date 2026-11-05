"""Sanitize persistence failures through the existing interview error contract."""

from typing import NoReturn

from ..interview.ports import InterviewError


def fail_allowance(code: str) -> NoReturn:
    try:
        raise InterviewError(code) from None
    except InterviewError as error:
        error.__cause__ = error.__context__ = None
        raise
