"""Admission pause state and its content-free change log (#109, decision D3)."""

from alembic import op

revision: str = "0005_admission_pause"
down_revision: str | None = "0004_partial_usage"
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None


def upgrade() -> None:
    # Exactly one row: whether new interview starts are paused, and since when.
    op.execute(
        "CREATE TABLE admission_state ("
        "id SMALLINT NOT NULL, "
        "paused BOOLEAN DEFAULT false NOT NULL, "
        "changed_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, "
        "CONSTRAINT pk_admission_state PRIMARY KEY (id), "
        "CONSTRAINT ck_admission_state_single_row CHECK (id = 1))"
    )
    op.execute("INSERT INTO admission_state (id, paused) VALUES (1, false)")
    # Append-only, identity-free record of each actual change (time and on/off).
    op.execute(
        "CREATE TABLE admission_changes ("
        "id UUID NOT NULL, "
        "changed_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, "
        "previous BOOLEAN NOT NULL, "
        "paused BOOLEAN NOT NULL, "
        "CONSTRAINT pk_admission_changes PRIMARY KEY (id), "
        "CONSTRAINT ck_admission_changes_is_change CHECK (paused <> previous))"
    )
    op.execute("CREATE INDEX ix_admission_changes_changed_at ON admission_changes (changed_at)")


def downgrade() -> None:
    op.drop_index("ix_admission_changes_changed_at", table_name="admission_changes")
    op.drop_table("admission_changes")
    op.drop_table("admission_state")
