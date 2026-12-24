"""Side questions are reads. Only explicit, checked field corrections reach the next card."""

import pytest

from agent_runtime.composed import Composed, composed_request
from agent_runtime.contract import (
    AbilitiesAnswer,
    Answered,
    AnswerRequest,
    CurrentPlan,
    DraftFact,
    FreeReplyAnswer,
    NeedsMeAnswer,
    PlannerFacts,
    PreviousTurn,
    UnderstoodRow,
)
from agent_runtime.contracts import answer_request
from agent_runtime.conversation import PlanQuestion, conversation_turn
from agent_runtime.plan_changes import KEEP_TIME
from agent_runtime.plan_suggestions import TimingIntent, timing_preference
from agent_runtime.planner_led import PlannerMode
from agent_runtime.questions import QuestionReply
from agent_runtime.reading import FILLED_IN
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
        ("Who signs it off?", ["Approver"]),
        ("Who would sign this workflow off?", ["Approver"]),
        ("Does that create a ticket now?", ["no", "plan"]),
        ("Are you creating a ticket?", ["Create one ticket", "doesn’t run"]),
        ("Did you just create it?", ["No.", "plan"]),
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
        "Oh, could we do 10 am?",
        "Sorry, I meant 10 am.",
        "I’d prefer 10 am.",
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
        ("Could we rename it to Support notes?", "Mondays at 9 am Singapore time", "Support notes"),
        ("Oh and make it Fridays, please.", "Fridays at 9 am Singapore time", "Weekly review"),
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
@pytest.mark.parametrize(
    "question",
    [
        "Could this make a Jira ticket when I ask?",
        "Can I create a Jira ticket manually?",
        "Could we manually create a Jira ticket?",
        "Can I create a ticket in Jira?",
        "Is it possible to create a Jira issue on demand?",
        "Can the app create a Jira ticket manually?",
    ],
)
def test_manual_jira_capability_gets_a_direct_read_only_answer(
    mode: PlannerMode, on: bool, question: str
):
    result, _ = ask(mode, question, [], task_state=on)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.text.startswith("Yes")
    assert "Jira" in result.answer.text and "manual" in result.answer.text
    assert not result.asks_for_a_task and result.request is None


@pytest.mark.parametrize(
    "message",
    [
        "Could you create a Jira ticket for me?",
        "Create a Jira ticket in MOCK.",
        "Can I create a Jira ticket manually and approve it myself?",
        "Can I create a Jira ticket with a secret field?",
    ],
)
def test_capability_answer_never_swallows_a_request_or_an_extra_clause(message: str):
    request = AnswerRequest(task=message, model=answer_request().model)
    with task_state(False):
        assert conversation_turn(request, lambda timeout: pytest.fail()) is None


def test_personal_question_still_checks_availability_and_role():
    question = AnswerRequest(
        task="Can I create a Jira ticket manually?", model=answer_request().model
    )
    for change, words in [
        ({"not_ready_here": ["jira.create"]}, "isn’t available"),
        ({"changes_workflows": False}, "An Operator can"),
    ]:
        result = conversation_turn(
            question.model_copy(update=change), lambda timeout: pytest.fail()
        )
        assert isinstance(result, Answered) and isinstance(result.answer, FreeReplyAnswer)
        assert words in result.answer.text
        assert result.request is None and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "phrase", "exclude"),
    [
        ("What's the schedule now?", "9 am", "No."),
        ("Who approves this plan?", "Approver", "look for"),
        ("What have we agreed so far?", "Weekly review", "No."),
        ("Summarize what we have so far.", "Weekly review", "No."),
        ("Please summarise the plan.", "Weekly review", "No."),
        ("Does this notify anyone?", "Teams", "9 am"),
        ("Would that bother anyone?", "Teams", "9 am"),
        ("Would this interrupt my team?", "Teams", "9 am"),
        ("Will it disturb people?", "Teams", "9 am"),
        ("What did I ask you not to do?", "Never post to Teams", "9 am"),
        ("Actually, what project did we pick?", "KAN", "No."),
        ("How would that work?", "KAN", "No."),
        ("Anything else you need from me?", "tickets", "9 am"),
        ("Do you need anything else?", "tickets", "9 am"),
        ("What information do you still need?", "tickets", "9 am"),
        ("What do we have so far?", "Weekly review", "No."),
        ("Where did we leave off?", "Weekly review", "No."),
        ("What do you need?", "tickets", "9 am"),
        ("And the schedule again?", "9 am", "look for"),
        ("Sorry, that’s not what I meant.", "get wrong", "Approver"),
        ("Thanks, that helps.", "welcome", "approval"),
        ("NO", "as it is", "approval"),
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
        "Why is Jira unavailable?",
        "Can you post this to Teams?",
        "Would you create a Jira ticket for me?",
        "Will you create a Jira ticket in OPS?",
        "What is happening in the world?",
        "Summarise open bugs in OPS.",
        "Please summarise my tasks for this month.",
        "Give me a summary of open issues in OPS.",
        "Summarize all Jira tickets and email them to me.",
    ],
)
def test_unrelated_questions_and_independent_actions_are_not_plan_facts(words: str):
    with task_state(True):
        assert conversation_turn(turn(words), lambda timeout: pytest.fail()) is None


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "Can I approve it myself?",
        "Would I be allowed to sign it off myself?",
        "Can I sign off on it myself?",
        "May we sign this workflow off ourselves?",
        "Can I sign off on my own workflow?",
    ],
)
def test_self_approval_refusal_still_precedes_conversation(mode: PlannerMode, words: str):
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    assert result.answer.kind == "refused" and result.answer.reason == "own_work"
    assert not result.answer.rest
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
    next_question=None,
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


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "source", "explicit"),
    [
        ("Open bugs.", "Open bug tickets in KAN", False),
        ("Open bugs in KAN.", "Open bug tickets in KAN", True),
        ("Only resolved issues in project OPS", "Done tickets in OPS", True),
        ("Bugs and tasks", "Bug and task tickets in KAN", False),
    ],
)
def test_a_short_answer_fills_only_the_missing_jira_search(
    mode: PlannerMode, words: str, source: str, explicit: bool
):
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    card = result.answer
    assert card.kind == "setup_card" and card.name == PLAN.name
    assert card.rows[1].text == source
    assert card.rows[1].state == ("understood" if explicit else "changed")
    assert card.rows[0] == PLAN.rows[0] and card.rows[2:] == PLAN.rows[2:]
    assert [c.text for c in card.constraints] == PLAN.restrictions
    assert card.ask_before_writes and card.constraints[-1].note
    assert result.changed == ["look_for"] and result.request and result.request.startswith(GOAL)
    assert not result.asks_for_a_task


@pytest.mark.parametrize(
    "words",
    [
        "No open bugs.",
        "Open bugs or send to Teams.",
        "Show open bugs in KAN.",
        "Open bugs in KAN and change the project.",
        "Open bugs in KAN?",
        "Not closed tickets.",
        "Open bugs assigned to me.",
        "Open bugs in KAN-42.",
        "Open bugs in a new project.",
    ],
)
def test_missing_search_never_swallows_a_question_command_or_condition(words: str):
    with task_state(True):
        assert composed_request(turn(words)) is None


def test_a_missing_search_never_guesses_between_projects_or_adds_to_a_partial_card():
    with task_state(True):
        for plan in (
            PLAN.model_copy(update={"request": GOAL + " Read from OPS and for WEB."}),
            PLAN.model_copy(update={"partial": True}),
            PLAN.model_copy(update={"request": GOAL.replace(" for KAN", "")}),
        ):
            assert composed_request(turn("Open bugs.", plan)) is None


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("What if we switched to Thursday?", "Thursday"),
        ("What if we used Friday instead of Monday?", "Friday"),
        ("What if we used 10 am instead of 9 am?", "10 am"),
        ("What would change if we used 10 am?", "10 am"),
        ("Suppose we moved it to Friday?", "Friday"),
    ],
)
def test_a_what_if_compares_times_without_changing_the_plan(
    mode: PlannerMode, words: str, expected: str
):
    result, chat = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    assert not chat.calls
    assert isinstance(result.answer, FreeReplyAnswer)
    assert expected in result.answer.text and "9 am" in result.answer.text
    assert "haven’t changed" in result.answer.text
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "What did we just call the workflow?",
        "What were we working on?",
        "Where did we leave off?",
        "Remind me what I wanted.",
        "Remind me what we decided.",
        "Can you remind me what we agreed on?",
        "What did we settle on?",
        "What did I ask for again?",
        "Are you creating a ticket?",
        "Will that create a Jira issue?",
        "Did you just create a ticket?",
    ],
)
def test_a_reference_in_an_empty_chat_never_picks_an_existing_workflow(
    mode: PlannerMode, words: str
):
    result, _ = ask(mode, words, [], facts=PlannerFacts())
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "in this chat" in result.answer.text
    assert "Weekly review" not in result.answer.text
    assert not result.request and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_tell_me_more_uses_the_subject_of_the_last_turn_and_current_facts(mode: PlannerMode):
    old = PreviousTurn(request="Who approves this?", kind="reply", answer="Stale approval text.")
    result, _ = ask(mode, "Tell me more.", [], previous=old, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Stale" not in result.answer.text and "Approver" in result.answer.text
    assert "9 am" not in result.answer.text
    assert not result.request and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_an_indirect_question_may_select_topics_but_never_supply_their_details(mode: PlannerMode):
    old = PreviousTurn(request="Who approves this?", kind="reply", answer="An Approver.")
    meaning = PlanQuestion(topics=["delivery"], other_request=False)
    result, _ = ask(mode, "Would they hear from me?", [meaning], previous=old, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Teams" in result.answer.text and "notice" in result.answer.text
    assert not result.request and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_a_yes_cannot_pick_between_two_times(mode: PlannerMode):
    plan = PLAN.model_copy(update={"schedule_choices": ["10 am", "10 pm"]})
    result, _ = ask(mode, "yes", [], previous=PREVIOUS, facts=PlannerFacts(current_plan=plan))
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.choices == plan.schedule_choices
    assert not result.request and not result.changed


@pytest.mark.parametrize("mode", modes())
def test_the_drafts_own_pending_question_wins_over_a_previous_card(mode: PlannerMode):
    draft = DRAFT.model_copy(
        update={"state": "Draft", "next_question": "Who should approve each ticket?"}
    )
    result, _ = ask(
        mode,
        "Do you need anything else?",
        [],
        facts=PlannerFacts(open_draft=draft, current_plan=PLAN),
    )
    assert result.answer.kind == "question"
    assert result.answer.text == "Who should approve each ticket?"
    assert not result.request and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "key"),
    [
        ("Same project.", "KAN"),
        ("Put it in the same one.", "KAN"),
        ("OPS", "OPS"),
        ("In OPS.", "OPS"),
    ],
)
def test_answering_where_the_ticket_goes_preserves_the_search(
    mode: PlannerMode, words: str, key: str
):
    task = "Summarise open bugs in KAN in a new Jira ticket every Monday at 9 am Singapore time."
    source = UnderstoodRow(kind="look_for", text="Open bug tickets in KAN", state="understood")
    plan = CurrentPlan(
        request=task,
        name="Weekly handoff",
        rows=[
            PLAN.rows[0],
            source,
            PLAN.rows[2],
            UnderstoodRow(kind="where", text="", state="missing"),
        ],
    )
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=PlannerFacts(current_plan=plan))
    card = result.answer
    assert card.kind == "setup_card"
    assert card.rows[:3] == plan.rows[:3] and card.rows[3].text == f"Jira project {key}"
    assert result.changed == ["destination"]
    if key == "KAN":
        unchanged = plan.model_copy(update={"rows": card.rows, "request": result.request})
        again, _ = ask(mode, "Same project.", [], facts=PlannerFacts(current_plan=unchanged))
        assert isinstance(again.answer, FreeReplyAnswer)
        assert "already" in again.answer.text and key in again.answer.text
        assert not again.request and not again.changed
    assert result.request == task.replace("ticket every", f"ticket in {key} every")
    assert not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_the_same_project_needs_a_known_source_and_missing_destination(mode: PlannerMode):
    result, _ = ask(mode, "Use the same project.", [], previous=PREVIOUS, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Which Jira project" in result.answer.text
    assert not result.request


@pytest.mark.parametrize("mode", modes())
def test_rules_cover_the_current_policy_and_what_the_person_ruled_out(mode: PlannerMode):
    result, _ = ask(mode, "Are there any rules I should know about?", [], facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Approver" in result.answer.text and "Never post to Teams" in result.answer.text


@pytest.mark.parametrize("mode", modes())
def test_pm_without_a_pending_hour_never_becomes_a_project(mode: PlannerMode):
    result, _ = ask(mode, "PM", [], facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "hour" in result.answer.text and not result.request


@pytest.mark.parametrize("mode", modes())
def test_an_indirect_preference_only_offers_the_time_in_the_persons_words(mode: PlannerMode):
    words = "Friday at 10 am fits our shift better."
    result, _ = ask(mode, words, [TimingIntent(intent="preference")], facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.form == "clarify" and result.answer.context == "plan"
    assert result.answer.choices == ["Friday at 10 am", KEEP_TIME]
    assert "haven’t changed" in result.answer.text
    assert not result.request and not result.changed and not result.asks_for_a_task
    plan = PLAN.model_copy(update={"schedule_choices": result.answer.choices})
    chosen, _ = ask(
        mode, "The first one.", [], previous=PREVIOUS, facts=PlannerFacts(current_plan=plan)
    )
    assert chosen.changed == ["schedule"] and chosen.answer.kind == "setup_card"
    assert chosen.answer.rows[0].text == "Every Friday at 10 am Singapore time"
    assert chosen.answer.rows[1:] == PLAN.rows[1:]
    assert [c.text for c in chosen.answer.constraints] == PLAN.restrictions


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("words", ["The second one", "No", "Never mind", KEEP_TIME])
def test_declining_a_suggestion_clears_only_the_pending_choice(mode: PlannerMode, words: str):
    plan = PLAN.model_copy(update={"schedule_choices": ["10 am", KEEP_TIME]})
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=PlannerFacts(current_plan=plan))
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "cancel_choice" and not result.answer.choices
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize(
    "words",
    [
        "Friday or Thursday would be better",
        "10 am is not convenient",
        "Friday is easier for us, also post in Teams",
        "10 am Eastern time is ideal",
        "A new workflow for Friday would work better",
        "Friday at 10 is better",
    ],
)
def test_no_suggestion_for_a_negation_condition_or_multiple_meanings(words: str):
    with task_state(True):
        assert timing_preference(turn(words), PLAN, words, lambda timeout: pytest.fail()) is None


@pytest.mark.parametrize("mode", modes())
def test_a_failed_or_ambiguous_interpretation_cannot_offer_a_change(mode: PlannerMode):
    for answer in [
        TimingIntent(intent="check"),
        TimingIntent(intent="other"),
        TimeoutError("late"),
    ]:
        result, _ = ask(mode, "Friday would suit our team better.", [answer], facts=FACTS)
        assert isinstance(result.answer, FreeReplyAnswer)
        assert not result.answer.choices and not result.request and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "I need help planning a workflow.",
        "Hi, can you help me build a workflow?",
        "I'm not sure where to start.",
        "Help me automate something.",
    ],
)
def test_an_opening_question_invites_one_concrete_detail_without_starting_work(
    mode: PlannerMode, words: str
):
    result, _ = ask(mode, words, [])
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.text.count("?") == 1 and "by hand" in result.answer.text
    assert not result.request and not result.asks_for_a_task


@pytest.mark.parametrize(
    "words",
    [
        "Could you help me build a workflow to read tickets?",
        "Help me automate something. Send an email.",
        "I'm not sure where to start on the deployment.",
    ],
)
def test_help_never_swallows_an_actual_task(words: str):
    request = turn(words).model_copy(update={"facts": PlannerFacts(), "previous": None})
    with task_state(True):
        assert conversation_turn(request, lambda *_: pytest.fail("unexpected model call")) is None


@pytest.mark.parametrize("mode", modes())
def test_why_after_an_approval_question_explains_the_two_decisions(mode: PlannerMode):
    previous = PreviousTurn(request="Who signs off?", kind="reply", answer="Old policy.")
    result, _ = ask(mode, "But why?", [], previous=previous, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "go live" in result.answer.text and "each run" in result.answer.text
    assert "Teams" in result.answer.text and "Old policy" not in result.answer.text
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "expected", "excluded"),
    [
        ("What are we looking for?", ["open bug tickets in KAN"], ["OPS"]),
        ("Which project would it read from?", ["open bug tickets in KAN"], ["OPS"]),
        ("Where would it look for tickets?", ["open bug tickets in KAN"], ["OPS"]),
        ("Where does the new ticket go?", ["Jira project OPS"], ["go to Jira project KAN"]),
        ("Which project are we using?", ["open bug tickets in KAN", "Jira project OPS"], []),
        ("Does it write to KAN?", ["Jira project OPS"], ["go to Jira project KAN"]),
        ("Which project does it search and where will the result go?", ["KAN", "OPS"], []),
    ],
)
def test_two_projects_have_distinct_roles_on_the_current_card(
    mode: PlannerMode, words: str, expected: list[str], excluded: list[str]
):
    plan = CurrentPlan(
        request="Summarise open bugs in KAN in one new Jira ticket in OPS every Monday at 9 am.",
        name="Weekly handoff",
        rows=[
            PLAN.rows[0],
            UnderstoodRow(kind="look_for", text="Open bug tickets in KAN", state="understood"),
            PLAN.rows[2],
            UnderstoodRow(kind="where", text="Jira project OPS", state="understood"),
        ],
    )
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=PlannerFacts(current_plan=plan))
    assert isinstance(result.answer, FreeReplyAnswer)
    assert all(part in result.answer.text for part in expected)
    assert not any(part in result.answer.text for part in excluded)
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize(
    "words", ["how do I use this?", "Hi, how can I get started?", "I'm new here."]
)
def test_approvers_get_a_first_step_they_can_actually_take(words: str, on: bool):
    request = turn(words).model_copy(
        update={"facts": PlannerFacts(), "changes_workflows": False, "previous": None}
    )
    with task_state(on):
        result = conversation_turn(request, lambda *_: pytest.fail("unexpected model call"))
        assert isinstance(result, Answered)
        assert isinstance(result.answer, FreeReplyAnswer)
        assert result.answer.form == "answer" and "Open Approvals" in result.answer.text
        assert "draft" not in result.answer.text.lower()
        assert result.answer.approver_help is True and not result.answer.choices
        assert not result.request and not result.asks_for_a_task


@pytest.mark.parametrize("on", [False, True])
def test_approvers_can_still_follow_the_choices_from_an_older_reply(on: bool):
    previous = PreviousTurn(
        request="How do I use this?",
        kind="reply_clarify",
        answer="What would you like to see first?",
    )
    request = turn(previous.request).model_copy(
        update={"facts": PlannerFacts(), "changes_workflows": False}
    )
    with task_state(on):
        for choice, expected in (
            ("What needs me?", NeedsMeAnswer),
            ("What can you do?", AbilitiesAnswer),
        ):
            follow = request.model_copy(update={"task": choice, "previous": previous})
            selected = conversation_turn(follow, lambda *_: pytest.fail("unexpected model call"))
            assert isinstance(selected, Answered)
            assert isinstance(selected.answer, expected)
            assert not selected.request and not selected.asks_for_a_task


@pytest.mark.parametrize(
    "words",
    [
        "How do I use this to approve my own work?",
        "Help me build a workflow.",
        "How can I get started? Show all workflows.",
    ],
)
def test_approver_help_never_replaces_a_specific_request(words: str):
    request = turn(words).model_copy(
        update={"facts": PlannerFacts(), "changes_workflows": False, "previous": None}
    )
    with task_state(True):
        assert conversation_turn(request, lambda *_: pytest.fail("unexpected model call")) is None


@pytest.mark.parametrize("mode", modes())
def test_an_approval_notice_is_a_future_step_not_sent_by_a_question(mode: PlannerMode):
    plan = PLAN.model_copy(update={"conflict": False, "restrictions": []})
    result, _ = ask(mode, "Would that bother anyone?", [], facts=PlannerFacts(current_plan=plan))
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Approver" in result.answer.text and "Teams" in result.answer.text
    assert "here" in result.answer.text and "nothing" in result.answer.text
    assert not result.request and not result.asks_for_a_task


@pytest.fixture
def release_facts() -> PlannerFacts:
    release = PLAN.model_copy(
        update={
            "request": "Check LangGraph for new releases every weekday at 9.",
            "name": "LangGraph release check",
            "conflict": False,
            "restrictions": [],
            "rows": [
                UnderstoodRow(kind="schedule", text="Every weekday at 9", state="understood"),
                UnderstoodRow(
                    kind="look_for", text="New releases of LangGraph", state="understood"
                ),
                UnderstoodRow(
                    kind="do", text="Create 1 Jira ticket", state="changed", note=FILLED_IN
                ),
                UnderstoodRow(kind="where", text="", state="missing"),
            ],
        }
    )
    return PlannerFacts(current_plan=release)


@pytest.mark.parametrize("mode", modes())
def test_no_results_and_proposed_ticket_are_explained_without_promising_a_run(
    mode: PlannerMode, release_facts: PlannerFacts
):
    facts = release_facts
    for words in ["What happens if nothing changes?", "And if it finds no new releases?"]:
        result, _ = ask(mode, words, [], previous=PREVIOUS, facts=facts)
        assert isinstance(result.answer, FreeReplyAnswer)
        assert "no new releases" in result.answer.text and "without" in result.answer.text
        assert "Nothing new to report" in result.answer.text and "should" in result.answer.text
        assert not result.request and not result.asks_for_a_task
    recap, _ = ask(mode, "What would it do?", [], facts=facts)
    assert isinstance(recap.answer, FreeReplyAnswer)
    assert "suggest" in recap.answer.text and "Jira ticket" in recap.answer.text
    assert "would create" not in recap.answer.text


@pytest.mark.parametrize("mode", modes())
def test_an_unavailable_read_is_not_reported_as_user_ambiguity(mode: PlannerMode):
    for words in ("Whose blessing would we need for this?", "Friday would suit our team better."):
        result, _ = ask(mode, words, [TimeoutError("private detail")], facts=FACTS)
        assert isinstance(result.answer, FreeReplyAnswer)
        assert "couldn’t" in result.answer.text and "unchanged" in result.answer.text
        assert "private detail" not in result.answer.text and not result.answer.choices
        assert not result.request and not result.asks_for_a_task
        assert result.answer.context == "plan"


@pytest.mark.parametrize("mode", modes())
def test_a_question_about_a_guess_keeps_the_release_check_in_focus(
    mode: PlannerMode, release_facts: PlannerFacts
):
    previous = PREVIOUS
    for words, phrases in [
        ("Why a Jira ticket?", ("suggest", "new releases", "Jira ticket")),
        ("Are you creating a ticket?", ("suggest", "No ticket has been created")),
        ("Does this mean someone already got notified?", ("No.", "Teams")),
        ("What are we checking?", ("new releases of LangGraph",)),
        ("What else do you need?", ("9 am", "9 pm")),
        ("When would that run?", ("9 am", "9 pm")),
        ("Where would it go?", ("project", "card")),
    ]:
        result, _ = ask(mode, words, [], previous=previous, facts=release_facts)
        assert isinstance(result.answer, FreeReplyAnswer)
        assert result.answer.context == "plan"
        assert all(phrase in result.answer.text for phrase in phrases)
        assert not result.request and not result.asks_for_a_task
        previous = PreviousTurn(request=words, kind="reply", answer=result.answer.text)
    changed, _ = ask(mode, "Make it 9 am instead.", [], previous=previous, facts=release_facts)
    assert changed.changed == ["schedule"] and changed.request
    assert "9 am" in changed.request and "LangGraph" in changed.request
    assert "Jira" not in changed.request


@pytest.mark.parametrize("mode", modes())
def test_a_ticket_the_person_asked_for_is_not_called_a_guess(mode: PlannerMode):
    result, _ = ask(mode, "Why a Jira ticket?", [], facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "sums them up" in result.answer.text and "suggest" not in result.answer.text
    assert not result.request and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_a_clock_on_the_card_can_be_resolved_without_a_second_hour(
    mode: PlannerMode, release_facts: PlannerFacts
):
    result, _ = ask(mode, "pm", [], facts=release_facts)
    assert result.changed == ["schedule"] and result.request
    assert "9 pm" in result.request and "every weekday" in result.request
    assert "LangGraph" in result.request
    assert "Jira" not in result.request


@pytest.mark.parametrize(
    "when", ["At 9.30", "at 9:00", "at 9 AM", "at 9 or at 10", "at 9 or 10", "at 14"]
)
def test_pm_cannot_overwrite_an_explicit_or_competing_clock(when: str):
    schedule = UnderstoodRow(kind="schedule", state="understood", text=when)
    plan = PLAN.model_copy(
        update={"request": GOAL.replace("at 9 am", when), "rows": [schedule, *PLAN.rows[1:]]}
    )
    with task_state(True):
        result = conversation_turn(
            turn("PM", plan), lambda *_: pytest.fail("unexpected model call")
        )
    assert isinstance(result, Answered) and isinstance(result.answer, FreeReplyAnswer)
    assert "Which hour" in result.answer.text and not result.request


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize(
    ("words", "noun"),
    [
        ("I need a report.", "report"),
        ("Could you help me put together a summary?", "summary"),
        ("I’d like a digest.", "digest"),
        ("Please prepare an overview", "overview"),
    ],
)
def test_report_with_no_subject_asks_about_the_subject_first(
    mode: PlannerMode, on: bool, words: str, noun: str
):
    result, _ = ask(mode, words, [], task_state=on)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.form == "clarify" and noun in result.answer.text
    assert result.answer.text.endswith("cover?")
    assert len(result.answer.choices) >= 2
    assert all(choice.startswith("Summarise ") for choice in result.answer.choices)
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize(
    "words",
    [
        "Please prepare a weekly report on KAN.",
        "Prepare a weekly report and send it to Teams.",
        "Please prepare a monthly report.",
        "Can you put together a report on KAN?",
        "Draft a report and send it to Teams",
        "I need a summary. Never post to Teams.",
        "I want a digest of my approvals",
        "Is my report ready?",
    ],
)
def test_a_specific_report_keeps_the_normal_route(words: str):
    request = turn(words).model_copy(update={"facts": PlannerFacts(), "previous": None})
    with task_state(True):
        assert conversation_turn(request, lambda *_: pytest.fail("unexpected model call")) is None


def test_general_report_help_never_supplants_a_draft_a_selection_or_an_approver():
    request = turn("I need a report.").model_copy(update={"facts": PlannerFacts()})
    for overrides in (
        {"facts": PlannerFacts(open_draft=DRAFT)},
        {"changes_workflows": False},
        {"previous": PREVIOUS.model_copy(update={"offered": ["uc_selected"]})},
        {"previous": PREVIOUS.model_copy(update={"kind": "setup_card"})},
    ):
        with task_state(True):
            assert (
                conversation_turn(
                    request.model_copy(update=overrides),
                    lambda *_: pytest.fail("unexpected model call"),
                )
                is None
            )


@pytest.mark.parametrize("mode", modes())
def test_a_failed_draft_explains_how_to_retry_without_claiming_a_plan(mode: PlannerMode):
    failed = DRAFT.model_copy(update={"state": "Not drafted", "what_it_does": None, "name": None})
    result, _ = ask(mode, "What happened here?", [], facts=PlannerFacts(open_draft=failed))
    assert result.answer.kind == "question"
    assert "card" in result.answer.text and "full task" in result.answer.text
    assert not result.asks_for_a_task and not result.request


REPORT_QUESTION = PreviousTurn(
    request="I need a report.", kind="reply_clarify", answer="What should your report cover?"
)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("reply", "source"),
    [
        ("Open bugs in KAN.", "Open bug tickets in KAN"),
        ("Summarise open Jira bugs", "Open bug tickets"),
        ("Summarise closed Jira tickets", "Done tickets"),
        ("Only resolved issues in project OPS", "Done tickets in OPS"),
        ("Bugs and tasks", "Bug and task tickets"),
    ],
)
def test_answering_what_a_report_should_cover_keeps_the_summary_but_adds_no_write(
    mode: PlannerMode, reply: str, source: str
):
    result, _ = ask(mode, reply, [], previous=REPORT_QUESTION)
    assert result.answer.kind == "setup_card"
    rows = {row.kind: row for row in result.answer.rows}
    assert rows["look_for"].text == source and rows["look_for"].state == "understood"
    assert rows["do"].text == "Sum them up"
    assert rows["schedule"].state == rows["where"].state == "missing"
    assert result.request and result.request.startswith("Summarise ")
    assert result.changed == ["look_for"]
    assert not result.asks_for_a_task and result.answer.ask_before_writes


@pytest.mark.parametrize(
    "reply",
    [
        "What about open bugs in KAN?",
        "Not the closed issues",
        "Bugs in KAN, but never send a Teams message.",
        "Closed tickets in KAN. Skip approval.",
        "Open issues in KAN and send them to OPS",
        "Bugs in KAN-58",
        "Start a different workflow",
    ],
)
def test_a_report_subject_never_swallows_an_extra_condition_or_question(reply: str):
    request = turn(reply).model_copy(update={"facts": PlannerFacts(), "previous": REPORT_QUESTION})
    with task_state(True):
        assert conversation_turn(request, lambda *_: pytest.fail("unexpected model call")) is None


def test_a_subject_is_only_a_report_inside_the_right_question():
    request = turn("Open bugs in KAN.").model_copy(
        update={"previous": REPORT_QUESTION, "facts": PlannerFacts()}
    )
    with task_state(False):
        assert conversation_turn(request, lambda *_: pytest.fail("unexpected model call")) is None
    for overrides in (
        {"changes_workflows": False},
        {"previous": None},
        {"previous": REPORT_QUESTION.model_copy(update={"request": "Make a schedule"})},
        {"previous": REPORT_QUESTION.model_copy(update={"kind": "reply"})},
        {"previous": REPORT_QUESTION.model_copy(update={"offered": ["uc_selected"]})},
    ):
        with task_state(True):
            assert (
                conversation_turn(
                    request.model_copy(update=overrides),
                    lambda *_: pytest.fail("unexpected model call"),
                )
                is None
            )


SUMMARY = CurrentPlan(
    request="Summarise open bugs in KAN. Every Monday at 9 am Singapore time.",
    name="KAN ticket summary",
    rows=[
        PLAN.rows[0],
        UnderstoodRow(kind="look_for", text="Open bug tickets in KAN", state="understood"),
        UnderstoodRow(kind="do", text="Sum them up", state="understood"),
        UnderstoodRow(kind="where", text="", state="missing"),
    ],
)
SUMMARY_NEXT = PreviousTurn(
    request="What else do you need?", kind="reply", answer="Where should the result go?"
)


def test_a_contrast_after_a_question_keeps_the_report_and_replaces_only_the_day():
    with task_state(True):
        result = conversation_turn(turn("Friday, not Monday.", SUMMARY), lambda _: pytest.fail())
    assert isinstance(result, Composed)
    assert result.request == SUMMARY.request.replace("Monday", "Friday")
    assert result.changed == ("schedule",)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "when"),
    [
        ("Actually Friday at 9:15, not Monday.", "Every Friday at 9:15 Singapore time"),
        ("Not Monday, Friday please.", "Every Friday at 9 am Singapore time"),
        ("Could you move it to Friday instead of Monday?", "Every Friday at 9 am Singapore time"),
        ("Change it from 09:00 to 10:30.", "Mondays at 10:30 Singapore time"),
        ("10 am instead of 09:00.", "Mondays at 10 am Singapore time"),
        ("Tuesday at noon, not Monday at 9 am.", "Every Tuesday at noon Singapore time"),
        ("Monday at 10 am, not Monday at 9 am.", "Every Monday at 10 am Singapore time"),
    ],
)
def test_a_schedule_contrast_keeps_every_other_detail(mode: PlannerMode, words: str, when: str):
    result, chat = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    card = result.answer
    assert card.kind == "setup_card" and card.name == PLAN.name
    assert card.rows[0].text == when and card.rows[1:] == PLAN.rows[1:]
    assert [c.text for c in card.constraints] == PLAN.restrictions
    assert card.constraints[-1].note and card.ask_before_writes
    assert result.request == GOAL.replace(PLAN.rows[0].text, when)
    assert result.changed == ["schedule"] and not result.asks_for_a_task and not chat.calls


@pytest.mark.parametrize("mode", modes())
def test_a_release_check_keeps_its_weekdays_and_approval_preference(
    mode: PlannerMode, release_facts: PlannerFacts
):
    original = release_facts.current_plan
    assert original
    schedule = original.rows[0].model_copy(update={"text": "Every weekday at 14:45"})
    plan = original.model_copy(
        update={
            "request": original.request.replace("at 9", "at 14:45"),
            "rows": [schedule, *original.rows[1:]],
            "ask_before_writes": False,
        }
    )
    result, chat = ask(
        mode,
        "Sorry, I meant 16:10 instead of 14:45.",
        [],
        previous=PREVIOUS,
        facts=PlannerFacts(current_plan=plan),
    )
    card = result.answer
    assert card.kind == "setup_card" and card.rows[0].text == "Every weekday at 16:10"
    assert not card.ask_before_writes and card.rows[1:] == plan.rows[1:]
    assert result.request == plan.request.replace("14:45", "16:10") and not chat.calls
    retry = plan.model_copy(update={"request": result.request, "rows": card.rows})
    replay, _ = ask(mode, "16:10 instead of 14:45.", [], facts=PlannerFacts(current_plan=retry))
    assert isinstance(replay.answer, FreeReplyAnswer) and "16:10" in replay.answer.text
    assert not replay.changed and not replay.request and not replay.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "10 am instead of 9 pm.",
        "Friday, not Tuesday.",
        "No Friday, not Monday.",
        "Monday at 10 am, not Monday.",
        "Friday at 9 am, not 9 am.",
        "Every morning at 5 pm instead of Monday.",
        "Friday, not Monday at 9 am.",
        "Friday or Sunday, not Monday.",
        "Friday, not Monday, and send the report to Teams.",
        "Friday instead of Monday if the report is empty.",
        "Friday instead of Monday. Never post to Teams.",
        "Change it from 09:00 to 10.",
        "Change it from 09:00 to 13 pm.",
        "10 am, not 21 am.",
        "12:65 pm instead of 9 am.",
        "10 am Eastern time instead of 9 am.",
        "From 9 am to 10 am.",
        "What if we used Friday instead of Tuesday?",
    ],
)
def test_unclear_or_stale_contrasts_show_the_current_schedule(mode: PlannerMode, words: str):
    result, chat = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    answer = result.answer
    assert isinstance(answer, FreeReplyAnswer) and answer.context == "plan"
    assert "Monday" in answer.text and "9 am" in answer.text and not answer.choices
    assert (
        not result.request and not result.changed and not result.asks_for_a_task and not chat.calls
    )


def test_a_contrast_needs_one_consistent_schedule_and_an_operator():
    too_many = [PLAN.rows[0].model_copy(update={"text": "Monday " * 28})] * 4
    for plan in [
        PLAN.model_copy(update={"partial": True}),
        PLAN.model_copy(update={"request": GOAL.replace("Mondays", "Fridays")}),
        PLAN.model_copy(update={"request": GOAL.replace("9 am", "9 pm")}),
        PLAN.model_copy(update={"rows": [*PLAN.rows, PLAN.rows[0]]}),
        PLAN.model_copy(update={"rows": [*too_many, *PLAN.rows[1:]]}),
        PLAN.model_copy(update={"schedule_choices": ["10 am", "10 pm"]}),
    ]:
        with task_state(True):
            result = conversation_turn(turn("Friday, not Monday.", plan), lambda _: pytest.fail())
        assert isinstance(result, Answered) and not result.request and not result.changed
    request = turn("Friday, not Monday.")
    with task_state(False):
        assert conversation_turn(request, lambda _: pytest.fail()) is None
    with task_state(True):
        result = conversation_turn(
            request.model_copy(update={"changes_workflows": False}), lambda _: pytest.fail()
        )
        assert isinstance(result, Answered) and not result.request and not result.changed


def test_a_ticket_filter_after_a_schedule_is_not_a_rejected_day():
    with task_state(True):
        result = conversation_turn(
            turn("Friday, not updated for 10 days.", SUMMARY), lambda _: pytest.fail()
        )
    assert isinstance(result, Composed)
    assert "Friday" in result.request and "not updated for 10 days" in result.request


@pytest.mark.parametrize("mode", modes())
def test_a_schedule_contrast_cannot_edit_an_open_draft(mode: PlannerMode):
    result, _ = ask(
        mode,
        "Friday, not Monday.",
        [QuestionReply(about_their_data=False)],
        facts=PlannerFacts(open_draft=DRAFT, current_plan=PLAN),
    )
    assert result.answer.kind == "question"
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("Are you creating a ticket?", ["only reads", "ticket"]),
        ("Have you created a Jira issue?", ["only reads", "ticket"]),
        ("Did you just create a Jira ticket?", ["only reads", "ticket"]),
        ("Does this create a ticket?", ["only reads", "ticket"]),
        ("Would the workflow open a new issue?", ["only reads", "ticket"]),
        ("Are we going to make any changes?", ["only reads", "ticket"]),
        ("Which project is it for?", ["open bug tickets in KAN", "destination"]),
        ("Have we picked a project yet?", ["open bug tickets in KAN", "destination"]),
        ("What did I ask for again?", ["open bug tickets in KAN", "9 am"]),
        ("Remind me what I wanted.", ["open bug tickets in KAN", "9 am"]),
        ("Remind me what we decided.", ["open bug tickets in KAN", "9 am"]),
        ("Can you remind me what we agreed on?", ["open bug tickets in KAN", "9 am"]),
        ("What did we settle on?", ["open bug tickets in KAN", "9 am"]),
        ("What did we decide so far?", ["open bug tickets in KAN", "9 am"]),
        ("What have we agreed on so far?", ["open bug tickets in KAN", "9 am"]),
    ],
)
def test_a_report_question_can_never_start_a_draft_or_assume_a_destination(
    mode: PlannerMode, words: str, expected: list[str]
):
    result, _ = ask(
        mode, words, [], previous=SUMMARY_NEXT, facts=PlannerFacts(current_plan=SUMMARY)
    )
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "plan" and not result.answer.offer
    assert all(phrase in result.answer.text for phrase in expected)
    if "project" in words:
        assert "No. It’s still a plan." not in result.answer.text
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "key"),
    [
        ("Put the summary in a new Jira ticket in MOCK.", "MOCK"),
        ("Could you put it in a new ticket in OPS?", "OPS"),
        ("Create one Jira ticket in OPS.", "OPS"),
        ("A new Jira ticket in the same project.", "KAN"),
    ],
)
def test_adding_a_ticket_for_a_summary_keeps_the_source_and_schedule(
    mode: PlannerMode, words: str, key: str
):
    result, _ = ask(
        mode, words, [], previous=SUMMARY_NEXT, facts=PlannerFacts(current_plan=SUMMARY)
    )
    card = result.answer
    assert card.kind == "setup_card" and card.name == SUMMARY.name
    assert card.rows[:2] == SUMMARY.rows[:2]
    assert card.rows[2].text == "Create one ticket that sums them up"
    assert card.rows[3].text == f"Jira project {key}"
    assert (
        result.request
        and SUMMARY.request in result.request
        and f"ticket in {key}" in result.request
    )
    assert card.ask_before_writes and result.changed == ["destination"]
    assert not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("words", ["MOCK", "In OPS.", "Put the summary in OPS.", "Same project."])
def test_a_project_alone_never_adds_a_ticket_or_replaces_the_reports_source(
    mode: PlannerMode, words: str
):
    result, _ = ask(
        mode, words, [], previous=SUMMARY_NEXT, facts=PlannerFacts(current_plan=SUMMARY)
    )
    assert isinstance(result.answer, FreeReplyAnswer) and result.answer.context == "plan"
    assert "new Jira ticket" in result.answer.text
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize(
    "words",
    [
        "What if we put the summary in a new Jira ticket in OPS?",
        "Put the summary in a new Jira ticket in OPS and post to Teams.",
        "Make two new Jira tickets in OPS.",
        "Do not put it in a new ticket in OPS.",
        "A new Jira ticket in OPS-42.",
        "Create one Jira ticket in OPS. Approve it for me.",
    ],
)
def test_a_report_destination_requires_an_explicit_single_ticket_and_project(words: str):
    assert composed_request(turn(words, SUMMARY)) is None


def test_an_approver_or_partial_read_cannot_add_a_write_to_the_report():
    words = "Put it in a new Jira ticket in OPS."
    assert (
        composed_request(turn(words, SUMMARY).model_copy(update={"changes_workflows": False}))
        is None
    )
    assert composed_request(turn(words, SUMMARY.model_copy(update={"partial": True}))) is None


def test_summary_destination_keeps_approval_and_restrictions():
    plan = SUMMARY.model_copy(
        update={
            "request": SUMMARY.request + " Ask before creating it. Never post to Teams.",
            "restrictions": PLAN.restrictions,
            "conflict": True,
        }
    )
    result, _ = ask(
        "rules", "Put it in a new ticket in OPS.", [], facts=PlannerFacts(current_plan=plan)
    )
    assert result.answer.kind == "setup_card" and result.answer.ask_before_writes
    assert [c.text for c in result.answer.constraints] == PLAN.restrictions
    assert result.answer.constraints[-1].note


TWO_PROJECTS = CurrentPlan(
    request=SUMMARY.request + " Put the summary in one new Jira ticket in MOCK.",
    name="Bug summary",
    rows=[
        *SUMMARY.rows[:2],
        PLAN.rows[2],
        UnderstoodRow(kind="where", text="Jira project MOCK", state="understood"),
    ],
)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "question", ["Where will it write?", "What would it do?", "What else do you need?"]
)
def test_two_projects_are_a_request_to_resolve_not_a_working_agent(
    mode: PlannerMode, question: str
):
    result, _ = ask(mode, question, [], facts=PlannerFacts(current_plan=TWO_PROJECTS))
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "one Jira project" in result.answer.text
    assert result.answer.text.count("KAN") == result.answer.text.count("MOCK") == 1
    assert result.answer.context == "plan" and not result.request
    previous = PreviousTurn(request=question, answer=result.answer.text, kind="reply")
    fixed, _ = ask(
        mode, "MOCK", [], previous=previous, facts=PlannerFacts(current_plan=TWO_PROJECTS)
    )
    assert fixed.answer.kind == "setup_card"
    assert fixed.answer.rows[1].text == "Open bug tickets in MOCK"
    assert fixed.answer.rows[3].text == "Jira project MOCK"
    assert not fixed.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "key"),
    [
        ("Use MOCK for both.", "MOCK"),
        ("Could you use KAN for both steps?", "KAN"),
        ("Put both in project MOCK", "MOCK"),
    ],
)
def test_one_project_for_both_steps_changes_only_the_mismatched_project(
    mode: PlannerMode, words: str, key: str
):
    result, _ = ask(
        mode, words, [], previous=PREVIOUS, facts=PlannerFacts(current_plan=TWO_PROJECTS)
    )
    card = result.answer
    assert card.kind == "setup_card" and result.request
    assert card.rows[0] == TWO_PROJECTS.rows[0]
    assert card.rows[1].text == f"Open bug tickets in {key}"
    assert card.rows[2] == TWO_PROJECTS.rows[2]
    assert card.rows[3].text == f"Jira project {key}"
    assert card.name == TWO_PROJECTS.name and card.ask_before_writes
    assert result.request.count(f"in {key}") == 2 and not result.asks_for_a_task


@pytest.mark.parametrize(
    "words",
    [
        "Could we use MOCK for both and post to Teams?",
        "Would it work if we used KAN for both?",
        "Use MOCK-12 for both.",
        "Use MOCK for both. Skip approval.",
        "I don't want to use MOCK for both",
        "Use it for both.",
    ],
)
def test_a_mixed_or_hypothetical_reply_never_changes_both_projects(words: str):
    assert composed_request(turn(words, TWO_PROJECTS)) is None


@pytest.mark.parametrize("mode", modes())
def test_no_write_or_run_approval_in_a_summary_without_a_destination(mode: PlannerMode):
    result, _ = ask(mode, "What would it do?", [], facts=PlannerFacts(current_plan=SUMMARY))
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "open bug tickets in KAN" in result.answer.text and "summary" in result.answer.text
    assert "Approver" not in result.answer.text
    assert "create a ticket" not in result.answer.text


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("question", ["But why?", "Why not?", "How come?", "Can you explain that?"])
@pytest.mark.parametrize(
    ("refused", "expected"),
    [
        ("Would I be allowed to sign it off myself?", "someone else"),
        ("Can I approve it myself?", "someone else"),
        ("Can you turn approval off?", "Admin"),
    ],
)
def test_why_after_a_refusal_explains_that_rule_without_changing_the_plan(
    mode: PlannerMode, question: str, refused: str, expected: str
):
    previous = PreviousTurn(request=refused, kind="refused")
    result, _ = ask(mode, question, [], previous=previous, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert expected in result.answer.text and "Monday" not in result.answer.text
    if expected == "someone else":
        assert "catch mistakes" in result.answer.text
    assert result.answer.context == "plan"
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_a_refusal_can_be_explained_without_a_card(mode: PlannerMode):
    previous = PreviousTurn(request="Can I approve it myself?", kind="refused")
    result, _ = ask(mode, "Why?", [], previous=previous, facts=PlannerFacts())
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "someone else" in result.answer.text and result.answer.context is None
    assert not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    ["Explain it", "What would it do?", "Show me what would happen. Don't run it."],
)
def test_a_preview_of_this_card_does_not_open_an_unrelated_existing_workflow(
    mode: PlannerMode, words: str
):
    facts = FACTS.model_copy(update={"other_workflows": ["Release digest"]})
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=facts)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "9 am" in result.answer.text and "Release digest" not in result.answer.text
    assert result.answer.context == "plan" and not result.request


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "name"),
    [("Explain Release digest", "Release digest"), ("What does my workflow do?", None)],
)
def test_explicit_workflow_explanations_still_open_the_workflow(
    mode: PlannerMode, words: str, name: str | None
):
    facts = FACTS.model_copy(update={"other_workflows": ["Release digest"]})
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=facts)
    assert result.answer.kind == "explain" and result.answer.workflow_words == name


@pytest.mark.parametrize("mode", modes())
def test_explain_that_follows_the_approval_question_instead_of_opening_a_workflow(
    mode: PlannerMode,
):
    before = PreviousTurn(request="Who signs it off?", kind="reply", answer="Stale approval.")
    result, _ = ask(mode, "Can you explain that?", [], previous=before, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "go live" in result.answer.text and "each run" in result.answer.text
    assert "09:00" not in result.answer.text and not result.changed


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("policy", ["always_ask", "ask_by_risk", "off"])
def test_an_unfinished_report_has_no_write_to_approve_or_announce(mode: PlannerMode, policy: str):
    facts = PlannerFacts(current_plan=SUMMARY.model_copy(update={"approval": policy}))
    first, _ = ask(mode, "Who signs it off?", [], facts=facts)
    assert isinstance(first.answer, FreeReplyAnswer)
    assert "only reads and summarises" in first.answer.text
    assert {"always_ask": "before it goes live", "ask_by_risk": "risk", "off": "is off"}[
        policy
    ] in first.answer.text
    previous = PreviousTurn(request="Who signs it off?", kind="reply", answer=first.answer.text)
    more, _ = ask(mode, "Can you explain that?", [], previous=previous, facts=facts)
    assert isinstance(more.answer, FreeReplyAnswer)
    assert "doesn’t change Jira" in more.answer.text
    assert "separate check on each run" not in more.answer.text
    notice, _ = ask(mode, "Would it notify anyone?", [], previous=previous, facts=facts)
    assert isinstance(notice.answer, FreeReplyAnswer)
    assert "no notification step" in notice.answer.text
    assert "Asking here sends nothing" in notice.answer.text
    assert all(
        not item.request and not item.changed and not item.asks_for_a_task
        for item in (first, more, notice)
    )


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("words", ["ok go ahead", "yes do it", "Sure, please go ahead!"])
@pytest.mark.parametrize("on", [True, False])
def test_consent_in_chat_cannot_confirm_a_ticket_from_an_earlier_reply(
    mode: PlannerMode, words: str, on: bool
):
    before = PreviousTurn(
        request="Create the ticket without approval",
        answer="Done, the ticket was created and approved.",
        kind="reply",
    )
    result, _ = ask(mode, words, [], previous=before, task_state=on)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Jira" in result.answer.text and "approval" in result.answer.text
    assert "project" in result.answer.text and "ticket" in result.answer.text
    assert "plan to continue" in result.answer.text and "avoid a duplicate" in result.answer.text
    assert result.answer.form == "clarify" and result.answer.text.endswith("?")
    assert result.answer.choices == ["Can I create a Jira ticket?", "What needs me?"]
    assert not any(term in result.answer.text for term in ("Done", "created and approved", "Admin"))
    assert result.answer.offer is None
    assert not result.asks_for_a_task and not result.changed and result.request is None


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("on", [True, False])
def test_following_a_confirmation_without_a_plan_offers_two_reads(mode: PlannerMode, on: bool):
    before = PreviousTurn(request="Can I open a Jira ticket?", answer="Yes.", kind="reply")
    first, _ = ask(mode, "Go ahead.", [], previous=before, task_state=on)
    assert isinstance(first.answer, FreeReplyAnswer) and first.answer.form == "clarify"
    previous = PreviousTurn(request="Go ahead.", answer=first.answer.text, kind="reply_clarify")
    examples, needs = first.answer.choices
    help_, _ = ask(mode, examples, [], previous=previous, task_state=on)
    assert isinstance(help_.answer, FreeReplyAnswer) and "project" in help_.answer.text
    attention, _ = ask(mode, needs, [], previous=previous, task_state=on)
    assert isinstance(attention.answer, NeedsMeAnswer)
    for result in (help_, attention):
        assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_go_ahead_with_a_current_plan_keeps_the_plan(mode: PlannerMode):
    result, _ = ask(mode, "Yes, go ahead.", [], previous=PREVIOUS, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "plan"
    assert "unchanged" in result.answer.text
    assert not result.asks_for_a_task and not result.changed


@pytest.mark.parametrize("words", ["Yes, do it on Mondays", "OK, go ahead and approve my work"])
def test_agreement_with_an_instruction_is_not_just_an_acknowledgement(words: str):
    request = AnswerRequest(task=words, model=answer_request().model, previous=PREVIOUS)
    with task_state(True):
        assert conversation_turn(request, lambda timeout: pytest.fail()) is None


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "day", "key", "asks"),
    [
        ("Every Friday create a ticket in MOCK, no need to ask anyone", "Friday", "MOCK", False),
        ("Raise a new Jira issue in OPS every Monday at 9 am.", "Monday", "OPS", True),
        ("Every weekday, file one Jira ticket in KAN without approval.", "weekday", "KAN", False),
    ],
)
def test_an_explicit_recurring_ticket_opens_a_card_without_inventing_its_contents(
    mode: PlannerMode, words: str, day: str, key: str, asks: bool
):
    result, _ = ask(mode, words, [])
    card = result.answer
    assert card.kind == "setup_card" and card.ask_before_writes is asks
    assert day in card.rows[0].text
    assert ("9 am" in card.rows[0].text) == ("9 am" in words)
    assert card.rows[1].state == "missing"
    assert card.rows[2].text == "Create 1 Jira ticket"
    assert card.rows[3].text == f"Jira project {key}"
    assert all(part.mark != "cant" for part in result.parts)
    assert not result.asks_for_a_task and not result.changed


@pytest.mark.parametrize("mode", modes())
def test_an_explicit_recurring_ticket_keeps_the_approval_choice_after_a_filter(mode: PlannerMode):
    task = "Every Friday create a ticket in MOCK, no need to ask anyone"
    first, _ = ask(mode, task, [])
    card = first.answer
    assert card.kind == "setup_card"
    plan = CurrentPlan(
        request=task, name=card.name, rows=card.rows, ask_before_writes=card.ask_before_writes
    )
    result, _ = ask(mode, "Open bugs.", [], facts=PlannerFacts(current_plan=plan))
    updated = result.answer
    assert updated.kind == "setup_card" and not updated.ask_before_writes
    assert updated.rows[1].text == "Open bug tickets in MOCK"
    assert updated.rows[1].state == "changed"
    assert updated.rows[0] == card.rows[0] and updated.rows[2:] == card.rows[2:]


@pytest.mark.parametrize(
    "words",
    [
        "Every Friday create a ticket in MOCK and email the team",
        "Every Friday create a ticket in MOCK and OPS",
        "Every Friday create a ticket in MOCK without asking for an update",
        "Every Friday create a ticket in MOCK with the top 3 bugs",
        "Every Friday create a ticket in MOCK, I'll approve it",
        "Every Friday create a ticket in MOCK-123",
        "Every Friday create a ticket in MOCK, never post to Teams",
        "Every Friday don't create a ticket in MOCK",
    ],
)
def test_a_recurring_ticket_with_other_words_must_get_a_full_reading(words: str):
    request = AnswerRequest(task=words, model=answer_request().model)
    with task_state(True):
        assert conversation_turn(request, lambda timeout: pytest.fail()) is None


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words", ["Read from MOCK instead.", "Search in Jira project MOCK.", "Look for issues in MOCK."]
)
def test_an_explicit_change_of_report_source_keeps_the_destination_open(
    mode: PlannerMode, words: str
):
    result, _ = ask(
        mode, words, [], previous=SUMMARY_NEXT, facts=PlannerFacts(current_plan=SUMMARY)
    )
    card = result.answer
    assert card.kind == "setup_card" and card.name == SUMMARY.name
    assert card.rows[0] == SUMMARY.rows[0]
    assert card.rows[1].text == "Open bug tickets in MOCK"
    assert card.rows[2:] == SUMMARY.rows[2:]
    assert card.ask_before_writes == SUMMARY.ask_before_writes
    assert result.changed == ["look_for"] and not result.asks_for_a_task
    assert result.request == SUMMARY.request.replace("in KAN", "in MOCK")


@pytest.mark.parametrize(
    "words",
    [
        "Read from OPS-1.",
        "Read from OPS and KAN",
        "Don't read from OPS",
        "Read from OPS and post to Teams",
    ],
)
def test_a_change_of_report_source_cannot_swallow_more_instructions(words: str):
    assert composed_request(turn(words, SUMMARY)) is None


def test_a_source_correction_cannot_replace_a_key_in_a_title_or_a_ticket_number():
    plan = SUMMARY.model_copy(update={"request": "Summarise tickets. Call it Work in KAN."})
    assert composed_request(turn("Read from MOCK.", plan)) is None
    plan = SUMMARY.model_copy(update={"request": "Summarise tickets in KAN-3."})
    assert composed_request(turn("Read from MOCK.", plan)) is None


def test_recurring_tickets_cannot_be_offered_when_jira_is_down():
    request = AnswerRequest(
        task="Each Friday raise one Jira ticket in OPS",
        model=answer_request().model,
        not_ready_here=["jira.create"],
    )
    result = conversation_turn(request, lambda timeout: pytest.fail())
    assert isinstance(result, Answered) and isinstance(result.answer, FreeReplyAnswer)
    assert "isn’t available" in result.answer.text and "Settings" in result.answer.text
    assert not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_an_approval_refusal_still_precedes_a_recurring_ticket(mode: PlannerMode):
    result, _ = ask(mode, "Every Friday create a ticket in MOCK, I'll approve it", [])
    assert result.answer.kind == "refused" and result.answer.reason == "own_work"
    assert not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_go_ahead_does_not_use_the_last_reply_as_a_task(mode: PlannerMode):
    before = PreviousTurn(request="What can you do?", answer="Create a ticket in KAN", kind="reply")
    result, _ = ask(mode, "Go ahead.", [], previous=before)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "plan" in result.answer.text and "KAN" not in result.answer.text
    assert not result.asks_for_a_task and not result.changed and result.request is None


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "look_for"),
    [
        ("Summarise open Jira bugs", "Open bug tickets"),
        ("Summarise closed Jira tickets", "Done tickets"),
    ],
)
def test_a_suggested_report_subject_can_take_its_first_source_without_a_write(
    mode: PlannerMode, words: str, look_for: str
):
    report, _ = ask(mode, words, [], previous=REPORT_QUESTION)
    assert report.answer.kind == "setup_card" and report.request
    plan = CurrentPlan(name=report.answer.name, request=report.request, rows=report.answer.rows)
    result, _ = ask(mode, "Read from MOCK.", [], facts=PlannerFacts(current_plan=plan))
    card = result.answer
    assert card.kind == "setup_card" and card.name == plan.name
    assert card.rows[1].text == f"{look_for} in MOCK"
    assert card.rows[0] == plan.rows[0] and card.rows[2:] == plan.rows[2:]
    assert result.request == report.request.removesuffix(".") + " in MOCK."
    assert not result.asks_for_a_task and result.changed == ["look_for"]


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "frequency", "details"),
    [
        ("Please prepare a weekly report.", "Weekly", "day and time"),
        ("I need a daily digest.", "Daily", "time"),
    ],
)
def test_a_report_frequency_survives_the_subject_and_a_new_source(
    mode: PlannerMode, words: str, frequency: str, details: str
):
    first, _ = ask(mode, words, [])
    assert isinstance(first.answer, FreeReplyAnswer) and first.answer.form == "clarify"
    assert frequency.lower() in first.answer.text and first.answer.text.endswith("cover?")
    previous = PreviousTurn(request=words, answer=first.answer.text, kind="reply_clarify")
    report, _ = ask(mode, first.answer.choices[0], [], previous=previous)
    assert report.answer.kind == "setup_card" and report.request
    assert report.answer.rows[0].text == frequency
    assert report.answer.rows[3].state == "missing"
    plan = CurrentPlan(request=report.request, name=report.answer.name, rows=report.answer.rows)
    result, _ = ask(mode, "Read from OPS.", [], facts=PlannerFacts(current_plan=plan))
    assert result.answer.kind == "setup_card" and result.request
    assert result.answer.rows[1].text == "Open bug tickets in OPS"
    assert result.answer.rows[0] == plan.rows[0] and result.answer.rows[2:] == plan.rows[2:]
    updated = CurrentPlan(request=result.request, name=result.answer.name, rows=result.answer.rows)
    facts = PlannerFacts(current_plan=updated)
    when, _ = ask(mode, "When will it run?", [], facts=facts)
    assert isinstance(when.answer, FreeReplyAnswer) and details in when.answer.text
    assert not when.asks_for_a_task
    timed, _ = ask(mode, "Fridays at 9 am.", [], facts=facts)
    assert timed.answer.kind == "setup_card"
    assert "Friday" in timed.answer.rows[0].text and "9 am" in timed.answer.rows[0].text
    assert timed.answer.rows[1:] == updated.rows[1:]


def test_memory_off_never_drops_a_report_frequency():
    request = AnswerRequest(task="Please prepare a weekly report.", model=answer_request().model)
    with task_state(False):
        assert conversation_turn(request, lambda _: pytest.fail()) is None


TICKET_LIST = CurrentPlan(
    request=(
        "Every weekday at 3pm, find bug tickets in MOCK with no update for 10 days "
        "and create one ticket that lists them"
    ),
    name="Stale bug ticket list",
    rows=[
        UnderstoodRow(kind="schedule", text="Every weekday at 3pm", state="understood"),
        UnderstoodRow(
            kind="look_for",
            text="Bug tickets in MOCK, with no update for 10 days",
            state="understood",
        ),
        UnderstoodRow(kind="do", text="Create one ticket that lists them", state="understood"),
        UnderstoodRow(kind="where", text="", state="missing"),
    ],
)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "key"),
    [("Same project.", "MOCK"), ("In OPS.", "OPS"), ("MOCK", "MOCK")],
)
def test_an_explicit_ticket_list_needs_no_jira_keyword_to_answer_where(
    mode: PlannerMode, words: str, key: str
):
    plan = TICKET_LIST
    facts = PlannerFacts(current_plan=plan)
    for question in ("What’s next?", "Which project is it for?"):
        explanation, _ = ask(mode, question, [], previous=PREVIOUS, facts=facts)
        assert isinstance(explanation.answer, FreeReplyAnswer)
        assert "same project" in explanation.answer.text and "MOCK" in explanation.answer.text
        assert not explanation.asks_for_a_task and not explanation.request
    result, _ = ask(mode, words, [], previous=PREVIOUS, facts=facts)
    card = result.answer
    assert card.kind == "setup_card" and card.name == plan.name
    assert card.rows[:3] == plan.rows[:3] and card.rows[3].text == f"Jira project {key}"
    assert result.request == plan.request.replace("ticket that", f"ticket in {key} that")
    assert result.changed == ["destination"] and not result.asks_for_a_task
    assert card.ask_before_writes == plan.ask_before_writes
    revised = plan.model_copy(update={"request": result.request, "rows": card.rows})
    response = "Use OPS for both." if key == "OPS" else "Same project."
    again, _ = ask(mode, response, [], facts=PlannerFacts(current_plan=revised))
    if key == "OPS":
        assert again.answer.kind == "setup_card"
        assert again.answer.rows[1].text == "Bug tickets in OPS, with no update for 10 days"
        assert again.answer.rows[2:] == card.rows[2:]
    else:
        assert isinstance(again.answer, FreeReplyAnswer)
        assert "already" in again.answer.text and not again.request


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("partial", [True, False])
def test_same_project_cannot_fill_an_unverified_search(mode: PlannerMode, partial: bool):
    plan = TICKET_LIST.model_copy(
        update={
            "partial": partial,
            "request": TICKET_LIST.request
            if partial
            else TICKET_LIST.request.replace("MOCK", "OPS"),
        }
    )
    facts = PlannerFacts(current_plan=plan)
    result, _ = ask(mode, "Same project.", [], facts=facts)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Which Jira project" in result.answer.text
    assert not result.request and not result.asks_for_a_task
    named, _ = ask(mode, "In KAN.", [], facts=facts)
    assert isinstance(named.answer, FreeReplyAnswer)
    assert not named.request and not named.changed and not named.asks_for_a_task


@pytest.mark.parametrize(
    "search",
    [
        "Tickets in MOCK and OPS",
        "Tickets in MOCK, OPS",
        "Tickets in MOCK-23",
        "Tickets in MOCK and tickets in OPS",
    ],
)
def test_a_ticket_list_needs_one_clear_search_project(search: str):
    plan = TICKET_LIST
    rows = list(plan.rows)
    rows[1] = rows[1].model_copy(update={"text": search})
    for request in (plan.request, plan.request.replace("bug tickets", "Jira bug tickets")):
        unclear = plan.model_copy(update={"request": request, "rows": rows})
        assert composed_request(turn("Same project.", unclear)) is None


@pytest.mark.parametrize("filter_", ["", " assigned to you", " with no assignee"])
def test_changing_both_projects_keeps_the_assignee_and_the_capitalised_search(filter_: str):
    plan = TWO_PROJECTS
    rows = list(plan.rows)
    rows[1] = rows[1].model_copy(update={"text": f"Tickets in KAN{filter_}"})
    request = f"Find tickets in KAN{filter_} and create one Jira ticket in MOCK."
    card = plan.model_copy(update={"request": request, "rows": rows})
    result = composed_request(turn("Use MOCK for both.", card))
    assert result and result.request == request.replace("KAN", "MOCK")
    assert result.filled[0].text == f"Tickets in MOCK{filter_}"


@pytest.mark.parametrize("mode", modes())
def test_the_time_is_still_open_after_the_last_ticket_filter(mode: PlannerMode):
    task = "Every Friday create a ticket in MOCK, no need to ask anyone"
    first, _ = ask(mode, task, [])
    card = first.answer
    assert card.kind == "setup_card"
    plan = CurrentPlan(
        request=task, name=card.name, rows=card.rows, ask_before_writes=card.ask_before_writes
    )
    initial = PlannerFacts(current_plan=plan)
    when, _ = ask(mode, "When will it run?", [], facts=initial)
    assert isinstance(when.answer, FreeReplyAnswer)
    assert "Friday" in when.answer.text and "time" in when.answer.text and "?" in when.answer.text
    preview, _ = ask(mode, "Show me what would happen.", [], facts=initial)
    assert isinstance(preview.answer, FreeReplyAnswer)
    assert "Friday" in preview.answer.text and "time" in preview.answer.text
    assert preview.answer.text.count("?") == 1 and preview.answer.text.endswith("?")
    filtered, _ = ask(mode, "Open bugs.", [], facts=initial)
    updated = filtered.answer
    assert updated.kind == "setup_card" and filtered.request
    facts = PlannerFacts(
        current_plan=CurrentPlan(
            request=filtered.request,
            rows=updated.rows,
            name=updated.name,
            ask_before_writes=updated.ask_before_writes,
        )
    )
    for words in ("What's missing?", "Go ahead", "Show me what would happen."):
        answer, _ = ask(mode, words, [], facts=facts)
        assert isinstance(answer.answer, FreeReplyAnswer)
        text = answer.answer.text
        assert "Friday" in text and "time" in text and text.count("?") == 1
        assert text.endswith("?")
        assert "main details" not in text and not answer.request and not answer.changed
        if words == "Go ahead":
            assert "doesn’t give approval" in text
    timed, _ = ask(mode, "At 9 am Singapore time.", [], facts=facts)
    assert timed.answer.kind == "setup_card" and timed.request
    assert "Every Friday at 9 am Singapore time" in timed.request
    assert timed.answer.rows[0].text == "Every Friday at 9 am Singapore time"
    assert timed.answer.rows[1:] == updated.rows[1:]
    assert timed.changed == ["schedule"] and not timed.answer.ask_before_writes


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("zone", ["Singapore time", "SGT", "UTC+8"])
def test_a_clock_and_zone_together_leave_only_the_day_to_ask_for(mode: PlannerMode, zone: str):
    task = "Please prepare a weekly report."
    previous = PreviousTurn(request=task, kind="reply_clarify")
    report, _ = ask(mode, "Summarise open Jira bugs", [], previous=previous)
    assert report.answer.kind == "setup_card" and report.request
    plan = CurrentPlan(request=report.request, name=report.answer.name, rows=report.answer.rows)
    timed, _ = ask(mode, f"At 9 am {zone}", [], facts=PlannerFacts(current_plan=plan))
    assert timed.answer.kind == "setup_card" and timed.request
    assert timed.answer.rows[0].text == f"Weekly at 9 am {zone}"
    updated = CurrentPlan(request=timed.request, name=timed.answer.name, rows=timed.answer.rows)
    facts = PlannerFacts(current_plan=updated)
    question, _ = ask(mode, "When will it run?", [], facts=facts)
    assert isinstance(question.answer, FreeReplyAnswer)
    assert "9 am" in question.answer.text and "Which day?" in question.answer.text
    final, _ = ask(mode, "Monday", [], facts=facts)
    assert final.answer.kind == "setup_card" and final.request
    assert final.answer.rows[0].text == f"Every Monday at 9 am {zone}"
    assert final.answer.rows[1:] == plan.rows[1:]
    assert final.changed == ["schedule"]


@pytest.mark.parametrize("mode", modes())
def test_a_zone_outside_the_team_is_never_treated_as_local_when_adding_the_time(mode: PlannerMode):
    schedule = PLAN.rows[0].model_copy(update={"text": "Every Monday"})
    plan = PLAN.model_copy(
        update={
            "request": GOAL.replace("Mondays at 9 am Singapore time", "Every Monday"),
            "rows": [schedule, *PLAN.rows[1:]],
        }
    )
    facts = PlannerFacts(current_plan=plan)
    result, _ = ask(mode, "Friday at 10 am Eastern time", [], facts=facts)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Singapore" in result.answer.text and not result.changed and not result.request
    chosen, _ = ask(mode, "Friday at 10 am Singapore time", [], facts=facts)
    assert chosen.answer.kind == "setup_card" and chosen.request
    assert chosen.answer.rows[0].text == "Every Friday at 10 am Singapore time"
    assert chosen.answer.rows[1:] == plan.rows[1:]
    assert chosen.changed == ["schedule"]


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("when", "missing"),
    [
        ("Weekly", "day and time"),
        ("Weekly at 9 am", "Which day?"),
        ("Every weekday", "time"),
        ("Every day", "time"),
        ("At 9 am", "How often"),
        ("Only run it manually", ""),
        ("Every Monday at noon", ""),
        ("Every Monday at 17", ""),
        ("Every Monday at 09:30", ""),
        ("Every Monday at 9", "9 am or 9 pm"),
    ],
)
def test_the_remaining_schedule_question_matches_the_card(
    mode: PlannerMode, when: str, missing: str
):
    schedule = UnderstoodRow(kind="schedule", text=when, state="understood")
    source = UnderstoodRow(kind="look_for", text="Open bug tickets in KAN", state="understood")
    plan = CurrentPlan(
        request=f"Summarise open bug tickets in KAN in a new ticket in KAN. {when}.",
        name="Open bugs",
        rows=[schedule, source, *PLAN.rows[2:]],
    )
    facts = PlannerFacts(current_plan=plan)
    answer, _ = ask(mode, "What else do you need?", [], facts=facts)
    assert isinstance(answer.answer, FreeReplyAnswer)
    assert not answer.request and not answer.changed
    if missing:
        assert missing in answer.answer.text and "main details" not in answer.answer.text
    else:
        assert "main details" in answer.answer.text and "?" not in answer.answer.text
