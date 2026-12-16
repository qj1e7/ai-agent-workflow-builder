"""A fix never makes an Ask an Approver step ask on fewer runs (ADR 0070, section 5): raising its
number of records, giving it one, or making a number count that didn't, is asking fewer Approvers.
A step a person chose stays binding (ADR 0061)."""

from typing import Any

import pytest

from platform_api.builder.drafted_settings import APPROVERS, asking, settings_of
from platform_api.builder.drafted_views import FixApproversView
from platform_api.builder.fixes import approvers_between, approvers_kept
from platform_api.orchestration import WorkflowPlan
from platform_api.orchestration.agents import PlanBlock, PlanWire
from tests.test_drafted_layout import block, release_check, wire
from tests.test_drafted_settings import FACTS

ASK = "Ask for a yes"


def numbered(number: object, plan: WorkflowPlan | None = None, **more: Any) -> WorkflowPlan:
    plan = plan or release_check()
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, "askAbove": number, **more}})
        if b.name == ASK
        else b
        for b in plan.blocks
    ]
    return plan.model_copy(update={"blocks": blocks})


@pytest.mark.parametrize(
    ("was", "now"),
    [(20, 21), (20, 100), (None, 20), (0, 1), ("={{ $json.many }}", 20)],
)
def test_safety_a_fix_that_raises_or_adds_a_number_asks_fewer(was: object, now: object):
    before, after = numbered(was), numbered(now)
    assert not approvers_kept(before, after, {})
    [row] = approvers_between(before, after, {}, {})
    assert (row.before, row.after, row.above_after) == (1, 1, now)


@pytest.mark.parametrize(("was", "now"), [(20, 20), (20, 5), (20, None), (20, "={{ 50 }}")])
def test_a_fix_that_keeps_lowers_or_takes_away_a_number_asks_as_often(was: object, now: object):
    before, after = numbered(was), numbered(now)
    assert approvers_kept(before, after, {})
    assert approvers_between(before, after, {}, {}) == []


def test_safety_two_approvers_and_a_higher_number_still_asks_fewer():
    """More Approvers never make up for fewer runs that ask them."""
    before, after = numbered(20), numbered(50, approvers=2)
    assert not approvers_kept(before, after, {})
    assert approvers_between(before, after, {}, {}) == [
        FixApproversView(step=ASK, before=1, after=2, above_before=20, above_after=50)
    ]


def updates(key: str, number: int = 20) -> WorkflowPlan:
    """The step's Yes exit leads to n8n's own update of the ticket the key names."""
    plan = numbered(number)
    update = PlanBlock.model_validate(
        block("Update it", "n8n-nodes-base.jira", 1, operation="update", issueKey=key)
    )
    to_it = PlanWire.model_validate(wire(ASK, "Update it", "Yes", 1))
    return plan.model_copy(
        update={
            "blocks": [*(b for b in plan.blocks if b.name != "Make the ticket"), update],
            "wires": [
                *(w for w in plan.wires if w.to_block != "Make the ticket"),
                to_it,
            ],
        }
    )


def test_safety_a_fix_to_another_block_can_t_make_a_number_count():
    """The number wasn't used, since code can't check an id put together from two fields, so each
    run asked. The fix reads the id from one field, and the step would ask only above 20."""
    before, after = updates("={{ $json.project + $json.number }}"), updates("={{ $json.key }}")
    assert not approvers_kept(before, after, {})
    [row] = approvers_between(before, after, {}, {})
    assert (row.above_before, row.above_after) == (None, 20)
    assert approvers_kept(after, before, {})


def test_safety_raising_a_number_that_isn_t_used_is_refused_too():
    """Nothing says it stays unused in the next version."""
    key = "={{ $json.project + $json.number }}"
    assert not approvers_kept(updates(key), updates(key, 50), {})


def test_a_draft_s_question_never_says_each_run_for_a_step_with_a_number():
    def asked(plan: WorkflowPlan) -> tuple[str, str]:
        [setting] = [s for s in settings_of(plan, {}) if s.id == APPROVERS]
        return setting.label, asking(setting, FACTS).words

    assert asked(numbered(20)) == ("Who approves", "Who approves “Make the ticket”?")
    assert asked(release_check()) == (
        "Who approves on each run",
        "Who approves “Make the ticket” on each run?",
    )
