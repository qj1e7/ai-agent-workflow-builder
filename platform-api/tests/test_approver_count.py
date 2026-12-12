"""Wherever code says who approves each run, it says how many Approvers the Ask an Approver step
asks (walk 4 of 4 Dec 2026, minor 11). A change's page read "Who approves on each run: Any
Approver, Not changed" for a step set to 2, and a draft's step row read "It waits for an
Approver" for one."""

from copy import deepcopy
from dataclasses import replace
from typing import Any

from platform_api.builder.cards import VERSION_CHECKER, VERSION_CHECKER_ID
from platform_api.builder.layout import CREATE_TICKET, lay_out
from platform_api.builder.n8n_draft import approval_steps
from platform_api.builder.workflow_report import Quoted, SetUp, workflow_report
from tests.test_layout import RELEASE_CHECK
from tests.test_use_case_plan import asking, wired_to_no_answer
from tests.test_workflow_report import TEAM

WHO = ("Who approves on each run",)


def who(document: dict[str, object]) -> object:
    report = workflow_report(SetUp("n8n", document, {VERSION_CHECKER_ID: VERSION_CHECKER}), TEAM)
    [setting] = [s for s in report.settings if s.label == WHO]
    return setting.value


def test_the_report_says_how_many_approvers_the_step_asks():
    assert who(lay_out(RELEASE_CHECK)) == ("Any Approver",)
    assert who(asking(lay_out(RELEASE_CHECK), 2)) == ("2 Approvers, one after the other",)


def test_the_report_says_nobody_approves_when_no_step_stands_before_the_write():
    nobody = ("Nobody. Nothing waits for an Approver on each run.",)
    assert who(lay_out(replace(RELEASE_CHECK, ask_before_writes=False))) == nobody
    assert who(wired_to_no_answer(asking(lay_out(RELEASE_CHECK), 2))) == nobody


def read(words: object) -> str:
    """The words as a person reads them, a quoted name in quotes."""
    assert isinstance(words, tuple)
    return "".join(f"“{w.text}”" if isinstance(w, Quoted) else str(w) for w in words)


def posting_with_no_ask(document: dict[str, Any]) -> dict[str, Any]:
    """The version with one of n8n's own blocks that changes something, run straight from its
    trigger, so nothing asks before it."""
    changed = deepcopy(document)
    [trigger] = [n["name"] for n in changed["nodes"] if n["type"].endswith("scheduleTrigger")]
    changed["nodes"].append(
        {
            "id": "post-it",
            "name": "Post it",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.2,
            "position": [0, 0],
            "parameters": {"method": "POST", "url": "https://example.com/hook"},
        }
    )
    changed["connections"][trigger]["main"][0].append(
        {"node": "Post it", "type": "main", "index": 0}
    )
    return changed


def test_with_a_change_nobody_approves_the_report_names_the_writes_the_approvers_cover():
    """The Fable review of walk 4's fixes, minor 3: the line read "Any Approver" while n8n's own
    change on the same run waited for nobody."""
    one, two = lay_out(RELEASE_CHECK), asking(lay_out(RELEASE_CHECK), 2)

    assert read(who(posting_with_no_ask(one))) == f"Any Approver, for “{CREATE_TICKET}” only"
    assert read(who(posting_with_no_ask(two))) == (
        f"2 Approvers, one after the other, for “{CREATE_TICKET}” only"
    )


def test_a_draft_s_step_row_says_how_many_approvers_it_waits_for():
    [one] = approval_steps(lay_out(RELEASE_CHECK))
    [two] = approval_steps(asking(lay_out(RELEASE_CHECK), 2))

    assert one.words == "It waits for an Approver on each run, before each ticket is made."
    assert two.words == (
        "It waits for 2 Approvers, one after the other, on each run, before each ticket is made."
    )
