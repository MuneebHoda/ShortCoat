"""Independently calculated synthetic aggregates and spreadsheet safety."""

import csv
import io
import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from matchwise_web.admin.models import Filters
from matchwise_web.admin.queries import Snapshot, aggregate
from matchwise_web.admin.seed import (
    VERSION,
    main,
    synthetic_dashboard,
    synthetic_plan,
    synthetic_snapshot,
)
from matchwise_web.admin.service import export_csv, spreadsheet_cell
from matchwise_web.config import WebSettings
from matchwise_web.db.schema import COMING_SOON_SPECIALTIES


def test_every_panel_has_independent_known_counts_and_costs() -> None:
    tables = {table.id: table for table in synthetic_dashboard().tables}
    assert len(tables) == 15
    assert tables["funnel"].rows == (
        ("Visitors", 3, "distinct visitors"),
        ("Signed in", 3, "distinct users"),
        ("Started setup", 2, "distinct visitors"),
        ("Started an interview", 3, "interviews"),
        ("Completed", 2, "interviews"),
        ("Downloaded report", 1, "interviews"),
        ("Signed in but never started", 1, "distinct users as of period end"),
    )
    usage = {row[0]: row[1:] for row in tables["usage"].rows}
    assert usage["Completion rate"] == (2 / 3, 3)
    assert usage["Average duration seconds"] == (700.0, 3)
    assert usage["Currently counted"] == (2, 4)
    assert usage["Audio-only fallback rate"] == (1 / 3, 3)
    assert usage["All interviewers busy"] == (1, None)
    assert usage["Report undelivered interviews"] == (1, None)
    assert tables["daily"].rows == (("2026-11-01", 2, 2, 1), ("2026-11-02", 2, 1, 1))
    assert tables["specialties"].rows == (("general-surgery", 1, 4), ("internal-medicine", 3, 4))
    assert tables["styles"].rows == (("behavioral", 1, 4), ("traditional", 4, 4))
    # One older empty-props tap: every listed specialty reads 0 (#114).
    assert tables["coming_soon"].rows == (
        *((name, 0) for name in COMING_SOON_SPECIALTIES),
        ("unattributed", 1),
    )
    ratings = {(row[0], row[1]): row[2:] for row in tables["surveys"].rows}
    assert ratings["post_report", "usefulness"] == (4.0, 2, 3)
    assert ratings["post_report", "realism"] == (3.0, 2, 3)
    assert ratings["post_report", "confidence_after"] == (3.0, 3, 3)
    assert tables["confidence"].rows == ((2, 2.5, 3.0, 0.5, 1),)
    willingness = {row[:2]: row[2:] for row in tables["willingness"].rows}
    assert willingness["post_report", "yes"] == (1, 2, 0.5)
    assert willingness["post_report", "maybe"] == (1, 2, 0.5)
    assert willingness["post_report", "unanswered"] == (1, 2, None)
    assert ("post_report", "10", 1, 3) in tables["price_bands"].rows
    assert ("coming_soon", "5", 1, 1) in tables["price_bands"].rows
    assert tables["costs"].rows == ((4, 2, 3, 1, 4.0, 4 / 3, None, None),)
    model = dict(zip(tables["models"].columns, tables["models"].rows[0], strict=True))
    assert model["Completion rate"] == 2 / 3
    assert model["Usefulness mean"] == 4.0 and model["Usefulness sample"] == 2
    assert model["Median interview-median latency seconds"] == 0.6
    assert model["Latency sample"] == 3
    assert tables["errors"].rows == (
        ("2026-11-01", "audio_only_fallback", 1),
        ("2026-11-01", "provider_error", 4),
        ("2026-11-01", "report_undelivered", 2),
    )
    assert tables["versions"].rows == ((VERSION, VERSION, 3), (VERSION, "unknown", 1))
    assert tables["plan"].rows[0][3:] == (40.0, 35, 3, 1, None, "80% warning")


def test_zero_price_is_known_but_missing_price_blocks_cohort_unit_costs() -> None:
    original = synthetic_snapshot()
    rows = [dict(row, est_cost_usd=0) for row in original.interviews]
    data = replace(original, interviews=rows, plan_unknown=0, plan_minutes=32)
    tables = {
        table.id: table
        for table in aggregate(
            data,
            synthetic_dashboard().filters,
            instruction_version=VERSION,
            content_status="reviewed",
            plan=synthetic_plan(),
        ).tables
    }
    assert tables["costs"].rows == ((4, 2, 4, 0, 0.0, 0.0, 0.0, 0.0),)
    assert tables["plan"].rows[0][-2:] == (0.8, "80% warning")


def test_no_data_preserves_zero_counts_null_rates_and_unconfigured_metadata() -> None:
    empty = Snapshot([], [], [], [], frozenset())
    dashboard = aggregate(
        empty,
        Filters(start=date(2026, 11, 1), end=date(2026, 11, 1)),
        instruction_version=VERSION,
        content_status="unknown",
        plan=None,
    )
    tables = {table.id: table for table in dashboard.tables}
    assert tables["costs"].rows == ((0, 0, 0, 0, None, None, None, None),)
    assert ("Completion rate", None, 0) in tables["usage"].rows
    assert tables["daily"].rows == ()
    assert tables["confidence"].rows == ((0, None, None, None, 0),)
    assert all(value is None for value in tables["plan"].rows[0])
    assert dashboard.content_status == "unknown"


def test_duplicate_or_out_of_order_surveys_never_fabricate_confidence_pairs() -> None:
    original = synthetic_snapshot()
    extra = dict(original.pre_surveys[0])
    data = replace(original, pre_surveys=[*original.pre_surveys, extra])
    table = next(
        table
        for table in aggregate(
            data,
            synthetic_dashboard().filters,
            instruction_version=VERSION,
            content_status="unknown",
            plan=None,
        ).tables
        if table.id == "confidence"
    )
    assert table.rows == ((1, 3.0, 2.0, -1.0, 2),)


@pytest.mark.parametrize(
    "value", ["=1+1", " +SUM(A1)", "-1+2", "@SUM(A1)", "\tcmd", "\rcmd", "\ncmd"]
)
def test_spreadsheet_text_cells_are_formula_escaped(value: str) -> None:
    assert spreadsheet_cell(value) == "'" + value
    assert spreadsheet_cell(-1.5) == "-1.5"


def test_csv_has_only_normalized_aggregate_fields_and_honors_filters() -> None:
    dashboard = synthetic_dashboard()
    raw = export_csv(dashboard)
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    assert set(rows[0]) == {"table", "start", "end", "specialty", "row", "column", "value"}
    assert all(row["start"] == "2026-11-01" and row["end"] == "2026-11-03" for row in rows)
    assert {row["table"] for row in rows} == {table.id for table in dashboard.tables} | {"content"}
    assert b"00000000-0000-4000-8000-" not in raw
    assert b"email" not in raw and b"user_id" not in raw and b"interview_id" not in raw
    assert any(row["column"] == "Known USD subtotal" and row["value"] == "4.0" for row in rows)


def test_seed_preview_is_reproducible_and_refuses_production(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.argv", ["seed"])
    monkeypatch.setenv("APP_ENV", "development")
    main()
    assert json.loads(capsys.readouterr().out) == json.loads(
        Path("client/src/admin/preview.json").read_text(encoding="utf-8")
    )
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(SystemExit) as caught:
        main()
    assert caught.value.code == 2


def test_plan_settings_are_validated_without_assuming_a_tier() -> None:
    assert WebSettings.from_environment({"MOCK_MODE": "true"}).admin_plan_json is None
    assert WebSettings.from_environment(
        {"MOCK_MODE": "true", "ADMIN_PLAN_JSON": synthetic_plan().model_dump_json(by_alias=True)}
    )
    with pytest.raises(ValueError, match="ADMIN_PLAN_JSON"):
        WebSettings.from_environment(
            {"MOCK_MODE": "true", "ADMIN_PLAN_JSON": '{"includedAgentMinutes":0}'}
        )
