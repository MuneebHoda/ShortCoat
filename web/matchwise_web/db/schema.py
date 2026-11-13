"""PostgreSQL metadata only; authentication/accounting policies belong to their services."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

HASH_PATTERN = r"^[0-9a-f]{64}$"
IDENTIFIER_PATTERN = r"^[A-Za-z0-9_-]{1,128}$"
MODEL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
ITEM_ID_PATTERN = r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$"
INSTRUCTION_VERSION_PATTERN = r"^[A-Za-z0-9._-]{1,71}\+[0-9a-f]{8}$"

STATUSES = ("pending", "started", "completed", "ended_early", "failed", "abandoned")
END_REASONS = ("completed", "user_ended", "hard_stop", "error")
FUNDED_BY = ("free", "grant", "none")
AVATAR_MODES = ("boston_health_ai", "audio_only_fallback", "none")
SPECIALTIES = ("internal-medicine", "general-surgery")
STYLES = ("traditional", "behavioral", "situational_ethics")
APPLICANT_TYPES = ("us_md", "us_do", "img")
PROGRAM_TYPES = ("university", "university_affiliated_community", "community")
PROVIDERS = ("anthropic", "openai", "google", "openai_compatible", "illinois_chat")
AGENT_EVENT_TYPES = (
    "start_failed",
    "context_lost",
    "provider_error",
    "client_disconnected",
    "invalid_control",
    "report_undelivered",
    "report_unavailable",
    "cleanup_failed",
)
ERROR_CODES = (
    "unavailable",
    "unauthorized",
    "invalid_message",
    "stale",
    "busy",
    "provider_error",
    "client_disconnected",
    "technical_failure",
    "incompatible",
    "start_failed",
    "agent_lost",
    "context_lost",
    "invalid_control",
    "report_undelivered",
    "report_unavailable",
    "cleanup_failed",
)
EVENT_TYPES = (
    "visit",
    "sign_in_attempt",
    "sign_in_success",
    "setup_started",
    "coming_soon_specialty_tapped",
    "interview_started",
    "interview_counted",
    "interview_completed",
    "interview_ended_early",
    "interview_failed",
    "interviewers_busy",
    "report_delivered",
    "report_viewed",
    "pdf_downloaded",
    "survey_submitted",
    "coming_soon_viewed",
    "error",
    *AGENT_EVENT_TYPES,
)
SURVEY_CONTEXTS = ("pre_interview", "post_report", "coming_soon")
WOULD_PAY = ("yes", "maybe", "no")
PRICE_BANDS = ("5", "10", "15", "20_plus", "wont_pay")

metadata = sa.MetaData(
    naming_convention={
        "pk": "pk_%(table_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "ix": "ix_%(table_name)s_%(column_0_name)s",
    }
)


def _values(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def _enum(column: str, values: tuple[str, ...]) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"{column} IN ({_values(values)})", name=f"{column}_values")


def _regex(column: str, pattern: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"{column} ~ '{pattern}'", name=f"{column}_format")


def _counter(column: str, maximum: int = 9007199254740991) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"{column} BETWEEN 0 AND {maximum}", name=f"{column}_range")


def _json_integer(expression: str, maximum: int = 9007199254740991) -> str:
    return (
        f"CASE WHEN jsonb_typeof({expression}) = 'number' "
        f"THEN ({expression})::text ~ '^(0|[1-9][0-9]*)$' "
        f"AND ({expression})::numeric BETWEEN 0 AND {maximum} ELSE false END"
    )


def _json_seconds(expression: str) -> str:
    return (
        f"CASE WHEN jsonb_typeof({expression}) = 'number' "
        f"THEN ({expression})::numeric BETWEEN 0 AND 86400 ELSE false END"
    )


def _exact_keys(expression: str, keys: tuple[str, ...]) -> str:
    array = f"ARRAY[{_values(keys)}]::text[]"
    return (
        f"CASE WHEN jsonb_typeof({expression}) = 'object' THEN {expression} ?& {array} "
        f"AND {expression} - {array} = '{{}}'::jsonb ELSE false END"
    )


_token_keys = ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens")
_usage_checks = [_exact_keys("usage", ("live", "setup", "report"))]
for _purpose in ("live", "setup", "report"):
    _object = f"(usage->'{_purpose}')"
    _known = [_exact_keys(_object, _token_keys)]
    _known.extend(_json_integer(f"({_object}->'{key}')") for key in _token_keys)
    _usage_checks.append(f"({_object} = 'null'::jsonb OR (" + " AND ".join(_known) + "))")
USAGE_CHECK = "usage IS NULL OR (" + " AND ".join(_usage_checks) + ")"

_median = "(timings->'medianEndToFirstAudioSeconds')"
_p90 = "(timings->'p90EndToFirstAudioSeconds')"
TIMINGS_CHECK = (
    "timings IS NULL OR ("
    + " AND ".join(
        (
            _exact_keys(
                "timings", ("turns", "medianEndToFirstAudioSeconds", "p90EndToFirstAudioSeconds")
            ),
            _json_integer("(timings->'turns')"),
            "CASE WHEN timings->'turns' = '0'::jsonb "
            f"THEN {_median} = 'null'::jsonb AND {_p90} = 'null'::jsonb "
            f"ELSE {_json_seconds(_median)} AND {_json_seconds(_p90)} "
            f"AND {_p90}::numeric >= {_median}::numeric END",
        )
    )
    + ")"
)

# Coming-soon specialties whose taps are counted per specialty (#114, owner decision
# 2026-11-12). A fixed enum, never free text. Older taps have empty properties.
COMING_SOON_SPECIALTIES = (
    "general-surgery",
    "family-medicine",
    "pediatrics",
    "pediatric-neurology",
    "psychiatry",
    "pmr",
)

EVENT_PROPS_CHECK = (
    "CASE WHEN type = 'error' THEN "
    + _exact_keys("props", ("code", "count"))
    + " AND jsonb_typeof(props->'code') = 'string' "
    + f"AND props->>'code' IN ({_values(ERROR_CODES)}) AND "
    + _json_integer("(props->'count')", 1000000)
    + f" WHEN type IN ({_values(AGENT_EVENT_TYPES)}) THEN "
    + _exact_keys("props", ("count",))
    + " AND "
    + _json_integer("(props->'count')", 1000000)
    + " WHEN type = 'coming_soon_specialty_tapped' THEN props = '{}'::jsonb OR ("
    + _exact_keys("props", ("specialty",))
    + " AND jsonb_typeof(props->'specialty') = 'string' "
    + f"AND props->>'specialty' IN ({_values(COMING_SOON_SPECIALTIES)}))"
    + " ELSE props = '{}'::jsonb END"
)

# CHECKs cannot contain subqueries; this immutable helper validates bounded ID arrays.
ITEM_IDS_FUNCTION_SQL = f"""
CREATE FUNCTION shortcoat_valid_item_ids(value text[]) RETURNS boolean
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
SELECT COALESCE(array_ndims(value), 1) = 1
 AND cardinality(value) <= 64
 AND NOT EXISTS (SELECT 1 FROM unnest(value) AS item
                 WHERE item IS NULL OR length(item) > 128 OR item !~ '{ITEM_ID_PATTERN}')
 AND cardinality(value) = (SELECT count(DISTINCT item) FROM unnest(value) AS item)
$$
"""

users = sa.Table(
    "users",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("email_hash", sa.String(64), nullable=False, unique=True),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    ),
    sa.Column("last_seen_at", sa.DateTime(timezone=True)),
    _regex("email_hash", HASH_PATTERN),
    sa.CheckConstraint(
        "last_seen_at IS NULL OR last_seen_at >= created_at", name="seen_after_creation"
    ),
)

grants = sa.Table(
    "grants",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    sa.Column("granted_by_hash", sa.String(64), nullable=False),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    ),
    sa.Column("used_at", sa.DateTime(timezone=True)),
    sa.UniqueConstraint("id", "user_id", name="uq_grants_id_user_id"),
    _regex("granted_by_hash", HASH_PATTERN),
    sa.CheckConstraint("used_at IS NULL OR used_at >= created_at", name="used_after_creation"),
)
sa.Index("ix_grants_user_id_used_at", grants.c.user_id, grants.c.used_at)

interviews = sa.Table(
    "interviews",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    sa.Column("visitor_id", sa.Uuid),
    sa.Column("livekit_room", sa.String(39), unique=True),
    sa.Column("dispatch_id", sa.String(128), unique=True),
    sa.Column("job_id", sa.String(128), unique=True),
    sa.Column("grant_id", sa.Uuid, unique=True),
    sa.Column(
        "reserved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    ),
    sa.Column("started_at", sa.DateTime(timezone=True)),
    sa.Column("ended_at", sa.DateTime(timezone=True)),
    sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
    sa.Column("end_reason", sa.String(16)),
    sa.Column("error_code", sa.String(32)),
    sa.Column("last_progress_at", sa.DateTime(timezone=True)),
    sa.Column("counted", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("counted_at", sa.DateTime(timezone=True)),
    sa.Column("funded_by", sa.String(8), nullable=False, server_default="none"),
    sa.Column(
        "drawn_item_ids", ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'::text[]")
    ),
    sa.Column(
        "asked_item_ids", ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'::text[]")
    ),
    sa.Column("optional_item_id", sa.String(128)),
    sa.Column("cv_question_count", sa.Integer, nullable=False, server_default="0"),
    sa.Column("red_flag_asked", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("specialty_id", sa.String(32)),
    sa.Column("styles", ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'::text[]")),
    sa.Column("target_minutes", sa.Integer),
    sa.Column("applicant_type", sa.String(8)),
    sa.Column("program_type", sa.String(40)),
    sa.Column("program_tailored", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("cv_provided", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("personal_statement_provided", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("camera_enabled", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("avatar_mode", sa.String(24), nullable=False, server_default="none"),
    sa.Column("turns", sa.BigInteger, nullable=False, server_default="0"),
    sa.Column("duration_sec", sa.Double, nullable=False, server_default="0"),
    sa.Column("agent_minutes", sa.Double, nullable=False, server_default="0"),
    sa.Column("live_provider", sa.String(32)),
    sa.Column("live_model", sa.String(128)),
    sa.Column("plan_model", sa.String(128)),
    sa.Column("report_provider", sa.String(32)),
    sa.Column("report_model", sa.String(128)),
    sa.Column("instruction_version", sa.String(80)),
    sa.Column("instruction_version_agent", sa.String(80)),
    sa.Column("stt_seconds", sa.Double, nullable=False, server_default="0"),
    sa.Column("tts_seconds", sa.Double, nullable=False, server_default="0"),
    sa.Column("usage", JSONB(none_as_null=True)),
    sa.Column("timings", JSONB(none_as_null=True)),
    sa.Column("est_cost_usd", sa.Numeric(18, 8)),
    sa.Column("report_delivered", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("pdf_downloaded", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.UniqueConstraint("id", "user_id", name="uq_interviews_id_user_id"),
    sa.ForeignKeyConstraint(
        ["grant_id", "user_id"],
        ["grants.id", "grants.user_id"],
        ondelete="RESTRICT",
        name="fk_interviews_grant_owner",
    ),
    _enum("status", STATUSES),
    _enum("end_reason", END_REASONS),
    _enum("error_code", ERROR_CODES),
    _enum("funded_by", FUNDED_BY),
    _enum("avatar_mode", AVATAR_MODES),
    _enum("specialty_id", SPECIALTIES),
    _enum("applicant_type", APPLICANT_TYPES),
    _enum("program_type", PROGRAM_TYPES),
    _enum("live_provider", PROVIDERS),
    _enum("report_provider", PROVIDERS),
    _regex("dispatch_id", IDENTIFIER_PATTERN),
    _regex("job_id", IDENTIFIER_PATTERN),
    _regex("optional_item_id", ITEM_ID_PATTERN),
    _regex("live_model", MODEL_PATTERN),
    _regex("plan_model", MODEL_PATTERN),
    _regex("report_model", MODEL_PATTERN),
    _regex("instruction_version", INSTRUCTION_VERSION_PATTERN),
    _regex("instruction_version_agent", INSTRUCTION_VERSION_PATTERN),
    _counter("cv_question_count", 1000000),
    _counter("turns"),
    _counter("duration_sec", 86400),
    _counter("agent_minutes", 1440),
    _counter("stt_seconds", 86400),
    _counter("tts_seconds", 86400),
    sa.CheckConstraint("target_minutes IN (15, 30)", name="target_minutes_values"),
    sa.CheckConstraint(
        "livekit_room IS NULL OR livekit_room = 'mw-' || id::text", name="room_binding"
    ),
    sa.CheckConstraint("shortcoat_valid_item_ids(drawn_item_ids)", name="drawn_item_ids_valid"),
    sa.CheckConstraint("shortcoat_valid_item_ids(asked_item_ids)", name="asked_item_ids_valid"),
    sa.CheckConstraint(
        "array_position(styles, NULL) IS NULL AND "
        "COALESCE(array_ndims(styles), 1) = 1 AND "
        "styles <@ ARRAY['traditional','behavioral','situational_ethics']::text[] AND "
        "cardinality(styles) = "
        "(CASE WHEN 'traditional' = ANY(styles) THEN 1 ELSE 0 END + "
        "CASE WHEN 'behavioral' = ANY(styles) THEN 1 ELSE 0 END + "
        "CASE WHEN 'situational_ethics' = ANY(styles) THEN 1 ELSE 0 END)",
        name="styles_valid",
    ),
    sa.CheckConstraint("counted = (counted_at IS NOT NULL)", name="counted_timestamp"),
    sa.CheckConstraint("NOT counted OR funded_by IN ('free','grant')", name="counted_funding"),
    sa.CheckConstraint("funded_by <> 'grant' OR grant_id IS NOT NULL", name="grant_funding_link"),
    sa.CheckConstraint(
        "started_at IS NULL OR ended_at IS NULL OR ended_at >= started_at", name="end_time_order"
    ),
    sa.CheckConstraint(
        "started_at IS NULL OR last_progress_at IS NULL OR last_progress_at >= started_at",
        name="progress_time_order",
    ),
    sa.CheckConstraint(
        "started_at IS NULL OR counted_at IS NULL OR counted_at >= started_at",
        name="counted_time_order",
    ),
    sa.CheckConstraint(
        "status <> 'pending' OR (started_at IS NULL AND ended_at IS NULL)", name="pending_times"
    ),
    sa.CheckConstraint(
        "status <> 'started' OR (started_at IS NOT NULL AND ended_at IS NULL)", name="started_times"
    ),
    sa.CheckConstraint(
        "status IN ('pending','started') OR (ended_at IS NOT NULL AND end_reason IS NOT NULL)",
        name="terminal_time",
    ),
    sa.CheckConstraint(
        "status NOT IN ('pending','started') OR end_reason IS NULL", name="nonterminal_reason"
    ),
    sa.CheckConstraint(
        "status <> 'completed' OR (started_at IS NOT NULL AND end_reason IS NOT NULL "
        "AND end_reason IN ('completed','hard_stop'))",
        name="completed_lifecycle",
    ),
    sa.CheckConstraint(
        "error_code IS NULL OR (end_reason IS NOT NULL AND end_reason = 'error')",
        name="error_reason",
    ),
    sa.CheckConstraint(
        "est_cost_usd IS NULL OR (est_cost_usd <> 'NaN'::numeric AND est_cost_usd >= 0)",
        name="cost_nonnegative",
    ),
    sa.CheckConstraint(USAGE_CHECK, name="usage_shape"),
    sa.CheckConstraint(TIMINGS_CHECK, name="timings_shape"),
)
sa.Index("ix_interviews_user_id_counted_at", interviews.c.user_id, interviews.c.counted_at)
sa.Index(
    "ix_interviews_status_last_progress_at", interviews.c.status, interviews.c.last_progress_at
)
sa.Index("ix_interviews_visitor_id", interviews.c.visitor_id)
sa.Index(
    "uq_interviews_active_user",
    interviews.c.user_id,
    unique=True,
    postgresql_where=interviews.c.status.in_(("pending", "started")),
)

events = sa.Table(
    "events",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("ts", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.Column("visitor_id", sa.Uuid, nullable=False),
    sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT")),
    sa.Column("interview_id", sa.Uuid, sa.ForeignKey("interviews.id", ondelete="RESTRICT")),
    sa.Column("type", sa.String(40), nullable=False),
    sa.Column("props", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    sa.ForeignKeyConstraint(
        ["interview_id", "user_id"],
        ["interviews.id", "interviews.user_id"],
        ondelete="RESTRICT",
        name="fk_events_interview_owner",
    ),
    _enum("type", EVENT_TYPES),
    sa.CheckConstraint(EVENT_PROPS_CHECK, name="props_shape"),
)
sa.Index("ix_events_type_ts", events.c.type, events.c.ts)
sa.Index("ix_events_visitor_id_ts", events.c.visitor_id, events.c.ts)
sa.Index("ix_events_user_id", events.c.user_id)
sa.Index("ix_events_interview_id", events.c.interview_id)

surveys = sa.Table(
    "surveys",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    sa.Column("interview_id", sa.Uuid, sa.ForeignKey("interviews.id", ondelete="RESTRICT")),
    sa.Column("context", sa.String(16), nullable=False),
    sa.Column("confidence_before", sa.SmallInteger),
    sa.Column("usefulness", sa.SmallInteger),
    sa.Column("realism", sa.SmallInteger),
    sa.Column("confidence_after", sa.SmallInteger),
    sa.Column("would_pay", sa.String(8)),
    sa.Column("price_band", sa.String(8)),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    ),
    sa.ForeignKeyConstraint(
        ["interview_id", "user_id"],
        ["interviews.id", "interviews.user_id"],
        ondelete="RESTRICT",
        name="fk_surveys_interview_owner",
    ),
    _enum("context", SURVEY_CONTEXTS),
    _enum("would_pay", WOULD_PAY),
    _enum("price_band", PRICE_BANDS),
    *(
        sa.CheckConstraint(f"{column} BETWEEN 1 AND 5", name=f"{column}_range")
        for column in ("confidence_before", "usefulness", "realism", "confidence_after")
    ),
)
sa.Index(
    "ix_surveys_user_id_context_created_at",
    surveys.c.user_id,
    surveys.c.context,
    surveys.c.created_at,
)
sa.Index("ix_surveys_interview_id", surveys.c.interview_id)

login_tokens = sa.Table(
    "login_tokens",
    metadata,
    sa.Column("token_hash", sa.String(64), primary_key=True),
    sa.Column("email_hash", sa.String(64), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("used_at", sa.DateTime(timezone=True)),
    _regex("token_hash", HASH_PATTERN),
    _regex("email_hash", HASH_PATTERN),
    sa.CheckConstraint("used_at IS NULL OR used_at <= expires_at", name="used_before_expiry"),
)
sa.Index("ix_login_tokens_email_hash", login_tokens.c.email_hash)
sa.Index("ix_login_tokens_expires_at", login_tokens.c.expires_at)

# Release admission control (#109, decision D3). Metadata only: no identities.
admission_state = sa.Table(
    "admission_state",
    metadata,
    sa.Column("id", sa.SmallInteger, primary_key=True),
    sa.Column("paused", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column(
        "changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    ),
    sa.CheckConstraint("id = 1", name="single_row"),
)

admission_changes = sa.Table(
    "admission_changes",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column(
        "changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    ),
    sa.Column("previous", sa.Boolean, nullable=False),
    sa.Column("paused", sa.Boolean, nullable=False),
    sa.CheckConstraint("paused <> previous", name="is_change"),
)
sa.Index("ix_admission_changes_changed_at", admission_changes.c.changed_at)

# Privacy notice acknowledgement (#114). Metadata only: which notice version an
# account accepted and when. Once per version; a new version prompts again.
privacy_acknowledgements = sa.Table(
    "privacy_acknowledgements",
    metadata,
    sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    sa.Column("notice_version", sa.SmallInteger, nullable=False),
    sa.Column(
        "acknowledged_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    ),
    sa.PrimaryKeyConstraint("user_id", "notice_version"),
    sa.CheckConstraint("notice_version BETWEEN 1 AND 1000", name="version_range"),
)
