"""Public LiveKit hooks driving only the guarded interview coordinator."""

import asyncio
import time
from collections.abc import Awaitable
from typing import Literal, Protocol

from livekit.agents import Agent, llm

from .state import Transition

_Failure = Literal[
    "prepare_failed", "answer_failed", "response_failed", "cleanup_failed", "invalid_answer_result"
]


class CoordinatorPort(Protocol):
    @property
    def closed(self) -> bool: ...

    async def prepare(self) -> None: ...

    async def respond(self) -> object: ...

    async def record_answer(
        self, text: str, *, message_id: str, started_speaking_at: float | None
    ) -> Transition: ...

    def schedule_response(
        self,
        turn_id: int,
        stopped_speaking_at: float | None = None,
        *,
        committed_at: float | None = None,
    ) -> None: ...

    async def aclose(self) -> None: ...


class StructuredAgentError(RuntimeError):
    """Fixed hook errors safe for the SDK's exception logger."""

    def __init__(self, code: _Failure) -> None:
        self.code = code
        super().__init__(f"structured_interview: {code}")


async def _safe_call[T](operation: Awaitable[T], code: _Failure) -> T:
    cancelled = False
    try:
        return await operation
    except asyncio.CancelledError:
        cancelled = True
    except Exception:
        pass
    # Raise outside the handler so SDK hook logging cannot traverse a private cause.
    if cancelled:
        raise asyncio.CancelledError("Structured interview cancelled.")
    raise StructuredAgentError(code)


class StructuredInterviewAgent(Agent):
    def __init__(self, coordinator: CoordinatorPort) -> None:
        # Explicit None overrides the session model in pinned Agents 1.8.10. It
        # disables both automatic and preemptive generation outside our guards.
        super().__init__(instructions="", llm=None, tools=[])
        self._coordinator = coordinator
        self._shutdown_requested = False

    def _shutdown_if_closed(self) -> None:
        if self._coordinator.closed and not self._shutdown_requested:
            self._shutdown_requested = True
            self.session.shutdown(drain=True)

    async def on_enter(self) -> None:
        try:
            await _safe_call(self._coordinator.prepare(), "prepare_failed")
            await _safe_call(self._coordinator.respond(), "response_failed")
        finally:
            self._shutdown_if_closed()

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        try:
            committed_at = time.time()
            text = new_message.text_content
            if new_message.role != "user" or text is None or not text.strip():
                return
            stopped = new_message.metrics.get("stopped_speaking_at")
            started = new_message.metrics.get("started_speaking_at")
            result = await _safe_call(
                self._coordinator.record_answer(
                    text,
                    message_id=new_message.id,
                    started_speaking_at=started if started is not None else stopped,
                ),
                "answer_failed",
            )
            if not isinstance(result, Transition) or type(result.accepted) is not bool:
                raise StructuredAgentError("invalid_answer_result")
            if result.accepted:
                self._coordinator.schedule_response(
                    result.state.turn_id, stopped, committed_at=committed_at
                )
        finally:
            self._shutdown_if_closed()

    async def on_exit(self) -> None:
        await _safe_call(self._coordinator.aclose(), "cleanup_failed")
