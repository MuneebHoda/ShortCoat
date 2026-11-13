"""Only synthetic HTTP errors and MockTransport; no live provider requests."""

import asyncio
import json
import logging
import zlib
from collections.abc import AsyncIterator
from typing import get_args

import anthropic
import httpx2
import pytest
from matchwise_core.llm.anthropic import RESPONSE_LIMIT

from scripts.diagnostics import structured_output_matrix as matrix
from scripts.diagnostics import synthesis_acceptance as acceptance
from scripts.diagnostics.anthropic_errors import (
    ERROR_BODY_LIMIT,
    RejectionCategory,
    classify_error_body,
    classify_error_bytes,
    classify_rejection,
)

CANARY = "SYNTHETIC-PRIVATE-ERROR-CANARY-83b2"


@pytest.fixture(autouse=True)
def forbid_live_http(monkeypatch: pytest.MonkeyPatch) -> None:
    async def blocked(*_args: object, **_kwargs: object) -> httpx2.Response:
        pytest.fail("live_http_forbidden")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", blocked)


@pytest.mark.parametrize(
    ("message", "category"),
    [
        ("Schema is too complex for compilation.", "schema_too_complex"),
        ("output_config.format.schema: maxLength is not supported", "unsupported_schema_feature"),
        ("Invalid schema", "invalid_schema"),
        ("Citations cannot be enabled", "citations_incompatible"),
        ("Prefilling is not supported", "prefill_incompatible"),
        ("output_format requires a beta header", "deprecated_output_format"),
        ("thinking.type: unexpected value for this model", "thinking_rejected"),
        ("output_config.effort is not compatible", "effort_rejected"),
        ("cache_control.ttl is not available", "cache_control_rejected"),
        ("Invalid anthropic-version", "api_version_rejected"),
        ("max_tokens must be greater than zero", "max_tokens_rejected"),
        ("output_config is not supported", "output_config_rejected"),
        ("The model is not available", "model_rejected"),
        ("output_config and thinking were supplied", "error_message_unrecognized"),
        ("Invalid bottle", "error_message_unrecognized"),
        (CANARY, "error_message_unrecognized"),
        (" ", "error_details_missing"),
    ],
)
def test_only_allowlisted_categories_escape(message: str, category: str) -> None:
    result = classify_rejection(message + (" " + CANARY if message.strip() else ""))
    assert result == category
    assert result in get_args(RejectionCategory)
    assert CANARY not in result


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        [],
        {"message": CANARY},
        {"error": None},
        {"error": []},
        {"error": {}},
        {"error": {"message": None}},
        {"error": {"message": 42}},
        {"error": {"message": " \n "}},
    ],
)
def test_absent_nonstring_or_empty_details_are_distinct_from_unknown(body: object) -> None:
    assert classify_error_body(body) == "error_details_missing"
    assert classify_error_body({"error": {"message": CANARY}}) == "error_message_unrecognized"


def test_pinned_sdk_keeps_the_full_error_envelope() -> None:
    envelope = {"type": "error", "error": {"type": "invalid_request_error", "message": CANARY}}

    async def run() -> None:
        client = matrix.create_client(
            "synthetic-key", httpx2.MockTransport(lambda _: httpx2.Response(400, json=envelope))
        )
        try:
            with pytest.raises(anthropic.BadRequestError) as caught:
                await client.messages.create(**matrix.build_request("c"))
            assert caught.value.body == envelope
            assert classify_error_body(caught.value.body) == "error_message_unrecognized"
        finally:
            await client.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("body", "category"),
    [
        (b"", "error_details_missing"),
        (b"  ", "error_details_missing"),
        (b"{}", "error_details_missing"),
        (b'{"error":{"message":42}}', "error_details_missing"),
        (b"<html>Invalid schema</html>", "error_body_unreadable"),
        (b'{"error":{"message":"Invalid schema"}', "error_body_unreadable"),
        (b"\xff", "error_body_unreadable"),
        (b"[" * 2000, "error_body_unreadable"),
        (b"x" * (ERROR_BODY_LIMIT + 1), "error_body_too_large"),
    ],
)
def test_unreadable_or_over_limit_bodies_are_never_guessed(body: bytes, category: str) -> None:
    assert classify_error_bytes(bytearray(body)) == category


@pytest.mark.parametrize("window", [31, zlib.MAX_WBITS, -zlib.MAX_WBITS])
def test_compressed_error_observation_has_a_decoded_size_limit(window: int) -> None:
    encoding = "gzip" if window == 31 else "deflate"

    def compress(body: bytes) -> bytearray:
        compressor = zlib.compressobj(wbits=window)
        return bytearray(compressor.compress(body) + compressor.flush())

    body = b'{"error":{"message":"Invalid schema"}}'
    assert classify_error_bytes(compress(body), encoding) == "invalid_schema"
    assert (
        classify_error_bytes(compress(body + b" " * ERROR_BODY_LIMIT), encoding)
        == "error_body_too_large"
    )
    assert classify_error_bytes(compress(body)[:-2], encoding) == "error_body_unreadable"
    assert classify_error_bytes(bytearray(CANARY.encode()), encoding) == "error_body_unreadable"


def test_unknown_encoding_never_echoes_header_or_guesses_a_message() -> None:
    body = bytearray(b'{"error":{"message":"Invalid schema"}}')
    assert classify_error_bytes(body, CANARY) == "error_encoding_unsupported"


@pytest.mark.parametrize(
    ("body", "category"),
    [
        (
            {"error": {"message": "Schema is too complex for compilation. " + CANARY}},
            "schema_too_complex",
        ),
        (
            {"error": {"message": "output_config.effort is not compatible " + CANARY}},
            "effort_rejected",
        ),
        ({"error": {"type": CANARY, "message": CANARY}}, "error_message_unrecognized"),
        ({"error": {"type": "invalid_request_error"}}, "error_details_missing"),
    ],
)
def test_mock_400_is_classified_before_application_sanitization(
    body: object,
    category: str,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    calls = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(400, json=body, headers={"request-id": CANARY, "x-private": CANARY})

    result = asyncio.run(
        acceptance.run_acceptance("synthetic-key", transport=httpx2.MockTransport(handle))
    )
    assert result["http_status"] == 400
    assert result["request_count"] == len(calls) == 1
    assert result["category"] == category
    assert result["validation_pass"] is False
    assert set(result) == {
        "http_status",
        "category",
        "duration_s",
        "request_count",
        "validation_pass",
    }
    captured = capsys.readouterr()
    assert CANARY not in json.dumps(result) + captured.out + captured.err + caplog.text
    assert "synthetic-key" not in json.dumps(result) + captured.out + captured.err + caplog.text


@pytest.mark.parametrize(
    ("kind", "category"),
    [
        ("split", "schema_too_complex"),
        ("oversize", "error_body_too_large"),
        ("broken", "error_body_incomplete"),
        ("malformed", "error_body_unreadable"),
        ("gzip", "schema_too_complex"),
    ],
)
def test_streamed_errors_remain_bounded_and_close(kind: str, category: str) -> None:
    closed = []

    class ErrorStream(httpx2.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            body = json.dumps({"error": {"message": "Schema is too complex " + CANARY}}).encode()
            if kind == "oversize":
                body = body + b" " * ERROR_BODY_LIMIT
            if kind == "malformed":
                body = body[:-1]
            if kind == "gzip":
                compressor = zlib.compressobj(wbits=31)
                body = compressor.compress(body) + compressor.flush()
            yield body[:21]
            if kind == "broken":
                raise httpx2.ReadError(CANARY)
            yield body[21:]

        async def aclose(self) -> None:
            closed.append(True)

    headers = {"content-encoding": "gzip"} if kind == "gzip" else {}
    transport = httpx2.MockTransport(
        lambda _: httpx2.Response(400, stream=ErrorStream(), headers=headers)
    )
    result = asyncio.run(acceptance.run_acceptance("synthetic-key", transport=transport))
    assert result["http_status"] == 400
    assert result["category"] == category
    assert result["request_count"] == 1
    assert not result["validation_pass"]
    assert CANARY not in json.dumps(result)
    assert closed


def test_observation_preserves_bytes_headers_and_clears_buffer_on_close() -> None:
    body = json.dumps({"error": {"message": CANARY}}).encode()

    async def run() -> None:
        observed = acceptance.OneRequestTransport(
            httpx2.MockTransport(
                lambda _: httpx2.Response(400, content=body, headers={"x": CANARY})
            )
        )
        response = await observed.handle_async_request(
            httpx2.Request("POST", "https://example.test")
        )
        try:
            assert await response.aread() == body
            assert response.headers["x"] == CANARY
            assert isinstance(response.stream, acceptance._ErrorStream)
            assert not response.stream.buffer
            assert observed.rejection == "error_message_unrecognized"
        finally:
            await response.aclose()
            await observed.aclose()

    asyncio.run(run())


def test_observer_preserves_existing_provider_response_limit() -> None:
    yielded = []
    closed = []

    class LargeStream(httpx2.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            for _ in range(4):
                yielded.append(True)
                yield b"x" * RESPONSE_LIMIT

        async def aclose(self) -> None:
            closed.append(True)

    result = asyncio.run(
        acceptance.run_acceptance(
            "synthetic-key",
            transport=httpx2.MockTransport(lambda _: httpx2.Response(400, stream=LargeStream())),
        )
    )
    assert result["category"] == "error_body_too_large"
    assert result["http_status"] == 400 and result["request_count"] == 1
    assert len(yielded) == 2  # the original provider cap stops consumption before chunk three
    assert closed


def test_early_stream_close_discards_partial_details() -> None:
    class PartialStream(httpx2.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b'{"error":{"message":"' + CANARY.encode()

    async def run() -> None:
        observed = acceptance.OneRequestTransport(
            httpx2.MockTransport(lambda _: httpx2.Response(400))
        )
        stream = acceptance._ErrorStream(PartialStream(), observed, "identity")
        iterator = stream.__aiter__()
        try:
            await anext(iterator)
            assert stream.buffer
            await stream.aclose()
            assert not stream.buffer
            assert observed.rejection == "error_body_incomplete"
        finally:
            await iterator.aclose()
            await observed.aclose()

    asyncio.run(run())
