"""A workflow that can't run is in Needs you for everyone, in one rule: Explain opens for all, and
its page says how to fix it to both roles."""

from typing import Any

from platform_api.builder.home import fix_items
from platform_api.builder.models import UseCaseView, fix_of
from platform_api.builder.planner_facts import needs_you_fact
from platform_api.contracts.home_stories import DAY_ONE
from platform_api.contracts.stories import USE_CASE


def case(**change: Any) -> UseCaseView:
    return USE_CASE.model_copy(
        update={"state": "on", "grade": None, "move_refused": None, **change}
    )


def test_a_version_that_can_t_run_is_for_everyone_because_explain_opens_for_all():
    for operator in (True, False):
        assert fix_of(case(grade="cant_run"), operator) == "cant_run"


def test_a_workflow_that_could_not_move_has_no_button_so_it_is_not_needs_you():
    assert fix_of(case(move_refused="It could not move."), operator=True) is None


def test_a_workflow_that_can_run_does_not():
    assert fix_of(case(grade="can_run"), operator=True) is None
    assert fix_of(case(), operator=True) is None


def test_only_a_workflow_that_is_on_counts():
    assert fix_of(case(state="paused", grade="cant_run"), operator=True) is None
    assert fix_of(case(state="draft", grade="cant_run"), operator=True) is None


def test_home_lists_exactly_the_workflows_the_rule_names():
    stopped = case(use_case_id="uc_a", name="A", grade="cant_run")
    fine = case(use_case_id="uc_c", name="C", grade="can_run")
    unread = case(use_case_id="uc_e", name="E")
    paused = case(use_case_id="uc_d", name="D", state="paused", grade="cant_run")
    views = [stopped, fine, unread, paused]
    assert [(i.use_case_id, i.why) for i in fix_items(views, operator=True)] == [
        ("uc_a", "cant_run")
    ]


def test_the_chat_counts_a_fix_row_as_home_does():
    quiet = needs_you_fact(DAY_ONE)
    fix = case(grade="cant_run")
    home = DAY_ONE.model_copy(update={"fixes": fix_items([fix], operator=True)})
    fact = needs_you_fact(home)
    assert fact.fixes == 1
    assert fact.total == quiet.total + 1
    parts = fact.model_dump(exclude={"total"})
    assert sum(parts.values()) == fact.total, f"every part of the total is named: {parts}"
