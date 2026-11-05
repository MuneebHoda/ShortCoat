"""Dedicated durable pilot sessions and fixed-window auth throttling metadata."""

from alembic import op
from sqlalchemy import text

revision: str = "0002_pilot_auth"
down_revision: str | None = "0001_metadata"
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE auth_sessions (
            credential_digest VARCHAR(64) NOT NULL,
            user_id UUID NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            revoked_at TIMESTAMP WITH TIME ZONE,
            CONSTRAINT pk_auth_sessions PRIMARY KEY (credential_digest),
            CONSTRAINT fk_auth_sessions_user_id_users FOREIGN KEY (user_id)
                REFERENCES users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_auth_sessions_credential_digest_format
                CHECK (credential_digest ~ '^[0-9a-f]{64}$'),
            CONSTRAINT ck_auth_sessions_expiry_after_creation CHECK (expires_at > created_at),
            CONSTRAINT ck_auth_sessions_revocation_after_creation
                CHECK (revoked_at IS NULL OR revoked_at >= created_at)
        )
        """
    )
    op.execute("CREATE INDEX ix_auth_sessions_user_id ON auth_sessions (user_id)")
    op.execute("CREATE INDEX ix_auth_sessions_expires_at ON auth_sessions (expires_at)")
    op.execute(
        """
        CREATE TABLE auth_rate_limits (
            key_digest VARCHAR(64) NOT NULL,
            attempts BIGINT NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            CONSTRAINT pk_auth_rate_limits PRIMARY KEY (key_digest),
            CONSTRAINT ck_auth_rate_limits_key_digest_format
                CHECK (key_digest ~ '^[0-9a-f]{64}$'),
            CONSTRAINT ck_auth_rate_limits_attempts_nonnegative CHECK (attempts >= 0)
        )
        """
    )
    op.execute("CREATE INDEX ix_auth_rate_limits_expires_at ON auth_rate_limits (expires_at)")


def downgrade() -> None:
    op.execute("LOCK TABLE auth_sessions, auth_rate_limits IN ACCESS EXCLUSIVE MODE")
    populated = (
        op.get_bind()
        .execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM auth_sessions) "
                "OR EXISTS (SELECT 1 FROM auth_rate_limits)"
            )
        )
        .scalar_one()
    )
    if populated:
        raise RuntimeError("database: populated authentication metadata cannot be downgraded")
    op.drop_table("auth_rate_limits")
    op.drop_table("auth_sessions")
