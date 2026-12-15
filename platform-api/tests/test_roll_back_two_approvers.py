"""Roll back to a version that deletes something or changes who has access, and that two people
never approved, goes through Deploy to live while approval is on (ADR 0070, section 4). Version 1
is the lab's, version 2 deletes a page and went live with approval off, and version 3 doesn't
delete. Alice made all three."""

from typing import Any

import psycopg
import pytest

from platform_api.builder.changes import CHANGE_OPEN, DONT_GO_BACK
from platform_api.builder.deploys import Passed
from platform_api.builder.lifecycle_http import NEEDS_DEPLOY_TO_LIVE
from platform_api.builder.versions import run_digest
from platform_api.orchestration import Verdict
from platform_api.shared import ApprovalId, Digest, Principal, Role, UserId
from tests.conftest import PostgresUrls
from tests.support import BOB, approval_off
from tests.test_changes import ChangeLab, c, lab, v
from tests.test_n8n_lifecycle import version_row

pytestmark = pytest.mark.anyio

__all__ = ["c", "lab", "v"]

REMOVES = "Remove the old page"
DAN = Principal(UserId("dan"), frozenset({Role.APPROVER}), "Dan")
ADD_DAN = (
    "INSERT INTO orchestration.people (id, email, display, is_operator, is_approver,"
    " added_by, added_at) VALUES ('dan', 'dan@example.com', 'Dan', false, true, 'bob', now())"
)


def removes(workflow: dict[str, Any]) -> None:
    trigger = next(n for n in workflow["nodes"] if n["type"].endswith("scheduleTrigger"))
    workflow["nodes"].append(
        {
            "id": "removes",
            "name": REMOVES,
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.2,
            "position": [400, 600],
            "parameters": {"method": "DELETE", "url": "https://pages.example.com/old"},
        }
    )
    workflow["connections"][trigger["name"]]["main"][0].append(
        {"node": REMOVES, "type": "main", "index": 0}
    )


def keeps(workflow: dict[str, Any]) -> None:
    workflow["nodes"] = [n for n in workflow["nodes"] if n["name"] != REMOVES]
    for outs in workflow["connections"].values():
        for wires in outs["main"]:
            wires[:] = [w for w in wires if w["node"] != REMOVES]


async def three_versions(c: ChangeLab, postgres: PostgresUrls) -> tuple[str, str]:
    """The three versions, live with approval off, then approval back on, with Dan an Approver
    beside Bob, since Alice made them all."""
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(ADD_DAN)
    use_case_id, workflow_id = await c.live()
    await approval_off(c.control)
    c.trials.answer = Passed()
    for number, how in ((2, removes), (3, keeps)):
        change = await c.open(use_case_id)
        c.edit(change, how)
        await c.deploy(await c.done(change))
        await c.work()
        assert (await c.change(change["change_id"]))["live_version"] == number
    await c.control.always_ask(BOB)
    return use_case_id, workflow_id


async def versions(c: ChangeLab, use_case_id: str) -> dict[int, dict[str, Any]]:
    r = await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")
    assert r.status_code == 200, r.text
    return {v["version"]: v for v in r.json()["versions"]}


async def go_back(c: ChangeLab, use_case_id: str, version: int, user: str = "alice") -> Any:
    path = f"/api/v1/use-cases/{use_case_id}/versions/{version}/change"
    return await c.call(user, "POST", path)


async def approve(c: ChangeLab, change_id: str, who: Principal) -> None:
    approval = ApprovalId((await c.deploy_of(change_id)).approval_id)
    state = await c.approvals.get(approval)
    assert state is not None
    digest = Digest(state.request.digest)
    decided = await c.approvals.decide(approval, who, Verdict.APPROVE, digest, None)
    assert getattr(decided, "status", None) is not None, decided
    await c.work()


async def test_roll_back_to_a_version_that_deletes_waits_for_two_approvers(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, workflow_id = await three_versions(c, postgres)
    live = c.v.n8n.workflows[workflow_id]["activeVersionId"]
    listed = await versions(c, use_case_id)
    assert listed[2]["needs"]["approvers"] == 2
    assert [r["about"] for r in listed[2]["needs"]["reasons"]] == [REMOVES]
    assert (listed[1]["needs"], listed[3]["needs"]) == (None, None)

    at_once = await c.v.rollback("alice", use_case_id, 2, in_use=3)
    assert (at_once.status_code, at_once.json()["detail"]) == (409, NEEDS_DEPLOY_TO_LIVE)
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == live

    opened = await go_back(c, use_case_id, 2)
    assert opened.status_code == 200, opened.text
    change = opened.json()
    assert (change["state"], change["back_to"], change["editor_url"]) == ("checked", 2, None)
    assert change["changes"][0] == "Goes back to version 2, as it was."
    assert (change["needs"]["approvers"], change["can_deploy"]) == (2, True)
    assert (await go_back(c, use_case_id, 2)).json()["change_id"] == change["change_id"]

    sent = await c.deploy(change)
    both = "Version 3 keeps running until both Approvers say yes."
    assert (sent["state"], sent["said"]) == ("sent", f"Waiting for an Approver. {both}")
    await approve(c, change["change_id"], BOB)
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == live, "one Approver isn't enough"
    await approve(c, change["change_id"], DAN)

    after = await c.change(change["change_id"])
    assert (after["state"], after["live_version"]) == ("live", 4)
    listed = await versions(c, use_case_id)
    assert (listed[4]["made"], listed[4]["rolled_back_to"]) == ("rolled_back", 2)
    fourth, second = [await version_row(c.v.own, use_case_id, n) for n in (4, 2)]
    assert run_digest(fourth["document"]) == run_digest(second["document"])
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == fourth["n8n_version_id"]


async def test_once_two_people_approved_it_roll_back_is_one_press_again(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _ = await three_versions(c, postgres)
    change = (await go_back(c, use_case_id, 2)).json()
    await c.deploy(change)
    await approve(c, change["change_id"], BOB)
    await approve(c, change["change_id"], DAN)
    assert (await c.v.rollback("alice", use_case_id, 3, in_use=4)).status_code == 200

    assert (await versions(c, use_case_id))[2]["needs"] is None
    rolled = await c.v.rollback("alice", use_case_id, 2, in_use=5)

    assert (rolled.status_code, rolled.json()["version"]) == (200, 6)


async def test_with_approval_off_roll_back_is_one_press(c: ChangeLab, postgres: PostgresUrls):
    use_case_id, _ = await three_versions(c, postgres)
    await approval_off(c.control)

    assert (await versions(c, use_case_id))[2]["needs"] is None
    rolled = await c.v.rollback("alice", use_case_id, 2, in_use=3)

    assert (rolled.status_code, rolled.json()["version"]) == (200, 4)


async def test_one_approver_is_not_enough_for_the_record_it_goes_back_to(
    c: ChangeLab, postgres: PostgresUrls
):
    """It went live with one Approver, before ADR 0070."""
    use_case_id, _ = await three_versions(c, postgres)
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(
            "UPDATE builder.deploys SET approval = 'asked', approval_id = 'apr_before',"
            " approved_by = 'bob', approvers = NULL, approval_off_by = NULL,"
            " approval_off_at = NULL WHERE use_case_id = %s AND version = 2",
            (use_case_id,),
        )

    assert (await versions(c, use_case_id))[2]["needs"]["approvers"] == 2
    assert (await c.v.rollback("alice", use_case_id, 2, in_use=3)).status_code == 409


async def test_going_back_can_be_dropped_and_opened_in_n8n_to_change(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _ = await three_versions(c, postgres)
    first = (await go_back(c, use_case_id, 2)).json()
    dropped = await c.call("alice", "POST", f"/api/v1/changes/{first['change_id']}/discard")
    assert (dropped.status_code, dropped.json()["state"]) == (200, "abandoned")
    await c.work()

    again = (await go_back(c, use_case_id, 2)).json()
    assert again["change_id"] != first["change_id"]
    opened = await c.open(use_case_id)
    assert (opened["change_id"], opened["state"], opened["back_to"]) == (
        again["change_id"],
        "open",
        None,
    )
    assert REMOVES in [
        n["name"] for n in c.sandbox.held[c.copy_of(again["change_id"]) or ""]["nodes"]
    ]
    done = await c.done(opened)
    assert (done["state"], done["needs"]["approvers"]) == ("checked", 2)


async def test_going_back_is_refused_while_another_change_is_open_or_for_no_such_version(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _ = await three_versions(c, postgres)
    for version in (3, 9):
        refused = await go_back(c, use_case_id, version)
        said = DONT_GO_BACK.format(version=version)
        assert (refused.status_code, refused.json()["detail"]) == (409, said)

    await c.open(use_case_id)
    refused = await go_back(c, use_case_id, 2)
    assert (refused.status_code, refused.json()["detail"]) == (409, CHANGE_OPEN)


@pytest.mark.parametrize(
    ("paused", "opened_in_n8n"), [(False, False), (False, True), (True, False)]
)
async def test_whoever_rolled_back_to_make_that_version_cannot_approve_going_back_to_it(
    c: ChangeLab, postgres: PostgresUrls, paused: bool, opened_in_n8n: bool
):
    """Carol made version 4 by rolling back to version 2, so no part of it is Carol's work, and
    Alice's version 5 names Carol nowhere. It is still Carol's version, also once Alice opens the
    change that goes back to it in n8n, which makes it an ordinary change. Rolled back to while the
    workflow was paused, version 4 names Alice, who resumed it, as its publisher."""
    use_case_id, _ = await three_versions(c, postgres)
    await approval_off(c.control)
    if paused:
        await c.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/pause")
    rolled = await c.v.rollback("carol", use_case_id, 2, in_use=3)
    assert (rolled.status_code, rolled.json()["version"]) == (200, 4)
    if paused:
        await c.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/resume")
    change = await c.open(use_case_id)
    c.edit(change, keeps)
    await c.deploy(await c.done(change))
    await c.work()
    assert (await c.change(change["change_id"]))["live_version"] == 5
    await c.control.always_ask(BOB)

    going = (await go_back(c, use_case_id, 4)).json()
    if opened_in_n8n:
        going = await c.done(await c.open(use_case_id))
        assert going["back_to"] is None
    sent = await c.deploy(going)

    state = await c.approvals.get(ApprovalId((await c.deploy_of(sent["change_id"])).approval_id))
    assert state is not None
    assert state.request.parties == {UserId("alice"), UserId("carol")}
    await approve(c, sent["change_id"], BOB)
    await approve(c, sent["change_id"], DAN)
    assert (await c.change(sent["change_id"]))["live_version"] == 6
    sixth = await c.v.own.row(
        "SELECT also FROM builder.use_case_versions WHERE use_case_id = %s AND version = 6",
        use_case_id,
    )
    assert sixth is not None
    assert {a["by"] for a in sixth["also"]} == {"alice", "carol"}
