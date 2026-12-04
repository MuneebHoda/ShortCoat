"""Real pinned SDK objects with explicit synthetic clients and signing settings."""

import asyncio
import json
from uuid import uuid4

import pytest
from livekit import api
from livekit.protocol import agent, agent_dispatch
from matchwise_web.config import WebSettings
from matchwise_web.interview.livekit import LiveKitDispatch
from matchwise_web.interview.ports import InterviewError, InterviewRecord
from test_web_development_audio import DEV_ENV, PRODUCTION_ENV, FakeLiveKitClient


@pytest.mark.parametrize("failure", ["create_room", "create_dispatch", "close"])
def test_failed_dispatch_stage_cleans_every_known_resource(failure: str) -> None:
    async def scenario() -> None:
        client = FakeLiveKitClient(failures={failure: 1})
        service = LiveKitDispatch(WebSettings.from_environment(DEV_ENV), lambda settings: client)
        interview_id = uuid4()
        with pytest.raises(InterviewError) as caught:
            await service.create(interview_id, "x" * 43)
        assert caught.value.__context__ is None
        assert client.deleted_rooms == [f"mw-{interview_id}"]
        if failure == "close":
            assert client.deleted_dispatches == [("synthetic-dispatch", f"mw-{interview_id}")]
        assert client.calls[-1] == "close"

    asyncio.run(scenario())


@pytest.mark.parametrize("stage", ["create_room", "create_dispatch", "close"])
def test_cancellation_does_not_lose_created_room_or_dispatch(stage: str) -> None:
    async def scenario() -> None:
        client = FakeLiveKitClient(cancel=stage)
        service = LiveKitDispatch(WebSettings.from_environment(DEV_ENV), lambda settings: client)
        interview_id = uuid4()
        with pytest.raises(asyncio.CancelledError):
            await service.create(interview_id, "x" * 43)
        assert client.deleted_rooms == [f"mw-{interview_id}"]
        if stage == "close":
            assert client.deleted_dispatches == [("synthetic-dispatch", f"mw-{interview_id}")]
        assert client.calls[-1] == "close"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("environment", "deployment", "target"),
    [
        (DEV_ENV, "shortcoat-dev", "shortcoat-dev"),
        (PRODUCTION_ENV, "staging", "staging"),
        (PRODUCTION_ENV, "production", ""),
    ],
)
def test_dispatch_targets_worker_and_keeps_private_context_separate(
    environment: dict[str, str], deployment: str, target: str
) -> None:
    async def scenario() -> None:
        client = FakeLiveKitClient()
        settings = WebSettings.from_environment(
            environment | {"LIVEKIT_AGENT_DEPLOYMENT": deployment}
        )
        service = LiveKitDispatch(settings, lambda settings: client)
        interview_id = uuid4()
        ticket = "x" * 43
        result = await service.create(interview_id, ticket)
        assert client.dispatches[0].deployment == target
        assert json.loads(client.dispatches[0].metadata) == {
            "interviewId": str(interview_id),
            "ticket": ticket,
        }
        claims = api.TokenVerifier(
            environment["LIVEKIT_API_KEY"], environment["LIVEKIT_API_SECRET"]
        ).verify(result.participant_token)
        assert claims.identity == f"student-{interview_id}"
        assert claims.metadata == "" and claims.attributes == {} and claims.room_config is None
        assert claims.video is not None
        assert claims.video.can_publish_sources == ["microphone"]
        assert client.calls == ["create_room", "create_dispatch", "close"]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("invalid", "include_job_room"),
    [
        (None, True),
        (None, False),
        ("dispatch_id", False),
        ("dispatch_room", False),
        ("dispatch_agent", False),
        ("job_id", False),
        ("job_dispatch", False),
        ("job_agent", False),
        ("identity", False),
        ("job_room", True),
        ("empty_job_room", True),
    ],
)
def test_binding_uses_trusted_dispatch_lookup(invalid: str | None, include_job_room: bool) -> None:
    async def scenario() -> None:
        interview_id = uuid4()
        record = InterviewRecord(interview_id, "synthetic-owner", "test+12345678", "dispatch-1")

        class LookupClient(FakeLiveKitClient):
            async def get_dispatch(self, dispatch_id: str, room_name: str) -> api.AgentDispatch:
                assert dispatch_id == record.dispatch_id and room_name == record.room_name
                job_room_name = {"job_room": "wrong", "empty_job_room": ""}.get(
                    invalid or "", room_name
                )
                return api.AgentDispatch(
                    id="wrong" if invalid == "dispatch_id" else dispatch_id,
                    room="wrong" if invalid == "dispatch_room" else room_name,
                    agent_name="wrong" if invalid == "dispatch_agent" else "matchwise-interviewer",
                    state=agent_dispatch.AgentDispatchState(
                        jobs=[
                            agent.Job(
                                id="wrong" if invalid == "job_id" else "job-1",
                                dispatch_id="wrong" if invalid == "job_dispatch" else dispatch_id,
                                room=api.Room(name=job_room_name) if include_job_room else None,
                                agent_name=(
                                    "wrong" if invalid == "job_agent" else "matchwise-interviewer"
                                ),
                                state=agent.JobState(
                                    participant_identity=(
                                        "wrong" if invalid == "identity" else record.agent_identity
                                    )
                                ),
                            )
                        ]
                    ),
                )

        client = LookupClient()
        service = LiveKitDispatch(WebSettings.from_environment(DEV_ENV), lambda settings: client)
        assert await service.verify(record, "job-1") is (invalid is None)
        assert client.calls == ["close"]

    asyncio.run(scenario())
