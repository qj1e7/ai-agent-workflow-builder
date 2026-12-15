"""Two Approvers at Deploy to live for a version that deletes something or changes who has access
(ADR 0070, sections 3 and 4). Carol makes and sends each draft here, so only Alice and Bob could
approve it."""

from typing import Any

import psycopg
import pytest

from platform_api.orchestration import Reason, WorkflowPlan
from platform_api.shared import ApprovalId
from tests.conftest import PostgresUrls
from tests.support import BOB
from tests.test_deploys import record, turned_off
from tests.test_drafted_layout import block, release_check, wire
from tests.test_drafted_workflows import Lab, drafted, lab

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

REMOVES = "Remove the old page"
DELETES = (Reason("delete", REMOVES),)


def deletes() -> WorkflowPlan:
    """The release check, which then deletes a page of some other system."""
    plan = release_check().model_dump()
    plan["blocks"].append(
        block(
            REMOVES,
            "n8n-nodes-base.httpRequest",
            4.2,
            method="DELETE",
            url="https://pages.example.com/releases/old",
        )
    )
    plan["wires"].append(wire("Make the ticket", REMOVES))
    return WorkflowPlan.model_validate(plan)


async def sent(lab: Lab, plan: WorkflowPlan) -> dict[str, Any]:
    lab.drafter.answers = [drafted(plan)]
    view = await lab.start(user="carol")
    pressed = await lab.deploy(view["drafted_id"], view["revision"])
    assert pressed.status_code == 200, pressed.text
    return view


async def approval_of(lab: Lab, view: dict[str, Any]) -> ApprovalId:
    deploy = await record(lab, view["drafted_id"])
    assert deploy.approval_id is not None
    return deploy.approval_id


async def test_a_version_that_deletes_goes_live_only_after_two_different_approvers(lab: Lab):
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)
    deploy = await record(lab, view["drafted_id"])
    assert (deploy.needs, deploy.high_risk) == (2, DELETES)

    assert (await lab.approve(approval, "bob")).status_code == 201
    await lab.work()

    one = await record(lab, view["drafted_id"])
    assert (one.state, one.approvers) == ("waiting", ())
    assert lab.n8n.saved == [], "one yes of two moves nothing"
    assert (await lab.approve(approval, "bob")).status_code == 200, "his yes, said again"
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "waiting"

    assert (await lab.approve(approval, "alice")).status_code == 201
    await lab.work()

    done = await record(lab, view["drafted_id"])
    assert (done.state, done.approvers, done.approved_by) == ("on", ("bob", "alice"), "alice")


async def test_any_other_version_still_needs_one(lab: Lab):
    view = await sent(lab, release_check())
    assert (await lab.approve(await approval_of(lab, view), "bob")).status_code == 201
    await lab.work()

    done = await record(lab, view["drafted_id"])
    assert (done.state, done.needs, done.high_risk) == ("on", 1, ())
    assert done.approvers == ("bob",)


async def test_with_approval_off_nobody_is_asked_and_the_record_says_what_it_deletes(lab: Lab):
    await turned_off(lab)
    view = await sent(lab, deletes())
    await lab.work()

    done = await record(lab, view["drafted_id"])
    assert (done.state, done.needs, done.high_risk, done.approvers) == ("on", 0, DELETES, ())


async def test_a_version_too_few_people_could_approve_is_not_sent(lab: Lab):
    """Alice made it, so only Bob could approve it."""
    lab.drafter.answers = [drafted(deletes())]
    view = await lab.start(user="alice")

    refused = await lab.deploy(view["drafted_id"], view["revision"], user="carol")

    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "This needs two Approvers who didn’t make it. Only Bob can approve it."
        " Ask an Admin to add an Approver."
    )
    assert (await lab.read(view["drafted_id"]))["deploy"] is None
    assert await lab.approvals.waiting() == 0


async def test_a_press_made_with_approval_off_asks_once_approval_is_back_on(lab: Lab):
    """ADR 0070, section 4: a press made just before doesn't slip through, whatever it needs."""
    await turned_off(lab)
    view = await sent(lab, deletes())
    assert lab.switch is not None and lab.deploys is not None
    await lab.switch.turn_on(BOB)
    await lab.work()

    asks = await record(lab, view["drafted_id"])
    assert (asks.state, asks.approval, asks.needs) == ("waiting", "asked", 2)
    assert (asks.approval_off_by, asks.approval_off_at) == (None, None)
    assert lab.n8n.saved == []
    approval = await approval_of(lab, view)
    for who in ("alice", "bob"):
        assert (await lab.approve(approval, who)).status_code == 201
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "on"


async def test_a_version_one_approver_approved_asks_a_second_when_it_turns_out_to_delete(
    lab: Lab, postgres: PostgresUrls
):
    """The labels may come to say so between the yes and the move, as when the platform is
    upgraded. The yes it has still counts, and nothing moves before the second."""
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)
    with psycopg.connect(postgres.owner) as conn:
        conn.execute("UPDATE builder.deploys SET needs = NULL, high_risk = NULL")
        conn.execute(
            'UPDATE orchestration.setup_requests SET policy = \'[{"label": "Any Approver"}]\''
        )
    assert (await lab.approve(approval, "bob")).status_code == 201
    await lab.work()

    waits = await record(lab, view["drafted_id"])
    assert (waits.state, waits.needs, waits.high_risk) == ("waiting", 2, DELETES)
    assert lab.n8n.saved == []
    assert (await lab.approve(approval, "alice")).status_code == 201
    await lab.work()
    done = await record(lab, view["drafted_id"])
    assert (done.state, done.approvers) == ("on", ("bob", "alice"))


async def test_a_change_after_the_first_yes_ends_the_request_and_its_yes(lab: Lab):
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)
    assert (await lab.approve(approval, "bob")).status_code == 201

    await lab.approvals.replace_waiting(view["drafted_id"])
    await lab.work()

    assert (await record(lab, view["drafted_id"])).state == "withdrawn"
    late = await lab.approve(approval, "alice")
    assert (late.status_code, late.json()["detail"]) == (
        403,
        "It’s not waiting for approval any more.",
    )
    again = await lab.deploy(view["drafted_id"], view["revision"])
    assert again.status_code == 200, again.text
    fresh = await lab.approvals.get(await approval_of(lab, view))
    assert fresh is not None and fresh.decisions == (), "the first yes doesn't carry over"
