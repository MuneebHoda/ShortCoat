"""Program questions use the bounded interviewer response after a speech or text turn."""

import asyncio
import time
from pathlib import Path
from uuid import uuid4

import pytest
from livekit.agents import llm
from matchwise_agent.controls import InterviewRuntime
from matchwise_agent.prompts import StudentContext
from matchwise_agent.structured_agent import StructuredInterviewAgent
from matchwise_core.interview_contracts import TypedInput
from test_controls import Lifecycle, Transport
from test_interview import bounded, harness, reach

QUESTION = "How can I learn about feedback during rotations?"
COACHING = (
    "That is a great question for interview day. Asking for an example could make it more specific."
)


@pytest.mark.parametrize("typed", [True, False])
def test_program_question_from_room_reopens_listening(tmp_path: Path, typed: bool) -> None:
    async def scenario() -> None:
        value = harness(
            tmp_path,
            conversation_version="v2",
            context=StudentContext(
                program_notes="SYNTHETIC_PROGRAM_DETAILS",
                personal_statement="SYNTHETIC_STATEMENT",
            ),
        )
        coord = value.coordinator
        runtime = InterviewRuntime(
            coord,
            interview_id=uuid4(),
            transport=Transport(),
            lifecycle=Lifecycle(),
            clock=value.clock,
        )
        await coord.prepare()
        item_id = value.plan.applicant_questions[0].id
        await reach(value, item_id)
        calls = len(value.speech.calls)
        value.model.responses.append(
            f"<<action=answer_applicant_question;item={item_id}>>{COACHING}"
        )
        if typed:
            result = await runtime.typed(
                TypedInput(
                    schema_version=1,
                    interview_id=runtime.interview_id,
                    request_id=uuid4(),
                    expected_revision=runtime.snapshot().revision,
                    text=QUESTION,
                    typed=True,
                ),
                runtime.student_identity,
            )
            assert result.code == "accepted"
        else:
            await StructuredInterviewAgent(runtime).on_user_turn_completed(
                llm.ChatContext(),
                llm.ChatMessage(
                    role="user", content=[QUESTION], metrics={"started_speaking_at": time.time()}
                ),
            )
        task = runtime._response
        assert task is not None
        await bounded(task)
        assert [call.text for call in value.speech.calls[calls:]] == [COACHING]
        assert coord.state.stage == "waiting" and coord.state.current_item_id == item_id
        assert coord.state.end_reason is None
        assert coord.history[-2].text == QUESTION and coord.history[-2].typed is typed
        assert coord.history[-1].text == COACHING
        prompt = value.model.requests[-1]
        assert len(prompt.conversation) == 1 and QUESTION in prompt.conversation[0].text
        assert prompt.conversation[0].typed is typed
        assert "SYNTHETIC_PROGRAM_DETAILS" not in prompt.session
        assert "SYNTHETIC_STATEMENT" not in prompt.session

        # The next applicant turn can decline more questions and finish via normal progression.
        value.model.responses.append("<<action=close>>")
        assert (await coord.record_answer("Those are all my questions.")).accepted
        await coord.respond()
        assert coord.state.end_reason == "completed"
        await runtime.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "response",
    [
        "<<action=close>>A fabricated program detail.",
        "<<action=answer_applicant_question;item=WRONG-1>>A fabricated program detail.",
        "<<action=answer_applicant_question;item={item_id}>>BAN_PROMISE",
        "<<action=answer_applicant_question;item={item_id}>>" + "X" * 601,
        "Malformed output with no approved control.",
    ],
)
def test_program_question_invalid_output_advances_without_speaking_it(
    tmp_path: Path, response: str
) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2")
        coord = value.coordinator
        await coord.prepare()
        item_id = value.plan.applicant_questions[0].id
        await reach(value, item_id)
        calls = len(value.speech.calls)
        value.model.responses.append(response.format(item_id=item_id))
        assert (await coord.record_answer(QUESTION)).accepted
        await coord.respond()
        assert coord.state.end_reason == "completed"
        assert all(call.text in value.speech.assets.values() for call in value.speech.calls[calls:])
        await coord.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("hard_stop", [False, True])
def test_clock_expiry_during_program_coaching_discards_wording(
    tmp_path: Path, hard_stop: bool
) -> None:
    async def scenario() -> None:
        value = harness(tmp_path, conversation_version="v2")
        coord = value.coordinator
        await coord.prepare()
        item_id = value.plan.applicant_questions[0].id
        await reach(value, item_id)
        assert (await coord.record_answer(QUESTION)).accepted
        value.model.responses.append(
            f"<<action=answer_applicant_question;item={item_id}>>{COACHING}"
        )
        value.model.block = True
        pending = asyncio.create_task(coord.respond())
        await bounded(value.model.entered.wait())
        value.clock.advance(1801 if hard_stop else coord.state.block_remaining_seconds + 1)
        value.model.release.set()
        assert (await bounded(pending)).code == "closed"
        assert coord.state.end_reason == ("hard_stop" if hard_stop else "completed")
        assert COACHING not in [call.text for call in value.speech.calls]
        await coord.aclose()

    asyncio.run(scenario())
