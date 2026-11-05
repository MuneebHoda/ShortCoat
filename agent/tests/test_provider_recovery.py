"""Bounded synthetic provider recovery; no real provider or confidential content."""

import asyncio
from pathlib import Path

import pytest
from interview_fakes import FakeModel
from matchwise_agent import interview
from matchwise_agent.state import Action
from test_interview import harness


@pytest.mark.parametrize("failures", [1, 2, 3])
def test_model_retries_share_one_three_attempt_budget(tmp_path: Path, failures: int) -> None:
    async def scenario() -> None:
        model = FakeModel(*(RuntimeError("SYNTHETIC_PRIVATE") for _ in range(failures)))
        h = harness(tmp_path, model=model, provider_recovery=True)
        await h.coordinator.prepare()
        result = await h.coordinator.respond()
        assert len(model.requests) == min(failures + 1, 3)
        assert h.coordinator.metrics.provider_failures == failures
        keys = [call.asset_key for call in h.speech.calls]
        assert keys.count("line:waiting_on_model") == (1 if failures >= 2 else 0)
        if failures < 3:
            assert result.delivered
            assert h.coordinator.state.end_reason is None
            assert keys[-1] is None
        else:
            assert result.code == "provider_failed"
            assert h.coordinator.state.end_reason == "error"
            assert keys == ["line:waiting_on_model", "line:technical_trouble"]
            assert model.closed and h.speech.closed
        await h.coordinator.aclose()

    asyncio.run(scenario())


def test_guard_regeneration_cannot_multiply_provider_attempts(tmp_path: Path) -> None:
    async def scenario() -> None:
        model = FakeModel(
            RuntimeError("SYNTHETIC_PRIVATE"),
            RuntimeError("SYNTHETIC_PRIVATE"),
            "<<action=greet; item=COMM-1>>BAN_FAMILY",
        )
        h = harness(tmp_path, model=model, provider_recovery=True)
        await h.coordinator.prepare()
        result = await h.coordinator.respond()
        assert len(model.requests) == 3
        assert result.fallback and result.regenerated
        assert h.coordinator.metrics.guard_rejections == 1
        assert all("BAN_FAMILY" not in call.text for call in h.speech.calls)
        assert h.coordinator.state.end_reason is None
        await h.coordinator.aclose()

    asyncio.run(scenario())


def test_hanging_model_is_cancelled_on_each_bounded_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        model = FakeModel()
        model.block = True
        h = harness(tmp_path, model=model, provider_recovery=True)
        await h.coordinator.prepare()
        result = await h.coordinator.respond()
        assert result.code == "provider_failed"
        assert len(model.requests) == model.cancelled_streams == 3
        assert h.coordinator.state.end_reason == "error"
        assert model.closed and h.speech.closed

    monkeypatch.setattr(interview, "_MODEL_SECONDS", 0.01)
    asyncio.run(scenario())


def test_cancel_during_last_retry_waiting_line_never_starts_third_call(tmp_path: Path) -> None:
    async def scenario() -> None:
        model = FakeModel(RuntimeError("SYNTHETIC_PRIVATE"), RuntimeError("SYNTHETIC_PRIVATE"))
        h = harness(tmp_path, model=model, provider_recovery=True)
        await h.coordinator.prepare()
        h.speech.block_before_start = True
        pending = asyncio.create_task(h.coordinator.respond())
        await h.speech.entered.wait()
        result = await h.coordinator.handle(Action("pause", source="student"))
        assert result.accepted
        assert (await pending).code == "cancelled"
        assert len(model.requests) == 2
        assert h.coordinator.state.paused
        assert not h.coordinator.history
        await h.coordinator.aclose()

    asyncio.run(scenario())


def test_spoken_question_is_not_replayed_after_speech_failure(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = harness(tmp_path, provider_recovery=True)
        await h.coordinator.prepare()
        h.speech.play_failure = RuntimeError("SYNTHETIC_PRIVATE")
        h.speech.fail_after_start = True
        result = await h.coordinator.respond()
        assert result.code == "provider_failed"
        assert len(h.model.requests) == 1
        assert [call.asset_key for call in h.speech.calls] == [None, "line:technical_trouble"]
        assert h.coordinator.state.end_reason == "error"

    asyncio.run(scenario())
