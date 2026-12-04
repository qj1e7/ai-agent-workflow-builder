"""A workflow the platform turned off never reads Paused (walk 5, major). Nobody paused it: a
system it uses moved, or someone changed it in n8n. It needs an Operator, whose one next step is
Deploy to live again or Put back, so it is in their Needs you with why, and the Planner's facts
call it turned off. An Approver has no button for it, so it is not in theirs."""

from typing import Any

import pytest

from platform_api.builder.deploys import SystemPlace
from platform_api.builder.home import fix_items
from platform_api.builder.http import UseCaseView
from platform_api.builder.planner_facts import workflows_facts
from tests.test_n8n_lifecycle import made, move
from tests.test_n8n_versions import Versions, changed_in_n8n, lab, v
from tests.test_redeploys import off_for_jira
from tests.test_sweep_takes_off import moving

pytestmark = pytest.mark.anyio

__all__ = ["lab", "moving", "v"]


async def seen_by(v: Versions, user: str, use_case_id: str) -> list[dict[str, Any]]:
    one = (await v.call(user, "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    every = (await v.call(user, "GET", "/api/v1/use-cases")).json()["use_cases"]
    return [one, *(u for u in every if u["use_case_id"] == use_case_id)]


async def test_one_changed_in_n8n_needs_an_operator_whose_next_step_is_put_back(v: Versions):
    use_case_id, _, _ = await changed_in_n8n(v)

    for view in await seen_by(v, "alice", use_case_id):
        assert (view["state"], view["turned_off"]) == ("changed_outside", "changed_in_n8n")
        assert view["needs_you"] == "fix", "an Operator has Put back to press"
    for view in await seen_by(v, "bob", use_case_id):
        assert view["needs_you"] is None, "an Approver has nothing to press"

    view = UseCaseView.model_validate(await v.view(use_case_id))
    assert [(i.use_case_id, i.why) for i in fix_items([view], operator=True)] == [
        (use_case_id, "changed_in_n8n")
    ]
    assert fix_items([view], operator=False) == []
    [fact] = workflows_facts([view], "").workflows or []
    assert fact.state == "turned_off", "the Planner never calls it paused"


async def test_one_off_for_a_moved_system_needs_an_operator_whose_next_step_is_deploy_again(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)

    for view in await seen_by(v, "alice", use_case_id):
        assert (view["state"], view["turned_off"]) == ("changed_outside", "system_moved")
        assert view["needs_you"] == "fix"
    for view in await seen_by(v, "bob", use_case_id):
        assert view["needs_you"] is None

    view = UseCaseView.model_validate(await v.view(use_case_id))
    assert [i.why for i in fix_items([view], operator=True)] == ["system_moved"]


async def test_a_workflow_that_is_on_or_paused_by_a_person_is_not_turned_off(v: Versions):
    use_case_id, _ = await made(v.own, on=True)
    assert (await v.view(use_case_id))["turned_off"] is None
    assert (await move(v.own, "pause", use_case_id)).status_code == 200

    view = await v.view(use_case_id)

    assert (view["state"], view["turned_off"], view["needs_you"]) == ("paused", None, None)
    [fact] = workflows_facts([UseCaseView.model_validate(view)], "").workflows or []
    assert fact.state == "paused"


async def test_one_turned_off_no_longer_says_how_it_went_live(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """Walk 5, I-05: "Approved by Bob, and deployed to live." beside "Jira's address or account
    changed." The version in use is not live while it is off, so the view says nothing of it."""
    v, held = moving
    use_case_id, _ = await made(v.own, on=True)
    assert (await v.view(use_case_id))["went_live"] is not None
    held["Jira"] = SystemPlace("Jira", "https://elsewhere.example.test", held["Jira"].account)
    assert v.builder.sweep is not None
    await v.builder.sweep.sweep()

    for view in await seen_by(v, "alice", use_case_id):
        assert (view["state"], view["went_live"]) == ("changed_outside", None)
