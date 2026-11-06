"""Explicitly opted-in provider wiring; no second ingestion or ownership boundary."""

from matchwise_core.instructions import InstructionSets
from matchwise_core.llm import AnthropicProvider, Gateway, ModelConfig, ModelSpec
from matchwise_core.llm.setup import SetupPlanner

from ..config import WebSettings


def build_setup_planner(
    settings: WebSettings, instructions: InstructionSets
) -> SetupPlanner | None:
    if not settings.setup_planner_enabled:
        return None
    settings.check_llm("setup", "claude-haiku-5-5")
    settings.require("anthropic_api_key")
    key = settings.anthropic_api_key
    assert key is not None  # require() fails closed before constructing a client.
    return SetupPlanner(
        Gateway(
            providers={"anthropic": AnthropicProvider(api_key=key.get_secret_value())},
            models=ModelConfig(
                setup=ModelSpec(settings.llm_setup_provider, settings.llm_setup_model),
                report=ModelSpec(settings.llm_report_provider, settings.llm_report_model),
            ),
            deadline_seconds=10,
        ),
        instructions,
    )
