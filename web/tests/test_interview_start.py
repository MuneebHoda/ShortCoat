"""Real orchestration with injected auth/accounting/LiveKit contracts, no live services."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from matchwise_core.interview_contracts import (
    ContextEnvelope,
    ContextRequest,
    EndRequest,
    ProgressRequest,
)
from matchwise_web.interview.ports import (
    DispatchResult,
    InterviewError,
    InterviewRecord,
    Principal,
    ReviewedSetup,
)
from matchwise_web.main import create_app
from start_fakes import make_service, start_request
from test_web_development_audio import PRODUCTION_ENV

OWNER = Principal("synthetic-owner")
HEADERS = {"x-synthetic-user": OWNER.user_id}
SERVICE_HEADERS = {"Authorization": "Bearer synthetic-service-secret"}
ENV = {"MOCK_MODE": "true", "AGENT_SHARED_SECRET": "synthetic-service-secret"}


@pytest.mark.parametrize("history", [(), ("PROF-1", "TEAM-2")])
def test_start_and_context_are_separate_private_boundaries(
    tmp_path: Path, history: tuple[str, ...]
) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        allowance.previous = history
        result = await service.start(OWNER, start_request())
        public = result.model_dump_json(by_alias=True)
        ticket = dispatch.tickets[result.interview_id]
        assert ticket not in public and "selection" not in public and "context" not in public
        request = ContextRequest(
            schema_version=2,
            interview_id=result.interview_id,
            ticket=ticket,
            job_id="synthetic-job",
            instruction_version=service.instructions.instruction_version,
        )
        context = await service.consume(request)
        assert context.selection.random_item_ids == allowance.draws[result.interview_id]
        # The agent receives exactly the history the server drew with (#177).
        assert context.previous_item_ids == history
        assert context.context.applicant_summary == ""
        assert context.application_items == ()
        assert context.student_identity == result.student_identity
        assert context.agent_identity == result.agent_identity
        with pytest.raises(InterviewError, match="context_unavailable"):
            await service.consume(request)
        await service.aclose()

    asyncio.run(scenario())


def test_concurrent_starts_delegate_atomic_reservation_and_do_not_dispatch_twice(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        results = await asyncio.gather(
            service.start(OWNER, start_request()),
            service.start(OWNER, start_request()),
            return_exceptions=True,
        )
        assert sum(isinstance(value, InterviewError) for value in results) == 1
        assert len(dispatch.tickets) == 1
        assert sum(not value.terminal for value in allowance.records.values()) == 1
        await service.aclose()
        assert all(value.terminal for value in allowance.records.values())

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["reserve", "dispatch", "dispatched"])
def test_start_failure_clears_context_and_releases_reservation(
    tmp_path: Path, failure: str
) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        allowance.fail = failure
        dispatch.fail = failure == "dispatch"
        with pytest.raises(InterviewError) as caught:
            await service.start(OWNER, start_request())
        assert "SYNTHETIC_PRIVATE" not in str(caught.value)
        assert caught.value.__context__ is None
        assert all(record.terminal for record in allowance.records.values())
        if failure == "dispatched":
            assert dispatch.cleaned == list(dispatch.tickets)
        assert service._tickets.clear() == ()
        await service.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("invalid", ["job", "interview", "ticket", "version"])
def test_invalid_handoff_cannot_consume_valid_context(tmp_path: Path, invalid: str) -> None:
    async def scenario() -> None:
        service, _, dispatch, _, _ = make_service(tmp_path)
        result = await service.start(OWNER, start_request())
        request = ContextRequest(
            schema_version=2,
            interview_id=result.interview_id,
            ticket=dispatch.tickets[result.interview_id],
            job_id="synthetic-job",
            instruction_version=service.instructions.instruction_version,
        )
        changes: dict[str, dict[str, object]] = {
            "job": {"job_id": "forged-job"},
            "interview": {"interview_id": uuid4()},
            "ticket": {"ticket": "x" * 43},
            "version": {"instruction_version": "other+12345678"},
        }
        with pytest.raises(InterviewError):
            await service.consume(request.model_copy(update=changes[invalid]))
        assert (await service.consume(request)).interview_id == result.interview_id
        await service.aclose()

    asyncio.run(scenario())


def test_concurrent_consumption_has_exactly_one_winner(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, _, dispatch, _, _ = make_service(tmp_path)
        result = await service.start(OWNER, start_request())
        request = ContextRequest(
            schema_version=2,
            interview_id=result.interview_id,
            ticket=dispatch.tickets[result.interview_id],
            job_id="synthetic-job",
            instruction_version=service.instructions.instruction_version,
        )
        replies = await asyncio.gather(
            service.consume(request), service.consume(request), return_exceptions=True
        )
        assert sum(isinstance(value, InterviewError) for value in replies) == 1
        await service.aclose()

    asyncio.run(scenario())


def test_expiry_boundary_releases_capacity_without_replaying_context(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, clock = make_service(tmp_path)
        result = await service.start(OWNER, start_request())
        clock.now = 600
        request = ContextRequest(
            schema_version=2,
            interview_id=result.interview_id,
            ticket=dispatch.tickets[result.interview_id],
            job_id="synthetic-job",
            instruction_version=service.instructions.instruction_version,
        )
        with pytest.raises(InterviewError):
            await service.consume(request)
        assert result.interview_id in allowance.aborts
        assert result.interview_id in dispatch.cleaned
        await service.aclose()

    asyncio.run(scenario())


def test_lost_consumed_response_requires_new_start_and_trusted_error_end(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        result = await service.start(OWNER, start_request())
        request = ContextRequest(
            schema_version=2,
            interview_id=result.interview_id,
            ticket=dispatch.tickets[result.interview_id],
            job_id="synthetic-job",
            instruction_version=service.instructions.instruction_version,
        )
        await service.consume(request)  # Simulate the response disappearing after this await.
        await service.end(
            result.interview_id,
            EndRequest(
                schema_version=1,
                job_id="synthetic-job",
                reason="error",
                error_code="context_lost",
            ),
        )
        assert allowance.ends[result.interview_id] == "error"
        assert dispatch.cleaned == [result.interview_id]
        with pytest.raises(InterviewError):
            await service.consume(request)
        fresh = await service.start(OWNER, start_request())
        assert fresh.interview_id != result.interview_id
        assert dispatch.tickets[fresh.interview_id] != request.ticket
        await service.aclose()

    asyncio.run(scenario())


def test_progress_and_end_ordering_is_delegated_without_browser_refunds(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        result = await service.start(OWNER, start_request())
        await service.consume(
            ContextRequest(
                schema_version=2,
                interview_id=result.interview_id,
                ticket=dispatch.tickets[result.interview_id],
                job_id="synthetic-job",
                instruction_version=service.instructions.instruction_version,
            )
        )
        progress = ProgressRequest(
            schema_version=1,
            job_id="synthetic-job",
            event="progress",
            elapsed_sec=301.0,
            avatar_mode="none",
            instruction_version=service.instructions.instruction_version,
        )
        await service.progress(result.interview_id, progress)
        await service.progress(
            result.interview_id, progress.model_copy(update={"elapsed_sec": 60.0})
        )
        await service.client_end(OWNER, result.interview_id)
        assert allowance.ends == {} and allowance.progresses[result.interview_id] == 301
        end = EndRequest(schema_version=1, job_id="synthetic-job", reason="completed")
        await service.end(result.interview_id, end)
        await service.end(result.interview_id, end)
        await service.progress(
            result.interview_id, progress.model_copy(update={"elapsed_sec": 500.0})
        )
        assert allowance.progresses[result.interview_id] == 301
        assert len(allowance.ends) == 1
        with pytest.raises(InterviewError):
            await service.client_end(Principal("synthetic-other"), result.interview_id)
        await service.aclose()

    asyncio.run(scenario())


def test_setup_dependency_cannot_be_replaced_by_a_runtime_fallback(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, _, _, _ = make_service(tmp_path)
        with pytest.raises(InterviewError, match="setup_unavailable"):
            await service.start(OWNER, start_request().model_copy(update={"setup_id": uuid4()}))
        assert allowance.records == {}
        await service.aclose()

    asyncio.run(scenario())


def test_reviewed_live_context_is_transferred_without_original_uploads(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, _, dispatch, _, _ = make_service(tmp_path)

        class Reviewed:
            taken = False

            async def validate(
                self, request: object, setup_id: UUID, owner: Principal, start: object
            ) -> None:
                assert owner.user_id == OWNER.user_id and not self.taken

            @asynccontextmanager
            async def claim(
                self, request: object, setup_id: UUID, owner: Principal, start: object
            ) -> AsyncIterator[ReviewedSetup]:
                assert owner.user_id == OWNER.user_id and not self.taken
                self.taken = True
                from matchwise_core.interview_contracts import LiveContext

                yield ReviewedSetup(
                    LiveContext(
                        applicant_type="us_md",
                        program_type="university",
                        styles=("traditional",),
                        applicant_summary="SYNTHETIC_RETAINED_FACT",
                    )
                )

        reviewed = Reviewed()
        service.setup = reviewed
        result = await service.start(
            OWNER, start_request().model_copy(update={"setup_id": uuid4()})
        )
        context = await service.consume(
            ContextRequest(
                schema_version=2,
                interview_id=result.interview_id,
                ticket=dispatch.tickets[result.interview_id],
                job_id="synthetic-job",
                instruction_version=service.instructions.instruction_version,
            )
        )
        assert context.context.applicant_summary == "SYNTHETIC_RETAINED_FACT"
        assert "SYNTHETIC_REMOVED_FACT" not in context.model_dump_json()
        assert reviewed.taken
        await service.aclose()

    asyncio.run(scenario())


def test_routes_reject_auth_failures_and_never_echo_invalid_payloads(tmp_path: Path) -> None:
    service, _, _, _, _ = make_service(tmp_path)
    app = create_app(
        environ=ENV,
        instruction_root=tmp_path / "pack",
        interview_service_factory=lambda settings, instructions: service,
    )
    with TestClient(app) as client:
        data = start_request().model_dump(mode="json", by_alias=True)
        assert client.post("/api/interview/start", json=data).status_code == 401
        bad = client.post(
            "/api/interview/start", json={**data, "private": "PRIVATE_CANARY"}, headers=HEADERS
        )
        assert bad.status_code == 400 and "PRIVATE_CANARY" not in bad.text
        result = client.post("/api/interview/start", json=data, headers=HEADERS)
        assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
        interview_id = result.json()["interviewId"]
        for route in (
            "/internal/interview-context",
            f"/internal/interviews/{interview_id}/progress",
            f"/internal/interviews/{interview_id}/end",
            f"/internal/interviews/{interview_id}/usage",
            "/internal/events",
        ):
            for headers in ({}, HEADERS, {"Authorization": "Bearer wrong"}):
                response = client.post(route, json={}, headers=headers)
                assert response.status_code == 401
        denied = client.post(
            f"/api/interview/{interview_id}/client-end",
            json={"schemaVersion": 1, "reason": "agent_lost"},
            headers={"x-synthetic-user": "synthetic-other"},
        )
        assert denied.status_code == 401


@pytest.mark.parametrize("environment, expected", [(ENV, 503), (PRODUCTION_ENV, 401)])
def test_default_app_never_enables_missing_production_dependencies(
    tmp_path: Path, environment: dict[str, str], expected: int
) -> None:
    make_service(tmp_path)
    app = create_app(environ=environment, instruction_root=tmp_path / "pack")
    with TestClient(app) as client:
        response = client.post(
            "/api/interview/start",
            json=start_request().model_dump(mode="json", by_alias=True),
            headers=HEADERS,
        )
        # Configured production dependencies still require a real authenticated cookie.
        assert response.status_code == expected


def test_cancel_after_dispatch_releases_known_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        entered = asyncio.Event()

        async def interrupted(interview_id: UUID, dispatch_id: str) -> None:
            entered.set()
            await asyncio.Future[None]()

        monkeypatch.setattr(allowance, "dispatched", interrupted)
        task = asyncio.create_task(service.start(OWNER, start_request()))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert list(dispatch.tickets) == dispatch.cleaned
        assert all(record.terminal for record in allowance.records.values())
        assert service._tickets.clear() == ()
        await service.aclose()

    asyncio.run(scenario())


def test_http_internal_handoff_and_lifecycle_use_shared_validated_payloads(tmp_path: Path) -> None:
    from matchwise_core.interview_contracts import EventRequest, TokenUsage, UsageRequest

    service, allowance, dispatch, metadata, _ = make_service(tmp_path)
    app = create_app(
        environ=ENV,
        instruction_root=tmp_path / "pack",
        interview_service_factory=lambda settings, instructions: service,
    )
    with TestClient(app) as client:
        public = client.post(
            "/api/interview/start",
            headers=HEADERS,
            json=start_request().model_dump(mode="json", by_alias=True),
        ).json()
        interview_id = UUID(public["interviewId"])
        context = ContextRequest(
            schema_version=2,
            interview_id=interview_id,
            ticket=dispatch.tickets[interview_id],
            job_id="synthetic-job",
            instruction_version=service.instructions.instruction_version,
        )
        private = client.post(
            "/internal/interview-context",
            headers=SERVICE_HEADERS,
            json=context.model_dump(mode="json", by_alias=True),
        )
        assert private.status_code == 200 and private.headers["cache-control"] == "no-store"
        assert "selection" in private.json() and "ticket" not in private.json()
        progress = ProgressRequest(
            schema_version=1,
            job_id="synthetic-job",
            event="started",
            elapsed_sec=0.0,
            avatar_mode="none",
            instruction_version=service.instructions.instruction_version,
        )
        for payload, status in (
            (progress, 200),
            (progress.model_copy(update={"job_id": "forged-job"}), 401),
        ):
            assert (
                client.post(
                    f"/internal/interviews/{interview_id}/progress",
                    headers=SERVICE_HEADERS,
                    json=payload.model_dump(mode="json", by_alias=True),
                ).status_code
                == status
            )
        usage = UsageRequest(
            schema_version=1,
            job_id="synthetic-job",
            live_tokens=TokenUsage(input_tokens=1),
            setup_tokens=TokenUsage(),
            report_tokens=TokenUsage(),
            stt_seconds=1.0,
            tts_seconds=2.0,
            agent_minutes=1.0,
            report_delivered=False,
        )
        assert (
            client.post(
                f"/internal/interviews/{interview_id}/usage",
                headers=SERVICE_HEADERS,
                json=usage.model_dump(mode="json", by_alias=True),
            ).status_code
            == 200
        )
        event = EventRequest(
            schema_version=1,
            interview_id=interview_id,
            job_id="synthetic-job",
            code="report_unavailable",
            count=1,
        )
        assert (
            client.post(
                "/internal/events",
                headers=SERVICE_HEADERS,
                json=event.model_dump(mode="json", by_alias=True),
            ).status_code
            == 200
        )
        end = EndRequest(schema_version=1, job_id="synthetic-job", reason="user_ended")
        assert (
            client.post(
                f"/internal/interviews/{interview_id}/end",
                headers=SERVICE_HEADERS,
                json=end.model_dump(mode="json", by_alias=True),
            ).status_code
            == 200
        )
        assert allowance.ends[interview_id] == "user_ended"
        assert metadata.usages == [usage] and metadata.events == [event]


def test_http_duplicate_keys_and_large_bodies_are_rejected_without_echo(tmp_path: Path) -> None:
    service, allowance, _, _, _ = make_service(tmp_path)
    app = create_app(
        environ=ENV,
        instruction_root=tmp_path / "pack",
        interview_service_factory=lambda settings, instructions: service,
    )
    with TestClient(app) as client:
        body = start_request().model_dump_json(by_alias=True)
        for value in (body[:-1] + ',"schemaVersion":1}', '{"private":"' + "x" * 17000 + '"}'):
            result = client.post(
                "/api/interview/start",
                content=value,
                headers={**HEADERS, "Content-Type": "application/json"},
            )
            assert result.status_code == 400 and "private" not in result.text
        assert allowance.records == {}


def test_direct_service_dependency_errors_are_content_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        service, allowance, _, _, _ = make_service(tmp_path)

        async def failed(interview_id: UUID) -> None:
            raise RuntimeError("SYNTHETIC_PRIVATE_DEPENDENCY_ERROR")

        monkeypatch.setattr(allowance, "get", failed)
        with pytest.raises(InterviewError, match="dependency_failed") as caught:
            await service.owned(OWNER, uuid4())
        assert caught.value.__context__ is None
        assert "SYNTHETIC_PRIVATE" not in str(caught.value)
        assert "SYNTHETIC_PRIVATE" not in str(InterviewError("SYNTHETIC_PRIVATE_ERROR_CODE"))
        await service.aclose()

    asyncio.run(scenario())


def test_early_agent_handoff_waits_until_dispatch_binding_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        service, _, dispatch, _, _ = make_service(tmp_path)
        original = dispatch.create
        consumption: asyncio.Task[ContextEnvelope] | None = None

        async def fast_agent(interview_id: UUID, ticket: str) -> DispatchResult:
            nonlocal consumption
            created = await original(interview_id, ticket)
            consumption = asyncio.create_task(
                service.consume(
                    ContextRequest(
                        schema_version=2,
                        interview_id=interview_id,
                        ticket=ticket,
                        job_id="synthetic-job",
                        instruction_version=service.instructions.instruction_version,
                    )
                )
            )
            await asyncio.sleep(0)
            assert not consumption.done()
            return created

        monkeypatch.setattr(dispatch, "create", fast_agent)
        started = await service.start(OWNER, start_request())
        assert consumption is not None
        context = await consumption
        assert isinstance(context, ContextEnvelope) and context.interview_id == started.interview_id
        await service.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("repeat_cancel", [False, True])
def test_abort_cancellation_cannot_skip_allowance_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repeat_cancel: bool
) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        allowance.fail = "dispatched"
        entered, release = asyncio.Event(), asyncio.Event()

        async def interrupted_cleanup(record: object) -> None:
            entered.set()
            if repeat_cancel:
                await release.wait()
            else:
                raise asyncio.CancelledError("SYNTHETIC_PRIVATE_CANCELLATION")

        monkeypatch.setattr(dispatch, "cleanup", interrupted_cleanup)
        task = asyncio.create_task(service.start(OWNER, start_request()))
        await entered.wait()
        if repeat_cancel:
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            release.set()
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert "SYNTHETIC_PRIVATE" not in str(caught.value)
        assert all(record.terminal for record in allowance.records.values())
        assert service._tickets.clear() == ()
        await service.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("cleanup_kind", ["shutdown", "expiry"])
def test_multiple_ticket_cleanup_finishes_after_one_provider_cancellation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cleanup_kind: str
) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, clock = make_service(tmp_path)
        first = await service.start(OWNER, start_request())
        second = await service.start(Principal("synthetic-other"), start_request())
        cleaned: list[UUID] = []

        async def cleanup(record: InterviewRecord) -> None:
            cleaned.append(record.interview_id)
            if record.interview_id == first.interview_id:
                raise asyncio.CancelledError("SYNTHETIC_PRIVATE_CANCELLATION")

        monkeypatch.setattr(dispatch, "cleanup", cleanup)
        if cleanup_kind == "expiry":
            clock.now = 600
        with pytest.raises(asyncio.CancelledError) as caught:
            await (service.expire() if cleanup_kind == "expiry" else service.aclose())
        assert "SYNTHETIC_PRIVATE" not in str(caught.value)
        assert cleaned == [first.interview_id, second.interview_id]
        assert all(record.terminal for record in allowance.records.values())
        assert service._tickets.clear() == ()
        await service.aclose()

    asyncio.run(scenario())
