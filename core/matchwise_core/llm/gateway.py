"""One absolute deadline and one structured-output repair; no implicit fallback."""

import asyncio
import json
import math
import time
from collections.abc import Mapping
from types import MappingProxyType

from pydantic import BaseModel

from .contracts import (
    REPORT_CALL_MAX_SECONDS,
    Completion,
    ErrorCode,
    GatewayError,
    GatewayResult,
    ModelConfig,
    Provider,
    Purpose,
    TokenUsage,
    Validator,
    fail,
    safe_code,
)


class Gateway:
    def __init__(
        self,
        *,
        providers: Mapping[str, Provider],
        models: ModelConfig,
        deadline_seconds: float = 10,
    ) -> None:
        if (
            type(deadline_seconds) not in (int, float)
            or not 0 < deadline_seconds <= 10
            or not math.isfinite(deadline_seconds)
            or not isinstance(models, ModelConfig)
            or not isinstance(providers, Mapping)
            or any(type(name) is not str or not name.strip() for name in providers)
        ):
            fail("configuration")
        self._providers = MappingProxyType(dict(providers))
        self.models = models
        self.deadline_seconds = deadline_seconds
        self._closed = False

    async def generate[T](
        self,
        *,
        purpose: Purpose,
        system: tuple[str, ...],
        data: str,
        schema: type[BaseModel],
        validate: Validator[T],
        deadline_seconds: float | None = None,
        allow_repair: bool = True,
    ) -> GatewayResult[T]:
        # Only report calls may exceed the gateway default (at most 60 s); setup
        # requests always keep the instance's own deadline (10 s or less).
        seconds = self.deadline_seconds if deadline_seconds is None else deadline_seconds
        if (
            type(seconds) not in (int, float)
            or not math.isfinite(seconds)
            or not 0 < seconds <= REPORT_CALL_MAX_SECONDS
            or (deadline_seconds is not None and purpose != "report")
        ):
            data = ""
            system = ()
            del validate
            fail("configuration")
        if (
            self._closed
            or type(system) is not tuple
            or not system
            or any(type(text) is not str or not text.strip() for text in system)
            or type(data) is not str
            or not isinstance(schema, type)
            or not issubclass(schema, BaseModel)
            or not callable(validate)
            or type(allow_repair) is not bool
            or purpose not in ("setup", "report")
            or self.models.for_purpose(purpose).provider not in self._providers
        ):
            code: ErrorCode = "closed" if self._closed else "configuration"
            data = ""
            system = ()
            purpose = "setup"
            schema = BaseModel
            del validate
            fail(code)
        spec = self.models.for_purpose(purpose)
        provider = self._providers[spec.provider]
        started = time.monotonic()
        deadline = started + seconds
        attempts = 0
        usage = TokenUsage()
        candidate = data
        error_code: ErrorCode | None = None
        completion: Completion | None = None
        validated: GatewayResult[T] | None = None
        cancelled = False
        try:
            async with asyncio.timeout_at(asyncio.get_running_loop().time() + seconds):
                for attempt in range(2 if allow_repair else 1):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        fail("timeout")
                    attempts += 1
                    completion = await provider.complete(
                        model=spec.model,
                        system=system,
                        data=candidate,
                        schema=schema,
                        timeout=remaining,
                    )
                    usage = usage.plus(completion.usage)
                    valid = True
                    try:
                        validated = GatewayResult(validate(completion.raw_json), usage, 0, attempts)
                    except Exception:
                        valid = False
                    if time.monotonic() >= deadline:
                        fail("timeout")
                    if valid and validated is not None:
                        return GatewayResult(
                            validated.content, usage, time.monotonic() - started, attempts
                        )
                    if attempt == 0 and allow_repair:
                        candidate = json.dumps(
                            {
                                "operation": "repair_structured_output",
                                "validationErrors": ["invalid_output"],
                                "inputData": data,
                                "candidateOutput": completion.raw_json,
                            },
                            ensure_ascii=False,
                        )
                error_code = "invalid_output"
        except TimeoutError:
            error_code = "timeout"
        except GatewayError as error:
            error_code = safe_code(error.code)
            if type(error.usage) is TokenUsage:
                usage = usage.plus(error.usage)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            error_code = "unavailable"
        finally:
            # Failed/cancelled request tracebacks must not keep applicant-bearing frame locals.
            data = candidate = ""
            system = ()
            completion = validated = None
            del validate
        if cancelled:
            raise asyncio.CancelledError
        # Raise outside provider/validator exception handlers: no applicant-bearing cause chain.
        fail(
            error_code or "unavailable",
            attempts=attempts,
            elapsed_seconds=time.monotonic() - started,
            usage=usage,
        )

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        # Shared providers are closed once; all close tasks finish even if the owner is cancelled.
        providers = list({id(provider): provider for provider in self._providers.values()}.values())
        cleanup = asyncio.gather(
            *(provider.aclose() for provider in providers), return_exceptions=True
        )
        cancelled = False
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                cancelled = True
        failures = cleanup.result()
        failed = any(isinstance(result, BaseException) for result in failures)
        failures.clear()
        del cleanup
        if cancelled:
            raise asyncio.CancelledError
        if failed:
            fail("unavailable")
