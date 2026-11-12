"""Admission pause and in-progress counts (#109) on real PostgreSQL and over HTTP."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
import sqlalchemy as sa
from allowance_fixtures import (
    Clock,
    ending,
    independent_engine,
    progress,
    record,
    seed_grant,
    seed_user,
    snapshot,
    start,
)
from fastapi.testclient import TestClient
from matchwise_core.interview_contracts import ERROR_MESSAGES
from matchwise_web.admin.queries import AdminStore
from matchwise_web.admin.seed import VERSION, synthetic_plan, synthetic_snapshot
from matchwise_web.admin.service import AdminService
from matchwise_web.allowance.contracts import AdmissionStatus
from matchwise_web.allowance.service import AllowanceService
from matchwise_web.allowance.store import AllowanceStore
from matchwise_web.auth.cookies import SESSION_COOKIE
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.auth.service import AuthService
from matchwise_web.auth.store import AuthPrincipal, AuthStore
from matchwise_web.config import WebSettings
from matchwise_web.db import downgrade, migrate
from matchwise_web.db.schema import admission_changes, admission_state, grants, interviews
from matchwise_web.interview.ports import InterviewError
from matchwise_web.interview.routes import _safe
from matchwise_web.main import create_app
from sqlalchemy import Engine

pytest_plugins = ["postgres_fixtures"]


def _store(engine: Engine, clock: Clock, capacity: int = 3) -> AllowanceStore:
    return AllowanceStore(engine, clock=clock, capacity=capacity)


def _interview_count(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(sa.select(sa.func.count()).select_from(interviews)).scalar_one()
        )


def test_pause_blocks_new_reservations_without_using_allowance(postgres_engine: Engine) -> None:
    clock = Clock()
    store = _store(postgres_engine, clock)
    owner = seed_user(postgres_engine, clock)
    grant = seed_grant(postgres_engine, owner, clock)
    assert store.admission().paused is False
    paused = store.set_admission(True)
    assert paused.paused is True and paused.changed_at == clock()
    status = store.read(owner)
    assert (status.can_start, status.reason) == (False, "admission_paused")
    with pytest.raises(InterviewError) as caught:
        store.reserve(record(owner))
    assert caught.value.code == "admission_paused"
    assert _interview_count(postgres_engine) == 0
    with postgres_engine.connect() as connection:
        assert (
            connection.execute(sa.select(grants.c.used_at).where(grants.c.id == grant)).scalar_one()
            is None
        )
    # Reopening restores normal admission.
    clock.advance(10)
    assert store.set_admission(False).paused is False
    assert store.read(owner).can_start is True
    store.reserve(record(owner))
    assert _interview_count(postgres_engine) == 1


def test_running_interviews_continue_while_paused(postgres_engine: Engine) -> None:
    clock = Clock()
    store = _store(postgres_engine, clock)
    running = start(store, seed_user(postgres_engine, clock), elapsed=60)
    reserved = record(seed_user(postgres_engine, clock))
    store.reserve(reserved)
    store.set_admission(True)
    status = store.admission()
    assert (status.pending, status.started) == (1, 1)
    # The pending reservation proceeds to dispatch, binding and start; the running
    # interview keeps reporting progress and ends normally.
    store.dispatched(reserved.interview_id, f"dispatch-{reserved.interview_id.hex}")
    store.bind_job(reserved.interview_id, f"job-{reserved.interview_id.hex}")
    store.progress(reserved.interview_id, progress(reserved, 0, started=True))
    clock.advance(30)
    store.progress(running.interview_id, progress(running, 90))
    store.end(running.interview_id, ending(running))
    assert snapshot(postgres_engine, running.interview_id)["status"] == "completed"
    assert snapshot(postgres_engine, reserved.interview_id)["status"] == "started"
    status = store.admission()
    assert (status.paused, status.pending, status.started) == (True, 0, 1)


def test_pause_survives_a_new_engine_and_records_only_actual_changes(
    postgres_engine: Engine,
) -> None:
    clock = Clock()
    _store(postgres_engine, clock).set_admission(True)
    clock.advance(5)
    _store(postgres_engine, clock).set_admission(True)  # no change, no log row
    restarted = independent_engine(postgres_engine)
    try:
        assert _store(restarted, clock).admission().paused is True
    finally:
        restarted.dispose()
    clock.advance(5)
    _store(postgres_engine, clock).set_admission(False)
    with postgres_engine.connect() as connection:
        rows = (
            connection.execute(
                sa.select(admission_changes).order_by(admission_changes.c.changed_at)
            )
            .mappings()
            .all()
        )
        columns = set(admission_changes.c.keys())
    assert [(row["previous"], row["paused"]) for row in rows] == [(False, True), (True, False)]
    # Content-free: time and on/off only, no identity or free text.
    assert columns == {"id", "changed_at", "previous", "paused"}
    with pytest.raises(sa.exc.IntegrityError):
        with postgres_engine.begin() as connection:
            connection.execute(
                admission_changes.insert().values(id=uuid4(), previous=True, paused=True)
            )
    with pytest.raises(sa.exc.IntegrityError):
        with postgres_engine.begin() as connection:
            connection.execute(admission_state.insert().values(id=2, paused=False))


def test_pause_and_reservations_are_serialized(postgres_engine: Engine) -> None:
    clock = Clock()
    owners = [seed_user(postgres_engine, clock) for _ in range(6)]
    barrier = Barrier(len(owners) + 1)
    engines = [independent_engine(postgres_engine) for _ in range(len(owners) + 1)]

    def reserve(index: int) -> str:
        barrier.wait()
        try:
            _store(engines[index], clock, capacity=5).reserve(record(owners[index]))
            return "reserved"
        except InterviewError as error:
            return error.code

    def pause() -> str:
        barrier.wait()
        _store(engines[-1], clock, capacity=5).set_admission(True)
        return "paused"

    try:
        with ThreadPoolExecutor(max_workers=len(owners) + 1) as pool:
            futures = [pool.submit(reserve, index) for index in range(len(owners))]
            futures.append(pool.submit(pause))
            results = [future.result() for future in futures]
    finally:
        for engine in engines:
            engine.dispose()
    reserved = results.count("reserved")
    assert set(results[:-1]) <= {"reserved", "admission_paused", "capacity_unavailable"}
    assert _interview_count(postgres_engine) == reserved <= 5
    # After the pause commits, no reservation can be added.
    store = _store(postgres_engine, clock, capacity=5)
    assert store.admission().paused is True
    with pytest.raises(InterviewError, match="admission_paused"):
        store.reserve(record(seed_user(postgres_engine, clock)))
    assert _interview_count(postgres_engine) == reserved


def test_missing_admission_row_fails_closed(postgres_engine: Engine) -> None:
    clock = Clock()
    owner = seed_user(postgres_engine, clock)
    with postgres_engine.begin() as connection:
        connection.execute(sa.delete(admission_state))
    store = _store(postgres_engine, clock)
    for operation in (store.admission, lambda: store.read(owner)):
        with pytest.raises(InterviewError, match="unavailable"):
            operation()
    with pytest.raises(InterviewError, match="unavailable"):
        store.reserve(record(owner))
    with pytest.raises(InterviewError, match="invalid_message"):
        store.set_admission("yes")  # type: ignore[arg-type]


def test_migration_downgrades_and_upgrades_the_admission_tables(
    empty_postgres_engine: Engine,
) -> None:
    with empty_postgres_engine.begin() as connection:
        migrate(connection)
    names = set(sa.inspect(empty_postgres_engine).get_table_names())
    assert {"admission_state", "admission_changes"} <= names
    with empty_postgres_engine.connect() as connection:
        assert connection.execute(sa.select(admission_state)).mappings().one()["paused"] is False
    with empty_postgres_engine.begin() as connection:
        downgrade(connection)
    assert "admission_state" not in sa.inspect(empty_postgres_engine).get_table_names()
    with empty_postgres_engine.begin() as connection:
        migrate(connection)
    assert "admission_changes" in sa.inspect(empty_postgres_engine).get_table_names()


# ---------------------------------------------------------------------------
# HTTP: admin-only, same-origin, fixed errors, counts without identities.

ORIGIN = "https://shortcoat.test"
OWNER = "owner@example.invalid"
STUDENT = "student@example.invalid"
ENV = {
    "MOCK_MODE": "true",
    "SESSION_SECRET": "synthetic-session-secret",
    "EMAIL_HASH_SECRET": "synthetic-hash-secret",
    "PILOT_CODE_SECRET": "synthetic-code-secret",
    "PILOT_ALLOWED_EMAILS": f"{OWNER},{STUDENT}",
    "ADMIN_EMAILS": OWNER,
}
STATUS = AdmissionStatus(
    paused=True,
    changed_at=Clock()(),
    pending=1,
    started=2,
    capacity=3,
)


@pytest.fixture
def admin_client() -> Iterator[tuple[TestClient, dict[str, str], Mock]]:
    settings = WebSettings.from_environment(ENV)
    store = Mock(spec=AuthStore)
    auth = AuthService(AuthPolicy(lambda: settings), store)
    sessions = {}
    cookies = {}
    for email in (OWNER, STUDENT):
        session = auth.codec().new_session()
        sessions[session.digest.get_secret_value()] = AuthPrincipal(
            uuid4(), auth.policy.email_hash(email)
        )
        cookies[email] = session.value.get_secret_value()
    store.authenticate.side_effect = lambda digest: sessions.get(digest)
    aggregates = Mock(spec=AdminStore)
    aggregates.load.return_value = synthetic_snapshot()
    allowance = Mock(spec=AllowanceService)
    allowance.admission = AsyncMock(return_value=STATUS)
    allowance.set_admission = AsyncMock(return_value=STATUS)
    service = AdminService(
        aggregates, instruction_version=VERSION, content_status="draft", plan=synthetic_plan()
    )
    application = create_app(
        environ={"MOCK_MODE": "true"},
        auth_service_factory=lambda _: auth,
        allowance_service_factory=lambda _: allowance,
        admin_service_factory=lambda _: service,
    )
    with TestClient(application, base_url=ORIGIN) as client:
        yield client, cookies, allowance


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("identity,status", [(None, 401), (STUDENT, 403), (OWNER, 200)])
def test_admission_routes_require_the_admin_policy(
    admin_client: tuple[TestClient, dict[str, str], Mock],
    method: str,
    identity: str | None,
    status: int,
) -> None:
    client, cookies, allowance = admin_client
    if identity is not None:
        client.cookies.set(SESSION_COOKIE, cookies[identity])
    response = client.request(
        method,
        "/api/admin/admission",
        headers={"Origin": ORIGIN},
        json={"paused": True} if method == "POST" else None,
    )
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    if status == 200:
        assert response.json() == {
            "paused": True,
            "changedAt": "2026-11-05T00:00:00Z",
            "pending": 1,
            "started": 2,
            "capacity": 3,
        }
    else:
        allowance.admission.assert_not_called()
        allowance.set_admission.assert_not_called()
        assert STUDENT not in response.text and OWNER not in response.text


@pytest.mark.parametrize(
    "body",
    [{}, {"paused": "true"}, {"paused": 1}, {"paused": True, "reason": "deploy"}, []],
)
def test_invalid_admission_bodies_are_rejected_before_mutation(
    admin_client: tuple[TestClient, dict[str, str], Mock], body: object
) -> None:
    client, cookies, allowance = admin_client
    client.cookies.set(SESSION_COOKIE, cookies[OWNER])
    response = client.post("/api/admin/admission", json=body, headers={"Origin": ORIGIN})
    assert response.status_code == 400
    assert response.json() == {
        "code": "invalid_request",
        "message": "The admin request is invalid.",
    }
    allowance.set_admission.assert_not_called()


def test_cross_origin_and_storage_failures_fail_closed(
    admin_client: tuple[TestClient, dict[str, str], Mock],
) -> None:
    client, cookies, allowance = admin_client
    client.cookies.set(SESSION_COOKIE, cookies[OWNER])
    response = client.post(
        "/api/admin/admission", json={"paused": True}, headers={"Origin": "https://other.invalid"}
    )
    assert response.status_code == 403
    allowance.set_admission.assert_not_called()
    allowance.set_admission.side_effect = InterviewError("unavailable")
    response = client.post(
        "/api/admin/admission", json={"paused": True}, headers={"Origin": ORIGIN}
    )
    assert response.status_code == 503
    assert response.json()["code"] == "unavailable"


def test_health_is_unaffected_and_paused_start_has_a_fixed_reply(
    admin_client: tuple[TestClient, dict[str, str], Mock],
) -> None:
    client, _, _ = admin_client
    assert client.get("/api/health").status_code == 200

    async def paused() -> dict[str, object]:
        raise InterviewError("admission_paused")

    import asyncio

    response = asyncio.run(_safe(paused))
    assert response.status_code == 503
    import json

    assert json.loads(bytes(response.body)) == {
        "schemaVersion": 1,
        "code": "paused",
        "message": ERROR_MESSAGES["paused"],
    }
