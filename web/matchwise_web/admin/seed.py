"""Offline synthetic dashboard seed. No connection, account data or credentials."""

import argparse
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from .models import Dashboard, Filters, Plan
from .queries import Snapshot, aggregate

VERSION = "synthetic-v1+1234abcd"


def _id(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


def synthetic_plan() -> Plan:
    return Plan(
        verified_on=date(2026, 11, 1),
        period_start=date(2026, 11, 1),
        period_end=date(2026, 12, 1),
        included_agent_minutes=Decimal("40"),
    )


def synthetic_snapshot() -> Snapshot:
    """Fixed facts, with tests asserting independently calculated results."""
    anchor = datetime(2026, 11, 1, 12, tzinfo=UTC)
    rows: list[dict[str, Any]] = []
    for number, status, specialty, duration, minutes, cost, latency in (
        (1, "completed", "internal-medicine", 600, 10, "1.25", 0.2),
        (2, "failed", "internal-medicine", 300, 5, ".75", 0.6),
        (3, "completed", "general-surgery", 1200, 20, "2", 1.0),
        (4, "pending", "internal-medicine", 0, 0, None, None),
    ):
        timestamp = anchor + timedelta(days=number // 3)
        rows.append(
            {
                "id": _id(number),
                "user_id": _id(number + 10),
                "reserved_at": timestamp,
                "started_at": timestamp if status != "pending" else None,
                "ended_at": timestamp + timedelta(seconds=duration)
                if status != "pending"
                else None,
                "status": status,
                "counted": status == "completed",
                "specialty_id": specialty,
                "styles": ("traditional", "behavioral") if number == 1 else ("traditional",),
                "duration_sec": duration,
                "avatar_mode": "audio_only_fallback" if number == 2 else "none",
                "agent_minutes": minutes,
                "usage": {"live": None, "setup": None, "report": None} if cost else None,
                "live_provider": "anthropic",
                "live_model": "synthetic-live",
                "report_provider": "anthropic",
                "report_model": "synthetic-report",
                "timings": {
                    "turns": 2,
                    "medianEndToFirstAudioSeconds": latency,
                    "p90EndToFirstAudioSeconds": latency,
                }
                if latency
                else None,
                "est_cost_usd": Decimal(cost) if cost else None,
                "instruction_version": VERSION,
                "instruction_version_agent": VERSION if cost else None,
                "pdf_downloaded": number == 1,
                "report_delivered": status == "completed",
                "error_code": "provider_error" if number == 2 else None,
            }
        )
    observed: list[dict[str, Any]] = []
    for kind, numbers in (
        ("visit", (1, 2, 4)),
        ("sign_in_success", (1, 2, 4)),
        ("setup_started", (1, 2)),
    ):
        for number in numbers:
            observed.append(
                {
                    "type": kind,
                    "visitor_id": _id(number + 20),
                    "user_id": _id(number + 10),
                    "interview_id": None,
                    "props": {},
                    "ts": anchor,
                }
            )
    for kind, props in (
        ("interviewers_busy", {}),
        ("coming_soon_specialty_tapped", {}),
        ("error", {"code": "provider_error", "count": 4}),
        ("report_undelivered", {"count": 2}),
    ):
        observed.append(
            {
                "type": kind,
                "visitor_id": _id(22),
                "user_id": _id(12),
                "interview_id": _id(2) if props else None,
                "props": props,
                "ts": anchor,
            }
        )
    answers: list[dict[str, Any]] = []
    for number, context, before, after, useful, realism, pay, band in (
        (1, "pre_interview", 2, None, None, None, None, None),
        (1, "post_report", None, 4, 5, 4, "yes", "10"),
        (2, "post_report", None, 3, None, 2, None, None),
        (3, "pre_interview", 3, None, None, None, None, None),
        (3, "post_report", None, 2, 3, None, "maybe", "20_plus"),
        (4, "coming_soon", None, None, None, None, "no", "5"),
    ):
        answers.append(
            {
                "id": _id(100 + len(answers)),
                "user_id": _id(number + 10),
                "interview_id": _id(number) if context != "coming_soon" else None,
                "context": context,
                "confidence_before": before,
                "confidence_after": after,
                "usefulness": useful,
                "realism": realism,
                "would_pay": pay,
                "price_band": band,
                "created_at": anchor
                + timedelta(days=number // 3, minutes=30 if context == "post_report" else 0),
            }
        )
    return Snapshot(
        rows,
        observed,
        answers,
        [row for row in answers if row["context"] == "pre_interview"],
        frozenset({_id(11), _id(12), _id(13)}),
        35,
        3,
        1,
        error_interviews=[row for row in rows if row["error_code"] is not None],
    )


def synthetic_dashboard() -> Dashboard:
    return aggregate(
        synthetic_snapshot(),
        Filters(start=date(2026, 11, 1), end=date(2026, 11, 3)),
        instruction_version=VERSION,
        content_status="draft",
        plan=synthetic_plan(),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write-preview",
        action="store_true",
        help="Write aggregate JSON to the local client development fixture.",
    )
    arguments = parser.parse_args()
    if os.environ.get("APP_ENV", "development") != "development":
        parser.error("Synthetic seed is development-only.")
    serialized = synthetic_dashboard().model_dump_json(by_alias=True, indent=2) + "\n"
    if arguments.write_preview:
        # Fixed repository-relative output only. No database URL, migration,
        # configurable destination, .env loading, or live seed mode exists.
        root = Path(__file__).resolve().parents[3]
        target = root / "client/src/admin/preview.json"
        if not (root / "pyproject.toml").is_file():
            parser.error("Run from a source checkout.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(serialized, encoding="utf-8", newline="\n")
    else:
        print(serialized, end="")


if __name__ == "__main__":
    main()
