"""A drafted workflow whose deploy's test run failed stays a draft workflow (walk 5, M3-01). Its
page must offer the drafted workflow's own Deploy to live, so the workflow names the drafted
workflow it was set up from while it is a draft. A Planner layout has none, and its page asks
GET /api/v1/use-cases/{id}/deploy instead."""

from typing import Any, cast

import pytest

from platform_api.builder.deploys import TEST_FAILED, Passed, Stop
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


async def test_once_live_it_names_none(lab: Lab):
    lab.trials.answer = Passed()
    view = await lab.start(user="alice")
    await lab.deployed(view, user="carol")
    [use_case] = await lab.use_cases()

    shown = await builder(lab).get_use_case(use_case["use_case_id"], CAROL)

    assert shown is not None
    assert (shown.state, shown.drafted_id) == ("on", None)
