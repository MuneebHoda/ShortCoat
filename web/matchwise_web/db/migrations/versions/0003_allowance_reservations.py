"""Durable reservation anchor and one active interview per user."""

from alembic import op
from sqlalchemy import text

revision: str = "0003_allowance_reservations"
down_revision: str | None = "0002_pilot_auth"
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None


def upgrade() -> None:
    # Existing metadata has no reservation timestamp. Migration time is only a
    # conservative initial liveness anchor, never a fabricated trusted heartbeat.
    op.execute(
        "ALTER TABLE interviews ADD COLUMN reserved_at TIMESTAMP WITH TIME ZONE "
        "DEFAULT now() NOT NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_interviews_active_user ON interviews (user_id) "
        "WHERE status IN ('pending', 'started')"
    )


def downgrade() -> None:
    op.execute("LOCK TABLE interviews IN ACCESS EXCLUSIVE MODE")
    populated = op.get_bind().execute(text("SELECT EXISTS (SELECT 1 FROM interviews)")).scalar_one()
    if populated:
        raise RuntimeError("database: populated reservation metadata cannot be downgraded")
    op.drop_index("uq_interviews_active_user", table_name="interviews")
    op.drop_column("interviews", "reserved_at")
