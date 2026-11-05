"""Bounded service-authenticated lifecycle client; context is never replayed."""

import asyncio
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx2
from matchwise_core.interview_contracts import (
    CONTEXT_MAX_BYTES,
    ContextEnvelope,
    ContextRequest,
    EndReason,
    EndRequest,
    EventRequest,
    ProgressRequest,
    UsageRequest,
    WireModel,
)
from pydantic import SecretStr, field_validator


class WebClientError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"interview_web: {code}")


class _Acknowledgement(WireModel):
    schema_version: Literal[1]
    accepted: Literal[True]

    @field_validator("accepted", mode="before")
    @classmethod
    def strict_boolean(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("invalid_acknowledgement")
        return value


class AgentWebClient:
    def __init__(
        self,
        base_url: str,
        service_secret: SecretStr,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or not service_secret.get_secret_value()
        ):
            raise WebClientError("invalid_configuration")
        self._client = httpx2.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {service_secret.get_secret_value()}"},
            timeout=10,
            trust_env=False,
            follow_redirects=False,
            transport=transport,
        )

    async def _post(self, path: str, body: WireModel, *, attempts: int) -> bytes:
        cancelled = False
        for _ in range(attempts):
            try:
                async with asyncio.timeout(10):
                    async with self._client.stream(
                        "POST",
                        path,
                        content=body.model_dump_json(by_alias=True),
                        headers={"Content-Type": "application/json"},
                    ) as response:
                        if response.status_code != 200:
                            if response.status_code < 500:
                                break
                            continue
                        result = bytearray()
                        async for chunk in response.aiter_bytes():
                            result.extend(chunk)
                            if len(result) > CONTEXT_MAX_BYTES:
                                raise WebClientError("invalid_response")
                        if path != "/internal/interview-context":
                            _Acknowledgement.from_json(bytes(result))
                        return bytes(result)
            except asyncio.CancelledError:
                cancelled = True
                break
            except Exception:
                pass
        if cancelled:
            raise asyncio.CancelledError("interview_web: request_cancelled")
        raise WebClientError("request_failed")

    async def consume(self, request: ContextRequest) -> ContextEnvelope:
        cancelled = False
        try:
            raw = await self._post("/internal/interview-context", request, attempts=1)
            result = ContextEnvelope.from_json(raw, max_bytes=CONTEXT_MAX_BYTES)
            if (
                result.interview_id != request.interview_id
                or result.job_id != request.job_id
                or result.instruction_version != request.instruction_version
            ):
                raise WebClientError("incompatible")
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            pass
        else:
            return result
        # A lost response is indistinguishable from a consumed context. Never retry it.
        try:
            await self.end(
                request.interview_id,
                EndRequest(
                    schema_version=1,
                    job_id=request.job_id,
                    reason="error",
                    error_code="context_lost",
                ),
            )
        except Exception:
            pass
        if cancelled:
            raise asyncio.CancelledError("interview_web: context_cancelled")
        raise WebClientError("context_lost")

    async def progress(self, interview_id: UUID, value: ProgressRequest) -> None:
        await self._post(f"/internal/interviews/{interview_id}/progress", value, attempts=3)

    async def end(self, interview_id: UUID, value: EndRequest) -> None:
        await self._post(f"/internal/interviews/{interview_id}/end", value, attempts=3)

    async def usage(self, interview_id: UUID, value: UsageRequest) -> None:
        await self._post(f"/internal/interviews/{interview_id}/usage", value, attempts=3)

    async def event(self, value: EventRequest) -> None:
        await self._post("/internal/events", value, attempts=3)

    async def aclose(self) -> None:
        try:
            await asyncio.wait_for(self._client.aclose(), 10)
        except Exception:
            pass


class BoundLifecycleClient:
    """Use only after successful consumption and validation of the context envelope."""

    def __init__(self, client: AgentWebClient, context: ContextEnvelope) -> None:
        self._client = client
        self._interview_id = context.interview_id
        self._job_id = context.job_id
        self._instruction_version = context.instruction_version

    async def progress(self, event: Literal["started", "progress"], elapsed_seconds: float) -> None:
        await self._client.progress(
            self._interview_id,
            ProgressRequest(
                schema_version=1,
                job_id=self._job_id,
                event=event,
                elapsed_sec=elapsed_seconds,
                avatar_mode="none",
                instruction_version=self._instruction_version,
            ),
        )

    async def end(self, reason: EndReason, error_code: str | None = None) -> None:
        invalid = False
        try:
            value = EndRequest.model_validate(
                {
                    "schema_version": 1,
                    "job_id": self._job_id,
                    "reason": reason,
                    "error_code": error_code,
                }
            )
        except ValueError:
            invalid = True
        if invalid:
            raise WebClientError("invalid_message")
        await self._client.end(self._interview_id, value)

    async def aclose(self) -> None:
        await self._client.aclose()
