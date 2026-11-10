"""Explicit, dated USD estimates. No built-in vendor prices or network lookups."""

from collections.abc import Mapping
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal, Self

from matchwise_core.interview_contracts import UsageRequest, WireModel
from pydantic import Field, model_validator

from ..db.inputs import ModelIdentifier, Provider

Rate = Annotated[Decimal, Field(ge=0, le=1000000, max_digits=16, decimal_places=8)]


class ModelPrice(WireModel):
    provider: Provider
    model: ModelIdentifier
    input_usd_per_million: Rate
    output_usd_per_million: Rate
    cache_read_usd_per_million: Rate
    cache_write_usd_per_million: Rate


class PriceTable(WireModel):
    schema_version: Literal[1]
    as_of: date
    currency: Literal["USD"]
    models: Annotated[tuple[ModelPrice, ...], Field(max_length=32)]
    stt_usd_per_hour: Rate | None
    tts_usd_per_hour: Rate | None
    agent_usd_per_minute: Rate | None

    @model_validator(mode="after")
    def unique_models(self) -> Self:
        keys = [(entry.provider, entry.model) for entry in self.models]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate_price")
        return self

    def estimate(self, value: UsageRequest, row: Mapping[str, object]) -> Decimal | None:
        """All components must be measured; a missing used rate means unknown.

        Input tokens exclude cache reads/writes. Duration rates are explicit
        estimates, not a claim to reproduce a provider's token-based invoice.
        """
        total = Decimal(0)
        prices: dict[tuple[str, str], ModelPrice] = {
            (entry.provider, entry.model): entry for entry in self.models
        }
        for purpose, provider, model in (
            (value.live_tokens, row.get("live_provider"), row.get("live_model")),
            (value.setup_tokens, row.get("setup_provider"), row.get("plan_model")),
            (value.report_tokens, row.get("report_provider"), row.get("report_model")),
        ):
            if purpose is None:
                return None
            counts = (
                purpose.input_tokens,
                purpose.output_tokens,
                purpose.cache_read_tokens,
                purpose.cache_write_tokens,
            )
            if not any(counts):
                continue
            if not isinstance(provider, str) or not isinstance(model, str):
                return None
            price = prices.get((provider, model))
            if price is None:
                return None
            rates = (
                price.input_usd_per_million,
                price.output_usd_per_million,
                price.cache_read_usd_per_million,
                price.cache_write_usd_per_million,
            )
            total += sum(
                (Decimal(count) * rate for count, rate in zip(counts, rates, strict=True)),
                Decimal(0),
            ) / Decimal(1000000)
        for amount, rate, divisor in (
            (value.stt_seconds, self.stt_usd_per_hour, 3600),
            (value.tts_seconds, self.tts_usd_per_hour, 3600),
            (value.agent_minutes, self.agent_usd_per_minute, 1),
        ):
            if amount:
                if rate is None:
                    return None
                total += Decimal(str(amount)) * rate / Decimal(divisor)
        result = total.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
        # Match Numeric(18,8); never overflow or silently fabricate a clipped cost.
        return result if result < Decimal("10000000000") else None
