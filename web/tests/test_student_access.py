"""Current server policy protects every student entry point before private work."""

import asyncio
from collections.abc import Iterator
from typing import cast
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from matchwise_web.auth.cookies import SESSION_COOKIE
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.config import WebSettings
from matchwise_web.cv.service import CvService
from matchwise_web.cv.store import SetupStore
from matchwise_web.interview.service import InterviewService
from matchwise_web.privacy.store import PrivacyStore
from matchwise_web.surveys.store import SurveyStore
from test_admin_http import ENV, ORIGIN, OWNER, STUDENT
from test_admin_http import admin_client as admin_client


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/allowance"),
        ("GET", "/api/privacy"),
        ("POST", "/api/privacy/acknowledge"),
        ("POST", "/api/cv/parse"),
        ("POST", "/api/cv/review"),
        ("POST", "/api/cv/remove"),
        ("POST", "/api/cv/discard"),
        ("GET", "/api/survey?context=coming_soon"),
        ("POST", "/api/survey"),
        ("POST", "/api/interview/start"),
        ("POST", f"/api/interview/{UUID(int=1)}/client-end"),
    ],
)
@pytest.mark.parametrize("identity", ["admin", "signed_out", "uninvited_admin"])
def test_only_students_can_reach_student_services(
    admin_client: tuple[TestClient, dict[str, str], Mock, Mock, AuthService],
    method: str,
    path: str,
    identity: str,
) -> None:
    client, cookies, _, allowance, auth = admin_client
    state = cast(FastAPI, client.app).state
    privacy = state.privacy_store = Mock(spec=PrivacyStore)
    survey = state.survey_store = Mock(spec=SurveyStore)
    cv = cast(CvService, state.cv_service)
    documents = Mock(spec=SetupStore, wraps=cv.store)
    cv.store = documents
    interview = state.interview_service = Mock(spec=InterviewService)
    if identity != "signed_out":
        client.cookies.set(SESSION_COOKIE, cookies[OWNER])
    if identity == "uninvited_admin":
        settings = WebSettings.from_environment(ENV | {"PILOT_ALLOWED_EMAILS": STUDENT})
        auth.policy = AuthPolicy(lambda: settings)
    read = False

    def body() -> Iterator[bytes]:
        nonlocal read
        read = True
        yield b"synthetic-private-marker"

    response = client.request(
        method,
        path,
        headers={"Origin": ORIGIN, "Content-Type": "application/json"},
        content=body() if method == "POST" else None,
    )
    assert response.status_code == (403 if identity == "admin" else 401)
    assert response.json()["code"] == ("forbidden" if identity == "admin" else "unauthorized")
    assert response.headers["Cache-Control"] == "no-store"
    assert not read and "synthetic-private-marker" not in response.text
    allowance.read.assert_not_awaited()
    assert not privacy.mock_calls and not survey.mock_calls
    documents.begin.assert_not_called()
    documents.read.assert_not_called()
    documents.update.assert_not_called()
    documents.discard_setup.assert_not_called()
    interview.start.assert_not_awaited()
    interview.client_end.assert_not_awaited()


def test_current_role_controls_existing_ticket_and_privacy_on_the_same_cookie(
    admin_client: tuple[TestClient, dict[str, str], Mock, Mock, AuthService],
) -> None:
    client, cookies, _, _, auth = admin_client
    cookie = cookies[STUDENT]
    digest = auth.codec().session_digest(cookie)
    principal = auth.current(cookie)
    assert digest is not None and principal is not None
    client.cookies.set(SESSION_COOKIE, cookie)
    privacy = cast(FastAPI, client.app).state.privacy_store = Mock(spec=PrivacyStore)
    privacy.status.return_value = {"schemaVersion": 1, "acknowledged": True}
    assert client.get("/api/privacy").status_code == 200
    assert asyncio.run(auth.session_valid(str(principal.user_id), digest))
    settings = WebSettings.from_environment(ENV | {"ADMIN_EMAILS": STUDENT})
    auth.policy = AuthPolicy(lambda: settings)
    assert client.get("/api/auth/me").json() == {"authenticated": True, "isAdmin": True}
    assert client.get("/api/admin/metrics").status_code == 200
    assert client.get("/api/privacy").status_code == 403
    assert not asyncio.run(auth.session_valid(str(principal.user_id), digest))
    privacy.status.assert_called_once_with(principal.user_id)
