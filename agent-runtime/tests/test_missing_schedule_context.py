"""A schedule question without a verified plan must stay a question."""

import pytest

from agent_runtime.contract import AnswerRequest, FreeReplyAnswer, PlannerFacts, PreviousTurn
from agent_runtime.contracts import answer_request
from agent_runtime.conversation import conversation_turn
from agent_runtime.planner_led import PlannerMode
from agent_runtime.task_state import task_state
from tests.test_conversation import DRAFT
from tests.test_planner_scenarios import ask, modes


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "previous"),
    [
        ("When will it run?", None),
        ("Quick question, what time does that run?", None),
        ("What if we ran on Friday instead of Monday?", None),
        ("Could it run 15 minutes earlier?", None),
        ("What if we shifted it half an hour later?", None),
        ("What if we ran on Friday at 10 am instead of Monday at 9 am?", None),
        ("What happens if we change from Monday to Friday?", None),
        ("Is it okay to run it earlier?", None),
        (
            "When will it run?",
            PreviousTurn(request="Friday, not Monday.", kind="reply_clarify"),
        ),
        (
            "What would change if we used 10 am instead of 9 am?",
            PreviousTurn(request="What did I ask for?", kind="reply", answer="Friday at 9 am."),
        ),
    ],
)
def test_unbound_schedule_question_asks_for_the_plan(
    mode: PlannerMode, words: str, previous: PreviousTurn | None
) -> None:
    result, chat = ask(mode, words, [], previous=previous, facts=PlannerFacts())
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "plan" in result.answer.text.lower()
    assert "Friday" not in result.answer.text and "9 am" not in result.answer.text
    assert result.answer.context is None and not result.answer.offer
    assert not result.asks_for_a_task and result.request is None and not result.changed
    assert not chat.calls and not chat.asked


@pytest.mark.parametrize(
    "words",
    [
        "When will Weekly review run?",
        "When was its last run?",
        "When does the watchlist run?",
        "What if we used 10 am instead of 9 am for Weekly review?",
        "What if we used 10 am and sent a message?",
        "What if we moved it 15 minutes earlier and sent the report?",
        "What if we ran on Friday at 10 am for Weekly review?",
        "Summarise open Jira tickets every Friday at 10 am.",
        "Friday, not Monday.",
    ],
)
def test_other_requests_keep_their_usual_route(words: str) -> None:
    request = AnswerRequest(task=words, model=answer_request().model)
    with task_state(True):
        assert conversation_turn(request, lambda _: pytest.fail()) is None


def test_a_draft_selection_or_disabled_memory_keeps_its_usual_route() -> None:
    request = AnswerRequest(task="When will it run?", model=answer_request().model)
    with task_state(False):
        assert conversation_turn(request, lambda _: pytest.fail()) is None
    offered = PreviousTurn(request="Which workflow?", offered=["uc_selected"])
    with task_state(True):
        for updates in ({"facts": PlannerFacts(open_draft=DRAFT)}, {"previous": offered}):
            turn = request.model_copy(update=updates)
            assert conversation_turn(turn, lambda _: pytest.fail()) is None
