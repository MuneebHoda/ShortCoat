"""Pinned Haiku adapter for the simple development interview, without hidden calls."""

import asyncio
import math
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from types import TracebackType
from typing import Any, NoReturn

import anthropic
import httpx2
from livekit.agents import llm
from livekit.agents.llm import ToolChoice
from livekit.agents.llm.tool_context import Tool
from livekit.agents.types import NOT_GIVEN, APIConnectOptions, NotGivenOr
from livekit.agents.utils import is_given
from livekit.plugins import anthropic as livekit_anthropic
from matchwise_core.config import ConfigurationError

from .config import AgentSettings

_MODEL = "claude-haiku-5-5"
_TIMEOUT = 10.0
_CONNECT_OPTIONS = APIConnectOptions(max_retry=0, timeout=_TIMEOUT)
_FAILURE = "Live conversation provider request failed."
_CANCELLED = "Live conversation provider request cancelled."


def _safe_request() -> httpx2.Request:
    return httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def _was_cancelled(error: BaseException | None = None) -> bool:
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        return True
    pending = [error] if error is not None else []
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, asyncio.CancelledError):
            return True
        for chained in (current.__cause__, current.__context__):
            if chained is not None:
                pending.append(chained)
    return False


def _raise_clean(error: BaseException) -> NoReturn:
    try:
        raise error from None
    except BaseException:
        # __aexit__ can run inside another handler; do not retain its private context either.
        error.__cause__ = error.__context__ = None
        raise


async def _close_resource(close: Callable[[], Awaitable[None]]) -> bool:
    failed = cancelled = False
    try:
        await close()
    except asyncio.CancelledError:
        cancelled = True
    except Exception as error:
        failed = True
        cancelled = _was_cancelled(error)
    if cancelled:
        _raise_clean(asyncio.CancelledError(_CANCELLED))
    return failed


class _SafeStream(anthropic.AsyncStream[anthropic.types.RawMessageStreamEvent]):
    async def __aiter__(self) -> AsyncIterator[anthropic.types.RawMessageStreamEvent]:
        failed = cancelled = False
        try:
            async for event in super().__aiter__():
                yield event
        except asyncio.CancelledError:
            cancelled = True
        except Exception as error:
            failed = True
            cancelled = _was_cancelled(error)
        # Drop provider bodies/causes before the plugin emits an error or framework logs it.
        if cancelled:
            _raise_clean(asyncio.CancelledError(_CANCELLED))
        if failed:
            _raise_clean(RuntimeError("Live conversation provider stream failed."))

    async def close(self) -> None:
        if await _close_resource(super().close):
            _raise_clean(RuntimeError("Live conversation provider cleanup failed."))

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        cancelled = _was_cancelled(exc)
        failed = False
        try:
            failed = await _close_resource(self.close)
        except asyncio.CancelledError:
            cancelled = True
        if cancelled:
            _raise_clean(asyncio.CancelledError(_CANCELLED))
        if failed:
            _raise_clean(RuntimeError("Live conversation provider cleanup failed."))


class _ProviderErrors(anthropic.Middleware):
    async def handle_async(
        self, request: anthropic.APIRequest, call_next: anthropic.AsyncCallNext
    ) -> anthropic.AsyncAPIResponse[Any]:
        if request.stream:
            request = anthropic.APIRequest(
                options=request.options,
                cast_to=request.cast_to,
                stream=True,
                stream_cls=_SafeStream,
                retries_taken=request.retries_taken,
            )
        response: anthropic.AsyncAPIResponse[Any] | None = None
        failure: anthropic.APIError | None = None
        cancelled = False
        try:
            response = await call_next(request)
        except asyncio.CancelledError:
            cancelled = True
        except anthropic.APITimeoutError:
            failure = anthropic.APITimeoutError(_safe_request())
        except Exception as error:
            cancelled = _was_cancelled(error)
            failure = anthropic.APIConnectionError(message=_FAILURE, request=_safe_request())
        if cancelled:
            _raise_clean(asyncio.CancelledError(_CANCELLED))
        if failure is not None:
            _raise_clean(failure)
        assert response is not None
        if not 200 <= response.status_code < 300:
            status = response.status_code
            # Preserve the numeric HTTP failure even when response cleanup also fails.
            await _close_resource(response.http_response.aclose)
            _raise_clean(
                anthropic.APIStatusError(
                    _FAILURE,
                    response=httpx2.Response(status, request=_safe_request()),
                    body=None,
                )
            )
        return response


class LiveInterviewLLM(livekit_anthropic.LLM):
    """Own the SDK client; every request has the verified 5.5 conversation shape."""

    def __init__(self, *, client: anthropic.AsyncAnthropic, api_key: str) -> None:
        # with_options shares the HTTP transport; closing this client also closes an injected one.
        owned_client = client.with_options(
            max_retries=0,
            timeout=_TIMEOUT,
            open_telemetry=False,
            default_headers={"anthropic-version": "2023-06-01"},
            middleware=[*client.middleware, _ProviderErrors()],
        )
        super().__init__(
            model=_MODEL,
            api_key=api_key,
            client=owned_client,
            max_tokens=300,
            caching="ephemeral",
        )
        self._owned_client = owned_client
        self._closed = False

    async def _prewarm_impl(self) -> None:
        # AgentSession prewarms automatically; construction must not make ancillary model queries.
        return None

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[Tool] | None = None,
        conn_options: APIConnectOptions = _CONNECT_OPTIONS,
        parallel_tool_calls: NotGivenOr[bool] = NOT_GIVEN,
        tool_choice: NotGivenOr[ToolChoice] = NOT_GIVEN,
        extra_kwargs: NotGivenOr[dict[str, Any]] = NOT_GIVEN,
    ) -> livekit_anthropic.LLMStream:
        if self._closed:
            raise RuntimeError("Live conversation provider is closed.")
        if (
            tools
            or is_given(parallel_tool_calls)
            or (is_given(tool_choice) and tool_choice not in ("none", "auto"))
            or (is_given(extra_kwargs) and extra_kwargs)
            or not math.isfinite(conn_options.timeout)
            or conn_options.timeout <= 0
        ):
            raise ConfigurationError("LLM_LIVE_MODEL", "unverified_request_options")
        context = chat_ctx.copy()
        messages, _ = context.to_provider_format(format="anthropic")
        if messages and messages[-1]["role"] == "assistant":
            context.add_message(role="user", content=".")
        return super().chat(
            chat_ctx=context,
            conn_options=replace(
                conn_options, max_retry=0, timeout=min(conn_options.timeout, _TIMEOUT)
            ),
            extra_kwargs={"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}},
        )

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        failed = cancelled = False
        try:
            failed = await _close_resource(super().aclose)
        except asyncio.CancelledError:
            cancelled = True
        finally:
            try:
                failed = await _close_resource(self._owned_client.close) or failed
            except asyncio.CancelledError:
                cancelled = True
        if cancelled:
            _raise_clean(asyncio.CancelledError(_CANCELLED))
        if failed:
            _raise_clean(RuntimeError("Live conversation provider cleanup failed."))


def build_live_llm(
    settings: AgentSettings, *, client: anthropic.AsyncAnthropic | None = None
) -> LiveInterviewLLM:
    """Build without inference, environment credential fallback or model substitution."""
    # The pinned SDK merges this ambient input even when credentials and URL are explicit.
    if os.environ.get("ANTHROPIC_CUSTOM_HEADERS"):
        raise ConfigurationError("ANTHROPIC_CUSTOM_HEADERS", "unverified_contract")
    settings.check_llm("live", _MODEL)
    settings.require("anthropic_api_key")
    assert settings.anthropic_api_key is not None
    api_key = settings.anthropic_api_key.get_secret_value()
    sdk = client or anthropic.AsyncAnthropic(
        api_key=api_key,
        base_url="https://api.anthropic.com",
        webhook_key="",
        max_retries=0,
        timeout=_TIMEOUT,
        open_telemetry=False,
        default_headers={"anthropic-version": "2023-06-01"},
        http_client=httpx2.AsyncClient(trust_env=False, follow_redirects=False, timeout=_TIMEOUT),
    )
    return LiveInterviewLLM(client=sdk, api_key=api_key)
