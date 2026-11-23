"""Bounded destructive context transfer; no replay or persistence."""

import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from matchwise_core.interview_contracts import TICKET_TTL_SECONDS, EvaluatorInputs, LiveContext
from matchwise_core.selection import NaturalItem, SelectionResult

from .ports import InterviewError


@dataclass(frozen=True, slots=True, repr=False)
class PreparedContext:
    interview_id: UUID
    instruction_version: str
    target_minutes: Literal[15, 30]
    selection: SelectionResult
    context: LiveContext
    application_items: tuple[NaturalItem, ...]
    red_flag_id: str | None
    evaluator_inputs: EvaluatorInputs | None = None
    session_key: str | None = None
    red_flag_wording: str | None = None
    previous_item_ids: tuple[str, ...] = ()


@dataclass(slots=True, repr=False)
class _Entry:
    ticket: str
    context: PreparedContext
    expires_at: float


class TicketStore:
    def __init__(self, clock: Callable[[], float], capacity: int) -> None:
        if capacity < 1:
            raise ValueError("invalid ticket capacity")
        self._clock = clock
        self._capacity = capacity
        self._entries: dict[UUID, _Entry] = {}

    def put(self, context: PreparedContext) -> str:
        if len(self._entries) >= self._capacity or context.interview_id in self._entries:
            raise InterviewError("capacity_unavailable")
        ticket = secrets.token_urlsafe(32)
        self._entries[context.interview_id] = _Entry(
            ticket, context, self._clock() + TICKET_TTL_SECONDS
        )
        return ticket

    def valid(self, interview_id: UUID, ticket: str) -> bool:
        entry = self._entries.get(interview_id)
        return bool(
            entry is not None
            and self._clock() < entry.expires_at
            and hmac.compare_digest(entry.ticket, ticket)
        )

    def take(self, interview_id: UUID, ticket: str) -> PreparedContext:
        # No await occurs between validation and removal.
        if not self.valid(interview_id, ticket):
            raise InterviewError("context_unavailable")
        return self._entries.pop(interview_id).context

    def peek(self, interview_id: UUID, ticket: str) -> PreparedContext:
        if not self.valid(interview_id, ticket):
            raise InterviewError("context_unavailable")
        return self._entries[interview_id].context

    def discard_session(self, session_key: str) -> tuple[UUID, ...]:
        identifiers = tuple(
            identifier
            for identifier, entry in self._entries.items()
            if entry.context.session_key == session_key
        )
        for identifier in identifiers:
            self.discard(identifier)
        return identifiers

    def discard(self, interview_id: UUID) -> bool:
        return self._entries.pop(interview_id, None) is not None

    def expired(self) -> tuple[UUID, ...]:
        now = self._clock()
        result = tuple(key for key, entry in self._entries.items() if now >= entry.expires_at)
        for key in result:
            self.discard(key)
        return result

    def clear(self) -> tuple[UUID, ...]:
        keys = tuple(self._entries)
        self._entries.clear()
        return keys
