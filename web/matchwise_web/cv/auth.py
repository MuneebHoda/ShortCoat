"""Opaque setup ownership derived only from the existing verified session."""

from dataclasses import dataclass

from fastapi import Request

from ..auth.errors import AuthError
from ..auth.service import AuthService, require_same_origin
from ..interview.ports import InterviewError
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
        principal = await auth.authenticate(request)
        if principal is None or principal.session_key is None:
            fail_cv("unauthorized")
        result = SessionBinding(principal.user_id, principal.session_key)
    except (AuthError, InterviewError) as error:
        failure = "forbidden" if error.code == "forbidden" else "unavailable"
    except Exception as error:
        failure = error.code if isinstance(error, CvError) else "unavailable"
    if failure is not None:
        fail_cv(failure)
    return result
