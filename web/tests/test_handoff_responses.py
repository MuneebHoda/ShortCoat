"""Private response bytes and cleanup survive network errors and cancellation."""

import asyncio

import pytest
from fastapi import Request
from matchwise_core.interview_contracts import ContextRequest
from matchwise_web.interview.ports import InterviewError
from matchwise_web.interview.routes import _EphemeralResponse, _read
from starlette.types import Message

CANARY = "SYNTHETIC_PRIVATE_RESPONSE_CANARY"


def test_network_error_is_sanitized_after_private_body_disposal() -> None:
    async def scenario() -> None:
        cleaned = 0

        async def cleanup() -> None:
            nonlocal cleaned
            cleaned += 1

        async def receive() -> Message:
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.body":
                raise RuntimeError(CANARY)

        response = _EphemeralResponse(200, {"private": CANARY}, cleanup)
        with pytest.raises(InterviewError) as caught:
            await response({"type": "http"}, receive, send)
        assert cleaned == 1 and response.body == b"" and response._on_failure is None
        assert CANARY not in str(caught.value)
        assert caught.value.__cause__ is None and caught.value.__context__ is None

    asyncio.run(scenario())


def test_repeated_cancellation_joins_one_response_cleanup_then_propagates() -> None:
    async def scenario() -> None:
        entered, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def cleanup() -> None:
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()

        async def receive() -> Message:
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.body":
                raise RuntimeError(CANARY)

        response = _EphemeralResponse(200, {"private": CANARY}, cleanup)
        task = asyncio.create_task(response({"type": "http"}, receive, send))
        await entered.wait()
        for _ in range(3):
            task.cancel()
            await asyncio.sleep(0)
        assert not task.done() and response.body == b""
        release.set()
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert calls == 1 and response._on_failure is None
        assert CANARY not in str(caught.value)
        assert caught.value.__cause__ is None and caught.value.__context__ is None

    asyncio.run(scenario())


def test_success_disposes_bytes_without_running_failure_cleanup() -> None:
    async def scenario() -> None:
        delivered: list[bytes] = []

        async def cleanup() -> None:
            raise AssertionError("Successful delivery cannot trigger cleanup")

        async def receive() -> Message:
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.body":
                delivered.append(message["body"])

        response = _EphemeralResponse(200, {"private": CANARY}, cleanup)
        await response({"type": "http"}, receive, send)
        assert CANARY.encode() in delivered[0]
        assert response.body == b"" and response._on_failure is None

    asyncio.run(scenario())


@pytest.mark.parametrize("raw", [CANARY.encode(), b"x" * 16385])
def test_invalid_or_oversized_request_drops_owned_body_buffer(raw: bytes) -> None:
    async def scenario() -> None:
        async def receive() -> Message:
            return {"type": "http.request", "body": raw, "more_body": False}

        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/internal/interview-context",
                "headers": [(b"content-type", b"application/json")],
            },
            receive,
        )
        with pytest.raises((InterviewError, ValueError)) as caught:
            await _read(request, ContextRequest)
        traceback = caught.value.__traceback__
        while traceback is not None:
            frame = traceback.tb_frame
            if frame.f_code.co_filename.endswith("interview/routes.py"):
                assert frame.f_locals.get("body") == bytearray()
                assert frame.f_locals.get("chunk") == b""
            traceback = traceback.tb_next

    asyncio.run(scenario())
