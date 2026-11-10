"""Synthetic privacy failures must stop before SQL or unsafe diagnostics."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast
from uuid import uuid4

import pytest
from matchwise_web.db import MetadataError, create_metadata_engine
from matchwise_web.db.inputs import (
    EventMetadata,
    GrantMetadata,
    InterviewMetadata,
    LoginTokenMetadata,
    MetadataModel,
    SurveyMetadata,
    TimingMetadata,
    UsageMetadata,
    UserMetadata,
)
from pydantic import SecretStr
from sqlalchemy import Connection

CANARY = "SYNTHETIC PRIVATE CV ANSWER REPORT email@example.invalid"
NOW = datetime(2026, 11, 5, tzinfo=UTC)


def records() -> list[MetadataModel]:
    user, interview = uuid4(), uuid4()
    return [
        UserMetadata(id=user, email_hash="a" * 64, created_at=NOW),
        GrantMetadata(id=uuid4(), user_id=user, granted_by_hash="b" * 64, created_at=NOW),
        InterviewMetadata(
            id=interview,
            user_id=user,
            livekit_room=f"mw-{interview}",
            specialty_id="internal-medicine",
            target_minutes=15,
            styles=("traditional",),
            drawn_item_ids=("COMM-1",),
            instruction_version="1.0.0+1234abcd",
        ),
        EventMetadata(id=uuid4(), visitor_id=uuid4(), type="visit", ts=NOW),
        SurveyMetadata(id=uuid4(), user_id=user, context="post_report", usefulness=5),
        LoginTokenMetadata(token_hash="c" * 64, email_hash="a" * 64, expires_at=NOW),
    ]


def assert_safe(error: MetadataError) -> None:
    assert CANARY not in str(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert str(error) in {"metadata: invalid_metadata", "metadata: write_failed"}


def test_six_supported_metadata_records_round_trip() -> None:
    for value in records():
        parsed = type(value).parse(value.model_dump_json())
        assert parsed == value


@pytest.mark.parametrize(
    "field",
    [
        "email",
        "pilot_code",
        "session_secret",
        "cv",
        "profile",
        "program_notes",
        "plan",
        "question_text",
        "rubric",
        "prompt",
        "transcript",
        "answer",
        "audio",
        "video",
        "camera_frames",
        "report",
    ],
)
def test_every_record_rejects_content_fields_before_persistence(field: str) -> None:
    for record in records():
        value = json.loads(record.model_dump_json()) | {field: CANARY}
        with pytest.raises(MetadataError) as failure:
            type(record).parse(json.dumps(value))
        assert_safe(failure.value)


@pytest.mark.parametrize(
    "changes",
    [
        {"email_hash": CANARY},
        {"email_hash": "A" * 64},
        {"created_at": "2026-11-05T00:00:00"},
        {"last_seen_at": "2026-11-04T00:00:00Z"},
    ],
)
def test_identity_metadata_rejects_readable_or_inconsistent_values(
    changes: dict[str, object],
) -> None:
    value = json.loads(records()[0].model_dump_json()) | changes
    with pytest.raises(MetadataError) as failure:
        UserMetadata.parse(json.dumps(value))
    assert_safe(failure.value)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": CANARY},
        {"funded_by": "refund"},
        {"avatar_mode": "unknown"},
        {"styles": ["traditional", "traditional"]},
        {"styles": [CANARY]},
        {"drawn_item_ids": ["COMM-1", "COMM-1"]},
        {"asked_item_ids": [CANARY]},
        {"live_model": CANARY},
        {"instruction_version": CANARY},
        {"livekit_room": CANARY},
        {"duration_sec": -1},
        {"duration_sec": float("inf")},
        {"turns": True},
        {"counted": True},
        {"error_code": CANARY},
        {"report_delivered": 1},
        {"target_minutes": "15"},
        {"target_minutes": 15.0},
    ],
)
def test_interview_metadata_rejects_content_types_enums_and_inconsistency(
    changes: dict[str, object],
) -> None:
    value = json.loads(records()[2].model_dump_json()) | changes
    with pytest.raises(MetadataError) as failure:
        InterviewMetadata.parse(json.dumps(value))
    assert_safe(failure.value)


@pytest.mark.parametrize(
    "props",
    [
        {"text": CANARY},
        {"code": CANARY, "count": 1},
        {"code": "provider_error"},
        {"code": "provider_error", "count": True},
        {"code": "provider_error", "count": -1},
        {"code": "provider_error", "count": 1, "extra": CANARY},
    ],
)
def test_event_properties_are_an_exact_allowlist(props: dict[str, object]) -> None:
    value = json.loads(records()[3].model_dump_json()) | {"type": "error", "props": props}
    with pytest.raises(MetadataError) as failure:
        EventMetadata.parse(json.dumps(value))
    assert_safe(failure.value)


def test_event_metadata_has_no_generic_string_properties() -> None:
    valid = json.loads(records()[3].model_dump_json()) | {
        "type": "error",
        "props": {"code": "provider_error", "count": 1},
    }
    assert EventMetadata.parse(json.dumps(valid)).props == valid["props"]
    valid["type"] = "visit"
    with pytest.raises(MetadataError):
        EventMetadata.parse(json.dumps(valid))


def test_usage_and_timings_match_only_the_supported_numeric_shapes() -> None:
    tokens = {"inputTokens": 1, "outputTokens": 2, "cacheReadTokens": 0, "cacheWriteTokens": 0}
    usage = {purpose: dict(tokens) for purpose in ("live", "setup", "report")}
    parsed = UsageMetadata.parse(json.dumps(usage)).live
    assert parsed is not None and parsed.inputTokens == 1
    for value in (CANARY, True, -1, 1.5):
        invalid = {"live": tokens | {"inputTokens": value}, "setup": tokens, "report": tokens}
        with pytest.raises(MetadataError) as failure:
            UsageMetadata.parse(json.dumps(invalid))
        assert_safe(failure.value)
    with pytest.raises(MetadataError):
        UsageMetadata.parse(json.dumps(usage | {"transcript": CANARY}))
    assert (
        TimingMetadata.parse(
            '{"turns":0,"medianEndToFirstAudioSeconds":null,"p90EndToFirstAudioSeconds":null}'
        ).turns
        == 0
    )
    for timing in (
        {"turns": 1, "medianEndToFirstAudioSeconds": None, "p90EndToFirstAudioSeconds": None},
        {"turns": 1, "medianEndToFirstAudioSeconds": 2, "p90EndToFirstAudioSeconds": 1},
        {"turns": 0, "medianEndToFirstAudioSeconds": 1, "p90EndToFirstAudioSeconds": 1},
    ):
        with pytest.raises(MetadataError):
            TimingMetadata.parse(json.dumps(timing))


def test_surveys_and_dormant_tokens_reject_content_and_invalid_choices() -> None:
    survey = json.loads(records()[4].model_dump_json())
    for changes in ({"would_pay": CANARY}, {"price_band": "100"}, {"realism": 6}):
        with pytest.raises(MetadataError) as failure:
            SurveyMetadata.parse(json.dumps(survey | changes))
        assert_safe(failure.value)
    token = json.loads(records()[5].model_dump_json())
    for changes in (
        {"token_hash": CANARY},
        {"email_hash": CANARY},
        {"used_at": (NOW + timedelta(seconds=1)).isoformat()},
    ):
        with pytest.raises(MetadataError) as failure:
            LoginTokenMetadata.parse(json.dumps(token | changes))
        assert_safe(failure.value)


@pytest.mark.parametrize("payload", ['{"id":1,"id":2}', CANARY, '"' + CANARY + '"', "x" * 32769])
def test_malformed_duplicate_and_oversized_input_has_safe_errors(payload: str) -> None:
    with pytest.raises(MetadataError) as failure:
        UserMetadata.parse(payload)
    assert_safe(failure.value)


def test_bypassed_or_mutated_models_never_reach_sql_or_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from matchwise_web.db.write import insert_metadata

    class RejectExecution:
        dialect = SimpleNamespace(name="postgresql")
        calls = 0

        def execute(self, statement: object) -> None:
            self.calls += 1
            raise AssertionError("Private input reached SQL")

    connection = RejectExecution()
    forged = UserMetadata.model_construct(id=uuid4(), email_hash=CANARY)
    event = EventMetadata(id=uuid4(), visitor_id=uuid4(), type="visit")
    event.props["transcript"] = CANARY
    for record in (forged, event):
        with pytest.raises(MetadataError) as failure:
            insert_metadata(cast(Connection, connection), record)
        assert_safe(failure.value)
    assert connection.calls == 0
    assert CANARY not in caplog.text


def test_driver_failure_does_not_escape_as_an_exception_chain(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from matchwise_web.db.write import insert_metadata

    class FailingDriver:
        dialect = SimpleNamespace(name="postgresql")

        def execute(self, statement: object) -> None:
            raise RuntimeError(CANARY)

    with pytest.raises(MetadataError) as failure:
        insert_metadata(cast(Connection, FailingDriver()), records()[0])
    assert_safe(failure.value)
    assert CANARY not in caplog.text


def test_database_configuration_errors_do_not_expose_credentials() -> None:
    with pytest.raises(MetadataError) as failure:
        create_metadata_engine(SecretStr(f"invalid://{CANARY}"))
    assert str(failure.value) == "metadata: invalid_database"
    assert failure.value.__context__ is None
    assert CANARY not in str(failure.value)
