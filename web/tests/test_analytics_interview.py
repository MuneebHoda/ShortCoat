"""Analytics observes trusted interview boundaries without changing cleanup authority."""

import asyncio
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock

import pytest
from matchwise_core.interview_contracts import ContextRequest, EndRequest
from matchwise_web.analytics.service import AnalyticsService
from matchwise_web.interview.ports import InterviewError, Principal
from start_fakes import make_service, start_request


def test_metadata_projection_and_mismatch_happen_only_after_job_verification(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        service, _, dispatch, _, _ = make_service(tmp_path)
        observer = AsyncMock(spec=AnalyticsService)
        service.analytics = cast(AnalyticsService, observer)
        response = await service.start(Principal("synthetic-owner"), start_request())
        fields = observer.prepared.await_args.kwargs
        assert fields == {
            "http_request": None,
            "program_tailored": False,
            "cv_provided": False,
            "personal_statement_provided": False,
        }
        request = ContextRequest(
            schema_version=2,
            interview_id=response.interview_id,
            job_id="unverified-job",
            ticket=dispatch.tickets[response.interview_id],
            instruction_version="synthetic-other+12345678",
        )
        with pytest.raises(InterviewError, match="unauthorized"):
            await service.consume(request)
        observer.instruction.assert_not_awaited()
        with pytest.raises(InterviewError, match="incompatible"):
            await service.consume(request.model_copy(update={"job_id": "synthetic-job"}))
        observer.instruction.assert_awaited_once_with(
            response.interview_id, "synthetic-job", "synthetic-other+12345678"
        )
        await service.aclose()

    asyncio.run(scenario())


def test_analytics_failure_never_skips_required_context_loss_room_cleanup(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, _, dispatch, _, _ = make_service(tmp_path)
        observer = AsyncMock(spec=AnalyticsService)
        service.analytics = cast(AnalyticsService, observer)
        response = await service.start(Principal("synthetic-owner"), start_request())
        await service.consume(
            ContextRequest(
                schema_version=2,
                interview_id=response.interview_id,
                job_id="synthetic-job",
                ticket=dispatch.tickets[response.interview_id],
                instruction_version=service.instructions.instruction_version,
            )
        )
        observer.lifecycle.side_effect = RuntimeError("SYNTHETIC_CONTENT")
        with pytest.raises(InterviewError) as caught:
            await service.end(
                response.interview_id,
                EndRequest(
                    schema_version=1,
                    job_id="synthetic-job",
                    reason="error",
                    error_code="context_lost",
                ),
            )
        assert dispatch.cleaned == [response.interview_id]
        assert "SYNTHETIC_CONTENT" not in str(caught.value)
        assert caught.value.__context__ is None
        await service.aclose()

    asyncio.run(scenario())
