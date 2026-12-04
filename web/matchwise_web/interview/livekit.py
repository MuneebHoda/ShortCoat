"""Pinned server API adapter reusing #28's client and microphone-only token grants."""

import asyncio
from dataclasses import replace
from typing import Protocol, cast
from uuid import UUID

from livekit import api
from matchwise_core.development_audio import DevelopmentDispatch
from matchwise_core.interview_contracts import ContextDispatch

from ..config import WebSettings
from ..development_audio import (
    ClientFactory,
    LiveKitClient,
    _cleanup,
    create_livekit_client,
    mint_student_token,
)
from .ports import DispatchResult, InterviewError, InterviewRecord


class _DispatchLookup(Protocol):
    async def get_dispatch(self, dispatch_id: str, room_name: str) -> api.AgentDispatch | None: ...


class LiveKitDispatch:
    def __init__(
        self, settings: WebSettings, factory: ClientFactory = create_livekit_client
    ) -> None:
        self.settings = settings
        self.factory = factory

    async def create(self, interview_id: UUID, ticket: str) -> DispatchResult:
        record = InterviewRecord(interview_id, "", "")
        client: LiveKitClient | None = None
        failed = cancelled = False
        room_attempted = False
        response: DispatchResult | None = None
        deployment = self.settings.livekit_agent_deployment
        if self.settings.app_env == "production" and deployment == "production":
            # An empty dispatch deployment targets LiveKit's reserved production worker.
            deployment = ""
        try:
            client = self.factory(self.settings)
            room_attempted = True
            await asyncio.wait_for(
                client.room.create_room(
                    api.CreateRoomRequest(
                        name=record.room_name, empty_timeout=60, max_participants=3
                    )
                ),
                10,
            )
            created = await asyncio.wait_for(
                client.agent_dispatch.create_dispatch(
                    api.CreateAgentDispatchRequest(
                        agent_name=self.settings.livekit_agent_name,
                        room=record.room_name,
                        metadata=ContextDispatch(
                            interview_id=interview_id, ticket=ticket
                        ).model_dump_json(by_alias=True),
                        deployment=deployment,
                        restart_policy=api.JobRestartPolicy.JRP_NEVER,
                    )
                ),
                10,
            )
            if not created.id:
                raise InterviewError("start_failed")
            record = replace(record, dispatch_id=created.id)
            self.settings.require("livekit_url")
            assert self.settings.livekit_url is not None
            response = DispatchResult(
                created.id,
                self.settings.livekit_url.get_secret_value(),
                mint_student_token(self.settings, DevelopmentDispatch(interviewId=interview_id)),
            )
            await asyncio.wait_for(client.aclose(), 10)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            failed = True
        if failed or cancelled:
            if client is not None:
                cleanup_failed, cleanup_cancelled = await _cleanup(
                    client, record.room_name, record.dispatch_id, room_attempted
                )
                failed = failed or cleanup_failed
                cancelled = cancelled or cleanup_cancelled
        if cancelled:
            raise asyncio.CancelledError("interview: start_cancelled")
        if failed or response is None:
            raise InterviewError("start_failed")
        return response

    async def verify(self, record: InterviewRecord, job_id: str) -> bool:
        client = self.factory(self.settings)
        valid = False
        try:
            # get_dispatch is public in the pinned API, outside #28's smaller protocol.
            lookup = cast(_DispatchLookup, client.agent_dispatch)
            value = await asyncio.wait_for(
                lookup.get_dispatch(record.dispatch_id, record.room_name), 10
            )
            if value is not None:
                valid = (
                    value.id == record.dispatch_id
                    and value.room == record.room_name
                    and value.agent_name == self.settings.livekit_agent_name
                    and any(
                        job.id == job_id
                        and job.dispatch_id == record.dispatch_id
                        # Hosted lookups can omit the job room inside a bound dispatch.
                        and (not job.HasField("room") or job.room.name == record.room_name)
                        and job.agent_name == self.settings.livekit_agent_name
                        and job.state.participant_identity == record.agent_identity
                        for job in value.state.jobs
                    )
                )
        except Exception:
            valid = False
        finally:
            try:
                await asyncio.wait_for(client.aclose(), 10)
            except Exception:
                valid = False
        return valid

    async def cleanup(self, record: InterviewRecord) -> None:
        failed = cancelled = False
        try:
            client = self.factory(self.settings)
            failed, cancelled = await _cleanup(client, record.room_name, record.dispatch_id, True)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            failed = True
        if cancelled:
            raise asyncio.CancelledError("interview: cleanup_cancelled")
        if failed:
            raise InterviewError("cleanup_failed")
