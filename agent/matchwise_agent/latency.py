"""Project supported SDK timing fields into content-free, in-memory measurements."""

import json
import math
from dataclasses import asdict, dataclass
from statistics import median

from livekit.agents import AgentSession, llm
from livekit.agents.voice.events import ConversationItemAddedEvent


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None


@dataclass(frozen=True, slots=True)
class TurnLatency:
    # SDK speech timestamps use wall-clock seconds; durations below are seconds.
    student_speech_end_at: float | None
    llm_first_token_seconds: float | None
    tts_first_audio_seconds: float | None
    agent_audio_available_at: float | None
    end_to_first_audio_seconds: float | None
    audio_output_latency_seconds: float | None


class LatencyCollector:
    def __init__(self) -> None:
        self._samples: list[TurnLatency] = []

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
