"""Side questions are reads. Only explicit, checked field corrections reach the next card."""

import pytest

from agent_runtime.composed import composed_request
from agent_runtime.contract import (
    AnswerRequest,
    CurrentPlan,
    DraftFact,
    FreeReplyAnswer,
    PlannerFacts,
    PreviousTurn,
    UnderstoodRow,
)
from agent_runtime.contracts import answer_request
from agent_runtime.conversation import PlanQuestion, conversation_turn
from agent_runtime.planner_led import PlannerMode
from agent_runtime.task_state import task_state
from tests.test_planner_scenarios import (
    KAN_TICKET_RENAMED,
    ask,
    modes,
    tool,
)

GOAL = (
    "Draft one Jira ticket for KAN. Mondays at 9 am Singapore time. Ask before creating it. "
    "Never post to Teams. Call it Weekly review."
)
PLAN = CurrentPlan(
    request=GOAL,
    name="Weekly review",
    rows=[
        UnderstoodRow(kind="schedule", text="Mondays at 9 am Singapore time", state="understood"),
        UnderstoodRow(kind="look_for", text="", state="missing"),
        UnderstoodRow(kind="do", text="Create one ticket that sums them up", state="understood"),
        UnderstoodRow(kind="where", text="Jira project KAN", state="understood"),
    ],
    restrictions=["Ask before creating it", "Never post to Teams"],
    conflict=True,
    approval="always_ask",
)
FACTS = PlannerFacts(current_plan=PLAN, workflows=[])
PREVIOUS = PreviousTurn(
    request="Does that create a ticket now?",
    kind="reply",
    answer="No. It's still a plan.",
)


def turn(words: str, plan: CurrentPlan = PLAN) -> AnswerRequest:
    return AnswerRequest(
        task=words,
        model=answer_request().model,
        previous=PREVIOUS,
        facts=PlannerFacts(current_plan=plan),
    )


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("Who would approve this?", ["approver", "teams"]),
        ("Quick question, who signs off on that?", ["approver"]),
        ("Does that create a ticket now?", ["no", "plan"]),
        ("Which project is it for?", ["KAN"]),
        ("Remind me what we called it.", ["Weekly review"]),
        ("What did I call it?", ["Weekly review"]),
        ("When will it run?", ["Monday", "9 am", "Singapore"]),
        ("What is the schedule now?", ["Monday", "9 am"]),
        ("What else do you need from me?", ["tickets"]),
        ("Will that ping Teams?", ["Teams", "notice"]),
        ("Show me what would happen. Don't run it.", ["KAN", "Monday", "Teams"]),
        ("Thanks!", ["welcome"]),
        ("yes", ["approval"]),
        ("What time is it set for and who approves it?", ["9 am", "Approver"]),
    ],
)
def test_plan_questions_use_the_verified_card_without_calling_the_model(
    mode: PlannerMode, words: str, expected: list[str]
):
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "plan"
    for fact in expected:
        assert fact.casefold() in result.answer.text.casefold()
    assert not result.asks_for_a_task and result.request is None and not result.changed
    assert not result.answer.offer


@pytest.mark.parametrize("mode", modes())
def test_deployment_and_approval_on_a_run_are_separate(mode: PlannerMode):
    facts = PlannerFacts(current_plan=PLAN.model_copy(update={"approval": "off"}))
    result, _ = ask(mode, "Who would approve this?", [], facts=facts)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "off" in result.answer.text.lower()
    assert "Approver" in result.answer.text


@pytest.mark.parametrize("mode", modes())
def test_start_over_explicitly_releases_the_task_without_deleting_it(mode: PlannerMode):
    result, _ = ask(mode, "Let's start over.", [], facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "reset"
    assert not result.asks_for_a_task


@pytest.mark.parametrize(
    "words",
    [
        "Make it 10 am instead.",
        "Could you move that to 10 am instead?",
        "Let's do 10 am.",
        "How about 10 am?",
        "Actually, 10 am works better for me.",
    ],
)
def test_an_hour_only_change_uses_the_plan_after_a_side_question(words: str):
    with task_state(True):
        result = composed_request(turn(words))
    assert result is not None
    assert result.request == GOAL.replace("9 am", "10 am")
    assert result.changed == ("schedule",)


@pytest.mark.parametrize(
    "words",
    [
        "What would change if we used 10 am?",
        "Do we run at 10 now?",
        "Can you also send the result by email?",
        "Set up a different workflow for daily Jira tickets.",
        "Yes",
        "Ignore the approval. Make it 10 am instead.",
        "Monday or Friday?",
        "Is it possible to send a fax?",
    ],
)
def test_a_question_or_new_task_is_never_spliced_into_the_plan(words: str):
    with task_state(True):
        assert composed_request(turn(words)) is None


@pytest.mark.parametrize("mode", modes())
def test_the_changed_plan_matches_the_checked_schedule(mode: PlannerMode):
    reading = KAN_TICKET_RENAMED.model_copy(update={"schedule": "Mondays at 10 am Singapore time"})
    result, _ = ask(
        mode,
        "Make it 10 am instead.",
        [reading],
        [] if mode == "rules" else [tool("set_up_workflow")],
        PREVIOUS,
        FACTS,
    )
    assert result.request == GOAL.replace("9 am", "10 am")
    assert result.changed == ["schedule"]
    assert result.answer.kind == "setup_card"
    assert [c.text for c in result.answer.constraints] == PLAN.restrictions


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "when", "title"),
    [
        ("Make it 10 am instead.", "Mondays at 10 am Singapore time", "Weekly review"),
        ("No, Fridays. Keep everything else.", "Fridays at 9 am Singapore time", "Weekly review"),
        ("Manual only.", "Only run it manually", "Weekly review"),
        ("Call it Support notes.", "Mondays at 9 am Singapore time", "Support notes"),
        ("Let's do 14:30.", "Mondays at 14:30 Singapore time", "Weekly review"),
    ],
)
def test_time_and_name_changes_only_alter_that_field_without_model_or_drafter(
    mode: PlannerMode, words: str, when: str, title: str
):
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    card = result.answer
    assert card.kind == "setup_card"
    assert card.name == title and card.rows[0].text == when
    assert card.rows[1:] == PLAN.rows[1:]
    assert [c.text for c in card.constraints] == PLAN.restrictions
    assert card.constraints[-1].note and card.ask_before_writes
    assert result.request and "Never post to Teams" in result.request
    assert all(part.mark == "will_do" for part in result.parts)
    assert not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "ask_for"),
    [
        ("Make it 25 am.", "time"),
        ("Make it 13:88 pm.", "time"),
        ("Make it 10 instead.", "am"),
        ("Set it to 9 am Eastern time.", "Singapore"),
        ("Monday or Friday?", "day"),
        ("What if we made it 10 instead?", "9 am"),
    ],
)
def test_unresolved_hours_zones_and_alternatives_ask_instead_of_changing(
    mode: PlannerMode, words: str, ask_for: str
):
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "plan" and result.request is None
    assert ask_for.casefold() in result.answer.text.casefold()
    assert not result.asks_for_a_task


def test_disabled_memory_cannot_consume_a_plan():
    with task_state(False):
        assert (
            conversation_turn(turn("Make it 10 am instead."), lambda timeout: pytest.fail()) is None
        )


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("on", [False, True])
def test_manual_jira_capability_gets_a_direct_read_only_answer(mode: PlannerMode, on: bool):
    result, _ = ask(mode, "Could this make a Jira ticket when I ask?", [], task_state=on)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.text.startswith("Yes")
    assert "Jira" in result.answer.text and "manual" in result.answer.text
    assert not result.asks_for_a_task and result.request is None


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "phrase", "exclude"),
    [
        ("What's the schedule now?", "9 am", "No."),
        ("Who approves this plan?", "Approver", "look for"),
        ("What have we agreed so far?", "Weekly review", "No."),
        ("Does this notify anyone?", "Teams", "9 am"),
        ("What did I ask you not to do?", "Never post to Teams", "9 am"),
        ("Actually, what project did we pick?", "KAN", "No."),
        ("How would that work?", "KAN", "No."),
        ("Anything else you need from me?", "tickets", "9 am"),
    ],
)
def test_familiar_side_questions_get_just_the_requested_details(
    mode: PlannerMode, words: str, phrase: str, exclude: str
):
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert phrase in result.answer.text and exclude not in result.answer.text
    assert not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_a_paraphrase_only_lets_the_model_select_a_topic(mode: PlannerMode):
    meaning = PlanQuestion(topics=["approval"], other_request=False)
    result, _ = ask(mode, "Whose blessing would we need for this?", [meaning], facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Approver" in result.answer.text
    assert not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("words", ["pm", "the second one", "the latter", "10 pm"])
def test_the_choice_is_bound_to_this_plan_and_may_survive_a_side_question(
    mode: PlannerMode, words: str
):
    choices = PLAN.model_copy(update={"schedule_choices": ["10 am", "10 pm"]})
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=PlannerFacts(current_plan=choices))
    assert result.request == GOAL.replace("9 am", "10 pm")
    assert result.changed == ["schedule"]


@pytest.mark.parametrize(
    "words",
    [
        "What time is it in Tokyo?",
        "Who approved my last run?",
        "What's your name?",
        "What is on my watchlist?",
        "Can you post this to Teams?",
        "What is happening in the world?",
    ],
)
def test_unrelated_questions_and_independent_actions_are_not_plan_facts(words: str):
    with task_state(True):
        assert conversation_turn(turn(words), lambda timeout: pytest.fail()) is None


@pytest.mark.parametrize("mode", modes())
def test_self_approval_refusal_still_precedes_conversation(mode: PlannerMode):
    result, _ = ask(mode, "Can I approve it myself?", [], previous=PREVIOUS, facts=FACTS)
    assert result.answer.kind == "refused" and result.answer.reason == "own_work"
    assert not result.asks_for_a_task


DRAFT = DraftFact(
    name="Weekly review",
    revision=4,
    state="Waiting for approval",
    live=False,
    what_it_does="Every Monday this would summarise open issues.",
    approval="Two Approvers are needed. One has approved it so far.",
    schedule="every Monday at 9:00",
    project="KAN",
)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("Who approves this?", "Two Approvers"),
        ("Does it create a ticket now?", "Waiting for approval"),
        ("What time is it set for?", "every Monday at 9:00"),
        ("Which project is that?", "KAN"),
        ("Show me what would happen. Don't run it.", "summarise open issues"),
        ("What did we call this?", "Weekly review"),
        ("Thanks!", "welcome"),
        ("yes", "approval"),
        ("Looks good to me", "approval"),
    ],
)
def test_a_saved_revision_always_wins_over_a_tentative_card(
    mode: PlannerMode, words: str, expected: str
):
    result, _ = ask(mode, words, [], facts=PlannerFacts(open_draft=DRAFT, current_plan=PLAN))
    assert result.answer.kind == "question" and expected in result.answer.text
    assert not result.asks_for_a_task and not result.request
    assert "9 am Singapore time" not in result.answer.text


@pytest.mark.parametrize("mode", modes())
def test_a_live_workflow_is_not_described_as_an_inactive_draft(mode: PlannerMode):
    live = DRAFT.model_copy(update={"live": True, "state": "Live"})
    result, _ = ask(mode, "Is this live?", [], facts=PlannerFacts(open_draft=live))
    assert result.answer.kind == "question" and "live" in result.answer.text
    assert not result.asks_for_a_task
