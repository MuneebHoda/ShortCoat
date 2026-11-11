"""One composed journey: real HTTP/agent boundaries, synthetic external dependencies.

Auth, allowance persistence, LiveKit network, model and speech hardware are
explicit fakes. Report projection, ACK/retry and cleanup are real. This is not
live-vendor or database proof; the evaluator outcome is explicitly synthetic.
"""

import asyncio
import builtins
import io
import json
from pathlib import Path
from typing import IO, Any
from uuid import UUID, uuid4

import httpx2
import pytest
from interview_fakes import ConstantRandom, FakeModel, FakeSpeech
from live_fixtures import EVALUATOR, INTERNAL
from matchwise_agent.controls import ControlError, InterviewRuntime
from matchwise_agent.lifecycle import PostInterviewLease
from matchwise_agent.report_delivery import ReportDelivery, build_envelope
from matchwise_agent.room_controls import coordinator_from_context
from matchwise_agent.web_client import AgentWebClient, BoundLifecycleClient
from matchwise_core.interview_contracts import ContextRequest, StartResponse, TypedInput
from matchwise_core.report.validation import ReportOutcome
from matchwise_web.main import create_app
from pydantic import SecretStr
from start_fakes import make_service, start_request
from state_fixtures import FakeClock
from test_controls import Transport, request


class ReportConsumer:
    def __init__(self, interview_id: UUID, behavior: str) -> None:
        self.entered = asyncio.Event()
        self.complete = asyncio.Event()
        self.lease: PostInterviewLease | None = None
        self.finished = asyncio.Event()
        self.behavior = behavior
        self.sent = 0
        self.delivery = ReportDelivery(
            self,
            interview_id=interview_id,
            ack_wait_seconds=0.001,
            max_sends=2,
        )
        self.interview_id = interview_id
        self.outcome: str | None = None

    def student_present(self) -> bool:
        return True

    async def send_report(self, text: str, attributes: dict[str, str]) -> None:
        self.sent += 1
        assert "synthetic private answer" in text
        assert EVALUATOR not in text and INTERNAL not in text
        if self.behavior == "failure":
            raise RuntimeError(text)  # Deliberately private transport exception.
        if self.behavior == "cancel":
            raise asyncio.CancelledError
        if self.sent == 1:
            return  # Lost ACK forces the real bounded resend path.
        self.delivery.acknowledge(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "interviewId": str(self.interview_id),
                    "deliveryId": attributes["mw.deliveryId"],
                }
            ),
            f"student-{self.interview_id}",
        )

    async def consume(self, lease: PostInterviewLease) -> None:
        self.lease = lease
        lease.begin_delivery()
        self.entered.set()
        await self.complete.wait()
        assert lease.snapshot is not None
        envelope = build_envelope(
            self.interview_id,
            ReportOutcome("insufficient_evidence", None),
            history=lease.snapshot.history,
        )
        try:
            self.outcome = await self.delivery.deliver(envelope, lease)
        finally:
            self.finished.set()


@pytest.mark.parametrize("report_behavior", ["ack", "failure", "cancel"])
def test_authorized_http_start_through_typed_controls_recovery_and_disposal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    report_behavior: str,
) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, metadata, _ = make_service(tmp_path)
        app = create_app(
            environ={"MOCK_MODE": "true", "AGENT_SHARED_SECRET": "synthetic-service-secret"},
            instruction_root=tmp_path / "pack",
            interview_service_factory=lambda _settings, _instructions: service,
        )
        async with app.router.lifespan_context(app):
            # Instruction fixtures have already been written/read. The active journey
            # must not write its private content to any file.
            original_open = builtins.open

            def no_content_write(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> IO[Any]:
                assert not any(flag in mode for flag in "wax+"), "Unexpected runtime file write"
                return original_open(file, mode, *args, **kwargs)

            monkeypatch.setattr(builtins, "open", no_content_write)
            monkeypatch.setattr(io, "open", no_content_write)
            http = httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://synthetic.invalid"
            )
            body = start_request().model_dump(mode="json", by_alias=True)
            denied = await http.post("/api/interview/start", json=body)
            assert denied.status_code == 401
            response = await http.post(
                "/api/interview/start",
                json=body,
                headers={"x-synthetic-user": "synthetic-owner"},
            )
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            public = StartResponse.from_json(response.content)
            assert "ticket" not in response.text and "selection" not in response.text
            repeated = await http.post(
                "/api/interview/start",
                json=body,
                headers={"x-synthetic-user": "synthetic-owner"},
            )
            assert repeated.status_code == 409 and len(dispatch.tickets) == 1
            client = AgentWebClient(
                "http://synthetic.invalid",
                SecretStr("synthetic-service-secret"),
                transport=httpx2.ASGITransport(app=app),
            )
            consume = ContextRequest(
                schema_version=2,
                interview_id=public.interview_id,
                ticket=dispatch.tickets[public.interview_id],
                job_id="synthetic-job",
                instruction_version=service.instructions.instruction_version,
            )
            cookie_only = await http.post(
                "/internal/interview-context",
                content=consume.model_dump_json(by_alias=True),
                headers={"Cookie": "session=synthetic", "Content-Type": "application/json"},
            )
            assert cookie_only.status_code == 401
            context = await client.consume(consume)
            assert context.selection.random_item_ids == allowance.draws[public.interview_id]
            duplicate = await http.post(
                "/internal/interview-context",
                content=consume.model_dump_json(by_alias=True),
                headers={
                    "Authorization": "Bearer synthetic-service-secret",
                    "Content-Type": "application/json",
                },
            )
            assert duplicate.status_code == 409

            clock, model, speech = FakeClock(), FakeModel(), FakeSpeech()
            coordinator = coordinator_from_context(
                context,
                service.instructions,
                clock=clock,
                rng=ConstantRandom(),
                model=model,
                speech=speech,
            )
            transport, consumer = Transport(), ReportConsumer(public.interview_id, report_behavior)
            runtime = InterviewRuntime(
                coordinator,
                interview_id=public.interview_id,
                transport=transport,
                lifecycle=BoundLifecycleClient(client, context),
                clock=clock,
                report_consumer=consumer,
            )
            await coordinator.prepare()
            assert (await runtime.respond()).delivered
            await asyncio.sleep(0)
            assert coordinator.state.current_item_id == "COMM-1"
            with pytest.raises(ControlError, match="unauthorized"):
                await runtime.control("mw.pause", request(runtime), "forged-student")
            clock.advance(10)
            paused_body = request(runtime)
            paused = await runtime.control("mw.pause", paused_body, public.student_identity)
            assert paused.accepted and paused.status.paused
            assert (
                await runtime.control("mw.pause", paused_body, public.student_identity)
            ).code == "duplicate"
            frozen_elapsed = coordinator.state.active_elapsed_seconds
            clock.advance(60)
            await runtime.poll_once()
            await asyncio.sleep(0)
            assert coordinator.state.active_elapsed_seconds == frozen_elapsed
            assert allowance.progresses[public.interview_id] == frozen_elapsed
            resumed = await runtime.control("mw.resume", request(runtime), public.student_identity)
            assert resumed.accepted and not resumed.status.paused

            typed = TypedInput(
                schema_version=1,
                interview_id=public.interview_id,
                request_id=uuid4(),
                expected_revision=runtime.snapshot().revision,
                typed=True,
                text="A synthetic private answer with <script>untrusted text</script>.",
            )
            assert (await runtime.typed(typed, public.student_identity)).accepted
            assert (await runtime.typed(typed, public.student_identity)).code == "duplicate"
            for _ in range(30):
                await asyncio.sleep(0)
                if coordinator.state.current_item_id == context.selection.random_item_ids[0]:
                    break
            assert coordinator.state.current_item_id == context.selection.random_item_ids[0]
            user_turns = [turn for turn in coordinator.history if turn.role == "user"]
            assert len(user_turns) == 1 and user_turns[0].typed
            assert speech.calls[-1].asset_key is not None
            bank = service.instructions.specialties["internal-medicine"].questions.questions
            selected_question = next(
                question for question in bank if question.id == context.selection.random_item_ids[0]
            )
            assert speech.calls[-1].text == selected_question.stem

            assert (
                await runtime.control("mw.mute", request(runtime), public.student_identity)
            ).status.muted
            assert not (
                await runtime.control("mw.unmute", request(runtime), public.student_identity)
            ).status.muted
            await runtime.participant_disconnected(public.student_identity)
            disconnected_elapsed = coordinator.state.active_elapsed_seconds
            clock.advance(119)
            await runtime.poll_once()
            await runtime.participant_connected(public.student_identity)
            assert runtime.snapshot().connected
            assert coordinator.state.active_elapsed_seconds == disconnected_elapsed

            ended = await runtime.control(
                "mw.end", request(runtime, confirmed=True), public.student_identity
            )
            assert ended.accepted and ended.status.reason == "user_ended"
            await consumer.entered.wait()
            assert consumer.lease is not None and consumer.lease.snapshot is not None
            assert any(turn.typed for turn in consumer.lease.snapshot.history)
            assert coordinator.history == () and speech.closed and model.closed
            await runtime.poll_once()
            assert allowance.ends[public.interview_id] == "user_ended"
            assert not runtime.closed and transport.dispose_calls == 0
            await runtime.participant_connected(public.student_identity)
            assert runtime.snapshot().activity == "ended"
            consumer.complete.set()
            await asyncio.wait_for(consumer.finished.wait(), timeout=2)
            await asyncio.sleep(0)
            await runtime.poll_once()
            assert runtime.closed and transport.dispose_calls == 1
            assert consumer.lease.snapshot is None
            assert not consumer.delivery.active
            assert consumer.sent == (1 if report_behavior == "cancel" else 2)
            assert (
                consumer.outcome
                == {"ack": "delivered", "failure": "undelivered", "cancel": None}[report_behavior]
            )
            assert all(record.terminal for record in allowance.records.values())
            assert metadata.usages == []  # #40 persistence is not invented here.
            visible = " ".join(turn.text for turn in transport.captions)
            assert "<<" not in visible and EVALUATOR not in visible and INTERNAL not in visible
            assert typed.text not in caplog.text
            assert "synthetic-service-secret" not in caplog.text
            assert consume.ticket not in caplog.text
            await runtime.aclose()
            await http.aclose()

    asyncio.run(scenario())
