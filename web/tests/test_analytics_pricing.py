"""Exact synthetic arithmetic and safe configuration failures; no live prices."""

import json
import traceback
from decimal import Decimal

import pytest
from matchwise_core.config import ConfigurationError
from matchwise_core.interview_contracts import ContractError, TokenUsage, UsageRequest
from matchwise_web.analytics.pricing import PriceTable
from matchwise_web.config import WebSettings

CANARY = "synthetic CV transcript report secret"


def table() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "asOf": "2026-11-09",
        "currency": "USD",
        "models": [
            {
                "provider": "anthropic",
                "model": "synthetic-model",
                "inputUsdPerMillion": "1.25",
                "outputUsdPerMillion": "5",
                "cacheReadUsdPerMillion": "0.125",
                "cacheWriteUsdPerMillion": "1.5625",
            }
        ],
        "sttUsdPerHour": "0.12",
        "ttsUsdPerHour": "0.70",
        "agentUsdPerMinute": "0.01",
    }


def usage() -> UsageRequest:
    return UsageRequest(
        schema_version=1,
        job_id="job-synthetic",
        live_tokens=TokenUsage(
            input_tokens=1000000,
            output_tokens=2000000,
            cache_read_tokens=3000000,
            cache_write_tokens=4000000,
        ),
        setup_tokens=TokenUsage(),
        report_tokens=TokenUsage(),
        stt_seconds=1800,
        tts_seconds=720,
        agent_minutes=32,
        report_delivered=False,
    )


def test_decimal_cost_separates_uncached_cache_and_duration_units() -> None:
    prices = PriceTable.from_json(json.dumps(table()))
    # 1.25 + 10 + .375 + 6.25 + .06 + .14 + .32; synthetic rates only.
    assert prices.estimate(
        usage(), {"live_provider": "anthropic", "live_model": "synthetic-model"}
    ) == Decimal("18.39500000")


def test_unknown_price_or_measurement_is_not_free_usage() -> None:
    prices = PriceTable.from_json(json.dumps(table()))
    assert prices.estimate(usage(), {}) is None
    known = {"live_provider": "anthropic", "live_model": "synthetic-model"}
    assert prices.estimate(usage().model_copy(update={"setup_tokens": None}), known) is None
    prices = PriceTable.from_json(json.dumps(table() | {"sttUsdPerHour": None}))
    assert prices.estimate(usage(), known) is None


def test_explicit_zero_prices_and_measured_zero_are_distinct_from_unknown() -> None:
    configured = table()
    configured["models"] = [
        {
            "provider": "anthropic",
            "model": "synthetic-model",
            "inputUsdPerMillion": "0",
            "outputUsdPerMillion": "0",
            "cacheReadUsdPerMillion": "0",
            "cacheWriteUsdPerMillion": "0",
        }
    ]
    for key in ("sttUsdPerHour", "ttsUsdPerHour", "agentUsdPerMinute"):
        configured[key] = "0"
    prices = PriceTable.from_json(json.dumps(configured))
    assert prices.estimate(
        usage(), {"live_provider": "anthropic", "live_model": "synthetic-model"}
    ) == Decimal("0.00000000")


@pytest.mark.parametrize(
    "change",
    [
        {"currency": "EUR"},
        {"asOf": "not-a-date"},
        {"asOf": None},
        {"sttUsdPerHour": "-1"},
        {"sttUsdPerHour": "NaN"},
        {"sttUsdPerHour": "Infinity"},
        {"sttUsdPerHour": True},
        {"sttUsdPerHour": "1000001"},
        {"sttUsdPerHour": "0.000000001"},
        {"transcript": CANARY},
        {"models": [CANARY]},
    ],
)
def test_price_contract_rejects_invalid_or_content_fields(change: dict[str, object]) -> None:
    with pytest.raises(ContractError) as caught:
        PriceTable.from_json(json.dumps(table() | change))
    assert CANARY not in "".join(traceback.format_exception(caught.value))


def test_duplicate_models_json_keys_and_oversize_are_rejected() -> None:
    configured = table()
    configured["models"] = [*configured["models"], *configured["models"]]  # type: ignore[misc]
    with pytest.raises(ContractError):
        PriceTable.from_json(json.dumps(configured))
    raw = json.dumps(table())
    with pytest.raises(ContractError):
        PriceTable.from_json(raw[:-1] + ', "currency":"USD"}')
    with pytest.raises(ContractError):
        PriceTable.from_json(raw + " " * 32769, max_bytes=32768)


def test_price_configuration_validates_privately_and_has_no_default_rates() -> None:
    env = {"MOCK_MODE": "true", "PRICE_TABLE_JSON": json.dumps(table())}
    assert WebSettings.from_environment(env).price_table_json is not None
    assert WebSettings.from_environment({"MOCK_MODE": "true"}).price_table_json is None
    with pytest.raises(ConfigurationError) as caught:
        WebSettings.from_environment(env | {"PRICE_TABLE_JSON": json.dumps({"content": CANARY})})
    assert caught.value.setting == "PRICE_TABLE_JSON" and caught.value.code == "invalid_value"
    assert CANARY not in "".join(traceback.format_exception(caught.value))
