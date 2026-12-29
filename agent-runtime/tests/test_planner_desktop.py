"""Paired follow-ups from the Planner desktop review on 6d44d601."""

import pytest

from agent_runtime.contract import (
    Answered,
    AnswerRequest,
    CurrentPlan,
    FreeReplyAnswer,
    NeedsYouFact,
    PlannerFacts,
    PreviousTurn,
)
from agent_runtime.conversation import conversation_turn
from agent_runtime.planner_led import PlannerMode
from agent_runtime.task_state import task_state
from tests.test_conversation import DRAFT, PLAN, SUMMARY, SUMMARY_NEXT, turn
from tests.test_planner_scenarios import ask, modes


@pytest.mark.parametrize("mode", modes())
def test_the_friday_example_accepts_a_time_without_reinterpreting_the_filter(mode: PlannerMode):
    text = "Every Friday, sum up the tickets we closed this week"
    first, _ = ask(mode, text, [])
    card = first.answer
    assert card.kind == "setup_card" and not first.asks_for_a_task
    assert card.rows[1].state == "changed" and "last 7 days" in card.rows[1].text
    assert all(part.mark == "will_do" for part in first.parts)
    plan = CurrentPlan(name=card.name, rows=card.rows, request=first.request or text)
    result, _ = ask(mode, "At 4 pm Singapore time.", [], facts=PlannerFacts(current_plan=plan))
    assert result.answer.kind == "setup_card" and result.request
    assert "4 pm" in result.answer.rows[0].text and result.answer.rows[1:] == plan.rows[1:]
    changed = plan.model_copy(update={"request": result.request, "rows": result.answer.rows})
    answer, _ = ask(
        mode, "Where will I see the summary?", [], facts=PlannerFacts(current_plan=changed)
    )
    assert answer.answer.kind == "reply" and "Jira ticket" in answer.answer.text
    assert not answer.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_what_the_draft_reads_or_sends_uses_the_current_checker_report(mode: PlannerMode):
    effects = "Reads nothing and posts nothing. Can create Jira tickets in MOCK. Nothing else."
    draft = DRAFT.model_copy(update={"checked_effects": effects})
    for words in ("What will this read?", "What will it send, and to whom?"):
        result, _ = ask(mode, words, [], facts=PlannerFacts(open_draft=draft))
        assert result.answer.kind == "question"
        assert result.answer.text == effects


@pytest.mark.parametrize("mode", modes())
def test_draft_recap_and_missing_steps_explain_its_checks_in_place(mode: PlannerMode):
    effects = "Reads nothing and posts nothing. Can create Jira tickets in MOCK. Nothing else."
    draft = DRAFT.model_copy(
        update={
            "state": "Draft",
            "checked_effects": effects,
            "what_it_does": "Every Monday at 9:00, it runs.",
            "approval": "One Approver must sign off before it goes live.",
        }
    )
    facts = PlannerFacts(open_draft=draft)
    recap, _ = ask(mode, "Can you recap this draft?", [], facts=facts)
    assert recap.answer.kind == "question"
    assert "isn’t live" in recap.answer.text and "Monday at 9:00" in recap.answer.text
    assert effects in recap.answer.text and "it runs" not in recap.answer.text
    step, _ = ask(mode, "What are we still missing?", [], facts=facts)
    assert step.answer.kind == "question"
    assert "no unanswered" in step.answer.text and draft.approval in step.answer.text


def test_an_unavailable_jira_write_is_not_offered_as_a_destination():
    request = turn("Send it to Teams.", SUMMARY).model_copy(
        update={"not_ready_here": ["jira.create"]}
    )
    with task_state(True):
        result = conversation_turn(request, lambda timeout: pytest.fail())
    assert isinstance(result, Answered) and isinstance(result.answer, FreeReplyAnswer)
    assert "new Jira ticket" not in result.answer.text
    assert "explain" in result.answer.text


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "Send the summary to Teams.",
        "Please post it in our Teams channel.",
        "Actually, could you email me the result?",
        "Send it there.",
        "Put it in Slack instead.",
    ],
)
def test_delivery_is_a_field_of_this_report(mode: PlannerMode, words: str):
    result, _ = ask(
        mode, words, [], previous=SUMMARY_NEXT, facts=PlannerFacts(current_plan=SUMMARY)
    )
    assert isinstance(result.answer, FreeReplyAnswer) and result.answer.context == "plan"
    assert "Jira ticket" in result.answer.text and "9 am" in result.answer.text
    assert not result.asks_for_a_task and not result.request and not result.changed


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "negative"),
    [
        ("Could you just show me the result here? Don’t send anything.", "Don’t send anything"),
        (
            "Actually just show it to me here. Don't create tickets or send any messages.",
            "Don't create tickets or send any messages",
        ),
        ("Don't post anything.", "Don't post anything"),
        ("Don't create a ticket.", "Don't create a ticket"),
    ],
)
def test_preview_exclusion_survives_a_time_change(mode: PlannerMode, words: str, negative: str):
    result, _ = ask(
        mode, words, [], previous=SUMMARY_NEXT, facts=PlannerFacts(current_plan=SUMMARY)
    )
    card = result.answer
    assert card.kind == "setup_card" and not result.asks_for_a_task
    assert card.rows[:3] == SUMMARY.rows[:3]
    assert card.rows[-1].state == "missing" and "here" in (card.rows[-1].note or "")
    assert [c.text for c in card.constraints] == [negative]
    assert card.constraints[0].blocks_delivery
    assert result.request and negative in result.request
    new = SUMMARY.model_copy(
        update={"request": result.request, "rows": card.rows, "restrictions": [negative]}
    )
    moved, _ = ask(mode, "Move it to 10 am.", [], facts=PlannerFacts(current_plan=new))
    assert moved.answer.kind == "setup_card" and "10 am" in moved.answer.rows[0].text
    assert moved.answer.constraints == card.constraints
    assert moved.request and negative in moved.request and "KAN" in moved.request
    refused, _ = ask(
        mode,
        "Put the summary in one new Jira ticket in KAN.",
        [],
        facts=PlannerFacts(current_plan=new),
    )
    assert refused.answer.kind == "reply" and refused.answer.context == "plan"
    assert not refused.asks_for_a_task and not refused.changed


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "No, make that Wednesday instead and keep the time.",
        "Wednesday, same time please.",
        "Let's switch it to Wednesday and leave the time alone.",
        "Keep the same hour, but make it Wednesday.",
    ],
)
def test_a_day_change_retains_the_rest(mode: PlannerMode, words: str):
    result, _ = ask(mode, words, [], facts=PlannerFacts(current_plan=PLAN))
    assert result.answer.kind == "setup_card" and result.changed == ["schedule"]
    assert (
        "Wednesday" in result.answer.rows[0].text
        and "9 am Singapore time" in result.answer.rows[0].text
    )
    assert result.answer.rows[1:] == PLAN.rows[1:]
    assert result.request and all(r in result.request for r in PLAN.restrictions)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "No, move it to Wednesday and keep the 10 am slot.",
        "No, make that Wednesday and delete all the tickets.",
        "Call it one: two. Also delete it.",
    ],
)
def test_an_incomplete_correction_never_becomes_a_task(mode: PlannerMode, words: str):
    result, _ = ask(mode, words, [], facts=PlannerFacts(current_plan=SUMMARY))
    assert result.answer.kind == "reply" and result.answer.context == "plan"
    assert not result.asks_for_a_task and not result.changed


@pytest.mark.parametrize("mode", modes())
def test_punctuation_in_a_title_is_data(mode: PlannerMode):
    name = "TEST - please ignore: Weekly housekeeping"
    result, _ = ask(mode, f"Call it {name}.", [], facts=PlannerFacts(current_plan=SUMMARY))
    assert result.changed == ["title"] and result.answer.kind == "setup_card"
    assert result.answer.name == name and result.answer.rows == SUMMARY.rows
    assert not result.asks_for_a_task
    assert result.request and name in result.request


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "text"),
    [
        ("What happens if no bugs are found?", "no matches"),
        ("And if no issues are returned?", "no matches"),
        ("What are you going to do exactly?", "KAN"),
        ("Could you give me a quick recap?", "KAN"),
        ("Can you remind me what this report is for?", "open bug tickets in KAN"),
        ("What's this report for?", "open bug tickets in KAN"),
        ("Who would see this?", "no notification step"),
        ("Who will receive the summary?", "no notification step"),
    ],
)
def test_question_synonyms_stay_on_the_same_report(mode: PlannerMode, words: str, text: str):
    result, _ = ask(mode, words, [], facts=PlannerFacts(current_plan=SUMMARY))
    assert result.answer.kind == "reply" and result.answer.context == "plan"
    assert text in result.answer.text and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "What have we decided so far?",
        "Can you recap this draft?",
        "Is it live yet?",
        "What are we still missing?",
        "Can I preview this without running it?",
        "What will this read?",
        "What will it send, and to whom?",
        "Why did we go from Jira to GitHub?",
    ],
)
def test_questions_about_the_open_draft_use_its_actual_fields(mode: PlannerMode, words: str):
    draft = DRAFT.model_copy(update={"next_question": "Pick a start time", "schedule": None})
    result, _ = ask(mode, words, [], facts=PlannerFacts(open_draft=draft))
    assert result.answer.kind == "question" and not result.asks_for_a_task
    if "missing" in words:
        assert "Pick a start time" in result.answer.text
    elif "live" in words:
        assert "Waiting for approval" in result.answer.text
    else:
        assert "summarise open issues" in result.answer.text


@pytest.mark.parametrize("mode", modes())
def test_a_discussion_and_a_recommendation_do_not_build_anything(mode: PlannerMode):
    first = (
        "Before we build anything, can we talk through how to handle stale Jira tickets? "
        "Please don't create a draft yet."
    )
    result, _ = ask(mode, first, [])
    assert isinstance(result.answer, FreeReplyAnswer) and not result.asks_for_a_task
    assert "Jira" in result.answer.text and "draft" in result.answer.text
    previous = PreviousTurn(request=first, kind="reply", answer=result.answer.text)
    more, _ = ask(
        mode, "I just want to know my options. What would you recommend?", [], previous=previous
    )
    assert isinstance(more.answer, FreeReplyAnswer) and not more.asks_for_a_task
    assert "ticket" in more.answer.text and "project" in more.answer.text


@pytest.mark.parametrize("mode", modes())
def test_a_plain_jira_example_then_another(mode: PlannerMode):
    one = "Could you give me an example for Jira support?"
    result, _ = ask(
        mode, one, [], previous=PreviousTurn(request="What can you do?", kind="abilities")
    )
    assert result.answer.kind == "reply" and "Jira" in result.answer.text
    next_, _ = ask(
        mode,
        "Can you show me another one?",
        [],
        previous=PreviousTurn(request=one, kind="reply", answer=result.answer.text),
    )
    assert next_.answer.kind == "reply" and "Jira" in next_.answer.text
    assert result.answer.text != next_.answer.text
    assert not result.asks_for_a_task and not next_.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_single_connection_problem_has_specific_read_only_advice(mode: PlannerMode):
    before = PreviousTurn(request="What needs me?", kind="needs_me")
    needs = NeedsYouFact(
        approvals=0,
        confirmations=0,
        stopped=0,
        connections=1,
        addresses=0,
        replies=0,
        declined=0,
        questions=0,
        total=1,
    )
    result, _ = ask(
        mode, "How can I fix that?", [], previous=before, facts=PlannerFacts(needs_you=needs)
    )
    assert result.answer.kind == "reply" and "Connections" in result.answer.text
    assert not result.asks_for_a_task and result.answer.looked_at == ["needs_you"]


@pytest.mark.parametrize(
    "words",
    [
        "Draft a new release check for LangGraph.",
        "List my workflows.",
        "What failed on my last run?",
        "Please summarise my tasks for this month.",
    ],
)
def test_new_or_unrelated_work_still_reaches_its_own_reader(words: str):
    request: AnswerRequest = turn(words, SUMMARY)
    with task_state(True):
        assert conversation_turn(request, lambda timeout: pytest.fail()) is None


def before_reply(mode: PlannerMode, words: str, before: PreviousTurn | None = None) -> PreviousTurn:
    result, _ = ask(mode, words, [], previous=before)
    assert result.answer.kind == "reply" and not result.asks_for_a_task
    assert not result.request
    return PreviousTurn(request=words, kind="reply", answer=result.answer.text)


@pytest.mark.parametrize("mode", modes())
def test_a_support_lead_can_describe_the_problem_before_choosing_a_report(mode: PlannerMode):
    hello = before_reply(mode, "Hey, I'm new here. What could you help me with as a support lead?")
    assert hello.answer and "Jira" in hello.answer
    goal = before_reply(
        mode,
        "I spend every Monday morning chasing open bugs. Can you help me get ahead of that?",
        hello,
    )
    assert goal.answer and "Monday" in goal.answer and "project" in goal.answer
    result, _ = ask(
        mode, "They're in Jira, project MOCK. I want a short digest.", [], previous=goal
    )
    assert result.answer.kind == "setup_card" and result.request
    assert "chasing" not in result.request and "open bugs in MOCK" in result.request
    assert result.answer.rows[0].text == "Every Monday"
    assert result.answer.rows[1].text == "Open bug tickets in MOCK"
    assert result.answer.rows[3].state == "missing"
    plan = CurrentPlan(request=result.request, rows=result.answer.rows, name=result.answer.name)
    timed, _ = ask(
        mode,
        "Every Monday at 9am Singapore time, please.",
        [],
        facts=PlannerFacts(current_plan=plan),
    )
    assert timed.answer.kind == "setup_card" and timed.request
    assert timed.answer.rows[1:] == plan.rows[1:] and "9" in timed.answer.rows[0].text
    assert timed.changed == ["schedule"]
    kept = plan.model_copy(update={"request": timed.request, "rows": timed.answer.rows})
    private, _ = ask(
        mode,
        "Actually just show it to me here. Don't create tickets or send any messages.",
        [],
        facts=PlannerFacts(current_plan=kept),
    )
    assert private.answer.kind == "setup_card" and private.request
    assert private.answer.rows[:3] == timed.answer.rows[:3]
    assert private.answer.rows[3].note and "chat" in private.answer.rows[3].note
    assert private.answer.constraints[0].text == "Don't create tickets or send any messages"


@pytest.mark.parametrize("mode", modes())
def test_narrowing_a_discussion_keeps_it_a_discussion(mode: PlannerMode):
    opening = before_reply(mode, "Can we talk about stale Jira tickets before we build anything?")
    options = before_reply(mode, "What would you recommend?", opening)
    specific = before_reply(
        mode, "Let's narrow it to bugs in MOCK that haven't been updated in 7 days.", options
    )
    assert specific.answer and all(w in specific.answer for w in ("bugs", "MOCK", "7 days"))
    recap = before_reply(mode, "What would it actually do?", specific)
    assert recap.answer and all(w in recap.answer for w in ("MOCK", "7 days", "draft"))


@pytest.mark.parametrize("mode", modes())
def test_exploration_is_about_the_ask_not_always_about_stale_tickets(mode: PlannerMode):
    goal = before_reply(
        mode, "Can we talk through reporting on closed Jira issues? Don't build anything yet."
    )
    assert goal.answer and "closed" in goal.answer and "stale" not in goal.answer
    assert "draft" in goal.answer


@pytest.mark.parametrize("mode", modes())
def test_a_second_ambiguous_reference_asks_which_item(mode: PlannerMode):
    before = PreviousTurn(request="What needs me?", kind="needs_me")
    needs = NeedsYouFact(
        approvals=1,
        confirmations=0,
        stopped=0,
        connections=1,
        addresses=0,
        replies=0,
        declined=0,
        questions=0,
        total=2,
    )
    result, _ = ask(
        mode, "How can I fix that?", [], previous=before, facts=PlannerFacts(needs_you=needs)
    )
    assert result.answer.kind == "reply" and "Which" in result.answer.text
    assert not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_keep_another_example_scoped_to_the_correct_topic(mode: PlannerMode):
    one = before_reply(mode, "Give me a Jira example.")
    two = before_reply(mode, "Another one?", one)
    three = before_reply(mode, "One more example?", two)
    assert three.answer and "Jira" in three.answer
    assert len({one.answer, two.answer, three.answer}) == 3
