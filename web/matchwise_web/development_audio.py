"""Explicit local development start path; not the authenticated interview workflow."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import timedelta
from ipaddress import ip_address
from typing import Literal, Protocol
from urllib.parse import urlsplit

import aiohttp
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from livekit import api
from matchwise_core.development_audio import DevelopmentDispatch
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import WebSettings


class RoomOperations(Protocol):
    async def create_room(self, request: api.CreateRoomRequest, /) -> api.Room: ...

    async def delete_room(self, request: api.DeleteRoomRequest, /) -> api.DeleteRoomResponse: ...


class DispatchOperations(Protocol):
    async def create_dispatch(
        self, request: api.CreateAgentDispatchRequest, /
    ) -> api.AgentDispatch: ...

    async def delete_dispatch(self, dispatch_id: str, room_name: str) -> api.AgentDispatch: ...


class LiveKitClient(Protocol):
    @property
    def room(self) -> RoomOperations: ...

    @property
    def agent_dispatch(self) -> DispatchOperations: ...

    async def aclose(self) -> None: ...


ClientFactory = Callable[[WebSettings], LiveKitClient]
ErrorCode = Literal["disabled", "invalid_grants", "start_failed", "cleanup_failed"]
# The development start request is an empty JSON object.
DEVELOPMENT_AUDIO_BODY_BYTES = 64


class DevelopmentAudioError(RuntimeError):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(f"Development audio: {code}")


class DevelopmentAudioResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    livekit_url: str = Field(alias="livekitUrl", repr=False)
    participant_token: str = Field(alias="participantToken", repr=False)


class _EmptyStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


def create_livekit_client(settings: WebSettings) -> LiveKitClient:
    settings.require("livekit_url", "livekit_api_key", "livekit_api_secret")
    assert settings.livekit_url is not None
    assert settings.livekit_api_key is not None
    assert settings.livekit_api_secret is not None
    return api.LiveKitAPI(
        url=settings.livekit_url.get_secret_value(),
        api_key=settings.livekit_api_key.get_secret_value(),
        api_secret=settings.livekit_api_secret.get_secret_value(),
        timeout=aiohttp.ClientTimeout(total=10),
        failover=False,
    )


def validate_student_grants(grants: api.VideoGrants, room: str) -> None:
    """Fail closed on an expanded SDK grant, including future default privileges."""
    expected: dict[str, object] = {
        "room_join": True,
        "room": room,
        "can_publish": True,
        "can_subscribe": True,
        "can_publish_data": True,
        "can_publish_sources": ["microphone"],
    }
    for name, value in asdict(grants).items():
        if name in expected:
            required = expected[name]
            if type(value) is not type(required) or value != required:
                raise DevelopmentAudioError("invalid_grants")
        elif value is not None and value is not False:
            raise DevelopmentAudioError("invalid_grants")


def mint_student_token(settings: WebSettings, dispatch: DevelopmentDispatch) -> str:
    settings.require("livekit_api_key", "livekit_api_secret")
    assert settings.livekit_api_key is not None
    assert settings.livekit_api_secret is not None
    grants = api.VideoGrants(
        room_join=True,
        room=dispatch.room_name,
        can_publish=True,
        can_publish_sources=["microphone"],
        can_publish_data=True,
        can_subscribe=True,
    )
    validate_student_grants(grants, dispatch.room_name)
    return (
        api.AccessToken(
            settings.livekit_api_key.get_secret_value(),
            settings.livekit_api_secret.get_secret_value(),
        )
        .with_identity(dispatch.participant_identity)
        .with_name("Applicant")
        .with_ttl(timedelta(minutes=10))
        .with_grants(grants)
        .to_jwt()
    )


async def _cleanup(
    client: LiveKitClient, room: str, dispatch_id: str, room_attempted: bool
) -> tuple[bool, bool]:
    operations: list[Callable[[], Awaitable[object]]] = []
    if dispatch_id:
        operations.append(lambda: client.agent_dispatch.delete_dispatch(dispatch_id, room))
    if room_attempted:
        operations.append(lambda: client.room.delete_room(api.DeleteRoomRequest(room=room)))
    operations.append(client.aclose)
    failed = cancelled = False
    for operation in operations:
        try:
            await asyncio.wait_for(operation(), timeout=10)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            failed = True
    return failed, cancelled


class DevelopmentAudioService:
    def __init__(self, settings: WebSettings, client_factory: ClientFactory | None = None) -> None:
        self.settings = settings
        self.client_factory = client_factory or create_livekit_client

    async def start(self) -> DevelopmentAudioResponse:
        settings = self.settings
        if (
            settings.app_env != "development"
            or not settings.dev_audio_enabled
            or settings.mock_mode
        ):
            raise DevelopmentAudioError("disabled")
        settings.require("livekit_url", "livekit_api_key", "livekit_api_secret")
        assert settings.livekit_url is not None
        dispatch = DevelopmentDispatch.create()
        client: LiveKitClient | None = None
        dispatch_id = ""
        room_attempted = cancelled = False
        failure: DevelopmentAudioError | None = None
        try:
            client = self.client_factory(settings)
            room_attempted = True
            await client.room.create_room(
                api.CreateRoomRequest(name=dispatch.room_name, empty_timeout=60, max_participants=3)
            )
            created = await client.agent_dispatch.create_dispatch(
                api.CreateAgentDispatchRequest(
                    agent_name=settings.livekit_agent_name,
                    room=dispatch.room_name,
                    metadata=dispatch.model_dump_json(by_alias=True),
                    deployment=settings.livekit_agent_deployment,
                    restart_policy=api.JobRestartPolicy.JRP_NEVER,
                )
            )
            dispatch_id = created.id
            if not dispatch_id:
                raise DevelopmentAudioError("start_failed")
            response = DevelopmentAudioResponse(
                livekitUrl=settings.livekit_url.get_secret_value(),
                participantToken=mint_student_token(settings, dispatch),
            )
            await client.aclose()
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            failure = DevelopmentAudioError("start_failed")
        else:
            return response
        cleanup_failed = False
        if client is not None:
            cleanup_failed, cleanup_cancelled = await _cleanup(
                client, dispatch.room_name, dispatch_id, room_attempted
            )
            cancelled = cancelled or cleanup_cancelled
        if cancelled:
            message = (
                "Development audio cancellation cleanup failed."
                if cleanup_failed
                else "Development audio start cancelled."
            )
            raise asyncio.CancelledError(message)
        # Raise outside handlers so private SDK exception values are not retained.
        if cleanup_failed:
            failure = DevelopmentAudioError("cleanup_failed")
        assert failure is not None
        raise failure


def _loopback(host: str) -> bool:
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _local_request(request: Request) -> bool:
    if request.client is None or not _loopback(request.client.host):
        return False
    if any(name == "forwarded" or name.startswith("x-forwarded-") for name in request.headers):
        return False
    try:
        host = urlsplit(f"http://{request.headers.get('host', '')}")
        if (
            host.username
            or host.password
            or host.path
            or host.query
            or host.fragment
            or not host.hostname
            or (host.port is not None and not 1 <= host.port <= 65535)
            or not (host.hostname == "localhost" or _loopback(host.hostname))
        ):
            return False
        origin = request.headers.get("origin")
        if origin is not None:
            parsed = urlsplit(origin)
            expected = request.url
            if (
                parsed.scheme not in {"http", "https"}
                or (parsed.port is not None and not 1 <= parsed.port <= 65535)
                or parsed.hostname != expected.hostname
                or (parsed.port or (443 if parsed.scheme == "https" else 80))
                != (expected.port or (443 if expected.scheme == "https" else 80))
                or parsed.scheme != expected.scheme
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
                or parsed.password
            ):
                return False
    except ValueError:
        return False
    return True


def add_development_audio_route(
    application: FastAPI, client_factory: ClientFactory | None = None
) -> None:
    def reply(status: int, content: dict[str, object]) -> JSONResponse:
        return JSONResponse(
            status_code=status, content=content, headers={"Cache-Control": "no-store"}
        )

    @application.post("/api/dev/audio/start", include_in_schema=False)
    async def start(request: Request) -> JSONResponse:
        settings: WebSettings = request.app.state.settings
        if (
            settings.app_env != "development"
            or not settings.dev_audio_enabled
            or settings.mock_mode
            or not _local_request(request)
        ):
            return reply(404, {"detail": "Not Found"})
        if (
            request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            return reply(415, {"detail": "An empty JSON object is required."})
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > DEVELOPMENT_AUDIO_BODY_BYTES:
                return reply(400, {"detail": "An empty JSON object is required."})
        try:
            _EmptyStartRequest.model_validate_json(body)
        except ValidationError:
            return reply(400, {"detail": "An empty JSON object is required."})
        try:
            result = await DevelopmentAudioService(settings, client_factory).start()
        except DevelopmentAudioError as error:
            return reply(
                502,
                {"detail": "Development audio could not start.", "code": error.code},
            )
        return reply(200, result.model_dump(by_alias=True))
