"""Initial metadata-only baseline. This revision is a fixed schema snapshot."""

from alembic import op
from sqlalchemy import text

revision: str = "0001_metadata"
down_revision: str | None = None
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute(
        r"""
        CREATE FUNCTION shortcoat_valid_item_ids(value text[]) RETURNS boolean
        LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
        SELECT COALESCE(array_ndims(value), 1) = 1
         AND cardinality(value) <= 64
         AND NOT EXISTS (SELECT 1 FROM unnest(value) AS item
                         WHERE item IS NULL OR length(item) > 128 OR item !~
        '^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$')
         AND cardinality(value) = (SELECT count(DISTINCT item) FROM unnest(value) AS item)
        $$
        """
    )
    op.execute(
        r"""
        CREATE TABLE login_tokens (
            token_hash VARCHAR(64) NOT NULL,
            email_hash VARCHAR(64) NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            used_at TIMESTAMP WITH TIME ZONE,
            CONSTRAINT pk_login_tokens PRIMARY KEY (token_hash),
            CONSTRAINT ck_login_tokens_token_hash_format CHECK (token_hash ~ '^[0-9a-f]{64}$'),
            CONSTRAINT ck_login_tokens_email_hash_format CHECK (email_hash ~ '^[0-9a-f]{64}$'),
            CONSTRAINT ck_login_tokens_used_before_expiry CHECK (used_at IS NULL OR used_at <=
        expires_at)
        )
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_login_tokens_email_hash ON login_tokens (email_hash)
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_login_tokens_expires_at ON login_tokens (expires_at)
        """
    )
    op.execute(
        r"""
        CREATE TABLE users (
            id UUID NOT NULL,
            email_hash VARCHAR(64) NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            last_seen_at TIMESTAMP WITH TIME ZONE,
            CONSTRAINT pk_users PRIMARY KEY (id),
            CONSTRAINT ck_users_email_hash_format CHECK (email_hash ~ '^[0-9a-f]{64}$'),
            CONSTRAINT ck_users_seen_after_creation CHECK (last_seen_at IS NULL OR last_seen_at
        >= created_at),
            CONSTRAINT uq_users_email_hash UNIQUE (email_hash)
        )
        """
    )
    op.execute(
        r"""
        CREATE TABLE grants (
            id UUID NOT NULL,
            user_id UUID NOT NULL,
            granted_by_hash VARCHAR(64) NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            used_at TIMESTAMP WITH TIME ZONE,
            CONSTRAINT pk_grants PRIMARY KEY (id),
            CONSTRAINT uq_grants_id_user_id UNIQUE (id, user_id),
            CONSTRAINT ck_grants_granted_by_hash_format CHECK (granted_by_hash ~
        '^[0-9a-f]{64}$'),
            CONSTRAINT ck_grants_used_after_creation CHECK (used_at IS NULL OR used_at >=
        created_at),
            CONSTRAINT fk_grants_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON
        DELETE RESTRICT
        )
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_grants_user_id_used_at ON grants (user_id, used_at)
        """
    )
    op.execute(
        r"""
        CREATE TABLE interviews (
            id UUID NOT NULL,
            user_id UUID NOT NULL,
            visitor_id UUID,
            livekit_room VARCHAR(39),
            dispatch_id VARCHAR(128),
            job_id VARCHAR(128),
            grant_id UUID,
            started_at TIMESTAMP WITH TIME ZONE,
            ended_at TIMESTAMP WITH TIME ZONE,
            status VARCHAR(16) DEFAULT 'pending' NOT NULL,
            end_reason VARCHAR(16),
            error_code VARCHAR(32),
            last_progress_at TIMESTAMP WITH TIME ZONE,
            counted BOOLEAN DEFAULT false NOT NULL,
            counted_at TIMESTAMP WITH TIME ZONE,
            funded_by VARCHAR(8) DEFAULT 'none' NOT NULL,
            drawn_item_ids TEXT[] DEFAULT '{}'::text[] NOT NULL,
            asked_item_ids TEXT[] DEFAULT '{}'::text[] NOT NULL,
            optional_item_id VARCHAR(128),
            cv_question_count INTEGER DEFAULT '0' NOT NULL,
            red_flag_asked BOOLEAN DEFAULT false NOT NULL,
            specialty_id VARCHAR(32),
            styles TEXT[] DEFAULT '{}'::text[] NOT NULL,
            target_minutes INTEGER,
            applicant_type VARCHAR(8),
            program_type VARCHAR(40),
            program_tailored BOOLEAN DEFAULT false NOT NULL,
            cv_provided BOOLEAN DEFAULT false NOT NULL,
            personal_statement_provided BOOLEAN DEFAULT false NOT NULL,
            camera_enabled BOOLEAN DEFAULT false NOT NULL,
            avatar_mode VARCHAR(24) DEFAULT 'none' NOT NULL,
            turns BIGINT DEFAULT '0' NOT NULL,
            duration_sec DOUBLE PRECISION DEFAULT '0' NOT NULL,
            agent_minutes DOUBLE PRECISION DEFAULT '0' NOT NULL,
            live_provider VARCHAR(32),
            live_model VARCHAR(128),
            plan_model VARCHAR(128),
            report_provider VARCHAR(32),
            report_model VARCHAR(128),
            instruction_version VARCHAR(80),
            instruction_version_agent VARCHAR(80),
            stt_seconds DOUBLE PRECISION DEFAULT '0' NOT NULL,
            tts_seconds DOUBLE PRECISION DEFAULT '0' NOT NULL,
            usage JSONB,
            timings JSONB,
            est_cost_usd NUMERIC(18, 8),
            report_delivered BOOLEAN DEFAULT false NOT NULL,
            pdf_downloaded BOOLEAN DEFAULT false NOT NULL,
            CONSTRAINT pk_interviews PRIMARY KEY (id),
            CONSTRAINT uq_interviews_id_user_id UNIQUE (id, user_id),
            CONSTRAINT fk_interviews_grant_owner FOREIGN KEY(grant_id, user_id) REFERENCES
        grants (id, user_id) ON DELETE RESTRICT,
            CONSTRAINT ck_interviews_status_values CHECK (status IN ('pending', 'started',
        'completed', 'ended_early', 'failed', 'abandoned')),
            CONSTRAINT ck_interviews_end_reason_values CHECK (end_reason IN ('completed',
        'user_ended', 'hard_stop', 'error')),
            CONSTRAINT ck_interviews_error_code_values CHECK (error_code IN ('unavailable',
        'unauthorized', 'invalid_message', 'stale', 'busy', 'provider_error',
        'client_disconnected', 'technical_failure', 'incompatible', 'start_failed',
        'agent_lost', 'context_lost', 'invalid_control', 'report_undelivered',
        'report_unavailable', 'cleanup_failed')),
            CONSTRAINT ck_interviews_funded_by_values CHECK (funded_by IN ('free', 'grant',
        'none')),
            CONSTRAINT ck_interviews_avatar_mode_values CHECK (avatar_mode IN
        ('boston_health_ai', 'audio_only_fallback', 'none')),
            CONSTRAINT ck_interviews_specialty_id_values CHECK (specialty_id IN
        ('internal-medicine', 'general-surgery')),
            CONSTRAINT ck_interviews_applicant_type_values CHECK (applicant_type IN ('us_md',
        'us_do', 'img')),
            CONSTRAINT ck_interviews_program_type_values CHECK (program_type IN ('university',
        'university_affiliated_community', 'community')),
            CONSTRAINT ck_interviews_live_provider_values CHECK (live_provider IN ('anthropic',
        'openai', 'google', 'openai_compatible', 'illinois_chat')),
            CONSTRAINT ck_interviews_report_provider_values CHECK (report_provider IN
        ('anthropic', 'openai', 'google', 'openai_compatible', 'illinois_chat')),
            CONSTRAINT ck_interviews_dispatch_id_format CHECK (dispatch_id ~
        '^[A-Za-z0-9_-]{1,128}$'),
            CONSTRAINT ck_interviews_job_id_format CHECK (job_id ~
        '^[A-Za-z0-9_-]{1,128}$'),
            CONSTRAINT ck_interviews_optional_item_id_format CHECK (optional_item_id ~
        '^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$'),
            CONSTRAINT ck_interviews_live_model_format CHECK (live_model ~
        '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
            CONSTRAINT ck_interviews_plan_model_format CHECK (plan_model ~
        '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
            CONSTRAINT ck_interviews_report_model_format CHECK (report_model ~
        '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
            CONSTRAINT ck_interviews_instruction_version_format CHECK (instruction_version ~
        '^[A-Za-z0-9._-]{1,71}\+[0-9a-f]{8}$'),
            CONSTRAINT ck_interviews_instruction_version_agent_format CHECK
        (instruction_version_agent ~ '^[A-Za-z0-9._-]{1,71}\+[0-9a-f]{8}$'),
            CONSTRAINT ck_interviews_cv_question_count_range CHECK (cv_question_count BETWEEN 0
        AND 1000000),
            CONSTRAINT ck_interviews_turns_range CHECK (turns BETWEEN 0 AND 9007199254740991),
            CONSTRAINT ck_interviews_duration_sec_range CHECK (duration_sec BETWEEN 0 AND
        86400),
            CONSTRAINT ck_interviews_agent_minutes_range CHECK (agent_minutes BETWEEN 0 AND
        1440),
            CONSTRAINT ck_interviews_stt_seconds_range CHECK (stt_seconds BETWEEN 0 AND 86400),
            CONSTRAINT ck_interviews_tts_seconds_range CHECK (tts_seconds BETWEEN 0 AND 86400),
            CONSTRAINT ck_interviews_target_minutes_values CHECK (target_minutes IN (15, 30)),
            CONSTRAINT ck_interviews_room_binding CHECK (livekit_room IS NULL OR livekit_room =
        'mw-' || id::text),
            CONSTRAINT ck_interviews_drawn_item_ids_valid CHECK
        (shortcoat_valid_item_ids(drawn_item_ids)),
            CONSTRAINT ck_interviews_asked_item_ids_valid CHECK
        (shortcoat_valid_item_ids(asked_item_ids)),
            CONSTRAINT ck_interviews_styles_valid CHECK (array_position(styles, NULL) IS NULL
        AND COALESCE(array_ndims(styles), 1) = 1 AND styles <@
        ARRAY['traditional','behavioral','situational_ethics']::text[] AND cardinality(styles) =
        (CASE WHEN 'traditional' = ANY(styles) THEN 1 ELSE 0 END + CASE WHEN 'behavioral' =
        ANY(styles) THEN 1 ELSE 0 END + CASE WHEN 'situational_ethics' = ANY(styles) THEN 1 ELSE
        0 END)),
            CONSTRAINT ck_interviews_counted_timestamp CHECK (counted = (counted_at IS NOT
        NULL)),
            CONSTRAINT ck_interviews_counted_funding CHECK (NOT counted OR funded_by IN
        ('free','grant')),
            CONSTRAINT ck_interviews_grant_funding_link CHECK (funded_by <> 'grant' OR grant_id
        IS NOT NULL),
            CONSTRAINT ck_interviews_end_time_order CHECK (started_at IS NULL OR ended_at IS
        NULL OR ended_at >= started_at),
            CONSTRAINT ck_interviews_progress_time_order CHECK (started_at IS NULL OR
        last_progress_at IS NULL OR last_progress_at >= started_at),
            CONSTRAINT ck_interviews_counted_time_order CHECK (started_at IS NULL OR
        counted_at IS NULL OR counted_at >= started_at),
            CONSTRAINT ck_interviews_pending_times CHECK (status <> 'pending' OR (started_at IS
        NULL AND ended_at IS NULL)),
            CONSTRAINT ck_interviews_started_times CHECK (status <> 'started' OR (started_at IS
        NOT NULL AND ended_at IS NULL)),
            CONSTRAINT ck_interviews_terminal_time CHECK (status IN ('pending','started') OR
        (ended_at IS NOT NULL AND end_reason IS NOT NULL)),
            CONSTRAINT ck_interviews_nonterminal_reason CHECK (status NOT IN
        ('pending','started') OR end_reason IS NULL),
            CONSTRAINT ck_interviews_completed_lifecycle CHECK (status <> 'completed' OR
        (started_at IS NOT NULL AND end_reason IS NOT NULL AND end_reason IN
        ('completed','hard_stop'))),
            CONSTRAINT ck_interviews_error_reason CHECK (error_code IS NULL OR (end_reason IS
        NOT NULL AND end_reason = 'error')),
            CONSTRAINT ck_interviews_cost_nonnegative CHECK (est_cost_usd IS NULL OR
        (est_cost_usd <> 'NaN'::numeric AND est_cost_usd >= 0)),
            CONSTRAINT ck_interviews_usage_shape CHECK (usage IS NULL OR (CASE WHEN
        jsonb_typeof(usage) = 'object' THEN usage ?& ARRAY['live', 'setup', 'report']::text[]
        AND usage - ARRAY['live', 'setup', 'report']::text[] = '{}'::jsonb ELSE false END AND
        CASE WHEN jsonb_typeof((usage->'live')) = 'object' THEN (usage->'live') ?&
        ARRAY['inputTokens', 'outputTokens', 'cacheReadTokens', 'cacheWriteTokens']::text[] AND
        (usage->'live') - ARRAY['inputTokens', 'outputTokens', 'cacheReadTokens',
        'cacheWriteTokens']::text[] = '{}'::jsonb ELSE false END AND CASE WHEN
        jsonb_typeof(((usage->'live')->'inputTokens')) = 'number' THEN
        (((usage->'live')->'inputTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'live')->'inputTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE false
        END AND CASE WHEN jsonb_typeof(((usage->'live')->'outputTokens')) = 'number' THEN
        (((usage->'live')->'outputTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'live')->'outputTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE false
        END AND CASE WHEN jsonb_typeof(((usage->'live')->'cacheReadTokens')) = 'number' THEN
        (((usage->'live')->'cacheReadTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'live')->'cacheReadTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE
        false END AND CASE WHEN jsonb_typeof(((usage->'live')->'cacheWriteTokens')) = 'number'
        THEN (((usage->'live')->'cacheWriteTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'live')->'cacheWriteTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE
        false END AND CASE WHEN jsonb_typeof((usage->'setup')) = 'object' THEN (usage->'setup')
        ?& ARRAY['inputTokens', 'outputTokens', 'cacheReadTokens', 'cacheWriteTokens']::text[]
        AND (usage->'setup') - ARRAY['inputTokens', 'outputTokens', 'cacheReadTokens',
        'cacheWriteTokens']::text[] = '{}'::jsonb ELSE false END AND CASE WHEN
        jsonb_typeof(((usage->'setup')->'inputTokens')) = 'number' THEN
        (((usage->'setup')->'inputTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'setup')->'inputTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE false
        END AND CASE WHEN jsonb_typeof(((usage->'setup')->'outputTokens')) = 'number' THEN
        (((usage->'setup')->'outputTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'setup')->'outputTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE false
        END AND CASE WHEN jsonb_typeof(((usage->'setup')->'cacheReadTokens')) = 'number' THEN
        (((usage->'setup')->'cacheReadTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'setup')->'cacheReadTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE
        false END AND CASE WHEN jsonb_typeof(((usage->'setup')->'cacheWriteTokens')) = 'number'
        THEN (((usage->'setup')->'cacheWriteTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'setup')->'cacheWriteTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE
        false END AND CASE WHEN jsonb_typeof((usage->'report')) = 'object' THEN
        (usage->'report') ?& ARRAY['inputTokens', 'outputTokens', 'cacheReadTokens',
        'cacheWriteTokens']::text[] AND (usage->'report') - ARRAY['inputTokens', 'outputTokens',
        'cacheReadTokens', 'cacheWriteTokens']::text[] = '{}'::jsonb ELSE false END AND CASE
        WHEN jsonb_typeof(((usage->'report')->'inputTokens')) = 'number' THEN
        (((usage->'report')->'inputTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'report')->'inputTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE false
        END AND CASE WHEN jsonb_typeof(((usage->'report')->'outputTokens')) = 'number' THEN
        (((usage->'report')->'outputTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'report')->'outputTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE false
        END AND CASE WHEN jsonb_typeof(((usage->'report')->'cacheReadTokens')) = 'number' THEN
        (((usage->'report')->'cacheReadTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'report')->'cacheReadTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE
        false END AND CASE WHEN jsonb_typeof(((usage->'report')->'cacheWriteTokens')) = 'number'
        THEN (((usage->'report')->'cacheWriteTokens'))::text ~ '^(0|[1-9][0-9]*)$' AND
        (((usage->'report')->'cacheWriteTokens'))::numeric BETWEEN 0 AND 9007199254740991 ELSE
        false END)),
            CONSTRAINT ck_interviews_timings_shape CHECK (timings IS NULL OR (CASE WHEN
        jsonb_typeof(timings) = 'object' THEN timings ?& ARRAY['turns',
        'medianEndToFirstAudioSeconds', 'p90EndToFirstAudioSeconds']::text[] AND timings -
        ARRAY['turns', 'medianEndToFirstAudioSeconds', 'p90EndToFirstAudioSeconds']::text[] =
        '{}'::jsonb ELSE false END AND CASE WHEN jsonb_typeof((timings->'turns')) = 'number'
        THEN ((timings->'turns'))::text ~ '^(0|[1-9][0-9]*)$' AND ((timings->'turns'))::numeric
        BETWEEN 0 AND 9007199254740991 ELSE false END AND CASE WHEN timings->'turns' =
        '0'::jsonb THEN (timings->'medianEndToFirstAudioSeconds') = 'null'::jsonb AND
        (timings->'p90EndToFirstAudioSeconds') = 'null'::jsonb ELSE CASE WHEN
        jsonb_typeof((timings->'medianEndToFirstAudioSeconds')) = 'number' THEN
        ((timings->'medianEndToFirstAudioSeconds'))::numeric BETWEEN 0 AND 86400 ELSE false END
        AND CASE WHEN jsonb_typeof((timings->'p90EndToFirstAudioSeconds')) = 'number' THEN
        ((timings->'p90EndToFirstAudioSeconds'))::numeric BETWEEN 0 AND 86400 ELSE false END AND
        (timings->'p90EndToFirstAudioSeconds')::numeric >=
        (timings->'medianEndToFirstAudioSeconds')::numeric END)),
            CONSTRAINT fk_interviews_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON
        DELETE RESTRICT,
            CONSTRAINT uq_interviews_livekit_room UNIQUE (livekit_room),
            CONSTRAINT uq_interviews_dispatch_id UNIQUE (dispatch_id),
            CONSTRAINT uq_interviews_job_id UNIQUE (job_id),
            CONSTRAINT uq_interviews_grant_id UNIQUE (grant_id)
        )
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_interviews_status_last_progress_at ON interviews (status,
        last_progress_at)
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_interviews_user_id_counted_at ON interviews (user_id, counted_at)
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_interviews_visitor_id ON interviews (visitor_id)
        """
    )
    op.execute(
        r"""
        CREATE TABLE events (
            id UUID NOT NULL,
            ts TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            visitor_id UUID NOT NULL,
            user_id UUID,
            interview_id UUID,
            type VARCHAR(40) NOT NULL,
            props JSONB DEFAULT '{}'::jsonb NOT NULL,
            CONSTRAINT pk_events PRIMARY KEY (id),
            CONSTRAINT fk_events_interview_owner FOREIGN KEY(interview_id, user_id) REFERENCES
        interviews (id, user_id) ON DELETE RESTRICT,
            CONSTRAINT ck_events_type_values CHECK (type IN ('visit', 'sign_in_attempt',
        'sign_in_success', 'setup_started', 'coming_soon_specialty_tapped', 'interview_started',
        'interview_counted', 'interview_completed', 'interview_ended_early', 'interview_failed',
        'interviewers_busy', 'report_delivered', 'report_viewed', 'pdf_downloaded',
        'survey_submitted', 'coming_soon_viewed', 'error', 'start_failed', 'context_lost',
        'provider_error', 'client_disconnected', 'invalid_control', 'report_undelivered',
        'report_unavailable', 'cleanup_failed')),
            CONSTRAINT ck_events_props_shape CHECK (CASE WHEN type = 'error' THEN CASE WHEN
        jsonb_typeof(props) = 'object' THEN props ?& ARRAY['code', 'count']::text[] AND props -
        ARRAY['code', 'count']::text[] = '{}'::jsonb ELSE false END AND
        jsonb_typeof(props->'code') = 'string' AND props->>'code' IN ('unavailable',
        'unauthorized', 'invalid_message', 'stale', 'busy', 'provider_error',
        'client_disconnected', 'technical_failure', 'incompatible', 'start_failed',
        'agent_lost', 'context_lost', 'invalid_control', 'report_undelivered',
        'report_unavailable', 'cleanup_failed') AND CASE WHEN jsonb_typeof((props->'count')) =
        'number' THEN ((props->'count'))::text ~ '^(0|[1-9][0-9]*)$' AND
        ((props->'count'))::numeric BETWEEN 0 AND 1000000 ELSE false END WHEN type IN
        ('start_failed', 'context_lost', 'provider_error', 'client_disconnected',
        'invalid_control', 'report_undelivered', 'report_unavailable', 'cleanup_failed') THEN
        CASE WHEN jsonb_typeof(props) = 'object' THEN props ?& ARRAY['count']::text[] AND props
        - ARRAY['count']::text[] = '{}'::jsonb ELSE false END AND CASE WHEN
        jsonb_typeof((props->'count')) = 'number' THEN ((props->'count'))::text ~
        '^(0|[1-9][0-9]*)$' AND ((props->'count'))::numeric BETWEEN 0 AND 1000000 ELSE false END
        ELSE props = '{}'::jsonb END),
            CONSTRAINT fk_events_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON
        DELETE RESTRICT,
            CONSTRAINT fk_events_interview_id_interviews FOREIGN KEY(interview_id) REFERENCES
        interviews (id) ON DELETE RESTRICT
        )
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_events_interview_id ON events (interview_id)
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_events_type_ts ON events (type, ts)
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_events_user_id ON events (user_id)
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_events_visitor_id_ts ON events (visitor_id, ts)
        """
    )
    op.execute(
        r"""
        CREATE TABLE surveys (
            id UUID NOT NULL,
            user_id UUID NOT NULL,
            interview_id UUID,
            context VARCHAR(16) NOT NULL,
            confidence_before SMALLINT,
            usefulness SMALLINT,
            realism SMALLINT,
            confidence_after SMALLINT,
            would_pay VARCHAR(8),
            price_band VARCHAR(8),
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_surveys PRIMARY KEY (id),
            CONSTRAINT fk_surveys_interview_owner FOREIGN KEY(interview_id, user_id) REFERENCES
        interviews (id, user_id) ON DELETE RESTRICT,
            CONSTRAINT ck_surveys_context_values CHECK (context IN ('pre_interview',
        'post_report', 'coming_soon')),
            CONSTRAINT ck_surveys_would_pay_values CHECK (would_pay IN ('yes', 'maybe', 'no')),
            CONSTRAINT ck_surveys_price_band_values CHECK (price_band IN ('5', '10', '15',
        '20_plus', 'wont_pay')),
            CONSTRAINT ck_surveys_confidence_before_range CHECK (confidence_before BETWEEN 1 AND
        5),
            CONSTRAINT ck_surveys_usefulness_range CHECK (usefulness BETWEEN 1 AND 5),
            CONSTRAINT ck_surveys_realism_range CHECK (realism BETWEEN 1 AND 5),
            CONSTRAINT ck_surveys_confidence_after_range CHECK (confidence_after BETWEEN 1 AND
        5),
            CONSTRAINT fk_surveys_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON
        DELETE RESTRICT,
            CONSTRAINT fk_surveys_interview_id_interviews FOREIGN KEY(interview_id) REFERENCES
        interviews (id) ON DELETE RESTRICT
        )
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_surveys_interview_id ON surveys (interview_id)
        """
    )
    op.execute(
        r"""
        CREATE INDEX ix_surveys_user_id_context_created_at ON surveys (user_id, context,
        created_at)
        """
    )


def downgrade() -> None:
    # Prevent a concurrent insert between the emptiness check and table removal.
    op.execute(
        "LOCK TABLE users, grants, interviews, events, surveys, login_tokens "
        "IN ACCESS EXCLUSIVE MODE"
    )
    populated = (
        op.get_bind()
        .execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM users) OR EXISTS (SELECT 1 FROM grants) "
                "OR EXISTS (SELECT 1 FROM interviews) OR EXISTS (SELECT 1 FROM events) "
                "OR EXISTS (SELECT 1 FROM surveys) OR EXISTS (SELECT 1 FROM login_tokens)"
            )
        )
        .scalar_one()
    )
    if populated:
        raise RuntimeError("database: populated baseline cannot be downgraded")
    op.drop_table("surveys")
    op.drop_table("events")
    op.drop_table("interviews")
    op.drop_table("grants")
    op.drop_table("users")
    op.drop_table("login_tokens")
    op.execute("DROP FUNCTION shortcoat_valid_item_ids(text[])")
