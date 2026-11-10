"""Real signed SDK tokens and fake room services; never use vendor credentials."""

import asyncio
import json
import traceback
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from jwt.exceptions import ExpiredSignatureError, InvalidSignatureError
from livekit import api
from matchwise_core.development_audio import DevelopmentDispatch
from matchwise_core.instructions import PublicSpecialty
from matchwise_web import development_audio as audio
from matchwise_web import main
from matchwise_web.config import WebSettings

PRIVATE = "SYNTHETIC_PRIVATE_AUDIO_CANARY"
DEV_ENV = {
    "APP_ENV": "development",
    "MOCK_MODE": "false",
    "DEV_AUDIO_ENABLED": "true",
    "LIVEKIT_URL": "wss://synthetic.livekit.invalid",
    "LIVEKIT_API_KEY": "synthetic-key-id",
    "LIVEKIT_API_SECRET": "synthetic-" * 4,
    "LIVEKIT_AGENT_DEPLOYMENT": "shortcoat-dev",
}
PRODUCTION_ENV = DEV_ENV | {
    "APP_ENV": "production",
    "DEV_AUDIO_ENABLED": "false",
    "DATABASE_URL": "postgresql://synthetic:synthetic@localhost:5432/synthetic",
    "SESSION_SECRET": "synthetic-session-secret",
    "EMAIL_HASH_SECRET": "synthetic-email-secret",
    "PILOT_CODE_SECRET": "synthetic-code-secret",
    "PILOT_ALLOWED_EMAILS": "student@synthetic.invalid",
    "ADMIN_EMAILS": "admin@synthetic.invalid",
    "AGENT_SHARED_SECRET": "synthetic-shared-secret",
    "ANTHROPIC_API_KEY": "synthetic-anthropic-secret",
    # Issue #37: production requires its explicit browser origin.
    "PUBLIC_ORIGIN": "https://shortcoat.synthetic.invalid",
}


class FakeLiveKitClient:
    def __init__(self, failures: dict[str, int] | None = None, cancel: str = "") -> None:
        self.calls: list[str] = []
        self.rooms: list[api.CreateRoomRequest] = []
        self.dispatches: list[api.CreateAgentDispatchRequest] = []
        self.deleted_rooms: list[str] = []
        self.deleted_dispatches: list[tuple[str, str]] = []
        self.failures = failures or {}
        self.cancel = cancel

    @property
    def room(self) -> "FakeLiveKitClient":
        return self

    @property
    def agent_dispatch(self) -> "FakeLiveKitClient":
        return self

    def _call(self, name: str) -> None:
        self.calls.append(name)
        if self.cancel == name:
            self.cancel = ""
            raise asyncio.CancelledError(PRIVATE)
        if self.failures.get(name, 0):
            self.failures[name] -= 1
            raise RuntimeError(PRIVATE)

    async def create_room(self, request: api.CreateRoomRequest, /) -> api.Room:
        self.rooms.append(request)
        self._call("create_room")
        return api.Room(name=request.name)

    async def delete_room(self, request: api.DeleteRoomRequest, /) -> api.DeleteRoomResponse:
        self.deleted_rooms.append(request.room)
        self._call("delete_room")
        return api.DeleteRoomResponse()

    async def create_dispatch(
        self, request: api.CreateAgentDispatchRequest, /
    ) -> api.AgentDispatch:
        self.dispatches.append(request)
        self._call("create_dispatch")
        return api.AgentDispatch(id="synthetic-dispatch")

    async def delete_dispatch(self, dispatch_id: str, room_name: str) -> api.AgentDispatch:
        self.deleted_dispatches.append((dispatch_id, room_name))
        self._call("delete_dispatch")
        return api.AgentDispatch(id=dispatch_id)

    async def aclose(self) -> None:
        self._call("close")


@pytest.fixture(autouse=True)
def synthetic_public_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        main,
        "load_instruction_sets",
        lambda *args, **kwargs: SimpleNamespace(
            instruction_version="synthetic-v1+1234abcd",
            public_specialties=(
                PublicSpecialty(id="internal-medicine", name="Internal Medicine", status="active"),
            ),
        ),
    )


def _settings() -> WebSettings:
    return WebSettings.from_environment(DEV_ENV)


def _client(
    service: FakeLiveKitClient,
    *,
    environ: dict[str, str] | None = None,
    peer: str = "127.0.0.1",
    base_url: str = "http://127.0.0.1:8000",
) -> TestClient:
    return TestClient(
        main.create_app(
            environ=DEV_ENV if environ is None else environ,
            development_audio_client_factory=lambda settings: service,
        ),
        base_url=base_url,
        client=(peer, 50000),
    )


def test_actual_sdk_factory_uses_explicit_credentials_and_closes_without_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIVEKIT_TOKEN", PRIVATE)

    async def exercise() -> None:
        client = audio.create_livekit_client(_settings())
        assert isinstance(client, api.LiveKitAPI)
        assert client.room.api_key == DEV_ENV["LIVEKIT_API_KEY"]
        assert client.room.api_secret == DEV_ENV["LIVEKIT_API_SECRET"]
        assert client.room._token is None
        assert client.room._client._failover is False
        assert client._session is not None
        assert client._session.timeout.total == 10
        await client.aclose()
        assert client._session.closed

    asyncio.run(exercise())


def test_signed_token_is_room_specific_microphone_only_and_short_lived() -> None:
    dispatch = DevelopmentDispatch.create()
    token = audio.mint_student_token(_settings(), dispatch)
    verifier = api.TokenVerifier(
        DEV_ENV["LIVEKIT_API_KEY"], DEV_ENV["LIVEKIT_API_SECRET"], leeway=timedelta(0)
    )
    claims = verifier.verify(token)
    assert claims.identity == dispatch.participant_identity
    assert claims.name == "Applicant"
    assert claims.metadata == ""
    assert claims.attributes == {}
    assert claims.room_config is None
    assert claims.video is not None
    audio.validate_student_grants(claims.video, dispatch.room_name)
    assert claims.video.can_publish_sources == ["microphone"]
    import jwt

    payload = jwt.decode(
        token,
        DEV_ENV["LIVEKIT_API_SECRET"],
        issuer=DEV_ENV["LIVEKIT_API_KEY"],
        algorithms=["HS256"],
    )
    assert set(payload) == {"sub", "iss", "nbf", "exp", "name", "video"}
    assert 600 <= payload["exp"] - payload["nbf"] <= 601
    assert DEV_ENV["LIVEKIT_API_SECRET"] not in json.dumps(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("room_join", False),
        ("room_join", 1),
        ("room", "mw-another-room"),
        ("can_publish", False),
        ("can_subscribe", False),
        ("can_publish_data", False),
        ("can_publish_sources", None),
        ("can_publish_sources", []),
        ("can_publish_sources", ["camera"]),
        ("can_publish_sources", ["screen_share"]),
        ("can_publish_sources", ["screen_share_audio"]),
        ("can_publish_sources", ["microphone", "camera"]),
        ("can_publish_sources", ["microphone", "screen_share"]),
        ("can_publish_sources", ["microphone", "screen_share_audio"]),
        ("room_create", True),
        ("room_list", True),
        ("room_record", True),
        ("room_admin", True),
        ("room_admin", 0),
        ("room_admin", 0.0),
        ("room_admin", ""),
        ("agent", 0),
        ("agent", 0.0),
        ("agent", ""),
        ("can_manage_agent_session", 0),
        ("can_manage_agent_session", 0.0),
        ("can_manage_agent_session", ""),
        ("destination_room", ""),
        ("destination_room", "mw-another-room"),
        ("ingress_admin", True),
        ("recorder", True),
        ("agent", True),
        ("hidden", True),
        ("can_update_own_metadata", True),
        ("can_manage_agent_session", True),
        ("can_subscribe_metrics", True),
    ],
)
def test_expanded_or_invalid_sdk_grants_are_rejected(field: str, value: object) -> None:
    grants = api.VideoGrants(
        room_join=True, room="mw-synthetic", can_publish_sources=["microphone"]
    )
    setattr(grants, field, value)
    with pytest.raises(audio.DevelopmentAudioError, match="invalid_grants"):
        audio.validate_student_grants(grants, "mw-synthetic")


def test_sdk_rejects_expired_and_tampered_tokens() -> None:
    dispatch = DevelopmentDispatch.create()
    expired = (
        api.AccessToken(DEV_ENV["LIVEKIT_API_KEY"], DEV_ENV["LIVEKIT_API_SECRET"])
        .with_identity(dispatch.participant_identity)
        .with_grants(api.VideoGrants(room_join=True, room=dispatch.room_name))
        .with_ttl(timedelta(seconds=-5))
        .to_jwt()
    )
    verifier = api.TokenVerifier(
        DEV_ENV["LIVEKIT_API_KEY"], DEV_ENV["LIVEKIT_API_SECRET"], leeway=timedelta(0)
    )
    with pytest.raises(ExpiredSignatureError):
        verifier.verify(expired)
    token = audio.mint_student_token(_settings(), dispatch)
    wrong_secret_verifier = api.TokenVerifier(
        DEV_ENV["LIVEKIT_API_KEY"], "synthetic-wrong-secret-at-least-32-characters"
    )
    with pytest.raises(InvalidSignatureError):
        wrong_secret_verifier.verify(token)


def test_runtime_creates_unique_rooms_and_explicit_development_dispatch() -> None:
    fake = FakeLiveKitClient()
    service = audio.DevelopmentAudioService(_settings(), lambda settings: fake)
    responses = [asyncio.run(service.start()), asyncio.run(service.start())]
    assert fake.calls == ["create_room", "create_dispatch", "close"] * 2
    assert fake.rooms[0].name != fake.rooms[1].name
    for room, request, response in zip(fake.rooms, fake.dispatches, responses, strict=True):
        metadata = DevelopmentDispatch.from_json(request.metadata)
        assert room.name == metadata.room_name
        assert room.empty_timeout == 60
        assert room.max_participants == 3
        assert room.metadata == ""
        assert not room.HasField("egress")
        assert request.room == room.name
        assert request.agent_name == "matchwise-interviewer"
        assert request.deployment == "shortcoat-dev"
        assert request.restart_policy == api.JobRestartPolicy.JRP_NEVER
        assert set(json.loads(request.metadata)) == {"interviewId"}
        assert response.livekit_url == DEV_ENV["LIVEKIT_URL"]
        claims = api.TokenVerifier(
            DEV_ENV["LIVEKIT_API_KEY"], DEV_ENV["LIVEKIT_API_SECRET"]
        ).verify(response.participant_token)
        assert claims.identity == metadata.participant_identity
        assert response.participant_token not in repr(response)


@pytest.mark.parametrize(
    ("failures", "expected", "code"),
    [
        ({"create_room": 1}, ["create_room", "delete_room", "close"], "start_failed"),
        (
            {"create_dispatch": 1},
            ["create_room", "create_dispatch", "delete_room", "close"],
            "start_failed",
        ),
        (
            {"close": 1},
            ["create_room", "create_dispatch", "close", "delete_dispatch", "delete_room", "close"],
            "start_failed",
        ),
        (
            {"create_dispatch": 1, "delete_room": 1},
            ["create_room", "create_dispatch", "delete_room", "close"],
            "cleanup_failed",
        ),
        (
            {"create_dispatch": 1, "close": 1},
            ["create_room", "create_dispatch", "delete_room", "close"],
            "cleanup_failed",
        ),
    ],
)
def test_failures_clean_up_without_leaking_sdk_errors(
    failures: dict[str, int], expected: list[str], code: str, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeLiveKitClient(failures)
    with pytest.raises(audio.DevelopmentAudioError) as caught:
        asyncio.run(audio.DevelopmentAudioService(_settings(), lambda settings: fake).start())
    assert caught.value.code == code
    assert fake.calls == expected
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    diagnostic = "".join(traceback.format_exception(caught.value))
    assert PRIVATE not in diagnostic
    assert PRIVATE not in caplog.text


def test_token_failure_cleans_dispatch_and_room_even_if_dispatch_delete_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_token(settings: WebSettings, dispatch: DevelopmentDispatch) -> str:
        raise RuntimeError(PRIVATE)

    monkeypatch.setattr(audio, "mint_student_token", fail_token)
    fake = FakeLiveKitClient({"delete_dispatch": 1})
    with pytest.raises(audio.DevelopmentAudioError, match="cleanup_failed"):
        asyncio.run(audio.DevelopmentAudioService(_settings(), lambda settings: fake).start())
    assert fake.calls == [
        "create_room",
        "create_dispatch",
        "delete_dispatch",
        "delete_room",
        "close",
    ]
    assert fake.deleted_rooms == [fake.rooms[0].name]
    assert fake.deleted_dispatches == [("synthetic-dispatch", fake.rooms[0].name)]


def test_client_construction_failure_is_safe() -> None:
    def fail_client(settings: WebSettings) -> audio.LiveKitClient:
        raise RuntimeError(PRIVATE)

    with pytest.raises(audio.DevelopmentAudioError, match="start_failed") as caught:
        asyncio.run(audio.DevelopmentAudioService(_settings(), fail_client).start())
    assert caught.value.__context__ is None
    assert PRIVATE not in str(caught.value)


@pytest.mark.parametrize("cancel", ["create_room", "create_dispatch", "close"])
def test_cancellation_cleans_up_and_is_not_converted_to_success(cancel: str) -> None:
    fake = FakeLiveKitClient(cancel=cancel)
    with pytest.raises(asyncio.CancelledError) as caught:
        asyncio.run(audio.DevelopmentAudioService(_settings(), lambda settings: fake).start())
    assert fake.calls[-1] == "close"
    assert "delete_room" in fake.calls
    assert PRIVATE not in str(caught.value)


def test_cancellation_during_cleanup_still_closes_client() -> None:
    fake = FakeLiveKitClient({"create_dispatch": 1}, cancel="delete_room")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(audio.DevelopmentAudioService(_settings(), lambda settings: fake).start())
    assert fake.calls == ["create_room", "create_dispatch", "delete_room", "close"]


def test_endpoint_returns_only_the_documented_development_connection_contract() -> None:
    fake = FakeLiveKitClient()
    with _client(fake) as client:
        response = client.post(
            "/api/dev/audio/start", json={}, headers={"Origin": "http://127.0.0.1:8000"}
        )
    assert response.status_code == 200
    assert set(response.json()) == {"livekitUrl", "participantToken"}
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    assert DEV_ENV["LIVEKIT_API_SECRET"] not in response.text
    assert DEV_ENV["LIVEKIT_API_KEY"] not in response.text


@pytest.mark.parametrize(
    ("peer", "base_url"),
    [("::1", "http://[::1]:8000"), ("127.0.0.1", "http://localhost:8000")],
)
def test_explicit_localhost_and_ipv6_requests_can_start(peer: str, base_url: str) -> None:
    fake = FakeLiveKitClient()
    with _client(fake, peer=peer, base_url=base_url) as client:
        response = client.post("/api/dev/audio/start", json={}, headers={"Origin": base_url})
    assert response.status_code == 200
    assert fake.calls == ["create_room", "create_dispatch", "close"]


@pytest.mark.parametrize(
    "environment",
    [
        {"APP_ENV": "development", "MOCK_MODE": "true"},
        PRODUCTION_ENV,
    ],
)
def test_disabled_and_production_routes_are_unavailable_before_body_validation(
    environment: dict[str, str],
) -> None:
    fake = FakeLiveKitClient()
    with _client(fake, environ=environment) as client:
        response = client.post("/api/dev/audio/start", content=PRIVATE)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
    assert response.headers["cache-control"] == "no-store"
    assert fake.calls == []


@pytest.mark.parametrize("peer", ["192.0.2.3", "10.0.0.1", "testclient", "::ffff:192.0.2.3"])
def test_nonloopback_transport_cannot_start(peer: str) -> None:
    fake = FakeLiveKitClient()
    with _client(fake, peer=peer) as client:
        response = client.post("/api/dev/audio/start", json={})
    assert response.status_code == 404
    assert fake.calls == []


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "synthetic.invalid:8000"},
        {"Host": "user@localhost:8000"},
        {"Host": "localhost:65536"},
        {"Origin": "http://synthetic.invalid:8000"},
        {"Origin": "http://127.0.0.1:5173"},
        {"Origin": "http://127.0.0.1:0"},
        {"Origin": "https://127.0.0.1:8000"},
        {"Origin": "null"},
        {"Origin": "http://127.0.0.1:8000/path"},
        {"Origin": "http://user@127.0.0.1:8000"},
        {"Forwarded": "for=127.0.0.1"},
        {"X-Forwarded-For": "127.0.0.1"},
        {"X-Forwarded-Host": "127.0.0.1"},
        {"X-Forwarded-Proto": "http"},
    ],
)
def test_host_origin_and_proxy_headers_cannot_bypass_local_boundary(
    headers: dict[str, str],
) -> None:
    fake = FakeLiveKitClient()
    with _client(fake) as client:
        response = client.post("/api/dev/audio/start", json={}, headers=headers)
    assert response.status_code == 404
    assert fake.calls == []


@pytest.mark.parametrize(
    ("content", "content_type", "status"),
    [
        (b"{}", "text/plain", 415),
        (b"", "application/json", 400),
        (b"null", "application/json", 400),
        (b"[]", "application/json", 400),
        (PRIVATE.encode(), "application/json", 400),
        (json.dumps({"context": PRIVATE}).encode(), "application/json", 400),
        ((" " * 65 + "{}").encode(), "application/json", 400),
    ],
)
def test_empty_json_request_rejects_content_and_oversized_bodies(
    content: bytes, content_type: str, status: int
) -> None:
    fake = FakeLiveKitClient()
    with _client(fake) as client:
        response = client.post(
            "/api/dev/audio/start", content=content, headers={"Content-Type": content_type}
        )
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert PRIVATE not in response.text
    assert fake.calls == []


def test_endpoint_failure_is_fixed_and_content_free(caplog: pytest.LogCaptureFixture) -> None:
    fake = FakeLiveKitClient({"create_dispatch": 1})
    with _client(fake) as client:
        response = client.post("/api/dev/audio/start", json={})
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/config").status_code == 200
        unavailable = client.post("/api/interview/start", json={})
        assert unavailable.status_code == 503
        assert unavailable.json()["code"] == "unavailable"
    assert response.status_code == 502
    assert response.json() == {
        "detail": "Development audio could not start.",
        "code": "start_failed",
    }
    assert PRIVATE not in response.text
    assert PRIVATE not in caplog.text


def test_direct_service_rejects_mock_mode() -> None:
    settings = WebSettings.from_environment({"MOCK_MODE": "true"})
    fake = FakeLiveKitClient()
    with pytest.raises(audio.DevelopmentAudioError, match="disabled"):
        asyncio.run(audio.DevelopmentAudioService(settings, lambda settings: fake).start())
    assert fake.calls == []
