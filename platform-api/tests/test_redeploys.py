"""Deploy to live again (DEPLOY-GATE-PLAN DG15): a workflow the sweep turned off because a system
it uses has another address or account goes live again as the same version, recorded with the
places held today, with an Approver's yes while the switch is on."""

from dataclasses import replace
from typing import Any, cast

import pytest

from platform_api.builder import versions
from platform_api.builder.checks_before_deploy import Check, practice_checks
from platform_api.builder.deploys import POLL, HeldNow, SystemPlace, again_of
from platform_api.builder.redeploys import (
    CHANGED_IN_N8N,
    MOVED_AGAIN,
    NOTHING_MOVED,
    NOTHING_WATCHED,
    WAITING,
    refused_again,
)
from platform_api.builder.service import DeployedVersion, TurnedOff
from platform_api.builder.sweep import CHANGE_THROUGH_SANDBOX, Drifted, what_moved
from platform_api.builder.templates import SOFTWARE_WATCHLIST
from platform_api.builder.watchlist import LAST_ONE_NEEDED
from platform_api.orchestration import ApprovalOff
from platform_api.orchestration.n8n_calls import RanWith
from platform_api.shared import ApprovalId, Principal, Role, RunId, UseCaseId, UserId
from tests.support import (
    BOB,
    PRESSES_AT_ONCE,
    RESENT,
    card_lines,
    deploy_requests,
    deploys_of,
    pressed_at_once,
    stopped_before_it_was_kept,
)
from tests.test_n8n_builder import BODY
from tests.test_n8n_lifecycle import made
from tests.test_n8n_versions import Versions, lab, without_yes
from tests.test_put_back import drifted, put_back
from tests.test_sweep_takes_off import moving, sweep_of

pytestmark = pytest.mark.anyio

__all__ = ["lab", "moving"]

ELSEWHERE = "https://elsewhere.example.test"
JIRA_MOVED = what_moved(["Jira"])


async def off_for_jira(v: Versions, held: dict[str, SystemPlace]) -> tuple[str, str]:
    """Deployed and on, then Jira's address changed and the sweep turned it off."""
    use_case_id, workflow_id = await made(v.own, on=True)
    held["Jira"] = SystemPlace("Jira", ELSEWHERE, held["Jira"].account)
    assert await sweep_of(v.builder.sweep).sweep() == [Drifted(use_case_id, (JIRA_MOVED,))]
    return use_case_id, workflow_id


async def again(v: Versions, use_case_id: str, user: str = "alice", method: str = "GET") -> Any:
    return await v.call(user, method, f"/api/v1/use-cases/{use_case_id}/deploy-again")


async def test_it_goes_live_again_as_the_same_version_with_todays_places(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    v, held = moving
    use_case_id, workflow_id = await off_for_jira(v, held)
    live_before = v.n8n.workflows[workflow_id]["versionId"]
    shown = (await again(v, use_case_id)).json()
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (True, None)
    assert shown["through_sandbox"] is False
    assert [(m["system"], m["address"]) for m in shown["moved"]] == [("Jira", ELSEWHERE)]

    await v.own.planner.approval_off()
    pressed = await again(v, use_case_id, method="POST")
    assert pressed.status_code == 200, pressed.text
    await v.own.planner.work()

    record = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert record is not None and record.state == "on"
    assert record.described is not None and held["Jira"] in record.described.systems
    assert v.own.planner.runs.marked[-1] is True, "its check started on the marked workflow"
    held_now = v.n8n.workflows[workflow_id]
    assert (held_now["versionId"], held_now["activeVersionId"]) == (live_before, live_before)
    view = await v.view(use_case_id)
    assert (view["state"], view["changed_outside"]) == ("on", [])
    assert await sweep_of(v.builder.sweep).sweep() == []
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == live_before


async def test_a_removed_key_pauses_at_the_same_place_and_it_goes_live_again(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """ADR 0080: the key was added again at the same address and account before the sweep looked."""
    v, held = moving
    use_case_id, workflow_id = await made(v.own, on=True)
    held["Jira"] = replace(held["Jira"], removals=1)
    gone = "Jira’s key was removed."
    assert await sweep_of(v.builder.sweep).sweep() == [Drifted(use_case_id, (gone,))]
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None

    [moved] = (await again(v, use_case_id)).json()["moved"]
    assert (moved["key_removed"], moved["less_access"]) == (True, False)
    await v.own.planner.approval_off()
    assert (await again(v, use_case_id, method="POST")).status_code == 200
    await v.own.planner.work()
    assert (await v.view(use_case_id))["state"] == "on"
    assert await sweep_of(v.builder.sweep).sweep() == []


async def test_after_a_put_back_it_goes_live_again_and_never_reads_as_changed_in_n8n(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """The Fable review of D5, m7. A change's deploy failed its test run and the platform put
    the version in use back as n8n's draft, under an id n8n gave it. Deploy to live again reads
    that draft as the version in use, as the version check does, never as changed in n8n."""
    v, held = moving
    use_case_id, workflow_id = await made(v.own, on=True)
    live = v.n8n.workflows[workflow_id]["versionId"]
    v.n8n.save_draft(workflow_id, lambda workflow: None)
    put = v.n8n.workflows[workflow_id]["versionId"]
    assert put != live
    in_use = await v.own.row(
        "SELECT v.version, v.digest, d.deploy_id FROM builder.use_cases u"
        " JOIN builder.use_case_versions v ON v.use_case_id = u.use_case_id"
        " AND v.version = u.current_version JOIN builder.deploys d"
        " ON d.use_case_id = u.use_case_id AND d.state = 'on' WHERE u.use_case_id = %s",
        use_case_id,
    )
    assert in_use is not None
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.drafts_put_back"
            " (n8n_version_id, use_case_id, version, digest, deploy_id, put_at)"
            " VALUES (%s, %s, %s, %s, %s, %s)",
            (put, use_case_id, in_use["version"], in_use["digest"], in_use["deploy_id"], uow.now),
        )
        await uow.conn.execute(
            "UPDATE builder.use_cases SET n8n_draft_id = %s WHERE use_case_id = %s",
            (put, use_case_id),
        )
    held["Jira"] = SystemPlace("Jira", ELSEWHERE, held["Jira"].account)
    assert await sweep_of(v.builder.sweep).sweep() == [Drifted(use_case_id, (JIRA_MOVED,))]

    await v.own.planner.approval_off()
    pressed = await again(v, use_case_id, method="POST")
    assert pressed.status_code == 200, pressed.text
    v.own.planner.runs.passes = False
    await v.own.planner.work()
    testing = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert testing is not None and testing.state == "moved" and testing.test_run_id is not None
    # Its test run runs n8n's draft, the put-back id, which counts for that run as the version
    # in use does, and for no other run.
    settings = v.n8n.workflows[workflow_id]["settings"]
    tried = await v.builder.facts.version(
        workflow_id, put, RanWith(settings, test_run=RunId(testing.test_run_id))
    )
    assert tried is not None and tried.trial is not None
    assert await v.builder.facts.version(workflow_id, put, RanWith(settings)) is None
    v.own.planner.runs.passes = True
    v.own.lab.h.advance(POLL)
    await v.own.planner.work()

    record = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert record is not None and (record.state, record.words) == ("on", None)
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == live


async def test_with_approval_on_an_author_of_the_version_never_approves_it(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """Alice published the version, so she is a party, as Carol is for pressing. Bob approves,
    on a page that leads with what moved."""
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    await v.own.planner.control.always_ask(BOB)
    assert not isinstance(await v.own.planner.control.state(), ApprovalOff)

    pressed = await again(v, use_case_id, user="carol", method="POST")
    assert pressed.status_code == 200, pressed.text
    assert pressed.json()["why_not_deploy"] == WAITING
    approval_id = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    page = await v.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")
    assert page.status_code == 200, page.text
    moved = page.json()["again"]["moved"]
    assert [(m["system"], m["address"]) for m in moved] == [("Jira", ELSEWHERE)]
    assert page.json()["approvers"] == 1, "W12a: who approves each run shows on this page too"
    never, moved_to, *rest = card_lines(page.json(), "changed")
    assert never == "No version of this workflow was approved before, so read all of it."
    assert moved_to.endswith(f", now {ELSEWHERE} as {held['Jira'].account}.")
    assert rest == ["Version 1 went live without an Approver."]
    assert page.json()["compared"] == {
        "in_use": 1,
        "changes": ["The workflow itself didn’t change."],
        "last_approved": "No version of this workflow was approved before, so read all of it.",
        "last_approval_id": None,
    }
    alice = await v.own.planner.approve(approval_id, user="alice")
    assert alice.status_code == 403, alice.text
    assert (await v.view(use_case_id))["state"] == "changed_outside"

    bob = await v.own.planner.approve(approval_id)
    assert bob.status_code == 201, bob.text
    await v.own.planner.work()

    record = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert record is not None and (record.state, record.approved_by) == ("on", BOB.user_id)
    assert (await v.view(use_case_id))["state"] == "on"


async def test_whoever_last_saved_the_moved_system_s_key_never_approves_it_again(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """The final review of the deploy gate, minor 2: only the key's address or account changed,
    so the person who saved that key is a party, as the presser and the version's authors are.
    Carol is an Approver too here, so somebody is left to ask (ADR 0076)."""
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    cast(HeldNow, v.own.systems).savers["Jira"] = UserId("bob")
    await v.own.planner.control.always_ask(BOB)
    async with v.own.lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute("UPDATE orchestration.people SET is_approver = true")

    pressed = await again(v, use_case_id, user="alice", method="POST")
    assert pressed.status_code == 200, pressed.text
    approval_id = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    state = await v.own.planner.approvals.latest(again_of(use_case_id))
    assert state is not None and "bob" in state.request.parties

    bob = await v.own.planner.approve(approval_id)
    assert bob.status_code == 403, bob.text
    assert (await v.view(use_case_id))["state"] == "changed_outside"


@pytest.mark.parametrize("alice", ["set it up", "saved its time while it was paused"])
async def test_safety_nobody_whose_work_the_version_is_approves_it_again(
    moving: tuple[Versions, dict[str, SystemPlace]], alice: str
):
    """The parties are everyone who described or changed the version (ADR 0061, section 2). A
    Planner layout's version names no author, so the person who set it up is one as its owner,
    whoever pressed. A time saved while the workflow is paused is nobody's to put live then, so
    whoever saved it is an author of that version, though Carol resumed it."""
    v, held = moving
    owner = "alice" if alice == "set it up" else "carol"
    created = await v.call(owner, "POST", "/api/v1/agent-use-cases", BODY)
    use_case_id, planner = created.json()["use_case_id"], v.own.planner
    path = f"/api/v1/use-cases/{use_case_id}"
    await planner.approval_off()
    assert (await planner.press(use_case_id, user="carol")).status_code == 200
    await planner.work()
    if owner == "carol":
        assert (await planner.move("pause", use_case_id, "carol")).status_code == 200
        friday = {"day": "friday", "at": "17:30", "expected_version": 1}
        assert (await v.call("alice", "PUT", f"{path}/schedule", friday)).status_code == 200
        assert (await planner.move("resume", use_case_id, "carol")).status_code == 200
    held["Jira"] = SystemPlace("Jira", ELSEWHERE, held["Jira"].account)
    assert await sweep_of(v.builder.sweep).sweep() == [Drifted(use_case_id, (JIRA_MOVED,))]
    await planner.control.always_ask(BOB)

    pressed = await again(v, use_case_id, user="carol", method="POST")
    assert pressed.status_code == 200, pressed.text
    approval_id = pressed.json()["approval_link"].rsplit("/", 1)[-1]

    assert (await planner.approve(approval_id, user="alice")).status_code == 403
    assert (await planner.approve(approval_id, user="bob")).status_code == 201


async def test_an_approval_of_places_that_moved_again_is_refused_and_a_new_press_asks_anew(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """The final review of the deploy gate, minor 6: Jira moved again while the request waited.
    The Approver would approve places that are no longer today's, so the yes is refused as out
    of date, and the Operator's new press asks again with today's places."""
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    await v.own.planner.control.always_ask(BOB)
    first = await again(v, use_case_id, user="carol", method="POST")
    stale = first.json()["approval_link"].rsplit("/", 1)[-1]
    third = "https://third.example.test"
    held["Jira"] = SystemPlace("Jira", third, held["Jira"].account)

    bob = await v.own.planner.approve(stale)
    assert (bob.status_code, bob.json()["detail"]) == (
        403,
        "A system it uses changed again since this was asked, so it can’t be approved. An "
        "Operator can press Deploy to live again to ask again.",
    )
    shown = (await again(v, use_case_id)).json()
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (True, None)

    pressed = await again(v, use_case_id, user="carol", method="POST")
    assert pressed.status_code == 200, pressed.text
    fresh = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    assert fresh != stale
    old = await v.own.planner.approvals.get(ApprovalId(stale))
    assert old is not None and old.request.ended is not None, "the old request ended"
    ended = await v.own.planner.deploys.of_approval(ApprovalId(stale))
    assert ended is not None and ended.state == "withdrawn"
    steps = await v.own.planner.deploys.steps(ended.deploy_id)
    assert ("withdrawn", "carol") in steps, "the log names whose press withdrew it"
    page = await v.call("bob", "GET", f"/api/v1/deploy-approvals/{fresh}")
    assert [(m["system"], m["address"]) for m in page.json()["again"]["moved"]] == [("Jira", third)]
    assert (await v.own.planner.approve(fresh)).status_code == 201
    await v.own.planner.work()
    assert (await v.view(use_case_id))["state"] == "on"


async def test_a_copy_n8n_holds_otherwise_never_goes_live(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """Someone saved the draft in n8n while it was off, so the test run would try another
    version than the one that goes live: it stays off."""
    v, held = moving
    use_case_id, workflow_id = await off_for_jira(v, held)
    await v.own.planner.control.always_ask(BOB)
    pressed = await again(v, use_case_id, user="carol", method="POST")
    assert pressed.status_code == 200, pressed.text
    v.n8n.save_draft(workflow_id, without_yes)

    approval_id = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    assert (await v.own.planner.approve(approval_id)).status_code == 201
    await v.own.planner.work()

    record = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert record is not None and (record.state, record.words) == ("failed", CHANGED_IN_N8N)
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None
    assert (await v.view(use_case_id))["state"] == "changed_outside"


async def test_a_workflow_also_changed_in_n8n_has_one_way_back_through_the_sandbox(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """The final review of the deploy gate, minor 3: off for a changed system, then changed in
    n8n too. Put back said Deploy to live again, and Deploy to live again said Put back, so it
    stayed off. Both now say the one way back: a change through a sandbox copy."""
    v, held = moving
    use_case_id, workflow_id = await off_for_jira(v, held)
    v.n8n.save_draft(workflow_id, without_yes)

    shown = (await again(v, use_case_id)).json()
    pressed = await again(v, use_case_id, method="POST")
    put = await put_back(v, use_case_id)

    assert (pressed.status_code, put.status_code) == (409, 409)
    for words in (shown["why_not_deploy"], pressed.json()["detail"], put.json()["detail"]):
        assert "with Open in n8n" in words, words
        assert "Put back" not in words and "Deploy to live again" not in words, words
    assert put.json()["detail"].startswith("Jira’s address or account changed.")
    assert (shown["can_deploy"], shown["changed_in_n8n"], shown["through_sandbox"]) == (
        False,
        True,
        True,
    )


async def test_a_check_that_refuses_the_version_as_it_is_names_the_way_back_that_works():
    """Walk 7, minor 2: a check refused Deploy to live again because the version calls a practice
    address, yet the page and Home still said to press it. A place the version names that isn't
    found, or a practice address, can only be cleared by a change, so the refusal leads with
    the way back that works. A system that isn't working is fixed in Settings, after which
    Deploy to live again goes, so its line stands alone.

    W9a's open point 6: the practice address's refusal read long and said "sandbox" three times.
    It now says why first, then the way back, and names the sandbox once."""
    [practice] = practice_checks(
        [("Get practice releases", "mock-github")], frozenset({"mock-github"})
    )
    gone = Check(
        "not_found", "GitHub repository langchain-ai/langgraph not found.", "GitHub", None, None
    )
    broken = Check(
        "not_working", "Jira isn’t working, so the workflow can’t reach it.", "Jira", "jira", None
    )
    passed = Check("passed", "Jira is added and working", "Jira", None, None)

    refused = refused_again([passed, practice])
    assert refused == (
        "It can’t go live again as it is. “Get practice releases” calls mock-github, a practice "
        "address that live runs can’t reach. Change it to the real address with Open in n8n. "
        "Then deploy the change to live."
    )
    assert refused.count("n8n") == 1
    assert refused_again([gone]) == (
        "It can’t go live again as it is. GitHub repository langchain-ai/langgraph not found. "
        "Change it with Open in n8n, then deploy the change to live."
    )
    assert refused_again([broken]) == broken.words
    assert refused_again([passed]) is None
    assert CHANGED_IN_N8N.endswith(CHANGE_THROUGH_SANDBOX)


async def test_a_workflow_changed_in_n8n_is_put_back_instead(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    v, _ = moving
    use_case_id, _ = await drifted(v)

    shown = (await again(v, use_case_id)).json()
    assert (shown["can_deploy"], shown["why_not_deploy"], shown["moved"]) == (
        False,
        NOTHING_MOVED,
        [],
    )
    refused = await again(v, use_case_id, method="POST")
    assert (refused.status_code, refused.json()["detail"]) == (409, NOTHING_MOVED)


async def test_a_watchlist_with_nothing_on_it_is_refused_before_anyone_is_asked(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """ADR 0082. On 20 Dec 2026 an Approver approved Deploy to live again of a Software watchlist
    that had nothing on it, and its test run couldn't start, so the yes went nowhere. The version
    in use here is marked a Software watchlist with no software, as an emptied list leaves it."""
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    await as_the_watchlist(v, use_case_id)

    shown = (await again(v, use_case_id)).json()
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, NOTHING_WATCHED)
    pressed = await again(v, use_case_id, method="POST")
    assert (pressed.status_code, pressed.json()["detail"]) == (409, NOTHING_WATCHED)
    assert await v.own.planner.deploys.of_subject(again_of(use_case_id)) is None
    assert await deploy_requests(v.own.lab.h.db, again_of(use_case_id)) == [], "nobody was asked"


async def test_the_last_software_stays_while_a_deploy_to_live_again_is_on_its_way(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """ADR 0082. Removing the last software after the press would leave the Approver's yes nothing
    to test, so it is refused until the deploy ends, and the list stays as it was."""
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    await as_the_watchlist(v, use_case_id, LANGGRAPH)
    await v.own.planner.control.always_ask(BOB)
    assert (await again(v, use_case_id, user="carol", method="POST")).status_code == 200
    going = await v.own.planner.deploys.going(use_case_id)
    assert going is not None and going.state == "waiting"
    listed_before = await watched(v, use_case_id)

    removing = await v.call("alice", "DELETE", f"/api/v1/watchlist/software/{LANGGRAPH}")
    assert (removing.status_code, removing.json()["detail"]) == (409, LAST_ONE_NEEDED)
    assert await watched(v, use_case_id) == listed_before == [LANGGRAPH]
    assert await v.own.planner.deploys.going(use_case_id) == going, "the deploy goes on"

    await v.own.planner.deploys.withdraw(going, UserId("alice"))
    removed = await v.call("alice", "DELETE", f"/api/v1/watchlist/software/{LANGGRAPH}")
    assert removed.status_code == 200, "once the deploy has ended, it may go"


async def test_a_deploy_that_gave_up_never_holds_the_last_software(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """A deploy that gave up after its yes, as when n8n kept failing at the move, goes on only at
    a new press, and nothing ends it by itself, so it must not hold the list forever. The new
    press is refused while the list is empty, so the yes still never meets an empty list."""
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    await as_the_watchlist(v, use_case_id, LANGGRAPH)
    await v.own.planner.control.always_ask(BOB)
    assert (await again(v, use_case_id, user="carol", method="POST")).status_code == 200
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET state = 'approved', approved_by = 'bob', gave_up_at = now()"
            " WHERE use_case_id = %s AND state = 'waiting'",
            (use_case_id,),
        )
    going = await v.own.planner.deploys.going(use_case_id)
    assert going is not None and going.gave_up

    removed = await v.call("alice", "DELETE", f"/api/v1/watchlist/software/{LANGGRAPH}")
    assert removed.status_code == 200, removed.text
    pressed = await again(v, use_case_id, user="carol", method="POST")
    assert (pressed.status_code, pressed.json()["detail"]) == (409, NOTHING_WATCHED)


LANGGRAPH = "sw_langgraph"


async def as_the_watchlist(v: Versions, use_case_id: str, *software: str) -> None:
    """Marks the version in use a Software watchlist, with each of `software` on its list."""
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions v SET template = %s, params ="
            " coalesce(v.params, '{}'::jsonb) || '{\"ticket_project\": \"MOCK\"}'::jsonb"
            " FROM builder.use_cases u"
            " WHERE u.use_case_id = v.use_case_id AND v.version = u.current_version"
            " AND u.use_case_id = %s",
            (SOFTWARE_WATCHLIST.key, use_case_id),
        )
        for position, software_id in enumerate(software):
            await uow.conn.execute(
                "INSERT INTO builder.watched_software (use_case_id, version, software_id,"
                " position, name, source_kind, source_ref, added_by, added_at)"
                " SELECT use_case_id, current_version, %s, %s, %s, 'github',"
                " 'langchain-ai/langgraph', 'alice', now() FROM builder.use_cases"
                " WHERE use_case_id = %s",
                (software_id, position, software_id, use_case_id),
            )


async def watched(v: Versions, use_case_id: str) -> list[str]:
    """The software on the list of the version in use."""
    async with v.own.lab.h.db.connection("builder") as conn:
        rows = await (
            await conn.execute(
                "SELECT s.software_id FROM builder.watched_software s JOIN builder.use_cases u"
                " ON u.use_case_id = s.use_case_id AND u.current_version = s.version"
                " WHERE s.use_case_id = %s ORDER BY s.position",
                (use_case_id,),
            )
        ).fetchall()
    return [row["software_id"] for row in rows]


async def test_only_an_operator_presses_it(moving: tuple[Versions, dict[str, SystemPlace]]):
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    assert (await again(v, use_case_id, user="bob", method="POST")).status_code == 403


async def test_the_sweep_holds_off_while_it_goes(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """Between the turn on and its record reaching on, the record that counts still names the
    old Jira. The sweep leaves the workflow on until the deploy ends."""
    v, held = moving
    use_case_id, workflow_id = await off_for_jira(v, held)
    await v.own.planner.approval_off()
    v.own.planner.runs.passes = False
    assert (await again(v, use_case_id, method="POST")).status_code == 200
    await v.own.planner.work()
    going = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert going is not None and going.state == "moved"
    assert going.version is not None and going.n8n_version_id is not None
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR, Role.APPROVER}), "Alice")
    await v.builder.turn_on_again(
        use_case_id, alice, DeployedVersion(going.version, going.n8n_version_id)
    )
    assert (await v.view(use_case_id))["state"] == "on"

    assert await sweep_of(v.builder.sweep).sweep() == []
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is not None

    v.own.planner.runs.passes = True
    await v.own.planner.work()
    assert await sweep_of(v.builder.sweep).sweep() == []
    assert (await v.view(use_case_id))["state"] == "on"


async def test_its_test_run_starts_only_on_the_marked_workflow_it_was_asked_for(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """Every other test run is refused on a workflow marked changed outside, as before."""
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR, Role.APPROVER}), "Alice")

    refused = await v.builder.start_run(UseCaseId(use_case_id), alice, "k1", test=True)
    assert isinstance(refused, TurnedOff)
    live = await v.builder.start_run(UseCaseId(use_case_id), alice, "k2", test=False, marked=True)
    assert isinstance(live, TurnedOff), "only a check"
    started = await v.builder.start_run(UseCaseId(use_case_id), alice, "k3", test=True, marked=True)
    assert not isinstance(started, TurnedOff), started


@pytest.mark.parametrize("decided", RESENT)
async def test_a_deploy_to_live_again_cut_off_after_its_send_goes_live_on_its_one_request(
    moving: tuple[Versions, dict[str, SystemPlace]], decided: str
):
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    await v.own.planner.control.always_ask(BOB)
    pressed = await again(v, use_case_id, user="carol", method="POST")
    approval_id = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    await stopped_before_it_was_kept(v.own.lab.h.db, approval_id)
    if decided == "after the resend":
        await v.own.planner.work()

    assert (await v.own.planner.approve(approval_id)).status_code == 201
    await v.own.planner.work()

    subject = again_of(use_case_id)
    assert await deploy_requests(v.own.lab.h.db, subject) == [(approval_id, None)]
    record = await v.own.planner.deploys.of_subject(subject)
    assert record is not None
    assert (record.state, record.approval_id, record.approved_by) == ("on", approval_id, "bob")


async def test_places_that_moved_again_are_refused_before_the_deploy_kept_its_request(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """The safety review of one press, one request: Jira moved again since Carol's press, and the
    platform has yet to keep the request it sent. Bob would approve places that aren't today's."""
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    await v.own.planner.control.always_ask(BOB)
    pressed = await again(v, use_case_id, user="carol", method="POST")
    stale = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    await stopped_before_it_was_kept(v.own.lab.h.db, stale)
    held["Jira"] = SystemPlace("Jira", "https://third.example.test", held["Jira"].account)

    async def bob_is_refused() -> None:
        page = (await v.call("bob", "GET", f"/api/v1/deploy-approvals/{stale}")).json()
        assert (page["you_can_decide"], page["why_not"]) == (False, MOVED_AGAIN)
        assert [m["address"] for m in page["again"]["moved"]] == [ELSEWHERE], "as it was pressed"
        refused = await v.own.planner.approve(stale)
        assert (refused.status_code, refused.json()["detail"]) == (403, MOVED_AGAIN)

    await bob_is_refused()
    await v.own.planner.work()
    await bob_is_refused()

    assert (await v.view(use_case_id))["state"] == "changed_outside"
    anew = await again(v, use_case_id, user="carol", method="POST")
    fresh = anew.json()["approval_link"].rsplit("/", 1)[-1]
    assert fresh != stale, "a new press asks with today's places"
    assert (await v.own.planner.approve(fresh)).status_code == 201


async def test_presses_at_the_same_moment_are_each_answered_and_make_one_request(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """I20: seven presses at the same moment used up the platform's database connections, and
    some failed after 30 seconds."""
    v, held = moving
    use_case_id, _ = await off_for_jira(v, held)
    await v.own.planner.control.always_ask(BOB)

    codes = await pressed_at_once(lambda: again(v, use_case_id, user="carol", method="POST"))

    assert sorted(codes) == [200] + [409] * (PRESSES_AT_ONCE - 1)
    db = v.own.lab.h.db
    assert len(await deploy_requests(db, again_of(use_case_id))) == 1
    assert await deploys_of(db, again_of(use_case_id)) == 1


@pytest.mark.parametrize("step", ["waiting", "approved"])
async def test_safety_its_yes_holds_when_a_release_digests_the_version_again(
    moving: tuple[Versions, dict[str, SystemPlace]], monkeypatch: pytest.MonkeyPatch, step: str
):
    """ADR 0061, amended for I28: Deploy to live again was asked for with the version's digest. A
    release that only works that digest out again, from the same stored document, keeps the
    yes, so the deploy goes live rather than being refused or failing as changed."""
    v, held = moving
    with monkeypatch.context() as earlier_release:
        earlier_release.setattr(versions, "SETTING_FILLS", {})
        use_case_id, _ = await off_for_jira(v, held)
        await v.own.planner.control.always_ask(BOB)
        pressed = await again(v, use_case_id, user="carol", method="POST")
        assert pressed.status_code == 200, pressed.text
        assert pressed.json()["why_not_deploy"] == WAITING
    deploy = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert deploy is not None and deploy.approval_id is not None
    if step == "approved":
        decided = await v.own.planner.approve(deploy.approval_id, user="bob")
        assert decided.status_code == 201, decided.text
        await v.own.planner.approvals.work_once()

    async with v.own.lab.h.db.transaction("builder") as uow:
        assert await versions.digest_again(uow.conn, use_case_id), "it digests otherwise now"

    if step == "waiting":
        decided = await v.own.planner.approve(deploy.approval_id, user="bob")
        assert decided.status_code == 201, decided.text
    await v.own.planner.work()
    record = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert record is not None and (record.state, record.words) == ("on", None)


async def test_a_put_back_draft_is_still_the_version_in_use_after_a_release_digests_it_again(
    moving: tuple[Versions, dict[str, SystemPlace]], monkeypatch: pytest.MonkeyPatch
):
    """I28, suspected and true: the record of a version put back over n8n's draft kept the old
    digest when a release worked the version's digest out again, so Deploy to live again read
    n8n's draft as changed in n8n and never went live."""
    v, held = moving
    with monkeypatch.context() as earlier_release:
        earlier_release.setattr(versions, "SETTING_FILLS", {})
        use_case_id, workflow_id = await made(v.own, on=True)
        v.n8n.save_draft(workflow_id, lambda workflow: None)
        put = v.n8n.workflows[workflow_id]["versionId"]
        in_use = await v.own.row(
            "SELECT v.version, v.digest, d.deploy_id FROM builder.use_cases u"
            " JOIN builder.use_case_versions v ON v.use_case_id = u.use_case_id"
            " AND v.version = u.current_version JOIN builder.deploys d"
            " ON d.use_case_id = u.use_case_id AND d.state = 'on' WHERE u.use_case_id = %s",
            use_case_id,
        )
        assert in_use is not None
        async with v.own.lab.h.db.transaction("builder") as uow:
            await uow.conn.execute(
                "INSERT INTO builder.drafts_put_back"
                " (n8n_version_id, use_case_id, version, digest, deploy_id, put_at)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    put,
                    use_case_id,
                    in_use["version"],
                    in_use["digest"],
                    in_use["deploy_id"],
                    uow.now,
                ),
            )
            await uow.conn.execute(
                "UPDATE builder.use_cases SET n8n_draft_id = %s WHERE use_case_id = %s",
                (put, use_case_id),
            )
    held["Jira"] = SystemPlace("Jira", ELSEWHERE, held["Jira"].account)
    assert await sweep_of(v.builder.sweep).sweep() == [Drifted(use_case_id, (JIRA_MOVED,))]
    assert await v.own.row(
        "SELECT 1 FROM builder.use_case_versions WHERE use_case_id = %s AND digest <> %s",
        use_case_id,
        in_use["digest"],
    ), "the sweep worked its digest out again"

    await v.own.planner.approval_off()
    pressed = await again(v, use_case_id, method="POST")
    assert pressed.status_code == 200, pressed.text
    await v.own.planner.work()
    testing = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert testing is not None and testing.words != CHANGED_IN_N8N
    assert testing.state in ("moved", "tested", "on"), testing
