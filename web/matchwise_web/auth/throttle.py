"""SlowAPI's fixed-window engine backed only by durable PostgreSQL counters."""

import hashlib
import os
from typing import TYPE_CHECKING, Any

from limits import parse
from limits.storage import Storage
from slowapi import Limiter

from .errors import AuthError, fail_auth

if TYPE_CHECKING:
    from .store import AuthStore


class PostgresAuthStorage(Storage):
    STORAGE_SCHEME = ["shortcoat-postgres"]

    def __init__(self, uri: str | None = None, **options: float | str | bool) -> None:
        super().__init__(uri, wrap_exceptions=False)
        self._store: AuthStore | None = None

    @property
    def base_exceptions(self) -> type[Exception]:
        return AuthError

    def bind_store(self, store: "AuthStore") -> None:
        if self._store is not None:
            fail_auth("unavailable")
        self._store = store

    def _required(self) -> "AuthStore":
        if self._store is None:
            fail_auth("unavailable")
        return self._store

    @staticmethod
    def _key(value: str) -> str:
        return hashlib.sha256(b"matchwise-pilot-limit-v1\x00" + value.encode("utf-8")).hexdigest()

    def incr(self, key: str, expiry: int, amount: int = 1) -> int:
        return self._required().increment_limit(self._key(key), expiry, amount)

    def get(self, key: str) -> int:
        return self._required().get_limit(self._key(key))[0]

    def get_expiry(self, key: str) -> float:
        return self._required().get_limit(self._key(key))[1]

    def clear(self, key: str) -> None:
        self._required().clear_limit(self._key(key))

    def reset(self) -> int:
        return self._required().reset_limits()

    def check(self) -> bool:
        return self._required().check()


class _ExplicitLimiter(Limiter):
    def get_app_config(self, key: str, default_value: Any = None) -> Any:
        # Authentication cannot inherit ambient flags that disable limits or add memory fallback.
        return default_value


class AuthThrottle:
    def __init__(self, store: "AuthStore") -> None:
        self.limiter = _ExplicitLimiter(
            key_func=lambda: "unused",
            storage_uri="shortcoat-postgres://",
            strategy="fixed-window",
            auto_check=False,
            enabled=True,
            swallow_errors=False,
            in_memory_fallback_enabled=False,
            config_filename=os.devnull,
        )
        backend = self.limiter.limiter
        if not isinstance(backend.storage, PostgresAuthStorage):
            fail_auth("unavailable")
        backend.storage.bind_store(store)
        self._backend = backend
        self._limit = parse("5/15 minutes")

    def visitor(self, key_hash: str) -> None:
        if not self._backend.hit(self._limit, "pilot-code", "visitor", key_hash):
            fail_auth("rate_limited")

    def email(self, email_hash: str) -> None:
        if not self._backend.hit(self._limit, "pilot-code", "email", email_hash):
            fail_auth("rate_limited")
