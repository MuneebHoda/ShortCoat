from fastapi import FastAPI
from fastapi.testclient import TestClient
from matchwise_web.main import create_app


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


def test_unknown_route_is_not_a_successful_health_check() -> None:
    with TestClient(_app()) as client:
        response = client.get("/api/not-implemented")

    assert response.status_code == 404


def test_health_rejects_mutation() -> None:
    with TestClient(_app()) as client:
        response = client.post("/api/health", json={"status": "changed"})

    assert response.status_code == 405
