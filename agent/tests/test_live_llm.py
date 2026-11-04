"""Exercise the real pinned plugin and SDK using synthetic HTTP/SSE only."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterator
from typing import Any

import anthropic
import httpx2
import pytest
from livekit.agents import APIConnectionError, APIStatusError, APITimeoutError, llm
from livekit.agents.types import APIConnectOptions
from matchwise_agent.config import AgentSettings
from matchwise_agent.live_llm import build_live_llm
from matchwise_agent.privacy import sdk_log_guard
from matchwise_core.config import ConfigurationError

CANARY = "SYNTHETIC_PRIVATE_CONTENT_CANARY"
REPLY = "Which synthetic experience would you like to discuss?"


def assert_safe_chain(error: BaseException) -> None:
    pending = [error]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        assert CANARY not in str(current)
        assert CANARY not in repr(current)
        assert CANARY not in repr(getattr(current, "body", None))
        for chained in (current.__cause__, current.__context__):
            if chained is not None:
                pending.append(chained)


@pytest.fixture(autouse=True)
def private_sdk_logs() -> Iterator[None]:
    with sdk_log_guard():
        yield


def settings(**changes: str) -> AgentSettings:
    return AgentSettings.from_environment(
        {"MOCK_MODE": "true", "ANTHROPIC_API_KEY": "synthetic-api-key", **changes}
    )


def sdk(transport: httpx2.MockTransport) -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(
        api_key="synthetic-api-key",
        base_url="https://api.anthropic.com",
        max_retries=3,  # The adapter must override both vendor and framework retry defaults.
        http_client=httpx2.AsyncClient(transport=transport),
        open_telemetry=False,
    )


def sse(events: list[dict[str, Any]]) -> bytes:
    return "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
    ).encode()


def reply_events() -> list[dict[str, Any]]:
    return [
        {
            "type": "message_start",
            "message": {
                "id": "synthetic-message",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 2, "output_tokens": 0},
            },
        },
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": REPLY},
        },
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 8},
        },
        {"type": "message_stop"},
    ]


def context(turn: str) -> llm.ChatContext:
    value = llm.ChatContext()
    value.add_message(role="system", content="Synthetic practice interviewer. " + CANARY)
    if turn != "greeting":
        value.add_message(role="user", content="Synthetic student response. " + CANARY)
    if turn in {"interrupted", "control"}:
        value.add_message(role="assistant", content="Synthetic partial reply.", interrupted=True)
    if turn == "control":
        value.add_message(role="system", content="Synthetic per-turn control.")
    return value


@pytest.mark.parametrize("turn", ["greeting", "student", "interrupted", "control"])
def test_real_plugin_and_sdk_request_shape_and_streamed_reply(
    turn: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    async def scenario() -> None:
        requests: list[httpx2.Request] = []

        def handler(request: httpx2.Request) -> httpx2.Response:
            requests.append(request)
            assert request.url.path == "/v1/messages"
            return httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, content=sse(reply_events())
            )

        client = sdk(httpx2.MockTransport(handler))
        model = build_live_llm(settings(), client=client)
        chat = context(turn)
        original = [item.model_dump() for item in chat.items]
        try:
            model.prewarm()
            await asyncio.sleep(0)
            assert requests == []
            stream = model.chat(
                chat_ctx=chat, conn_options=APIConnectOptions(max_retry=7, timeout=20)
            )
            async with stream:
                chunks = [chunk async for chunk in stream]
            assert "".join(chunk.delta.content or "" for chunk in chunks if chunk.delta) == REPLY
            assert len(requests) == 1
            request = requests[0]
            body = json.loads(request.content)
            assert body["model"] == "claude-haiku-5-5"
            assert body["max_tokens"] == 300
            assert body["stream"] is True
            assert body["thinking"] == {"type": "disabled"}
            assert body["output_config"] == {"effort": "low"}
            assert not {"temperature", "top_p", "top_k", "metadata", "tools"} & body.keys()
            assert body["messages"][-1]["role"] == "user"
            assert {item["role"] for item in body["messages"]} <= {"user", "assistant"}
            assert body["system"][0]["text"].startswith("Synthetic practice interviewer.")
            assert body["system"][-1]["cache_control"] == {"type": "ephemeral"}
            assert request.headers["anthropic-version"] == "2023-06-01"
            assert request.extensions["timeout"]["read"] == 10
            if turn == "interrupted":
                assert body["messages"][-1]["content"][0]["text"] == "."
            if turn == "control":
                assert "Synthetic per-turn control" in json.dumps(body["messages"][-1])
            assert [item.model_dump() for item in chat.items] == original
        finally:
            await model.aclose()
            await model.aclose()
        assert client.is_closed()

    asyncio.run(scenario())
    assert CANARY not in caplog.text
    assert "synthetic-api-key" not in caplog.text


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500, 529])
def test_status_failures_are_safe_and_never_retried(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    async def scenario() -> None:
        calls = 0

        def handler(request: httpx2.Request) -> httpx2.Response:
            nonlocal calls
            calls += 1
            return httpx2.Response(
                status,
                headers={"request-id": CANARY},
                json={"type": "error", "error": {"type": "api_error", "message": CANARY}},
            )

        client = sdk(httpx2.MockTransport(handler))
        model = build_live_llm(settings(), client=client)
        try:
            async with model.chat(
                chat_ctx=context("student"),
                conn_options=APIConnectOptions(max_retry=2, retry_interval=0),
            ) as stream:
                with pytest.raises(APIStatusError) as failure:
                    _ = [chunk async for chunk in stream]
            assert failure.value.status_code == status
            assert failure.value.body is None
            assert failure.value.request_id is None
            assert CANARY not in repr(failure.value)
            assert CANARY not in str(failure.value.__cause__)
            assert calls == 1
        finally:
            await model.aclose()
        assert client.is_closed()

    asyncio.run(scenario())
    assert CANARY not in caplog.text


@pytest.mark.parametrize("timeout", [False, True])
def test_connection_and_timeout_failures_are_safe_and_close(timeout: bool) -> None:
    async def scenario() -> None:
        calls = 0

        def handler(request: httpx2.Request) -> httpx2.Response:
            nonlocal calls
            calls += 1
            error = httpx2.ReadTimeout if timeout else httpx2.ConnectError
            raise error(CANARY, request=request)

        client = sdk(httpx2.MockTransport(handler))
        model = build_live_llm(settings(), client=client)
        try:
            async with model.chat(chat_ctx=context("student")) as stream:
                expected = APITimeoutError if timeout else APIConnectionError
                with pytest.raises(expected) as failure:
                    _ = [chunk async for chunk in stream]
            assert CANARY not in str(failure.value)
            assert calls == 1
        finally:
            await model.aclose()
        assert client.is_closed()

    asyncio.run(scenario())


def test_stream_error_events_do_not_expose_provider_content() -> None:
    async def scenario() -> None:
        def handler(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=sse([{"type": "error", "error": {"type": "api_error", "message": CANARY}}]),
            )

        model = build_live_llm(settings(), client=sdk(httpx2.MockTransport(handler)))
        try:
            async with model.chat(chat_ctx=context("student")) as stream:
                with pytest.raises(APIConnectionError) as failure:
                    _ = [chunk async for chunk in stream]
            assert CANARY not in str(failure.value)
            assert "stream failed" in str(failure.value)
        finally:
            await model.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("choice", ["none", "auto"])
def test_sdk_control_turns_without_tools_remain_supported(choice: str) -> None:
    async def scenario() -> None:
        def handler(request: httpx2.Request) -> httpx2.Response:
            body = json.loads(request.content)
            assert "tools" not in body and "tool_choice" not in body
            return httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, content=sse(reply_events())
            )

        model = build_live_llm(settings(), client=sdk(httpx2.MockTransport(handler)))
        try:
            if choice == "none":
                stream = model.chat(chat_ctx=context("control"), tool_choice="none")
            else:
                stream = model.chat(chat_ctx=context("control"), tool_choice="auto")
            async with stream:
                chunks = [chunk async for chunk in stream]
            assert "".join(chunk.delta.content or "" for chunk in chunks if chunk.delta) == REPLY
        finally:
            await model.aclose()

    asyncio.run(scenario())


def test_cancelled_stream_closes_without_reading_or_speaking_more_content() -> None:
    async def scenario() -> None:
        waiting = asyncio.Event()

        class PendingAudioReply(httpx2.AsyncByteStream):
            closed = False

            async def __aiter__(self) -> AsyncIterator[bytes]:
                waiting.set()
                await asyncio.Event().wait()
                yield b""  # The stream never reaches a reply after cancellation.

            async def aclose(self) -> None:
                self.closed = True

        pending = PendingAudioReply()

        def handler(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, stream=pending
            )

        client = sdk(httpx2.MockTransport(handler))
        model = build_live_llm(settings(), client=client)
        stream = model.chat(chat_ctx=context("student"))
        try:
            await asyncio.wait_for(waiting.wait(), timeout=2)
            await stream.aclose()
            assert [chunk async for chunk in stream] == []
            assert pending.closed
        finally:
            await model.aclose()
        assert client.is_closed()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "change",
    [
        {"LLM_LIVE_PROVIDER": "unverified-provider"},
        {"LLM_LIVE_MODEL": "unverified-model"},
        {"ANTHROPIC_API_KEY": ""},
    ],
)
def test_mock_settings_cannot_bypass_live_model_or_key_validation(change: dict[str, str]) -> None:
    with pytest.raises(ConfigurationError) as failure:
        build_live_llm(settings(**change))
    assert "unverified-provider" not in str(failure.value)
    assert "unverified-model" not in str(failure.value)


def test_default_client_construction_and_prewarm_make_no_network_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def forbidden_send(*args: object, **kwargs: object) -> None:
        nonlocal calls
        calls += 1
        raise AssertionError("Constructing the provider must not make network calls")

    monkeypatch.setattr(httpx2.AsyncClient, "send", forbidden_send)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://synthetic-unapproved.invalid")

    async def scenario() -> None:
        model = build_live_llm(settings())
        try:
            assert model.model == "claude-haiku-5-5"
            assert model.provider == "api.anthropic.com"
            model.prewarm()
            await asyncio.sleep(0)
            assert calls == 0
        finally:
            await model.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("extra", [{"temperature": 0.6}, {"thinking": {"type": "adaptive"}}])
def test_unapproved_request_overrides_are_rejected_before_http(extra: dict[str, Any]) -> None:
    async def scenario() -> None:
        calls = 0

        def handler(request: httpx2.Request) -> httpx2.Response:
            nonlocal calls
            calls += 1
            raise AssertionError("No HTTP request is expected")

        model = build_live_llm(settings(), client=sdk(httpx2.MockTransport(handler)))
        try:
            with pytest.raises(ConfigurationError):
                model.chat(chat_ctx=context("student"), extra_kwargs=extra)
            assert calls == 0
        finally:
            await model.aclose()
        with pytest.raises(RuntimeError, match="closed"):
            model.chat(chat_ctx=context("student"))

    asyncio.run(scenario())


@pytest.mark.parametrize("status", [302, 400])
def test_error_response_close_failure_preserves_safe_status_error(status: int) -> None:
    async def scenario() -> None:
        class BrokenClose(httpx2.AsyncByteStream):
            closes = 0

            async def __aiter__(self) -> AsyncIterator[bytes]:
                yield b'{"type":"error"}'

            async def aclose(self) -> None:
                self.closes += 1
                raise RuntimeError(CANARY)

        body = BrokenClose()

        def handler(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(status, stream=body)

        model = build_live_llm(settings(), client=sdk(httpx2.MockTransport(handler)))
        try:
            async with model.chat(chat_ctx=context("student")) as stream:
                with pytest.raises(APIStatusError) as failure:
                    _ = [chunk async for chunk in stream]
            assert failure.value.status_code == status
            assert_safe_chain(failure.value)
            assert body.closes == 1
        finally:
            await model.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("malformed", [False, True])
def test_sse_completion_and_early_exit_sanitize_close_failures(malformed: bool) -> None:
    async def scenario() -> None:
        class BrokenClose(httpx2.AsyncByteStream):
            closes = 0

            async def __aiter__(self) -> AsyncIterator[bytes]:
                events = (
                    [
                        {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "input_json_delta", "partial_json": CANARY},
                        }
                    ]
                    if malformed
                    else reply_events()
                )
                yield sse(events)

            async def aclose(self) -> None:
                self.closes += 1
                raise RuntimeError(CANARY)

        body = BrokenClose()

        def handler(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=body)

        model = build_live_llm(settings(), client=sdk(httpx2.MockTransport(handler)))
        try:
            async with model.chat(chat_ctx=context("student")) as stream:
                with pytest.raises(APIConnectionError) as failure:
                    _ = [chunk async for chunk in stream]
            assert_safe_chain(failure.value)
            assert body.closes == 1
        finally:
            await model.aclose()

    asyncio.run(scenario())


def test_cancellation_remains_cancellation_when_stream_close_fails() -> None:
    async def scenario() -> None:
        waiting = asyncio.Event()

        class BrokenClose(httpx2.AsyncByteStream):
            closes = 0

            async def __aiter__(self) -> AsyncIterator[bytes]:
                waiting.set()
                await asyncio.Event().wait()
                yield b""

            async def aclose(self) -> None:
                self.closes += 1
                raise RuntimeError(CANARY)

        body = BrokenClose()

        def handler(request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=body)

        model = build_live_llm(settings(), client=sdk(httpx2.MockTransport(handler)))
        stream = model.chat(chat_ctx=context("student"))
        try:
            await asyncio.wait_for(waiting.wait(), timeout=2)
            await stream.aclose()
            assert [chunk async for chunk in stream] == []
            assert body.closes == 1
        finally:
            await model.aclose()

    asyncio.run(scenario())


def test_default_http_policy_rejects_redirect_without_a_second_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_init = httpx2.AsyncClient.__init__
    options: list[dict[str, Any]] = []
    requests: list[httpx2.Request] = []

    def capture_init(self: httpx2.AsyncClient, **kwargs: Any) -> None:
        options.append(kwargs.copy())
        original_init(self, **kwargs)

    async def fake_http(
        self: httpx2.AsyncHTTPTransport, request: httpx2.Request
    ) -> httpx2.Response:
        requests.append(request)
        if request.url.host == "api.anthropic.com":
            return httpx2.Response(
                307,
                headers={"Location": "https://synthetic-unapproved.invalid/redirect"},
                content=b"",
            )
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=sse(reply_events())
        )

    monkeypatch.setattr(httpx2.AsyncClient, "__init__", capture_init)
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", fake_http)
    monkeypatch.setenv("HTTPS_PROXY", "http://synthetic-unapproved.invalid:8234")

    async def scenario() -> None:
        model = build_live_llm(settings())
        try:
            async with model.chat(chat_ctx=context("student")) as stream:
                with pytest.raises(APIStatusError) as failure:
                    _ = [chunk async for chunk in stream]
            assert failure.value.status_code == 307
            assert_safe_chain(failure.value)
            assert len(requests) == 1
            assert requests[0].url.host == "api.anthropic.com"
            assert options[0]["trust_env"] is False
            assert options[0]["follow_redirects"] is False
        finally:
            await model.aclose()

    asyncio.run(scenario())


def test_sdk_client_close_failure_is_safe_and_not_repeated() -> None:
    async def scenario() -> None:
        class BrokenTransport(httpx2.MockTransport):
            closes = 0

            async def aclose(self) -> None:
                self.closes += 1
                raise RuntimeError(CANARY)

        transport = BrokenTransport(lambda request: httpx2.Response(200))
        model = build_live_llm(settings(), client=sdk(transport))
        with pytest.raises(RuntimeError) as failure:
            await model.aclose()
        assert_safe_chain(failure.value)
        await model.aclose()
        assert transport.closes == 1

    asyncio.run(scenario())


def test_ambient_custom_headers_are_rejected_before_sdk_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def forbidden_constructor(*args: object, **kwargs: object) -> None:
        nonlocal calls
        calls += 1
        raise AssertionError("Ambient headers must be rejected before SDK construction")

    monkeypatch.setenv(
        "ANTHROPIC_CUSTOM_HEADERS", f"Authorization: Bearer {CANARY}\nx-api-key: {CANARY}"
    )
    monkeypatch.setattr(anthropic, "AsyncAnthropic", forbidden_constructor)
    with pytest.raises(ConfigurationError) as failure:
        build_live_llm(settings())
    assert failure.value.setting == "ANTHROPIC_CUSTOM_HEADERS"
    assert failure.value.code == "unverified_contract"
    assert calls == 0
    assert_safe_chain(failure.value)


@pytest.mark.parametrize("headers", [None, ""])
def test_absent_or_blank_custom_headers_allow_no_network_construction(
    headers: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    async def forbidden_send(*args: object, **kwargs: object) -> None:
        nonlocal calls
        calls += 1
        raise AssertionError("Constructing the provider must not make network calls")

    if headers is None:
        monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS", raising=False)
    else:
        monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", headers)
    monkeypatch.setattr(httpx2.AsyncClient, "send", forbidden_send)

    async def scenario() -> None:
        model = build_live_llm(settings())
        await model.aclose()
        assert calls == 0

    asyncio.run(scenario())
