from email.message import Message
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from matchwise_web import _revision
from matchwise_web.main import create_app

from scripts.release.common import ReleaseError
from scripts.release.run import web_ready

REVISION = "a" * 40
HEADER = "X-ShortCoat-Revision"


def _app() -> FastAPI:
    return create_app(
        environ={"MOCK_MODE": "true", "APP_ENV": "development", "AVATAR_MODE": "none"}
    )


def test_health_is_content_free_and_requires_no_credentials() -> None:
    with TestClient(_app()) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok"}
    assert "set-cookie" not in response.headers
    assert HEADER not in response.headers


def test_health_reports_only_the_packaged_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_revision, "GIT_SHA", REVISION)
    monkeypatch.setenv("SHORTCOAT_GIT_SHA", "b" * 40)
    with TestClient(_app()) as client:
        response = client.get("/api/health", headers={HEADER: "c" * 40})
        assert response.json() == {"status": "ok"}
        assert response.headers[HEADER] == REVISION
        assert HEADER not in client.get("/api/config").headers
        assert HEADER not in client.post("/api/health").headers


def test_invalid_stamp_is_never_exposed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_revision, "GIT_SHA", "invalid-stamp")
    with TestClient(_app()) as client:
        assert HEADER not in client.get("/api/health").headers


@pytest.mark.parametrize("revisions", [[REVISION], [], ["b" * 40], [REVISION, REVISION]])
def test_packaged_readiness_requires_one_matching_revision(revisions: list[str]) -> None:
    headers = Message()
    for revision in revisions:
        headers[HEADER] = revision
    with patch("scripts.release.run.HTTPConnection") as connection:
        child = connection.return_value
        reply = child.getresponse.return_value.__enter__.return_value
        reply.status = 200
        reply.headers = headers
        if revisions == [REVISION]:
            assert web_ready(1234, REVISION)
        else:
            with pytest.raises(ReleaseError, match="web_revision_mismatch"):
                web_ready(1234, REVISION)
        child.request.assert_called_once_with("GET", "/api/health")
        child.close.assert_called_once()


def test_unknown_route_is_not_a_successful_health_check() -> None:
    with TestClient(_app()) as client:
        response = client.get("/api/not-implemented")

    assert response.status_code == 404


def test_health_rejects_mutation() -> None:
    with TestClient(_app()) as client:
        response = client.post("/api/health", json={"status": "changed"})

    assert response.status_code == 405
