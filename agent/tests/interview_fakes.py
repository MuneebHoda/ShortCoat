"""In-memory adversarial model and speech ports; only synthetic text is used."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, cast

from matchwise_agent.prompts import PromptBlocks
from matchwise_agent.speech import PlaybackResult, StartedCallback

Part = str | BaseException
Response = str | BaseException | Sequence[Part]
Hook = Callable[[], Awaitable[None]]


class ConstantRandom:
    def __init__(self, value: float = 0.9) -> None:
        self.value = value

    def random(self) -> float:
        return self.value


def turn_data(prompt: PromptBlocks) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(prompt.turn.splitlines()[1]))


def default_response(prompt: PromptBlocks) -> str:
    metadata = turn_data(prompt)
    allowed = metadata["allowed_actions"]
    if metadata["next_item"] is not None:
        verb = "greet" if "greet" in allowed else "next_question"
        return (
            f"<<action={verb}; item={metadata['next_item']}>>"
            f"Synthetic natural wording for {metadata['next_item']}."
        )
    if "close" in allowed:
        return "<<action=close>>Synthetic approved closing conversation."
    return "<<action=other>>Synthetic permitted conversational reply."


class FakeModel:
    def __init__(self, *responses: Response, chunk_size: int = 7) -> None:
        self.responses = list(responses)
        self.requests: list[PromptBlocks] = []
        self.chunk_size = chunk_size
        self.closed = False
        self.block = False
        self.block_after_parts: int | None = None
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled_streams = 0

    async def stream(self, prompt: PromptBlocks) -> AsyncIterator[str]:
        self.requests.append(prompt)
        try:
            if self.block:
                self.entered.set()
                await self.release.wait()
            response = self.responses.pop(0) if self.responses else default_response(prompt)
            if isinstance(response, BaseException):
                raise response
            parts: Sequence[Part]
            if isinstance(response, str):
                parts = tuple(
                    response[i : i + self.chunk_size]
                    for i in range(0, len(response), self.chunk_size)
                )
            else:
                parts = response
            for index, part in enumerate(parts, 1):
                if isinstance(part, BaseException):
                    raise part
                yield part
                if self.block_after_parts == index:
                    self.entered.set()
                    await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled_streams += 1
            raise

    async def aclose(self) -> None:
        self.closed = True
        self.release.set()


@dataclass(frozen=True, slots=True, repr=False)
class SpeechCall:
    text: str
    asset_key: str | None


class FakeSpeech:
    def __init__(self) -> None:
        self.assets: dict[str, str] = {}
        self.prepared: list[tuple[str, str]] = []
        self.calls: list[SpeechCall] = []
        self.captions: list[str] = []
        self.closed = False
        self.cancelled = False
        self.cancel_calls = 0
        self.block_before_start = False
        self.block_after_start = False
        self.entered = asyncio.Event()
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.before_start: Hook | None = None
        self.after_started: Hook | None = None
        self.outcomes: list[PlaybackResult] = []
        self.prepare_failure: BaseException | None = None
        self.play_failure: BaseException | None = None
        self.fail_after_start = False
        self.partial_text = "Approved synthetic partial speech."

    @property
    def prepared_keys(self) -> tuple[str, ...]:
        return tuple(sorted(self.assets))

    async def prepare(self, key: str, text: str) -> None:
        if self.prepare_failure is not None:
            raise self.prepare_failure
        assert not self.closed
        assert key not in self.assets or self.assets[key] == text
        self.assets[key] = text
        self.prepared.append((key, text))

    async def play(
        self, text: str, *, asset_key: str | None = None, on_started: StartedCallback
    ) -> PlaybackResult:
        assert not self.closed
        if asset_key is not None:
            assert self.assets[asset_key] == text
        self.calls.append(SpeechCall(text, asset_key))
        self.cancelled = False
        self.release.clear()
        self.entered.set()
        if self.block_before_start:
            await self.release.wait()
        if self.cancelled:
            return PlaybackResult(False, False)
        if self.before_start is not None:
            await self.before_start()
        if self.play_failure is not None and not self.fail_after_start:
            raise self.play_failure
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if outcome is not None and not outcome.started:
            return outcome
        await on_started()
        self.started.set()
        if self.after_started is not None:
            await self.after_started()
        if self.block_after_start:
            await self.release.wait()
        if self.play_failure is not None:
            raise self.play_failure
        if outcome is None:
            outcome = (
                PlaybackResult(True, False, self.partial_text)
                if self.cancelled
                else PlaybackResult(True, True, text, evidence="sdk_complete")
            )
        if outcome.spoken_text:
            self.captions.append(outcome.spoken_text)
        return outcome

    async def cancel(self) -> None:
        self.cancel_calls += 1
        self.cancelled = True
        self.release.set()

    async def aclose(self) -> None:
        self.closed = True
        self.assets.clear()
        await self.cancel()
