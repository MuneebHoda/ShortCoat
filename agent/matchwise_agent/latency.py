"""Project supported SDK timing fields into content-free, in-memory measurements."""

import json
import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from statistics import median
from typing import Literal

from livekit.agents import AgentSession, llm
from livekit.agents.voice.events import ConversationItemAddedEvent


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return float(value) if math.isfinite(value) and value >= 0 else None
    except OverflowError:
        return None


@dataclass(frozen=True, slots=True)
class TurnLatency:
    # SDK speech timestamps use wall-clock seconds; durations below are seconds.
    student_speech_end_at: float | None
    llm_first_token_seconds: float | None
    tts_first_audio_seconds: float | None
    agent_audio_available_at: float | None
    end_to_first_audio_seconds: float | None
    audio_output_latency_seconds: float | None


@dataclass(slots=True)
class SpokenReply:
    student_speech_end_at: float | None
    committed_at: float | None = None
    ready_at: float | None = None
    outcome: Literal["no_audio", "missing_timing", "measured", "aborted"] = "no_audio"
    sample: TurnLatency | None = None

    def abort(self) -> None:
        self.outcome = "aborted"


# Inherited only by work scheduled inside this accepted spoken response.
_current_reply: ContextVar[SpokenReply | None] = ContextVar("spoken_reply_timing", default=None)


def mark_reply_ready() -> None:
    reply = _current_reply.get()
    if reply is not None and reply.outcome == "no_audio":
        reply.ready_at = time.time()


def observe_guarded_audio(metrics: llm.MetricsReport | None) -> None:
    """Record the first guarded audio only. An ambiguous first handle cannot become a later one."""
    reply = _current_reply.get()
    if reply is None or reply.outcome != "no_audio":
        return
    reply.outcome = "missing_timing"
    if metrics is None:
        return
    first_audio = _number(metrics.get("started_speaking_at"))
    end = reply.student_speech_end_at
    if first_audio is None or end is None or not 0 <= first_audio - end <= 86400:
        return
    reply.sample = TurnLatency(
        student_speech_end_at=end,
        llm_first_token_seconds=None,
        tts_first_audio_seconds=_number(metrics.get("tts_node_ttfb")),
        agent_audio_available_at=first_audio,
        end_to_first_audio_seconds=first_audio - end,
        audio_output_latency_seconds=_number(metrics.get("playback_latency")),
    )
    reply.outcome = "measured"


class LatencyCollector:
    def __init__(self) -> None:
        self._samples: list[TurnLatency] = []
        self._stages: list[tuple[float, float, float]] = []
        self.no_audio_turns = 0
        self.missing_timing_turns = 0

    @contextmanager
    def spoken_reply(
        self, stopped_speaking_at: object, committed_at: object = None
    ) -> Iterator[SpokenReply]:
        reply = SpokenReply(_number(stopped_speaking_at), _number(committed_at))
        token = _current_reply.set(reply)
        try:
            yield reply
            if reply.outcome == "measured" and reply.sample is not None:
                self._samples.append(reply.sample)
                end, commit, ready, audio = (
                    reply.student_speech_end_at,
                    reply.committed_at,
                    reply.ready_at,
                    reply.sample.agent_audio_available_at,
                )
                if (
                    end is not None
                    and commit is not None
                    and ready is not None
                    and audio is not None
                    and end <= commit <= ready <= audio
                ):
                    self._stages.append((commit - end, ready - commit, audio - ready))
            elif reply.outcome == "missing_timing":
                self.missing_timing_turns += 1
            elif reply.outcome == "no_audio":
                self.no_audio_turns += 1
        finally:
            reply.abort()
            _current_reply.reset(token)

    @property
    def samples(self) -> tuple[TurnLatency, ...]:
        return tuple(self._samples)

    def add_message(self, message: llm.ChatMessage) -> None:
        if message.role != "assistant":
            return
        metrics = message.metrics
        first_audio = _number(metrics.get("started_speaking_at"))
        e2e = _number(metrics.get("e2e_latency"))
        speech_end = (
            first_audio - e2e
            if first_audio is not None and e2e is not None and first_audio >= e2e
            else None
        )
        # Only SDK-associated speech turns count; greeting/typed/no-audio turns
        # without an e2e metric cannot become fabricated latency measurements.
        if speech_end is None:
            return
        self._samples.append(
            TurnLatency(
                student_speech_end_at=speech_end,
                llm_first_token_seconds=_number(metrics.get("llm_node_ttft")),
                tts_first_audio_seconds=_number(metrics.get("tts_node_ttfb")),
                agent_audio_available_at=first_audio,
                end_to_first_audio_seconds=e2e,
                audio_output_latency_seconds=_number(metrics.get("playback_latency")),
            )
        )

    def summary(self) -> dict[str, int | float | None]:
        values = sorted(
            sample.end_to_first_audio_seconds
            for sample in self._samples
            if sample.end_to_first_audio_seconds is not None
        )
        return {
            "turns": len(values),
            "median_end_to_first_audio_seconds": median(values) if values else None,
            # Nearest-rank p90, documented so small synthetic sets are reproducible.
            "p90_end_to_first_audio_seconds": values[math.ceil(0.9 * len(values)) - 1]
            if values
            else None,
        }

    def stage_summary(self) -> dict[str, int | float | None]:
        return {
            "measured_turns": len(self._samples),
            "stage_turns": len(self._stages),
            "median_speech_end_to_commit_seconds": median(row[0] for row in self._stages)
            if self._stages
            else None,
            "median_commit_to_reply_ready_seconds": median(row[1] for row in self._stages)
            if self._stages
            else None,
            "median_reply_ready_to_audio_seconds": median(row[2] for row in self._stages)
            if self._stages
            else None,
        }

    def numeric_report(self) -> dict[str, object]:
        return {
            "summary": self.summary(),
            "samples": [asdict(sample) for sample in self._samples],
        }


def attach_latency(session: AgentSession[None]) -> LatencyCollector:
    collector = LatencyCollector()

    @session.on("conversation_item_added")
    def on_message(event: ConversationItemAddedEvent) -> None:
        if isinstance(event.item, llm.ChatMessage):
            collector.add_message(event.item)

    return collector


def emit_latency_report(collector: LatencyCollector) -> None:
    # Bypass SDK logging context/extras: this line contains only whitelisted numbers.
    print(json.dumps(collector.numeric_report(), sort_keys=True, allow_nan=False))
