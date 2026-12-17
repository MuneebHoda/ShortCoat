"""Synthetic user-turn ownership and silence timing on the bound interview path."""

import asyncio
from pathlib import Path
from typing import Literal
from uuid import uuid4

import pytest
from interview_fakes import FakeSpeech
from livekit.agents import AgentSession
from livekit.agents.voice.agent_activity import AgentActivity
from livekit.agents.voice.audio_recognition import _EndOfTurnInfo, _EndOfTurnMetrics
from matchwise_agent.controls import InterviewRuntime
from matchwise_agent.state import Action, ActionKind
from matchwise_agent.structured_agent import StructuredInterviewAgent
from test_controls import Lifecycle, Transport
from test_interview import bounded, harness, reach


class HeldPreparation(FakeSpeech):
    async def prepare(self, key: str, text: str) -> None:
        self.entered.set()
        await self.release.wait()
        await super().prepare(key, text)


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_sdk_early_final_preserves_preparation_and_first_question(
    tmp_path: Path, version: Literal["v1", "v2"]
) -> None:
    async def scenario() -> None:
        speech = HeldPreparation() if version == "v1" else FakeSpeech()
        speech.block_before_start = version == "v2"
        value = harness(tmp_path, speech=speech, conversation_version=version)
        coordinator = value.coordinator
        runtime = InterviewRuntime(
            coordinator,
            interview_id=uuid4(),
            transport=Transport(),
            lifecycle=Lifecycle(),
            clock=value.clock,
        )
        agent = StructuredInterviewAgent(runtime)
        session: AgentSession[None] = AgentSession()
        activity = AgentActivity(agent, session)
        activity._scheduling_paused = False
        entering = asyncio.create_task(agent.on_enter())
        await bounded(speech.entered.wait())
        await activity._user_turn_completed_impl(
            None,
            _EndOfTurnInfo(
                skip_reply=False,
                new_transcript="Synthetic early greeting.",
                transcript_confidence=1,
                metrics=_EndOfTurnMetrics(None, None, None, None),
            ),
        )
        assert not entering.done() and not coordinator.closed
        assert speech.cancel_calls == 0 and not coordinator.history
        speech.block_before_start = False
        speech.release.set()
        await bounded(entering)
        assert coordinator.state.stage == "waiting" and len(speech.calls) == 1
        assert not any(t.role == "user" for t in coordinator.history)
        await runtime.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("question", ["COMM-1", "FIT-1", "PROF-1", "CV-1", "FIT-4"])
def test_real_speech_suppresses_nudges_until_the_long_answer_finishes(
    tmp_path: Path, question: str
) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2")
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, question)
        turn = coordinator.state.turn_id
        count = len(value.speech.calls)
        coordinator.speech_activity(True)
        assert coordinator.speech_turn_id == turn
        value.clock.advance(21)
        await coordinator.tick()
        coordinator.observe_transcript("Synthetic partial speech.", is_final=False)
        coordinator.speech_activity(False)
        value.clock.advance(21)
        await coordinator.tick()
        assert coordinator.state.nudge_count == 0 and len(value.speech.calls) == count
        before = len(coordinator.history)
        assert (
            await coordinator.record_answer("Synthetic final answer.", expected_turn_id=turn)
        ).accepted
        assert not (
            await coordinator.record_answer("Duplicate synthetic final.", expected_turn_id=turn)
        ).accepted
        assert len(coordinator.history) == before + 1
        assert coordinator.history[-1].item_id == question
        await coordinator.aclose()

    asyncio.run(scenario())


def test_stale_final_cannot_cancel_a_pending_or_newer_audible_prompt(tmp_path: Path) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2")
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, "COMM-1")
        old = coordinator.state.turn_id
        assert (await coordinator.record_answer("First synthetic answer.")).accepted
        before = value.speech.cancel_calls
        value.speech.entered.clear()
        value.speech.started.clear()
        value.speech.block_before_start = value.speech.block_after_start = True
        speaking = asyncio.create_task(coordinator.respond())
        await bounded(value.speech.entered.wait())
        assert not (
            await coordinator.record_answer("Synthetic delayed final.", expected_turn_id=old)
        ).accepted
        # Hold the second phase on its own event so the stale final arrives during audio.
        hold = asyncio.Event()

        async def wait_for_release() -> None:
            await hold.wait()

        value.speech.after_started = wait_for_release
        value.speech.block_after_start = False
        value.speech.release.set()
        await bounded(value.speech.started.wait())
        assert coordinator.state.turn_id != old
        assert not (
            await coordinator.record_answer("Synthetic delayed final.", expected_turn_id=old)
        ).accepted
        assert value.speech.cancel_calls == before and not speaking.done()
        hold.set()
        assert (await bounded(speaking)).delivered
        await coordinator.aclose()

    asyncio.run(scenario())


def test_wordless_activity_cancels_a_queued_nudge_then_allows_real_silence(tmp_path: Path) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2")
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, "COMM-1")
        value.speech.block_before_start = True
        value.clock.advance(20)
        await coordinator.tick()
        coordinator.speech_activity(True)
        await asyncio.sleep(0)
        assert coordinator.state.stage == "waiting" and coordinator.state.nudge_count == 0
        coordinator.speech_activity(False)
        value.speech.block_before_start = False
        value.clock.advance(19)
        await coordinator.tick()
        assert coordinator.state.nudge_count == 0
        value.clock.advance(1)
        await coordinator.tick()
        assert coordinator.state.nudge_count == 1
        await coordinator.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("version", ["v1", "v2"])
@pytest.mark.parametrize(
    "suspend,restore", [("mute", "unmute"), ("pause", "resume"), ("disconnect", "reconnect")]
)
@pytest.mark.parametrize("noise,quiet", [("none", 19), ("ongoing", 0), ("ended", 7)])
def test_nudge_counts_only_quiet_since_last_voice_across_suspension(
    tmp_path: Path,
    version: Literal["v1", "v2"],
    suspend: ActionKind,
    restore: ActionKind,
    noise: str,
    quiet: int,
) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version=version)
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, "COMM-1")
        value.clock.advance(19)
        if noise != "none":
            coordinator.speech_activity(True)
            value.clock.advance(1)
            if noise == "ended":
                coordinator.speech_activity(False)
                # No intervening heartbeat. Only this interval counts toward silence.
                value.clock.advance(quiet)
        assert (await coordinator.handle(Action(suspend, source="system"))).accepted
        value.clock.advance(30)
        assert (await coordinator.handle(Action(restore, source="system"))).accepted
        before = len(value.speech.calls)
        await coordinator.tick()
        assert coordinator.state.nudge_count == 0
        assert coordinator.state.silence_seconds == quiet
        value.clock.advance(19.999 - quiet)
        await coordinator.tick()
        assert coordinator.state.nudge_count == 0 and len(value.speech.calls) == before
        value.clock.advance(0.001)
        await coordinator.tick()
        assert coordinator.state.nudge_count == 1 and len(value.speech.calls) == before + 1
        await coordinator.aclose()

    asyncio.run(scenario())


def test_held_nudge_cannot_block_the_clock_or_cause_a_provider_failure(tmp_path: Path) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2")
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, "COMM-1")
        value.speech.block_before_start = True
        value.speech.entered.clear()
        value.clock.advance(20)
        await bounded(coordinator.tick())
        await bounded(value.speech.entered.wait())
        calls = len(value.speech.calls)
        value.clock.advance(11)
        await bounded(coordinator.tick())
        assert len(value.speech.calls) == calls and coordinator.state.end_reason is None
        value.speech.block_before_start = False
        value.clock.advance(3600)
        await bounded(coordinator.tick())
        assert coordinator.state.end_reason == "hard_stop"
        assert coordinator.metrics.provider_failures == 0 and coordinator.closed

    asyncio.run(scenario())
