"""Synthetic measurements and canaries prove the runtime retains no content logs."""

import asyncio
import json
import logging
from dataclasses import asdict
from io import StringIO

import pytest
from livekit.agents import AgentSession, llm, telemetry
from livekit.agents.voice.events import ConversationItemAddedEvent
from matchwise_agent.latency import (
    LatencyCollector,
    attach_latency,
    emit_latency_report,
    mark_reply_ready,
    observe_guarded_audio,
)
from matchwise_agent.privacy import configure_sdk_privacy, sdk_log_guard

PRIVATE = "SYNTHETIC_SESSION_CONTENT_NEVER_LOG_OR_RETAIN"


def message(latency: float = 1.5) -> llm.ChatMessage:
    return llm.ChatMessage(
        role="assistant",
        content=[PRIVATE],
        metrics={
            "started_speaking_at": 1000.0 + latency,
            "e2e_latency": latency,
            "llm_node_ttft": 0.3,
            "tts_node_ttfb": 0.2,
            "playback_latency": 0.01,
            "provider_request_ids": [PRIVATE],
        },
    )


def test_latency_projects_only_numeric_fields_and_declares_the_audio_boundary() -> None:
    collector = LatencyCollector()
    collector.add_message(message())
    sample = collector.samples[0]
    assert sample.student_speech_end_at == 1000.0
    assert sample.agent_audio_available_at == 1001.5
    assert sample.llm_first_token_seconds == 0.3
    assert sample.tts_first_audio_seconds == 0.2
    assert sample.audio_output_latency_seconds == 0.01
    assert sample.end_to_first_audio_seconds == 1.5
    assert all(isinstance(value, float) for value in asdict(sample).values())
    assert PRIVATE not in repr(collector.samples)
    assert PRIVATE not in repr(collector.summary())


def test_median_and_nearest_rank_p90_are_synthetic_not_a_live_benchmark() -> None:
    collector = LatencyCollector()
    for latency in [5.0, 0.5, 4.0, 3.0, 1.0, 2.0, 4.5, 1.5, 3.5, 2.5]:
        collector.add_message(message(latency))
    assert collector.summary() == {
        "turns": 10,
        "median_end_to_first_audio_seconds": 2.75,
        "p90_end_to_first_audio_seconds": 4.5,
    }


def test_missing_greeting_typed_or_invalid_measurements_do_not_fabricate_latency() -> None:
    collector = LatencyCollector()
    collector.add_message(llm.ChatMessage(role="user", content=[PRIVATE]))
    collector.add_message(llm.ChatMessage(role="assistant", content=[PRIVATE]))
    for latency in [float("nan"), float("inf"), -1.0]:
        collector.add_message(message(latency))
    assert collector.samples == ()
    assert collector.summary() == {
        "turns": 0,
        "median_end_to_first_audio_seconds": None,
        "p90_end_to_first_audio_seconds": None,
    }


def test_missing_optional_timings_remain_unavailable() -> None:
    collector = LatencyCollector()
    collector.add_message(
        llm.ChatMessage(
            role="assistant",
            content=[PRIVATE],
            metrics={"started_speaking_at": 10.0, "e2e_latency": 1.0},
        )
    )
    assert collector.samples[0].llm_first_token_seconds is None
    assert collector.samples[0].tts_first_audio_seconds is None


def test_completed_worker_report_contains_only_numeric_measurements(
    capsys: pytest.CaptureFixture[str],
) -> None:
    collector = LatencyCollector()
    collector.add_message(message())
    emit_latency_report(collector)
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert set(report) == {"summary", "samples"}
    assert report["summary"]["turns"] == 1
    assert report["samples"][0]["student_speech_end_at"] == 1000.0
    assert PRIVATE not in captured.out + captured.err


def test_numeric_projection_is_connected_to_the_actual_sdk_event() -> None:
    async def run() -> None:
        session = AgentSession[None]()
        collector = attach_latency(session)
        session.emit(
            "conversation_item_added",
            ConversationItemAddedEvent(item=message()),
        )
        assert collector.summary()["turns"] == 1
        await session.aclose()

    with sdk_log_guard():
        configure_sdk_privacy()
        asyncio.run(run())


def test_spoken_reply_measures_only_the_first_guarded_output_of_its_own_response() -> None:
    collector = LatencyCollector()
    metrics = message().metrics
    # A greeting or a typed response has no accepted spoken scope.
    observe_guarded_audio(metrics)
    with collector.spoken_reply(990.0):
        observe_guarded_audio(metrics)
        observe_guarded_audio(message(12.0).metrics)
    assert collector.summary()["turns"] == 1
    (sample,) = collector.samples
    assert sample.student_speech_end_at == 990.0
    assert sample.agent_audio_available_at == 1001.5
    assert sample.end_to_first_audio_seconds == 11.5
    assert sample.llm_first_token_seconds is None
    assert sample.tts_first_audio_seconds == 0.2
    assert sample.audio_output_latency_seconds == 0.01
    assert PRIVATE not in repr(sample)
    assert collector.missing_timing_turns == collector.no_audio_turns == 0


def test_spoken_reply_separates_missing_timestamps_no_audio_and_abort_in_memory() -> None:
    collector = LatencyCollector()
    with collector.spoken_reply(0.5):
        pass
    for stopped_at in (None, True, -1, float("nan"), 1000.0):
        with collector.spoken_reply(stopped_at):
            observe_guarded_audio({"started_speaking_at": 1.0})
    with collector.spoken_reply(0.5):
        observe_guarded_audio(None)
        observe_guarded_audio({"started_speaking_at": 1.0})
    with collector.spoken_reply(0.5):
        observe_guarded_audio({"started_speaking_at": 86402.0})
    with collector.spoken_reply(0.5) as reply:
        observe_guarded_audio({"started_speaking_at": 1.0})
        reply.abort()
    with pytest.raises(asyncio.CancelledError), collector.spoken_reply(0.5):
        observe_guarded_audio({"started_speaking_at": 1.0})
        raise asyncio.CancelledError
    assert collector.no_audio_turns == 1
    assert collector.missing_timing_turns == 7
    assert collector.summary() == {
        "turns": 0,
        "median_end_to_first_audio_seconds": None,
        "p90_end_to_first_audio_seconds": None,
    }


def test_sdk_logging_guard_blocks_messages_exceptions_and_structured_extras(
    caplog: pytest.LogCaptureFixture,
) -> None:
    capture = StringIO()
    handler = logging.StreamHandler(capture)
    child = logging.getLogger("livekit.plugins.synthetic_test")
    original = (child.handlers[:], child.propagate, child.level)
    child.addHandler(handler)
    child.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG), sdk_log_guard():
            try:
                raise ValueError(PRIVATE)
            except ValueError:
                child.exception(PRIVATE, extra={"content": PRIVATE})
                logging.getLogger("anthropic").debug("request %s", PRIVATE)
                fresh = logging.getLogger("livekit.plugins.created_during_guard")
                fresh.setLevel(logging.DEBUG)
                fresh.error(PRIVATE, extra={"content": PRIVATE})
                logging.getLogger("matchwise_agent.runtime").error("audio_runtime: failed")
        assert PRIVATE not in caplog.text
        assert PRIVATE not in capture.getvalue()
        assert "audio_runtime: failed" in caplog.text
        assert (child.handlers, child.propagate, child.level) == (
            original[0] + [handler],
            original[1],
            logging.DEBUG,
        )
    finally:
        child.handlers, child.propagate, child.level = original


def test_guard_does_not_swallow_failures_and_supports_nested_lifetimes() -> None:
    with pytest.raises(RuntimeError, match="audio_runtime: failed"), sdk_log_guard():
        with sdk_log_guard():
            raise RuntimeError("audio_runtime: failed")


def test_sdk_trace_export_is_disabled() -> None:
    with sdk_log_guard():
        configure_sdk_privacy()
        with telemetry.tracer.start_as_current_span("synthetic") as span:
            assert not span.is_recording()


def test_stage_summary_counts_only_complete_ordered_spoken_replies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    collector = LatencyCollector()
    mark_reply_ready()  # Unrelated and typed output have no spoken context.
    assert collector.stage_summary()["stage_turns"] == 0
    for end, commit, ready, audio in ((10, 12, 13, 17), (20, 24, 25, 27), (30, 38, 34, 39)):
        with collector.spoken_reply(end, commit):
            monkeypatch.setattr("matchwise_agent.latency.time.time", lambda ready=ready: ready)
            mark_reply_ready()
            observe_guarded_audio({"started_speaking_at": float(audio)})
    with collector.spoken_reply(50, 51):
        observe_guarded_audio({"started_speaking_at": 55})
    with collector.spoken_reply(10, 12) as cancelled:
        mark_reply_ready()
        observe_guarded_audio({"started_speaking_at": 60})
        cancelled.abort()
    assert collector.stage_summary() == {
        "measured_turns": 4,
        "stage_turns": 2,
        "median_speech_end_to_commit_seconds": 3.0,
        "median_commit_to_reply_ready_seconds": 1.0,
        "median_reply_ready_to_audio_seconds": 3.0,
    }
