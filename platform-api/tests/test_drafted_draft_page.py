"""A drafted workflow whose deploy's test run failed stays a draft workflow (walk 5, M3-01). Its
page must offer the drafted workflow's own Deploy to live, so the workflow names the drafted
workflow it was set up from while it is a draft. A Planner layout has none, and its page asks
GET /api/v1/use-cases/{id}/deploy instead."""

from typing import Any, cast

import pytest

from platform_api.builder.deploys import TEST_FAILED, Passed, Stop, never_live
from platform_api.builder.service import Builder
from tests.support import CAROL
from tests.test_drafted_workflows import Lab, lab

pytestmark = pytest.mark.anyio

__all__ = ["lab"]


def builder(lab: Lab) -> Builder:
    return Builder(lab.db, cast(Any, None), cast(Any, None), "http://localhost:8000")


async def test_a_draft_whose_deploy_test_failed_names_the_drafted_workflow_that_deploys_it(
    lab: Lab,
):
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    await lab.deployed(view, user="carol")
    [use_case] = await lab.use_cases()

    shown = await builder(lab).get_use_case(use_case["use_case_id"], CAROL)

    assert shown is not None
    assert (shown.state, shown.drafted_id) == ("draft", view["drafted_id"])
    [listed] = (await builder(lab).list_use_cases(CAROL)).use_cases
    assert listed.drafted_id == view["drafted_id"]


async def test_a_draft_that_never_was_live_does_not_say_the_workflow_stays_as_it_was(lab: Lab):
    """W16h B5: a new workflow has nothing to stay as. The sentence stays for a workflow that was
    live (a fix, a change, a deploy again)."""
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    set_up = await lab.deployed(view, user="carol")

    mine = await lab.mine(set_up["drafted_id"])

    assert mine["deploy"]["words"] == "The test run stopped, so it never went live."
    assert never_live(TEST_FAILED) == "The test run stopped, so it never went live."
    assert never_live("It never went live. The workflow stays as it was. Press again.") == (
        "It never went live. Press again."
    )


CHANGED_SINCE_SET_UP = (
    "It changed after it was set up, so it can’t go live as it is. Delete it and draft it again."
)


async def test_a_draft_changed_after_it_was_set_up_offers_no_deploy_it_can_t_finish(lab: Lab):
    """Walk 5 review, m7: the draft's page draws the version it was set up from, and its Deploy
    to live presses the drafted workflow's newest revision. An answer on the card after the
    failed test made a newer one, which the move can't put live: the press asked an Approver to
    approve what the page didn't show, then failed. It waits, before anyone is asked."""
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    set_up = await lab.deployed(view, user="carol")

    await lab.answer(set_up, "approvers", choice="2 Approvers, one after the other")
    answered = await lab.mine(set_up["drafted_id"])

    assert answered["revision"] == set_up["revision"] + 1
    assert (answered["can_deploy"], answered["why_not_deploy"]) == (False, CHANGED_SINCE_SET_UP)
    asked = len(lab.channel.posted)
    pressed = await lab.deploy(answered["drafted_id"], answered["revision"])
    assert (pressed.status_code, pressed.json()["detail"]) == (409, CHANGED_SINCE_SET_UP)
    await lab.work()
    assert len(lab.channel.posted) == asked


NOT_AS_DRAWN = "It changed after you looked at it. Look again before you deploy it."


async def test_the_draft_s_page_deploys_only_the_version_it_drew(lab: Lab):
    """Walk 5 review, m7: the draft's page names the version it drew with its Deploy to live, so
    a press that would put any other live is refused before anyone is asked."""
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    set_up = await lab.deployed(view, user="carol")
    [use_case] = await lab.use_cases()
    drawn = await builder(lab).get_use_case(use_case["use_case_id"], CAROL)
    assert drawn is not None
    path = f"/api/v1/drafted-workflows/{set_up['drafted_id']}/deploy"

    other = await lab.call("carol", "POST", path, {"revision": 2, "digest": "0" * 64})

    assert (other.status_code, other.json()["detail"]) == (409, NOT_AS_DRAWN)
    lab.trials.answer = Passed()
    pressed = await lab.call("carol", "POST", path, {"revision": 2, "digest": drawn.digest})
    assert pressed.status_code == 200, pressed.text
