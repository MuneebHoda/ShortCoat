"""Synthetic cumulative SDK projections; no vendor calls or applicant content."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from livekit.agents import AgentSession
from livekit.agents.metrics import AgentSessionUsage, LLMModelUsage, STTModelUsage, TTSModelUsage
from livekit.agents.voice.events import SessionUsageUpdatedEvent
from matchwise_agent.interview import CoordinatorMetrics, InterviewCoordinator
from matchwise_agent.latency import LatencyCollector
from matchwise_agent.prompts import ModelMetrics
from matchwise_agent.usage import (
    UsageCollector,
    UsageError,
    attach_usage,
    error_events,
    project_usage,
)
from matchwise_agent.web_client import AgentWebClient
from matchwise_core.interview_contracts import TokenUsage
from pydantic import SecretStr
from test_controls import make_runtime

PRIVATE = "SYNTHETIC_PRIVATE_PROVIDER_CONTENT"


def sdk_usage(input_tokens: int = 100) -> AgentSessionUsage:
    return AgentSessionUsage(
        model_usage=[
            LLMModelUsage(
                provider=PRIVATE,
                model=PRIVATE,
                input_tokens=input_tokens,
                input_cached_tokens=30,
                input_cache_creation_tokens=20,
                output_tokens=10,
            ),
            STTModelUsage(provider=PRIVATE, model=PRIVATE, audio_duration=12.5),
            TTSModelUsage(provider=PRIVATE, model=PRIVATE, audio_duration=3.25),
        ]
    )


def test_sdk_projection_normalizes_cache_and_never_copies_source_strings() -> None:
    result = project_usage(sdk_usage())
    assert result.live_tokens == TokenUsage(
        input_tokens=50, output_tokens=10, cache_read_tokens=30, cache_write_tokens=20
    )
    assert result.stt_seconds == 12.5 and result.tts_seconds == 3.25
    assert PRIVATE not in repr(result)


def test_cumulative_sdk_retries_and_reordering_do_not_inflate_totals() -> None:
    collector = UsageCollector()
    for total in (100, 120, 120, 100):
        collector.update(sdk_usage(total))
    assert collector.numeric.live_tokens is not None
    assert collector.numeric.live_tokens.input_tokens == 70
    assert collector.numeric.stt_seconds == 12.5
    assert collector.numeric.tts_seconds == 3.25


@pytest.mark.parametrize("value", [True, -1, 1.5, 9007199254740992, float("nan")])
def test_invalid_sdk_numeric_fields_do_not_escape_or_log(
    value: object, caplog: pytest.LogCaptureFixture
) -> None:
    usage = sdk_usage()
    usage.model_usage[0] = usage.model_usage[0].model_copy(update={"input_tokens": value})
    collector = UsageCollector()
    collector.update(usage)
    assert not collector.valid
    assert PRIVATE not in repr(collector.numeric) + caplog.text


def test_cache_counts_cannot_exceed_total_input() -> None:
    with pytest.raises(UsageError, match="^interview_usage: invalid_measurement$"):
        project_usage(sdk_usage(40))


def test_usage_request_contains_only_code_selected_ids_and_known_measurements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = make_runtime(tmp_path)
    state = h.runtime.coordinator.state
    selected = state.selection.random_item_ids[0]
    h.runtime.coordinator._state = replace(
        state,
        asked_item_ids=(selected, "PRIVATE-CV-ID", "RF-PRIVATE"),
        application_item_ids=("PRIVATE-CV-ID",),
        red_flag_asked=True,
    )
    monkeypatch.setattr(
        InterviewCoordinator,
        "model_metrics",
        property(lambda self: (ModelMetrics(100, 10, 30, 20),)),
    )
    collector = UsageCollector()
    collector.update(sdk_usage())
    result = collector.request(
        "synthetic-job",
        90,
        h.runtime.coordinator,
        LatencyCollector(),
        live_provider="anthropic",
        live_model="claude-haiku-5-5",
    )
    assert result.live_tokens is not None and result.live_tokens.input_tokens == 50
    assert result.setup_tokens is None and result.report_tokens is None
    assert result.agent_minutes == 1.5
    assert result.asked_item_ids == (selected,)
    assert result.cv_question_count == 1 and result.red_flag_asked
    assert result.live_provider == "anthropic" and result.live_model == "claude-haiku-5-5"
    raw = result.model_dump_json(by_alias=True)
    assert PRIVATE not in raw and "PRIVATE-CV-ID" not in raw and "RF-PRIVATE" not in raw


@pytest.mark.parametrize(
    "provider,model", [(PRIVATE, PRIVATE), ("anthropic", None), (None, "claude-haiku-5-5")]
)
def test_usage_model_identity_rejects_unapproved_or_partial_configuration(
    tmp_path: Path,
    provider: str | None,
    model: str | None,
) -> None:
    h = make_runtime(tmp_path)
    with pytest.raises(UsageError) as caught:
        UsageCollector().request(
            "synthetic-job",
            60,
            h.runtime.coordinator,
            LatencyCollector(),
            live_provider=provider,
            live_model=model,
        )
    assert PRIVATE not in str(caught.value)


def test_no_observed_model_usage_remains_unknown_after_a_model_call(tmp_path: Path) -> None:
    h = make_runtime(tmp_path)
    h.runtime.coordinator._metrics = CoordinatorMetrics(model_calls=1)
    result = UsageCollector().request(
        "synthetic-job", 60, h.runtime.coordinator, LatencyCollector()
    )
    assert result.live_tokens is None


def test_sdk_callback_projects_real_event_types_without_retaining_event() -> None:
    async def scenario() -> None:
        session = AgentSession[None]()
        collector = attach_usage(session)
        session.emit("session_usage_updated", SessionUsageUpdatedEvent(usage=sdk_usage()))
        assert collector.numeric.live_tokens is not None
        assert collector.numeric.live_tokens.input_tokens == 50
        assert PRIVATE not in repr(vars(collector))
        await session.aclose()

    asyncio.run(scenario())


def test_errors_are_cumulative_fixed_codes_without_source_content(tmp_path: Path) -> None:
    h = make_runtime(tmp_path)
    h.runtime.coordinator._metrics = CoordinatorMetrics(
        provider_failures=2, invalid_controls=3, cleanup_failures=1
    )
    events = error_events(h.runtime.interview_id, "synthetic-job", h.runtime.coordinator)
    assert [(event.code, event.count) for event in events] == [
        ("provider_error", 2),
        ("invalid_control", 3),
        ("cleanup_failed", 1),
    ]
    assert events == error_events(h.runtime.interview_id, "synthetic-job", h.runtime.coordinator)


def test_usage_http_retries_reuse_identical_numeric_snapshot(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        h = make_runtime(tmp_path)
        value = UsageCollector().request(
            "synthetic-job", 60, h.runtime.coordinator, LatencyCollector()
        )
        requests: list[bytes] = []

        def handler(request: httpx2.Request) -> httpx2.Response:
            requests.append(request.content)
            if len(requests) < 3:
                raise httpx2.ReadError(PRIVATE)
            return httpx2.Response(200, json={"schemaVersion": 1, "accepted": True})

        client = AgentWebClient(
            "https://synthetic.invalid",
            SecretStr("synthetic-secret"),
            transport=httpx2.MockTransport(handler),
        )
        await client.usage(uuid4(), value)
        await client.aclose()
        assert len(requests) == 3 and len(set(requests)) == 1
        assert json.loads(requests[0])["setupTokens"] is None
        assert PRIVATE not in repr(requests) + caplog.text

    asyncio.run(scenario())
