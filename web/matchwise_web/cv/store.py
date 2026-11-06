"""Bounded process-local setup ownership, with no await inside a state transition."""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import RLock
from uuid import UUID, uuid4

from matchwise_core.interview_contracts import SETUP_TTL_SECONDS

from .auth import SessionBinding
from .errors import fail_cv
from .limits import MAX_ACTIVE_UPLOADS, MAX_PRIVATE_BYTES, MAX_SETUPS


@dataclass(frozen=True, slots=True, repr=False)
class Reservation:
    id: UUID
    binding: SessionBinding
    created_at: float


@dataclass(slots=True, repr=False)
class _Entry[T]:
    reservation: Reservation
    value: T
    size: int


class SetupLease[T]:
    """A consumer owns this lease only within its bounded context manager."""

    def __init__(self, value: T, deadline: float, clock: Callable[[], float]) -> None:
        self._value: T | None = value
        self._deadline = deadline
        self._clock = clock

    def __repr__(self) -> str:
        return "<SetupLease>"

    @property
    def closed(self) -> bool:
        if self._clock() >= self._deadline:
            self.close()
        return self._value is None

    @property
    def remaining_seconds(self) -> float:
        return max(0.0, self._deadline - self._clock())

    @property
    def value(self) -> T:
        if self.closed or self._value is None:
            fail_cv("expired")
        return self._value

    def close(self) -> None:
        self._value = None


class SetupStore[T]:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = RLock()
        self._entries: dict[UUID, _Entry[T]] = {}
        self._current: dict[SessionBinding, Reservation] = {}
        self._active: set[UUID] = set()
        self._leases: dict[SetupLease[T], tuple[SessionBinding, int]] = {}

    def __repr__(self) -> str:
        return "<SetupStore>"

    def _expire(self) -> None:
        now = self._clock()
        expired = tuple(
            value for value in self._current.values() if now >= value.created_at + SETUP_TTL_SECONDS
        )
        for value in expired:
            self._entries.pop(value.id, None)
            self._current.pop(value.binding, None)
        for lease in tuple(self._leases):
            if lease.closed:
                self._leases.pop(lease)

    def expire(self) -> None:
        with self._lock:
            self._expire()

    def begin(self, binding: SessionBinding) -> Reservation:
        with self._lock:
            self._expire()
            if len(self._active) >= MAX_ACTIVE_UPLOADS:
                fail_cv("busy")
            if (
                binding not in self._current
                and len(self._current) + len(self._leases) >= MAX_SETUPS
            ):
                fail_cv("busy")
            previous = self._current.pop(binding, None)
            if previous is not None:
                self._entries.pop(previous.id, None)
            reservation = Reservation(uuid4(), binding, self._clock())
            self._active.add(reservation.id)
            self._current[binding] = reservation
            return reservation

    def commit(self, reservation: Reservation, value: T, size: int) -> None:
        with self._lock:
            self._expire()
            if self._current.get(reservation.binding) != reservation:
                fail_cv("expired")
            if type(size) is not int or size < 0:
                fail_cv("unavailable")
            retained = sum(entry.size for entry in self._entries.values())
            retained += sum(size for _binding, size in self._leases.values())
            if retained + size > MAX_PRIVATE_BYTES:
                fail_cv("busy")
            self._entries[reservation.id] = _Entry(reservation, value, size)

    def finish(self, reservation: Reservation) -> None:
        with self._lock:
            self._active.discard(reservation.id)
            if (
                reservation.id not in self._entries
                and self._current.get(reservation.binding) == reservation
            ):
                self._current.pop(reservation.binding, None)

    def read(self, binding: SessionBinding, identifier: UUID) -> T:
        with self._lock:
            self._expire()
            entry = self._entries.get(identifier)
            if entry is None or entry.reservation.binding != binding:
                fail_cv("not_found")
            return entry.value

    def update(self, binding: SessionBinding, identifier: UUID, operation: Callable[[T], T]) -> T:
        with self._lock:
            value = self.read(binding, identifier)
            changed = operation(value)
            self._entries[identifier].value = changed
            return changed

    def abort(self, reservation: Reservation) -> None:
        with self._lock:
            self._entries.pop(reservation.id, None)
            if self._current.get(reservation.binding) == reservation:
                self._current.pop(reservation.binding, None)

    @contextmanager
    def claim(self, binding: SessionBinding, identifier: UUID) -> Iterator[SetupLease[T]]:
        with self._lock:
            self.read(binding, identifier)
            entry = self._entries.pop(identifier)
            self._current.pop(binding, None)
            lease = SetupLease(
                entry.value, entry.reservation.created_at + SETUP_TTL_SECONDS, self._clock
            )
            self._leases[lease] = (binding, entry.size)
            del entry
        try:
            yield lease
        finally:
            lease.close()
            with self._lock:
                self._leases.pop(lease, None)

    def discard(self, binding: SessionBinding) -> None:
        with self._lock:
            reservation = self._current.pop(binding, None)
            if reservation is not None:
                self._entries.pop(reservation.id, None)

    def discard_setup(self, binding: SessionBinding, identifier: UUID) -> None:
        """A delayed browser cleanup must never discard a replacement or claimed lease."""
        with self._lock:
            self._expire()
            reservation = self._current.get(binding)
            if reservation is not None and reservation.id == identifier:
                self._current.pop(binding)
                self._entries.pop(identifier, None)

    def discard_session(self, session_key: str) -> None:
        with self._lock:
            for binding in tuple(self._current):
                if binding.session_key == session_key:
                    self.discard(binding)
            for lease, (binding, _size) in tuple(self._leases.items()):
                if binding.session_key == session_key:
                    lease.close()
                    self._leases.pop(lease, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._current.clear()
            for lease in self._leases:
                lease.close()
            self._leases.clear()
