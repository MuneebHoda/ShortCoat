"""Callable evaluation integration; report transport/ACK and live wiring remain separate."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from typing import Literal

from matchwise_core.metrics.delivery import DeliveryMetrics
from matchwise_core.report.base import invalid
from matchwise_core.report.context import (
    MAX_FACTS,
    AnswerSegment,
    AskedItem,
    CameraSupport,
    DeliverySupport,
    ReportContext,
    SourceFact,
)
from matchwise_core.report.evaluation import EvaluationResult, ReportEvaluator
from matchwise_core.report.prompts import EvaluatorPrompts

from .interview import TerminalSnapshot
from .lifecycle import PostInterviewLease
from .prompts import ConversationTurn


def _v2_segments(
    snapshot: TerminalSnapshot, prompts: EvaluatorPrompts, asked: set[str]
) -> tuple[AnswerSegment, ...]:
    """Validate question/answer linkage before entering the unchanged report boundary."""
    bank = {
        q.id: (q.stem, *q.alt_stems)
        for q in prompts.specialty.questions.questions
        if q.delivery == "scripted"
    }
    bank.update({q.id: (q.stem,) for q in prompts.core.optional_items.items})
    questions: dict[int, ConversationTurn] = {}
    answered: set[int] = set()
    answer_indices: set[int] = set()
    current_item: str | None = None
    current_turn: int | None = None
    confirmed: set[str] = set()
    segments: list[AnswerSegment] = []
    for index, turn in enumerate(snapshot.history):
        if type(turn) is not ConversationTurn:
            invalid()
        token = turn.question_turn
        if turn.role == "assistant":
            if turn.question_kind is None:
                continue  # Fixed controls and politeness are not question evidence.
            item = turn.question_item
            if token is None or token in questions or item is None:
                invalid()
            if turn.question_kind in ("follow_up", "repeat", "nudge"):
                if item != current_item:
                    invalid()
            elif turn.question_kind == "main":
                current_item = item
            else:
                invalid()
            if turn.question_kind != "nudge":
                current_turn = token
            questions[token] = turn
            if turn.callback_source is not None:
                source = turn.callback_source
                if (
                    type(source) is not tuple
                    or len(source) != 4
                    or any(type(source[n]) is not int for n in (0, 2, 3))
                    or not 0 <= source[0] < index
                ):
                    invalid()
                original = snapshot.history[source[0]]
                if (
                    original.role != "user"
                    or original.item_id != source[1]
                    or not 0 <= source[2] < source[3] <= len(original.text)
                    or source[3] - source[2] > 500
                    or source[0] not in answer_indices
                ):
                    invalid()
            if turn.playback == "unknown":
                if turn.text or turn.item_id is not None:
                    invalid()
                continue
            if (
                turn.item_id != item
                or item not in asked
                or not turn.approved_question
                or not turn.text.endswith(turn.approved_question)
            ):
                invalid()
            if turn.question_kind in ("main", "repeat") and item in bank:
                if turn.approved_question not in bank[item]:
                    invalid()
            confirmed.add(item)
        else:
            if token is None or token != current_turn or token in answered:
                invalid()
            question = questions.get(token)
            if question is None or turn.question_item != question.question_item:
                invalid()
            if turn.item_id not in (None, question.question_item):
                invalid()
            answered.add(token)
            # Unknown interrupted delivery cannot establish what was answered.
            if question.playback != "complete" or turn.item_id not in asked:
                continue
            answer_indices.add(index)
        if turn.item_id in asked and turn.text.strip():
            segments.append(
                AnswerSegment(
                    id=f"turn_{index}",
                    item_id=turn.item_id,
                    role=turn.role,
                    text=turn.text,
                    typed=turn.typed,
                )
            )
    if not asked <= confirmed:
        invalid()
    return tuple(segments)


def context_from_snapshot(
    snapshot: TerminalSnapshot,
    prompts: EvaluatorPrompts,
    *,
    delivery_support: tuple[DeliverySupport, ...] = (),
    camera_support: tuple[CameraSupport, ...] = (),
) -> ReportContext:
    """Use only code-authorized asked IDs and finalized history, never a drawn-only item."""
    failed = False
    result = None
    try:
        items: list[AskedItem] = []
        bank = {question.id: question for question in prompts.specialty.questions.questions}
        optional = {item.id: item for item in prompts.core.optional_items.items}
        application = {item.id: item for item in snapshot.application_items}
        applicant_questions = {item.id for item in snapshot.plan.applicant_questions}
        for identifier in snapshot.state.asked_item_ids:
            if identifier in bank:
                question = bank[identifier]
                items.append(
                    AskedItem(
                        id=identifier,
                        scored_as=(question.domain,),
                        behavioral=question.type == "B",
                        applicant_question=identifier in applicant_questions,
                    )
                )
            elif identifier in optional:
                items.append(AskedItem(id=identifier, scored_as=optional[identifier].scored_as))
            elif identifier in application:
                items.append(AskedItem(id=identifier, scored_as=application[identifier].domains))
            else:
                invalid()
        asked = {item.id for item in items}
        # ConversationTurn is recorded only for final student turns. Exclude unbound
        # greetings/closing and any non-asked IDs, keeping stable positional IDs.
        segments = (
            _v2_segments(snapshot, prompts, asked)
            if snapshot.state.conversation_version == "v2"
            else tuple(
                AnswerSegment(
                    id=f"turn_{index}",
                    item_id=turn.item_id,
                    role=turn.role,
                    text=turn.text,
                    typed=turn.typed,
                )
                for index, turn in enumerate(snapshot.history)
                if turn.item_id in asked and turn.text.strip()
            )
        )
        facts: list[SourceFact] = []
        documents = snapshot.evaluator_inputs
        if documents is not None:
            sources: tuple[tuple[Literal["cv", "personal_statement"], str | None], ...] = (
                ("cv", documents.cv_text),
                ("personal_statement", documents.personal_statement_text),
            )
            for source, document in sources:
                for index, clause in enumerate(re.split(r"(?<=[.!?])\s+|[\r\n]+", document or "")):
                    clause = clause.strip()
                    if clause and len(clause) <= 4000 and len(facts) < MAX_FACTS:
                        facts.append(
                            SourceFact(source=source, ref=f"{source}_{index}", text=clause)
                        )
        result = ReportContext(
            items=tuple(items),
            segments=segments,
            domains=prompts.specialty.domains,
            documents=documents,
            facts=tuple(facts),
            partial=snapshot.state.end_reason != "completed",
            delivery_support=delivery_support,
            camera_support=camera_support,
        )
        prompts.check(result, snapshot.application_items)
    except Exception:
        failed = True
    finally:
        snapshot = None  # type: ignore[assignment]
    if failed:
        items, segments, facts = [], (), []
        documents = result = None
        invalid()
    assert result is not None
    return result


class EvaluationConsumer:
    """Inject into create_bound_runtime(report_consumer=...). No implicit live calls.

    The owner supplies an absolute generation deadline and a next-stage callable.
    #39 owns recipient/ACK handling and calls lease.begin_delivery() at handover.
    Existing runtime cancellation cancels this task and all evaluator workers.
    """

    def __init__(
        self,
        evaluator: ReportEvaluator,
        *,
        deadline: Callable[[], float],
        receive: Callable[[EvaluationResult, PostInterviewLease], Awaitable[None]],
        delivery: Callable[[TerminalSnapshot], DeliveryMetrics | None] | None = None,
    ) -> None:
        self._evaluator = evaluator
        self._deadline = deadline
        self._receive = receive
        self._delivery = delivery

    async def consume(self, lease: PostInterviewLease) -> None:
        snapshot = lease.snapshot
        context = result = metrics = None
        try:
            if snapshot is None or lease.poll():
                return
            context = context_from_snapshot(snapshot, self._evaluator.prompts)
            metrics = self._delivery(snapshot) if self._delivery is not None else None
            application, notes = snapshot.application_items, snapshot.context.program_notes
            snapshot = None
            result = await self._evaluator.evaluate(
                context,
                deadline=self._deadline(),
                application=application,
                program_notes=notes,
                delivery=metrics,
            )
            context = metrics = None
            application, notes = (), ""
            if not lease.poll():
                await self._receive(result, lease)
        except asyncio.CancelledError:
            raise asyncio.CancelledError from None
        finally:
            snapshot = context = result = metrics = None
            application, notes = (), ""
            lease.dispose()
