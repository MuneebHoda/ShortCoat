"""Represent unobserved token purposes as null, preserving numeric allowlists."""

from alembic import op
from sqlalchemy import text

revision: str = "0004_partial_usage"
down_revision: str | None = "0003_allowance_reservations"
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None


def _check(nullable: bool) -> str:
    # Frozen migration contract, deliberately independent of runtime schema helpers.
    purposes = ("live", "setup", "report")
    keys = ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens")

    def exact(value: str, names: tuple[str, ...]) -> str:
        array = "ARRAY[" + ", ".join(f"'{name}'" for name in names) + "]::text[]"
        return (
            f"CASE WHEN jsonb_typeof({value}) = 'object' THEN {value} ?& {array} "
            f"AND {value} - {array} = '{{}}'::jsonb ELSE false END"
        )

    checks = [exact("usage", purposes)]
    for purpose in purposes:
        value = f"(usage->'{purpose}')"
        fields = [exact(value, keys)]
        for key in keys:
            number = f"({value}->'{key}')"
            fields.append(
                f"CASE WHEN jsonb_typeof({number}) = 'number' THEN "
                f"({number})::text ~ '^(0|[1-9][0-9]*)$' AND "
                f"({number})::numeric BETWEEN 0 AND 9007199254740991 ELSE false END"
            )
        known = " AND ".join(fields)
        checks.append(f"({value} = 'null'::jsonb OR ({known}))" if nullable else f"({known})")
    return "usage IS NULL OR (" + " AND ".join(checks) + ")"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_interviews_usage_shape"), "interviews", type_="check")
    op.create_check_constraint(op.f("ck_interviews_usage_shape"), "interviews", _check(True))


def downgrade() -> None:
    op.execute("LOCK TABLE interviews IN ACCESS EXCLUSIVE MODE")
    partial = (
        op.get_bind()
        .execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM interviews WHERE usage->'live' = 'null'::jsonb "
                "OR usage->'setup' = 'null'::jsonb OR usage->'report' = 'null'::jsonb)"
            )
        )
        .scalar_one()
    )
    if partial:
        raise RuntimeError("database: partial usage cannot be downgraded")
    op.drop_constraint(op.f("ck_interviews_usage_shape"), "interviews", type_="check")
    op.create_check_constraint(op.f("ck_interviews_usage_shape"), "interviews", _check(False))
