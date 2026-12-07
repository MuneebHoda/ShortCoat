"""Spoken and typed end requests are controls, not answers to score."""

import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
from livekit.agents import llm
from livekit.agents.voice.agent_activity import AgentActivity
from matchwise_agent.control import student_end_action
from matchwise_agent.controls import InterviewRuntime
from matchwise_agent.structured_agent import StructuredInterviewAgent
from matchwise_core.interview_contracts import TypedInput
from test_controls import Lifecycle, Transport
from test_interview import harness
from test_structured_agent import ShutdownSession


@pytest.mark.parametrize(
    "text",
    [
        "I wouldn't like to stop",
        "I asked to end the interview.",
        "We had to stop the bleeding.",
        "Please don't end the interview",
        "At the end of the interview I asked about clinic.",
    ],
)
def test_examples_and_negations_are_not_end_requests(text: str) -> None:
    assert student_end_action(text, confirming=False) is None


@pytest.mark.parametrize("typed", [True, False])
def test_student_requests_end_then_declines_or_confirms(tmp_path: Path, typed: bool) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2")
        coord = value.coordinator
        runtime = InterviewRuntime(
            coord,
            interview_id=uuid4(),
            transport=Transport(),
            lifecycle=Lifecycle(),
            clock=value.clock,
        )
        agent = StructuredInterviewAgent(runtime)
        agent._activity = AgentActivity(agent, ShutdownSession())

        async def submit(text: str) -> None:
            if typed:
                await runtime.typed(
                    TypedInput(
                        schema_version=1,
                        interview_id=runtime.interview_id,
                        request_id=uuid4(),
                        expected_revision=runtime.snapshot().revision,
                        text=text,
                        typed=True,
                    ),
                    runtime.student_identity,
                )
            else:
                await agent.on_user_turn_completed(
                    llm.ChatContext(), llm.ChatMessage(role="user", content=[text])
                )
            await asyncio.sleep(0)

        await coord.prepare()
        await coord.respond()
        await submit("I'd like to stop the interview, please.")
        assert coord.state.end_confirmation_pending and not coord.closed
        assert value.speech.calls[-1].text == "Would you like to end the interview?"
        await submit("Yes, I stopped the bleeding.")
        assert coord.state.end_confirmation_pending and not coord.closed
        await submit("No, let's keep going.")
        assert not coord.state.end_confirmation_pending and not coord.closed
        await submit("Could we end this interview now?")
        assert coord.state.end_confirmation_pending
        await submit("Yes, please.")
        assert coord.state.end_reason == "user_ended"
        assert not any(t.role == "user" for t in coord.history)
        await runtime.aclose()

    asyncio.run(scenario())


def test_answer_before_confirmation_starts_cannot_end_the_room(tmp_path: Path) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2")
        coord = value.coordinator
        await coord.prepare()
        await coord.respond()
        value.speech.block_before_start = True
        value.speech.entered.clear()
        assert (await coord.record_answer("I want to stop.")).accepted
        await asyncio.wait_for(value.speech.entered.wait(), 2)
        assert not (await coord.record_answer("Yes.")).accepted
        assert coord.state.end_confirmation_pending and coord.state.end_reason is None
        value.speech.release.set()
        await asyncio.sleep(0)
        assert (await coord.record_answer("No thanks.")).accepted
        assert coord.state.end_reason is None
        assert (await coord.record_answer("I spoke with my supervisor.")).accepted
        assert [turn.text for turn in coord.history if turn.role == "user"] == [
            "I spoke with my supervisor."
        ]
        await coord.aclose()

    asyncio.run(scenario())
