"""Explicit synthetic planner output; never a runtime fallback."""

from matchwise_core.schemas.cv import PlannerInput, PlannerOutput

RAW_CANARY = "Synthetic private applicant source text only. " * 10


def planned() -> PlannerOutput:
    return PlannerOutput.parse(
        {
            "cvProfile": {
                "education": [],
                "experiences": [
                    {
                        "id": "exp_1",
                        "category": "service",
                        "title": "Synthetic service",
                        "highlights": [],
                    },
                    {
                        "id": "exp_2",
                        "category": "teaching",
                        "title": "Synthetic teaching",
                        "highlights": [],
                    },
                ],
                "research": {"topics": ["Synthetic clinical education"]},
                "awards": [],
                "skillsAndLanguages": ["Spanish", "Statistics"],
                "interests": ["Hiking"],
                "gapsOrTransitions": [{"id": "gap_1", "description": "Synthetic role transition"}],
                "talkingPoints": [
                    {"id": "hook_1", "text": "Service experience", "why": "Collaboration"},
                    {"id": "hook_2", "text": "Teaching experience", "why": "Communication"},
                    {"id": "hook_3", "text": "Research experience", "why": "Education"},
                ],
            },
            "profileDependencies": [
                {"derivedFactId": "hook_1", "sourceFactIds": ["exp_1"]},
                {"derivedFactId": "hook_2", "sourceFactIds": ["exp_2"]},
                {"derivedFactId": "hook_3", "sourceFactIds": ["research_topic_0"]},
            ],
            "cvQuestions": [
                {"text": "Synthetic hidden derived question", "sourceFactIds": ["hook_1"]}
            ],
            "inferredContext": [
                {"text": "Synthetic hidden inferred context", "sourceFactIds": ["exp_1"]}
            ],
            "redFlag": {
                "text": "Synthetic hidden neutral flag",
                "sourceFactIds": ["gap_1", "exp_1"],
            },
            "excludedIdentifiers": [],
        }
    )


class MockPlanner:
    def __init__(self) -> None:
        self.last_input: PlannerInput | None = None

    async def plan(self, value: PlannerInput) -> PlannerOutput:
        self.last_input = value
        return planned()
