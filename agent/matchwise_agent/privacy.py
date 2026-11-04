"""Keep SDK diagnostics and tracing from exporting development session content."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib import import_module
from typing import cast

_SDK_NAMES = (
    "livekit",
    "anthropic",
    "httpx",
    "httpcore",
    "httpx2",
    "httpcore2",
    "aiohttp",
    "onnxruntime",
    "opentelemetry",
)


def configure_sdk_privacy() -> None:
    """Apply in each worker process before any session/provider construction."""
    from livekit.agents import telemetry
    from opentelemetry.trace import NoOpTracerProvider

    # The native ONNX module has no stubs; narrow its verified public switch.
    disable_telemetry = cast(
        Callable[[], None], import_module("onnxruntime").disable_telemetry_events
    )
    disable_telemetry()
    telemetry.set_tracer_provider(NoOpTracerProvider())


@contextmanager
def sdk_log_guard() -> Iterator[None]:
    """Discard raw SDK records; application failures still propagate as safe codes."""
    names = set(_SDK_NAMES)
    names.update(
        name
        for name in tuple(logging.Logger.manager.loggerDict)
        if any(name.startswith(f"{prefix}.") for prefix in _SDK_NAMES)
    )
    previous: list[tuple[logging.Logger, list[logging.Handler], bool, int]] = []
    try:
        for name in sorted(names):
            logger = logging.getLogger(name)
            previous.append((logger, logger.handlers[:], logger.propagate, logger.level))
            logger.handlers = [logging.NullHandler()] if name in _SDK_NAMES else []
            logger.propagate = name not in _SDK_NAMES
            logger.setLevel(logging.CRITICAL + 1)
        yield
    finally:
        for logger, handlers, propagate, level in reversed(previous):
            logger.handlers = handlers
            logger.propagate = propagate
            logger.setLevel(level)
