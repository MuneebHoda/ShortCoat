"""Server-only invite/admin decisions, recalculated from current secret settings."""

import hashlib
import hmac
from collections.abc import Callable

from pydantic import SecretStr

from ..config import WebSettings
from .codes import normalize_email, verify_code
from .errors import fail_auth


class AuthPolicy:
    def __init__(self, settings_provider: Callable[[], WebSettings]) -> None:
        self._settings_provider = settings_provider

    def require(self) -> WebSettings:
        settings = self._settings_provider()
        if settings.auth_mode != "code" or any(
            value is None or not value.get_secret_value()
            for value in (
                settings.session_secret,
                settings.email_hash_secret,
                settings.pilot_code_secret,
                settings.pilot_allowed_emails,
            )
        ):
            fail_auth("unavailable")
        return settings

    @property
    def session_secret(self) -> SecretStr:
        value = self.require().session_secret
        if not isinstance(value, SecretStr):
            fail_auth("unavailable")
        return value

    @staticmethod
    def _hash(normalized_email: str, settings: WebSettings) -> str:
        secret = settings.email_hash_secret
        assert secret is not None
        return hmac.new(
            secret.get_secret_value().encode("utf-8"),
            normalized_email.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def email_hash(self, email: str) -> str:
        return self._hash(normalize_email(email), self.require())

    def _hashes(self, configured: SecretStr | None, settings: WebSettings) -> tuple[str, ...]:
        if configured is None:
            return ()
        failed = False
        try:
            emails = tuple(
                normalize_email(value) for value in configured.get_secret_value().split(",")
            )
        except Exception:
            failed = True
        if failed:
            fail_auth("unavailable")
        return tuple(self._hash(email, settings) for email in emails)

    def is_invited_hash(self, email_hash: str) -> bool:
        settings = self.require()
        return self._member(email_hash, self._hashes(settings.pilot_allowed_emails, settings))

    def is_admin_hash(self, email_hash: str) -> bool:
        settings = self.require()
        return self._member(email_hash, self._hashes(settings.admin_emails, settings))

    @staticmethod
    def _member(email_hash: str, configured: tuple[str, ...]) -> bool:
        matched = False
        for value in configured:
            matched |= hmac.compare_digest(email_hash, value)
        return matched

    def verify(self, email: str, code: str) -> tuple[str, bool]:
        settings = self.require()
        secret = settings.pilot_code_secret
        assert secret is not None
        normalized = normalize_email(email)
        email_hash = self._hash(normalized, settings)
        correct = verify_code(normalized, code, secret, settings.pilot_code_version)
        invited = self.is_invited_hash(email_hash)
        return email_hash, correct and invited
