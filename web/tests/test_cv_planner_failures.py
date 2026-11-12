"""Fixed planner diagnostics without source text, SDK details or retained setup."""

import asyncio

import pytest
from matchwise_core.llm import GatewayError
from matchwise_core.schemas.cv import PlannerInput, PlannerOutput
from matchwise_web.cv.errors import CvError
from matchwise_web.cv.routes import _error
from matchwise_web.cv.service import CvService
from test_cv_service import cleared_parse_frames, empty, identity, request

__all__ = ["identity"]


@pytest.mark.parametrize(
    ("failure", "expected", "status"),
    [
        (None, "planner_disabled", 503),
        (GatewayError("timeout"), "planner_timeout", 503),
        (TimeoutError("synthetic-private-provider-detail"), "planner_timeout", 503),
        (GatewayError("invalid_output"), "invalid_profile", 422),
        (GatewayError("throttled"), "planner_failed", 503),
        (GatewayError("refused"), "planner_failed", 503),
        (GatewayError("configuration"), "planner_failed", 503),
        (RuntimeError("synthetic-private-provider-detail"), "planner_failed", 503),
    ],
)
def test_planner_failures_are_distinct_and_content_free(
    identity: object, failure: Exception | None, expected: str, status: int
) -> None:
    class FailingPlanner:
        async def plan(self, value: PlannerInput) -> PlannerOutput:
            assert failure is not None
            raise failure

    async def run() -> None:
        service = CvService(planner=FailingPlanner() if failure is not None else None)
        try:
            with pytest.raises(CvError) as caught:
                await service.parse(request())
            assert caught.value.code == expected
            assert caught.value.__context__ is None
            assert caught.value.__cause__ is None
            cleared_parse_frames(caught.value)
            empty(service)
            response = _error(caught.value.code)
            assert response.status_code == status
            assert b"synthetic-private" not in response.body
        finally:
            await service.aclose()

    asyncio.run(run())
