"""Synthetic cross-layer diagnostics: no request values survive into server logs."""

import asyncio
import logging
import traceback

import pytest
from matchwise_web.http_security import (
    ACCESS_LOGGER,
    AccessLogRedaction,
    ContentFreeErrorMiddleware,
    ResponseDeliveryError,
)
from matchwise_web.main import create_app
from starlette.types import Message, Receive, Scope, Send
from uvicorn.logging import AccessFormatter

CANARY = "SYNTHETIC_PRIVATE_DOCUMENT_PROGRAM_TRANSCRIPT_REPORT"


def test_cancellation_propagates_without_private_transport_details() -> None:
    async def cancelled(scope: Scope, receive: Receive, send: Send) -> None:
        raise asyncio.CancelledError(CANARY)

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        pytest.fail("Cancellation must not create a response.")

    with pytest.raises(asyncio.CancelledError) as caught:
        asyncio.run(ContentFreeErrorMiddleware(cancelled)({"type": "http"}, receive, send))
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert CANARY not in "".join(traceback.format_exception(caught.value))


@pytest.mark.parametrize("slot", range(5))
def test_access_records_project_only_allowlisted_metadata(slot: int) -> None:
    args: list[object] = ["127.0.0.1", "POST", "/api/events", "1.1", 400]
    args[slot] = CANARY
    record = logging.LogRecord(ACCESS_LOGGER, logging.INFO, __file__, 1, CANARY, tuple(args), None)
    record.private = CANARY
    record.stack_info = CANARY
    record.exc_text = CANARY
    allowed = AccessLogRedaction().filter(record)
    if slot == 4:
        assert not allowed
    else:
        assert allowed
        assert CANARY not in repr(record.__dict__)
        assert set(record.args or ()) <= {"POST", "OTHER", 400, "[redacted]", "-"}
        formatted = AccessFormatter(
            fmt='%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False
        ).format(record)
        assert CANARY not in formatted
        assert "400" in formatted


@pytest.mark.parametrize("started", [False, True])
def test_full_asgi_failure_has_no_content_or_exception_chain(
    started: bool, caplog: pytest.LogCaptureFixture
) -> None:
    app = create_app(environ={"MOCK_MODE": "true"})

    @app.get("/api/synthetic-private-failure")
    async def failure() -> dict[str, str]:
        if not started:
            # Exception class names are not safe metadata either.
            raise type(CANARY, (RuntimeError,), {})(CANARY)
        return {"private": CANARY}

    messages: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        if started and message["type"] == "http.response.body":
            raise RuntimeError(CANARY)
        messages.append(message)

    async def run() -> None:
        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "https",
                "path": "/api/synthetic-private-failure",
                "query_string": b"",
                "headers": [],
            },
            receive,
            send,
        )

    if started:
        with pytest.raises(ResponseDeliveryError) as caught:
            asyncio.run(run())
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        assert CANARY not in "".join(traceback.format_exception(caught.value))
        assert len(messages) == 1  # No second response after a failed delivery.
    else:
        asyncio.run(run())
        assert messages[0]["status"] == 500
        assert CANARY not in repr(messages)
    assert CANARY not in caplog.text
