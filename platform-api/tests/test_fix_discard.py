"""Discard for a fix (principle 9, the team lead's call on 4 Dec 2026), as a drafted workflow and
a change have. An Operator drops a fix nobody has decided on yet: a waiting request is withdrawn,
so no Approver can approve it, and the fix and its deploy keep who discarded it. A fix being
drafted, decided or under way is refused with words, and one that is over answers as it is."""

from typing import Any

import pytest

from platform_api.builder.fixes import DISCARD_WHILE_DRAFTING, DISCARDED, YES_FIRST
from platform_api.orchestration import Ended
from tests.test_fix_approval import FixLab, approved, fix_lab

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab"]


async def discard(fix_lab: FixLab, fix_id: str, user: str = "carol") -> Any:
    return await fix_lab.call(user, "POST", f"/api/v1/fixes/{fix_id}/discard", {})


async def dropped_by(fix_lab: FixLab, fix_id: str) -> tuple[str | None, str | None]:
    async with fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT dropped_why, dropped_by FROM builder.fixes WHERE fix_id = %s", (fix_id,)
            )
        ).fetchone()
    assert row is not None
    return row["dropped_why"], row["dropped_by"]


async def test_a_ready_fix_is_discarded_with_who_and_another_fix_can_start(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    ready = await fix_lab.handed_in()
    assert ready["can_discard"] is True

    answer = await discard(fix_lab, ready["fix_id"])

    assert answer.status_code == 200, answer.text
    view = answer.json()
    assert (view["state"], view["said"], view["can_discard"]) == ("dropped", DISCARDED, False)
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, None)
    assert await dropped_by(fix_lab, ready["fix_id"]) == ("discarded", "carol")
    assert (await fix_lab.deploy(ready["fix_id"])).status_code == 409
    again = await discard(fix_lab, ready["fix_id"], user="alice")
    assert again.json() == view, "discarding it again answers it as it is"
    assert await dropped_by(fix_lab, ready["fix_id"]) == ("discarded", "carol")
    await fix_lab.ask("alice")


async def test_a_waiting_fix_is_discarded_its_request_withdrawn_and_no_approver_can_approve(
    fix_lab: FixLab,
):
    await fix_lab.set_up_and_stop()
    waiting = await fix_lab.pressed()
    page = await fix_lab.page(waiting["approval_id"])

    answer = await discard(fix_lab, waiting["fix_id"])

    assert answer.status_code == 200, answer.text
    assert (answer.json()["state"], answer.json()["said"]) == ("dropped", DISCARDED)
    state = await fix_lab.lab.approvals.latest(waiting["fix_id"])
    assert state is not None and state.request.ended == Ended.WITHDRAWN
    decided = await fix_lab.decide(waiting["approval_id"], "bob", digest=page["digest"])
    assert decided.status_code in (403, 409), decided.text
    deploy = await fix_lab.deploys.of_subject(waiting["fix_id"])
    assert deploy is not None and deploy.state == "withdrawn"
    async with fix_lab.db.connection("builder") as conn:
        step = await (
            await conn.execute(
                "SELECT by FROM builder.deploy_steps WHERE deploy_id = %s AND state = 'withdrawn'",
                (deploy.deploy_id,),
            )
        ).fetchone()
    assert step is not None and step["by"] == "carol", "the deploy's log names who discarded it"
    await fix_lab.work()
    after = await fix_lab.view(waiting["fix_id"])
    assert (after["state"], after["said"]) == ("dropped", DISCARDED), "the worker keeps it so"
    assert await dropped_by(fix_lab, waiting["fix_id"]) == ("discarded", "carol")


async def test_a_fix_an_approver_said_yes_to_can_t_be_discarded(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await approved(fix_lab)
    assert (await fix_lab.view(view["fix_id"]))["can_discard"] is False

    answer = await discard(fix_lab, view["fix_id"])

    assert answer.status_code == 409, answer.text
    assert await dropped_by(fix_lab, view["fix_id"]) == (None, None)


async def test_a_fix_still_drafting_can_t_be_discarded_yet(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    drafting = await fix_lab.ask()
    assert (drafting["state"], drafting["can_discard"]) == ("drafting", False)

    answer = await discard(fix_lab, drafting["fix_id"])

    assert (answer.status_code, answer.json()["detail"]) == (409, DISCARD_WHILE_DRAFTING)


async def test_only_an_operator_discards_a_fix(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    ready = await fix_lab.handed_in()

    answer = await discard(fix_lab, ready["fix_id"], user="bob")

    assert answer.status_code == 403, answer.text
    assert (await fix_lab.view(ready["fix_id"]))["state"] == "ready"
    assert ready["why_not_deploy"] != YES_FIRST
