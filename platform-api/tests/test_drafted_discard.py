"""Discarding a drafted workflow (walkthrough of 3 Dec 2026, after finding 5): only the person who
drafted it may, and only while it is not drafting, open in the sandbox, approved or set up. An
approval still waiting is withdrawn, so no Approver can say yes to it, its sandbox copy goes, and
it leaves every list. The record stays, with who discarded it and when. Through the routes, with
the drafter, n8n, the sandbox and Teams faked."""

from typing import Any

import httpx
import psycopg
import pytest

from platform_api.orchestration import ApprovedSetUp
from platform_api.shared import ApprovalId, Digest, Principal, Role, UserId
from tests.test_drafted_list import listed
from tests.test_drafted_set_up_recovery import decide, page, retried
from tests.test_drafted_workflows import Lab, lab

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

BOB = Principal(UserId("bob"), frozenset({Role.APPROVER}), "Bob")


async def discard(lab: Lab, drafted_id: str, user: str = "alice") -> httpx.Response:
    r = await lab.call(user, "POST", f"/api/v1/drafted-workflows/{drafted_id}/discard")
    await lab.drafted.settle()
    return r


async def sent(lab: Lab) -> tuple[dict[str, Any], str]:
    view = await lab.mine((await lab.start())["drafted_id"])
    r = await lab.send(view["drafted_id"], view["revision"])
    assert r.status_code == 200, r.text
    return r.json(), r.json()["approval"]["approval_id"]


async def kept_row(lab: Lab, drafted_id: str) -> dict[str, Any]:
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT discarded_at, discarded_by, set_up_at FROM builder.drafted_workflows"
                " WHERE drafted_id = %s",
                (drafted_id,),
            )
        ).fetchone()
    assert row is not None
    return dict(row)


async def test_its_drafter_sees_discard_on_a_draft_and_nobody_else_does(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])

    assert view["can_discard"] is True
    assert (await lab.mine(view["drafted_id"], "carol"))["can_discard"] is False
    assert (await lab.mine(view["drafted_id"], "bob"))["can_discard"] is False


async def test_a_discarded_draft_leaves_the_list_and_the_sandbox_but_its_record_stays(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    drafted_id = view["drafted_id"]
    assert lab.sandbox.n8n, "its copy is in the sandbox"

    r = await discard(lab, drafted_id)

    assert r.status_code == 200, r.text
    assert (r.json()["state"], r.json()["can_discard"], r.json()["can_send"]) == (
        "discarded",
        False,
        False,
    )
    assert await listed(lab, "alice") == []
    assert lab.sandbox.n8n == {}, "every copy is removed from the sandbox"
    assert (await lab.read(drafted_id))["state"] == "discarded"
    row = await kept_row(lab, drafted_id)
    assert row["discarded_by"] == "alice" and row["discarded_at"] is not None


async def test_discarding_a_draft_waiting_for_approval_withdraws_it_so_no_approver_can_say_yes(
    lab: Lab,
):
    view, approval_id = await sent(lab)

    r = await discard(lab, view["drafted_id"])
    assert r.status_code == 200, r.text
    assert r.json()["approval"]["status"] == "withdrawn"

    shown = await page(lab, approval_id)
    assert (shown["approval"]["status"], shown["you_can_decide"]) == ("withdrawn", False)
    yes = await decide(lab, approval_id)
    assert yes.status_code == 403, yes.text
    assert await lab.approvals.waiting_for(BOB) == []
    await lab.approvals.work_once()
    assert [o.verdict for o in lab.channel.updated] == ["withdrawn"]
    assert lab.n8n.saved == [] and await lab.use_cases() == []


async def test_only_the_operator_who_drafted_it_may_discard_it(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])

    carol = await discard(lab, view["drafted_id"], "carol")
    assert (carol.status_code, carol.json()["detail"]) == (
        403,
        "Only Alice, who drafted it, can discard it.",
    )
    assert (await discard(lab, view["drafted_id"], "bob")).status_code == 403
    assert (await discard(lab, "dw_nothing_here")).status_code == 404
    assert (await lab.read(view["drafted_id"]))["state"] == "draft"


async def test_a_draft_open_in_the_sandbox_is_not_discarded_until_it_is_closed(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n"
    opened = await lab.call("carol", "POST", path, {"revision": view["revision"]})
    assert opened.status_code == 200, opened.text

    r = await discard(lab, view["drafted_id"])

    assert r.status_code == 409
    assert r.json()["detail"].startswith("Carol has it open in the sandbox since ")
    assert (await lab.read(view["drafted_id"]))["state"] == "draft"
    assert lab.sandbox.n8n, "Carol's copy stays"


async def test_an_approved_draft_is_not_discarded(lab: Lab):
    view, approval_id = await sent(lab)
    assert (await decide(lab, approval_id)).status_code == 201

    r = await discard(lab, view["drafted_id"])
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "It's approved, and it's being set up in n8n now.",
    )
    await lab.approvals.work_once()
    assert (await discard(lab, view["drafted_id"])).json()["detail"] == (
        "It's set up already. Change it from Workflows."
    )
    assert (await kept_row(lab, view["drafted_id"]))["discarded_at"] is None


async def test_discarding_twice_answers_the_discarded_draft(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])

    first = await discard(lab, view["drafted_id"])
    again = await discard(lab, view["drafted_id"])

    assert again.status_code == 200, again.text
    assert again.json()["state"] == "discarded"
    assert (await kept_row(lab, view["drafted_id"]))["discarded_at"] is not None
    assert first.json()["drafted_id"] == again.json()["drafted_id"]


async def test_a_discarded_draft_takes_no_change_answer_send_or_edit(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    drafted_id, revision = view["drafted_id"], view["revision"]
    await discard(lab, drafted_id)
    base = f"/api/v1/drafted-workflows/{drafted_id}"

    change = await lab.call("alice", "POST", f"{base}/changes", {"words": "at 10", "revision": 2})
    send = await lab.send(drafted_id, revision)
    edit = await lab.call("alice", "POST", f"{base}/n8n", {"revision": revision})

    assert [r.status_code for r in (change, send, edit)] == [409, 409, 409]
    assert {r.json()["detail"] for r in (change, send, edit)} == {"It was discarded."}
    assert lab.drafter.asked[-1][0] != "at 10"


async def test_a_discarded_draft_is_never_set_up_even_by_an_approval_from_before(lab: Lab):
    view, approval_id = await sent(lab)
    assert (await decide(lab, approval_id)).status_code == 201
    lab.n8n.down = True
    await retried(lab, lab.db, 9)
    assert (await lab.read(view["drafted_id"]))["set_up"]["state"] == "failed"
    lab.n8n.down = False

    digest = (await page(lab, approval_id))["digest"]
    assert (await discard(lab, view["drafted_id"])).status_code == 200
    again = await lab.call(
        "carol", "POST", f"/api/v1/drafted-workflows/{view['drafted_id']}/set-up"
    )
    await lab.drafted.set_up(
        ApprovedSetUp(
            ApprovalId(approval_id),
            view["drafted_id"],
            view["revision"],
            Digest(digest),
            (UserId("bob"),),
            frozenset({UserId("alice"), UserId("carol")}),
        )
    )

    assert (again.status_code, again.json()["detail"]) == (409, "It was discarded.")
    assert lab.n8n.saved == [] and await lab.use_cases() == []
    shown = await page(lab, approval_id)
    assert shown["set_up"] == {
        "state": "refused",
        "use_case_id": None,
        "words": "It was discarded, so it isn't set up.",
    }


async def test_the_records_never_hold_a_drafted_workflow_both_discarded_and_set_up(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    await discard(lab, view["drafted_id"])

    with pytest.raises(psycopg.errors.CheckViolation):
        async with lab.db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.drafted_workflows SET set_up_at = now() WHERE drafted_id = %s",
                (view["drafted_id"],),
            )


async def test_a_copy_the_sandbox_kept_at_discard_goes_on_the_next_sweep(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    lab.sandbox.keeps_copies = True

    assert (await discard(lab, view["drafted_id"])).status_code == 200
    assert lab.sandbox.n8n, "the sandbox didn't let it go"
    lab.sandbox.keeps_copies = False
    await lab.drafted.copies.sweep()

    assert lab.sandbox.n8n == {}
