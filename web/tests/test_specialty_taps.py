"""Coming-soon taps record which specialty was tapped, from a fixed list (#114)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from matchwise_core.interview_contracts import ContractError
from matchwise_web.admin.models import Filters
from matchwise_web.admin.queries import AdminStore, aggregate
from matchwise_web.admin.seed import VERSION
from matchwise_web.analytics.contracts import ClientEvent
from matchwise_web.analytics.store import AnalyticsStore
from matchwise_web.db.errors import MetadataError
from matchwise_web.db.schema import COMING_SOON_SPECIALTIES, events
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

pytest_plugins = ["postgres_fixtures"]


def event(**changes: object) -> bytes:
    value = {
        "schemaVersion": 1,
        "eventId": str(uuid4()),
        "type": "coming_soon_specialty_tapped",
        "props": {"specialty": "pediatrics"},
    } | changes
    return json.dumps(value).encode()


def test_the_wire_accepts_only_a_listed_specialty_on_a_tap() -> None:
    assert COMING_SOON_SPECIALTIES == (
        "general-surgery",
        "family-medicine",
        "pediatrics",
        "pediatric-neurology",
        "psychiatry",
        "pmr",
    )
    assert ClientEvent.from_json(event()).specialty == "pediatrics"
    assert ClientEvent.from_json(event(props={})).specialty is None
    for invalid in (
        event(props={"specialty": "Pediatrics"}),
        event(props={"specialty": "SYNTHETIC_FREE_TEXT"}),
        event(props={"specialty": 3}),
        event(props={"specialty": "pmr", "extra": "x"}),
        event(type="visit"),
        event(type="coming_soon_viewed"),
    ):
        with pytest.raises(ContractError):
            ClientEvent.from_json(invalid)


def _taps(engine: Engine) -> list[dict[str, object]]:
    with engine.connect() as connection:
        rows = connection.execute(
            sa.select(events.c.props).where(events.c.type == "coming_soon_specialty_tapped")
        )
        return [dict(row.props) for row in rows]


def test_taps_are_stored_once_per_visitor_and_specialty(postgres_engine: Engine) -> None:
    store, visitor = AnalyticsStore(postgres_engine), uuid4()
    for specialty in ("pediatrics", "pediatrics", "psychiatry", None):
        store.public_event(visitor, None, uuid4(), "coming_soon_specialty_tapped", None, specialty)
    stored = sorted(_taps(postgres_engine), key=json.dumps)
    expected = [{}, {"specialty": "pediatrics"}, {"specialty": "psychiatry"}]
    assert stored == sorted(expected, key=json.dumps)
    store.public_event(uuid4(), None, uuid4(), "coming_soon_specialty_tapped", None, "pediatrics")
    assert len(_taps(postgres_engine)) == 4
    for kind, specialty in (
        ("coming_soon_specialty_tapped", "SYNTHETIC_FREE_TEXT"),
        ("coming_soon_viewed", "pediatrics"),
    ):
        with pytest.raises(MetadataError):
            store.public_event(uuid4(), None, uuid4(), kind, None, specialty)


def test_the_database_refuses_any_other_specialty_value(postgres_engine: Engine) -> None:
    for props in ({"specialty": "SYNTHETIC_FREE_TEXT"}, {"specialty": "pmr", "x": 1}, {"x": 1}):
        with pytest.raises(IntegrityError), postgres_engine.begin() as connection:
            connection.execute(
                sa.insert(events).values(
                    id=uuid4(),
                    visitor_id=uuid4(),
                    type="coming_soon_specialty_tapped",
                    props=props,
                )
            )
    with pytest.raises(IntegrityError), postgres_engine.begin() as connection:
        connection.execute(
            sa.insert(events).values(
                id=uuid4(), visitor_id=uuid4(), type="visit", props={"specialty": "pmr"}
            )
        )


def test_admin_dashboard_shows_demand_per_specialty(postgres_engine: Engine) -> None:
    store = AnalyticsStore(postgres_engine)
    for specialty in ("pediatrics", "pediatrics", "psychiatry", None):
        store.public_event(uuid4(), None, uuid4(), "coming_soon_specialty_tapped", None, specialty)
    today = datetime.now(UTC).date()
    filters = Filters(start=today - timedelta(days=1), end=today + timedelta(days=1))
    snapshot = AdminStore(postgres_engine).load(filters, None)
    tables = {
        table.id: table
        for table in aggregate(
            snapshot, filters, instruction_version=VERSION, content_status="unknown", plan=None
        ).tables
    }
    rows = {str(row[0]): row[1] for row in tables["coming_soon"].rows}
    assert rows == {
        "general-surgery": 0,
        "family-medicine": 0,
        "pediatrics": 2,
        "pediatric-neurology": 0,
        "psychiatry": 1,
        "pmr": 0,
        "unattributed": 1,
    }


def test_downgrade_refuses_to_drop_recorded_specialty_taps(
    postgres_engine: Engine, empty_postgres_engine: Engine
) -> None:
    AnalyticsStore(postgres_engine).public_event(
        uuid4(), None, uuid4(), "coming_soon_specialty_tapped", None, "pmr"
    )
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).parents[1] / "matchwise_web/db/migrations")
    )
    with pytest.raises(RuntimeError, match="lossy_downgrade_refused"):
        with empty_postgres_engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0005_admission_pause")
    assert _taps(postgres_engine) == [{"specialty": "pmr"}]
