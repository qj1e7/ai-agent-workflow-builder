"""The line a workflow's page, its run line and its sentence draw (UseCaseView.plan) has an Ask an
Approver step only where the version in use has one before each of its writes, as the version's
deploy record keeps them, with the count the step asks (walk 4 of 4 Dec 2026, major 1 and
minor 11). A workflow whose step was removed on the set-up card read "Who approves: Any Approver
but you" and "Writes after approval" though nothing waited for an Approver."""

from copy import deepcopy
from dataclasses import replace
from typing import Any

from platform_api.builder.cards import VERSION_CHECKER
from platform_api.builder.layout import CREATE_TICKET, lay_out, watchlist
from platform_api.builder.models import BlockView
from platform_api.builder.service import use_case_plan
from platform_api.builder.templates import AGENT_CARDS, SOFTWARE_WATCHLIST
from tests.test_layout import RELEASE_CHECK, WATCHLIST

ASK = "Ask an Approver"
NO_ANSWER, YES = 0, 1


def line(plan: list[BlockView]) -> list[tuple[str, int | None]]:
    return [(block.kind, block.approvers) for block in plan]


def asking(document: dict[str, Any], approvers: int) -> dict[str, Any]:
    changed = deepcopy(document)
    for node in changed["nodes"]:
        if node["name"] == ASK:
            node["parameters"]["approvers"] = approvers
    return changed


def wired_to_no_answer(document: dict[str, Any]) -> dict[str, Any]:
    """The walk's version 2: the write hangs off the step's No answer exit, so no path to it
    passes a yes."""
    changed = deepcopy(document)
    exits = changed["connections"][ASK]["main"]
    exits[NO_ANSWER], exits[YES] = exits[YES], []
    return changed


def test_a_planner_layout_whose_step_was_removed_draws_no_step():
    removed = lay_out(replace(RELEASE_CHECK, ask_before_writes=False))

    plan = use_case_plan(AGENT_CARDS, [VERSION_CHECKER], removed)

    assert [block.kind for block in plan] == ["agent", "write_action"]
    assert "after approval" not in plan[-1].description


def test_a_planner_layout_that_keeps_its_step_draws_it_with_the_count_it_asks():
    kept = lay_out(RELEASE_CHECK)

    assert line(use_case_plan(AGENT_CARDS, [VERSION_CHECKER], kept)) == [
        ("agent", None),
        ("approval", 1),
        ("write_action", None),
    ]
    assert line(use_case_plan(AGENT_CARDS, [VERSION_CHECKER], asking(kept, 2)))[1] == (
        "approval",
        2,
    )


def test_a_step_no_path_leaves_by_its_yes_before_the_write_is_no_step_on_the_line():
    wired = wired_to_no_answer(asking(lay_out(RELEASE_CHECK), 2))
    assert CREATE_TICKET in wired["connections"][ASK]["main"][NO_ANSWER][0]["node"]

    assert [b.kind for b in use_case_plan(AGENT_CARDS, [VERSION_CHECKER], wired)] == [
        "agent",
        "write_action",
    ]


def test_a_workflow_on_the_shared_run_workflow_keeps_the_step_its_run_always_asks():
    assert line(use_case_plan(AGENT_CARDS, [VERSION_CHECKER], None)) == [
        ("agent", None),
        ("approval", 1),
        ("write_action", None),
    ]


def test_the_watchlist_draws_its_step_only_while_its_version_has_one():
    laid = watchlist(WATCHLIST)
    assert [b.kind for b in use_case_plan(SOFTWARE_WATCHLIST, [], laid)] == [
        "agent",
        "approval",
        "write_action",
    ]
    without = wired_to_no_answer(laid)
    assert [b.kind for b in use_case_plan(SOFTWARE_WATCHLIST, [], without)] == [
        "agent",
        "write_action",
    ]


def test_a_version_the_checker_can_t_read_draws_no_step():
    assert [b.kind for b in use_case_plan(AGENT_CARDS, [VERSION_CHECKER], {})] == [
        "agent",
        "write_action",
    ]
