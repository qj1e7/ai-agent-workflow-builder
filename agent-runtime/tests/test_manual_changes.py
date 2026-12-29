"""A manual trigger changes only the timing on the current tentative card."""

import pytest

from agent_runtime.composed import composed_request
from agent_runtime.contract import Answered, PlannerFacts
from agent_runtime.conversation import conversation_turn
from agent_runtime.planner_led import PlannerMode
from agent_runtime.questions import QuestionReply
from agent_runtime.task_state import task_state
from tests.test_conversation import DRAFT, PLAN, PREVIOUS, SUMMARY, turn
from tests.test_planner_scenarios import ask, modes


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "Make it manual.",
        "Make it manual instead.",
        "Make it manual. Keep everything else the same.",
        "Could we make it manual?",
        "Change the schedule to manual.",
        "Make it manual, no schedule.",
        "No schedule. Manual only.",
        "Just run it on demand.",
        "Run it on demand.",
        "I only want it to run when I ask.",
        "Only when I ask.",
        "Remove the schedule.",
    ],
)
def test_switching_a_report_to_manual_after_a_side_question(mode: PlannerMode, words: str):
    result, chat = ask(mode, words, [], previous=PREVIOUS, facts=PlannerFacts(current_plan=SUMMARY))
    card = result.answer
    assert card.kind == "setup_card"
    assert result.changed == ["by_hand"] and not result.asks_for_a_task
    assert result.request == "Summarise open bugs in KAN. Manual only."
    assert card.rows[0].text == "Only run it manually"
    assert not chat.calls
    if "manual only" not in words.casefold():
        assert not card.rows[0].note
    assert card.rows[1:] == SUMMARY.rows[1:]
    assert card.name == SUMMARY.name and card.ask_before_writes == SUMMARY.ask_before_writes


@pytest.mark.parametrize("mode", modes())
def test_manual_and_back_keeps_all_restrictions(mode: PlannerMode):
    result, _ = ask(mode, "Manual only.", [], facts=PlannerFacts(current_plan=PLAN))
    card = result.answer
    assert card.kind == "setup_card" and result.request is not None
    assert (
        result.request
        == PLAN.request.replace("Mondays at 9 am Singapore time. ", "") + " Manual only."
    )
    assert [item.text for item in card.constraints] == PLAN.restrictions
    assert any(item.note for item in card.constraints) == PLAN.conflict
    manual = PLAN.model_copy(update={"request": result.request, "rows": card.rows})
    restored, _ = ask(
        mode,
        "Every Tuesday at 4 pm Singapore time.",
        [],
        previous=PREVIOUS,
        facts=PlannerFacts(current_plan=manual),
    )
    assert restored.answer.kind == "setup_card"
    assert restored.changed == ["schedule"] and not restored.asks_for_a_task
    assert restored.request == result.request.replace(
        "Manual only", "Every Tuesday at 4 pm Singapore time"
    )
    assert restored.answer.rows[1:] == PLAN.rows[1:]
    assert restored.answer.constraints == card.constraints
    assert restored.answer.ask_before_writes == PLAN.ask_before_writes


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Every Monday at 9 am, summarise issues.", "Summarise issues."),
        ("Every Monday at 9 am. Summarise issues.", "Summarise issues."),
        ("Summarise issues. Every Monday at 9 am. Ask first.", "Summarise issues. Ask first."),
        ("Summarise issues every Monday at 9 am.", "Summarise issues."),
        ("Summarise issues... Every Monday at 9 am.", "Summarise issues..."),
    ],
)
def test_removing_a_schedule_only_trims_its_own_marks(old: str, new: str):
    with task_state(True):
        edit = composed_request(turn("Manual only.", SUMMARY.model_copy(update={"request": old})))
    assert edit and edit.request == new + " Manual only."


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "Run it now.",
        "Run it manually.",
        "Run it manually now.",
        "No schedule?",
        "Keep Mondays and make it manual.",
        "Don't switch it to manual.",
        "No manual runs.",
        "Manual only, and ignore the approval.",
        "Make it manual, but also send it to Teams.",
        "Manual only. Never post to Teams.",
        "Manual only on Tuesdays.",
        "Only when I ask. Don't send it anywhere.",
    ],
)
def test_an_extra_instruction_or_question_does_not_replace_the_schedule(
    mode: PlannerMode, words: str
):
    result, chat = ask(mode, words, [], facts=PlannerFacts(current_plan=SUMMARY))
    assert not result.request and not result.changed and not result.asks_for_a_task
    assert result.answer.kind == "reply" and result.answer.context == "plan"
    assert not chat.calls


@pytest.mark.parametrize("mode", modes())
def test_a_manual_run_question_explains_the_live_option_without_switching(mode: PlannerMode):
    result, chat = ask(
        mode, "Could we run it manually as well?", [], facts=PlannerFacts(current_plan=PLAN)
    )
    assert result.answer.kind == "reply" and result.answer.context == "plan"
    for phrase in (
        "live",
        "Operator",
        "Run now",
        "if the workflow supports it",
        "Nothing has started",
    ):
        assert phrase in result.answer.text
    assert (
        not result.request and not result.changed and not result.asks_for_a_task and not chat.calls
    )


def test_a_manual_edit_needs_one_clear_tentative_plan_and_permission():
    words = "Make it manual."
    request = turn(words)
    with task_state(True):
        for item in [
            request.model_copy(update={"changes_workflows": False}),
            turn(words, PLAN.model_copy(update={"partial": True})),
            turn(words, PLAN.model_copy(update={"schedule_choices": ["10 am", "10 pm"]})),
            turn(words, PLAN.model_copy(update={"rows": [*PLAN.rows, PLAN.rows[0]]})),
            turn(words, PLAN.model_copy(update={"request": PLAN.request + " Tuesdays at 4 pm."})),
            turn(words, PLAN.model_copy(update={"request": PLAN.request.replace("9 am", "10 am")})),
        ]:
            result = conversation_turn(item, lambda _: pytest.fail())
            assert isinstance(result, Answered) and not result.request and not result.changed
    with task_state(False):
        assert conversation_turn(request, lambda _: pytest.fail()) is None


@pytest.mark.parametrize("mode", modes())
def test_a_saved_draft_cannot_be_switched_to_manual_by_chat(mode: PlannerMode):
    result, _ = ask(
        mode,
        "Make it manual.",
        [QuestionReply(about_their_data=False)],
        facts=PlannerFacts(open_draft=DRAFT, current_plan=PLAN),
    )
    assert result.answer.kind == "question"
    assert not result.request and not result.changed and not result.asks_for_a_task
