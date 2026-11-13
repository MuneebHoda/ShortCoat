"""Project SDK/state measurements into bounded cumulative metadata, never content."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from livekit.agents import AgentSession
from livekit.agents.metrics import AgentSessionUsage, LLMModelUsage, STTModelUsage, TTSModelUsage
from livekit.agents.voice.events import SessionUsageUpdatedEvent
from matchwise_core.interview_contracts import EventRequest, TimingSummary, TokenUsage, UsageRequest

from .interview import InterviewCoordinator
from .latency import LatencyCollector
from .prompts import ModelMetrics


class UsageError(ValueError):
    def __init__(self) -> None:
        super().__init__("interview_usage: invalid_measurement")


def _count(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 9007199254740991:
        raise UsageError()
    return value


def _seconds(value: object) -> float:
    if (
        type(value) not in (int, float)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not 0 <= value <= 86400
    ):
        raise UsageError()
    return float(value)


def _tokens(values: Sequence[ModelMetrics]) -> TokenUsage | None:
    if not values:
        return None
    input_tokens = output_tokens = reads = writes = 0
    for value in values:
        prompt = _count(value.prompt_tokens)
        read = _count(value.cache_read_tokens)
        write = _count(value.cache_creation_tokens)
        if read + write > prompt:
            raise UsageError()
        # LiveKit's Anthropic prompt total includes both cache categories.
        # The shared wire uses uncached input, matching the direct gateway.
        input_tokens += prompt - read - write
        output_tokens += _count(value.completion_tokens)
        reads += read
        writes += write
    return TokenUsage(
        input_tokens=_count(input_tokens),
        output_tokens=_count(output_tokens),
        cache_read_tokens=_count(reads),
        cache_write_tokens=_count(writes),
    )


def _maximum(left: TokenUsage | None, right: TokenUsage | None) -> TokenUsage | None:
    if left is None:
        return right
    if right is None:
        return left
    return TokenUsage(
        input_tokens=max(left.input_tokens, right.input_tokens),
        output_tokens=max(left.output_tokens, right.output_tokens),
        cache_read_tokens=max(left.cache_read_tokens, right.cache_read_tokens),
        cache_write_tokens=max(left.cache_write_tokens, right.cache_write_tokens),
    )


@dataclass(frozen=True, slots=True)
class NumericUsage:
    live_tokens: TokenUsage | None = None
    stt_seconds: float = 0
    tts_seconds: float = 0


def project_usage(value: AgentSessionUsage) -> NumericUsage:
    """Read only declared numeric fields, never model/provider strings or raw events."""
    llm_values: list[ModelMetrics] = []
    stt = tts = 0.0
    for item in value.model_usage:
        if isinstance(item, LLMModelUsage):
            llm_values.append(
                ModelMetrics(
                    item.input_tokens,
                    item.output_tokens,
                    item.input_cached_tokens,
                    item.input_cache_creation_tokens,
                )
            )
        elif isinstance(item, STTModelUsage):
            stt += _seconds(item.audio_duration)
        elif isinstance(item, TTSModelUsage):
            tts += _seconds(item.audio_duration)
    return NumericUsage(_tokens(llm_values), _seconds(stt), _seconds(tts))


class UsageCollector:
    def __init__(self) -> None:
        self.numeric = NumericUsage()
        self.valid = True

    def update(self, usage: AgentSessionUsage) -> None:
        try:
            projected = project_usage(usage)
        except Exception:
            # Raw SDK exceptions may include model identifiers or request content.
            self.valid = False
            return
        self.numeric = NumericUsage(
            _maximum(self.numeric.live_tokens, projected.live_tokens),
            max(self.numeric.stt_seconds, projected.stt_seconds),
            max(self.numeric.tts_seconds, projected.tts_seconds),
        )
        self.valid = True

    def request(
        self,
        job_id: str,
        elapsed_seconds: float,
        coordinator: InterviewCoordinator,
        latency: LatencyCollector,
        *,
        live_provider: str | None = None,
        live_model: str | None = None,
        report_delivered: bool = False,
        report_tokens: TokenUsage | None = None,
    ) -> UsageRequest:
        if not self.valid:
            raise UsageError()
        if (live_provider, live_model) not in (
            (None, None),
            ("anthropic", "claude-haiku-5-5"),
        ):
            raise UsageError()
        state = coordinator.state
        live = _maximum(self.numeric.live_tokens, _tokens(coordinator.model_metrics))
        if live is None and coordinator.metrics.model_calls == 0:
            live = TokenUsage()
        return UsageRequest(
            schema_version=1,
            job_id=job_id,
            live_tokens=live,
            # Setup is owned by the web process. Report tokens come from the report
            # step (#115) when one ran; numbers only.
            setup_tokens=None,
            report_tokens=report_tokens,
            stt_seconds=self.numeric.stt_seconds,
            tts_seconds=self.numeric.tts_seconds,
            agent_minutes=_seconds(elapsed_seconds) / 60,
            report_delivered=report_delivered,
            timings=TimingSummary.model_validate(latency.summary()),
            asked_item_ids=tuple(
                item for item in state.asked_item_ids if item in state.selection.random_item_ids
            ),
            cv_question_count=sum(
                item in state.asked_item_ids for item in state.application_item_ids
            ),
            red_flag_asked=state.red_flag_asked,
            live_provider="anthropic" if live_provider is not None else None,
            live_model="claude-haiku-5-5" if live_model is not None else None,
        )


def attach_usage(session: AgentSession[None]) -> UsageCollector:
    collector = UsageCollector()

    @session.on("session_usage_updated")
    def updated(event: SessionUsageUpdatedEvent) -> None:
        collector.update(event.usage)

    return collector


def error_events(
    interview_id: UUID, job_id: str, coordinator: InterviewCoordinator
) -> tuple[EventRequest, ...]:
    metrics = coordinator.metrics
    values = (
        ("provider_error", metrics.provider_failures),
        ("invalid_control", metrics.invalid_controls),
        ("cleanup_failed", metrics.cleanup_failures),
        ("client_disconnected", int(coordinator.state.error_code == "client_disconnected")),
    )
    return tuple(
        EventRequest.model_validate(
            {
                "schema_version": 1,
                "interview_id": interview_id,
                "job_id": job_id,
                "code": code,
                "count": count,
            }
        )
        for code, count in values
        if count
    )
