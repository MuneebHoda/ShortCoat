"""Real PostgreSQL migrations/constraints/transactions; synthetic metadata only."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from matchwise_web.db import MetadataError, downgrade, metadata_transaction, migrate
from matchwise_web.db.inputs import (
    EventMetadata,
    GrantMetadata,
    InterviewMetadata,
    LoginTokenMetadata,
    MetadataModel,
    SurveyMetadata,
    UserMetadata,
)
from matchwise_web.db.schema import (
    events,
    grants,
    interviews,
    login_tokens,
    metadata,
    surveys,
    users,
)
from matchwise_web.db.write import insert_metadata
from sqlalchemy import Engine, Table
from sqlalchemy.exc import DBAPIError
from sqlalchemy.sql.dml import Insert

if TYPE_CHECKING:
    from postgres_fixtures import PostgresServer

_TABLES = {
    "users",
    "grants",
    "interviews",
    "events",
    "surveys",
    "login_tokens",
    "auth_sessions",
    "auth_rate_limits",
    "admission_state",
    "admission_changes",
    "privacy_acknowledgements",
}
_CANARY = "synthetic private <CV TRANSCRIPT REPORT> canary"
_NOW = datetime(2026, 1, 1, tzinfo=UTC)
pytest_plugins = ["postgres_fixtures"]


def _user(engine: Engine) -> UUID:
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(users.insert().values(id=user_id, email_hash=f"{uuid4().int:064x}"))
    return user_id


def _rejected(engine: Engine, statement: Insert, *, state: str = "23514") -> str | None:
    error_state: str | None = None
    constraint: str | None = None
    try:
        with engine.begin() as connection:
            connection.execute(statement)
    except DBAPIError as error:
        error_state = getattr(error.orig, "sqlstate", None)
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    assert error_state == state, "PostgreSQL must reject invalid synthetic metadata."
    return constraint


def _duplicate_race(engine: Engine, table: Table, rows: list[dict[str, object]]) -> None:
    barrier = Barrier(2)

    def write(row: dict[str, object]) -> str:
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
                barrier.wait(timeout=5)
                connection.execute(table.insert().values(**row))
            return "committed"
        except DBAPIError as error:
            return str(getattr(error.orig, "sqlstate", "unknown"))

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(write, row) for row in rows]
        outcomes = [future.result(timeout=15) for future in futures]
    assert sorted(outcomes) == ["23505", "committed"]


def test_empty_database_migration_contains_only_approved_metadata_tables(
    empty_postgres_engine: Engine,
) -> None:
    engine = empty_postgres_engine
    assert sa.inspect(engine).get_table_names() == []
    with engine.begin() as connection:
        migrate(connection)
    inspector = sa.inspect(engine)
    assert set(inspector.get_table_names()) == _TABLES | {"alembic_version"}
    for name, table in metadata.tables.items():
        assert {column["name"] for column in inspector.get_columns(name)} == set(table.c.keys())
        assert set(inspector.get_pk_constraint(name)["constrained_columns"])
        assert len(inspector.get_check_constraints(name)) > 0
    json_columns = {
        (name, column["name"])
        for name in _TABLES
        for column in inspector.get_columns(name)
        if isinstance(column["type"], sa.JSON)
    }
    assert json_columns == {("events", "props"), ("interviews", "usage"), ("interviews", "timings")}
    assert {index["name"] for index in inspector.get_indexes("interviews")} >= {
        "ix_interviews_user_id_counted_at",
        "ix_interviews_status_last_progress_at",
    }
    assert {index["name"] for index in inspector.get_indexes("grants")} >= {
        "ix_grants_user_id_used_at"
    }


def test_downgrade_preserves_unrelated_tables_and_can_upgrade_again(
    empty_postgres_engine: Engine,
) -> None:
    engine = empty_postgres_engine
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE unrelated_synthetic (id integer PRIMARY KEY)")
        migrate(connection)
    with engine.begin() as connection:
        downgrade(connection)
    assert set(sa.inspect(engine).get_table_names()) == {"alembic_version", "unrelated_synthetic"}
    with engine.begin() as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM alembic_version")).scalar_one() == 0
        migrate(connection)
    assert set(sa.inspect(engine).get_table_names()) == _TABLES | {
        "alembic_version",
        "unrelated_synthetic",
    }


def test_two_fresh_database_setups_are_independent(postgres_server: "PostgresServer") -> None:
    for _ in range(2):
        with postgres_server.database() as engine:
            with engine.begin() as connection:
                migrate(connection)
                connection.execute(users.insert().values(id=uuid4(), email_hash="a" * 64))
            with engine.connect() as connection:
                assert (
                    connection.execute(sa.select(sa.func.count()).select_from(users)).scalar_one()
                    == 1
                )


def test_populated_database_refuses_destructive_downgrade(postgres_engine: Engine) -> None:
    identifier = _user(postgres_engine)
    with pytest.raises(MetadataError, match="migration_failed") as caught:
        with postgres_engine.begin() as connection:
            downgrade(connection)
    assert caught.value.__context__ is None
    assert set(sa.inspect(postgres_engine).get_table_names()) == _TABLES | {"alembic_version"}
    with postgres_engine.connect() as connection:
        assert connection.execute(sa.select(users.c.id)).scalar_one() == identifier


def test_initial_migration_rolls_back_with_its_enclosing_transaction(
    empty_postgres_engine: Engine,
) -> None:
    with pytest.raises(MetadataError, match="transaction_failed"):
        with metadata_transaction(empty_postgres_engine) as connection:
            migrate(connection)
            raise RuntimeError("synthetic injected failure")
    assert sa.inspect(empty_postgres_engine).get_table_names() == []


def test_user_identity_is_unique_under_concurrent_transactions(postgres_engine: Engine) -> None:
    _duplicate_race(
        postgres_engine,
        users,
        [{"id": uuid4(), "email_hash": "a" * 64}, {"id": uuid4(), "email_hash": "a" * 64}],
    )


@pytest.mark.parametrize("kind", ["event", "interview", "grant", "dispatch", "job"])
def test_opaque_identifiers_are_unique_under_concurrent_transactions(
    postgres_engine: Engine, kind: str
) -> None:
    user_id = _user(postgres_engine)
    identifier = uuid4()
    if kind == "event":
        table = events
        row: dict[str, object] = {"id": identifier, "visitor_id": uuid4(), "type": "visit"}
    elif kind == "interview":
        table = interviews
        row = {"id": identifier, "user_id": user_id}
    elif kind == "grant":
        table = grants
        row = {"id": identifier, "user_id": user_id, "granted_by_hash": "b" * 64}
    else:
        table = interviews
        row = {"id": identifier, "user_id": user_id, f"{kind}_id": f"{kind}-synthetic"}
    other = dict(row)
    if kind in {"dispatch", "job"}:
        other["id"] = uuid4()
    if kind in {"interview", "dispatch", "job"}:
        other["user_id"] = _user(postgres_engine)
    _duplicate_race(postgres_engine, table, [row, other])


def test_grant_owner_and_unique_funding_link_are_database_constraints(
    postgres_engine: Engine,
) -> None:
    owner = _user(postgres_engine)
    other = _user(postgres_engine)
    grant_id = uuid4()
    with postgres_engine.begin() as connection:
        connection.execute(
            grants.insert().values(id=grant_id, user_id=owner, granted_by_hash="b" * 64)
        )
    assert (
        _rejected(
            postgres_engine,
            interviews.insert().values(id=uuid4(), user_id=other, grant_id=grant_id),
            state="23503",
        )
        == "fk_interviews_grant_owner"
    )
    with postgres_engine.begin() as connection:
        connection.execute(
            interviews.insert().values(
                id=uuid4(),
                user_id=owner,
                grant_id=grant_id,
                status="ended_early",
                end_reason="user_ended",
                ended_at=_NOW,
            )
        )
    assert (
        _rejected(
            postgres_engine,
            interviews.insert().values(id=uuid4(), user_id=owner, grant_id=grant_id),
            state="23505",
        )
        == "uq_interviews_grant_id"
    )


@pytest.mark.parametrize("kind", ["grant", "interview", "event_user", "event_interview", "survey"])
def test_foreign_key_integrity_is_enforced(postgres_engine: Engine, kind: str) -> None:
    missing = uuid4()
    if kind == "grant":
        statement = grants.insert().values(id=uuid4(), user_id=missing, granted_by_hash="b" * 64)
    elif kind == "interview":
        statement = interviews.insert().values(id=uuid4(), user_id=missing)
    elif kind.startswith("event"):
        field = "user_id" if kind == "event_user" else "interview_id"
        statement = events.insert().values(
            id=uuid4(), visitor_id=uuid4(), type="visit", **{field: missing}
        )
    else:
        statement = surveys.insert().values(id=uuid4(), user_id=missing, context="post_report")
    _rejected(postgres_engine, statement, state="23503")


def test_failed_transaction_leaves_no_partial_user_or_interview(postgres_engine: Engine) -> None:
    identifier = uuid4()
    with pytest.raises(MetadataError, match="transaction_failed"):
        with metadata_transaction(postgres_engine) as connection:
            connection.execute(users.insert().values(id=identifier, email_hash="a" * 64))
            connection.execute(interviews.insert().values(id=uuid4(), user_id=uuid4()))
    with postgres_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(users)).scalar_one() == 0
        assert (
            connection.execute(sa.select(sa.func.count()).select_from(interviews)).scalar_one() == 0
        )


@pytest.mark.parametrize("kind", ["event", "survey"])
def test_interview_link_cannot_claim_another_user(postgres_engine: Engine, kind: str) -> None:
    owner = _user(postgres_engine)
    other = _user(postgres_engine)
    interview_id = uuid4()
    with postgres_engine.begin() as connection:
        connection.execute(interviews.insert().values(id=interview_id, user_id=owner))
    if kind == "event":
        statement = events.insert().values(
            id=uuid4(), visitor_id=uuid4(), user_id=other, interview_id=interview_id, type="visit"
        )
    else:
        statement = surveys.insert().values(
            id=uuid4(), user_id=other, interview_id=interview_id, context="post_report"
        )
    _rejected(postgres_engine, statement, state="23503")


def test_valid_lifecycle_usage_and_survey_metadata_round_trip(postgres_engine: Engine) -> None:
    user_id = _user(postgres_engine)
    interview_id = uuid4()
    tokens = {"inputTokens": 1, "outputTokens": 2, "cacheReadTokens": 0, "cacheWriteTokens": 0}
    with postgres_engine.begin() as connection:
        connection.execute(
            interviews.insert().values(
                id=interview_id,
                user_id=user_id,
                visitor_id=uuid4(),
                livekit_room=f"mw-{interview_id}",
                dispatch_id="dispatch-synthetic-1",
                job_id="job-synthetic-1",
                status="completed",
                started_at=_NOW,
                ended_at=_NOW + timedelta(minutes=2),
                end_reason="completed",
                last_progress_at=_NOW + timedelta(minutes=1),
                drawn_item_ids=["TEST-1", "TEST-2"],
                asked_item_ids=["TEST-1"],
                optional_item_id="TEST-2",
                specialty_id="internal-medicine",
                styles=["traditional"],
                target_minutes=15,
                applicant_type="us_md",
                program_type="university",
                live_provider="anthropic",
                live_model="synthetic-model-1",
                instruction_version="synthetic+1234abcd",
                usage={"live": tokens, "setup": tokens, "report": tokens},
                timings={
                    "turns": 1,
                    "medianEndToFirstAudioSeconds": 1.0,
                    "p90EndToFirstAudioSeconds": 2.0,
                },
            )
        )
        connection.execute(
            surveys.insert().values(
                id=uuid4(),
                user_id=user_id,
                interview_id=interview_id,
                context="post_report",
                confidence_before=2,
                usefulness=5,
                realism=4,
                confidence_after=4,
                would_pay="maybe",
                price_band="10",
            )
        )
        connection.execute(
            login_tokens.insert().values(
                token_hash="c" * 64,
                email_hash="a" * 64,
                expires_at=_NOW + timedelta(minutes=15),
                used_at=_NOW,
            )
        )
    with postgres_engine.connect() as connection:
        row = connection.execute(sa.select(interviews)).mappings().one()
        assert row["usage"] == {"live": tokens, "setup": tokens, "report": tokens}
        assert row["drawn_item_ids"] == ["TEST-1", "TEST-2"]
        assert row["started_at"].tzinfo is not None
        assert row["counted"] is False and row["funded_by"] == "none"
        assert connection.execute(sa.select(surveys.c.would_pay)).scalar_one() == "maybe"


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "unknown"},
        {"status": "started"},
        {"status": "completed", "ended_at": _NOW},
        {"status": "completed", "started_at": _NOW, "ended_at": _NOW},
        {"status": "pending", "error_code": "technical_failure"},
        {"counted": True},
        {
            "status": "started",
            "started_at": _NOW,
            "counted": True,
            "counted_at": _NOW - timedelta(seconds=1),
            "funded_by": "free",
        },
        {"funded_by": "grant"},
        {"target_minutes": 20},
        {"duration_sec": -1},
        {"duration_sec": float("nan")},
        {"stt_seconds": float("inf")},
        {"turns": -1},
        {"styles": ["traditional", "traditional"]},
        {"styles": ["unknown"]},
        {"drawn_item_ids": ["TEST-1", "TEST-1"]},
        {"asked_item_ids": [_CANARY]},
        {"livekit_room": "mw-forged"},
        {"instruction_version": _CANARY},
    ],
)
def test_invalid_lifecycle_and_identifiers_are_rejected(
    postgres_engine: Engine, changes: dict[str, object]
) -> None:
    _rejected(
        postgres_engine,
        interviews.insert().values(id=uuid4(), user_id=_user(postgres_engine), **changes),
    )


@pytest.mark.parametrize("column", ["usage", "timings"])
def test_json_metadata_rejects_content_keys_and_server_logs_remain_clean(
    postgres_engine: Engine,
    postgres_server: "PostgresServer",
    caplog: pytest.LogCaptureFixture,
    column: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    user_id = _user(postgres_engine)
    with pytest.raises(MetadataError, match="transaction_failed") as caught:
        with metadata_transaction(postgres_engine) as connection:
            connection.execute(
                interviews.insert().values(
                    id=uuid4(), user_id=user_id, **{column: {"transcript": _CANARY}}
                )
            )
    assert _CANARY not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert _CANARY not in caplog.text
    assert _CANARY not in postgres_server.logs()
    with postgres_engine.connect() as connection:
        assert (
            connection.execute(sa.select(sa.func.count()).select_from(interviews)).scalar_one() == 0
        )


def test_event_props_cannot_accept_content_or_unapproved_types(postgres_engine: Engine) -> None:
    for event_type, props in (
        ("visit", {"answer": _CANARY}),
        ("unknown", {}),
        ("error", {"code": "technical_failure", "count": True}),
    ):
        _rejected(
            postgres_engine,
            events.insert().values(id=uuid4(), visitor_id=uuid4(), type=event_type, props=props),
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"confidence_before": 0},
        {"realism": 6},
        {"would_pay": "other"},
        {"price_band": "other"},
        {"context": "unknown"},
    ],
)
def test_survey_choices_reject_free_text_and_out_of_range_values(
    postgres_engine: Engine, changes: dict[str, object]
) -> None:
    row: dict[str, object] = {
        "id": uuid4(),
        "user_id": _user(postgres_engine),
        "context": "post_report",
    }
    row.update(changes)
    _rejected(postgres_engine, surveys.insert().values(**row))


def test_hash_fields_and_dormant_login_token_constraints(postgres_engine: Engine) -> None:
    _rejected(
        postgres_engine, users.insert().values(id=uuid4(), email_hash="synthetic@example.invalid")
    )
    _rejected(
        postgres_engine,
        login_tokens.insert().values(token_hash="raw-token", email_hash="a" * 64, expires_at=_NOW),
    )
    _rejected(
        postgres_engine,
        login_tokens.insert().values(
            token_hash="a" * 64,
            email_hash="b" * 64,
            expires_at=_NOW,
            used_at=_NOW + timedelta(seconds=1),
        ),
    )


@pytest.mark.parametrize("column", ["usage", "timings"])
def test_optional_sql_null_is_distinct_from_untyped_json_null(
    postgres_engine: Engine, column: str
) -> None:
    user_id = _user(postgres_engine)
    with postgres_engine.begin() as connection:
        connection.execute(
            interviews.insert().values(id=uuid4(), user_id=user_id, **{column: None})
        )
    with postgres_engine.connect() as connection:
        assert connection.execute(sa.select(interviews.c[column])).scalar_one() is None
    other = _user(postgres_engine)
    with pytest.raises(MetadataError, match="transaction_failed"):
        with metadata_transaction(postgres_engine) as connection:
            connection.execute(
                interviews.insert().values(id=uuid4(), user_id=other, **{column: sa.JSON.NULL})
            )


def test_typed_write_boundary_round_trips_all_six_tables(postgres_engine: Engine) -> None:
    user_id, grant_id, interview_id = uuid4(), uuid4(), uuid4()
    records: list[MetadataModel] = [
        UserMetadata.parse({"id": user_id, "email_hash": "a" * 64}),
        GrantMetadata.parse({"id": grant_id, "user_id": user_id, "granted_by_hash": "b" * 64}),
        InterviewMetadata.parse(
            {
                "id": interview_id,
                "user_id": user_id,
                "grant_id": grant_id,
                "livekit_room": f"mw-{interview_id}",
                "job_id": "_job-1",
                "dispatch_id": "-dispatch-1",
            }
        ),
        EventMetadata.parse(
            {
                "id": uuid4(),
                "visitor_id": uuid4(),
                "user_id": user_id,
                "interview_id": interview_id,
                "type": "visit",
            }
        ),
        SurveyMetadata.parse(
            {
                "id": uuid4(),
                "user_id": user_id,
                "interview_id": interview_id,
                "context": "pre_interview",
                "confidence_before": 2,
            }
        ),
        LoginTokenMetadata.parse(
            {
                "token_hash": "c" * 64,
                "email_hash": "a" * 64,
                "expires_at": datetime.now(UTC) + timedelta(minutes=15),
            }
        ),
    ]
    with metadata_transaction(postgres_engine) as connection:
        for record in records:
            insert_metadata(connection, record)
    with postgres_engine.connect() as connection:
        for name, table in metadata.tables.items():
            # admission_state holds its single seeded row; admission_changes and
            # privacy_acknowledgements (#114) start empty.
            expected = (
                0
                if name
                in {
                    "auth_sessions",
                    "auth_rate_limits",
                    "admission_changes",
                    "privacy_acknowledgements",
                }
                else 1
            )
            assert (
                connection.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
                == expected
            )
        row = connection.execute(sa.select(interviews)).mappings().one()
        assert row["usage"] is None and row["timings"] is None
        assert row["drawn_item_ids"] == [] and row["asked_item_ids"] == []
        assert row["job_id"] == "_job-1" and row["dispatch_id"] == "-dispatch-1"


def test_injected_private_failure_rolls_back_and_clears_exception_chain(
    postgres_engine: Engine,
    postgres_server: "PostgresServer",
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(MetadataError, match="transaction_failed") as caught:
        with metadata_transaction(postgres_engine) as connection:
            insert_metadata(connection, UserMetadata.parse({"id": uuid4(), "email_hash": "a" * 64}))
            raise RuntimeError(_CANARY)
    assert _CANARY not in str(caught.value)
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    assert _CANARY not in caplog.text and _CANARY not in postgres_server.logs()
    with postgres_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(users)).scalar_one() == 0
