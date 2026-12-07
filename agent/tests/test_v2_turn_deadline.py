"""Whole-turn deadlines with a delayed scheduler and a cancellation-resistant synthetic model."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from interview_fakes import turn_data
from matchwise_agent.prompts import PromptBlocks
from test_interview import DirectorModel, harness, reach, settle_director


def test_expired_answer_budget_skips_both_optional_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2", model=DirectorModel())
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, "PROF-1")
        stem = coordinator.current_director_authority().next_items[0].stem
        assert (await coordinator.record_answer("Completed synthetic answer.")).accepted
        loop = asyncio.get_running_loop()
        now = loop.time
        monkeypatch.setattr(loop, "time", lambda: now() + 1.1)
        assert (await coordinator.respond()).delivered
        assert not value.model.requests and value.speech.calls[-1].text == stem
        await coordinator.aclose()

    asyncio.run(scenario())


def test_corrected_final_and_stubborn_bridge_share_remaining_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        offset = 0.0
        loop = asyncio.get_running_loop()
        now = loop.time
        monkeypatch.setattr(loop, "time", lambda: now() + offset)
        bridge = asyncio.Event()
        cancelled = asyncio.Event()
        release = asyncio.Event()

        class Model(DirectorModel):
            async def stream(self, prompt: PromptBlocks) -> AsyncIterator[str]:
                nonlocal offset
                data = turn_data(prompt)
                if data.get("purpose") != "voice_bridge":
                    if data["current_answer"] == "Corrected final answer.":
                        offset += 0.4
                    async for chunk in super().stream(prompt):
                        yield chunk
                    return
                self.requests.append(prompt)
                bridge.set()
                yield "Let's explore "
                while not release.is_set():
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        cancelled.set()
                yield "another aspect."

        value = harness(tmp_path, conversation_version="v2", model=Model())
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, "PROF-1")
        coordinator.ingest_director_transcript("Initial answer draft.", is_final=False)
        value.clock.advance(3)
        await coordinator.tick()
        await settle_director(value)
        stem = coordinator.current_director_authority().next_items[0].stem
        assert (await coordinator.record_answer("Corrected final answer.")).accepted
        offset += 0.4  # Scheduling before respond() uses the same budget.
        result = asyncio.create_task(coordinator.respond())
        try:
            await asyncio.wait_for(bridge.wait(), 2)
            offset += 0.3  # Only 0.2 seconds had remained when Voice started.
            assert (await asyncio.wait_for(asyncio.shield(result), 0.1)).delivered
            await asyncio.wait_for(cancelled.wait(), 0.1)
            assert value.speech.calls[-1].text == stem
            requests = [turn_data(prompt) for prompt in value.model.requests]
            assert requests[1]["current_answer"] == "Corrected final answer."
            assert requests[2]["approved_question"] == stem
            assert len(requests) == 3
            assert coordinator._optional_model_busy
            coordinator.ingest_director_transcript("Another answer.", is_final=False)
            value.clock.advance(3)
            await coordinator.tick()
            assert (await coordinator.record_answer("Another answer.")).accepted
            assert (await coordinator.respond()).delivered
            assert len(value.model.requests) == 3 and coordinator.metrics.provider_failures == 0
        finally:
            release.set()
            await result
            await coordinator.aclose()
        assert not coordinator._optional_model_busy

    asyncio.run(scenario())
