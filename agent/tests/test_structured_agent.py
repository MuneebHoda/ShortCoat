"""Synthetic public hooks and the pinned SDK's automatic-generation boundary."""

import asyncio
import logging
from collections.abc import Iterator
from typing import Literal, cast

import pytest
from livekit.agents import Agent, AgentSession, llm
from livekit.agents.voice.agent_activity import AgentActivity
from livekit.agents.voice.audio_recognition import (
    _EndOfTurnInfo,
    _EndOfTurnMetrics,
    _PreemptiveGenerationInfo,
)
from matchwise_agent.privacy import sdk_log_guard
from matchwise_agent.state import Transition
from matchwise_agent.structured_agent import StructuredAgentError, StructuredInterviewAgent
from state_fixtures import FakeClock, make_state

PRIVATE = "SYNTHETIC_STUDENT_ANSWER_NOT_FOR_LOGS"
Hook = Literal["on_enter", "on_user_turn_completed", "on_exit"]


class FakeCoordinator:
    def __init__(
        self, *, accepted: bool = True, failing: str = "", cancelled: bool = False
    ) -> None:
        self.events: list[str] = []
        self.answers: list[str] = []
        self.accepted = accepted
        self.failing = failing
        self.cancelled = cancelled
        self.closed = False

    def _event(self, name: str) -> None:
        self.events.append(name)
        if self.failing == name:
            if self.cancelled:
                raise asyncio.CancelledError(PRIVATE)
            raise RuntimeError(PRIVATE)

    async def prepare(self) -> None:
        self._event("prepare")

    async def respond(self) -> object:
        self._event("respond")
        return None

    def schedule_response(
        self,
        turn_id: int,
        stopped_speaking_at: float | None = None,
        *,
        committed_at: float | None = None,
    ) -> None:
        self._event("schedule_response")

    async def record_answer(
        self, text: str, *, message_id: str, started_speaking_at: float | None
    ) -> Transition:
        self.answers.append(text)
        self._event("record_answer")
        return Transition(make_state(FakeClock()), self.accepted)

    async def aclose(self) -> None:
        self._event("aclose")


@pytest.fixture(autouse=True)
def private_sdk_logs() -> Iterator[None]:
    with sdk_log_guard():
        yield


async def invoke(agent: StructuredInterviewAgent, hook: Hook) -> None:
    if hook == "on_user_turn_completed":
        await agent.on_user_turn_completed(
            llm.ChatContext.empty(), llm.ChatMessage(role="user", content=[PRIVATE])
        )
    elif hook == "on_enter":
        await agent.on_enter()
    else:
        await agent.on_exit()


def test_public_agent_has_no_automatic_model_tools_or_private_instructions() -> None:
    agent = StructuredInterviewAgent(FakeCoordinator())
    assert isinstance(agent, Agent)
    assert agent.llm is None
    assert agent.instructions == ""
    assert agent.tools == []
    assert PRIVATE not in repr(agent)


def test_hooks_prepare_greet_record_accepted_answers_and_close_once() -> None:
    async def scenario() -> None:
        coordinator = FakeCoordinator()
        agent = StructuredInterviewAgent(coordinator)
        await agent.on_enter()
        await invoke(agent, "on_user_turn_completed")
        await agent.on_exit()
        assert coordinator.events == [
            "prepare",
            "respond",
            "record_answer",
            "schedule_response",
            "aclose",
        ]
        assert coordinator.answers == [PRIVATE]

    asyncio.run(scenario())


class ShutdownSession(AgentSession[None]):
    def __init__(self) -> None:
        super().__init__()
        self.shutdown_calls: list[bool] = []

    def shutdown(self, *, drain: bool = True) -> None:
        self.shutdown_calls.append(drain)


@pytest.mark.parametrize("hook", ["on_enter", "on_user_turn_completed"])
def test_terminal_coordinator_shuts_down_bound_sdk_session_once(hook: Hook) -> None:
    async def scenario() -> None:
        coordinator = FakeCoordinator()
        agent = StructuredInterviewAgent(coordinator)
        session = ShutdownSession()
        agent._activity = AgentActivity(agent, session)
        await invoke(agent, hook)
        assert session.shutdown_calls == []
        coordinator.closed = True
        await invoke(agent, hook)
        await invoke(agent, hook)
        assert session.shutdown_calls == [True]
        assert agent.llm is None
        assert session.llm is None

    asyncio.run(scenario())


def test_failed_prepare_that_closes_coordinator_also_shuts_down_sdk_session() -> None:
    class ClosingCoordinator(FakeCoordinator):
        async def prepare(self) -> None:
            self.closed = True
            raise RuntimeError(PRIVATE)

    async def scenario() -> None:
        agent = StructuredInterviewAgent(ClosingCoordinator())
        session = ShutdownSession()
        agent._activity = AgentActivity(agent, session)
        with pytest.raises(StructuredAgentError, match="prepare_failed") as captured:
            await agent.on_enter()
        assert PRIVATE not in str(captured.value)
        assert captured.value.__context__ is None
        assert session.shutdown_calls == [True]

    asyncio.run(scenario())


@pytest.mark.parametrize("text", ["", " ", "\n\t"])
def test_empty_user_turns_do_not_record_or_generate(text: str) -> None:
    async def scenario() -> None:
        coordinator = FakeCoordinator()
        agent = StructuredInterviewAgent(coordinator)
        await agent.on_user_turn_completed(
            llm.ChatContext.empty(), llm.ChatMessage(role="user", content=[text])
        )
        assert coordinator.events == []
        assert coordinator.answers == []

    asyncio.run(scenario())


def test_non_user_messages_and_unmatched_answers_do_not_generate() -> None:
    async def scenario() -> None:
        coordinator = FakeCoordinator(accepted=False)
        agent = StructuredInterviewAgent(coordinator)
        await agent.on_user_turn_completed(
            llm.ChatContext.empty(), llm.ChatMessage(role="assistant", content=[PRIVATE])
        )
        assert coordinator.events == []
        await invoke(agent, "on_user_turn_completed")
        assert coordinator.events == ["record_answer"]
        assert coordinator.answers == [PRIVATE]

    asyncio.run(scenario())


@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize(
    ("failing", "hook", "code"),
    [
        ("prepare", "on_enter", "prepare_failed"),
        ("respond", "on_enter", "response_failed"),
        ("record_answer", "on_user_turn_completed", "answer_failed"),
        ("aclose", "on_exit", "cleanup_failed"),
    ],
)
def test_dependency_errors_and_cancellation_are_safe_for_sdk_logging(
    failing: str,
    hook: Hook,
    code: str,
    cancelled: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    async def scenario() -> None:
        coordinator = FakeCoordinator(failing=failing, cancelled=cancelled)
        error_type = asyncio.CancelledError if cancelled else StructuredAgentError
        with pytest.raises(error_type) as captured:
            await invoke(StructuredInterviewAgent(coordinator), hook)
        error = captured.value
        assert PRIVATE not in str(error)
        assert PRIVATE not in repr(error)
        assert error.__cause__ is None
        assert error.__context__ is None
        if not cancelled:
            assert isinstance(error, StructuredAgentError)
            assert error.code == code
        if failing == "prepare":
            assert coordinator.events == ["prepare"]
        if failing == "record_answer":
            assert coordinator.events == ["record_answer"]

    asyncio.run(scenario())
    assert PRIVATE not in caplog.text


def test_truthy_non_boolean_answer_result_fails_closed() -> None:
    async def scenario() -> None:
        coordinator = FakeCoordinator(accepted=cast(bool, "not a state decision"))
        agent = StructuredInterviewAgent(coordinator)
        with pytest.raises(StructuredAgentError, match="invalid_answer_result"):
            await invoke(agent, "on_user_turn_completed")
        assert coordinator.events == ["record_answer"]

    asyncio.run(scenario())


class ForbiddenAutomaticModel(llm.LLM[Literal["unused"]]):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def chat(self, **kwargs: object) -> llm.LLMStream:
        self.calls += 1
        raise AssertionError("Automatic generation bypassed the guarded coordinator")


def test_pinned_sdk_none_override_gates_both_automatic_generation_paths() -> None:
    async def scenario() -> None:
        model = ForbiddenAutomaticModel()
        session: AgentSession[None] = AgentSession(
            llm=model, turn_handling={"preemptive_generation": {"enabled": True}}
        )
        coordinator = FakeCoordinator()
        agent = StructuredInterviewAgent(coordinator)
        # Test-only pinned SDK seam: run its real completion path without room,
        # audio, STT, TTS, provider calls or an automatic speech task.
        activity = AgentActivity(agent, session)
        activity._scheduling_paused = False
        assert session.llm is model
        assert AgentActivity(Agent(instructions=""), session).llm is model
        assert activity.llm is None
        activity.on_preemptive_generation(_PreemptiveGenerationInfo(PRIVATE, 1.0, None))
        assert activity._preemptive_generation is None
        await activity._user_turn_completed_impl(
            None,
            _EndOfTurnInfo(
                skip_reply=False,
                new_transcript=PRIVATE,
                transcript_confidence=1.0,
                metrics=_EndOfTurnMetrics(None, None, None, None),
            ),
        )
        assert coordinator.events == ["record_answer", "schedule_response"]
        assert coordinator.answers == [PRIVATE]
        assert activity._speech_tasks == []
        assert model.calls == 0
        await model.aclose()

    asyncio.run(scenario())
