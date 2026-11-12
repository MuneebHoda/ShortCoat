"""Private service ownership with real JSON ingestion and explicit synthetic identity.

Actual PostgreSQL authentication and HTTP upload processing have their own suite;
these units isolate cancellation, replacement and one-time downstream ownership.
"""

import asyncio
import json
from typing import NoReturn
from uuid import UUID, uuid4

import pytest
from cv_service_fixtures import RAW_CANARY, MockPlanner, planned
from fastapi import Request
from matchwise_core.schemas.cv import PlannerInput, PlannerOutput
from matchwise_web.cv import service as cv_service
from matchwise_web.cv.auth import SessionBinding
from matchwise_web.cv.errors import CvError
from matchwise_web.cv.routes import _ReviewResponse
from matchwise_web.cv.service import CvService, OwnedSetup
from matchwise_web.cv.store import SetupLease
from starlette.types import Message, Scope


@pytest.fixture
def identity(monkeypatch: pytest.MonkeyPatch) -> SessionBinding:
    owner = SessionBinding(str(uuid4()), uuid4().hex * 2)

    async def authenticate(_request: Request) -> SessionBinding:
        await asyncio.sleep(0)
        return owner

    monkeypatch.setattr(cv_service, "authenticate", authenticate)
    return owner


def request(text: str = RAW_CANARY) -> Request:
    body = json.dumps({"personalStatementText": text}).encode()
    sent = False

    async def receive() -> Message:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/cv/parse",
        "query_string": b"",
        "scheme": "https",
        "server": ("synthetic.test", 443),
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
    }
    return Request(scope, receive)


def empty(service: CvService) -> None:
    assert not service.store._entries
    assert not service.store._current
    assert not service.store._active
    assert not service._active


def cleared_parse_frames(error: BaseException) -> None:
    traceback = error.__traceback__
    checked = False
    while traceback is not None:
        frame = traceback.tb_frame
        if frame.f_code.co_name == "parse" and frame.f_globals.get("__name__") == (
            "matchwise_web.cv.service"
        ):
            cleared = all(
                frame.f_locals.get(name) is None
                for name in ("documents", "cv", "statement", "source", "output", "facts", "owned")
            )
            assert cleared
            checked = True
        traceback = traceback.tb_next
    assert checked


@pytest.mark.parametrize("failure", ["provider", "invalid_profile"])
def test_failed_planner_clears_setup_and_private_traceback_references(
    identity: SessionBinding, failure: str, caplog: pytest.LogCaptureFixture
) -> None:
    class FailingPlanner:
        async def plan(self, _value: PlannerInput) -> PlannerOutput:
            if failure == "provider":
                raise RuntimeError(RAW_CANARY)
            return planned().model_copy(update={"excluded_identifiers": ("Spanish",)})

    async def scenario() -> None:
        service = CvService(FailingPlanner())
        with pytest.raises(CvError) as caught:
            await service.parse(request())
        assert caught.value.code == (
            "planner_failed" if failure == "provider" else "invalid_profile"
        )
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        assert RAW_CANARY not in str(caught.value)
        cleared_parse_frames(caught.value)
        empty(service)
        await service.aclose()

    asyncio.run(scenario())
    assert RAW_CANARY not in caplog.text


def test_cancelled_planning_drops_partial_setup_and_private_frame_references(
    identity: SessionBinding,
) -> None:
    async def scenario() -> None:
        entered = asyncio.Event()

        class WaitingPlanner:
            async def plan(self, _value: PlannerInput) -> PlannerOutput:
                entered.set()
                await asyncio.Event().wait()
                return planned()

        service = CvService(WaitingPlanner())
        pending = asyncio.create_task(service.parse(request()))
        await asyncio.wait_for(entered.wait(), timeout=2)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError) as caught:
            await pending
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        cleared_parse_frames(caught.value)
        empty(service)
        await service.aclose()

    asyncio.run(scenario())


def test_superseded_inflight_upload_cannot_overwrite_the_new_generation(
    identity: SessionBinding,
) -> None:
    async def scenario() -> None:
        first_entered, release = asyncio.Event(), asyncio.Event()

        class SequencedPlanner:
            calls = 0

            async def plan(self, _value: PlannerInput) -> PlannerOutput:
                self.calls += 1
                if self.calls == 1:
                    first_entered.set()
                    await release.wait()
                return planned()

        service = CvService(SequencedPlanner())
        first = asyncio.create_task(service.parse(request(RAW_CANARY + " First generation.")))
        await asyncio.wait_for(first_entered.wait(), timeout=2)
        _review, newest = await service.parse(request(RAW_CANARY + " Replacement generation."))
        release.set()
        with pytest.raises(CvError, match="expired"):
            await first
        current = service.store.read(identity, newest.id)
        assert current.documents.personal_statement_text == RAW_CANARY + " Replacement generation."
        assert len(service.store._entries) == 1 and not service.store._active
        await service.aclose()
        empty(service)

    asyncio.run(scenario())


def test_concurrent_removals_union_without_changing_evaluator_originals(
    identity: SessionBinding,
) -> None:
    async def scenario() -> None:
        service = CvService(MockPlanner())
        _review, reservation = await service.parse(request())
        original = service.store.read(identity, reservation.id)
        original_profile = original.output.model_dump_json()
        await asyncio.gather(
            service.remove(request(), reservation.id, ("exp_1",)),
            service.remove(request(), reservation.id, ("exp_2", "skill_0")),
        )
        updated = service.store.read(identity, reservation.id)
        assert updated.removed_ids == frozenset(("exp_1", "exp_2", "skill_0"))
        projected = updated.live()
        assert projected.cv_profile is not None and not projected.cv_profile.experiences
        assert [hook.id for hook in projected.cv_profile.talking_points] == ["hook_3"]
        assert projected.cv_questions == () and projected.inferred_context == ()
        assert projected.red_flag is None
        assert updated.documents is original.documents
        assert updated.documents.personal_statement_text == RAW_CANARY
        assert updated.output.model_dump_json() == original_profile
        review = await service.review(request(), reservation.id)
        assert RAW_CANARY not in json.dumps(review)
        facts = review["facts"]
        assert isinstance(facts, list)
        assert {"id": "skill_1", "path": ["skillsAndLanguages", 0]} in facts
        await service.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("cancelled", [False, True])
def test_failed_or_cancelled_claim_closes_lease_and_cannot_be_claimed_again(
    identity: SessionBinding, cancelled: bool
) -> None:
    async def scenario() -> None:
        service = CvService(MockPlanner())
        _review, reservation = await service.parse(request())
        entered = asyncio.Event()
        observed: list[SetupLease[OwnedSetup]] = []

        async def consume() -> NoReturn:
            async with service.claim(request(), reservation.id) as lease:
                observed.append(lease)
                assert lease.value.documents.personal_statement_text == RAW_CANARY
                entered.set()
                if not cancelled:
                    raise RuntimeError("synthetic downstream failure")
                await asyncio.Event().wait()
                raise AssertionError("unreachable")

        pending = asyncio.create_task(consume())
        await asyncio.wait_for(entered.wait(), timeout=2)
        if cancelled:
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        else:
            with pytest.raises(RuntimeError, match="synthetic downstream failure"):
                await pending
        assert len(observed) == 1 and observed[0].closed
        assert observed[0]._value is None
        with pytest.raises(CvError, match="expired"):
            _ = observed[0].value
        with pytest.raises(CvError, match="not_found"):
            async with service.claim(request(), reservation.id):
                raise AssertionError("Consumed setup was replayed")
        empty(service)
        await service.aclose()

    asyncio.run(scenario())


def test_repeatedly_cancelled_shutdown_joins_active_parse_and_clears_private_store(
    identity: SessionBinding,
) -> None:
    async def scenario() -> None:
        entered, stopping, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

        class SlowCancellationPlanner:
            async def plan(self, _value: PlannerInput) -> PlannerOutput:
                entered.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    stopping.set()
                    await release.wait()
                    raise
                return planned()

        service = CvService(SlowCancellationPlanner())
        pending = asyncio.create_task(service.parse(request()))
        await asyncio.wait_for(entered.wait(), timeout=2)
        closing = asyncio.create_task(service.aclose())
        await asyncio.wait_for(stopping.wait(), timeout=2)
        for _ in range(2):
            closing.cancel()
            await asyncio.sleep(0)
            assert not closing.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(closing, timeout=2)
        with pytest.raises(asyncio.CancelledError):
            await pending
        empty(service)
        await service.aclose()
        with pytest.raises(CvError, match="unavailable"):
            await service.parse(request())

    asyncio.run(scenario())


@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("superseded", [False, True])
def test_failed_response_send_purges_only_its_reservation_and_releases_body(
    identity: SessionBinding, cancelled: bool, superseded: bool
) -> None:
    async def scenario() -> None:
        service = CvService(MockPlanner())
        incoming = request()
        review, original = await service.parse(incoming)
        response = _ReviewResponse(review, service, original)
        replacement: UUID | None = None
        if superseded:
            _review, new = await service.parse(request(RAW_CANARY + " Replacement."))
            replacement = new.id

        async def send(message: Message) -> None:
            if message["type"] == "http.response.body":
                if cancelled:
                    raise asyncio.CancelledError
                raise RuntimeError("synthetic ASGI send failure")

        if cancelled:
            with pytest.raises(asyncio.CancelledError):
                await response(incoming.scope, incoming.receive, send)
        else:
            with pytest.raises(RuntimeError, match="synthetic ASGI send failure"):
                await response(incoming.scope, incoming.receive, send)
        assert response.body == b""
        with pytest.raises(CvError, match="not_found"):
            service.store.read(identity, original.id)
        if replacement is not None:
            assert service.store.read(identity, replacement).documents.personal_statement_text == (
                RAW_CANARY + " Replacement."
            )
        else:
            empty(service)
        await service.aclose()
        empty(service)

    asyncio.run(scenario())
