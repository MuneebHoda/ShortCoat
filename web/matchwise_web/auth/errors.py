"""Fixed authentication diagnostics, with no credential-bearing exception chain."""

from typing import Literal, NoReturn

AuthCode = Literal[
    "invalid_credentials",
    "unauthorized",
    "forbidden",
    "invalid_request",
    "rate_limited",
    "unavailable",
]


class AuthError(ValueError):
    def __init__(self, code: AuthCode) -> None:
        self.code = code
        super().__init__(f"auth: {code}")


def fail_auth(code: AuthCode) -> NoReturn:
    try:
        raise AuthError(code) from None
    except AuthError as error:
        error.__cause__ = error.__context__ = None
        raise
