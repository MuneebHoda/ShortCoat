"""Authorized transport coordination around the existing interview state machine."""

import asyncio
import hashlib
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from typing import Literal, Protocol, cast
from uuid import UUID

from matchwise_core.interview_contracts import (
    CONTROL_MAX_BYTES,
    ERROR_MESSAGES,
    Activity,
    ControlAck,
    ControlRequest,
    ErrorCode,
    EvaluatorInputs,
    InterviewError,
    InterviewStatus,
    TypedInput,
)

from .interview import InterviewCoordinator, TerminalSnapshot, TurnResult
from .lifecycle import PostInterviewLease, ReportConsumer, bounded, consume_report
from .prompts import ConversationTurn
from .state import Action, ActionKind, Clock, EndReason, InterviewState, Transition


class ControlError(ValueError):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(f"interview_control: {code}")


class RuntimeTransport(Protocol):
    async def status(self, value: InterviewStatus) -> None: ...

    async def error(self, value: InterviewError) -> None: ...

    async def caption(self, value: ConversationTurn) -> None: ...

    def input_enabled(self, value: bool) -> None: ...

    def disposed(self) -> None: ...

    async def aclose(self) -> None: ...


class LifecycleSink(Protocol):
    async def progress(
        self, event: Literal["started", "progress"], elapsed_seconds: float
    ) -> None: ...

    async def end(self, reason: EndReason, error_code: str | None) -> None: ...

    async def aclose(self) -> None: ...


AckCode = Literal["accepted", "duplicate", "stale", "invalid_state", "ended", "busy"]


class TimingObserver(Protocol):
    """Numbers-only delivery timing (#120): finalized turns and suspension state."""

    def turn(self, turn: ConversationTurn) -> None: ...

    def suspended(self, value: bool) -> None: ...


class InterviewRuntime:
    def __init__(
        self,
        coordinator: InterviewCoordinator,
        *,
        interview_id: UUID,
        transport: RuntimeTransport,
        lifecycle: LifecycleSink,
        clock: Clock,
        report_consumer: ReportConsumer | None = None,
        evaluator_inputs: EvaluatorInputs | None = None,
        observer: TimingObserver | None = None,
    ) -> None:
        self._observer = observer
        if interview_id.version != 4:
            evaluator_inputs = None
            raise ControlError("invalid_message")
        self.coordinator = coordinator
        self.interview_id = interview_id
        self.student_identity = f"student-{interview_id}"
        self.agent_identity = f"agent-{interview_id}"
        self.transport = transport
        self.lifecycle = lifecycle
        self.clock = clock
        self._consumer = report_consumer
        self._evaluator_inputs: EvaluatorInputs | None = None
        self._lease: PostInterviewLease | None = None
        self._consumer_task: asyncio.Task[None] | None = None
        self._runner: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._responses: set[asyncio.Task[None]] = set()
        self._sequence = 0
        self._revision = 0
        self._fingerprint = self._authority(coordinator.state)
        self._last_status = float("-inf")
        self._last_progress = clock.now()
        self._started = False
        self._terminal_post: asyncio.Task[None] | None = None
        self._disposed = False
        self._busy = False
        self._recent: OrderedDict[UUID, tuple[str, ControlAck]] = OrderedDict()
        self._publishing = asyncio.Lock()
        try:
            coordinator.bind_runtime(
                on_audio_started=self._on_audio_started,
                on_caption=self._on_caption,
                on_terminal=self._on_terminal,
                on_ending=lambda: self.transport.input_enabled(False),
            )
            self._evaluator_inputs = evaluator_inputs
        finally:
            evaluator_inputs = None

    @property
    def closed(self) -> bool:
        return self.coordinator.closed and (self._lease is None or self._lease.closed)

    @property
    def lease(self) -> PostInterviewLease | None:
        return self._lease

    @staticmethod
    def _authority(state: InterviewState) -> tuple[object, ...]:
        return (
            state.phase,
            state.paused,
            state.muted,
            state.disconnected,
            state.current_item_id,
            state.turn_id,
            state.stage,
            state.end_confirmation_pending,
            state.end_reason,
        )

    def _refresh_revision(self) -> None:
        fingerprint = self._authority(self.coordinator.state)
        if fingerprint != self._fingerprint:
            self._fingerprint = fingerprint
            self._revision += 1

    def snapshot(self) -> InterviewStatus:
        self._refresh_revision()
        state = self.coordinator.state
        activity: Activity
        if state.end_reason is not None:
            activity = "ended"
        elif state.disconnected:
            activity = "reconnecting"
        elif state.paused:
            activity = "paused"
        elif state.stage == "speaking":
            activity = "speaking"
        elif state.stage in {"waiting", "answering"}:
            activity = "listening"
        else:
            activity = "thinking"
        return InterviewStatus(
            schema_version=1,
            interview_id=self.interview_id,
            sequence=self._sequence,
            revision=self._revision,
            phase=state.phase,
            elapsed_sec=state.active_elapsed_seconds,
            paused=state.paused,
            muted=state.muted,
            connected=not state.disconnected,
            activity=activity,
            avatar_mode="none",
            reason=state.end_reason,
        )

    def _spawn(self, operation: Callable[[], object]) -> None:
        async def run() -> None:
            try:
                result = operation()
                if asyncio.iscoroutine(result):
                    await result
            except asyncio.CancelledError:
                raise
            except Exception:
                pass

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _on_audio_started(self) -> None:
        state = self.coordinator.state
        if (
            not self._started
            and state.block == "open"
            and state.stage == "speaking"
            and state.output_kind == "main"
        ):
            self._started = True
            elapsed = self.coordinator.state.active_elapsed_seconds
            self._spawn(lambda: bounded(lambda: self.lifecycle.progress("started", elapsed), 31))
        self._spawn(self.publish_status)

    def _on_caption(self, turn: ConversationTurn) -> None:
        if self._observer is not None:
            try:
                self._observer.turn(turn)
            except Exception:
                pass  # Timing is optional; it never affects the interview.
        self._spawn(lambda: bounded(lambda: self.transport.caption(turn)))

    def _on_terminal(self, snapshot: TerminalSnapshot) -> None:
        if self._lease is not None:
            return
        snapshot = replace(snapshot, evaluator_inputs=self._evaluator_inputs)
        self._evaluator_inputs = None
        self._lease = PostInterviewLease(snapshot, self.clock)
        if self._consumer is None:
            self._lease.dispose()
        else:
            self._consumer_task = asyncio.create_task(consume_report(self._consumer, self._lease))

    async def publish_status(self) -> None:
        async with self._publishing:
            self._sequence += 1
            value = self.snapshot()
            if await bounded(lambda: self.transport.status(value)):
                self._last_status = self.clock.now()
        self._sync_input()

    async def publish_error(self, code: ErrorCode) -> None:
        self._sequence += 1
        value = InterviewError(
            schema_version=1,
            interview_id=self.interview_id,
            sequence=self._sequence,
            code=code,
            message=ERROR_MESSAGES[code],
        )
        await bounded(lambda: self.transport.error(value))

    def _sync_input(self) -> None:
        state = self.coordinator.state
        self.transport.input_enabled(
            state.end_reason is None
            and not state.paused
            and not state.disconnected
            and not state.muted
        )

    async def prepare(self) -> None:
        await self.coordinator.prepare()
        await self.publish_status()
        if self._runner is None:
            self._runner = asyncio.create_task(self.run())

    async def respond(self) -> TurnResult:
        result = await self.coordinator.respond()
        if result.code == "provider_failed":
            await self.publish_error("provider_error")
        await self.publish_status()
        return result

    async def record_answer(self, text: str) -> Transition:
        return await self.submit_spoken_answer(text)

    async def submit_spoken_answer(self, text: str) -> Transition:
        result = await self.coordinator.record_answer(text, typed=False)
        await self.publish_status()
        return result

    def _authorize(self, caller: str, interview_id: UUID) -> None:
        if caller != self.student_identity or interview_id != self.interview_id:
            raise ControlError("unauthorized")

    def _ack(self, request_id: UUID, code: AckCode) -> ControlAck:
        return ControlAck(
            schema_version=1,
            interview_id=self.interview_id,
            request_id=request_id,
            accepted=code in {"accepted", "duplicate"},
            code=code,
            status=self.snapshot(),
        )

    def _remember(self, request_id: UUID, signature: str, ack: ControlAck) -> ControlAck:
        self._recent[request_id] = (signature, ack)
        while len(self._recent) > 128:
            self._recent.popitem(last=False)
        return ack

    def _prior(self, request_id: UUID, signature: str) -> ControlAck | None:
        prior = self._recent.get(request_id)
        if prior is None:
            return None
        if prior[0] != signature:
            raise ControlError("invalid_message")
        return self._ack(request_id, "duplicate" if prior[1].accepted else prior[1].code)

    async def control(self, method: str, payload: str, caller_identity: str) -> ControlAck:
        if caller_identity != self.student_identity:
            raise ControlError("unauthorized")
        try:
            request = ControlRequest.from_json(payload, max_bytes=CONTROL_MAX_BYTES)
        except ValueError:
            raise ControlError("invalid_message") from None
        self._authorize(caller_identity, request.interview_id)
        if method not in {"mw.pause", "mw.resume", "mw.mute", "mw.unmute", "mw.end"}:
            raise ControlError("invalid_message")
        if request.confirmed != (method == "mw.end"):
            raise ControlError("invalid_message")
        signature = method + ":" + str(request.expected_revision) + ":" + str(request.confirmed)
        if (prior := self._prior(request.request_id, signature)) is not None:
            return prior
        current = self.snapshot()
        if current.reason is not None:
            code: AckCode = "ended"
        elif request.expected_revision != current.revision:
            code = "stale"
        elif self._busy and method != "mw.end":
            code = "busy"
        else:
            self._busy = True
            try:
                if method in {"mw.end", "mw.pause", "mw.mute"}:
                    self.transport.input_enabled(False)
                async with asyncio.timeout(10):
                    if method == "mw.end":
                        result = await self.coordinator.confirmed_end()
                    else:
                        kind = cast(ActionKind, method.removeprefix("mw."))
                        result = await self.coordinator.handle(Action(kind, source="student"))
                code = (
                    "accepted"
                    if result.accepted
                    else ("duplicate" if result.reason == "duplicate" else "invalid_state")
                )
            except TimeoutError:
                await self.provider_failure()
                code = "ended" if self.coordinator.state.end_reason is not None else "invalid_state"
            finally:
                self._busy = False
        await self.publish_status()
        return self._remember(request.request_id, signature, self._ack(request.request_id, code))

    async def typed(self, request: TypedInput, sender_identity: str) -> ControlAck:
        self._authorize(sender_identity, request.interview_id)
        signature = (
            "typed:"
            + str(request.expected_revision)
            + ":"
            + hashlib.sha256(request.text.encode("utf-8")).hexdigest()
        )
        if (prior := self._prior(request.request_id, signature)) is not None:
            return prior
        current = self.snapshot()
        code: AckCode
        if current.reason is not None:
            code = "ended"
        elif current.revision != request.expected_revision:
            code = "stale"
        elif self._busy or current.paused or not current.connected:
            code = "busy" if self._busy else "invalid_state"
        else:
            self._busy = True
            try:
                result = await self.coordinator.record_answer(request.text, typed=True)
                code = "accepted" if result.accepted else "invalid_state"
            finally:
                self._busy = False
            if result.accepted:

                async def reply() -> None:
                    try:
                        await self.respond()
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        await self.provider_failure()

                task = asyncio.create_task(reply())
                self._responses.add(task)
                task.add_done_callback(self._responses.discard)
        await self.publish_status()
        return self._remember(request.request_id, signature, self._ack(request.request_id, code))

    async def participant_disconnected(self, identity: str) -> None:
        if identity != self.student_identity or self.coordinator.state.end_reason is not None:
            return
        await self.coordinator.handle(Action("disconnect", source="system"))
        await self.publish_status()

    async def participant_connected(self, identity: str) -> None:
        if identity != self.student_identity:
            return
        if self.coordinator.state.end_reason is None:
            await self.coordinator.handle(Action("reconnect", source="system"))
        await self.publish_status()

    async def provider_failure(self) -> None:
        self.transport.input_enabled(False)
        if self.coordinator.state.end_reason is None:
            await self.coordinator.provider_failure()
        self._sync_input()
        await self.publish_error("provider_error")
        await self.publish_status()

    async def poll_once(self) -> None:
        previous = self._fingerprint
        if self.coordinator.state.end_reason is None and self.coordinator.ready:
            try:
                async with asyncio.timeout(10):
                    await self.coordinator.tick()
            except TimeoutError:
                await self.provider_failure()
        self._refresh_revision()
        if self._observer is not None:
            current = self.coordinator.state
            try:
                self._observer.suspended(current.paused or current.disconnected)
            except Exception:
                pass
        if self.clock.now() - self._last_status >= 5 or previous != self._fingerprint:
            await self.publish_status()
        if (
            self._started
            and self.coordinator.state.end_reason is None
            and self._terminal_post is None
            and self.clock.now() - self._last_progress >= 60
        ):
            elapsed = self.coordinator.state.active_elapsed_seconds
            self._spawn(lambda: bounded(lambda: self.lifecycle.progress("progress", elapsed), 31))
            self._last_progress = self.clock.now()
        if self._lease is not None and self._lease.poll() and self._consumer_task is not None:
            self._consumer_task.cancel()
            await asyncio.gather(self._consumer_task, return_exceptions=True)
            self._consumer_task = None
        state = self.coordinator.state
        if state.end_reason is not None:
            if self._terminal_post is None:

                async def post_end() -> None:
                    if self._started:
                        await bounded(
                            lambda: self.lifecycle.progress(
                                "progress", state.active_elapsed_seconds
                            ),
                            31,
                        )
                    await bounded(
                        lambda: self.lifecycle.end(
                            cast(EndReason, state.end_reason), state.error_code
                        ),
                        31,
                    )

                self._terminal_post = asyncio.create_task(post_end())
            # Cancellation must not let cleanup close the client before terminal delivery.
            cancelled = False
            while not self._terminal_post.done():
                try:
                    await asyncio.shield(self._terminal_post)
                except asyncio.CancelledError:
                    cancelled = True
            if cancelled:
                raise asyncio.CancelledError from None
            self._terminal_post.result()
        if self.closed and not self._disposed:
            self._disposed = True
            self._sync_input()
            self.transport.disposed()
        await asyncio.sleep(0)

    async def run(self) -> None:
        try:
            while not self._disposed:
                await self.poll_once()
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise
        except Exception:
            await self.provider_failure()

    async def aclose(self) -> None:
        # A setup original belongs to evaluation, never to the live coordinator.
        # Shutdown disposes it even if ending has not reached a terminal snapshot.
        self._evaluator_inputs = None
        if self._runner is not None and self._runner is not asyncio.current_task():
            self._runner.cancel()
            await asyncio.gather(self._runner, return_exceptions=True)
        if self.coordinator.state.end_reason is None:
            await self.provider_failure()
        await self.poll_once()
        if self._lease is not None:
            self._lease.dispose()
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            await asyncio.gather(self._consumer_task, return_exceptions=True)
        for task in tuple(self._responses):
            if task is not asyncio.current_task():
                task.cancel()
        if self._responses:
            await asyncio.gather(
                *(task for task in self._responses if task is not asyncio.current_task()),
                return_exceptions=True,
            )
        for task in tuple(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.coordinator.aclose()
        await bounded(self.transport.aclose)
        await bounded(self.lifecycle.aclose)
        self._recent.clear()
