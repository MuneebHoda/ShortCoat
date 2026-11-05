"""Opaque signed credentials; only cryptographic digests enter session storage."""

import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from uuid import UUID, uuid4

from fastapi import Request
from pydantic import SecretStr

from .errors import fail_auth

SESSION_COOKIE = "__Host-mw-session"
VISITOR_COOKIE = "mw_vid"
VISITOR_PROOF_COOKIE = "__Host-mw-auth-visitor"
SESSION_SECONDS = 30 * 24 * 60 * 60
VISITOR_SECONDS = 365 * 24 * 60 * 60
_SESSION = re.compile(r"^v1\.([A-Za-z0-9_-]{43})\.([A-Za-z0-9_-]{43})$", re.ASCII)
_VISITOR = re.compile(r"^v1\.([0-9a-f-]{36})\.([A-Za-z0-9_-]{43})$", re.ASCII)


@dataclass(frozen=True, slots=True, repr=False)
class SessionCredential:
    value: SecretStr
    digest: SecretStr


@dataclass(frozen=True, slots=True, repr=False)
class Visitor:
    id: UUID
    proof: SecretStr
    key_hash: str
    is_new: bool


def _base64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


class CookieCodec:
    def __init__(self, secret: SecretStr) -> None:
        if not secret.get_secret_value():
            fail_auth("unavailable")
        self._secret = secret

    def _sign(self, purpose: bytes, value: str) -> str:
        return _base64(
            hmac.new(
                self._secret.get_secret_value().encode("utf-8"),
                purpose + b"\x00" + value.encode("ascii"),
                hashlib.sha256,
            ).digest()
        )

    @staticmethod
    def _digest(credential: str) -> str:
        return hashlib.sha256(
            b"matchwise-session-digest-v1\x00" + credential.encode("ascii")
        ).hexdigest()

    def new_session(self) -> SessionCredential:
        credential = secrets.token_urlsafe(32)
        signature = self._sign(b"matchwise-session-v1", credential)
        return SessionCredential(
            SecretStr(f"v1.{credential}.{signature}"), SecretStr(self._digest(credential))
        )

    def session_digest(self, value: str | None) -> str | None:
        if value is None or not value.isascii() or len(value) != 90:
            return None
        matched = _SESSION.fullmatch(value)
        if matched is None:
            return None
        credential, signature = matched.groups()
        if not hmac.compare_digest(self._sign(b"matchwise-session-v1", credential), signature):
            return None
        return self._digest(credential)

    def visitor(self, raw_id: str | None, proof: str | None) -> Visitor:
        identifier: UUID | None = None
        if proof is not None and proof.isascii() and len(proof) == 83:
            matched = _VISITOR.fullmatch(proof)
            if matched is not None:
                supplied, signature = matched.groups()
                try:
                    candidate = UUID(supplied)
                except ValueError:
                    pass
                else:
                    if (
                        candidate.version == 4
                        and str(candidate) == supplied
                        and hmac.compare_digest(
                            self._sign(b"matchwise-visitor-v1", supplied), signature
                        )
                    ):
                        identifier = candidate
        new = identifier is None
        if identifier is None:
            identifier = uuid4()
        value = str(identifier)
        signed = f"v1.{value}.{self._sign(b'matchwise-visitor-v1', value)}"
        key_hash = hmac.new(
            self._secret.get_secret_value().encode("utf-8"),
            b"matchwise-visitor-limit-v1\x00" + identifier.bytes,
            hashlib.sha256,
        ).hexdigest()
        # A changed analytics cookie cannot reset a valid authentication proof.
        return Visitor(identifier, SecretStr(signed), key_hash, new or raw_id != value)


def read_cookie(request: Request, name: str) -> str | None:
    headers = request.headers.getlist("cookie")
    if sum(len(value) for value in headers) > 8192:
        return None
    found: list[str] = []
    for header in headers:
        for entry in header.split(";"):
            key, separator, value = entry.strip().partition("=")
            if key == name:
                if not separator or not value or not value.isascii():
                    return None
                found.append(value)
    return found[0] if len(found) == 1 else None
