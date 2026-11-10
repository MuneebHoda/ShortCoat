"""Compose the existing approved services; absent dependencies stay unavailable."""

from uuid import UUID

from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import EventRequest, UsageRequest

from ..allowance.service import AllowanceService
from ..analytics.service import AnalyticsService
from ..auth.service import AuthService
from ..config import WebSettings
from ..cv.service import CvService
from ..development_audio import ClientFactory, create_livekit_client
from .livekit import LiveKitDispatch
from .service import InterviewService
from .setup import ReviewedSetupAdapter


class NonpersistentMetadata:
    """Validate at the existing routes, then discard; #40 owns durable ingestion."""

    async def usage(self, interview_id: UUID, value: UsageRequest) -> None:
        pass

    async def event(self, value: EventRequest) -> None:
        pass


def build_interview_service(
    settings: WebSettings,
    instructions: InstructionSets,
    auth: AuthService | None,
    allowance: AllowanceService | None,
    cv: CvService,
    client_factory: ClientFactory | None = None,
    *,
    analytics: AnalyticsService | None = None,
) -> InterviewService | None:
    if (
        auth is None
        or allowance is None
        or any(
            value is None
            for value in (
                settings.agent_shared_secret,
                settings.livekit_url,
                settings.livekit_api_key,
                settings.livekit_api_secret,
            )
        )
    ):
        return None
    return InterviewService(
        instructions=instructions,
        identity=auth,
        allowance=allowance,
        dispatch=LiveKitDispatch(settings, client_factory or create_livekit_client),
        metadata=analytics if analytics is not None else NonpersistentMetadata(),
        analytics=analytics,
        setup=ReviewedSetupAdapter(cv, instructions),
        capacity=settings.max_concurrent_interviews,
    )
