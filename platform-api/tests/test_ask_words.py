"""What every page says of an Ask an Approver step with a number of records (ADR 0070, section 5):
the number, that small runs go on with nobody asked, or why the number isn't used. A step with no
number keeps the words it had, which the other tests of these pages hold."""

from collections.abc import Mapping
from copy import deepcopy
from typing import Any, cast

import pytest

from platform_api.builder.ask_words import when_asked
from platform_api.builder.asked_steps import ask_steps
from platform_api.builder.cards import VERSION_CHECKER, plan_for_cards
from platform_api.builder.changes import candidate_of
from platform_api.builder.deploys import AskedWrite, write_words
from platform_api.builder.explain import explain_facts
from platform_api.builder.layout import ABOUT, CREATE_TICKET, lay_out
from platform_api.builder.n8n_draft import approval_steps
from platform_api.builder.versions import changes_between
from platform_api.builder.workflow_report import (
    EachRun,
    block_steps,
    glance,
)
from platform_api.orchestration import sandbox_form
from platform_api.orchestration.n8n_calls import EVERY_TIME, Above, AsksWhen, EveryTime, NotCounted
from tests.test_ask_by_risk import connect, made, press
from tests.test_drafted_layout import laid, release_check
from tests.test_drafted_workflows import Lab, lab
from tests.test_fix_keeps_the_number import numbered
from tests.test_layout import RELEASE_CHECK
from tests.test_two_approvers import approval_of
from tests.test_use_case_plan import asking
from tests.test_workflow_report import (
    HTTP_REQUEST,
    ask_after_a_proposal,
    ask_then,
    ask_without_a_write,
    report_of,
    text,
)

__all__ = ["lab"]

SMALL = "At 20 or fewer, nobody is asked"
UNUSED = "The step’s number isn’t used, because “HTTP Request” can change many records at once"


def above(document: dict[str, Any], number: object = 20) -> dict[str, Any]:
    changed = deepcopy(document)
    for node in changed["nodes"]:
        if node["type"] == "CUSTOM.wabAskForYes":
            node["parameters"]["askAbove"] = number
    return changed


def test_a_write_s_short_words_say_the_number_and_what_small_runs_do():
    """In the sentence itself, so the Approver's summary and its Changes row say it too."""
    report = report_of(above(lay_out(RELEASE_CHECK)))
    said = ", each after approval above 20 records, and at 20 or fewer nobody is asked."
    assert said in text(report.in_short)
    assert said in text(dict(glance(report.when, report.touches))["Changes"])


@pytest.mark.parametrize(
    ("approvers", "who"),
    [
        (1, "It asks an Approver only above 20 records, and waits for approval."),
        (
            2,
            "It asks 2 Approvers only above 20 records, and waits for both to approve, one after "
            "the other.",
        ),
    ],
)
def test_a_step_with_no_write_after_it_says_them_too(approvers: int, who: str):
    said = text(report_of(above(ask_without_a_write(approvers))).in_short)
    assert f"{who} {SMALL}." in said
    assert "on each run" not in said


def test_a_step_after_a_proposal_says_its_number_too():
    said = text(report_of(above(ask_after_a_proposal(1))).in_short)
    assert f"It asks an Approver only above 20 records, and waits for approval. {SMALL}." in said


def test_each_write_says_when_it_waits():
    document = above(lay_out(RELEASE_CHECK))
    report = report_of(document)

    [write] = [a for a in report.approves if isinstance(a.decides, EachRun)]
    [step] = approval_steps(document)

    assert write.words == (
        "Waits for an Approver above 20 records, who decides in the Portal. Nobody who started "
        f"the run or made the workflow can approve it. {SMALL}."
    )
    assert step.words == (
        f"It waits for an Approver above 20 records, before each ticket is made. {SMALL}."
    )


@pytest.mark.parametrize(
    ("approvers", "words"),
    [
        (1, f"waits for an Approver above 20 records. {SMALL}"),
        (2, f"waits for 2 Approvers above 20 records, one after the other. {SMALL}"),
    ],
)
def test_the_deploy_page_tells_the_approver_that_small_runs_ask_nobody(approvers: int, words: str):
    asks = ask_steps(above(asking(lay_out(RELEASE_CHECK), approvers)))
    assert write_words(AskedWrite(CREATE_TICKET, True, approvers=approvers), asks) == words


@pytest.mark.anyio
async def test_the_page_bob_approves_on_reads_the_number_from_the_stored_record(lab: Lab):
    """As the deploy record keeps it, since that is what each run reads at the step."""
    connect(lab)
    words = "Raise a ticket for each release, and ask an Approver only above 20 records"
    asked = await made(lab, numbered(20, release_check()), words=words)
    view = await lab.answer(asked, asked["question"], "carol", choice="20")
    await press(lab, view)

    path = f"/api/v1/deploy-approvals/{await approval_of(lab, view)}"
    page = (await lab.call("bob", "GET", path)).json()

    assert [w["words"] for w in page["writes"]] == [
        f"waits for an Approver above 20 records. {SMALL}"
    ]
    assert (page["asks_above"], page["approvers"]) == (20, 1)
    assert page["asks_note"] == "At 20 or fewer, nobody is asked."
    short = "".join(segment["text"] for segment in page["report"]["in_short"])
    assert "each after approval above 20 records, and at 20 or fewer nobody is asked." in short


def test_the_setting_and_the_run_line_say_the_number():
    document = above(ask_after_a_proposal(1))
    [step] = [s for s in block_steps(document) if s.kind == "approval"]
    labels = [text(s.label) for s in report_of(above(lay_out(RELEASE_CHECK))).settings]

    assert (step.asks_above, step.number_unused) == (20, None)
    assert "Who approves above 20 records" in labels
    assert "Who approves on each run" not in labels


def test_a_number_that_isn_t_used_names_the_block_that_is_why():
    document = above(ask_then(deepcopy(HTTP_REQUEST)))
    [step] = [s for s in block_steps(document) if s.kind == "approval"]
    asks = ask_steps(document)

    [write] = report_of(document, "n8n").approves
    assert ", each after approval." in text(report_of(document, "n8n").in_short)
    assert write.words.endswith(f" {UNUSED}.") and "on each run" in write.words
    assert (step.asks_above, step.number_unused) == (None, f"{UNUSED}.")
    assert write_words(AskedWrite("HTTP Request", True), asks) == (
        f"waits for an Approver on each run. {UNUSED}"
    )


NOT_USED = EveryTime(NotCounted("Delete", "can change many records at once"))


@pytest.mark.parametrize(
    "other", [EVERY_TIME, Above(5), NOT_USED], ids=["each run", "another number", "not used"]
)
def test_steps_that_differ_never_say_that_nobody_is_asked(other: AsksWhen):
    """A run at or under the highest number may still meet the other step, which asks."""
    steps = [Above(20), other]
    when = when_asked(steps, steps)
    assert when.words == "above 20 records"
    assert when.then == " At 20 or fewer, a run may go on with nobody asked."


def test_one_record_is_one_record():
    assert when_asked([Above(1)], [Above(1)]).words == "above 1 record"


def test_an_agent_s_write_says_small_runs_write_with_no_approval():
    when = when_asked([Above(20)], [Above(20)])
    _, ask, write = plan_for_cards([VERSION_CHECKER], 1, when)
    assert (ask.asks_above, ask.description.endswith(f" {SMALL}.")) == (20, True)
    assert write.description.endswith(
        ", written after approval above 20 records, and at 20 or fewer nobody is asked."
    )


ASKED_BEFORE = {
    "no_yes_before_write": "An Approver is asked before each ticket is made.",
    "reads_before_the_step": "Each step after an approval takes its data from the items the "
    "Approvers saw.",
}


@pytest.mark.parametrize(
    ("number", "said"),
    [
        (None, ASKED_BEFORE),
        (
            20,
            {
                "no_yes_before_write": "An Approver is asked before each ticket is made when a "
                "run holds more than 20 records.",
                "reads_before_the_step": "Each step after an approval step takes its data from "
                "that step’s own items.",
            },
        ),
    ],
    ids=["on each run", "above a number"],
)
def test_safety_the_checks_it_passed_promise_no_approver_for_a_small_run(
    number: int | None, said: dict[str, str]
):
    passed = report_of(above(lay_out(RELEASE_CHECK), number)).passed
    assert {c.rule: c.words for c in passed if c.rule in ASKED_BEFORE} == said


def test_safety_the_approval_step_s_description_promises_no_approver_for_a_small_run():
    when = when_asked([Above(20)], [Above(20)])
    _, ask, _ = plan_for_cards([VERSION_CHECKER], 1, when)
    assert ask.description == (
        "Above 20 records, an Approver reviews what the agents propose in the Portal before "
        f"anything is written. Teams gets a notice. {SMALL}."
    )


def note_of(document: Mapping[str, Any]) -> str:
    [note] = [n for n in document["nodes"] if n["name"] == ABOUT]
    return note["parameters"]["content"]


ABOVE_ITS_NUMBER = "the run holds more records than the step’s number."


def test_safety_a_draft_s_note_in_n8n_says_the_step_asks_above_its_number():
    assert note_of(laid(numbered(20, release_check()))).endswith(
        "A change to Jira waits for an Approver in the Portal only where an Ask an Approver step "
        f"stands before it and {ABOVE_ITS_NUMBER}"
    )


def test_safety_a_change_that_sets_or_takes_away_a_number_keeps_the_note_true():
    """The Planner's layout says each change waits. A person then sets the number in n8n."""
    live = cast(dict[str, Any], lay_out(RELEASE_CHECK))
    waits = "Each change to Jira waits for an Approver in the Portal before it is made"

    small_runs_go_on = candidate_of(above(sandbox_form(live)), live, {}, "uc1")
    assert note_of(small_runs_go_on).endswith(f"{waits}, when {ABOVE_ITS_NUMBER}")
    assert "Changed the note." not in changes_between(live, small_runs_go_on)

    asks_again = candidate_of(above(small_runs_go_on, 0), small_runs_go_on, {}, "uc1")
    assert note_of(asks_again) == note_of(live)
    assert note_of(live).endswith(f"{waits}.")


def test_safety_a_rewording_must_keep_the_number():
    """The AI model rewords the short words only while each fact stays in its sentence."""
    small = ["20 or fewer", "nobody"]
    writing = [f.together for f in explain_facts(report_of(above(lay_out(RELEASE_CHECK))))]
    asking_only = [f.together for f in explain_facts(report_of(above(ask_without_a_write(1))))]
    assert any(together[-3:] == ["approval above 20 records", *small] for together in writing)
    assert ["above 20 records"] in asking_only and small in asking_only


def test_safety_a_block_s_name_shaped_like_a_key_is_hidden():
    secret = "gh" + "p_" + "a1B2" * 9
    when = when_asked([EveryTime(NotCounted(secret, "can change many records at once"))], [])
    assert secret not in when.then
