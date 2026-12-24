"""A first manual ticket request can keep the person's words even if the reader misses it."""

import pytest

from agent_runtime.composed import different_projects
from agent_runtime.contract import Answered, AnswerRequest, CurrentPlan, PlannerFacts
from agent_runtime.contracts import answer_request
from agent_runtime.conversation import conversation_turn
from agent_runtime.planner_led import PlannerMode
from agent_runtime.task_state import BY_HAND_ROW, TEAMS_NOTICE, task_state
from tests.test_conversation import DRAFT, FACTS, PREVIOUS
from tests.test_planner_scenarios import C02_FIRST, C02_SECOND, ask, modes, previous_of, tool
from tests.test_questions import reading


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("task", "project", "trigger"),
    [
        (C02_FIRST.replace("KAN", "MOCK"), "MOCK", BY_HAND_ROW),
        (
            "Create a Jira ticket in OPS. Run it manually. Ask before creating it. "
            "Never post to Teams.",
            "OPS",
            "Run it manually",
        ),
    ],
)
def test_an_explicit_manual_ticket_and_rename_need_no_model_reading(
    mode: PlannerMode, task: str, project: str, trigger: str
):
    first, chat = ask(
        mode, task, [reading("none", name="Release check")], [tool("set_up_workflow")]
    )
    card = first.answer
    assert card.kind == "setup_card"
    assert card.name == f"{project} ticket"
    assert card.rows[0].text == trigger and card.rows[0].state == "understood"
    assert card.rows[1].state == "missing"
    assert card.rows[2].state == "understood" and card.rows[2].text == "Create 1 Jira ticket"
    assert card.rows[3].text == f"Jira project {project}"
    assert card.ask_before_writes
    assert [c.text for c in card.constraints] == ["Ask before creating it", "Never post to Teams"]
    assert card.constraints[1].note == TEAMS_NOTICE
    assert [part.mark for part in first.parts] == ["will_do"] * 4
    assert not first.asks_for_a_task and not first.changed and not chat.calls

    plan = CurrentPlan(
        request=task,
        name=card.name,
        rows=card.rows,
        restrictions=[c.text for c in card.constraints],
        conflict=any(c.note for c in card.constraints),
        ask_before_writes=card.ask_before_writes,
        approval="always_ask",
    )
    renamed, _ = ask(
        mode,
        C02_SECOND,
        [],
        previous=previous_of(task, first),
        facts=PlannerFacts(current_plan=plan),
    )
    assert renamed.request == f"{task} {C02_SECOND}"
    assert renamed.changed == ["title"] and not renamed.asks_for_a_task
    assert renamed.answer == card.model_copy(update={"name": "Weekly review"})


@pytest.mark.parametrize("mode", modes())
def test_an_explicit_manual_issue_needs_no_invented_content_or_approval_words(mode: PlannerMode):
    result, _ = ask(mode, "Create one Jira issue in project OPS2. Only when I ask.", [])
    card = result.answer
    assert card.kind == "setup_card" and card.ask_before_writes
    assert card.rows[1].state == "missing" and card.rows[3].text == "Jira project OPS2"
    assert not card.constraints and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_the_ticket_source_is_a_question_until_the_person_chooses_one(mode: PlannerMode):
    task = "Create one Jira ticket for MOCK. Manual only."
    first, _ = ask(mode, task, [])
    card = first.answer
    assert card.kind == "setup_card"
    plan = CurrentPlan(request=task, name=card.name, rows=card.rows, ask_before_writes=True)
    facts = PlannerFacts(current_plan=plan)
    for text, expected in [
        ("What else do you need from me?", "Jira search"),
        ("Why do I need to search for tickets?", "standalone"),
        ("No search.", "standalone"),
    ]:
        reply, chat = ask(mode, text, [], facts=facts)
        assert reply.answer.kind == "reply" and reply.answer.context == "plan"
        assert expected in reply.answer.text and not chat.calls
        assert not reply.request and not reply.changed and not reply.asks_for_a_task
    result, chat = ask(mode, "Open bugs in OPS.", [], facts=facts)
    assert result.answer.kind == "setup_card"
    revised = plan.model_copy(update={"rows": result.answer.rows, "request": result.request})
    assert different_projects(revised) == ("OPS", "MOCK")
    assert result.answer.ask_before_writes and not result.asks_for_a_task and not chat.calls


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("trigger", ["On demand", "Run it manually", "By hand", "Manual only"])
def test_manual_questions_do_not_ask_for_a_frequency_or_turn_into_another_draft(
    mode: PlannerMode, trigger: str
):
    task = (
        f"Please draft one new Jira issue for project MOCK. {trigger}. "
        "Ask before creating it. Never post to Teams."
    )
    first, _ = ask(mode, task, [])
    card = first.answer
    assert card.kind == "setup_card"
    plan = CurrentPlan(
        request=task,
        name=card.name,
        rows=card.rows,
        restrictions=[c.text for c in card.constraints],
        conflict=True,
        ask_before_writes=True,
    )
    facts = PlannerFacts(current_plan=plan)
    previous = previous_of(task, first)
    for words, expected in [
        ("When will it run?", "only when you start it"),
        ("What would you do?", "MOCK"),
        ("What else do you need from me?", "Jira search"),
        ("Will you post to Teams?", "notice"),
    ]:
        result, chat = ask(mode, words, [], previous=previous, facts=facts)
        assert result.answer.kind == "reply" and result.answer.context == "plan"
        assert expected in result.answer.text and "How often" not in result.answer.text
        assert not result.request and not result.changed and not result.asks_for_a_task
        assert not chat.calls
        previous = previous_of(words, result)
    renamed, _ = ask(mode, C02_SECOND, [], previous=previous, facts=facts)
    assert renamed.answer == card.model_copy(update={"name": "Weekly review"})


@pytest.mark.parametrize("mode", modes())
def test_teams_question_waits_for_the_missing_search_before_pointing_to_the_box(mode: PlannerMode):
    task = C02_FIRST.replace("KAN", "MOCK")
    first, _ = ask(mode, task, [])
    card = first.answer
    assert card.kind == "setup_card"
    plan = CurrentPlan(
        request=task,
        name=card.name,
        rows=card.rows,
        restrictions=[c.text for c in card.constraints],
        conflict=True,
        ask_before_writes=True,
    )

    def question(current: CurrentPlan, words: str) -> str:
        reply, chat = ask(mode, words, [], facts=PlannerFacts(current_plan=current))
        assert reply.answer.kind == "reply" and reply.answer.context == "plan"
        assert not reply.request and not reply.changed and not chat.calls
        assert "no Teams posts" in reply.answer.text and "Teams notice" in reply.answer.text
        return reply.answer.text

    before = question(plan, "Will you post to Teams?")
    assert "Jira search" in before and "checkbox" not in before
    assert "remove the step" not in (card.constraints[1].note or "").lower()
    preview = question(plan, "What would you do?")
    assert preview.count("Jira search") == 1 and preview.count("?") == 1
    filled, _ = ask(mode, "Open bugs in MOCK.", [], facts=PlannerFacts(current_plan=plan))
    assert filled.answer.kind == "setup_card" and filled.answer.constraints == card.constraints
    ready = plan.model_copy(update={"rows": filled.answer.rows, "request": filled.request})
    after = question(ready, "Will you post to Teams?")
    assert "Teams checkbox" in after and "Jira search" not in after
    for wording in (
        "Will you post to Teams",
        "Will you send anything to Teams?",
        "Would you also post an update in Microsoft Teams",
        "Will it send a notice to Teams?",
    ):
        assert question(plan, wording) == before
        assert question(ready, wording) == after


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("words", ["Will you post to Teams?", "Will you send anything to Teams"])
def test_a_teams_question_with_no_current_plan_does_not_start_a_draft(
    mode: PlannerMode, words: str
):
    result, chat = ask(mode, words, [], facts=PlannerFacts())
    assert result.answer.kind == "reply" and result.answer.context is None
    assert "plan" in result.answer.text
    assert not chat.calls and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_one_ticket_is_not_a_rejected_schedule_when_it_runs_on_demand(mode: PlannerMode):
    result, _ = ask(mode, "Create one Jira ticket for KAN. On demand.", [])
    assert result.answer.kind == "setup_card" and result.answer.rows[0].text == "On demand"
    assert [(part.text, part.mark) for part in result.parts] == [
        ("Create one Jira ticket for KAN", "will_do"),
        ("On demand", "will_do"),
    ]


@pytest.mark.parametrize("mode", modes())
def test_self_approval_is_still_refused_before_manual_intake(mode: PlannerMode):
    result, _ = ask(mode, "Create one Jira ticket in MOCK. Manual only. I'll approve it.", [])
    assert result.answer.kind == "refused" and result.answer.reason == "own_work"
    assert not result.asks_for_a_task


@pytest.mark.parametrize(
    ("operator", "unavailable", "message"),
    [
        (True, True, "isn’t available"),
        (False, True, "isn’t available"),
        (False, False, "An Operator can"),
    ],
)
def test_manual_setup_needs_a_connection_and_an_operator(
    operator: bool, unavailable: bool, message: str
):
    request = AnswerRequest(
        task=C02_FIRST,
        model=answer_request().model,
        changes_workflows=operator,
        not_ready_here=["jira.create"] if unavailable else [],
    )
    with task_state(True):
        result = conversation_turn(request, lambda _: pytest.fail())
    assert isinstance(result, Answered) and result.answer.kind == "reply"
    assert message in result.answer.text
    assert not result.asks_for_a_task and not result.changed


@pytest.mark.parametrize(
    "words",
    [
        "Create a Jira ticket in MOCK now.",
        "Create a Jira ticket in MOCK. Manual only. Start it now.",
        "Create a Jira ticket in MOCK. Manual only?",
        "Can you create a Jira ticket in MOCK? Manual only.",
        "Create two Jira tickets in MOCK. Manual only.",
        "Create one Jira ticket in MOCK and OPS. Manual only.",
        "Create a Jira ticket in MOCK-1. Manual only.",
        "Create a Jira ticket in ops. Manual only.",
        "Create a Jira ticket in MONDAY. Manual only.",
        "Create a Jira ticket in NOW. Manual only.",
        "Create a Jira ticket in PROJECT. Manual only.",
        "Create a Jira ticket for TOMORROW. Manual only.",
        "Create a Jira ticket for ME. Manual only.",
        "Create a Jira ticket in HERE. Manual only.",
        "Create a Jira ticket in MOCK. Manual only. Run it manually.",
        "Create a Jira ticket in MOCK. Manual only. Ask first. Ask first.",
        "Create a Jira ticket in MOCK. Manual only. Every Friday.",
        "Create a Jira ticket in MOCK. Manual only. Never create a ticket.",
        "Create a Jira ticket in MOCK. Manual only. Skip approval.",
        "Create a Jira ticket in MOCK. Manual only. Ask before creating it or skip approval.",
        "Create a Jira ticket in MOCK. Manual only. Never post to Teams and email me.",
        "Create a Jira ticket in MOCK. Manual only. Update the other tickets.",
        "Don't create a Jira ticket in MOCK. Manual only.",
    ],
)
def test_incomplete_or_mixed_requests_go_through_the_normal_reader(words: str):
    request = AnswerRequest(task=words, model=answer_request().model)
    with task_state(True):
        assert conversation_turn(request, lambda _: pytest.fail()) is None


def test_manual_intake_is_only_for_an_untouched_chat_with_task_state_enabled():
    request = AnswerRequest(task=C02_FIRST, model=answer_request().model)
    with task_state(False):
        assert conversation_turn(request, lambda _: pytest.fail()) is None
    with task_state(True):
        for changes in (
            {"facts": FACTS},
            {"facts": PlannerFacts(open_draft=DRAFT)},
            {"previous": PREVIOUS},
        ):
            assert (
                conversation_turn(request.model_copy(update=changes), lambda _: pytest.fail())
                is None
            )
