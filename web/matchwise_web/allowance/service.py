"""Async AllowancePort adapter; PostgreSQL owns every accounting decision."""

import asyncio
from collections.abc import Callable
from uuid import UUID

from matchwise_core.interview_contracts import EndRequest, ProgressRequest
from sqlalchemy import Engine

from ..config import WebSettings
from ..db import create_metadata_engine
from ..interview.ports import InterviewError, InterviewRecord
from .contracts import AdmissionStatus, AllowanceStatus
from .errors import fail_allowance
from .store import AllowanceStore


async def _join[T](task: asyncio.Task[T]) -> T:
    """Do not let cancellation outlive a SQL commit and race start cleanup."""
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled():
            task.exception()
        raise asyncio.CancelledError from None


class AllowanceService:
    def __init__(self, store: AllowanceStore, *, owned_engine: Engine | None = None) -> None:
        self.store = store
        self._owned_engine = owned_engine
        self._pending: set[asyncio.Task[object]] = set()
        self._activated = asyncio.Event()
        self._closed = False
        self._close_task: asyncio.Task[None] | None = None

    @classmethod
    def from_settings(cls, settings: WebSettings) -> "AllowanceService | None":
        if settings.database_url is None:
            return None
        engine: Engine | None = None
        failed = False
        try:
            engine = create_metadata_engine(settings.database_url)
            result = cls(
                AllowanceStore(engine, capacity=settings.max_concurrent_interviews),
                owned_engine=engine,
            )
        except Exception:
            failed = True
        if failed:
            if engine is not None:
                engine.dispose()
            return None
        return result

    async def _call[T](self, operation: Callable[[], T]) -> T:
        if self._closed:
            fail_allowance("unavailable")
        # A cancelled first reservation can still commit; maintenance must not
        # depend on its caller receiving success (or cleanup reaching the DB).
        self._activated.set()
        task = asyncio.create_task(asyncio.to_thread(operation))
        self._pending.add(task)
        failure: str | None = None
        try:
            result = await _join(task)
        except InterviewError as error:
            failure = error.code
        except Exception:
            failure = "unavailable"
        finally:
            self._pending.discard(task)
        if failure is not None:
            fail_allowance(failure)
        return result

    async def read(self, owner_id: str) -> AllowanceStatus:
        return await self._call(lambda: self.store.read(owner_id))

    async def issue_grant(self, request_id: UUID, recipient_hash: str, actor_id: str) -> None:
        await self._call(lambda: self.store.issue_grant(request_id, recipient_hash, actor_id))

    async def admission(self) -> AdmissionStatus:
        return await self._call(self.store.admission)

    async def locked_admission(self) -> AdmissionStatus:
        return await self._call(self.store.locked_admission)

    async def set_admission(self, paused: bool) -> AdmissionStatus:
        """Callers must already have verified the current admin policy (#109)."""
        return await self._call(lambda: self.store.set_admission(paused))

    async def reserve(self, record: InterviewRecord) -> None:
        await self._call(lambda: self.store.reserve(record))

    async def get(self, interview_id: UUID) -> InterviewRecord | None:
        return await self._call(lambda: self.store.get(interview_id))

    async def previous_item_ids(self, owner_id: str) -> tuple[str, ...]:
        return await self._call(lambda: self.store.previous_item_ids(owner_id))

    async def selected(self, interview_id: UUID, item_ids: tuple[str, ...]) -> None:
        await self._call(lambda: self.store.selected(interview_id, item_ids))

    async def dispatched(self, interview_id: UUID, dispatch_id: str) -> None:
        await self._call(lambda: self.store.dispatched(interview_id, dispatch_id))

    async def bind_job(self, interview_id: UUID, job_id: str) -> None:
        await self._call(lambda: self.store.bind_job(interview_id, job_id))

    async def progress(self, interview_id: UUID, value: ProgressRequest) -> None:
        await self._call(lambda: self.store.progress(interview_id, value))

    async def end(self, interview_id: UUID, value: EndRequest) -> None:
        await self._call(lambda: self.store.end(interview_id, value))

    async def abort(self, interview_id: UUID, code: str) -> None:
        await self._call(lambda: self.store.abort(interview_id, code))

    async def client_end(self, interview_id: UUID) -> None:
        await self._call(lambda: self.store.client_end(interview_id))

    async def report_unavailable(self, interview_id: UUID, job_id: str) -> None:
        await self._call(lambda: self.store.report_unavailable(interview_id, job_id))

    async def reap(self) -> int:
        return await self._call(self.store.reap)

    async def maintain(self) -> None:
        # Construction/startup never contacts a configured database. First use
        # sweeps synchronously; thereafter this task also reaps idle reservations.
        await self._activated.wait()
        while not self._closed:
            try:
                await self.reap()
            except InterviewError:
                pass  # Next request/poll retries; failures never grant capacity.
            await asyncio.sleep(1)

    async def aclose(self) -> None:
        if self._close_task is None:
            self._closed = True

            async def close() -> None:
                await asyncio.gather(*tuple(self._pending), return_exceptions=True)
                if self._owned_engine is not None:
                    await asyncio.to_thread(self._owned_engine.dispose)

            self._close_task = asyncio.create_task(close())
        await _join(self._close_task)
