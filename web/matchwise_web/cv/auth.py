"""Opaque setup ownership derived only from the existing verified session."""

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from ..auth.cookies import SESSION_COOKIE, read_cookie
from ..auth.errors import AuthError
from ..auth.service import AuthService, require_same_origin
from .errors import CvError, fail_cv


@dataclass(frozen=True, slots=True, repr=False)
class SessionBinding:
    owner_id: str
    session_key: str


async def authenticate(request: Request) -> SessionBinding:
    failure: str | None = None
    try:
        require_same_origin(request)
        auth: AuthService | None = getattr(request.app.state, "auth_service", None)
        if auth is None:
            fail_cv("unavailable")
        cookie = read_cookie(request, SESSION_COOKIE)
        digest = auth.codec().session_digest(cookie)
        principal = await run_in_threadpool(auth.current, cookie)
        if principal is None:
            cleanup: Callable[[str], None] | None = getattr(
                request.app.state, "private_setup_cleanup", None
            )
            if digest is not None and cleanup is not None:
                cleanup(digest)
            fail_cv("unauthorized")
        if digest is None:
            fail_cv("unauthorized")
        result = SessionBinding(str(principal.user_id), digest)
    except AuthError as error:
        failure = "forbidden" if error.code == "forbidden" else "unavailable"
    except Exception as error:
        failure = error.code if isinstance(error, CvError) else "unavailable"
    if failure is not None:
        fail_cv(failure)
    return result
