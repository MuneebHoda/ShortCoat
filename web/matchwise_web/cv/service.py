"""Extraction/review ownership; production planning remains a separate issue."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Protocol
from uuid import UUID

from fastapi import Request
from matchwise_core.llm import GatewayError
from matchwise_core.llm.validation import readiness_issues
from matchwise_core.schemas.cv import (
    CvProcessingResult,
    CvSchemaError,
    LiveProjection,
    PlannerInput,
    PlannerOutput,
    ProcessingNotice,
    ProfileFacts,
    ReviewablePlannerOutput,
    SetupConfiguration,
)
from pydantic.alias_generators import to_camel

from .auth import authenticate
from .errors import CvError, fail_cv
from .ingestion import IngestedDocuments, read_documents
from .limits import MAX_TEXT_BYTES
from .parser import DocumentParser, Extraction
from .store import Reservation, SetupLease, SetupStore


class Planner(Protocol):
    async def plan(self, value: PlannerInput) -> PlannerOutput | CvProcessingResult: ...


@dataclass(frozen=True, slots=True, repr=False)
class OwnedSetup:
    """Evaluator originals and raw extraction never enter the live projection."""

    documents: IngestedDocuments
    cv: Extraction | None
    personal_statement: Extraction | None
    output: ReviewablePlannerOutput
    facts: ProfileFacts
    removed_ids: frozenset[str] = frozenset()
    configuration: SetupConfiguration | None = None
    review_delivered: bool = False
    incomplete: bool = False
    notices: tuple[ProcessingNotice, ...] = ()

    def live(self) -> LiveProjection:
        return self.facts.project(tuple(sorted(self.removed_ids)), self.output)

    def can_start(self) -> bool:
        return not self.incomplete and not readiness_issues(self.live(), self.configuration)

    def review(self, identifier: UUID) -> dict[str, object]:
        projection = self.live()
        suppressed = self.facts.suppressed_fact_ids(tuple(sorted(self.removed_ids)), self.output)
        positions: dict[tuple[str | int, ...], int] = {}
        facts: list[dict[str, object]] = []
        for entry in self.facts.entries:
            if entry.id in suppressed:
                continue
            path = entry.path
            if isinstance(path[-1], int):
                prefix = path[:-1]
                index = positions.get(prefix, 0)
                positions[prefix] = index + 1
                path = (*prefix, index)
            facts.append(
                {
                    "id": entry.id,
                    "path": [to_camel(part) if isinstance(part, str) else part for part in path],
                }
            )
        return {
            "processingOutcome": (
                None
                if projection.cv_profile is None
                else "COMPLETE"
                if self.can_start()
                else "PARTIAL"
            ),
            "interviewReady": self.can_start(),
            "notices": list(
                dict.fromkeys((*self.notices, *readiness_issues(projection, self.configuration)))
            ),
            "setupId": str(identifier),
            "cvProfile": (
                projection.public_profile.model_dump(mode="json", by_alias=True)
                if projection.public_profile is not None
                else None
            ),
            "facts": facts,
            "removedFactIds": sorted(self.removed_ids),
            "extraction": {
                name: {
                    "format": value.format,
                    "outcome": value.outcome,
                    "pageCount": value.page_count,
                }
                for name, value in (("cv", self.cv), ("personalStatement", self.personal_statement))
                if value is not None
            },
        }


class CvService:
    def __init__(
        self,
        planner: Planner | None = None,
        *,
        parser: DocumentParser | None = None,
        store: SetupStore[OwnedSetup] | None = None,
    ) -> None:
        self.planner = planner
        self.parser = parser if parser is not None else DocumentParser()
        self.store = store if store is not None else SetupStore()
        self._active: set[asyncio.Task[object]] = set()
        self._closed = False
        self._close_task: asyncio.Task[None] | None = None

    def __repr__(self) -> str:
        return "<CvService>"

    async def parse(self, request: Request) -> tuple[dict[str, object], Reservation]:
        binding = await authenticate(request)
        if request.url.query:
            fail_cv("invalid_request")
        if self._closed:
            fail_cv("unavailable")
        reservation = self.store.begin(binding)
        task = asyncio.current_task()
        if task is not None:
            self._active.add(task)
        failure: str | None = None
        cancelled = False
        documents: IngestedDocuments | None = None
        cv: Extraction | None = None
        statement: Extraction | None = None
        source: PlannerInput | None = None
        output: ReviewablePlannerOutput | None = None
        processing: CvProcessingResult | None = None
        planned: PlannerOutput | CvProcessingResult | None = None
        facts: ProfileFacts | None = None
        owned: OwnedSetup | None = None
        try:
            documents = await read_documents(request)
            cv = (
                await self.parser.extract(documents.cv.data, documents.cv.format)
                if documents.cv is not None
                else None
            )
            statement = (
                await self.parser.extract(
                    documents.personal_statement.data, documents.personal_statement.format
                )
                if documents.personal_statement is not None
                else None
            )
            if any(
                value is not None and value.outcome == "insufficient_text"
                for value in (cv, statement)
            ):
                fail_cv("insufficient_text")
            source = PlannerInput(
                cv_text=cv.text if cv is not None else None,
                personal_statement_text=(
                    statement.text if statement is not None else documents.personal_statement_text
                ),
                configuration=documents.configuration,
            )
            if source.cv_text is None and source.personal_statement_text is None:
                output = PlannerOutput(cv_profile=None)
            else:
                if self.planner is None:
                    fail_cv("planner_disabled")
                try:
                    async with asyncio.timeout(10):
                        planned = await self.planner.plan(source)
                        if isinstance(planned, CvProcessingResult):
                            processing = CvProcessingResult(
                                planned.output, planned.outcome, planned.notices
                            )
                            output = processing.output
                        else:
                            output = PlannerOutput.parse(planned)
                except GatewayError as error:
                    fail_cv(
                        {
                            "timeout": "planner_timeout",
                            "invalid_output": "invalid_profile",
                        }.get(error.code, "planner_failed")
                    )
                except TimeoutError:
                    fail_cv("planner_timeout")
                except CvSchemaError:
                    fail_cv("invalid_profile")
                except Exception:
                    fail_cv("planner_failed")
                if output.cv_profile is None:
                    fail_cv("invalid_profile")
            facts = ProfileFacts.build(output.cv_profile, reservation.id)
            owned = OwnedSetup(
                documents,
                cv,
                statement,
                output,
                facts,
                configuration=documents.configuration,
                incomplete=processing is not None and processing.outcome == "PARTIAL",
                notices=processing.notices if processing is not None else (),
            )
            size = sum(
                len(value.data)
                for value in (documents.cv, documents.personal_statement)
                if value is not None
            )
            size += (
                sum(
                    len(value.encode("utf-8"))
                    for value in (
                        source.cv_text or "",
                        source.personal_statement_text or "",
                        output.model_dump_json(),
                    )
                )
                + MAX_TEXT_BYTES
            )  # Reserve bounded profile/model/removal bookkeeping overhead.
            self.store.commit(reservation, owned, size)
            result = owned.review(reservation.id)
        except asyncio.CancelledError:
            self.store.abort(reservation)
            cancelled = True
        except CvError as error:
            failure = error.code
        except CvSchemaError:
            failure = "invalid_profile"
        except Exception:
            failure = "unavailable"
        finally:
            processing = None
            planned = None
            self.store.finish(reservation)
            if task is not None:
                self._active.discard(task)
            documents = None
            cv = None
            statement = None
            source = None
            output = None
            facts = None
            owned = None
        if cancelled:
            raise asyncio.CancelledError from None
        if failure is not None:
            self.store.abort(reservation)
            fail_cv(failure)
        return result, reservation

    def delivered(self, reservation: Reservation) -> None:
        """Only completed review delivery can become an interview-start snapshot."""
        try:
            self.store.update(
                reservation.binding,
                reservation.id,
                lambda value: replace(value, review_delivered=True),
            )
        except CvError:
            # Expired, logged-out or superseded state cannot be restored by delivery.
            pass

    async def review(self, request: Request, identifier: UUID) -> dict[str, object]:
        binding = await authenticate(request)
        return self.store.read(binding, identifier).review(identifier)

    async def remove(
        self, request: Request, identifier: UUID, fact_ids: tuple[str, ...]
    ) -> dict[str, object]:
        binding = await authenticate(request)

        def removed(value: OwnedSetup) -> OwnedSetup:
            if not set(fact_ids) <= value.facts.fact_ids or len(set(fact_ids)) != len(fact_ids):
                fail_cv("invalid_profile")
            changed = replace(value, removed_ids=value.removed_ids.union(fact_ids))
            changed.live()  # Validate the whole dependent projection before replacement.
            return changed

        return self.store.update(binding, identifier, removed).review(identifier)

    async def discard(self, request: Request, identifier: UUID) -> None:
        binding = await authenticate(request)
        self.store.discard_setup(binding, identifier)

    @asynccontextmanager
    async def claim(
        self, request: Request, identifier: UUID
    ) -> AsyncIterator[SetupLease[OwnedSetup]]:
        """#29's authenticated one-time move; #31/evaluator composition stays separate."""
        binding = await authenticate(request)
        with self.store.claim(binding, identifier) as lease:
            try:
                async with asyncio.timeout(lease.remaining_seconds):
                    yield lease
            except TimeoutError:
                fail_cv("expired")

    def discard_session(self, session_key: str) -> None:
        self.store.discard_session(session_key)

    async def maintain(self) -> None:
        while not self._closed:
            self.store.expire()
            await asyncio.sleep(1)

    async def aclose(self) -> None:
        self._closed = True
        if self._close_task is None:
            caller = asyncio.current_task()

            async def close() -> None:
                pending = tuple(task for task in self._active if task is not caller)
                for task in pending:
                    task.cancel()
                try:
                    await asyncio.gather(*pending, return_exceptions=True)
                finally:
                    self.store.clear()

            self._close_task = asyncio.create_task(close())
        cancelled = False
        while not self._close_task.done():
            try:
                await asyncio.shield(self._close_task)
            except asyncio.CancelledError:
                cancelled = True
        self._close_task.result()
        if cancelled:
            raise asyncio.CancelledError from None
