"""Strict shared integration envelopes; no authentication or allowance policy.

Only public status/start models may reach the browser. Context envelopes are
service-authenticated, single-use handoffs and must never be logged or persisted.
"""

import json
from datetime import datetime
from re import fullmatch
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import UUID4, BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from .selection import InterviewStyle, NaturalItem, SelectionResult

SCHEMA_VERSION = 1
PRIVATE_CONTEXT_SCHEMA_VERSION = 2
CONTROL_MAX_BYTES = 2048
STATUS_MAX_BYTES = 4096
TYPED_MAX_BYTES = 16000
CONTEXT_MAX_BYTES = 262144
# Two existing 512-KiB extracted texts, worst-case JSON escaping, live envelope and framing.
EVALUATOR_TEXT_MAX_BYTES = 524288
PRIVATE_HANDOFF_MAX_BYTES = CONTEXT_MAX_BYTES + 12 * EVALUATOR_TEXT_MAX_BYTES + 65536
SETUP_TTL_SECONDS = 1800
TICKET_TTL_SECONDS = 600

Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]
InstructionVersion = Annotated[
    str, Field(min_length=10, max_length=80, pattern=r"^[A-Za-z0-9._-]+\+[0-9a-f]{8}$")
]
Count = Annotated[int, Field(ge=0, le=9007199254740991)]
ItemIdentifier = Annotated[str, Field(max_length=128, pattern=r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")]
Seconds = Annotated[float, Field(ge=0, le=86400, allow_inf_nan=False)]
EndReason = Literal["completed", "user_ended", "hard_stop", "error"]
ControlMethod = Literal["mw.pause", "mw.resume", "mw.mute", "mw.unmute", "mw.end"]
Phase = Literal[
    "open", "competency", "application", "fit", "applicant_questions", "close", "wind_down", "ended"
]
Activity = Literal["listening", "thinking", "speaking", "paused", "reconnecting", "ended"]
ErrorCode = Literal[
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
    "paused",
]
ERROR_MESSAGES: dict[ErrorCode, str] = {
    "unavailable": "Interview service is not available yet.",
    "unauthorized": "This request is not authorized.",
    "invalid_message": "The interview message could not be accepted.",
    "stale": "Waiting for the latest interview status.",
    "busy": "The interview is processing another request.",
    "provider_error": "The interview service encountered a problem.",
    "client_disconnected": "The interview connection was lost.",
    "technical_failure": "The interview ended because of a technical problem.",
    "incompatible": "The interview components are not compatible.",
    "start_failed": "The interview could not be started.",
    "agent_lost": "The interviewer connection was lost.",
    # Release admission pause (#109): no interview was created and no allowance used.
    "paused": "Interviews are temporarily paused. Please try again later.",
}


class ContractError(ValueError):
    def __init__(self) -> None:
        super().__init__("interview_contract: invalid_message")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


class WireModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
        alias_generator=to_camel,
        populate_by_name=True,
    )

    @field_validator("schema_version", "target_minutes", mode="before", check_fields=False)
    @classmethod
    def literal_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("invalid_integer")
        return value

    @field_validator("typed", mode="before", check_fields=False)
    @classmethod
    def literal_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("invalid_boolean")
        return value

    @classmethod
    def from_json(cls, raw: str | bytes, *, max_bytes: int = STATUS_MAX_BYTES) -> Self:
        failed = False
        try:
            if len(raw.encode("utf-8") if isinstance(raw, str) else raw) > max_bytes:
                raise ValueError
            # Reject repeated JSON keys before Pydantic can apply last-value-wins.
            json.loads(raw, object_pairs_hook=_unique_object)
            result = cls.model_validate_json(raw, by_alias=True, by_name=False)
        except Exception:
            failed = True
        if failed:
            raw = b""
            raise ContractError()
        return result


class StartRequest(WireModel):
    schema_version: Literal[1]
    specialty: Literal["internal-medicine"]
    target_minutes: Literal[15, 30]
    styles: Annotated[tuple[InterviewStyle, ...], Field(min_length=1, max_length=3)]
    applicant_type: Literal["us_md", "us_do", "img"]
    program_type: Literal["university", "university_affiliated_community", "community"]
    setup_id: UUID4 | None = Field(repr=False)

    @model_validator(mode="after")
    def unique_styles(self) -> Self:
        if len(set(self.styles)) != len(self.styles):
            raise ValueError("invalid_styles")
        return self


class StartResponse(WireModel):
    schema_version: Literal[1]
    livekit_url: Annotated[str, Field(max_length=2048)] = Field(repr=False)
    participant_token: Annotated[str, Field(min_length=1, max_length=16384)] = Field(repr=False)
    interview_id: UUID4
    hard_stop_at: Annotated[str, Field(min_length=20, max_length=32)]
    student_identity: Identifier
    agent_identity: Identifier

    @model_validator(mode="after")
    def binding(self) -> Self:
        parsed = urlsplit(self.livekit_url)
        if not fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", self.hard_stop_at
        ):
            raise ValueError("invalid_deadline")
        datetime.fromisoformat(self.hard_stop_at)
        if (
            self.student_identity != f"student-{self.interview_id}"
            or self.agent_identity != f"agent-{self.interview_id}"
            or parsed.scheme not in {"ws", "wss"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("invalid_binding")
        return self


class InterviewStatus(WireModel):
    schema_version: Literal[1]
    interview_id: UUID4
    sequence: Count
    revision: Count
    phase: Phase
    elapsed_sec: Seconds
    paused: bool
    muted: bool
    connected: bool
    activity: Activity
    avatar_mode: Literal["none"]
    reason: EndReason | None

    @model_validator(mode="after")
    def consistent_state(self) -> Self:
        if (self.phase == "ended") != (self.activity == "ended"):
            raise ValueError("invalid_terminal_state")
        if (self.phase == "ended") != (self.reason is not None):
            raise ValueError("invalid_terminal_reason")
        if self.activity != "ended":
            expected = "reconnecting" if not self.connected else "paused" if self.paused else None
            if (expected is not None and self.activity != expected) or (
                expected is None and self.activity in {"paused", "reconnecting"}
            ):
                raise ValueError("invalid_activity")
        return self


class ControlRequest(WireModel):
    schema_version: Literal[1]
    interview_id: UUID4
    request_id: UUID4
    expected_revision: Count
    confirmed: bool


class ControlAck(WireModel):
    schema_version: Literal[1]
    interview_id: UUID4
    request_id: UUID4
    accepted: bool
    code: Literal["accepted", "duplicate", "stale", "invalid_state", "ended", "busy"]
    status: InterviewStatus

    @model_validator(mode="after")
    def consistent_ack(self) -> Self:
        if self.interview_id != self.status.interview_id or self.accepted != (
            self.code in {"accepted", "duplicate"}
        ):
            raise ValueError("invalid_ack")
        return self


class TypedInput(WireModel):
    schema_version: Literal[1]
    interview_id: UUID4
    request_id: UUID4
    expected_revision: Count
    typed: Literal[True]
    text: Annotated[str, Field(min_length=1, max_length=4000)] = Field(repr=False)

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        if not self.text.strip() or len(self.text.encode("utf-8")) > TYPED_MAX_BYTES:
            raise ValueError("invalid_text")
        return self


class InterviewError(WireModel):
    schema_version: Literal[1]
    interview_id: UUID4
    sequence: Count
    code: ErrorCode
    message: str

    @model_validator(mode="after")
    def safe_message(self) -> Self:
        if self.message != ERROR_MESSAGES[self.code]:
            raise ValueError("invalid_error")
        return self


class ContextDispatch(WireModel):
    interview_id: UUID4
    ticket: Annotated[str, Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")] = (
        Field(repr=False)
    )

    @property
    def room_name(self) -> str:
        return f"mw-{self.interview_id}"

    @property
    def participant_identity(self) -> str:
        return f"student-{self.interview_id}"

    @property
    def agent_identity(self) -> str:
        return f"agent-{self.interview_id}"


class ContextRequest(ContextDispatch):
    schema_version: Literal[2]
    job_id: Identifier
    instruction_version: InstructionVersion


PrivateText = Annotated[str, Field(max_length=16000)]


class LiveContext(WireModel):
    applicant_type: Literal["us_md", "us_do", "img"]
    program_type: Literal["university", "university_affiliated_community", "community"]
    program_name: Annotated[str, Field(max_length=256)] = Field(default="", repr=False)
    program_notes: PrivateText = Field(default="", repr=False)
    applicant_summary: PrivateText = Field(default="", repr=False)
    personal_statement: PrivateText = Field(default="", repr=False)
    inferred_context: PrivateText = Field(default="", repr=False)
    styles: Annotated[tuple[InterviewStyle, ...], Field(min_length=1, max_length=3)]

    @model_validator(mode="after")
    def unique_styles(self) -> Self:
        if len(set(self.styles)) != len(self.styles):
            raise ValueError("invalid_styles")
        return self


class EvaluatorInputs(WireModel):
    """Original document text for the evaluator only; never live prompt content."""

    cv_text: Annotated[str, Field(max_length=EVALUATOR_TEXT_MAX_BYTES)] | None = Field(
        default=None, repr=False
    )
    personal_statement_text: Annotated[str, Field(max_length=EVALUATOR_TEXT_MAX_BYTES)] | None = (
        Field(default=None, repr=False)
    )

    @field_validator("cv_text", "personal_statement_text")
    @classmethod
    def bounded_original(cls, value: str | None) -> str | None:
        if value is not None and len(value.encode("utf-8")) > EVALUATOR_TEXT_MAX_BYTES:
            raise ValueError("invalid_original")
        return value

    def __repr__(self) -> str:
        return "EvaluatorInputs(<private>)"

    def __str__(self) -> str:
        return repr(self)


class ContextEnvelope(WireModel):
    schema_version: Literal[2]
    instruction_version: InstructionVersion
    interview_id: UUID4
    job_id: Identifier
    room_name: Identifier
    student_identity: Identifier
    agent_identity: Identifier
    target_minutes: Literal[15, 30]
    selection: SelectionResult = Field(repr=False)
    context: LiveContext = Field(repr=False)
    application_items: Annotated[tuple[NaturalItem, ...], Field(max_length=3)] = Field(
        default=(), repr=False
    )
    red_flag_id: Annotated[str, Field(max_length=64)] | None = Field(default=None, repr=False)
    red_flag_wording: PrivateText | None = Field(default=None, repr=False)
    evaluator_inputs: EvaluatorInputs | None = Field(default=None, repr=False)
    # Same history the server drew with; v2 shortlists need it for the repeat rule (#177).
    previous_item_ids: Annotated[tuple[ItemIdentifier, ...], Field(max_length=64)] = ()

    @model_validator(mode="after")
    def binding(self) -> Self:
        if (
            self.room_name != f"mw-{self.interview_id}"
            or self.student_identity != f"student-{self.interview_id}"
            or self.agent_identity != f"agent-{self.interview_id}"
        ):
            raise ValueError("invalid_binding")
        # Original documents have their own bound; they cannot enlarge the live projection.
        if (
            len(self.model_dump_json(by_alias=True, exclude={"evaluator_inputs"}).encode())
            > CONTEXT_MAX_BYTES
        ):
            raise ValueError("invalid_live_size")
        if self.red_flag_wording is not None and self.red_flag_id is None:
            raise ValueError("invalid_red_flag")
        return self


class ProgressRequest(WireModel):
    schema_version: Literal[1]
    job_id: Identifier
    event: Literal["started", "progress"]
    elapsed_sec: Seconds
    avatar_mode: Literal["none"]
    instruction_version: InstructionVersion


class EndRequest(WireModel):
    schema_version: Literal[1]
    job_id: Identifier
    reason: EndReason
    error_code: (
        Literal["client_disconnected", "technical_failure", "context_lost", "agent_lost"] | None
    ) = None

    @model_validator(mode="after")
    def error_reason(self) -> Self:
        if self.reason != "error" and self.error_code is not None:
            raise ValueError("invalid_reason")
        return self


class TokenUsage(WireModel):
    input_tokens: Count = 0
    output_tokens: Count = 0
    cache_read_tokens: Count = 0
    cache_write_tokens: Count = 0


class TimingSummary(WireModel):
    """The existing #28 latency summary, with no transcript or raw SDK events."""

    turns: Count
    median_end_to_first_audio_seconds: Seconds | None
    p90_end_to_first_audio_seconds: Seconds | None

    @model_validator(mode="after")
    def supported_measurement(self) -> Self:
        median = self.median_end_to_first_audio_seconds
        p90 = self.p90_end_to_first_audio_seconds
        if (self.turns == 0 and (median is not None or p90 is not None)) or (
            self.turns > 0 and (median is None or p90 is None or p90 < median)
        ):
            raise ValueError("invalid_timings")
        return self


class UsageRequest(WireModel):
    """Cumulative job totals; null token purposes have not been measured."""

    schema_version: Literal[1]
    job_id: Identifier
    live_tokens: TokenUsage | None
    setup_tokens: TokenUsage | None
    report_tokens: TokenUsage | None
    stt_seconds: Seconds
    tts_seconds: Seconds
    agent_minutes: Annotated[float, Field(ge=0, le=1440, allow_inf_nan=False)]
    report_delivered: bool
    timings: TimingSummary | None = None
    asked_item_ids: Annotated[tuple[ItemIdentifier, ...], Field(max_length=64)] = ()
    cv_question_count: Annotated[int, Field(ge=0, le=1_000_000)] = 0
    red_flag_asked: bool = False
    live_provider: Literal["anthropic"] | None = None
    live_model: Literal["claude-haiku-5-5"] | None = None

    @model_validator(mode="after")
    def unique_questions(self) -> Self:
        if len(self.asked_item_ids) != len(set(self.asked_item_ids)):
            raise ValueError("duplicate_identifiers")
        if (self.live_provider is None) != (self.live_model is None):
            raise ValueError("incomplete_model_identity")
        return self


class EventRequest(WireModel):
    """Cumulative occurrences for this interview/job/code, safe to retry."""

    schema_version: Literal[1]
    interview_id: UUID4
    job_id: Identifier
    code: Literal[
        "start_failed",
        "context_lost",
        "provider_error",
        "client_disconnected",
        "invalid_control",
        "report_undelivered",
        "report_unavailable",
        "cleanup_failed",
    ]
    count: Annotated[int, Field(ge=1, le=1000000)]


class ClientEndRequest(WireModel):
    schema_version: Literal[1]
    reason: Literal["agent_lost"]


class StartFailure(WireModel):
    schema_version: Literal[1]
    code: ErrorCode
    message: str

    @model_validator(mode="after")
    def safe_message(self) -> Self:
        if self.message != ERROR_MESSAGES[self.code]:
            raise ValueError("invalid_error")
        return self


class CaptionMessage(WireModel):
    """The caller authenticates the transport sender before interpreting attribution."""

    text: Annotated[str, Field(min_length=1, max_length=8192)] = Field(repr=False)
    attributes: dict[str, str]

    @model_validator(mode="after")
    def safe_segment(self) -> Self:
        attrs = self.attributes
        required = {
            "lk.segment_id",
            "lk.transcription_final",
            "mw.interviewId",
            "mw.speaker",
            "mw.typed",
        }
        if (
            not self.text.strip()
            or len(self.text.encode("utf-8")) > 32768
            or not required <= attrs.keys()
            or attrs.keys() - required - {"lk.transcribed_track_id"}
            or not fullmatch(r"[A-Za-z0-9_-]{1,128}", attrs.get("lk.segment_id", ""))
            or attrs["lk.transcription_final"] != "true"
            or not fullmatch(
                r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
                attrs["mw.interviewId"],
            )
            or attrs["mw.speaker"] not in {"interviewer", "student"}
            or attrs["mw.typed"] not in {"true", "false"}
            or (
                attrs["mw.speaker"] == "interviewer"
                and (
                    attrs["mw.typed"] != "false"
                    or any(marker in self.text.lower() for marker in ("<<", ">>", "[smile]"))
                )
            )
            or (
                "lk.transcribed_track_id" in attrs
                and not fullmatch(r"[A-Za-z0-9_-]{1,128}", attrs["lk.transcribed_track_id"])
            )
        ):
            raise ValueError("invalid_caption")
        return self
