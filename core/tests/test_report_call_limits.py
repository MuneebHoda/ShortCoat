"""Per-call limits (#115, owner decision 2026-11-12): setup keeps 10 s; report ITEM
calls get at most 30 s and SYNTHESIS at most 60 s, inside the absolute deadline."""

import asyncio
import math
from typing import Any

import httpx2
import pytest
from matchwise_core.llm import AnthropicProvider, Completion, Gateway, GatewayError, TokenUsage
from matchwise_core.llm.contracts import (
    REPORT_CALL_MAX_SECONDS,
    REPORT_ITEM_SECONDS,
    REPORT_SYNTHESIS_SECONDS,
    SETUP_CALL_SECONDS,
    ModelConfig,
    ModelSpec,
)
from matchwise_core.llm.mock import MockProvider
from pydantic import BaseModel, ConfigDict

MODELS = ModelConfig(ModelSpec("test", "setup-test"), ModelSpec("test", "report-test"))


class Value(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    value: str


class Recording(MockProvider):
    def __init__(self) -> None:
        super().__init__([Completion('{"value":"ok"}', TokenUsage(1, 1))] * 4)
        self.timeouts: list[float] = []

    async def complete(self, **kwargs: Any) -> Completion:
        self.timeouts.append(kwargs["timeout"])
        return await super().complete(**kwargs)


def generate(gateway: Gateway, purpose: str, seconds: float | None) -> Any:
    return gateway.generate(
        purpose=purpose,  # type: ignore[arg-type]
        system=("Trusted instructions",),
        data="{}",
        schema=Value,
        validate=Value.model_validate_json,
        deadline_seconds=seconds,
    )


def test_limits_are_the_approved_values() -> None:
    assert SETUP_CALL_SECONDS == 10
    assert REPORT_ITEM_SECONDS == 30
    assert REPORT_SYNTHESIS_SECONDS == 60
    assert REPORT_CALL_MAX_SECONDS == 60


def test_report_calls_may_use_longer_limits_but_setup_never_can() -> None:
    async def run() -> None:
        provider = Recording()
        gateway = Gateway(providers={"test": provider}, models=MODELS)
        try:
            await generate(gateway, "report", REPORT_SYNTHESIS_SECONDS)
            assert 30 < provider.timeouts[-1] <= 60
            await generate(gateway, "report", None)
            assert provider.timeouts[-1] <= SETUP_CALL_SECONDS
            await generate(gateway, "setup", None)
            assert provider.timeouts[-1] <= SETUP_CALL_SECONDS
            for purpose, seconds in (
                ("setup", 11.0),
                ("setup", 5.0),
                ("report", 60.5),
                ("report", 0.0),
                ("report", math.nan),
            ):
                with pytest.raises(GatewayError) as error:
                    await generate(gateway, purpose, seconds)
                assert error.value.code == "configuration"
            assert len(provider.timeouts) == 3
        finally:
            await gateway.aclose()

    asyncio.run(run())


def test_provider_ceiling_defaults_to_ten_seconds_and_caps_at_sixty() -> None:
    sent: list[float] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(1)
        return httpx2.Response(500)

    async def call(provider: AnthropicProvider, timeout: float) -> str:
        try:
            await provider.complete(
                model="claude-sonnet-5-5",
                system=("Trusted instructions",),
                data="{}",
                schema=Value,
                timeout=timeout,
            )
        except GatewayError as error:
            return error.code
        return "ok"

    async def run() -> None:
        setup = AnthropicProvider(api_key="synthetic-key", transport=httpx2.MockTransport(handler))
        report = AnthropicProvider(
            api_key="synthetic-key",
            transport=httpx2.MockTransport(handler),
            max_timeout=REPORT_CALL_MAX_SECONDS,
        )
        try:
            # The setup provider refuses a report-length call before any request.
            assert await call(setup, 30) == "configuration"
            assert sent == []
            # The report provider sends it (the synthetic server then fails it).
            assert await call(report, 30) == "unavailable"
            assert sent == [1]
            assert await call(report, 61) == "configuration"
        finally:
            await setup.aclose()
            await report.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("ceiling", [0, -1, 61, math.inf, math.nan])
def test_provider_rejects_an_invalid_ceiling(ceiling: float) -> None:
    with pytest.raises(GatewayError) as error:
        AnthropicProvider(api_key="synthetic-key", max_timeout=ceiling)
    assert error.value.code == "configuration"
