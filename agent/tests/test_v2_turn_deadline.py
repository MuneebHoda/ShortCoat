"""Whole-turn deadlines with a delayed scheduler and a cancellation-resistant synthetic model."""

import asyncio
import json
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


@pytest.mark.parametrize("corrected", [False, True])
def test_inflight_followup_reused_only_for_exact_final(tmp_path: Path, corrected: bool) -> None:
    async def scenario() -> None:
        own_action = "How did you confirm the issue you spotted?"
        team_action = "What did you do after the nurse spotted the issue?"

        class Model(DirectorModel):
            async def stream(self, prompt: PromptBlocks) -> AsyncIterator[str]:
                data = turn_data(prompt)
                if data.get("purpose") == "voice_bridge":
                    return
                self.requests.append(prompt)
                self.entered.set()
                try:
                    await self.release.wait()
                except asyncio.CancelledError:
                    self.cancelled_streams += 1
                    raise
                yield json.dumps(
                    {
                        "move": "follow_up",
                        "item": data["current_item"],
                        "cv": [],
                        "hook": "",
                        "ask": team_action if "nurse" in data["current_answer"] else own_action,
                    }
                )

        model = Model()
        value = harness(tmp_path, conversation_version="v2", model=model)
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, "PROF-1")
        original = "I spotted the issue."
        final = "Actually the nurse spotted the issue." if corrected else original
        coordinator.ingest_director_transcript(original, is_final=False)
        value.clock.advance(3)
        await coordinator.tick()
        await asyncio.wait_for(model.entered.wait(), 1)
        assert (await coordinator.record_answer(final)).accepted
        responding = asyncio.create_task(coordinator.respond())
        await asyncio.sleep(0)
        model.release.set()
        assert (await responding).delivered
        decisions = [
            turn_data(p)["current_answer"]
            for p in model.requests
            if turn_data(p).get("purpose") != "voice_bridge"
        ]
        assert decisions == ([original, final] if corrected else [original])
        assert value.speech.calls[-1].text == (team_action if corrected else own_action)
        assert model.cancelled_streams == int(corrected)
        await coordinator.aclose()

    asyncio.run(scenario())


def test_matching_inflight_followup_expires_with_the_original_turn_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        model = DirectorModel()
        model.block = True
        value = harness(tmp_path, conversation_version="v2", model=model)
        coordinator = value.coordinator
        await coordinator.prepare()
        await reach(value, "PROF-1")
        stem = coordinator.current_director_authority().next_items[0].stem
        answer = "I asked a teammate to check the result."
        coordinator.ingest_director_transcript(answer, is_final=False)
        value.clock.advance(3)
        await coordinator.tick()
        await asyncio.wait_for(model.entered.wait(), 1)
        assert (await coordinator.record_answer(answer)).accepted
        response = asyncio.create_task(coordinator.respond())
        await asyncio.sleep(0)
        loop = asyncio.get_running_loop()
        now = loop.time
        monkeypatch.setattr(loop, "time", lambda: now() + 1.1)
        assert (await response).delivered
        await coordinator.aclose()
        assert value.speech.calls[-1].text == stem
        assert len(model.requests) == model.cancelled_streams == 1

    asyncio.run(scenario())
