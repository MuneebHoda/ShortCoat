"""Synthetic PostgreSQL analytics ownership, retries, arithmetic and privacy."""

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, Mock
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from matchwise_core.interview_contracts import (
    EventRequest,
    TimingSummary,
    TokenUsage,
    UsageRequest,
)
from matchwise_web.analytics.store import AnalyticsStore, _wire
from matchwise_web.db import MetadataError
from matchwise_web.db.schema import events, interviews, users
from sqlalchemy import Connection, Engine, RowMapping

if TYPE_CHECKING:
    from postgres_fixtures import PostgresServer

pytest_plugins = ["postgres_fixtures"]
_VERSION = "synthetic-v1+1234abcd"
_NOW = datetime(2026, 11, 9, tzinfo=UTC)
_CANARY = "synthetic private CV transcript report content"


@pytest.mark.parametrize("invalid", [True, -1.0, float("nan"), _CANARY])
@pytest.mark.parametrize("field", ["stt_seconds", "cv_question_count"])
def test_invalid_usage_is_rejected_before_a_database_connection(
    field: str, invalid: object
) -> None:
    engine = Mock(spec=Engine)
    value = _usage("synthetic-job").model_copy(update={field: invalid})
    with pytest.raises(MetadataError) as caught:
        AnalyticsStore(engine).usage(uuid4(), value)
    engine.begin.assert_not_called()
    assert _CANARY not in str(caught.value)
    assert caught.value.__context__ is None


def test_constructed_token_content_is_rejected_before_a_database_connection() -> None:
    engine = Mock(spec=Engine)
    value = _usage("synthetic-job").model_copy(
        update={"live_tokens": TokenUsage.model_construct(input_tokens=_CANARY)}
    )
    with pytest.raises(MetadataError) as caught:
        AnalyticsStore(engine).usage(uuid4(), value)
    engine.begin.assert_not_called()
    assert _CANARY not in str(caught.value)
    assert caught.value.__context__ is None


def test_usage_boundary_accepts_the_full_approved_internal_envelope_size() -> None:
    identifiers = tuple(f"COMM-{index:0100d}" for index in range(64))
    value = _usage("synthetic-job").model_copy(update={"asked_item_ids": identifiers})
    assert 4096 < len(value.model_dump_json(by_alias=True)) < 16384
    assert _wire(value, UsageRequest).asked_item_ids == identifiers


def test_transaction_does_not_run_queries_without_its_existing_timeout_bound() -> None:
    engine = MagicMock(spec=Engine)
    engine.dialect = Mock(name="dialect")
    engine.dialect.name = "postgresql"
    connection = Mock(spec=Connection)
    engine.begin.return_value.__enter__.return_value = connection
    connection.exec_driver_sql.side_effect = RuntimeError(_CANARY)
    with pytest.raises(MetadataError) as caught:
        with AnalyticsStore(engine)._transaction():
            pytest.fail("Analytics cannot run without establishing its database timeout.")
    connection.exec_driver_sql.assert_called_once_with("SET LOCAL statement_timeout = '5s'")
    connection.execute.assert_not_called()
    assert _CANARY not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def _user(engine: Engine) -> UUID:
    identifier = uuid4()
    with engine.begin() as connection:
        connection.execute(users.insert().values(id=identifier, email_hash=f"{uuid4().int:064x}"))
    return identifier


def _interview(engine: Engine) -> tuple[UUID, UUID, str]:
    owner, identifier = _user(engine), uuid4()
    job_id = f"job-{identifier.hex}"
    with engine.begin() as connection:
        connection.execute(
            interviews.insert().values(
                id=identifier,
                user_id=owner,
                instruction_version=_VERSION,
                livekit_room=f"mw-{identifier}",
                dispatch_id=f"dispatch-{identifier.hex}",
                job_id=job_id,
                drawn_item_ids=("COMM-1", "TEAM-1", "OPT-RAP-1"),
            )
        )
    return identifier, owner, job_id


def _snapshot(engine: Engine, identifier: UUID) -> RowMapping:
    with engine.connect() as connection:
        return (
            connection.execute(sa.select(interviews).where(interviews.c.id == identifier))
            .mappings()
            .one()
        )


def _events(engine: Engine) -> list[RowMapping]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(events)).mappings())


def _usage(job_id: str, amount: int = 10) -> UsageRequest:
    return UsageRequest(
        schema_version=1,
        job_id=job_id,
        live_tokens=TokenUsage(
            input_tokens=amount,
            output_tokens=amount * 2,
            cache_read_tokens=amount * 3,
            cache_write_tokens=amount * 4,
        ),
        setup_tokens=None,
        report_tokens=None,
        stt_seconds=float(amount),
        tts_seconds=float(amount * 2),
        agent_minutes=float(amount) / 2,
        report_delivered=False,
        timings=TimingSummary(
            turns=amount,
            median_end_to_first_audio_seconds=0.25,
            p90_end_to_first_audio_seconds=0.5,
        ),
        asked_item_ids=("COMM-1",),
        cv_question_count=1,
    )


def test_visitor_linkage_preserves_history_and_separates_shared_browser(
    postgres_engine: Engine,
) -> None:
    store = AnalyticsStore(postgres_engine)
    visitor, first, second = uuid4(), _user(postgres_engine), _user(postgres_engine)
    store.public_event(visitor, None, uuid4(), "visit")
    store.public_event(visitor, None, uuid4(), "visit")
    assert len(_events(postgres_engine)) == 1
    store.public_event(visitor, first, uuid4(), "setup_started")
    store.public_event(visitor, first, uuid4(), "visit")
    rows = _events(postgres_engine)
    assert {row["type"] for row in rows} == {"visit", "setup_started", "sign_in_success"}
    assert all(row["user_id"] == first for row in rows)
    store.public_event(visitor, second, uuid4(), "setup_started")
    store.public_event(visitor, second, uuid4(), "setup_started")
    rows = _events(postgres_engine)
    assert len(rows) == 5
    assert next(row for row in rows if row["type"] == "visit")["user_id"] == first
    assert {row["user_id"] for row in rows if row["type"] == "setup_started"} == {first, second}


@pytest.mark.parametrize(
    "kind", ["sign_in_success", "interview_counted", "report_delivered", "error", _CANARY]
)
def test_public_clients_cannot_create_authoritative_events(
    postgres_engine: Engine, kind: str
) -> None:
    with pytest.raises(MetadataError):
        AnalyticsStore(postgres_engine).public_event(uuid4(), None, uuid4(), kind)
    assert not _events(postgres_engine)


def test_report_observations_require_owner_and_set_only_download_flag(
    postgres_engine: Engine,
) -> None:
    identifier, owner, _ = _interview(postgres_engine)
    store, visitor = AnalyticsStore(postgres_engine), uuid4()
    initial = dict(_snapshot(postgres_engine, identifier))
    for wrong_owner in (None, _user(postgres_engine)):
        with pytest.raises(MetadataError):
            store.public_event(visitor, wrong_owner, uuid4(), "pdf_downloaded", identifier)
    assert dict(_snapshot(postgres_engine, identifier)) == initial
    assert not _events(postgres_engine)
    store.public_event(visitor, owner, uuid4(), "pdf_downloaded", identifier)
    store.public_event(visitor, owner, uuid4(), "pdf_downloaded", identifier)
    assert dict(_snapshot(postgres_engine, identifier)) == {**initial, "pdf_downloaded": True}
    assert sum(row["type"] == "pdf_downloaded" for row in _events(postgres_engine)) == 1


def test_usage_reordering_preserves_unknowns_and_exact_cumulative_totals(
    postgres_engine: Engine,
) -> None:
    identifier, _, job_id = _interview(postgres_engine)
    store = AnalyticsStore(postgres_engine)

    def cost(value: UsageRequest, row: Mapping[str, object]) -> Decimal:
        assert row["id"] == identifier
        assert value.live_tokens is not None
        return Decimal(value.live_tokens.input_tokens) * Decimal("0.00000125")

    first = _usage(job_id, 20).model_copy(update={"report_delivered": True})
    store.usage(identifier, first, cost)
    older = _usage(job_id, 10).model_copy(update={"asked_item_ids": ("TEAM-1",)})
    merged = store.usage(identifier, older, cost)
    store.usage(identifier, first, cost)
    row = _snapshot(postgres_engine, identifier)
    assert merged.live_tokens == first.live_tokens
    assert row["usage"] == {
        "live": {
            "inputTokens": 20,
            "outputTokens": 40,
            "cacheReadTokens": 60,
            "cacheWriteTokens": 80,
        },
        "setup": None,
        "report": None,
    }
    assert (row["stt_seconds"], row["tts_seconds"], row["agent_minutes"]) == (20, 40, 10)
    assert row["est_cost_usd"] == Decimal("0.00002500")
    assert row["report_delivered"]
    assert row["asked_item_ids"] == ["COMM-1", "TEAM-1"]
    assert row["timings"]["turns"] == 20
    assert sum(row["type"] == "report_delivered" for row in _events(postgres_engine)) == 1


def test_usage_null_does_not_erase_known_zero_and_equal_timing_is_stable(
    postgres_engine: Engine,
) -> None:
    identifier, _, job_id = _interview(postgres_engine)
    store = AnalyticsStore(postgres_engine)
    initial = _usage(job_id).model_copy(update={"setup_tokens": TokenUsage()})
    store.usage(identifier, initial, lambda _value, _row: Decimal(0))
    assert _snapshot(postgres_engine, identifier)["est_cost_usd"] == 0
    changed = _usage(job_id).model_copy(
        update={
            "live_tokens": None,
            "timings": TimingSummary(
                turns=10,
                median_end_to_first_audio_seconds=5.0,
                p90_end_to_first_audio_seconds=7.0,
            ),
        }
    )
    merged = store.usage(identifier, changed)
    assert merged.live_tokens == initial.live_tokens
    assert merged.setup_tokens == TokenUsage()
    assert merged.report_tokens is None
    assert merged.timings == initial.timings
    assert _snapshot(postgres_engine, identifier)["est_cost_usd"] is None


def test_concurrent_usage_and_event_retries_never_add_totals(postgres_engine: Engine) -> None:
    identifier, _, job_id = _interview(postgres_engine)
    store = AnalyticsStore(postgres_engine)

    def submit(amount: int) -> None:
        store.usage(identifier, _usage(job_id, amount))
        store.internal_event(
            EventRequest(
                schema_version=1,
                interview_id=identifier,
                job_id=job_id,
                code="provider_error",
                count=amount,
            )
        )

    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(submit, (20, 5, 30, 20)))
    row = _snapshot(postgres_engine, identifier)
    assert row["usage"]["live"]["inputTokens"] == 30
    assert row["agent_minutes"] == 15
    rows = _events(postgres_engine)
    assert len(rows) == 1 and rows[0]["props"] == {"count": 30}


def test_wrong_jobs_undrawn_ids_invalid_usage_and_prices_roll_back(postgres_engine: Engine) -> None:
    identifier, _, job_id = _interview(postgres_engine)
    store = AnalyticsStore(postgres_engine)
    initial = dict(_snapshot(postgres_engine, identifier))
    for value in (
        _usage("forged-job"),
        _usage(job_id).model_copy(update={"asked_item_ids": ("OTHER-1",)}),
        _usage(job_id).model_copy(update={"stt_seconds": float("nan")}),
        _usage(job_id).model_copy(update={"agent_minutes": -1.0}),
        _usage(job_id).model_copy(update={"cv_question_count": True}),
    ):
        with pytest.raises(MetadataError):
            store.usage(identifier, value)
    for price in (Decimal("NaN"), Decimal("Infinity"), Decimal("-1")):

        def invalid_cost(
            _value: UsageRequest, _row: Mapping[str, object], result: Decimal = price
        ) -> Decimal:
            return result

        with pytest.raises(MetadataError):
            store.usage(identifier, _usage(job_id), invalid_cost)
    with pytest.raises(MetadataError):
        store.internal_event(
            EventRequest(
                schema_version=1,
                interview_id=identifier,
                job_id="forged-job",
                code="provider_error",
                count=1,
            )
        )
    assert dict(_snapshot(postgres_engine, identifier)) == initial
    assert not _events(postgres_engine)


def test_lifecycle_projection_is_retry_safe_and_does_not_mutate_allowance(
    postgres_engine: Engine,
) -> None:
    identifier, _, _ = _interview(postgres_engine)
    with postgres_engine.begin() as connection:
        connection.execute(
            interviews.update()
            .where(interviews.c.id == identifier)
            .values(
                started_at=_NOW,
                ended_at=_NOW,
                counted=True,
                counted_at=_NOW,
                funded_by="free",
                status="completed",
                end_reason="completed",
            )
        )
    initial = dict(_snapshot(postgres_engine, identifier))
    store = AnalyticsStore(postgres_engine)
    store.sync_lifecycle(identifier)
    store.sync_lifecycle(identifier)
    assert dict(_snapshot(postgres_engine, identifier)) == initial
    rows = _events(postgres_engine)
    assert len(rows) == 3
    assert {row["type"] for row in rows} == {
        "interview_started",
        "interview_counted",
        "interview_completed",
    }
    assert all(row["ts"] == _NOW for row in rows)


def test_setup_and_instruction_metadata_preserve_boundaries(postgres_engine: Engine) -> None:
    identifier, _, job_id = _interview(postgres_engine)
    store, visitor = AnalyticsStore(postgres_engine), uuid4()
    store.setup(
        identifier,
        {
            "visitor_id": visitor,
            "specialty_id": "internal-medicine",
            "styles": ("traditional",),
            "live_provider": "anthropic",
            "live_model": "synthetic-model",
        },
    )
    store.instruction(identifier, job_id, "synthetic-other+abcd1234")
    store.instruction(identifier, job_id, "synthetic-other+abcd1234")
    row = _snapshot(postgres_engine, identifier)
    assert row["instruction_version"] == _VERSION
    assert row["instruction_version_agent"] == "synthetic-other+abcd1234"
    assert row["visitor_id"] == visitor and row["live_model"] == "synthetic-model"
    rows = _events(postgres_engine)
    assert len(rows) == 1 and rows[0]["props"] == {"code": "incompatible", "count": 1}
    for fields in ({"content": _CANARY}, {"counted": True}, {"visitor_id": uuid4()}):
        with pytest.raises(MetadataError):
            store.setup(identifier, fields)
    with pytest.raises(MetadataError):
        store.instruction(identifier, "forged-job", _VERSION)


def test_content_sentinels_do_not_enter_rows_logs_or_exception_chains(
    postgres_engine: Engine,
    postgres_server: "PostgresServer",
    caplog: pytest.LogCaptureFixture,
) -> None:
    identifier, _, job_id = _interview(postgres_engine)
    store = AnalyticsStore(postgres_engine)
    invalid = _usage(job_id).model_copy(update={"live_tokens": {"input_tokens": _CANARY}})
    with pytest.raises(MetadataError) as caught:
        store.usage(identifier, invalid)
    assert _CANARY not in str(caught.value)
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    assert _CANARY not in caplog.text
    assert _CANARY not in postgres_server.logs()
    assert _CANARY not in str(dict(_snapshot(postgres_engine, identifier)))
    assert not _events(postgres_engine)


def test_initial_instruction_mismatch_records_without_binding_job(postgres_engine: Engine) -> None:
    identifier, _, job_id = _interview(postgres_engine)
    with postgres_engine.begin() as connection:
        connection.execute(
            interviews.update().where(interviews.c.id == identifier).values(job_id=None)
        )
    store = AnalyticsStore(postgres_engine)
    store.instruction(identifier, job_id, "synthetic-other+abcd1234")
    row = _snapshot(postgres_engine, identifier)
    assert row["job_id"] is None
    assert row["instruction_version_agent"] == "synthetic-other+abcd1234"
    assert _events(postgres_engine)[0]["props"] == {"code": "incompatible", "count": 1}


def test_live_model_identity_is_available_to_first_cost_and_cannot_change(
    postgres_engine: Engine,
) -> None:
    identifier, _, job_id = _interview(postgres_engine)
    store = AnalyticsStore(postgres_engine)
    value = _usage(job_id).model_copy(
        update={"live_provider": "anthropic", "live_model": "claude-haiku-5-5"}
    )

    def cost(merged: UsageRequest, row: Mapping[str, object]) -> Decimal:
        assert merged.live_provider == row["live_provider"] == "anthropic"
        assert merged.live_model == row["live_model"] == "claude-haiku-5-5"
        return Decimal("0.125")

    store.usage(identifier, value, cost)
    merged = store.usage(identifier, _usage(job_id), cost)
    assert merged.live_model == "claude-haiku-5-5"
    assert _snapshot(postgres_engine, identifier)["est_cost_usd"] == Decimal("0.125")
    with postgres_engine.begin() as connection:
        connection.execute(
            interviews.update()
            .where(interviews.c.id == identifier)
            .values(live_model="other-synthetic-model")
        )
    with pytest.raises(MetadataError):
        store.usage(identifier, value)


def test_partial_usage_migration_preserves_totals_and_refuses_lossy_downgrade(
    empty_postgres_engine: Engine,
) -> None:
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).parents[1] / "matchwise_web/db/migrations")
    )
    with empty_postgres_engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0003_allowance_reservations")
    identifier, _, _ = _interview(empty_postgres_engine)
    known = {
        purpose: {
            "inputTokens": 10,
            "outputTokens": 20,
            "cacheReadTokens": 0,
            "cacheWriteTokens": 0,
        }
        for purpose in ("live", "setup", "report")
    }
    with empty_postgres_engine.begin() as connection:
        connection.execute(
            interviews.update().where(interviews.c.id == identifier).values(usage=known)
        )
    initial = dict(_snapshot(empty_postgres_engine, identifier))
    with empty_postgres_engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    assert dict(_snapshot(empty_postgres_engine, identifier)) == initial
    partial = dict(known) | {"setup": None, "report": None}
    with empty_postgres_engine.begin() as connection:
        connection.execute(
            interviews.update().where(interviews.c.id == identifier).values(usage=partial)
        )
    with pytest.raises(RuntimeError, match="partial usage cannot be downgraded"):
        with empty_postgres_engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0003_allowance_reservations")
    assert _snapshot(empty_postgres_engine, identifier)["usage"] == partial
    with empty_postgres_engine.connect() as connection:
        assert connection.execute(
            sa.text("SELECT version_num FROM alembic_version")
        ).scalar_one() == ("0006_privacy_and_specialty_taps")
