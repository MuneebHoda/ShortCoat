"""Strict metadata records; no applicant content or arbitrary JSON input."""

import json
from datetime import UTC, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from .errors import fail

Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
ModelIdentifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")]
ItemIdentifier = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$", max_length=128)]
InstructionVersion = Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,71}\+[0-9a-f]{8}$")]
Count = Annotated[int, Field(ge=0, le=9007199254740991)]
Seconds = Annotated[float, Field(ge=0, le=86400, allow_inf_nan=False)]
Style = Literal["traditional", "behavioral", "situational_ethics"]
Provider = Literal["anthropic", "openai", "google", "openai_compatible", "illinois_chat"]


def _now() -> datetime:
    return datetime.now(UTC)


class MetadataModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
    )

    @classmethod
    def parse(cls, value: object) -> Self:
        failed = False
        try:
            if isinstance(value, str | bytes):
                if len(value.encode() if isinstance(value, str) else value) > 32768:
                    raise ValueError
                json.loads(value, object_pairs_hook=_unique_fields)
                result = cls.model_validate_json(value)
            else:
                result = cls.model_validate(value)
        except Exception:
            failed = True
        if failed:
            fail("invalid_metadata")
        return result


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


class TokenCounts(MetadataModel):
    inputTokens: Count
    outputTokens: Count
    cacheReadTokens: Count
    cacheWriteTokens: Count


class UsageMetadata(MetadataModel):
    live: TokenCounts | None
    setup: TokenCounts | None
    report: TokenCounts | None


class TimingMetadata(MetadataModel):
    turns: Count
    medianEndToFirstAudioSeconds: Seconds | None
    p90EndToFirstAudioSeconds: Seconds | None

    @model_validator(mode="after")
    def supported_measurements(self) -> Self:
        median, p90 = self.medianEndToFirstAudioSeconds, self.p90EndToFirstAudioSeconds
        if (self.turns == 0 and (median is not None or p90 is not None)) or (
            self.turns > 0 and (median is None or p90 is None or p90 < median)
        ):
            raise ValueError("invalid_timings")
        return self


class UserMetadata(MetadataModel):
    id: UUID
    email_hash: Hash
    created_at: AwareDatetime = Field(default_factory=_now)
    last_seen_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def ordered_times(self) -> Self:
        if self.last_seen_at is not None and self.last_seen_at < self.created_at:
            raise ValueError("invalid_timestamps")
        return self


class GrantMetadata(MetadataModel):
    id: UUID
    user_id: UUID
    granted_by_hash: Hash
    created_at: AwareDatetime = Field(default_factory=_now)
    used_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def ordered_times(self) -> Self:
        if self.used_at is not None and self.used_at < self.created_at:
            raise ValueError("invalid_timestamps")
        return self


class InterviewMetadata(MetadataModel):
    id: UUID
    user_id: UUID
    visitor_id: UUID | None = None
    livekit_room: Annotated[str, Field(max_length=39)] | None = None
    dispatch_id: Identifier | None = None
    job_id: Identifier | None = None
    grant_id: UUID | None = None
    reserved_at: AwareDatetime = Field(default_factory=_now)
    started_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None
    status: Literal["pending", "started", "completed", "ended_early", "failed", "abandoned"] = (
        "pending"
    )
    end_reason: Literal["completed", "user_ended", "hard_stop", "error"] | None = None
    error_code: Identifier | None = None
    last_progress_at: AwareDatetime | None = None
    counted: bool = False
    counted_at: AwareDatetime | None = None
    funded_by: Literal["free", "grant", "none"] = "none"
    drawn_item_ids: Annotated[tuple[ItemIdentifier, ...], Field(max_length=64)] = ()
    asked_item_ids: Annotated[tuple[ItemIdentifier, ...], Field(max_length=64)] = ()
    optional_item_id: ItemIdentifier | None = None
    cv_question_count: Annotated[int, Field(ge=0, le=1_000_000)] = 0
    red_flag_asked: bool = False
    specialty_id: Literal["internal-medicine", "general-surgery"] | None = None
    styles: Annotated[tuple[Style, ...], Field(max_length=3)] = ()
    target_minutes: Literal[15, 30] | None = None
    applicant_type: Literal["us_md", "us_do", "img"] | None = None
    program_type: Literal["university", "university_affiliated_community", "community"] | None = (
        None
    )
    program_tailored: bool = False
    cv_provided: bool = False
    personal_statement_provided: bool = False
    camera_enabled: bool = False
    avatar_mode: Literal["boston_health_ai", "audio_only_fallback", "none"] = "none"
    turns: Count = 0
    duration_sec: Seconds = 0
    agent_minutes: Annotated[float, Field(ge=0, le=1440, allow_inf_nan=False)] = 0
    live_provider: Provider | None = None
    live_model: ModelIdentifier | None = None
    plan_model: ModelIdentifier | None = None
    report_provider: Provider | None = None
    report_model: ModelIdentifier | None = None
    instruction_version: InstructionVersion | None = None
    instruction_version_agent: InstructionVersion | None = None
    stt_seconds: Seconds = 0
    tts_seconds: Seconds = 0
    usage: UsageMetadata | None = None
    timings: TimingMetadata | None = None
    est_cost_usd: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    report_delivered: bool = False
    pdf_downloaded: bool = False

    @field_validator("target_minutes", mode="before")
    @classmethod
    def integer_minutes(cls, value: object) -> object:
        if value is not None and type(value) is not int:
            raise ValueError("invalid_minutes")
        return value

    @model_validator(mode="after")
    def metadata_consistency(self) -> Self:
        from .schema import ERROR_CODES

        if self.livekit_room is not None and self.livekit_room != f"mw-{self.id}":
            raise ValueError("invalid_room_binding")
        if self.error_code is not None and self.error_code not in ERROR_CODES:
            raise ValueError("invalid_error_code")
        for values in (self.drawn_item_ids, self.asked_item_ids, self.styles):
            if len(values) != len(set(values)):
                raise ValueError("duplicate_identifiers")
        if self.counted != (self.counted_at is not None):
            raise ValueError("invalid_counting_metadata")
        if self.counted and self.funded_by == "none":
            raise ValueError("invalid_counting_metadata")
        if self.funded_by == "grant" and self.grant_id is None:
            raise ValueError("invalid_grant_link")
        if self.status == "pending" and (self.started_at is not None or self.ended_at is not None):
            raise ValueError("invalid_lifecycle")
        if self.status == "started" and (self.started_at is None or self.ended_at is not None):
            raise ValueError("invalid_lifecycle")
        if self.status in {"pending", "started"}:
            if self.end_reason is not None:
                raise ValueError("invalid_lifecycle")
        elif self.ended_at is None or self.end_reason is None:
            raise ValueError("invalid_lifecycle")
        if self.status == "completed" and (
            self.started_at is None or self.end_reason not in {"completed", "hard_stop"}
        ):
            raise ValueError("invalid_lifecycle")
        for value in (self.ended_at, self.last_progress_at, self.counted_at):
            if value is not None and self.started_at is not None and value < self.started_at:
                raise ValueError("invalid_timestamps")
        if self.error_code is not None and self.end_reason != "error":
            raise ValueError("invalid_error_reason")
        return self


class EventMetadata(MetadataModel):
    id: UUID
    ts: AwareDatetime = Field(default_factory=_now)
    visitor_id: UUID
    user_id: UUID | None = None
    interview_id: UUID | None = None
    type: Identifier
    props: dict[str, str | int] = Field(default_factory=dict, repr=False)

    @model_validator(mode="after")
    def allowed_properties(self) -> Self:
        from .schema import AGENT_EVENT_TYPES, COMING_SOON_SPECIALTIES, ERROR_CODES, EVENT_TYPES

        if self.type not in EVENT_TYPES:
            raise ValueError("invalid_event_type")
        if self.type == "coming_soon_specialty_tapped" and self.props:
            if (
                set(self.props) != {"specialty"}
                or self.props["specialty"] not in COMING_SOON_SPECIALTIES
            ):
                raise ValueError("invalid_event_properties")
            return self
        expected = (
            {"code", "count"}
            if self.type == "error"
            else ({"count"} if self.type in AGENT_EVENT_TYPES else set())
        )
        if set(self.props) != expected:
            raise ValueError("invalid_event_properties")
        if "count" in self.props:
            count = self.props["count"]
            if type(count) is not int or not 0 <= count <= 1_000_000:
                raise ValueError("invalid_event_count")
        if "code" in self.props and self.props["code"] not in ERROR_CODES:
            raise ValueError("invalid_error_code")
        return self


class SurveyMetadata(MetadataModel):
    id: UUID
    user_id: UUID
    interview_id: UUID | None = None
    context: Literal["pre_interview", "post_report", "coming_soon"]
    confidence_before: Annotated[int, Field(ge=1, le=5)] | None = None
    usefulness: Annotated[int, Field(ge=1, le=5)] | None = None
    realism: Annotated[int, Field(ge=1, le=5)] | None = None
    confidence_after: Annotated[int, Field(ge=1, le=5)] | None = None
    would_pay: Literal["yes", "maybe", "no"] | None = None
    price_band: Literal["5", "10", "15", "20_plus", "wont_pay"] | None = None
    created_at: AwareDatetime = Field(default_factory=_now)


class LoginTokenMetadata(MetadataModel):
    token_hash: Hash
    email_hash: Hash
    expires_at: AwareDatetime
    used_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def ordered_times(self) -> Self:
        if self.used_at is not None and self.used_at > self.expires_at:
            raise ValueError("invalid_timestamps")
        return self
