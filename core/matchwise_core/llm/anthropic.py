"""Pinned Anthropic adapter; ReportJudgments uses JSON text validated by its caller."""

import asyncio
import json
import logging
import math
import os
import threading
from collections.abc import AsyncIterator

import anthropic
import httpx2
from anthropic.types import OutputConfigParam, TextBlockParam, ThinkingConfigParam
from pydantic import BaseModel

from matchwise_core.report.models import ReportJudgments
from matchwise_core.schemas.cv import PlannerOutput

from .contracts import (
    REPORT_CALL_MAX_SECONDS,
    SETUP_CALL_SECONDS,
    Completion,
    ErrorCode,
    GatewayError,
    TokenUsage,
    fail,
)
from .cv_wire_schema import planner_wire_schema

REQUEST_LIMIT = 16 * 1024 * 1024
RESPONSE_LIMIT = 2 * 1024 * 1024
_MODELS = frozenset(("claude-haiku-5-5", "claude-sonnet-5-5"))


class _PrivateLogs:
    """Reference-counted namespace suppression across overlapping owned clients.

    SDK DEBUG logs contain entire request bodies. Suppress only provider namespaces;
    unrelated application logging continues unchanged. Imports register emitters first.
    """

    _lock = threading.Lock()
    _users = 0
    _saved: dict[logging.Logger, bool] = {}

    @classmethod
    def acquire(cls) -> None:
        with cls._lock:
            if cls._users == 0:
                names = {
                    "anthropic",
                    "anthropic._base_client",
                    "httpx2",
                    "httpcore",
                    "httpcore.connection",
                    "httpcore.http11",
                    "httpcore.http2",
                    "httpcore.proxy",
                    "httpcore.socks",
                }
                names.update(
                    name
                    for name in logging.Logger.manager.loggerDict
                    if name.startswith(("anthropic.", "httpx2.", "httpcore."))
                )
                cls._saved = {
                    logging.getLogger(name): logging.getLogger(name).disabled for name in names
                }
                for logger in cls._saved:
                    logger.disabled = True
            cls._users += 1

    @classmethod
    def release(cls) -> None:
        with cls._lock:
            cls._users -= 1
            if cls._users == 0:
                for logger, disabled in cls._saved.items():
                    logger.disabled = disabled
                cls._saved = {}


class _LimitedStream(httpx2.AsyncByteStream):
    def __init__(self, stream: httpx2.AsyncByteStream) -> None:
        self._stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        try:
            async for chunk in self._stream:
                size += len(chunk)
                if size > RESPONSE_LIMIT:
                    fail("response_too_large")
                yield chunk
        finally:
            await self._stream.aclose()

    async def aclose(self) -> None:
        await self._stream.aclose()


class _BoundedTransport(httpx2.AsyncBaseTransport):
    def __init__(self, transport: httpx2.AsyncBaseTransport) -> None:
        self._transport = transport

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if len(await request.aread()) > REQUEST_LIMIT:
            fail("request_too_large")
        response = await self._transport.handle_async_request(request)
        if not isinstance(response.stream, httpx2.AsyncByteStream):
            fail("unavailable")
        return httpx2.Response(
            response.status_code,
            headers=response.headers,
            stream=_LimitedStream(response.stream),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self._transport.aclose()


class AnthropicProvider:
    def __init__(
        self,
        *,
        api_key: str,
        transport: httpx2.AsyncBaseTransport | None = None,
        max_timeout: float = SETUP_CALL_SECONDS,
    ) -> None:
        if (
            type(api_key) is not str
            or not api_key.strip()
            or type(max_timeout) not in (int, float)
            or not 0 < max_timeout <= REPORT_CALL_MAX_SECONDS
            or not math.isfinite(max_timeout)
            or (transport is not None and not isinstance(transport, httpx2.AsyncBaseTransport))
            or os.environ.get("ANTHROPIC_CUSTOM_HEADERS")
        ):
            api_key = ""
            fail("configuration")
        self._closed = False
        # The setup provider keeps the 10-second ceiling; only a report provider
        # constructed with a longer ceiling (at most 60 s) accepts longer calls.
        self._max_timeout = float(max_timeout)
        _PrivateLogs.acquire()
        try:
            self._client = anthropic.AsyncAnthropic(
                api_key=api_key,
                base_url="https://api.anthropic.com",
                webhook_key="",
                max_retries=0,
                timeout=self._max_timeout,
                open_telemetry=False,
                default_headers={"anthropic-version": "2023-06-01"},
                http_client=httpx2.AsyncClient(
                    trust_env=False,
                    follow_redirects=False,
                    timeout=self._max_timeout,
                    transport=_BoundedTransport(
                        transport or httpx2.AsyncHTTPTransport(trust_env=False)
                    ),
                ),
            )
        except Exception:
            _PrivateLogs.release()
            fail("configuration")
        finally:
            api_key = ""

    def __repr__(self) -> str:
        return "AnthropicProvider(<private>)"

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
        system_blocks: list[TextBlockParam] = []
        thinking: ThinkingConfigParam = (
            {"type": "disabled"} if model == "claude-haiku-5-5" else {"type": "between_tools"}
        )
        code: ErrorCode = "unavailable"
        result = None
        output_schema = {}
        output_config: OutputConfigParam = {"effort": "low"}
        cancelled = False
        try:
            if self._closed:
                fail("closed")
            if (
                type(model) is not str
                or model not in _MODELS
                or type(timeout) not in (int, float)
                or not 0 < timeout <= self._max_timeout
                or not math.isfinite(timeout)
                or type(max_tokens) is not int
                or not 0 < max_tokens <= 4096
                or type(system) is not tuple
                or not system
                or any(type(text) is not str or not text.strip() for text in system)
                or type(data) is not str
                or not isinstance(schema, type)
                or not issubclass(schema, BaseModel)
            ):
                fail("configuration")
            system_blocks = [
                {"type": "text", "text": text, "cache_control": {"type": "ephemeral", "ttl": "1h"}}
                for text in system
            ]
            if schema is ReportJudgments:
                system_blocks.append(
                    {
                        "type": "text",
                        "text": "Return only one JSON object matching this response schema. "
                        "Do not include Markdown fences or commentary.\n"
                        + json.dumps(schema.model_json_schema(by_alias=True), ensure_ascii=False),
                        "cache_control": {"type": "ephemeral", "ttl": "1h"},
                    }
                )
            else:
                output_schema = (
                    planner_wire_schema()
                    if schema is PlannerOutput
                    else anthropic.transform_schema(schema)
                )
                output_config["format"] = {"type": "json_schema", "schema": output_schema}
            # Bound before SDK serialization as well as at the transport boundary.
            if (
                len(
                    json.dumps([system_blocks, data, output_schema], ensure_ascii=False).encode(
                        "utf-8"
                    )
                )
                > REQUEST_LIMIT
            ):
                fail("request_too_large")
            result = await self._client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system_blocks,
                messages=[{"role": "user", "content": data}],
                thinking=thinking,
                output_config=output_config,
                timeout=timeout,
            )
            usage = TokenUsage(
                result.usage.input_tokens,
                result.usage.output_tokens,
                result.usage.cache_creation_input_tokens,
                result.usage.cache_read_input_tokens,
            )
            if result.stop_reason == "refusal":
                fail("refused", usage=usage)
            if result.stop_reason == "max_tokens":
                fail("truncated", usage=usage)
            if (
                result.stop_reason != "end_turn"
                or type(result.content) is not list
                or len(result.content) != 1
                or result.content[0].type != "text"
                or type(result.content[0].text) is not str
            ):
                fail("invalid_output", usage=usage)
            return Completion(result.content[0].text, usage)
        except GatewayError as error:
            code = error.code
            usage = error.usage
        except (anthropic.APITimeoutError, httpx2.TimeoutException, TimeoutError):
            code = "timeout"
            usage = TokenUsage()
        except anthropic.RateLimitError:
            code = "throttled"
            usage = TokenUsage()
        except anthropic.APIStatusError as error:
            code = (
                "configuration" if error.status_code in (400, 401, 403, 404, 422) else "unavailable"
            )
            usage = TokenUsage()
        except asyncio.CancelledError:
            cancelled = True
            usage = TokenUsage()
        except Exception:
            usage = TokenUsage()
        finally:
            data = ""
            system = ()
            model = ""
            schema = BaseModel
            system_blocks.clear()
            result = None
            output_schema.clear()
            output_config = {}
        if cancelled:
            raise asyncio.CancelledError
        fail(code, usage=usage)

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        cleanup = asyncio.create_task(self._client.close())
        cancelled = False
        failed = False
        try:
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    cancelled = True
            try:
                cleanup.result()
            except Exception:
                failed = True
        finally:
            _PrivateLogs.release()
        del cleanup
        if cancelled:
            raise asyncio.CancelledError
        if failed:
            fail("unavailable")
