"""Own the read-only query connection and encode aggregate CSV safely."""

import csv
import io

from sqlalchemy import Engine

from ..config import WebSettings
from ..db import create_metadata_engine
from .models import ContentStatus, Dashboard, Filters, Plan
from .queries import AdminStore, aggregate


class AdminService:
    def __init__(
        self,
        store: AdminStore,
        *,
        instruction_version: str,
        content_status: ContentStatus,
        plan: Plan | None = None,
        owned_engine: Engine | None = None,
    ) -> None:
        self.store = store
        self.instruction_version = instruction_version
        self.content_status = content_status
        self.plan = plan
        self._owned_engine = owned_engine

    @classmethod
    def from_settings(cls, settings: WebSettings, version: str) -> "AdminService | None":
        if settings.database_url is None:
            return None
        engine = create_metadata_engine(settings.database_url)
        plan = (
            Plan.from_json(settings.admin_plan_json.get_secret_value(), max_bytes=2048)
            if settings.admin_plan_json
            else None
        )
        return cls(
            AdminStore(engine),
            instruction_version=version,
            content_status=settings.admin_content_status,
            plan=plan,
            owned_engine=engine,
        )

    def dashboard(self, filters: Filters) -> Dashboard:
        return aggregate(
            self.store.load(filters, self.plan),
            filters,
            instruction_version=self.instruction_version,
            content_status=self.content_status,
            plan=self.plan,
        )

    def close(self) -> None:
        if self._owned_engine is not None:
            self._owned_engine.dispose()


def spreadsheet_cell(value: object) -> str:
    if value is None:
        return ""
    text = str(value)
    if isinstance(value, str) and (
        text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n"))
    ):
        return "'" + text
    return text


def export_csv(dashboard: Dashboard) -> bytes:
    """Normalized aggregate tables; row is a table-local ordinal, never an ID."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(("table", "start", "end", "specialty", "row", "column", "value"))
    filters = dashboard.filters
    prefix = (filters.start.isoformat(), filters.end.isoformat(), filters.specialty or "all")
    for table in dashboard.tables:
        for index, row in enumerate(table.rows, start=1):
            for column, value in zip(table.columns, row, strict=True):
                writer.writerow(
                    tuple(
                        spreadsheet_cell(cell)
                        for cell in (
                            table.id,
                            *prefix,
                            index,
                            column,
                            value,
                        )
                    )
                )
        writer.writerow(
            tuple(
                spreadsheet_cell(cell)
                for cell in (
                    table.id,
                    *prefix,
                    "",
                    "note",
                    table.note,
                )
            )
        )
    for column, value in (
        ("Instruction version", dashboard.instruction_version),
        ("Content status", dashboard.content_status),
    ):
        writer.writerow(("content", *prefix, 1, column, spreadsheet_cell(value)))
    return buffer.getvalue().encode("utf-8-sig")
