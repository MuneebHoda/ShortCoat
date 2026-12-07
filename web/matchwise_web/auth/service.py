"""Verified pilot sessions and the existing interview identity adapter."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from fastapi import Request
from pydantic import SecretStr
from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from ..config import WebSettings
from ..db import create_metadata_engine
from ..interview.ports import InterviewError, Principal
from .cookies import (
    SESSION_COOKIE,
    SESSION_SECONDS,
    CookieCodec,
    Visitor,
    read_cookie,
)
from .errors import AuthError, fail_auth
from .inputs import LoginInput
from .policy import AuthPolicy
from .throttle import AuthThrottle

if TYPE_CHECKING:
    from .store import AuthPrincipal, AuthStore


def _origin(value: str) -> tuple[str, str, int]:
    if (
        not value.isascii()
        or len(value) > 2048
        or any(ord(character) <= 32 or ord(character) == 127 for character in value)
        or "\\" in value
        or "?" in value
        or "#" in value
    ):
        fail_auth("forbidden")
    failed = False
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.netloc.endswith(":")
            or (parsed.port is not None and not 1 <= parsed.port <= 65535)
        ):
            raise ValueError
        result = (
            parsed.scheme,
            parsed.hostname.lower(),
            parsed.port or (443 if parsed.scheme == "https" else 80),
        )
    except Exception:
        failed = True
    if failed:
        fail_auth("forbidden")
    return result


def _configured_origin(request: Request) -> str | None:
    """The validated PUBLIC_ORIGIN setting, never a request or forwarded header."""
    state = getattr(request.scope.get("app"), "state", None)
    value = getattr(getattr(state, "settings", None), "public_origin", None)
    return value if isinstance(value, str) else None


def require_same_origin(request: Request) -> None:
    origins = request.headers.getlist("origin")
    sites = request.headers.getlist("sec-fetch-site")
    hosts = request.headers.getlist("host")
    if len(origins) > 1 or len(sites) > 1 or len(hosts) != 1:
        fail_auth("forbidden")
    if sites and sites[0] not in {"same-origin", "none"}:
        fail_auth("forbidden")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and len(origins) != 1:
        fail_auth("forbidden")
    # Behind a TLS-terminating proxy the configured public origin is authoritative;
    # without it (development), the request's own scheme and Host define the origin.
    expected = _configured_origin(request) or f"{request.url.scheme}://{hosts[0]}"
    if origins and _origin(origins[0]) != _origin(expected):
        fail_auth("forbidden")


def discard_private_setup(request: Request, session_key: str | None) -> None:
    """Drop any setup or unconsumed interview ticket owned by this session."""
    state = getattr(request.scope.get("app"), "state", None)
    cleanup: Callable[[str], None] | None = getattr(state, "private_setup_cleanup", None)
    if session_key is not None and cleanup is not None:
        cleanup(session_key)


@dataclass(frozen=True, slots=True, repr=False)
class LoginResult:
    cookie: SecretStr
    is_admin: bool
    expires_at: datetime


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AuthService:
    def __init__(
        self,
        policy: AuthPolicy,
        store: "AuthStore",
        *,
        owned_engine: Engine | None = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.policy = policy
        self.store = store
        self.throttle = AuthThrottle(store)
        self._owned_engine = owned_engine
        self._clock = clock

    @classmethod
    def from_settings(cls, settings_provider: Callable[[], WebSettings]) -> "AuthService | None":
        settings = settings_provider()
        if settings.auth_mode != "code" or settings.database_url is None:
            return None
        policy = AuthPolicy(settings_provider)
        failed = False
        engine: Engine | None = None
        try:
            policy.require()
            from .store import AuthStore

            engine = create_metadata_engine(settings.database_url)
            result = cls(policy, AuthStore(engine), owned_engine=engine)
        except Exception:
            failed = True
        if failed:
            if engine is not None:
                engine.dispose()
            return None
        return result

    def codec(self) -> CookieCodec:
        return CookieCodec(self.policy.session_secret)

    def login(self, raw: bytes, visitor: Visitor) -> LoginResult:
        self.policy.require()
        self.throttle.visitor(visitor.key_hash)
        value = LoginInput.parse(raw)
        email_hash = self.policy.email_hash(value.email)
        self.throttle.email(email_hash)
        verified_hash, allowed = self.policy.verify(value.email, value.code.get_secret_value())
        if not allowed or verified_hash != email_hash:
            fail_auth("invalid_credentials")
        is_admin = self.policy.is_admin_hash(email_hash)
        now = self._clock()
        if not isinstance(now, datetime) or now.utcoffset() is None:
            fail_auth("unavailable")
        credential = self.codec().new_session()
        self.store.create_session(email_hash, credential.digest.get_secret_value())
        return LoginResult(
            credential.value,
            is_admin,
            now.astimezone(UTC) + timedelta(seconds=SESSION_SECONDS),
        )

    def current(self, cookie: str | None) -> "AuthPrincipal | None":
        return self._current_session(self.codec().session_digest(cookie))

    def _current_session(self, digest: str | None) -> "AuthPrincipal | None":
        if digest is None:
            return None
        principal = self.store.authenticate(digest)
        if principal is None or not self.policy.is_invited_hash(principal.email_hash):
            return None
        return principal

    def logout(self, cookie: str | None) -> None:
        digest = self.codec().session_digest(cookie)
        if digest is not None:
            self.store.revoke(digest)

    async def authenticate(self, request: Request) -> Principal | None:
        """Resolve a student action against today's invite and administrator policy."""
        unavailable = False
        try:
            require_same_origin(request)
            digest = self.codec().session_digest(read_cookie(request, SESSION_COOKIE))
            if digest is None:
                return None
            principal = await run_in_threadpool(self._current_session, digest)
            if principal is not None and not self.policy.is_admin_hash(principal.email_hash):
                return Principal(str(principal.user_id), digest)
            # This same-origin session can no longer own private setup or pending tickets.
            discard_private_setup(request, digest)
            if principal is not None:
                raise InterviewError("forbidden")
        except AuthError as error:
            unavailable = error.code == "unavailable"
        if unavailable:
            try:
                raise InterviewError("unavailable") from None
            except InterviewError as error:
                error.__cause__ = error.__context__ = None
                raise
        return None

    async def session_valid(self, owner_id: str, session_key: str) -> bool:
        """Revalidate the already-verified ticket owner's opaque session digest."""
        unavailable = False
        try:
            principal = await run_in_threadpool(self._current_session, session_key)
            return bool(
                principal is not None
                and str(principal.user_id) == owner_id
                and not self.policy.is_admin_hash(principal.email_hash)
            )
        except AuthError:
            unavailable = True
        if unavailable:
            raise InterviewError("unavailable") from None
        return False

    async def require_admin(self, request: Request) -> Principal:
        require_same_origin(request)
        principal = await run_in_threadpool(self.current, read_cookie(request, SESSION_COOKIE))
        if principal is None:
            fail_auth("unauthorized")
        if not self.policy.is_admin_hash(principal.email_hash):
            fail_auth("forbidden")
        return Principal(str(principal.user_id))

    def close(self) -> None:
        if self._owned_engine is not None:
            self._owned_engine.dispose()
