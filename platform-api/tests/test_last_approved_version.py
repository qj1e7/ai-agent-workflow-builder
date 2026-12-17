"""The last approved version, which a request to deploy a workflow again is read against (ADR 0074,
section 1): the version with the latest yes, of those an Approver approved and that went live. Each
request keeps the one its press found."""

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg import sql

from platform_api.builder.deploy_compared import (
    NEVER_APPROVED,
    compared_view,
    differs,
    edits_between,
)
from platform_api.builder.deploys import Deploy, Passed, SystemPlace, last_approved
from platform_api.orchestration import NOT_RECORDED, ConnectionSaved, Save
from tests.conftest import PostgresUrls
from tests.support import BOB, TEAM_ZONE, approval_off, card_lines
from tests.test_changes import ChangeLab, c, lab, live_through, renamed_read, v
from tests.test_drafted_workflows import HELD
from tests.test_n8n_lifecycle import MONDAY_NINE, made
from tests.test_n8n_versions import Versions, at_seven_thirty
from tests.test_redeploys import ELSEWHERE, again
from tests.test_roll_back_two_approvers import (
    ADD_DAN,
    DAN,
    REMOVES,
    approve,
    go_back,
    keeps,
    removes,
    three_versions,
)
from tests.test_sweep_takes_off import moving, sweep_of

pytestmark = pytest.mark.anyio

__all__ = ["c", "lab", "moving", "v"]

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
    old = await c.page(sent["approval_id"], "bob")
    assert old == {**page, "compared": None, "card": old["card"]}
    assert card_lines(old, "changed") == page["change"]["changes"]


def test_a_record_that_is_missing_is_said_and_never_read_as_unchanged():
    assert differs(3, edits_between(None, {"nodes": []})) == [
        "We can’t compare this with version 3, so read all of it."
    ]
    assert compared_view(3, [], None, [], None, ZoneInfo(TEAM_ZONE)).last_approved == NEVER_APPROVED


def bob_approved(postgres: PostgresUrls, use_case_id: str) -> None:
    """Its deploys as builder 0037 filled in those from before Deploy to live."""
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(
            "UPDATE builder.deploys SET approval = 'asked', approved_by = 'bob', needs = NULL,"
            " approval_off_by = NULL, approval_off_at = NULL WHERE use_case_id = %s",
            (use_case_id,),
        )


async def test_a_yes_whose_day_and_page_were_not_kept_says_what_is_known(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _ = await c.live()
    bob_approved(postgres, use_case_id)
    sent = await send(c, use_case_id, at_seven_thirty)
    compared = (await c.page(sent["approval_id"], "bob"))["compared"]
    assert (compared["last_approved"], compared["last_approval_id"]) == (
        "The last version an Approver approved is version 1. Bob approved it. Its approval page "
        "wasn’t kept.",
        None,
    )


async def unasked(c: ChangeLab, use_case_id: str, how: Any) -> None:
    """The next version, live while approval was off."""
    await approval_off(c.control)
    change = await c.open(use_case_id)
    c.edit(change, how)
    await c.deploy(await c.done(change))
    await c.work()
    await c.control.always_ask(BOB)


async def changed(c: ChangeLab, approval_id: str) -> list[str]:
    return card_lines(await c.page(approval_id, "bob"), "changed")


async def test_a_delete_added_while_approval_was_off_is_on_the_next_request(
    c: ChangeLab, postgres: PostgresUrls
):
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(ADD_DAN)
    use_case_id, _, _ = await live_through(c, renamed_read)
    await unasked(c, use_case_id, removes)

    sent = await send(c, use_case_id, at_seven_thirty)
    await c.work()
    page = await c.page(sent["approval_id"], "bob")
    assert c.channel.posted[-1].card.model_dump(mode="json") == page["card"], "Teams says the same"
    assert card_lines(page, "changed") == [
        "Since version 2, approved by Bob on 3 Nov:",
        "Now runs every day at 7:30.",
        f"Added “{REMOVES}”.",
        "Added “Record the run”.",
        "Version 3 went live without an Approver. 1 difference from version 3 is on the page.",
    ]


async def test_a_request_that_takes_it_out_again_points_to_the_difference(c: ChangeLab):
    use_case_id, _, _ = await live_through(c, renamed_read)
    await unasked(c, use_case_id, removes)

    sent = await send(c, use_case_id, keeps)
    page = await c.page(sent["approval_id"], "bob")
    assert card_lines(page, "changed") == [
        "Since version 2, approved by Bob on 3 Nov:",
        "Added “Record the run”.",
        "Version 3 went live without an Approver. 1 difference from version 3 is on the page.",
    ]
    assert page["compared"]["changes"] == [f"Deleted “{REMOVES}”."]


async def test_going_back_says_if_that_version_was_approved(c: ChangeLab, postgres: PostgresUrls):
    use_case_id, _ = await three_versions(c, postgres)
    sent = await c.deploy((await go_back(c, use_case_id, 2)).json())
    assert await changed(c, sent["approval_id"]) == [
        "Goes back to version 2, as it was. No Approver approved that version.",
        "No version of this workflow was approved before, so read all of it.",
        "Versions 1, 2 and 3 went live without an Approver."
        " 1 difference from version 3 is on the page.",
    ]


async def test_deploy_to_live_again_lists_what_nobody_approved(
    moving: tuple[Versions, dict[str, SystemPlace]], postgres: PostgresUrls
):
    v, held = moving
    use_case_id, _ = await made(v.own, on=True)
    bob_approved(postgres, use_case_id)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await v.call("alice", "PUT", path, {**MONDAY_NINE, "expected_version": 1})
    assert saved.status_code == 200, saved.text
    held["Jira"] = SystemPlace("Jira", ELSEWHERE, held["Jira"].account)
    [_] = await sweep_of(v.builder.sweep).sweep()
    await v.own.planner.control.always_ask(BOB)

    pressed = await again(v, use_case_id, user="carol", method="POST")
    assert pressed.status_code == 200, pressed.text
    approval_id = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    page = await v.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")
    said = card_lines(page.json(), "changed")
    assert said[0] == "Since version 1, approved by Bob:"
    assert said[1].startswith("Jira: was ")
    assert said[2:] == [
        "Now runs every Monday at 9:00.",
        "Renamed “Daily 8:00” to “Mon 9:00”.",
        "Version 2 went live without an Approver.",
    ]


def its_record(postgres: PostgresUrls, approval_id: str, systems: str) -> None:
    """Rewrites each system the approved deploy's record names."""
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(
            sql.SQL("UPDATE builder.deploys SET systems = {} WHERE approval_id = %s").format(
                sql.SQL(systems)  # pyright: ignore[reportArgumentType]
            ),
            (approval_id,),
        )


ELSEWHERE_THEN = (
    "(SELECT jsonb_agg(CASE WHEN s->>'system' = 'Jira' THEN s || "
    '\'{"address": "https://old.example"}\' ELSE s END) FROM jsonb_array_elements(systems) s)'
)
NO_PLACE_THEN = (
    '(SELECT jsonb_agg(s || \'{"address": null, "account": null}\')'
    " FROM jsonb_array_elements(systems) s)"
)


async def test_a_change_after_a_system_moved_names_the_old_and_the_new_place(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _, first = await live_through(c, renamed_read)
    its_record(postgres, first["approval_id"], ELSEWHERE_THEN)
    before = await c.deploy_of(first["change_id"])

    sent = await send(c, use_case_id, at_seven_thirty)
    page = await c.page(sent["approval_id"], "bob")
    header, jira, edit = card_lines(page, "changed")
    assert header == "Since version 2, approved by Bob on 3 Nov:"
    assert jira.startswith("Jira: was https://old.example as ")
    assert f", now {HELD['Jira'].address} as " in jira
    assert edit == "Now runs every day at 7:30."
    risks = card_lines(page, "risk")
    assert any("It was in version 2 too, but Jira’s address" in said for said in risks), risks

    asked = await c.deploy_of(sent["change_id"])
    assert (asked.risk, asked.needs) == (before.risk, before.needs), "the level is as it was"


async def test_an_old_record_with_no_place_says_not_recorded(c: ChangeLab, postgres: PostgresUrls):
    use_case_id, _, first = await live_through(c, renamed_read)
    its_record(postgres, first["approval_id"], NO_PLACE_THEN)

    sent = await send(c, use_case_id, at_seven_thirty)
    page = await c.page(sent["approval_id"], "bob")
    assert any(
        said.startswith("Jira: was address and account not recorded, now ")
        for said in card_lines(page, "changed")
    )
    for said in card_lines(page, "risk"):
        assert "too." not in said or "We can’t tell if " in said


async def test_a_key_renewed_since_the_last_yes_is_named(c: ChangeLab):
    class History:
        async def saves(self, since: datetime) -> list[Save]:
            return [ConnectionSaved("Jira", ("key",), "Alice", since + timedelta(minutes=1))]

    use_case_id, _, _ = await live_through(c, renamed_read)
    c.v.own.lab.app.state.drafted.serve_key_history(History())
    sent = await send(c, use_case_id, at_seven_thirty)
    page = await c.page(sent["approval_id"], "bob")
    assert any("but Jira’s key" in said for said in card_lines(page, "risk"))
