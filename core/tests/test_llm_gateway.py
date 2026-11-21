"""Synthetic transport tests for the real pinned SDK; no vendor calls or private fixtures."""

import asyncio
import json
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from matchwise_core.llm import (
    AnthropicProvider,
    Completion,
    Gateway,
    GatewayError,
    MockProvider,
    ModelConfig,
    ModelSpec,
    Purpose,
    TokenUsage,
)
from matchwise_core.llm.anthropic import REQUEST_LIMIT, RESPONSE_LIMIT
from pydantic import BaseModel, ConfigDict, Field

CANARY = "SYNTHETIC_PRIVATE_CANARY_NOT_AN_APPLICANT"
MODELS = ModelConfig(
    setup=ModelSpec("anthropic", "claude-haiku-5-5"),
    report=ModelSpec("anthropic", "claude-sonnet-5-5"),
)


class Value(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    value: str = Field(max_length=30)


def message(raw: str = '{"value":"ok"}', **updates: Any) -> dict[str, Any]:
    return {
        "id": "msg_synthetic",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": raw}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 20},
        **updates,
    }


def run_sdk(
    handler: Callable[[httpx2.Request], httpx2.Response],
    *,
    data: str = CANARY,
    purpose: Purpose = "setup",
) -> Any:
    async def run() -> Any:
        provider = AnthropicProvider(
            api_key="synthetic-key", transport=httpx2.MockTransport(handler)
        )
        gateway = Gateway(providers={"anthropic": provider}, models=MODELS)
        try:
            return await gateway.generate(
                purpose=purpose,
                system=("Trusted instructions",),
                data=data,
                schema=Value,
                validate=Value.model_validate_json,
            )
        finally:
            await gateway.aclose()

    return asyncio.run(run())


def test_sdk_request_uses_verified_contract_and_static_only_cache() -> None:
    captured: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://api.anthropic.com/v1/messages"
        assert request.headers["anthropic-version"] == "2023-06-01"
        assert request.headers["x-api-key"] == "synthetic-key"
        body = json.loads(request.content)
        captured.append(body)
        assert body["model"] == "claude-haiku-5-5"
        assert body["thinking"] == {"type": "disabled"}
        assert body["output_config"]["effort"] == "low"
        assert body["output_config"]["format"]["type"] == "json_schema"
        assert body["system"] == [
            {
                "type": "text",
                "text": "Trusted instructions",
                "cache_control": {"type": "ephemeral", "ttl": "1h"},
            }
        ]
        assert body["messages"] == [{"role": "user", "content": CANARY}]
        assert (
            not {"temperature", "top_p", "top_k", "tools", "tool_choice", "cache_control"}
            & body.keys()
        )
        assert CANARY not in json.dumps(body["output_config"])
        return httpx2.Response(200, json=message())

    result = run_sdk(handler)
    assert result.content == Value(value="ok")
    assert result.usage == TokenUsage(10, 20)
    assert result.attempts == len(captured) == 1
    assert 0 <= result.elapsed_seconds < 10
    assert CANARY not in repr(result)


def test_report_dispatch_uses_separate_model_without_evaluator() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        assert body["model"] == "claude-sonnet-5-5"
        assert body["thinking"] == {"type": "between_tools"}
        assert body["output_config"]["format"]["type"] == "json_schema"
        assert body["system"][0]["text"] == "Trusted instructions"
        return httpx2.Response(200, json=message())

    assert run_sdk(handler, purpose="report").content.value == "ok"


@pytest.mark.parametrize("bad", ["not json", '{"value":2}', '{"value":"' + "x" * 31 + '"}'])
def test_single_schema_repair_uses_original_validation_and_combines_usage(bad: str) -> None:
    calls: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 1:
            return httpx2.Response(200, json=message(bad))
        repair = json.loads(body["messages"][0]["content"])
        assert repair == {
            "operation": "repair_structured_output",
            "validationErrors": ["invalid_output"],
            "inputData": CANARY,
            "candidateOutput": bad,
        }
        assert body["system"] == calls[0]["system"]
        return httpx2.Response(200, json=message())

    result = run_sdk(handler)
    assert result.attempts == 2
    assert result.usage == TokenUsage(20, 40)


def test_invalid_output_repairs_at_most_once_without_private_error() -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(200, json=message(CANARY))

    with pytest.raises(GatewayError, match="invalid_output") as caught:
        run_sdk(handler)
    assert calls == caught.value.attempts == 2
    assert caught.value.usage == TokenUsage(20, 40)
    assert CANARY not in str(caught.value) + repr(caught.value)
    assert caught.value.__cause__ is caught.value.__context__ is None


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "configuration"),
        (401, "configuration"),
        (403, "configuration"),
        (404, "configuration"),
        (429, "throttled"),
        (500, "unavailable"),
        (503, "unavailable"),
        (529, "unavailable"),
        (302, "unavailable"),
    ],
)
def test_sdk_status_failures_are_sanitized_and_never_retried(status: int, code: str) -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(
            status,
            json={"error": {"type": "synthetic", "message": CANARY}},
            headers={"location": "https://example.invalid", "retry-after": "99"},
        )

    with pytest.raises(GatewayError, match=code) as caught:
        run_sdk(handler)
    assert calls == caught.value.attempts == 1
    assert CANARY not in str(caught.value) + repr(caught.value)
    assert caught.value.__cause__ is caught.value.__context__ is None


@pytest.mark.parametrize("stop,code", [("refusal", "refused"), ("max_tokens", "truncated")])
def test_refusal_and_truncation_do_not_get_schema_repair(stop: str, code: str) -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(200, json=message(CANARY, stop_reason=stop))

    with pytest.raises(GatewayError, match=code) as caught:
        run_sdk(handler)
    assert calls == 1
    assert caught.value.usage == TokenUsage(10, 20)


def test_sdk_timeout_is_sanitized_and_failfast() -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        raise httpx2.ReadTimeout(CANARY, request=request)

    with pytest.raises(GatewayError, match="timeout") as caught:
        run_sdk(handler)
    assert calls == 1
    assert caught.value.__context__ is None


def test_explicit_models_and_configuration_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", CANARY)
    with pytest.raises(GatewayError, match="configuration"):
        AnthropicProvider(api_key="synthetic")
    monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS")
    with pytest.raises(GatewayError, match="configuration"):
        AnthropicProvider(api_key="")

    async def run() -> None:
        provider = AnthropicProvider(
            api_key="synthetic",
            transport=httpx2.MockTransport(
                lambda request: pytest.fail("unsupported model must not reach transport")
            ),
        )
        gateway = Gateway(
            providers={"anthropic": provider},
            models=ModelConfig(setup=ModelSpec("anthropic", "unknown-model"), report=MODELS.report),
        )
        try:
            with pytest.raises(GatewayError, match="configuration"):
                await gateway.generate(
                    purpose="setup",
                    system=("trusted",),
                    data=CANARY,
                    schema=Value,
                    validate=Value.model_validate_json,
                )
        finally:
            await gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("deadline", [0, -1, 11, float("inf"), float("nan")])
def test_gateway_rejects_extended_or_invalid_deadline(deadline: float) -> None:
    with pytest.raises(GatewayError, match="configuration"):
        Gateway(providers={}, models=MODELS, deadline_seconds=deadline)


def test_absolute_deadline_includes_repair_and_cancels_transport() -> None:
    async def run() -> None:
        calls, cancelled = 0, False

        async def handler(request: httpx2.Request) -> httpx2.Response:
            nonlocal calls, cancelled
            calls += 1
            if calls == 1:
                await asyncio.sleep(0.02)
                return httpx2.Response(200, json=message("invalid"))
            try:
                await asyncio.sleep(30)
            finally:
                cancelled = True
            return httpx2.Response(200, json=message())

        provider = AnthropicProvider(api_key="synthetic", transport=httpx2.MockTransport(handler))
        gateway = Gateway(providers={"anthropic": provider}, models=MODELS, deadline_seconds=0.05)
        started = time.monotonic()
        try:
            with pytest.raises(GatewayError, match="timeout") as caught:
                await gateway.generate(
                    purpose="setup",
                    system=("trusted",),
                    data=CANARY,
                    schema=Value,
                    validate=Value.model_validate_json,
                )
            assert caught.value.attempts == calls == 2
            assert caught.value.usage == TokenUsage(10, 20)
            assert cancelled and time.monotonic() - started < 0.5
        finally:
            await gateway.aclose()

    asyncio.run(run())


def test_deadline_accounts_for_synchronous_validation() -> None:
    async def run() -> None:
        provider = MockProvider([Completion('{"value":"ok"}')])
        gateway = Gateway(providers={"anthropic": provider}, models=MODELS, deadline_seconds=0.01)

        def validate(raw: str) -> Value:
            time.sleep(0.02)
            return Value.model_validate_json(raw)

        with pytest.raises(GatewayError, match="timeout"):
            await gateway.generate(
                purpose="setup", system=("trusted",), data=CANARY, schema=Value, validate=validate
            )
        assert provider.calls == 1
        await gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("repair", [False, True])
def test_cancellation_propagates_during_initial_or_repair_call(repair: bool) -> None:
    async def run() -> None:
        entered, cancelled = asyncio.Event(), asyncio.Event()
        calls = 0

        async def handler(request: httpx2.Request) -> httpx2.Response:
            nonlocal calls
            calls += 1
            if repair and calls == 1:
                return httpx2.Response(200, json=message("invalid"))
            entered.set()
            try:
                await asyncio.sleep(30)
            finally:
                cancelled.set()
            return httpx2.Response(200, json=message())

        provider = AnthropicProvider(api_key="synthetic", transport=httpx2.MockTransport(handler))
        gateway = Gateway(providers={"anthropic": provider}, models=MODELS)
        task = asyncio.create_task(
            gateway.generate(
                purpose="setup",
                system=("trusted",),
                data=CANARY,
                schema=Value,
                validate=Value.model_validate_json,
            )
        )
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cancelled.is_set() and calls == 1 + int(repair)
        await gateway.aclose()

    asyncio.run(run())


def test_debug_logging_is_private_and_overlapping_clients_restore_state(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        logger = logging.getLogger("anthropic._base_client")
        original = logger.disabled
        caplog.set_level(logging.DEBUG)
        provider = AnthropicProvider(
            api_key=CANARY,
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(500, json={"error": {"message": CANARY}})
            ),
        )
        second = AnthropicProvider(
            api_key="synthetic",
            transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=message())),
        )
        try:
            with pytest.raises(GatewayError):
                await provider.complete(
                    model="claude-haiku-5-5", system=(CANARY,), data=CANARY, schema=Value, timeout=1
                )
            await provider.aclose()
            assert logger.disabled
            logging.getLogger("shortcoat.synthetic").info("application-log-remains-enabled")
        finally:
            await second.aclose()
        assert logger.disabled == original
        assert CANARY not in caplog.text
        assert "application-log-remains-enabled" in caplog.text

    asyncio.run(run())


def test_response_limit_applies_before_sdk_json_parsing() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=b"x" * (RESPONSE_LIMIT + 1))

    with pytest.raises(GatewayError):
        run_sdk(handler)


def test_request_limit_rejects_without_transport_or_private_error() -> None:
    with pytest.raises(GatewayError, match="request_too_large"):
        run_sdk(lambda request: pytest.fail("oversized request sent"), data="x" * REQUEST_LIMIT)


def test_unknown_provider_and_closed_gateway_do_not_fallback() -> None:
    async def run() -> None:
        gateway = Gateway(providers={}, models=MODELS)
        with pytest.raises(GatewayError, match="configuration"):
            await gateway.generate(
                purpose="setup",
                system=("trusted",),
                data=CANARY,
                schema=Value,
                validate=Value.model_validate_json,
            )
        await gateway.aclose()
        with pytest.raises(GatewayError, match="closed"):
            await gateway.generate(
                purpose="setup",
                system=("trusted",),
                data=CANARY,
                schema=Value,
                validate=Value.model_validate_json,
            )

    asyncio.run(run())


def test_usage_preserves_unknown_values_and_private_representations() -> None:
    assert TokenUsage().plus(TokenUsage()) == TokenUsage()
    assert TokenUsage(10, None).plus(TokenUsage(None, 20)) == TokenUsage(10, 20)
    assert CANARY not in repr(Completion(CANARY))
    with pytest.raises(GatewayError):
        TokenUsage(input_tokens=-1)


def assert_private_frames_clean(error: BaseException) -> None:
    frame = error.__traceback__
    while frame:
        if "/matchwise_core/llm/" in frame.tb_frame.f_code.co_filename:
            assert CANARY not in repr(frame.tb_frame.f_locals)
        frame = frame.tb_next
    assert error.__context__ is error.__cause__ is None


@pytest.mark.parametrize("response", ["status", "schema", "malformed_content", "malformed_usage"])
def test_failed_request_traceback_frames_release_private_input_and_output(response: str) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if response == "status":
            return httpx2.Response(503, json={"error": {"message": CANARY}})
        if response == "malformed_content":
            return httpx2.Response(200, json=message(content=[{"type": "text", "text": 42}]))
        if response == "malformed_usage":
            return httpx2.Response(
                200, json=message(usage={"input_tokens": True, "output_tokens": 1})
            )
        return httpx2.Response(200, json=message(CANARY))

    with pytest.raises(GatewayError) as caught:
        run_sdk(handler)
    assert_private_frames_clean(caught.value)


def test_early_configuration_and_constructor_failures_release_private_frames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", CANARY)
    with pytest.raises(GatewayError) as caught:
        AnthropicProvider(api_key=CANARY)
    assert_private_frames_clean(caught.value)

    async def run() -> None:
        gateway = Gateway(providers={}, models=MODELS)
        with pytest.raises(GatewayError) as caught:
            await gateway.generate(
                purpose="setup",
                system=(CANARY,),
                data=CANARY,
                schema=Value,
                validate=Value.model_validate_json,
            )
        assert_private_frames_clean(caught.value)

    asyncio.run(run())


def test_cancellation_traceback_releases_provider_input_frames() -> None:
    async def run() -> None:
        entered = asyncio.Event()

        async def handler(request: httpx2.Request) -> httpx2.Response:
            entered.set()
            await asyncio.sleep(30)
            return httpx2.Response(200, json=message())

        provider = AnthropicProvider(api_key=CANARY, transport=httpx2.MockTransport(handler))
        gateway = Gateway(providers={"anthropic": provider}, models=MODELS)
        task = asyncio.create_task(
            gateway.generate(
                purpose="setup",
                system=(CANARY,),
                data=CANARY,
                schema=Value,
                validate=Value.model_validate_json,
            )
        )
        await entered.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError as error:
            assert_private_frames_clean(error)
        else:
            pytest.fail("cancelled generation succeeded")
        await gateway.aclose()

    asyncio.run(run())


def test_owned_client_cleanup_is_joined_and_sanitizes_failed_close() -> None:
    class ClosingTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, json=message())

        async def aclose(self) -> None:
            raise RuntimeError(CANARY)

    async def run() -> None:
        provider = AnthropicProvider(api_key=CANARY, transport=ClosingTransport())
        gateway = Gateway(providers={"anthropic": provider}, models=MODELS)
        with pytest.raises(GatewayError) as caught:
            await gateway.aclose()
        assert_private_frames_clean(caught.value)

    asyncio.run(run())


@pytest.mark.parametrize(
    "provider,model", [(None, "model"), ("", "model"), ("provider", 3), ("provider", " ")]
)
def test_model_selection_requires_nonempty_strings(provider: Any, model: Any) -> None:
    with pytest.raises(GatewayError, match="configuration"):
        ModelSpec(provider, model)


@pytest.mark.parametrize("setup,report", [(None, MODELS.report), (MODELS.setup, "report")])
def test_model_config_requires_model_specs(setup: Any, report: Any) -> None:
    with pytest.raises(GatewayError, match="configuration"):
        ModelConfig(setup, report)


@pytest.mark.parametrize(
    "field,value",
    [
        ("system", "private"),
        ("system", ("",)),
        ("system", (3,)),
        ("system", ()),
        ("data", None),
        ("schema", "private"),
        ("schema", str),
        ("validate", None),
        ("allow_repair", 1),
        ("allow_repair", None),
    ],
)
def test_gateway_runtime_request_types_fail_closed(field: str, value: Any) -> None:
    async def run() -> None:
        provider = MockProvider([Completion('{"value":"ok"}')])
        gateway = Gateway(providers={"anthropic": provider}, models=MODELS)
        arguments: dict[str, Any] = {
            "purpose": "setup",
            "system": ("trusted",),
            "data": CANARY,
            "schema": Value,
            "validate": Value.model_validate_json,
            field: value,
        }
        with pytest.raises(GatewayError, match="configuration"):
            await gateway.generate(**arguments)
        assert provider.calls == 0
        await gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize(
    "field,value",
    [
        ("timeout", True),
        ("timeout", float("nan")),
        ("timeout", "1"),
        ("max_tokens", True),
        ("max_tokens", 4097),
        ("max_tokens", 1.5),
        ("system", ["trusted"]),
        ("data", 3),
        ("schema", str),
    ],
)
def test_provider_runtime_request_types_fail_closed(field: str, value: Any) -> None:
    async def run() -> None:
        provider = AnthropicProvider(
            api_key="synthetic",
            transport=httpx2.MockTransport(
                lambda request: pytest.fail("malformed request reached SDK transport")
            ),
        )
        arguments: dict[str, Any] = {
            "model": "claude-haiku-5-5",
            "system": ("trusted",),
            "data": CANARY,
            "schema": Value,
            "timeout": 1,
            field: value,
        }
        try:
            with pytest.raises(GatewayError, match="configuration") as caught:
                await provider.complete(**arguments)
            assert_private_frames_clean(caught.value)
        finally:
            await provider.aclose()

    asyncio.run(run())


def test_unknown_provider_error_codes_and_metadata_never_become_private_errors() -> None:
    malformed: Any = CANARY
    error = GatewayError(malformed, attempts=malformed, elapsed_seconds=malformed, usage=malformed)
    assert error.code == "unavailable" and error.attempts == error.elapsed_seconds == 0
    assert error.usage == TokenUsage() and CANARY not in str(error) + repr(error)

    class BrokenProvider(MockProvider):
        async def complete(self, **kwargs: Any) -> Completion:
            raise GatewayError(malformed, attempts=malformed, elapsed_seconds=float("nan"))

    async def run() -> None:
        provider = BrokenProvider([])
        gateway = Gateway(providers={"anthropic": provider}, models=MODELS)
        with pytest.raises(GatewayError, match="unavailable") as caught:
            await gateway.generate(
                purpose="setup",
                system=("trusted",),
                data=CANARY,
                schema=Value,
                validate=Value.model_validate_json,
            )
        assert caught.value.attempts == 1
        assert_private_frames_clean(caught.value)
        await gateway.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("raw", ['{"value":"ok"}', "{invalid"])
def test_explicit_single_attempt_preserves_validation_usage_and_no_repair(raw: str) -> None:
    async def run() -> None:
        provider = MockProvider(
            [Completion(raw, TokenUsage(7, 9)), Completion('{"value":"unused"}')]
        )
        gateway = Gateway(providers={"anthropic": provider}, models=MODELS)
        try:
            arguments: dict[str, Any] = dict(
                purpose="setup",
                system=("trusted",),
                data=CANARY,
                schema=Value,
                validate=Value.model_validate_json,
                allow_repair=False,
            )
            if raw == "{invalid":
                with pytest.raises(GatewayError, match="invalid_output") as caught:
                    await gateway.generate(**arguments)
                assert caught.value.attempts == 1
                assert caught.value.usage == TokenUsage(7, 9)
            else:
                result = await gateway.generate(**arguments)
                assert result.content.value == "ok" and result.attempts == 1
                assert result.usage == TokenUsage(7, 9)
            assert provider.calls == 1
        finally:
            await gateway.aclose()

    asyncio.run(run())
