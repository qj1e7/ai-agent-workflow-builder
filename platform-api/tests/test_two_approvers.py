"""Two Approvers at Deploy to live for a version that deletes something or changes who has access
(ADR 0070, sections 3 and 4). Carol makes and sends each draft here, so only Alice and Bob could
approve it."""

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

import psycopg
import pytest

from platform_api.builder.deploys import (
    CONNECTED_IT_SINCE,
    NOT_AS_PRESSED,
    TELL_NONE,
    how_live,
)
from platform_api.db import json
from platform_api.decision_card import moment
from platform_api.orchestration import Reason, Risk, WorkflowPlan
from platform_api.shared import TEAM_TIME_ZONE, ApprovalId
from tests.conftest import PostgresUrls
from tests.support import BOB, NOW, card_lines, line_text
from tests.test_deploys import record, turned_off
from tests.test_drafted_layout import block, release_check, wire
from tests.test_drafted_workflows import Lab, drafted, lab

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

REMOVES = "Remove the old page"
DELETES = Risk("high", (Reason("delete", REMOVES),))
DELETES_SAID = [{"about": REMOVES, "because": "delete", "words": "deletes something"}]
HIGH = {"level": "high", "reasons": DELETES_SAID}
TOO_FEW = (
    "This needs two Approvers who didn’t make it. Only Bob can approve it."
    " Ask an Admin to add an Approver."
)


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


async def seen(lab: Lab, view: dict[str, Any], user: str) -> dict[str, Any]:
    """The draft as this person sees it."""
    shown = await lab.call(user, "GET", f"/api/v1/drafted-workflows/{view['drafted_id']}")
    assert shown.status_code == 200, shown.text
    return shown.json()


async def approval_of(lab: Lab, view: dict[str, Any]) -> ApprovalId:
    deploy = await record(lab, view["drafted_id"])
    assert deploy.approval_id is not None
    return deploy.approval_id


async def test_a_version_that_deletes_goes_live_only_after_two_different_approvers(lab: Lab):
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)
    deploy = await record(lab, view["drafted_id"])
    assert (deploy.needs, deploy.risk) == (2, DELETES)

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


async def test_the_card_says_where_a_request_for_two_stands_and_keeps_its_lines(lab: Lab):
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)

    async def page() -> dict[str, Any]:
        shown = await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval}")
        assert shown.status_code == 200, shown.text
        return shown.json()

    def timeless(said: Sequence[Mapping[str, str]]) -> str:
        return re.sub(r"(at|on \w+ \d+ \w+ at) \d\d:\d\d", "then", line_text(said))

    asked = await page()
    sent_at = datetime.fromisoformat(asked["approval"]["sent_at"])
    assert line_text(asked["card"]["title"]) == "Deploy to live: Release check"
    assert card_lines(asked, "asked_by") == [
        f"Carol asked on {moment(sent_at, TEAM_TIME_ZONE)}.",
        "It is Carol’s workflow.",
        "Carol can’t decide, because it is their own work.",
    ]
    jira = "Jira, for approved changes: https://jira.example.test as bot@example.test."
    assert jira in card_lines(asked, "happens"), "from the deploy record, as ADR 0061 asks"
    assert card_lines(asked, "risk")[:2] == ["High risk.", f"“{REMOVES}” deletes something."]
    assert (asked["card"]["state"], asked["card"]["stands"]) == ("waiting", [])

    assert (await lab.approve(approval, "bob")).status_code == 201
    one = await page()
    assert timeless(one["card"]["stands"]) == (
        "Bob approved it first, then. It needs a second Approver."
    )
    assert one["card"]["rows"] == asked["card"]["rows"], (
        "the first yes is said once, where it stands"
    )
    assert one["digest"] == asked["digest"]

    assert (await lab.approve(approval, "alice")).status_code == 201
    await lab.work()
    done = await page()
    assert done["card"]["state"] == "approved"
    assert timeless(done["card"]["stands"]) == (
        "Approved by Bob then, then by Alice then."
        " Deployed to live. The check passed, so it’s live."
    )
    kept = [row for row in done["card"]["rows"] if row["about"] != "until"]
    assert kept == [row for row in asked["card"]["rows"] if row["about"] != "until"]


async def test_the_card_of_a_request_whose_yes_cant_count_never_says_it_waits(
    lab: Lab, postgres: PostgresUrls
):
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)
    assert (await lab.approve(approval, "bob")).status_code == 201
    with psycopg.connect(postgres.owner) as conn:
        conn.execute('UPDATE orchestration.setup_requests SET parties = \'["bob", "carol"]\'')

    shown = await lab.call("alice", "GET", f"/api/v1/deploy-approvals/{approval}")

    card = shown.json()["card"]
    assert (card["state"], card["tag"]) == ("invalid", "Can’t be approved")
    assert line_text(card["stands"]) == (
        "It can’t be approved. Someone answered it who can’t decide, because it is their own"
        " work. Ask an Admin to contact whoever runs the platform."
    )


async def test_any_other_version_still_needs_one(lab: Lab):
    view = await sent(lab, release_check())
    assert (await lab.approve(await approval_of(lab, view), "bob")).status_code == 201
    await lab.work()

    done = await record(lab, view["drafted_id"])
    assert (done.state, done.needs) == ("on", 1)
    assert done.risk is not None and done.risk.level == "normal"
    assert done.approvers == ("bob",)


async def test_with_approval_off_nobody_is_asked_and_the_record_says_what_it_deletes(lab: Lab):
    await turned_off(lab)
    view = await sent(lab, deletes())
    await lab.work()

    done = await record(lab, view["drafted_id"])
    assert (done.state, done.needs, done.risk, done.approvers) == ("on", 0, DELETES, ())


async def test_a_version_too_few_people_could_approve_is_not_sent(lab: Lab):
    """Alice made it, so only Bob could approve it."""
    lab.drafter.answers = [drafted(deletes())]
    view = await lab.start(user="alice")
    shown = await seen(lab, view, "carol")
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, TOO_FEW)
    assert shown["needs"] == {
        "approvers": 2,
        "choice": "always_ask",
        **HIGH,
        "too_few": True,
    }

    refused = await lab.deploy(view["drafted_id"], view["revision"], user="carol")

    assert refused.status_code == 409
    assert refused.json()["detail"] == TOO_FEW
    assert (await lab.read(view["drafted_id"]))["deploy"] is None
    assert await lab.approvals.waiting() == 0


async def test_a_press_made_with_approval_off_asks_once_approval_is_back_on(lab: Lab):
    """ADR 0070, section 4: a press made just before doesn't slip through, whatever it needs."""
    await turned_off(lab)
    view = await sent(lab, deletes())
    assert lab.control is not None and lab.deploys is not None
    await lab.control.always_ask(BOB)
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
        conn.execute("UPDATE builder.deploys SET needs = NULL, level = NULL, reasons = NULL")
        conn.execute(
            'UPDATE orchestration.setup_requests SET policy = \'[{"label": "Any Approver"}]\''
        )
    assert (await lab.approve(approval, "bob")).status_code == 201
    await lab.work()

    waits = await record(lab, view["drafted_id"])
    assert (waits.state, waits.needs, waits.risk) == ("waiting", 2, DELETES)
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


async def test_the_first_yes_stops_counting_once_its_approver_connects_the_tell_flow(
    lab: Lab, postgres: PostgresUrls, caplog: pytest.LogCaptureFixture
):
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)
    deploy = await record(lab, view["drafted_id"])
    assert (await lab.approve(approval, "bob")).status_code == 201
    first = {"mark": "flow:aaaaaaaaaaaaaaaa", "end": "a1b2", "by": "bob", "by_name": "Bob"}
    connected = first | {"at": (NOW + timedelta(hours=1)).isoformat()}
    named_none = {"system": "Teams", "address": TELL_NONE, "account": None, "first": connected}
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(
            "UPDATE builder.deploys SET systems = %s, writes = coalesce(writes, '[]')"
            " WHERE deploy_id = %s",
            (json([named_none]), deploy.deploy_id),
        )

    assert (await lab.approve(approval, "alice")).status_code == 201
    await lab.work()

    stopped = await record(lab, view["drafted_id"])
    assert (stopped.state, stopped.words) == ("failed", CONNECTED_IT_SINCE.format(who="Bob"))
    assert CONNECTED_IT_SINCE.format(who="An Approver") in caplog.text
    assert "Bob" not in caplog.text
    assert lab.n8n.saved == []


async def test_a_version_that_can_t_be_read_again_never_moves(
    lab: Lab, postgres: PostgresUrls, monkeypatch: pytest.MonkeyPatch
):
    """Nobody can say how many Approvers it needs, so the move isn't even tried."""
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)
    with psycopg.connect(postgres.owner) as conn:
        conn.execute("UPDATE builder.deploys SET needs = NULL, level = NULL, reasons = NULL")
        conn.execute(
            'UPDATE orchestration.setup_requests SET policy = \'[{"label": "Any Approver"}]\''
        )

    async def unread(deploy: object) -> None:
        return None

    monkeypatch.setattr(lab.deploys, "_document", unread)
    assert (await lab.approve(approval, "bob")).status_code == 201
    await lab.work()

    stopped = await record(lab, view["drafted_id"])
    assert (stopped.state, stopped.words) == ("failed", NOT_AS_PRESSED)
    assert lab.n8n.saved == []


async def test_a_draft_says_how_many_approvers_it_needs_before_anyone_presses(lab: Lab):
    lab.drafter.answers = [drafted(deletes()), drafted(release_check())]
    risky = await seen(lab, await lab.start(user="carol"), "carol")
    assert (risky["can_deploy"], risky["needs"]) == (
        True,
        {"approvers": 2, "choice": "always_ask", **HIGH, "too_few": False},
    )
    usual = await seen(lab, await lab.start(user="carol"), "carol")
    assert (usual["needs"]["approvers"], usual["needs"]["level"]) == (1, "normal")

    await turned_off(lab)
    off = await seen(lab, risky, "carol")
    assert off["needs"] == {"approvers": 0, "choice": "off", **HIGH, "too_few": False}


async def test_whoever_would_press_is_not_counted_as_an_approver(lab: Lab):
    """A press makes them a party. Alice may press, so for her only Bob is left. Bob may not, so
    he still counts."""
    lab.drafter.answers = [drafted(deletes())]
    view = await lab.start(user="carol")

    alices = await seen(lab, view, "alice")
    bobs = await seen(lab, view, "bob")

    assert (alices["can_deploy"], alices["why_not_deploy"]) == (False, TOO_FEW)
    assert (bobs["can_deploy"], bobs["why_not_deploy"]) == (True, None)


async def test_the_approval_page_says_who_approved_first_and_who_it_waits_for(lab: Lab):
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)

    async def page(user: str) -> dict[str, Any]:
        return (await lab.call(user, "GET", f"/api/v1/deploy-approvals/{approval}")).json()

    before = await page("bob")
    assert (before["approval"]["approvers"], before["approval"]["approved_by"]) == (2, [])
    assert before["needs"] == {"approvers": 2, "choice": "always_ask", **HIGH, "too_few": False}

    assert (await lab.approve(approval, "bob")).status_code == 201

    his = await page("bob")
    assert (his["approval"]["status"], his["approval"]["approved_by"]) == ("waiting", ["Bob"])
    assert (his["approval"]["decided_by"], his["you_can_decide"]) == (None, False)
    assert his["why_not"] == "You approved it. It waits for a second Approver."
    assert (await page("alice"))["you_can_decide"] is True
    waits = "Bob approved it. Waiting for a second Approver."
    assert (await page("carol"))["why_not"] == waits
    assert (await seen(lab, view, "carol"))["why_not_deploy"] == waits

    assert (await lab.approve(approval, "alice")).status_code == 201
    await lab.work()
    done = await page("carol")
    assert done["approval"]["approved_by"] == ["Bob", "Alice"]
    assert (done["approval"]["decided_by"], done["deploy"]["approved_by"]) == (
        "Alice",
        "Bob and Alice",
    )


async def test_the_workflow_names_both_approvers_once_it_is_live(lab: Lab):
    view = await sent(lab, deletes())
    approval = await approval_of(lab, view)
    for who in ("bob", "alice"):
        assert (await lab.approve(approval, who)).status_code == 201
    await lab.work()

    deploy = await record(lab, view["drafted_id"])
    async with lab.db.connection("builder") as conn:
        [live] = (await how_live(conn, [deploy.use_case_id])).values()

    assert (live.approval, live.by, live.approvers) == ("approved", "alice", ("bob", "alice"))
