"""Session ownership and phase transfer units; real-auth/PostgreSQL journey is separate."""

import asyncio
import json
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import pytest
from cv_service_fixtures import RAW_CANARY, planned
from fastapi import Request
from matchwise_core.interview_contracts import ContextRequest, StartRequest
from matchwise_core.schemas.cv import PlannerInput, PlannerOutput
from matchwise_web.cv import service as cv_module
from matchwise_web.cv.auth import SessionBinding
from matchwise_web.cv.errors import CvError
from matchwise_web.cv.ingestion import read_documents
from matchwise_web.cv.routes import _ReviewResponse
from matchwise_web.cv.service import CvService
from matchwise_web.cv.store import SetupStore
from matchwise_web.interview import setup as setup_boundary
from matchwise_web.interview.ports import InterviewError, InterviewRecord, Principal
from matchwise_web.interview.service import InterviewService
from matchwise_web.interview.setup import ReviewedSetupAdapter
from starlette.types import Message
from start_fakes import FakeAllowance, FakeClock, FakeDispatch, make_service, start_request
from test_cv_ingestion import multipart, part, synthetic_request

CONFIGURATION = {
    "specialty": "internal-medicine",
    "applicantType": "us_md",
    "programType": "university",
    "styles": ["traditional"],
    "targetMinutes": 15,
    "programName": "Synthetic program",
    "programNotes": "Synthetic supplied program notes",
}
SESSION = "synthetic-session-one"


def output() -> PlannerOutput:
    value = planned().model_dump(mode="json", by_alias=True)
    value["cvQuestions"] = [
        {
            "id": f"CV-{number}",
            "text": wording,
            "sourceFactIds": [f"hook_{number}"],
            "domains": ["APP"],
            "probes": [{"text": f"Describe {wording}", "sourceFactIds": [f"hook_{number}"]}],
        }
        for number, wording in ((1, "Synthetic service"), (2, "Synthetic teaching"))
    ]
    value["redFlag"]["typeId"] = "RF-GAP"
    return PlannerOutput.parse(value)


class Planner:
    def __init__(self) -> None:
        self.calls = 0
        self.value = output()

    async def plan(self, value: PlannerInput) -> PlannerOutput:
        assert value.configuration is not None
        self.calls += 1
        return self.value


class Identity:
    def __init__(self) -> None:
        self.valid = True

    async def authenticate(self, request: Request) -> Principal | None:
        return None  # These units call start with an explicitly verified synthetic principal.

    async def session_valid(self, owner_id: str, session_key: str) -> bool:
        return self.valid and bool(owner_id) and session_key == SESSION


def request(value: dict[str, object], session: str = SESSION) -> Request:
    body = json.dumps(value).encode()
    result, _ = synthetic_request(
        [body],
        headers=[
            (b"content-type", b"application/json"),
            (b"x-synthetic-session", session.encode()),
        ],
    )
    return result


@pytest.fixture
def owner(monkeypatch: pytest.MonkeyPatch) -> Principal:
    principal = Principal(str(uuid4()), SESSION)

    async def authenticate(request: Request) -> SessionBinding:
        return SessionBinding(
            principal.user_id, request.headers.get("x-synthetic-session", SESSION)
        )

    monkeypatch.setattr(cv_module, "authenticate", authenticate)
    monkeypatch.setattr(setup_boundary, "authenticate", authenticate)
    return principal


async def prepared(
    tmp_path: Path,
    owner: Principal,
    *,
    document: bool = True,
    delivered: bool = True,
    clock: FakeClock | None = None,
    nested_dependencies: bool = False,
    unscored: bool = False,
) -> tuple[InterviewService, CvService, Planner, Request, StartRequest, Identity]:
    service, _, _, _, _ = make_service(tmp_path)
    identity = Identity()
    service.identity = identity
    planner = Planner()
    if unscored:
        data = planner.value.model_dump(mode="json", by_alias=True)
        data["cvQuestions"][0].update(templateRef="CVT-HOBBY", domains=[])
        planner.value = PlannerOutput.parse(data)
    if nested_dependencies:
        data = planner.value.model_dump(mode="json", by_alias=True)
        data["profileDependencies"][1]["sourceFactIds"] = ["hook_1", "exp_2"]
        planner.value = PlannerOutput.parse(data)
    cv = CvService(planner, store=SetupStore(clock) if clock is not None else None)
    value: dict[str, object] = {"configuration": CONFIGURATION}
    if document:
        value["personalStatementText"] = RAW_CANARY
    incoming = request(value)
    content, reservation = await cv.parse(incoming)
    if delivered:

        async def send(message: Message) -> None:
            pass

        async def receive() -> Message:
            return {"type": "http.disconnect"}

        await _ReviewResponse(content, cv, reservation)(incoming.scope, receive, send)
    service.setup = ReviewedSetupAdapter(cv, service.instructions)
    start = start_request().model_copy(update={"setup_id": UUID(str(content["setupId"]))})
    return service, cv, planner, incoming, start, identity


@pytest.mark.parametrize("document", [False, True])
def test_configured_review_moves_to_ticket_with_separate_originals(
    tmp_path: Path,
    owner: Principal,
    document: bool,
) -> None:
    async def scenario() -> None:
        service, cv, planner, incoming, start, _ = await prepared(
            tmp_path, owner, document=document
        )
        result = await service.start(owner, start, http_request=incoming)
        assert not cv.store._entries and not cv.store._leases
        ticket = cast(FakeDispatch, service.dispatch).tickets[result.interview_id]
        context = await service.consume(
            ContextRequest(
                schema_version=2,
                interview_id=result.interview_id,
                ticket=ticket,
                job_id="synthetic-job",
                instruction_version=service.instructions.instruction_version,
            )
        )
        assert context.context.personal_statement == ""
        assert RAW_CANARY not in context.context.model_dump_json()
        assert context.evaluator_inputs is not None
        assert context.evaluator_inputs.personal_statement_text == (
            RAW_CANARY if document else None
        )
        assert planner.calls == int(document)
        assert not service._tickets._entries
        if document:
            assert context.application_items[0].domains == ("APP",)
            assert context.application_items[0].probes
            assert context.red_flag_id == "RF-GAP" and context.red_flag_wording is not None
        await service.aclose()
        await cv.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("invalid", ["undelivered", "new_session", "mismatched_choices", "expired"])
def test_invalid_setup_fails_before_capacity_reservation(
    tmp_path: Path,
    owner: Principal,
    invalid: str,
) -> None:
    async def scenario() -> None:
        clock = FakeClock()
        service, cv, _, incoming, start, _ = await prepared(
            tmp_path,
            owner,
            delivered=invalid != "undelivered",
            clock=clock,
        )
        if invalid == "new_session":
            incoming = request({}, session="synthetic-session-two")
        elif invalid == "mismatched_choices":
            start = start.model_copy(update={"program_type": "community"})
        elif invalid == "expired":
            clock.now = 1800
        with pytest.raises(InterviewError):
            await service.start(owner, start, http_request=incoming)
        assert not cast(FakeAllowance, service.allowance).records
        await service.aclose()
        await cv.aclose()

    asyncio.run(scenario())


def test_removals_filter_questions_probes_flag_and_context_without_regeneration(
    tmp_path: Path,
    owner: Principal,
) -> None:
    async def scenario() -> None:
        service, cv, planner, incoming, start, _ = await prepared(tmp_path, owner)
        assert start.setup_id is not None
        await cv.remove(incoming, start.setup_id, ("exp_1",))
        assert isinstance(service.setup, ReviewedSetupAdapter)
        owned = cv.store.read(SessionBinding(owner.user_id, SESSION), start.setup_id)
        live = owned.live()
        assert len(live.cv_questions) == 1 and live.cv_questions[0].id == "CV-2"
        assert live.cv_questions[0].probes[0].text == "Describe Synthetic teaching"
        assert live.red_flag is None and not live.inferred_context
        assert "Synthetic service" not in live.model_dump_json()
        assert owned.documents.personal_statement_text == RAW_CANARY
        assert not owned.can_start()
        with pytest.raises(InterviewError, match="setup_unavailable"):
            await service.setup.validate(incoming, start.setup_id, owner, start)
        with pytest.raises(InterviewError, match="setup_unavailable"):
            async with service.setup.claim(incoming, start.setup_id, owner, start):
                pytest.fail("Incomplete personalization must not be claimed")
        assert planner.calls == 1 and not cv.store._leases
        await service.aclose()
        await cv.aclose()

    asyncio.run(scenario())


def test_multiple_removals_suppress_nested_dependencies_in_the_final_snapshot(
    tmp_path: Path,
    owner: Principal,
) -> None:
    async def scenario() -> None:
        service, cv, planner, incoming, start, _ = await prepared(
            tmp_path, owner, nested_dependencies=True
        )
        assert start.setup_id is not None
        await cv.review(incoming, start.setup_id)
        await cv.remove(incoming, start.setup_id, ("exp_1",))
        await cv.remove(incoming, start.setup_id, ("skill_0",))
        assert isinstance(service.setup, ReviewedSetupAdapter)
        owned = cv.store.read(SessionBinding(owner.user_id, SESSION), start.setup_id)
        live = owned.live()
        assert not live.cv_questions and live.red_flag is None and not live.inferred_context
        assert live.cv_profile is not None
        assert [point.id for point in live.cv_profile.talking_points] == ["hook_3"]
        assert "Spanish" not in live.model_dump_json()
        assert owned.documents.personal_statement_text == RAW_CANARY
        with pytest.raises(InterviewError, match="setup_unavailable"):
            async with service.setup.claim(incoming, start.setup_id, owner, start):
                pytest.fail("Incomplete personalization must not be claimed")
        assert planner.calls == 1
        await service.aclose()
        await cv.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("ended", ["logout", "revoked"])
def test_unconsumed_context_cannot_outlive_its_session(
    tmp_path: Path,
    owner: Principal,
    ended: str,
) -> None:
    async def scenario() -> None:
        service, cv, _, incoming, start, identity = await prepared(tmp_path, owner)
        result = await service.start(owner, start, http_request=incoming)
        ticket = cast(FakeDispatch, service.dispatch).tickets[result.interview_id]
        if ended == "logout":
            service.discard_session(SESSION)
        else:
            identity.valid = False
        with pytest.raises(InterviewError):
            await service.consume(
                ContextRequest(
                    schema_version=2,
                    interview_id=result.interview_id,
                    ticket=ticket,
                    job_id="synthetic-job",
                    instruction_version=service.instructions.instruction_version,
                )
            )
        await service.expire()
        assert not service._tickets._entries
        assert cast(FakeAllowance, service.allowance).records[result.interview_id].terminal
        await service.aclose()
        await cv.aclose()

    asyncio.run(scenario())


def test_cancellation_during_claimed_preparation_closes_the_existing_lease(
    tmp_path: Path,
    owner: Principal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        service, cv, _, incoming, start, _ = await prepared(tmp_path, owner)
        entered = asyncio.Event()

        async def selected(interview_id: UUID, item_ids: tuple[str, ...]) -> None:
            entered.set()
            await asyncio.Future[None]()

        monkeypatch.setattr(service.allowance, "selected", selected)
        task = asyncio.create_task(service.start(owner, start, http_request=incoming))
        await entered.wait()
        assert cv.store._leases
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not cv.store._entries and not cv.store._leases and not service._tickets._entries
        assert all(
            record.terminal for record in cast(FakeAllowance, service.allowance).records.values()
        )
        await service.aclose()
        await cv.aclose()

    asyncio.run(scenario())


def test_session_ending_during_job_binding_cannot_deliver_private_context(
    tmp_path: Path,
    owner: Principal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        service, cv, _, incoming, start, identity = await prepared(tmp_path, owner)
        result = await service.start(owner, start, http_request=incoming)
        ticket = cast(FakeDispatch, service.dispatch).tickets[result.interview_id]
        bind = service.allowance.bind_job

        async def late_binding(interview_id: UUID, job_id: str) -> None:
            await bind(interview_id, job_id)
            identity.valid = False

        monkeypatch.setattr(service.allowance, "bind_job", late_binding)
        with pytest.raises(InterviewError, match="unauthorized"):
            await service.consume(
                ContextRequest(
                    schema_version=2,
                    interview_id=result.interview_id,
                    ticket=ticket,
                    job_id="synthetic-job",
                    instruction_version=service.instructions.instruction_version,
                )
            )
        assert not service._tickets._entries
        await service.expire()
        assert cast(FakeAllowance, service.allowance).records[result.interview_id].terminal
        await service.aclose()
        await cv.aclose()

    asyncio.run(scenario())


def test_failed_browser_start_delivery_requires_owner_and_cleans_only_once(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        principal = Principal("synthetic-owner")
        result = await service.start(principal, start_request())
        with pytest.raises(InterviewError, match="unauthorized"):
            await service.start_response_failed("synthetic-other", result.interview_id)
        assert service._tickets._entries and not dispatch.cleaned
        await service.start_response_failed(principal.user_id, result.interview_id)
        await service.start_response_failed(principal.user_id, result.interview_id)
        assert not service._tickets._entries
        assert allowance.records[result.interview_id].terminal
        assert dispatch.cleaned == [result.interview_id]
        await service.aclose()

    asyncio.run(scenario())


def test_failed_start_delivery_preserves_terminal_accounting(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        principal = Principal("synthetic-owner")
        result = await service.start(principal, start_request())
        await allowance.abort(result.interview_id, "start_failed")
        previous = allowance.records[result.interview_id]
        await service.start_response_failed(principal.user_id, result.interview_id)
        assert allowance.records[result.interview_id] == previous
        assert not service._tickets._entries
        assert dispatch.cleaned == [result.interview_id]
        await service.start_response_failed(principal.user_id, result.interview_id)
        assert dispatch.cleaned == [result.interview_id]
        await service.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["error", "provider_cancel"])
def test_cleanup_failure_does_not_disable_expiry_of_other_private_tickets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, clock = make_service(tmp_path)
        first = await service.start(Principal("synthetic-owner"), start_request())
        clock.now = 300
        second = await service.start(Principal("synthetic-other"), start_request())
        first_attempt, second_cleaned = asyncio.Event(), asyncio.Event()
        cleanup = dispatch.cleanup

        async def failed_first(record: InterviewRecord) -> None:
            if record.interview_id == first.interview_id:
                first_attempt.set()
                if failure == "provider_cancel":
                    raise asyncio.CancelledError
                raise RuntimeError("synthetic cleanup failure")
            await cleanup(record)
            second_cleaned.set()

        monkeypatch.setattr(dispatch, "cleanup", failed_first)
        clock.now = 600
        maintenance = asyncio.create_task(service.maintain())

        async def started_disabled() -> None:
            while not service._closed:
                await asyncio.sleep(0)

        async def terminal() -> None:
            while not allowance.records[second.interview_id].terminal:
                await asyncio.sleep(0)

        try:
            await asyncio.wait_for(first_attempt.wait(), 3)
            await asyncio.wait_for(started_disabled(), 3)
            assert not maintenance.done()
            assert second.interview_id in service._tickets._entries
            clock.now = 900
            await asyncio.wait_for(second_cleaned.wait(), 3)
            await asyncio.wait_for(terminal(), 3)
            assert not service._tickets._entries
        finally:
            maintenance.cancel()
            with pytest.raises(asyncio.CancelledError):
                await maintenance
            await service.aclose()

    asyncio.run(scenario())


def test_configuration_uses_existing_bounded_multipart_path() -> None:
    async def scenario() -> None:
        body = multipart(
            part(b"personalStatementText", b"Synthetic statement"),
            part(
                b"configuration",
                json.dumps(CONFIGURATION).encode(),
                content_type=b"application/json",
            ),
        )
        incoming, _ = synthetic_request(
            [body], headers=[(b"content-type", b"multipart/form-data; boundary=synthetic-boundary")]
        )
        documents = await read_documents(incoming)
        assert documents.configuration is not None
        assert documents.configuration.program_name == "Synthetic program"
        assert documents.personal_statement_text == "Synthetic statement"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "configuration",
    [None, {**CONFIGURATION, "styles": ["unknown"]}, {**CONFIGURATION, "sessionKey": SESSION}],
)
def test_configuration_rejects_invalid_or_submitted_authority(configuration: object) -> None:
    async def scenario() -> None:
        with pytest.raises(CvError):
            await read_documents(request({"configuration": configuration}))

    asyncio.run(scenario())


def test_approved_unscored_question_survives_review_and_handoff(
    tmp_path: Path,
    owner: Principal,
) -> None:
    async def scenario() -> None:
        service, cv, planner, incoming, start, _ = await prepared(tmp_path, owner, unscored=True)
        assert start.setup_id is not None and isinstance(service.setup, ReviewedSetupAdapter)
        async with service.setup.claim(incoming, start.setup_id, owner, start) as reviewed:
            assert reviewed.application_items[0].domains == ()
            assert reviewed.application_items[1].domains == ("APP",)
            assert reviewed.application_items[0].probes
        assert planner.calls == 1
        await service.aclose()
        await cv.aclose()

    asyncio.run(scenario())
