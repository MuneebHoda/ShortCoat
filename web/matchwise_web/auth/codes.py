"""Owner-approved personal-code encoding; no standard Base32 or stored codes."""

import hashlib
import hmac
import re

from pydantic import SecretStr

from .errors import fail_auth

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_EMAIL = re.compile(r"^[^@\s\x00-\x1f\x7f]+@[^@\s\x00-\x1f\x7f]+$")


def normalize_email(value: str) -> str:
    normalized = value.strip().lower()
    if len(normalized) > 254 or not _EMAIL.fullmatch(normalized):
        fail_auth("invalid_credentials")
    return normalized


def encode_digest(digest: bytes) -> str:
    if len(digest) < 5:
        fail_auth("invalid_request")
    first_forty_bits = int.from_bytes(digest[:5], "big")
    characters = "".join(
        ALPHABET[(first_forty_bits >> (35 - 5 * index)) & 31] for index in range(8)
    )
    return characters[:4] + "-" + characters[4:]


def derive_code(email: str, secret: SecretStr, version: int) -> str:
    if type(version) is not int or version < 1 or not secret.get_secret_value():
        fail_auth("unavailable")
    message = f"{normalize_email(email)}:{version}".encode()
    digest = hmac.new(secret.get_secret_value().encode("utf-8"), message, hashlib.sha256).digest()
    return encode_digest(digest)


def _input_code(value: str) -> str | None:
    if not value.isascii():
        return None
    if len(value) == 9 and value[4] == "-":
        value = value[:4] + value[5:]
    if len(value) != 8:
        return None
    value = value.upper()
    return value if all(character in ALPHABET for character in value) else None


def verify_code(email: str, code: str, secret: SecretStr, version: int) -> bool:
    expected = derive_code(email, secret, version).replace("-", "")
    supplied = _input_code(code)
    # Compare equal-length ASCII even when the input format is invalid.
    return hmac.compare_digest(expected, supplied if supplied is not None else "!" * 8)
