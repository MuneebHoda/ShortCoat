"""Memory ownership after interview ending; report implementation belongs elsewhere."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from .interview import TerminalSnapshot
from .state import Clock


class ReportConsumer(Protocol):
    async def consume(self, lease: "PostInterviewLease") -> None: ...


class PostInterviewLease:
    def __init__(self, snapshot: TerminalSnapshot, clock: Clock) -> None:
        self._snapshot: TerminalSnapshot | None = snapshot
        self._clock = clock
        self._delivery_started: float | None = None
        self._closed = False

    @property
    def snapshot(self) -> TerminalSnapshot | None:
        return self._snapshot

    @property
    def closed(self) -> bool:
        return self._closed

    def begin_delivery(self) -> None:
        if self._closed:
            raise RuntimeError("report_lifecycle: closed")
        if self._delivery_started is None:
            self._delivery_started = self._clock.now()

    def poll(self) -> bool:
        # The approved 180 seconds begins at report handover, not generation.
        if self._delivery_started is not None and self._clock.now() - self._delivery_started >= 180:
            self.dispose()
        return self._closed

    def dispose(self) -> None:
        self._snapshot = None
        self._closed = True


async def consume_report(consumer: ReportConsumer, lease: PostInterviewLease) -> None:
    try:
        await consumer.consume(lease)
    except asyncio.CancelledError:
        raise
    except Exception:
        # Private evaluation errors never escape into task/SDK logging.
        pass
    finally:
        lease.dispose()


async def bounded(operation: Callable[[], Awaitable[None]], seconds: float = 10.0) -> bool:
    try:
        async with asyncio.timeout(seconds):
            await operation()
        return True
    except asyncio.CancelledError:
        raise
    except Exception:
        return False
