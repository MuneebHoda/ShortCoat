"""Synthetic HTTP transports exercise bounded handoff and lifecycle behavior."""

import asyncio
from pathlib import Path

import httpx2
import pytest
from matchwise_agent.web_client import AgentWebClient, BoundLifecycleClient, WebClientError
from matchwise_core.interview_contracts import ContextRequest, EndRequest
from matchwise_web.interview.ports import Principal
from pydantic import SecretStr
from start_fakes import make_service, start_request


def test_client_composes_real_service_with_single_use_handoff(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        result = await service.start(Principal("synthetic-owner"), start_request())
        requests: list[str] = []

        async def handler(request: httpx2.Request) -> httpx2.Response:
            assert request.headers["authorization"] == "Bearer synthetic-secret"
            requests.append(request.url.path)
            if request.url.path == "/internal/interview-context":
                context = await service.consume(ContextRequest.from_json(request.content))
                return httpx2.Response(200, content=context.model_dump_json(by_alias=True))
            if request.url.path.endswith("/end"):
                await service.end(result.interview_id, EndRequest.from_json(request.content))
            return httpx2.Response(200, json={"schemaVersion": 1, "accepted": True})

        client = AgentWebClient(
            "https://synthetic.invalid",
            SecretStr("synthetic-secret"),
            transport=httpx2.MockTransport(handler),
        )
        context = await client.consume(
            ContextRequest(
                schema_version=2,
                interview_id=result.interview_id,
                ticket=dispatch.tickets[result.interview_id],
                job_id="synthetic-job",
                instruction_version=service.instructions.instruction_version,
            )
        )
        bound = BoundLifecycleClient(client, context)
        await bound.progress("started", 0.0)
        await bound.end("user_ended")
        assert allowance.ends[result.interview_id] == "user_ended"
        assert requests.count("/internal/interview-context") == 1
        await bound.aclose()
        await service.aclose()

    asyncio.run(scenario())


def test_lost_context_response_is_never_retried_and_posts_trusted_failure(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        result = await service.start(Principal("synthetic-owner"), start_request())
        requests: list[str] = []

        async def handler(request: httpx2.Request) -> httpx2.Response:
            requests.append(request.url.path)
            if request.url.path == "/internal/interview-context":
                await service.consume(ContextRequest.from_json(request.content))
                raise httpx2.ReadError("SYNTHETIC_PRIVATE_TRANSPORT_ERROR")
            await service.end(result.interview_id, EndRequest.from_json(request.content))
            return httpx2.Response(200, json={"schemaVersion": 1, "accepted": True})

        client = AgentWebClient(
            "https://synthetic.invalid",
            SecretStr("synthetic-secret"),
            transport=httpx2.MockTransport(handler),
        )
        with pytest.raises(WebClientError, match="context_lost") as caught:
            await client.consume(
                ContextRequest(
                    schema_version=2,
                    interview_id=result.interview_id,
                    ticket=dispatch.tickets[result.interview_id],
                    job_id="synthetic-job",
                    instruction_version=service.instructions.instruction_version,
                )
            )
        assert caught.value.__context__ is None
        assert requests.count("/internal/interview-context") == 1
        assert len(requests) == 2
        assert allowance.ends[result.interview_id] == "error"
        assert dispatch.cleaned == [result.interview_id]
        await client.aclose()
        await service.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("status,attempts", [(500, 3), (401, 1), (302, 1)])
def test_lifecycle_retries_are_bounded_and_redirects_are_not_followed(
    status: int,
    attempts: int,
) -> None:
    async def scenario() -> None:
        from uuid import uuid4

        count = 0

        async def handler(request: httpx2.Request) -> httpx2.Response:
            nonlocal count
            count += 1
            return httpx2.Response(status, headers={"Location": "https://untrusted.invalid"})

        client = AgentWebClient(
            "https://synthetic.invalid",
            SecretStr("synthetic-secret"),
            transport=httpx2.MockTransport(handler),
        )
        with pytest.raises(WebClientError, match="request_failed"):
            await client.end(
                uuid4(),
                EndRequest(
                    schema_version=1,
                    job_id="synthetic-job",
                    reason="completed",
                ),
            )
        assert count == attempts
        await client.aclose()

    asyncio.run(scenario())


def test_context_cancellation_still_reports_a_trusted_lost_handoff(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, allowance, dispatch, _, _ = make_service(tmp_path)
        result = await service.start(Principal("synthetic-owner"), start_request())
        entered = asyncio.Event()

        async def handler(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/internal/interview-context":
                await service.consume(ContextRequest.from_json(request.content))
                entered.set()
                await asyncio.Future[None]()
            await service.end(result.interview_id, EndRequest.from_json(request.content))
            return httpx2.Response(200, json={"schemaVersion": 1, "accepted": True})

        client = AgentWebClient(
            "https://synthetic.invalid",
            SecretStr("synthetic-secret"),
            transport=httpx2.MockTransport(handler),
        )
        task = asyncio.create_task(
            client.consume(
                ContextRequest(
                    schema_version=2,
                    interview_id=result.interview_id,
                    ticket=dispatch.tickets[result.interview_id],
                    job_id="synthetic-job",
                    instruction_version=service.instructions.instruction_version,
                )
            )
        )
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert allowance.ends[result.interview_id] == "error"
        await client.aclose()
        await service.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("accepted", [1, "true", False, None])
def test_lifecycle_rejects_malformed_acknowledgements(accepted: object) -> None:
    async def scenario() -> None:
        from uuid import uuid4

        calls = 0

        async def handler(request: httpx2.Request) -> httpx2.Response:
            nonlocal calls
            calls += 1
            return httpx2.Response(200, json={"schemaVersion": 1, "accepted": accepted})

        client = AgentWebClient(
            "https://synthetic.invalid",
            SecretStr("synthetic-secret"),
            transport=httpx2.MockTransport(handler),
        )
        with pytest.raises(WebClientError, match="request_failed"):
            await client.end(
                uuid4(),
                EndRequest(
                    schema_version=1,
                    job_id="synthetic-job",
                    reason="completed",
                ),
            )
        assert calls == 3
        await client.aclose()

    asyncio.run(scenario())
