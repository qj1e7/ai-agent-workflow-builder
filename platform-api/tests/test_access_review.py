"""The access review example (DG-ASK, tests/golden/n8n/access_review.json): Microsoft Entra's group
members, filtered to those with no sign-in for 90 days, then Ask an Approver set to 2, then n8n's
own Entra block removes each from the group. The deploy record, the draft card and the gateway
all say the removal waits for 2 Approvers, one after the other."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from platform_api.builder.asked_steps import ask_steps, write_approvers
from platform_api.builder.cards import VERSION_CHECKER, VERSION_CHECKER_ID
from platform_api.builder.deploys import AskedWrite, described_writes, write_words
from platform_api.builder.models import CardApprovalView, CardView
from platform_api.builder.workflow_report import EachRun, SetUp, workflow_report
from platform_api.orchestration import AskStep, GuardedStep, asked_before_writes
from tests.test_workflow_report import TEAM, fastapi

ACCESS_REVIEW = Path(__file__).parent / "golden" / "n8n" / "access_review.json"
ASK = "Ask 2 Approvers"
REMOVE = "Remove from group"
YES, NOTHING_TO_CHANGE = 1, 3

type Doc = dict[str, Any]


def access_review() -> Doc:
    return json.loads(ACCESS_REVIEW.read_text())


def node(document: Doc, name: str) -> dict[str, Any]:
    return next(n for n in document["nodes"] if n["name"] == name)


def asked(document: Doc) -> dict[str, bool]:
    return {w.block: w.asked for w in asked_before_writes(document)}


def test_the_step_asks_two_approvers_before_the_removal_and_names_it_in_plain_words():
    assert ask_steps(access_review()) == {
        ASK: AskStep(
            2,
            (
                GuardedStep(
                    REMOVE, "Could change data in Microsoft Entra", "Microsoft Entra", True
                ),
                GuardedStep("Tell the team", "Tells the team", "Teams", False),
            ),
        )
    }
    assert ask_steps(access_review())[ASK].asks_with_nothing_proposed


def test_the_deploy_record_says_the_removal_waits_for_two_approvers():
    document = access_review()
    assert asked(document) == {"Read group members": False, REMOVE: True}
    assert write_approvers(document)[REMOVE] == 2
    words = write_words(
        AskedWrite(REMOVE, True, (), False, approvers=write_approvers(document)[REMOVE]),
        ask_steps(document),
    )
    assert words == "waits for 2 Approvers on each run, one after the other"


def test_the_deploy_record_says_two_approvers_when_a_card_s_tool_needs_two_and_the_step_one():
    """DG-ASK open point 5: the run's request asks the most the run's cards need or the step
    asks, so the deploy page says the larger count, as the draft card does."""
    two = CardView.model_validate(
        {
            **VERSION_CHECKER.model_dump(),
            "approvals": [CardApprovalView(tool="jira.create_ticket", approvers=2)],
        }
    )
    document = fastapi()
    report = workflow_report(SetUp("planner", document, {VERSION_CHECKER_ID: two}), TEAM)

    [write] = described_writes(document, report)

    assert (write.block, write.approvers) == ("Create ticket", 2)
    assert write_words(write, ask_steps(document)) == (
        "waits for 2 Approvers on each run, one after the other"
    )
    plain = workflow_report(SetUp("planner", document, {VERSION_CHECKER_ID: VERSION_CHECKER}), TEAM)
    assert [w.approvers for w in described_writes(document, plain)] == [1]


def test_the_draft_card_says_the_same_as_the_deploy_record():
    report = workflow_report(SetUp("n8n", access_review(), {}), TEAM)
    [removal] = [a for a in report.approves if a.block.text == REMOVE]
    assert removal.decides == EachRun(2)
    assert removal.words == (
        "Waits for two Approvers on each run, one after the other, who decide in the Portal. "
        "Nobody who started the run or made the workflow can approve it."
    )


def test_safety_a_removal_some_path_reaches_without_the_step_is_not_asked():
    document = access_review()
    document["connections"]["No sign-in for 90 days"]["main"][0].append(
        {"node": REMOVE, "type": "main", "index": 0}
    )
    assert asked(document)[REMOVE] is False
    report = workflow_report(SetUp("n8n", document, {}), TEAM)
    [removal] = [a for a in report.approves if a.block.text == REMOVE]
    assert not isinstance(removal.decides, EachRun)


@pytest.mark.parametrize("exit_", [0, 2, NOTHING_TO_CHANGE], ids=["No answer", "No", "Nothing"])
def test_safety_a_removal_after_any_exit_but_yes_is_not_asked(exit_: int):
    document = access_review()
    outputs: list[list[dict[str, Any]]] = [[], [], [], []]
    outputs[exit_] = [{"node": REMOVE, "type": "main", "index": 0}]
    document["connections"][ASK]["main"] = outputs
    assert asked(document)[REMOVE] is False
    assert REMOVE not in [g.block for g in ask_steps(document)[ASK].guards]


def test_safety_a_turned_off_step_asks_nobody_and_guards_nothing():
    document = access_review()
    node(document, ASK)["disabled"] = True
    assert asked(document)[REMOVE] is False
    assert ask_steps(document) == {}


@pytest.mark.parametrize("count", [2, "2", "={{ 1 }}", 3, True, False, 1.5, None], ids=str)
def test_safety_a_count_the_checker_can_t_read_asks_two_approvers(count: object):
    document = access_review()
    node(document, ASK)["parameters"] = {} if count is None else {"approvers": count}
    expected = 1 if count is None else 2
    assert ask_steps(document)[ASK].approvers == expected


def test_a_step_that_guards_only_our_blocks_still_asks_about_the_members_it_read():
    """Walk 9, major M1: nothing before the step proposes, so it asks about its items on each run
    whatever comes after it."""
    document = deepcopy(access_review())
    document["connections"][ASK]["main"][YES] = [
        {"node": "Tell the team", "type": "main", "index": 0}
    ]
    assert ask_steps(document)[ASK].asks_with_nothing_proposed


def between(document: Doc, source: str, target: str, name: str, node_type: str) -> Doc:
    """A block of n8n's own put on the one link from `source` to `target`."""
    document["nodes"].append(
        {"id": name, "name": name, "type": node_type, "typeVersion": 3.4, "parameters": {}}
    )
    for outputs in document["connections"][source]["main"]:
        for link in outputs:
            if link["node"] == target:
                link["node"] = name
    document["connections"][name] = {"main": [[{"node": target, "type": "main", "index": 0}]]}
    return document


def test_a_block_that_changes_the_items_before_a_change_is_a_next_step_too():
    """The Fable review of DG-ASK, major 2: an Edit Fields between the step and the removal can
    rewrite the items the Approvers saw, so their list names it. One after the last change
    changes nothing the step guards, so it stays out."""
    document = between(access_review(), ASK, REMOVE, "Keep the ids", "n8n-nodes-base.set")
    between(document, REMOVE, "Tell the team", "Shape the message", "n8n-nodes-base.set")
    assert ask_steps(document)[ASK].guards == (
        GuardedStep(REMOVE, "Could change data in Microsoft Entra", "Microsoft Entra", True),
        GuardedStep("Tell the team", "Tells the team", "Teams", False),
        GuardedStep(
            "Keep the ids", "Changes the items before the steps after it use them", None, False
        ),
    )
