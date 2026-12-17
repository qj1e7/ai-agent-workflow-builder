"""The last approved version, which a request to deploy a workflow again is read against (ADR 0074,
section 1): the version with the latest yes, of those an Approver approved and that went live. Each
request keeps the one its press found."""

from typing import Any
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg import sql

from platform_api.builder.deploy_compared import NEVER_APPROVED, compared_view, differs
from platform_api.builder.deploys import Deploy, Passed, last_approved
from platform_api.orchestration import NOT_RECORDED
from tests.conftest import PostgresUrls
from tests.support import BOB, TEAM_ZONE, approval_off
from tests.test_changes import ChangeLab, c, lab, live_through, renamed_read, v
from tests.test_n8n_lifecycle import MONDAY_NINE
from tests.test_n8n_versions import at_seven_thirty
from tests.test_roll_back_two_approvers import DAN, approve, go_back, three_versions

pytestmark = pytest.mark.anyio

__all__ = ["c", "lab", "v"]

RECORD: dict[str, Any] = {
    "state": "on",
    "approval": "asked",
    "approval_id": None,
    "approved_by": None,
    "approvers": None,
    "needs": None,
    "approval_off_by": None,
    "approval_off_at": None,
}
BOB_SAID_YES = {"approved_by": "bob", "approvers": '["bob"]', "needs": 1}
NOT_NEEDED = {
    "approval": "not_needed",
    "needs": 0,
    "choice": "ask_by_risk",
    "level": "reads_and_reports",
    "reasons": "[]",
}


def at_eight(workflow: dict[str, Any]) -> None:
    trigger = next(n for n in workflow["nodes"] if n["type"].endswith("scheduleTrigger"))
    trigger["parameters"]["rule"]["interval"][0].update({"triggerAtHour": 8, "triggerAtMinute": 0})


async def found(c: ChangeLab, use_case_id: str) -> Deploy | None:
    async with c.v.own.lab.h.db.connection("builder") as conn:
        return await last_approved(conn, use_case_id)


async def send(c: ChangeLab, use_case_id: str, how: Any) -> dict[str, Any]:
    change = await c.open(use_case_id)
    c.edit(change, how)
    await c.done(change)
    sent = await c.deploy(change)
    assert sent["state"] == "sent", sent
    return sent


async def test_only_a_version_every_approver_approved_and_that_went_live_counts(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _ = await three_versions(c, postgres)
    assert await found(c, use_case_id) is None, "all three went live while approval was off"

    def record(version: int, **kept: Any) -> None:
        fields = {**RECORD, "approval_id": f"apr_{version}", **kept}
        sets = sql.SQL(", ").join(
            sql.SQL("{} = {}").format(sql.Identifier(name), sql.Placeholder(name))
            for name in fields
        )
        query = sql.SQL(
            "UPDATE builder.deploys SET {} WHERE use_case_id = %(id)s AND version = %(version)s"
        ).format(sets)
        with psycopg.connect(postgres.owner) as conn:
            conn.execute(query, {**fields, "id": use_case_id, "version": version})

    cases: list[tuple[str, dict[str, Any], bool]] = [
        ("an Approver approved it", BOB_SAID_YES, True),
        ("one of two Approvers is on record", {**BOB_SAID_YES, "needs": 2}, False),
        ("nobody was needed", NOT_NEEDED, False),
        ("it went live before Deploy to live", {"approval": "before_adr_0061"}, False),
        ("its test failed", {**BOB_SAID_YES, "state": "test_failed"}, False),
        ("it was withdrawn after the yes", {**BOB_SAID_YES, "state": "withdrawn"}, False),
        ("it was declined", {"state": "declined"}, False),
        ("it expired", {"state": "expired"}, False),
    ]
    for why, kept, counts in cases:
        record(2, **kept)
        before = await found(c, use_case_id)
        assert (before is not None and before.version == 2) is counts, why

    record(2, **BOB_SAID_YES)
    record(3, **BOB_SAID_YES)
    latest = await found(c, use_case_id)
    assert latest is not None and latest.version == 3
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(
            "INSERT INTO builder.deploy_steps (deploy_id, state, by, at)"
            " SELECT deploy_id, 'approved', 'bob', now() + interval '10 years' FROM builder.deploys"
            " WHERE use_case_id = %s AND version = 2",
            (use_case_id,),
        )
    latest = await found(c, use_case_id)
    assert latest is not None and latest.version == 2, "the latest yes, not the highest number"


async def test_a_request_keeps_the_version_its_press_found_and_never_itself(c: ChangeLab):
    use_case_id, _, first = await live_through(c, renamed_read)
    approved = await c.deploy_of(first["change_id"])
    assert approved.last_approved is None, "no version was approved before it"

    saved = await c.call(
        "carol",
        "PUT",
        f"/api/v1/use-cases/{use_case_id}/schedule",
        {**MONDAY_NINE, "expected_version": 2},
    )
    assert saved.status_code == 200, saved.text
    declined = await send(c, use_case_id, at_seven_thirty)
    assert (await c.deploy_of(declined["change_id"])).last_approved == approved.deploy_id, (
        "nobody approved the schedule of version 3"
    )
    assert (await c.decide(declined["approval_id"], "bob", "decline")).status_code == 201
    await c.work()

    again = await send(c, use_case_id, at_seven_thirty)
    assert (await c.deploy_of(again["change_id"])).last_approved == approved.deploy_id
    assert (await c.decide(again["approval_id"], "bob")).status_code == 201
    await c.work()
    second = await c.deploy_of(again["change_id"])
    assert (second.state, second.version) == ("on", 4)
    assert second.last_approved == approved.deploy_id, "read later, it still names version 2"

    third = await send(c, use_case_id, at_eight)
    assert (await c.deploy_of(third["change_id"])).last_approved == second.deploy_id


async def test_after_an_approved_roll_back_what_it_went_back_to_counts(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _ = await three_versions(c, postgres)
    back = (await go_back(c, use_case_id, 2)).json()
    await c.deploy(back)
    assert (await c.deploy_of(back["change_id"])).last_approved is None
    await approve(c, back["change_id"], BOB)
    await approve(c, back["change_id"], DAN)
    rolled = await c.deploy_of(back["change_id"])
    assert (rolled.state, rolled.version) == ("on", 4)

    assert (await c.v.rollback("alice", use_case_id, 3, in_use=4)).status_code == 200
    sent = await send(c, use_case_id, at_seven_thirty)
    assert (await c.deploy_of(sent["change_id"])).last_approved == rolled.deploy_id, (
        "nobody said yes to going back to version 3"
    )


async def test_a_version_approved_before_approval_was_off_stays_the_last_one(c: ChangeLab):
    use_case_id, _, first = await live_through(c, renamed_read)
    approved = await c.deploy_of(first["change_id"])
    await approval_off(c.control)
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    await c.done(change)
    await c.deploy(change)
    await c.work()
    unasked = await c.deploy_of(change["change_id"])
    assert (unasked.state, unasked.last_approved) == ("on", approved.deploy_id)
    await c.control.always_ask(BOB)

    sent = await send(c, use_case_id, at_eight)
    assert (await c.deploy_of(sent["change_id"])).last_approved == approved.deploy_id


async def test_a_restored_workflow_keeps_its_last_approved_version(c: ChangeLab):
    use_case_id, _, first = await live_through(c, renamed_read)
    approved = await c.deploy_of(first["change_id"])
    path = f"/api/v1/use-cases/{use_case_id}"
    gone = await c.call("alice", "DELETE", path)
    assert gone.status_code in (200, 204), gone.text
    restored = await c.call("alice", "POST", f"{path}/restore")
    assert restored.status_code == 200, restored.text
    c.trials.answer = Passed()

    sent = await send(c, use_case_id, at_seven_thirty)
    assert (await c.deploy_of(sent["change_id"])).last_approved == approved.deploy_id


async def test_a_request_from_before_it_was_kept_says_so(c: ChangeLab, postgres: PostgresUrls):
    _, _, sent = await c.sent()
    with psycopg.connect(postgres.owner) as conn:
        conn.execute("UPDATE builder.deploys SET last_approved_kept = false")
    assert (await c.deploy_of(sent["change_id"])).last_approved is NOT_RECORDED


async def test_the_page_lists_what_differs_from_the_version_in_use_and_the_earlier_approval(
    c: ChangeLab,
):
    use_case_id, _, first = await live_through(c, renamed_read)
    alone = (await c.page(first["approval_id"], "bob"))["compared"]
    assert (alone["in_use"], alone["last_approved"], alone["last_approval_id"]) == (
        1,
        NEVER_APPROVED,
        None,
    )
    await approval_off(c.control)
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    await c.done(change)
    await c.deploy(change)
    await c.work()
    await c.control.always_ask(BOB)

    sent = await send(c, use_case_id, at_eight)
    page = await c.page(sent["approval_id"], "bob")
    assert page["compared"] == {
        "in_use": 3,
        "changes": ["Now runs every day at 8:00."],
        "last_approved": "The last version an Approver approved is version 2. Bob approved it on "
        "3 Nov 2026.",
        "last_approval_id": first["approval_id"],
    }
    assert (await c.page(first["approval_id"], "bob"))["approval"]["status"] == "approved"

    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201
    await c.work()
    assert (await c.deploy_of(sent["change_id"])).state == "on"
    assert (await c.page(sent["approval_id"], "bob"))["compared"] == page["compared"], (
        "once it is live the page still compares it with the version it replaced"
    )


async def test_a_request_from_before_it_was_kept_draws_as_it_did(
    c: ChangeLab, postgres: PostgresUrls
):
    _, _, sent = await c.sent()
    page = await c.page(sent["approval_id"], "bob")
    with psycopg.connect(postgres.owner) as conn:
        conn.execute("UPDATE builder.deploys SET last_approved_kept = false")
    assert (await c.page(sent["approval_id"], "bob")) == {**page, "compared": None}


def test_a_record_that_is_missing_is_said_and_never_read_as_unchanged():
    assert differs(3, None, {"nodes": []}) == [
        "We can’t compare this with version 3, so read all of it."
    ]
    assert compared_view(3, [], None, [], None, ZoneInfo(TEAM_ZONE)).last_approved == NEVER_APPROVED


async def test_a_yes_whose_day_and_page_were_not_kept_says_what_is_known(
    c: ChangeLab, postgres: PostgresUrls
):
    """As builder 0037 filled in a version from before Deploy to live."""
    use_case_id, _ = await c.live()
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(
            "UPDATE builder.deploys SET approval = 'asked', approved_by = 'bob', needs = NULL,"
            " approval_off_by = NULL, approval_off_at = NULL WHERE use_case_id = %s",
            (use_case_id,),
        )
    sent = await send(c, use_case_id, at_seven_thirty)
    compared = (await c.page(sent["approval_id"], "bob"))["compared"]
    assert (compared["last_approved"], compared["last_approval_id"]) == (
        "The last version an Approver approved is version 1. Bob approved it. Its approval page "
        "wasn’t kept.",
        None,
    )
