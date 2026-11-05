"""Dedicated pilot session and throttling metadata; no credential plaintext."""

import sqlalchemy as sa

from .schema import HASH_PATTERN, metadata

auth_sessions = sa.Table(
    "auth_sessions",
    metadata,
    sa.Column("credential_digest", sa.String(64), primary_key=True),
    sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("revoked_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint(f"credential_digest ~ '{HASH_PATTERN}'", name="credential_digest_format"),
    sa.CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
    sa.CheckConstraint(
        "revoked_at IS NULL OR revoked_at >= created_at", name="revocation_after_creation"
    ),
)
sa.Index("ix_auth_sessions_user_id", auth_sessions.c.user_id)
sa.Index("ix_auth_sessions_expires_at", auth_sessions.c.expires_at)

auth_rate_limits = sa.Table(
    "auth_rate_limits",
    metadata,
    sa.Column("key_digest", sa.String(64), primary_key=True),
    sa.Column("attempts", sa.BigInteger, nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint(f"key_digest ~ '{HASH_PATTERN}'", name="key_digest_format"),
    sa.CheckConstraint("attempts >= 0", name="attempts_nonnegative"),
)
sa.Index("ix_auth_rate_limits_expires_at", auth_rate_limits.c.expires_at)
