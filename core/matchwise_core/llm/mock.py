"""Explicitly injected deterministic test provider; never a production fallback."""

from collections.abc import Sequence

from pydantic import BaseModel

from .contracts import Completion, GatewayError, fail


class MockProvider:
    def __init__(self, responses: Sequence[Completion | GatewayError]) -> None:
        self._responses = tuple(responses)
        self.calls = 0
        self.closed = False

    async def complete(
        self,
        *,
        model: str,
        system: tuple[str, ...],
        data: str,
        schema: type[BaseModel],
        timeout: float,
        max_tokens: int = 4096,
    ) -> Completion:
        if self.closed:
            fail("closed")
        if self.calls >= len(self._responses):
            fail("unavailable")
        response = self._responses[self.calls]
        self.calls += 1
        if isinstance(response, GatewayError):
            fail(response.code)
        return response

    async def aclose(self) -> None:
        self.closed = True
