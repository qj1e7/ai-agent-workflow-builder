"""Deploy to live when nobody may approve it (ADR 0076, section 4). Alice and Carol are the only
two Approvers here, and both are Operators. Alice makes each draft, so once Carol presses, nobody
is left."""

from dataclasses import replace
from typing import Any

import pytest

from platform_api.builder.drafted_workflows import Refused
from platform_api.shared import Principal, Role
from tests.support import ALICE, CAROL
from tests.test_ask_by_risk import by_risk, connect, reads_and_tells
from tests.test_deploys import record, turned_off
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import Lab, drafted, lab
from tests.test_two_approvers import deletes, seen

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

NOBODY_ELSE = "Nobody else can approve this. Ask an Admin to add an Approver."
CAROL_APPROVES = replace(CAROL, roles=frozenset({Role.OPERATOR, Role.APPROVER}))


@pytest.fixture(autouse=True)
async def alice_and_carol_approve(lab: Lab) -> None:
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute("UPDATE orchestration.people SET is_approver = (id <> 'bob')")


async def made_by_alice(lab: Lab, plan: Any = None) -> dict[str, Any]:
    lab.drafter.answers = [drafted(plan or release_check())]
    return await lab.start(user="alice")


async def pressed_by(lab: Lab, view: dict[str, Any], person: Principal) -> object:
    return await lab.drafted.deploy(view["drafted_id"], person, view["revision"])


async def test_a_maker_and_a_presser_who_are_the_only_two_approvers_send_nothing(lab: Lab):
    view = await made_by_alice(lab)
    shown = await seen(lab, view, "carol")
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, NOBODY_ELSE)
    assert (shown["needs"]["approvers"], shown["needs"]["too_few"]) == (1, True)

    refused = await lab.deploy(view["drafted_id"], view["revision"], user="carol")

    assert (refused.status_code, refused.json()["detail"]) == (409, NOBODY_ELSE)
    assert (await lab.read(view["drafted_id"]))["deploy"] is None
    assert await lab.approvals.waiting() == 0
    await lab.work()
    assert (lab.channel.posted, lab.n8n.saved) == ([], []), "no card, and nothing moved"


async def test_its_maker_may_still_send_it_to_the_other_approver(lab: Lab):
    view = await made_by_alice(lab)
    assert (await seen(lab, view, "alice"))["can_deploy"] is True

    assert (await lab.deploy(view["drafted_id"], view["revision"], "alice")).status_code == 200

    deploy = await record(lab, view["drafted_id"])
    assert deploy.approval_id is not None
    assert (await lab.approve(deploy.approval_id, "carol")).status_code == 201
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "on"


async def test_it_goes_once_an_admin_adds_an_approver(lab: Lab):
    view = await made_by_alice(lab)
    refused = await lab.deploy(view["drafted_id"], view["revision"], user="carol")
    assert refused.status_code == 409
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute("UPDATE orchestration.people SET is_approver = true")

    assert (await lab.deploy(view["drafted_id"], view["revision"], "carol")).status_code == 200
    assert await lab.approvals.waiting() == 1


async def test_one_that_needs_two_still_says_it_needs_two(lab: Lab):
    view = await made_by_alice(lab, deletes())

    refused = await lab.deploy(view["drafted_id"], view["revision"], user="alice")

    assert refused.json()["detail"] == (
        "This needs two Approvers who didn’t make it. Only Carol can approve it."
        " Ask an Admin to add an Approver."
    )


async def test_with_approval_off_nobody_needs_to_be_asked_so_it_goes(lab: Lab):
    await turned_off(lab)
    view = await made_by_alice(lab)
    assert (await seen(lab, view, "carol"))["needs"]["too_few"] is False

    assert (await lab.deploy(view["drafted_id"], view["revision"], "carol")).status_code == 200
    await lab.work()

    assert (await record(lab, view["drafted_id"])).state == "on"


async def test_under_ask_by_risk_only_a_version_that_asks_is_stopped(lab: Lab):
    connect(lab)
    await by_risk(lab)
    reads = await made_by_alice(lab, reads_and_tells())
    assert (await lab.deploy(reads["drafted_id"], reads["revision"], "carol")).status_code == 200
    assert (await record(lab, reads["drafted_id"])).approval == "not_needed"

    writes = await made_by_alice(lab)
    refused = await lab.deploy(writes["drafted_id"], writes["revision"], user="carol")

    assert (refused.status_code, refused.json()["detail"]) == (409, NOBODY_ELSE)


async def test_act_as_counts_the_chosen_person_and_never_the_real_one(lab: Lab):
    """ADR 0069, section 5: the rules see whoever was chosen. Carol acting as Alice presses on
    Alice's own draft, so Alice is its one party and Carol may still approve it. Alice acting as
    Carol leaves nobody, as Carol herself would."""
    view = await made_by_alice(lab)

    nobody = await pressed_by(lab, view, replace(CAROL_APPROVES, real=ALICE))
    assert nobody == Refused(NOBODY_ELSE)
    assert await lab.approvals.waiting() == 0

    await pressed_by(lab, view, replace(ALICE, real=CAROL_APPROVES))
    assert await lab.approvals.waiting() == 1
