"""Real state/coordinator controls with synthetic provider and transport boundaries."""

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import pytest
from interview_fakes import ConstantRandom, FakeModel, FakeSpeech
from live_fixtures import make_instructions, make_plan
from livekit.agents import llm
from matchwise_agent.controls import ControlError, InterviewRuntime
from matchwise_agent.interview import InterviewCoordinator
from matchwise_agent.lifecycle import PostInterviewLease
from matchwise_agent.prompts import ConversationTurn, StudentContext
from matchwise_agent.state import EndReason
from matchwise_agent.structured_agent import StructuredInterviewAgent
from matchwise_core.interview_contracts import (
    ControlRequest,
    EvaluatorInputs,
    InterviewError,
    InterviewStatus,
    TypedInput,
)
from state_fixtures import FakeClock


class Transport:
    def __init__(self) -> None:
        self.statuses: list[InterviewStatus] = []
        self.errors: list[InterviewError] = []
        self.captions: list[ConversationTurn] = []
        self.input = True
        self.dispose_calls = 0
        self.closed = False

    async def status(self, value: InterviewStatus) -> None:
        self.statuses.append(value)

    async def error(self, value: InterviewError) -> None:
        self.errors.append(value)

    async def caption(self, value: ConversationTurn) -> None:
        self.captions.append(value)

    def input_enabled(self, value: bool) -> None:
        self.input = value

    def disposed(self) -> None:
        self.dispose_calls += 1

    async def aclose(self) -> None:
        self.closed = True


class Lifecycle:
    def __init__(self) -> None:
        self.progresses: list[tuple[str, float]] = []
        self.ends: list[tuple[str, str | None]] = []
        self.closed = False

    async def progress(self, event: Literal["started", "progress"], elapsed_seconds: float) -> None:
        self.progresses.append((event, elapsed_seconds))

    async def end(self, reason: EndReason, error_code: str | None) -> None:
        self.ends.append((reason, error_code))

    async def aclose(self) -> None:
        self.closed = True


class Consumer:
    def __init__(self) -> None:
        self.lease: PostInterviewLease | None = None
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled = False

    async def consume(self, lease: PostInterviewLease) -> None:
        self.lease = lease
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


@dataclass
class Harness:
    runtime: InterviewRuntime
    clock: FakeClock
    model: FakeModel
    speech: FakeSpeech
    transport: Transport
    lifecycle: Lifecycle


def make_runtime(
    tmp_path: Path,
    consumer: Consumer | None = None,
    *,
    provider_recovery: bool = False,
    evaluator_inputs: EvaluatorInputs | None = None,
) -> Harness:
    bundle = make_instructions(tmp_path)
    selection, _ = make_plan(bundle)
    clock, model, speech = FakeClock(), FakeModel(), FakeSpeech()
    coordinator = InterviewCoordinator(
        bundle,
        selection,
        target_minutes=15,
        context=StudentContext(styles=("traditional",)),
        clock=clock,
        rng=ConstantRandom(),
        model=model,
        speech=speech,
        provider_recovery=provider_recovery,
    )
    transport, lifecycle = Transport(), Lifecycle()
    runtime = InterviewRuntime(
        coordinator,
        interview_id=uuid4(),
        transport=transport,
        lifecycle=lifecycle,
        clock=clock,
        report_consumer=consumer,
        evaluator_inputs=evaluator_inputs,
    )
    return Harness(runtime, clock, model, speech, transport, lifecycle)


def request(
    runtime: InterviewRuntime,
    *,
    confirmed: bool = False,
    request_id: UUID | None = None,
    revision: int | None = None,
) -> str:
    return ControlRequest(
        schema_version=1,
        interview_id=runtime.interview_id,
        request_id=request_id or uuid4(),
        expected_revision=runtime.snapshot().revision if revision is None else revision,
        confirmed=confirmed,
    ).model_dump_json(by_alias=True)


async def ready(h: Harness) -> None:
    await h.runtime.coordinator.prepare()
    await h.runtime.respond()
    await asyncio.sleep(0)


@pytest.mark.parametrize("method", ["mw.pause", "mw.resume", "mw.mute", "mw.unmute", "mw.end"])
def test_controls_reject_other_participant_before_payload_read(tmp_path: Path, method: str) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        with pytest.raises(ControlError, match="unauthorized"):
            await h.runtime.control(method, "PRIVATE_INVALID_PAYLOAD", "intruder")
        assert h.runtime.coordinator.state.stage == "idle"
        await h.runtime.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "raw", ["{}", "not-json", "x" * 2049, '{"schemaVersion":1,"schemaVersion":1}']
)
def test_invalid_controls_have_safe_errors(tmp_path: Path, raw: str) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        with pytest.raises(ControlError, match="invalid_message") as error:
            await h.runtime.control("mw.pause", raw, h.runtime.student_identity)
        assert raw not in str(error.value)
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_pause_resume_mute_acknowledgments_and_duplicate_lost_reply(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        body = request(h.runtime)
        paused = await h.runtime.control("mw.pause", body, h.runtime.student_identity)
        assert paused.accepted and paused.status.paused and not h.transport.input
        duplicate = await h.runtime.control("mw.pause", body, h.runtime.student_identity)
        assert duplicate.code == "duplicate" and duplicate.status.revision == paused.status.revision
        stale = await h.runtime.control(
            "mw.resume", request(h.runtime, revision=0), h.runtime.student_identity
        )
        assert stale.code == "stale" and h.runtime.coordinator.state.paused
        for method, expected in [("mw.resume", False), ("mw.mute", True), ("mw.unmute", False)]:
            ack = await h.runtime.control(method, request(h.runtime), h.runtime.student_identity)
            assert ack.accepted
            assert (ack.status.muted if "mute" in method else ack.status.paused) == expected
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_request_id_cannot_be_reused_for_different_command(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        body = request(h.runtime)
        await h.runtime.control("mw.pause", body, h.runtime.student_identity)
        with pytest.raises(ControlError, match="invalid_message"):
            await h.runtime.control("mw.mute", body, h.runtime.student_identity)
        await h.runtime.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "method,timeout,reason", [("mw.pause", 300, "user_ended"), ("disconnect", 120, "error")]
)
def test_wall_limits_and_heartbeats_freeze_active_time(
    tmp_path: Path, method: str, timeout: int, reason: str
) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        h.clock.advance(12)
        if method == "disconnect":
            await h.runtime.participant_disconnected(h.runtime.student_identity)
        else:
            await h.runtime.control(method, request(h.runtime), h.runtime.student_identity)
        frozen = h.runtime.snapshot().elapsed_sec
        for delta in [60, timeout - 61]:
            h.clock.advance(delta)
            await h.runtime.poll_once()
            assert h.runtime.snapshot().elapsed_sec == frozen
            assert h.runtime.snapshot().reason is None
        assert any(
            event == "progress" and elapsed == frozen for event, elapsed in h.lifecycle.progresses
        )
        h.clock.advance(1)
        await h.runtime.poll_once()
        assert h.runtime.snapshot().reason == reason
        assert h.lifecycle.ends == [(reason, "client_disconnected" if reason == "error" else None)]
        await h.runtime.participant_connected(h.runtime.student_identity)
        await h.runtime.poll_once()
        assert h.runtime.snapshot().reason == reason and len(h.lifecycle.ends) == 1
        assert h.transport.dispose_calls == 1
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_status_cadence_sequence_and_elapsed_do_not_change_control_revision(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        await h.runtime.poll_once()
        previous = h.runtime.snapshot()
        count = len(h.transport.statuses)
        h.clock.advance(4.99)
        await h.runtime.poll_once()
        assert len(h.transport.statuses) == count
        h.clock.advance(0.01)
        await h.runtime.poll_once()
        latest = h.transport.statuses[-1]
        assert latest.sequence > previous.sequence
        assert latest.revision == previous.revision
        assert latest.elapsed_sec == 5
        assert "currentItem" not in latest.model_dump_json()
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_slow_status_coalesces_without_blocking_mute_clock_or_terminal_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        entered, release = asyncio.Event(), asyncio.Event()
        sent: list[InterviewStatus] = []

        async def slow(value: InterviewStatus) -> None:
            sent.append(value)
            entered.set()
            await release.wait()

        monkeypatch.setattr(h.transport, "status", slow)
        await h.runtime.publish_status()
        await entered.wait()
        ack = await h.runtime.control("mw.mute", request(h.runtime), h.runtime.student_identity)
        assert ack.accepted and not h.transport.input
        for _ in range(12):
            h.clock.advance(5)
            await h.runtime.poll_once()
        assert h.runtime.snapshot().elapsed_sec == 60
        assert len(sent) == 1
        h.clock.advance(1800)
        hard_stop = asyncio.create_task(h.runtime.poll_once())
        for _ in range(60):
            if h.lifecycle.ends:
                break
            await asyncio.sleep(0)
        assert h.runtime.snapshot().reason == "hard_stop"
        assert h.lifecycle.ends == [("hard_stop", None)]
        assert not h.transport.input and len(sent) == 1
        release.set()
        await hard_stop
        assert len(sent) == 2 and sent[-1].reason == "hard_stop"
        assert sent[-1].sequence > sent[0].sequence and not h.transport.errors
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_sdk_final_returns_before_reply_and_stale_finals_leave_new_audio_playing(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        agent = StructuredInterviewAgent(h.runtime)
        h.speech.block_after_start = True
        h.speech.started.clear()
        first_turn = h.runtime.coordinator.state.turn_id
        observed = time.time()
        message = llm.ChatMessage(
            role="user",
            content=["Synthetic first answer."],
            metrics={"started_speaking_at": observed, "stopped_speaking_at": observed},
        )
        async with asyncio.timeout(2):
            await agent.on_user_turn_completed(llm.ChatContext.empty(), message)
            await h.speech.started.wait()
        assert h.runtime.coordinator.state.turn_id != first_turn
        assert h.runtime.snapshot().activity == "speaking"
        cancel_count = h.speech.cancel_calls
        await agent.on_user_turn_completed(llm.ChatContext.empty(), message)
        stale = llm.ChatMessage(
            role="user",
            content=["Synthetic earlier utterance."],
            metrics={"started_speaking_at": observed},
        )
        await agent.on_user_turn_completed(llm.ChatContext.empty(), stale)
        assert h.speech.cancel_calls == cancel_count
        assert h.runtime.snapshot().activity == "speaking"
        assert len([turn for turn in h.runtime.coordinator.history if turn.role == "user"]) == 1
        # Genuine new speech may interrupt that same question and own the next reply.
        h.speech.block_after_start = False
        current = llm.ChatMessage(
            role="user",
            content=["Synthetic second answer."],
            metrics={"started_speaking_at": time.time()},
        )
        await agent.on_user_turn_completed(llm.ChatContext.empty(), current)
        assert h.speech.cancel_calls > cancel_count
        assert len([turn for turn in h.runtime.coordinator.history if turn.role == "user"]) == 2
        await h.runtime.control(
            "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
        )
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_typed_answer_once_with_provenance_and_stale_rejection(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        value = TypedInput(
            schema_version=1,
            interview_id=h.runtime.interview_id,
            request_id=uuid4(),
            expected_revision=h.runtime.snapshot().revision,
            typed=True,
            text="Synthetic typed answer.",
        )
        with pytest.raises(ControlError, match="unauthorized"):
            await h.runtime.typed(value, "forged")
        result = await h.runtime.typed(value, h.runtime.student_identity)
        assert result.accepted
        duplicate = await h.runtime.typed(value, h.runtime.student_identity)
        assert duplicate.code == "duplicate"
        assert len([turn for turn in h.runtime.coordinator.history if turn.role == "user"]) == 1
        turn = next(turn for turn in h.runtime.coordinator.history if turn.role == "user")
        assert turn.typed and turn.item_id is not None
        assert not [
            turn for turn in h.runtime.coordinator.history if turn.role == "user" and not turn.typed
        ]
        stale = value.model_copy(update={"request_id": uuid4()})
        assert (await h.runtime.typed(stale, h.runtime.student_identity)).code == "stale"
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_end_requires_confirmation_and_cancels_hung_generation(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        with pytest.raises(ControlError, match="invalid_message"):
            await h.runtime.control("mw.end", request(h.runtime), h.runtime.student_identity)
        await h.runtime.coordinator.record_answer("Synthetic answer.")
        h.model.block = True
        pending = asyncio.create_task(h.runtime.respond())
        await h.model.entered.wait()
        body = request(h.runtime, confirmed=True)
        ack = await h.runtime.control("mw.end", body, h.runtime.student_identity)
        assert ack.accepted and ack.status.reason == "user_ended"
        assert (await pending).code == "cancelled" and h.model.cancelled_streams == 1
        assert h.speech.closed and h.model.closed
        await h.runtime.poll_once()
        assert (
            await h.runtime.control("mw.end", body, h.runtime.student_identity)
        ).code == "duplicate"
        await h.runtime.participant_connected(h.runtime.student_identity)
        assert h.runtime.closed and len(h.lifecycle.ends) == 1
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_report_handover_is_separate_from_ending_and_uses_delivery_deadline(tmp_path: Path) -> None:
    async def scenario() -> None:
        consumer = Consumer()
        h = make_runtime(tmp_path, consumer)
        await ready(h)
        await h.runtime.coordinator.record_answer("Synthetic typed evidence.", typed=True)
        await h.runtime.control(
            "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
        )
        await consumer.entered.wait()
        assert h.runtime.coordinator.closed and not h.runtime.closed
        assert not h.runtime.coordinator.history and h.speech.closed and h.model.closed
        assert consumer.lease is not None and consumer.lease.snapshot is not None
        assert any(turn.typed for turn in consumer.lease.snapshot.history)
        h.clock.advance(181)
        await h.runtime.poll_once()
        assert not consumer.lease.closed  # The delivery clock has not started.
        consumer.lease.begin_delivery()
        h.clock.advance(179.99)
        await h.runtime.poll_once()
        assert not consumer.lease.closed
        h.clock.advance(0.01)
        await h.runtime.poll_once()
        assert consumer.lease.closed and consumer.lease.snapshot is None and consumer.cancelled
        assert h.runtime.closed and h.transport.dispose_calls == 1
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_consumer_completion_clears_memory_without_waiting_for_timeout(tmp_path: Path) -> None:
    async def scenario() -> None:
        consumer = Consumer()
        h = make_runtime(tmp_path, consumer)
        await ready(h)
        await h.runtime.control(
            "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
        )
        await consumer.entered.wait()
        consumer.release.set()
        await asyncio.sleep(0)
        await h.runtime.poll_once()
        assert consumer.lease is not None and consumer.lease.snapshot is None
        assert h.runtime.closed
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_hard_stop_preempts_speech_and_terminal_signals_are_idempotent(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        h.clock.advance(1800)
        await h.runtime.poll_once()
        assert h.runtime.snapshot().reason == "hard_stop"
        await asyncio.gather(
            h.runtime.provider_failure(),
            h.runtime.participant_disconnected(h.runtime.student_identity),
        )
        await h.runtime.poll_once()
        assert h.lifecycle.ends == [("hard_stop", None)]
        assert h.transport.dispose_calls == 1
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_two_overlapping_end_commands_transfer_and_account_only_once(tmp_path: Path) -> None:
    async def scenario() -> None:
        consumer = Consumer()
        h = make_runtime(tmp_path, consumer)
        await ready(h)
        first, second = request(h.runtime, confirmed=True), request(h.runtime, confirmed=True)
        results = await asyncio.gather(
            h.runtime.control("mw.end", first, h.runtime.student_identity),
            h.runtime.control("mw.end", second, h.runtime.student_identity),
        )
        assert sum(result.code == "accepted" for result in results) == 1
        await consumer.entered.wait()
        await h.runtime.poll_once()
        assert h.lifecycle.ends == [("user_ended", None)]
        assert h.lifecycle.progresses == [("started", 0), ("progress", 0)]
        assert h.runtime.lease is consumer.lease
        consumer.release.set()
        await asyncio.sleep(0)
        await h.runtime.poll_once()
        await h.runtime.poll_once()
        assert h.transport.dispose_calls == 1
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_final_frozen_progress_precedes_end_after_last_periodic_heartbeat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        h.clock.advance(300)
        await h.runtime.poll_once()
        assert h.lifecycle.progresses == [("started", 0), ("progress", 300)]
        original_end = h.lifecycle.end

        async def end(reason: EndReason, error_code: str | None) -> None:
            assert h.lifecycle.progresses[-1] == ("progress", 300.001)
            await original_end(reason, error_code)

        monkeypatch.setattr(h.lifecycle, "end", end)
        h.clock.advance(0.001)
        await h.runtime.control(
            "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
        )
        await h.runtime.poll_once()
        await h.runtime.poll_once()
        assert h.lifecycle.progresses == [
            ("started", 0),
            ("progress", 300),
            ("progress", 300.001),
        ]
        assert h.lifecycle.ends == [("user_ended", None)]
        h.clock.advance(60)
        await h.runtime.poll_once()
        assert h.runtime.snapshot().elapsed_sec == 300.001
        assert len(h.lifecycle.progresses) == 3
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_failed_final_progress_still_posts_end_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        attempts: list[float] = []

        async def fail_progress(event: Literal["started", "progress"], elapsed: float) -> None:
            assert event == "progress"
            attempts.append(elapsed)
            raise RuntimeError("SYNTHETIC_PRIVATE_LIFECYCLE_ERROR")

        monkeypatch.setattr(h.lifecycle, "progress", fail_progress)
        h.clock.advance(1)
        await h.runtime.control(
            "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
        )
        await h.runtime.poll_once()
        await h.runtime.poll_once()
        assert attempts == [1]
        assert h.lifecycle.progresses == [("started", 0)]
        assert h.lifecycle.ends == [("user_ended", None)]
        await h.runtime.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("blocked", ["progress", "end"])
def test_cancelled_terminal_poll_retains_final_posts_until_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, blocked: str
) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        entered, release = asyncio.Event(), asyncio.Event()
        progress, end = h.lifecycle.progress, h.lifecycle.end

        async def final_progress(event: Literal["started", "progress"], elapsed: float) -> None:
            if blocked == "progress":
                entered.set()
                await release.wait()
            await progress(event, elapsed)

        async def final_end(reason: EndReason, error_code: str | None) -> None:
            if blocked == "end":
                entered.set()
                await release.wait()
            assert h.lifecycle.progresses[-1] == ("progress", 300.001)
            await end(reason, error_code)

        monkeypatch.setattr(h.lifecycle, "progress", final_progress)
        monkeypatch.setattr(h.lifecycle, "end", final_end)
        h.clock.advance(300.001)
        await h.runtime.control(
            "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
        )
        pending = asyncio.create_task(h.runtime.poll_once())
        await entered.wait()
        pending.cancel()
        await asyncio.sleep(0)
        assert not pending.done()
        pending.cancel()
        await asyncio.sleep(0)
        assert not pending.done()
        overlapping = asyncio.create_task(h.runtime.poll_once())
        closing = asyncio.create_task(h.runtime.aclose())
        await asyncio.sleep(0)
        assert not closing.done() and not h.lifecycle.closed
        closing.cancel()
        await asyncio.sleep(0)
        assert not closing.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
        with pytest.raises(asyncio.CancelledError):
            await closing
        await overlapping
        await h.runtime.aclose()
        await h.runtime.poll_once()
        assert h.lifecycle.progresses == [("started", 0), ("progress", 300.001)]
        assert h.lifecycle.ends == [("user_ended", None)]
        assert h.lifecycle.closed and h.transport.closed

    asyncio.run(scenario())


def test_end_during_scripted_audio_cancels_output_and_never_captions_unsaid_stem(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        await h.runtime.coordinator.record_answer("Synthetic opening response.")
        h.speech.started.clear()
        h.speech.block_after_start = True
        pending = asyncio.create_task(h.runtime.respond())
        await h.speech.started.wait()
        unsaid = h.speech.calls[-1].text
        h.speech.block_after_start = False
        await h.runtime.control(
            "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
        )
        assert (await pending).code == "cancelled"
        await asyncio.sleep(0)
        assert unsaid not in [caption.text for caption in h.transport.captions]
        assert not h.transport.input and h.speech.closed
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_cancelled_close_can_finish_and_clear_private_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await ready(h)
        entered, release = asyncio.Event(), asyncio.Event()

        async def close_speech() -> None:
            entered.set()
            await release.wait()

        monkeypatch.setattr(h.speech, "aclose", close_speech)
        ending = asyncio.create_task(
            h.runtime.control(
                "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
            )
        )
        await entered.wait()
        ending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await ending
        release.set()
        await h.runtime.aclose()
        assert h.runtime.coordinator._context is None
        assert not h.runtime.coordinator.history
        assert h.model.closed

    asyncio.run(scenario())


def test_end_before_greeting_never_posts_started(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        await h.runtime.coordinator.prepare()
        await h.runtime.control(
            "mw.end", request(h.runtime, confirmed=True), h.runtime.student_identity
        )
        await h.runtime.poll_once()
        assert not h.lifecycle.progresses
        assert h.lifecycle.ends == [("user_ended", None)]
        assert h.runtime.coordinator.metrics.model_calls == 0
        await h.runtime.aclose()

    asyncio.run(scenario())


def test_provider_exhaustion_publishes_safe_error_and_accounts_once(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path, provider_recovery=True)
        h.model.responses.extend(RuntimeError("SYNTHETIC_PRIVATE_ERROR") for _ in range(3))
        await h.runtime.coordinator.prepare()
        assert (await h.runtime.respond()).code == "provider_failed"
        assert len(h.model.requests) == 3
        assert [error.code for error in h.transport.errors] == ["provider_error"]
        assert "SYNTHETIC_PRIVATE" not in h.transport.errors[0].model_dump_json()
        assert h.transport.statuses[-1].reason == "error"
        assert not h.transport.input
        await h.runtime.poll_once()
        await h.runtime.poll_once()
        assert h.lifecycle.ends == [("error", "technical_failure")]
        await h.runtime.aclose()

    asyncio.run(scenario())
