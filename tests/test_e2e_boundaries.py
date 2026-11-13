"""Issue #47: one student journey across the web API, agent runtime and PostgreSQL.

Real: pilot-code sign-in and sessions, PostgreSQL allowance accounting, the #31
start/context/lifecycle service and routes, the agent's web client, coordinator and
InterviewRuntime. Synthetic: LiveKit dispatch and room transport, model and speech
providers, clocks and the metadata sink. The existing browser-free suites prove each
boundary separately; these tests prove they compose. They need the disposable
PostgreSQL fixture and error, never skip, when it is unavailable.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx2
import pytest
from fastapi import FastAPI
from interview_fakes import ConstantRandom, FakeModel, FakeSpeech
from live_fixtures import EVALUATOR, INTERNAL, PRIVATE, make_instructions
from matchwise_agent.controls import InterviewRuntime
from matchwise_agent.room_controls import coordinator_from_context
from matchwise_agent.web_client import AgentWebClient, BoundLifecycleClient
from matchwise_core.interview_contracts import ContextEnvelope, ContextRequest, StartResponse
from matchwise_web.allowance.service import AllowanceService
from matchwise_web.allowance.store import AllowanceStore
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.db.schema import interviews
from matchwise_web.interview.ports import DispatchResult, InterviewRecord
from matchwise_web.interview.service import InterviewService
from matchwise_web.main import create_app
from privacy_fakes import accepted_privacy
from pydantic import SecretStr
from sqlalchemy import Engine, RowMapping, select
from start_fakes import FakeClock, FakeDispatch, FakeMetadata, start_request
from state_fixtures import FakeClock as AgentClock
from test_controls import Transport, request

pytest_plugins = ["postgres_fixtures"]

_ORIGIN = "https://shortcoat.test"
_STUDENT_A = "e2e-student-a@example.invalid"
_STUDENT_B = "e2e-student-b@example.invalid"
_SERVICE_SECRET = "synthetic-e2e-service-secret"
_ENV = {
    "MOCK_MODE": "true",
    "SESSION_SECRET": "synthetic-e2e-session-signing-key",
    "EMAIL_HASH_SECRET": "synthetic-e2e-email-hashing-key",
    "PILOT_CODE_SECRET": "synthetic-e2e-pilot-code-secret",
    "PILOT_ALLOWED_EMAILS": f"{_STUDENT_A},{_STUDENT_B}",
    "AGENT_SHARED_SECRET": _SERVICE_SECRET,
}
_BROWSER = {"Origin": _ORIGIN}


@dataclass
class WallClock:
    value: datetime = datetime(2026, 11, 11, 12, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.value


class Dispatch(FakeDispatch):
    """Records tickets instead of creating LiveKit rooms; jobs are synthetic."""

    async def create(self, interview_id: UUID, ticket: str) -> DispatchResult:
        await super().create(interview_id, ticket)
        return DispatchResult(
            f"dispatch-{interview_id}", "wss://synthetic.invalid", "synthetic-token"
        )

    async def verify(self, record: InterviewRecord, job_id: str) -> bool:
        return record.interview_id in self.tickets and job_id == f"job-{record.interview_id}"


@dataclass
class Live:
    runtime: InterviewRuntime
    clock: AgentClock
    model: FakeModel
    speech: FakeSpeech
    transport: Transport
    lifecycle: BoundLifecycleClient


@dataclass
class Journey:
    app: FastAPI
    engine: Engine
    service: InterviewService
    dispatch: Dispatch
    agent: AgentWebClient
    clients: list[httpx2.AsyncClient] = field(default_factory=list)
    runtimes: list[InterviewRuntime] = field(default_factory=list)

    async def sign_in(self, email: str) -> httpx2.AsyncClient:
        client = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self.app), base_url=_ORIGIN)
        self.clients.append(client)
        code = derive_code(email, SecretStr(_ENV["PILOT_CODE_SECRET"]), 1)
        response = await client.post(
            "/api/auth/code", headers=_BROWSER, json={"email": email, "code": code}
        )
        assert response.status_code == 200
        return client

    async def start(self, client: httpx2.AsyncClient) -> StartResponse:
        response = await client.post(
            "/api/interview/start",
            headers=_BROWSER,
            json=start_request().model_dump(mode="json", by_alias=True),
        )
        assert response.status_code == 200, response.text
        assert "ticket" not in response.text and PRIVATE not in response.text
        return StartResponse.from_json(response.content)

    async def live(self, started: StartResponse) -> Live:
        context: ContextEnvelope = await self.agent.consume(
            ContextRequest(
                schema_version=2,
                interview_id=started.interview_id,
                ticket=self.dispatch.tickets[started.interview_id],
                job_id=f"job-{started.interview_id}",
                instruction_version=self.service.instructions.instruction_version,
            )
        )
        clock, model, speech = AgentClock(), FakeModel(), FakeSpeech()
        coordinator = coordinator_from_context(
            context,
            self.service.instructions,
            clock=clock,
            rng=ConstantRandom(),
            model=model,
            speech=speech,
        )
        transport = Transport()
        # The journey owns this client: terminal retries must still reach HTTP
        # after the runtime disposes its own resources.
        lifecycle = BoundLifecycleClient(self.agent, context, close_client=False)
        runtime = InterviewRuntime(
            coordinator,
            interview_id=started.interview_id,
            transport=transport,
            lifecycle=lifecycle,
            clock=clock,
        )
        self.runtimes.append(runtime)
        await coordinator.prepare()
        assert (await runtime.respond()).delivered
        return Live(runtime, clock, model, speech, transport, lifecycle)

    def row(self, interview_id: UUID) -> RowMapping:
        with self.engine.connect() as connection:
            return (
                connection.execute(select(interviews).where(interviews.c.id == interview_id))
                .mappings()
                .one()
            )

    def rows(self) -> list[RowMapping]:
        with self.engine.connect() as connection:
            return list(connection.execute(select(interviews)).mappings())

    async def until(self, condition: Callable[[], bool]) -> None:
        # Lifecycle posts run as runtime tasks through the ASGI app and database.
        for _ in range(500):
            if condition():
                return
            await asyncio.sleep(0.01)
        raise AssertionError("Synthetic journey condition was not reached.")

    async def counted_active_time(self, live: Live, started: StartResponse) -> None:
        """Advance more than five active minutes, reported only as agent progress."""
        for _ in range(6):
            live.clock.advance(61)
            await live.runtime.poll_once()
        await self.until(lambda: bool(self.row(started.interview_id)["counted"]))


@asynccontextmanager
async def journey(engine: Engine, tmp_path: Path) -> AsyncIterator[Journey]:
    wall, dispatch = WallClock(), Dispatch()
    settings = WebSettings.from_environment(_ENV)
    auth = AuthService(AuthPolicy(lambda: settings), AuthStore(engine, wall), clock=wall)
    allowance = AllowanceService(AllowanceStore(engine, wall))
    service = InterviewService(
        instructions=make_instructions(tmp_path),
        identity=auth,
        allowance=allowance,
        dispatch=dispatch,
        metadata=FakeMetadata(),
        clock=FakeClock(),
        wall_clock=wall,
    )
    app = create_app(
        privacy_store_factory=accepted_privacy,
        environ=_ENV,
        instruction_root=tmp_path / "pack",
        auth_service_factory=lambda _settings: auth,
        allowance_service_factory=lambda _settings: allowance,
        interview_service_factory=lambda _settings, _instructions: service,
    )
    async with app.router.lifespan_context(app):
        agent = AgentWebClient(
            "http://synthetic.invalid",
            SecretStr(_SERVICE_SECRET),
            transport=httpx2.ASGITransport(app=app),
        )
        state = Journey(app, engine, service, dispatch, agent)
        try:
            yield state
        finally:
            for runtime in state.runtimes:
                await runtime.aclose()
            await agent.aclose()
            for client in state.clients:
                await client.aclose()


def test_agent_ending_is_counted_once_across_browser_agent_and_retried_signals(
    postgres_engine: Engine, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        async with journey(postgres_engine, tmp_path) as j:
            student = await j.sign_in(_STUDENT_A)
            started = await j.start(student)
            assert j.row(started.interview_id)["status"] == "pending"
            live = await j.live(started)
            await j.counted_active_time(live, started)
            counted = j.row(started.interview_id)
            assert counted["funded_by"] == "free"

            identity = started.student_identity
            ended = await live.runtime.control(
                "mw.end", request(live.runtime, confirmed=True), identity
            )
            assert ended.accepted and ended.status.reason == "user_ended"
            # A second end with a new request ID finds the interview already ended.
            again = await live.runtime.control(
                "mw.end", request(live.runtime, confirmed=True), identity
            )
            assert again.code == "ended"
            # The browser's own observation can neither end nor refund (#10).
            observed = await student.post(
                f"/api/interview/{started.interview_id}/client-end",
                headers=_BROWSER,
                json={"schemaVersion": 1, "reason": "agent_lost"},
            )
            assert observed.status_code == 200
            await live.runtime.poll_once()
            await j.until(lambda: j.row(started.interview_id)["status"] == "ended_early")
            await live.runtime.poll_once()
            await live.runtime.aclose()
            # A late, conflicting terminal retry cannot replace the first outcome.
            # The harness-owned HTTP client remains usable after runtime cleanup.
            await live.lifecycle.end("error", "technical_failure")
            final = j.row(started.interview_id)
            assert final["status"] == "ended_early" and final["end_reason"] == "user_ended"
            assert final["counted"] and final["counted_at"] == counted["counted_at"]
            assert final["funded_by"] == "free"

            allowance = (await student.get("/api/allowance")).json()
            assert not allowance["canStart"] and allowance["reason"] == "allowance_unavailable"
            refused = await student.post(
                "/api/interview/start",
                headers=_BROWSER,
                json=start_request().model_dump(mode="json", by_alias=True),
            )
            assert refused.status_code == 409
            assert len(j.rows()) == 1 and len(j.dispatch.tickets) == 1

            assert PRIVATE not in str([dict(row) for row in j.rows()])
            visible = " ".join(turn.text for turn in live.transport.captions)
            assert "<<" not in visible and EVALUATOR not in visible and INTERNAL not in visible
            for secret in (_SERVICE_SECRET, PRIVATE, *j.dispatch.tickets.values()):
                assert secret not in caplog.text

    asyncio.run(scenario())


def test_provider_failure_ends_as_a_technical_error_and_refunds_the_counted_interview(
    postgres_engine: Engine, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        async with journey(postgres_engine, tmp_path) as j:
            student = await j.sign_in(_STUDENT_A)
            started = await j.start(student)
            live = await j.live(started)
            await j.counted_active_time(live, started)
            # Every model attempt for the next turn fails (three-attempt budget).
            live.model.responses.extend(
                RuntimeError("SYNTHETIC_PRIVATE_PROVIDER_DETAIL") for _ in range(3)
            )
            requests_before = len(live.model.requests)
            outcome = await live.runtime.respond()
            assert outcome.code == "provider_failed"
            assert len(live.model.requests) - requests_before == 3
            assert live.runtime.coordinator.state.end_reason == "error"
            assert [error.code for error in live.transport.errors] == ["provider_error"]
            assert live.transport.errors[0].message == (
                "The interview service encountered a problem."
            )
            await live.runtime.poll_once()
            await j.until(lambda: j.row(started.interview_id)["status"] == "failed")
            refunded = j.row(started.interview_id)
            assert refunded["end_reason"] == "error" and not refunded["counted"]
            assert refunded["counted_at"] is None and refunded["funded_by"] == "none"
            # A refunded technical failure leaves the free interview available.
            assert (await student.get("/api/allowance")).json()["canStart"]
            retry = await j.start(student)
            assert retry.interview_id != started.interview_id

            await live.runtime.aclose()
            for secret in ("SYNTHETIC_PRIVATE_PROVIDER_DETAIL", PRIVATE, _SERVICE_SECRET):
                assert secret not in caplog.text
                assert secret not in str([dict(row) for row in j.rows()])
                assert secret not in str(live.transport.errors)

    asyncio.run(scenario())


@pytest.mark.parametrize("specialty", ["general-surgery", "pediatrics", "unknown"])
def test_unavailable_specialty_and_another_students_requests_are_rejected_before_reservation(
    postgres_engine: Engine, tmp_path: Path, specialty: str
) -> None:
    async def scenario() -> None:
        async with journey(postgres_engine, tmp_path) as j:
            first = await j.sign_in(_STUDENT_A)
            body = start_request().model_dump(mode="json", by_alias=True) | {"specialty": specialty}
            rejected = await first.post("/api/interview/start", headers=_BROWSER, json=body)
            assert rejected.status_code == 400
            assert rejected.json()["code"] == "invalid_message"
            assert j.rows() == [] and j.dispatch.tickets == {}
            assert (await first.get("/api/allowance")).json()["canStart"]

            started = await j.start(first)
            second = await j.sign_in(_STUDENT_B)
            # Another student cannot observe, end or inherit the first interview.
            foreign = await second.post(
                f"/api/interview/{started.interview_id}/client-end",
                headers=_BROWSER,
                json={"schemaVersion": 1, "reason": "agent_lost"},
            )
            assert foreign.status_code == 401
            assert (await second.get("/api/allowance")).json()["canStart"]
            own = await j.start(second)
            rows = {row["id"]: row for row in j.rows()}
            assert set(rows) == {started.interview_id, own.interview_id}
            assert rows[started.interview_id]["user_id"] != rows[own.interview_id]["user_id"]
            assert rows[started.interview_id]["status"] == "pending"

    asyncio.run(scenario())
