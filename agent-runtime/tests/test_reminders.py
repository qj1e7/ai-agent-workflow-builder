"""The card and the full drafter agree on a recurring Jira reminder. No live runs."""

import pytest

from agent_runtime.catalogue import load
from agent_runtime.contract import Answered, CurrentPlan, PlannerFacts
from agent_runtime.planner_led import PlannerMode
from agent_runtime.workflow_drafter import draft_workflow
from tests.test_planner_scenarios import ask, modes
from tests.test_workflow_drafter import CATALOGUE, request


def plan_after(mode: PlannerMode, text: str, plan: CurrentPlan | None = None) -> CurrentPlan:
    result, _ = ask(mode, text, [], facts=PlannerFacts(current_plan=plan))
    answer = result.answer
    assert answer.kind == "setup_card" and not result.asks_for_a_task
    assert not plan or result.request
    assert all(p.mark == "will_do" for p in result.parts)
    return CurrentPlan(
        request=result.request or text,
        name=answer.name,
        rows=answer.rows,
        ticket=answer.ticket,
        ask_before_writes=answer.ask_before_writes,
        approval="always_ask",
    )


def said(mode: PlannerMode, text: str, plan: CurrentPlan) -> Answered:
    result, _ = ask(mode, text, [], facts=PlannerFacts(current_plan=plan))
    assert result.answer.kind == "reply" and result.answer.context == "plan"
    assert not result.asks_for_a_task and not result.changed and not result.request
    return result


START = "Every Friday create a ticket in MOCK, no need to ask anyone."


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("place", ["", " in my project"])
def test_an_explicit_reminder_waits_for_a_project_instead_of_inventing_a_search(
    mode: PlannerMode, place: str
):
    first = plan_after(
        mode,
        f"Every Friday at 9 am, create a Jira reminder ticket{place} called Weekly housekeeping.",
    )
    assert first.ticket and first.ticket.reminder and first.ticket.project is None
    assert first.rows[3].state == "missing" and first.rows[1].text == "No ticket search"
    result = said(mode, "What are we missing?", first)
    assert result.answer.kind == "reply" and "project" in result.answer.text
    ready = plan_after(mode, "MOCK", first)
    assert ready.ticket and ready.ticket.project == "MOCK"
    assert "Jira project MOCK" in ready.request and "Friday at 09:00" in ready.request
    changed = plan_after(mode, "Use OPS instead.", ready)
    assert changed.ticket and changed.ticket.project == "OPS"
    assert "MOCK" not in changed.request and "Weekly housekeeping" in changed.request
    assert changed.rows[3].text == "Jira project OPS"
    assert ready.ask_before_writes and changed.ask_before_writes
    assert not said(mode, "What if I switched to IT?", ready).asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_a_reminder_can_name_a_missing_project_in_a_sentence(mode: PlannerMode):
    first = plan_after(
        mode, "Every Friday at 9 am, create a Jira reminder ticket called Weekly housekeeping."
    )
    for unsure in ("WHO?", "JIRA"):
        assert not said(mode, unsure, first).changed
    when = said(mode, "WHEN?", first)
    assert when.answer.kind == "reply" and "Friday at 9 am" in when.answer.text
    ready = plan_after(mode, "Just a reminder ticket in MOCK.", first)
    assert ready.ticket and ready.ticket.project == "MOCK"
    assert ready.rows[3].text == "Jira project MOCK"
    assert "Friday at 09:00" in ready.request and "Weekly housekeeping" in ready.request
    assert ready.ask_before_writes
    different = said(mode, "A reminder in OPS.", ready)
    assert different.answer.kind == "reply" and "MOCK or OPS" in different.answer.text


@pytest.mark.parametrize("mode", modes())
def test_a_reminder_with_a_title_keeps_a_separate_no_step_clause(mode: PlannerMode):
    ready = plan_after(
        mode,
        "Every Friday at 9 am, create a reminder ticket in MOCK "
        "called Weekly housekeeping, no need to ask anyone.",
    )
    assert ready.ticket and ready.ticket.title == "Weekly housekeeping"
    assert not ready.ask_before_writes
    assert ready.request.endswith("No need to ask anyone.")


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("name", "choice"),
    [
        (
            "Weekly housekeeping",
            "I don't want a search. Just create one reminder ticket every Friday "
            "called Weekly housekeeping.",
        ),
        (
            "TEST - please ignore: Weekly housekeeping",
            "Why do I need to search for tickets? I just want a new reminder every Friday.",
        ),
    ],
)
def test_choice_of_one_reminder_keeps_time_title_and_approval(
    mode: PlannerMode, name: str, choice: str
):
    initial = plan_after(mode, START)
    assert initial.ticket and not initial.ticket.reminder
    assert not initial.ticket.has_time and not initial.ask_before_writes
    for words in ("Yes, do it.", "What's missing?"):
        result = said(mode, words, initial)
        assert result.answer.kind == "reply" and "Which tickets" not in result.answer.text
    timed = plan_after(mode, "At 9 am Singapore time.", initial)
    assert timed.ticket and timed.ticket.has_time and not timed.ticket.title
    named = plan_after(mode, f"Call it {name}.", timed)
    assert named.ticket and named.ticket.title == name
    ready = plan_after(mode, choice, named)
    assert ready.ticket and ready.ticket.reminder and ready.ticket.title == name
    assert ready.ticket.project == "MOCK" and ready.ticket.has_time and not ready.ask_before_writes
    assert ready.rows[0] == timed.rows[0] and ready.rows[3] == initial.rows[3]
    assert all(row.state == "understood" for row in ready.rows)
    recap = said(mode, "What have we decided so far?", ready)
    assert recap.answer.kind == "reply"
    assert all(s in recap.answer.text for s in (name, "MOCK", "Friday", "9", "search"))
    assert "look for" not in recap.answer.text
    sign = said(mode, "Who signs it off?", ready)
    assert (
        sign.answer.kind == "reply"
        and "goes live" in sign.answer.text
        and "no separate" in sign.answer.text
    )
    checked = draft_workflow(
        request(ready.request), lambda t: pytest.fail("unexpected model call"), load(CATALOGUE)
    )
    assert checked.status == "drafted" and checked.turns == 0
    assert {s.kind: s.value for s in checked.plan.settings} == {
        "jira_project": "MOCK",
        "run_time": "friday 09:00",
    }
    assert all(s.mark == "filled" for s in checked.plan.settings)
    assert [b.type for b in checked.plan.blocks] == [
        "n8n-nodes-base.scheduleTrigger",
        "CUSTOM.wabProposeChange",
        "CUSTOM.wabMakeApprovedChanges",
    ]
    proposal = checked.plan.blocks[1].parameters
    assert proposal["action"] == "jira.create_ticket" and proposal["title"] == name
    assert not proposal.get("subject")  # Idempotency within each run, never across all Fridays.


@pytest.mark.parametrize("mode", modes())
def test_an_explicit_reminder_can_be_completed_in_chat_and_changed(mode: PlannerMode):
    first = plan_after(mode, "Create one reminder ticket in MOCK every Friday.")
    assert (
        first.ticket
        and first.ticket.reminder
        and first.ask_before_writes
        and not first.ticket.title
    )
    named = plan_after(mode, "Call it Weekly review.", first)
    when = plan_after(mode, "At 4 pm Singapore time.", named)
    described = plan_after(mode, "Details: Check the support rota.", when)
    ready = plan_after(mode, "No, make that Wednesday instead and keep the time.", described)
    assert (
        ready.ticket
        and ready.ticket.title == "Weekly review"
        and ready.ticket.details == "Check the support rota"
    )
    assert ready.ask_before_writes
    checked = draft_workflow(request(ready.request), lambda t: pytest.fail(), load(CATALOGUE))
    assert checked.status == "drafted" and checked.turns == 0
    plan = checked.plan
    assert {s.kind: s.value for s in plan.settings} == {
        "jira_project": "MOCK",
        "run_time": "wednesday 16:00",
    }
    assert plan.blocks[1].parameters["body"] == "Check the support rota"
    assert plan.blocks[2].type == "CUSTOM.wabAskForYes" and plan.wires[2].exit == "Yes"
    assert plan.wires[2].to_block == plan.blocks[3].name
    assert plan.blocks[3].type == "CUSTOM.wabMakeApprovedChanges"


@pytest.mark.parametrize("mode", modes())
def test_a_search_reply_still_selects_a_real_search(mode: PlannerMode):
    first = plan_after(mode, START)
    search = plan_after(mode, "Open bugs.", first)
    assert search.ticket is None and search.rows[1].text == "Open bug tickets in MOCK"
    assert not search.ask_before_writes and "open bugs in MOCK" in search.request.lower().replace(
        "mock", "MOCK"
    )


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "I want a reminder in OPS every Friday.",
        "One reminder every Tuesday.",
        "Create a reminder ticket every Friday and email everyone.",
        "I don't want a search. Do not create a reminder ticket.",
        "Why do I need to search for tickets?",
        "What if I create a reminder?",
        "Call it ={{ $json.items }}.",
        "Details: <<run_time>>.",
    ],
)
def test_conflicting_or_unsafe_details_cannot_switch_or_submit_the_card(
    mode: PlannerMode, words: str
):
    opening = plan_after(mode, START)
    result = said(mode, words, opening)
    assert result.answer.kind == "reply" and result.answer.text


@pytest.mark.parametrize("mode", modes())
def test_an_explicit_reminder_with_every_field_can_go_to_the_checked_drafter(mode: PlannerMode):
    full = plan_after(
        mode,
        "Every Friday at 9 am Singapore time, create a reminder ticket in MOCK "
        "called Weekly housekeeping.",
    )
    assert full.ticket and full.ticket.title == "Weekly housekeeping" and full.ticket.reminder
    checked = draft_workflow(request(full.request), lambda t: pytest.fail(), load(CATALOGUE))
    assert checked.status == "drafted" and checked.plan.blocks[2].type == "CUSTOM.wabAskForYes"
