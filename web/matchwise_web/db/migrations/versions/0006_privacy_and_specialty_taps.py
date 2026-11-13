"""Pilot journey metadata (#114): privacy acknowledgements and specialty taps.

- `privacy_acknowledgements`: which notice version an account accepted and when.
- `events.props` for `coming_soon_specialty_tapped` may name the specialty from a
  fixed list; older taps keep empty properties.

Metadata only. Run by hand while drained (decision D4).
"""

from alembic import op
from sqlalchemy import text

revision: str = "0006_privacy_and_specialty_taps"
down_revision: str | None = "0005_admission_pause"
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None

_PROPS_BEFORE = (
    "CASE WHEN type = 'error' THEN CASE WHEN jsonb_typeof(props) = 'object' THEN props ?& ARR"
    "AY['code', 'count']::text[] AND props - ARRAY['code', 'count']::text[] = '{}'::jsonb ELS"
    "E false END AND jsonb_typeof(props->'code') = 'string' AND props->>'code' IN ('unavailab"
    "le', 'unauthorized', 'invalid_message', 'stale', 'busy', 'provider_error', 'client_disco"
    "nnected', 'technical_failure', 'incompatible', 'start_failed', 'agent_lost', 'context_lo"
    "st', 'invalid_control', 'report_undelivered', 'report_unavailable', 'cleanup_failed') AN"
    "D CASE WHEN jsonb_typeof((props->'count')) = 'number' THEN ((props->'count'))::text ~ '^"
    "(0|[1-9][0-9]*)$' AND ((props->'count'))::numeric BETWEEN 0 AND 1000000 ELSE false END W"
    "HEN type IN ('start_failed', 'context_lost', 'provider_error', 'client_disconnected', 'i"
    "nvalid_control', 'report_undelivered', 'report_unavailable', 'cleanup_failed') THEN CASE"
    " WHEN jsonb_typeof(props) = 'object' THEN props ?& ARRAY['count']::text[] AND props - AR"
    "RAY['count']::text[] = '{}'::jsonb ELSE false END AND CASE WHEN jsonb_typeof((props->'co"
    "unt')) = 'number' THEN ((props->'count'))::text ~ '^(0|[1-9][0-9]*)$' AND ((props->'coun"
    "t'))::numeric BETWEEN 0 AND 1000000 ELSE false END ELSE props = '{}'::jsonb END"
)
_PROPS_AFTER = (
    "CASE WHEN type = 'error' THEN CASE WHEN jsonb_typeof(props) = 'object' THEN props ?& ARR"
    "AY['code', 'count']::text[] AND props - ARRAY['code', 'count']::text[] = '{}'::jsonb ELS"
    "E false END AND jsonb_typeof(props->'code') = 'string' AND props->>'code' IN ('unavailab"
    "le', 'unauthorized', 'invalid_message', 'stale', 'busy', 'provider_error', 'client_disco"
    "nnected', 'technical_failure', 'incompatible', 'start_failed', 'agent_lost', 'context_lo"
    "st', 'invalid_control', 'report_undelivered', 'report_unavailable', 'cleanup_failed') AN"
    "D CASE WHEN jsonb_typeof((props->'count')) = 'number' THEN ((props->'count'))::text ~ '^"
    "(0|[1-9][0-9]*)$' AND ((props->'count'))::numeric BETWEEN 0 AND 1000000 ELSE false END W"
    "HEN type IN ('start_failed', 'context_lost', 'provider_error', 'client_disconnected', 'i"
    "nvalid_control', 'report_undelivered', 'report_unavailable', 'cleanup_failed') THEN CASE"
    " WHEN jsonb_typeof(props) = 'object' THEN props ?& ARRAY['count']::text[] AND props - AR"
    "RAY['count']::text[] = '{}'::jsonb ELSE false END AND CASE WHEN jsonb_typeof((props->'co"
    "unt')) = 'number' THEN ((props->'count'))::text ~ '^(0|[1-9][0-9]*)$' AND ((props->'coun"
    "t'))::numeric BETWEEN 0 AND 1000000 ELSE false END WHEN type = 'coming_soon_specialty_ta"
    "pped' THEN props = '{}'::jsonb OR (CASE WHEN jsonb_typeof(props) = 'object' THEN props ?"
    "& ARRAY['specialty']::text[] AND props - ARRAY['specialty']::text[] = '{}'::jsonb ELSE f"
    "alse END AND jsonb_typeof(props->'specialty') = 'string' AND props->>'specialty' IN ('ge"
    "neral-surgery', 'family-medicine', 'pediatrics', 'pediatric-neurology', 'psychiatry', 'p"
    "mr')) ELSE props = '{}'::jsonb END"
)


def upgrade() -> None:
    op.execute(
        "CREATE TABLE privacy_acknowledgements ("
        "user_id UUID NOT NULL, "
        "notice_version SMALLINT NOT NULL, "
        "acknowledged_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, "
        "CONSTRAINT pk_privacy_acknowledgements PRIMARY KEY (user_id, notice_version), "
        "CONSTRAINT fk_privacy_acknowledgements_user_id_users FOREIGN KEY (user_id) "
        "REFERENCES users (id) ON DELETE RESTRICT, "
        "CONSTRAINT ck_privacy_acknowledgements_version_range "
        "CHECK (notice_version BETWEEN 1 AND 1000))"
    )
    op.execute("ALTER TABLE events DROP CONSTRAINT ck_events_props_shape")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT ck_events_props_shape CHECK ({_PROPS_AFTER})")


def downgrade() -> None:
    connection = op.get_bind()
    # Refuse a lossy downgrade: recorded acknowledgements or specialty taps would be lost.
    populated = connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM privacy_acknowledgements) OR EXISTS ("
            "SELECT 1 FROM events WHERE type = 'coming_soon_specialty_tapped' "
            "AND props <> '{}'::jsonb)"
        )
    ).scalar_one()
    if populated:
        raise RuntimeError("lossy_downgrade_refused")
    op.execute("ALTER TABLE events DROP CONSTRAINT ck_events_props_shape")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT ck_events_props_shape CHECK ({_PROPS_BEFORE})")
    op.drop_table("privacy_acknowledgements")
