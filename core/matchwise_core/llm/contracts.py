"""Private, purpose-selected gateway contracts; content never enters representations."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, NoReturn, Protocol, get_args

from pydantic import BaseModel

Purpose = Literal["setup", "report"]

# Per-call ceilings, each covering the request and its single repair (owner decision
# 2026-11-12, #115). Setup keeps 10 s. Report calls run inside the absolute 120 s
# report deadline: ITEM 30 s, SYNTHESIS 60 s.
SETUP_CALL_SECONDS = 10.0
REPORT_ITEM_SECONDS = 30.0
REPORT_SYNTHESIS_SECONDS = 60.0
REPORT_CALL_MAX_SECONDS = 60.0
ErrorCode = Literal[
    "configuration",
    "request_too_large",
    "response_too_large",
    "timeout",
    "throttled",
    "unavailable",
    "refused",
    "truncated",
    "invalid_output",
    "closed",
]

_CODES = frozenset(get_args(ErrorCode))


def safe_code(code: ErrorCode) -> ErrorCode:
    return code if type(code) is str and code in _CODES else "unavailable"


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model: str

    def __post_init__(self) -> None:
        if any(
            type(value) is not str or not value.strip() for value in (self.provider, self.model)
        ):
            fail("configuration")


@dataclass(frozen=True)
class ModelConfig:
    setup: ModelSpec
    report: ModelSpec

    def __post_init__(self) -> None:
        if not isinstance(self.setup, ModelSpec) or not isinstance(self.report, ModelSpec):
            fail("configuration")

    def for_purpose(self, purpose: Purpose) -> ModelSpec:
        if purpose not in ("setup", "report"):
            fail("configuration")
        return self.setup if purpose == "setup" else self.report


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    cache_read_input_tokens: int | None = None

    def __post_init__(self) -> None:
        for value in (
            self.input_tokens,
            self.output_tokens,
            self.cache_creation_input_tokens,
            self.cache_read_input_tokens,
        ):
            if value is not None and (type(value) is not int or value < 0):
                fail("invalid_output")

    def plus(self, other: TokenUsage) -> TokenUsage:
        def add(left: int | None, right: int | None) -> int | None:
            return None if left is None and right is None else (left or 0) + (right or 0)

        return TokenUsage(
            add(self.input_tokens, other.input_tokens),
            add(self.output_tokens, other.output_tokens),
            add(self.cache_creation_input_tokens, other.cache_creation_input_tokens),
            add(self.cache_read_input_tokens, other.cache_read_input_tokens),
        )


@dataclass(frozen=True, repr=False)
class Completion:
    raw_json: str
    usage: TokenUsage = TokenUsage()

    def __repr__(self) -> str:
        return "Completion(<private>)"


@dataclass(frozen=True, repr=False)
class GatewayResult[T]:
    content: T
    usage: TokenUsage
    elapsed_seconds: float
    attempts: int

    def __repr__(self) -> str:
        return "GatewayResult(<private>)"


class GatewayError(RuntimeError):
    """Fixed code and numeric telemetry only, without upstream exception chains."""

    def __init__(
        self,
        code: ErrorCode,
        *,
        attempts: int = 0,
        elapsed_seconds: float = 0,
        usage: TokenUsage | None = None,
    ) -> None:
        code = safe_code(code)
        attempts = attempts if type(attempts) is int and attempts >= 0 else 0
        elapsed_seconds = (
            elapsed_seconds
            if (
                type(elapsed_seconds) is int
                or (type(elapsed_seconds) is float and math.isfinite(elapsed_seconds))
            )
            and elapsed_seconds >= 0
            else 0
        )
        usage = usage if type(usage) is TokenUsage else TokenUsage()
        self.code = code
        self.attempts = attempts
        self.elapsed_seconds = elapsed_seconds
        self.usage = usage
        super().__init__(f"llm: {code}")


def fail(
    code: ErrorCode,
    *,
    attempts: int = 0,
    elapsed_seconds: float = 0,
    usage: TokenUsage | None = None,
) -> NoReturn:
    try:
        raise GatewayError(code, attempts=attempts, elapsed_seconds=elapsed_seconds, usage=usage)
    except GatewayError as error:
        error.__cause__ = error.__context__ = None
        raise


class Provider(Protocol):
    async def complete(
        self,
        *,
        model: str,
        system: tuple[str, ...],
        data: str,
        schema: type[BaseModel],
        timeout: float,
        max_tokens: int = 4096,
    ) -> Completion: ...

    async def aclose(self) -> None: ...


type Validator[T] = Callable[[str], T]
