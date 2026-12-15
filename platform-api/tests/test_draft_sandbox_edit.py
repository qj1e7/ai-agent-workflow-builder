"""Edit in the sandbox for a Planner-built draft (ADR 0058, amended 9 Dec 2026, I1). A draft the
Planner laid out opens in the sandbox n8n as a live workflow's change does. Done keeps the
read-back as the draft's next version, still a draft, and tries it on practice systems. The
platform's n8n never holds it until the draft's own Deploy to live, which an Approver who isn't
a party approves, and the person who edited it is a party."""

from collections.abc import AsyncIterator, Callable
from copy import deepcopy
from typing import Any

import pytest

from platform_api.builder import changes as changes_module
from platform_api.builder.changes import (
    DRAFT_DEPLOYS_ITSELF,
    FLAGGED,
    GONE,
    NOT_FROM_HERE,
    STALE,
    kept_as_draft,
)
from platform_api.builder.layout import schedule_rule
from platform_api.builder.versions import changes_between, schedule_of
from platform_api.db import json
from platform_api.orchestration import ScheduleBook, workflow_digest
from platform_api.orchestration.schedule import Schedule
from tests.support import BOB, TEAM_ZONE
from tests.test_changes import ChangeLab, held_off, lab_of, renamed_read
from tests.test_deployed_turn_on import drafted
from tests.test_drafted_simulations import Driver
from tests.test_drafted_workflows import Sandbox
from tests.test_n8n_builder import BODY
from tests.test_n8n_versions import Versions, at_seven_thirty, lab, v

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]


FRIDAY = {"day": "friday", "at": "17:30"}


@pytest.fixture
async def c(v: Versions) -> AsyncIterator[ChangeLab]:
    """The changes beside the Planner's own Deploy to live, wired as the platform wires them."""
    made = lab_of(v, Sandbox(), Driver())
    planner = v.own.planner
    planner.drafted.serve_side(made.changes)
    made.changes.when_draft_changed(v.own.lab.app.state.planner_deploys.draft_changed)
    v.own.lab.app.state.drafted = planner.drafted
    yield made


async def planner_draft(c: ChangeLab) -> str:
    """Alice set up a release check from the Planner's card. It stays a draft: nothing is in the
    platform's n8n, and approval is on."""
    created = await c.v.own.create()
    assert created.status_code == 201, created.text
    await c.control.always_ask(BOB)
    return str(created.json()["use_case_id"])


async def version(c: ChangeLab, use_case_id: str, number: int) -> dict[str, Any] | None:
    return await c.v.own.row(
        "SELECT made, made_by, n8n_version_id, document, digest FROM builder.use_case_versions"
        " WHERE use_case_id = %s AND version = %s",
        use_case_id,
        number,
    )


async def edit(
    c: ChangeLab,
    use_case_id: str,
    user: str,
    how: Callable[[dict[str, Any]], None] = at_seven_thirty,
) -> dict[str, Any]:
    change = await c.open(use_case_id, user)
    c.edit(change, how)
    return await c.done(change, user)


async def edited(c: ChangeLab, user: str = "carol") -> tuple[str, dict[str, Any]]:
    """The draft, edited in the sandbox by `user` to run at 7:30, and Done pressed."""
    use_case_id = await planner_draft(c)
    return use_case_id, await edit(c, use_case_id, user)


def at_nine(workflow: dict[str, Any]) -> None:
    for node in workflow["nodes"]:
        if node["type"] == "n8n-nodes-base.scheduleTrigger":
            node["parameters"] = schedule_rule(Schedule("every_day", "09:00", TEAM_ZONE))


async def now_an_approver(c: ChangeLab, person: str) -> None:
    async with c.v.own.lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_approver = true WHERE id = %s", (person,)
        )


async def sent(c: ChangeLab, use_case_id: str, user: str = "alice") -> str:
    """Deploy to live pressed on the draft, and the request it waits on."""
    planner = c.v.own.planner
    pressed = await planner.press(use_case_id, user)
    assert pressed.status_code == 200, pressed.text
    await planner.work()
    link = (await planner.read(use_case_id))["approval_link"]
    assert link is not None, "it waits for an Approver"
    return link.rsplit("/", 1)[1]


async def saves_the_time(c: ChangeLab, use_case_id: str, user: str, version: int) -> Any:
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    return await c.call(user, "PUT", path, {**FRIDAY, "expected_version": version})


async def current(c: ChangeLab, use_case_id: str) -> int:
    row = await c.v.own.row(
        "SELECT current_version FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert row is not None
    return int(row["current_version"])


async def authors(c: ChangeLab, use_case_id: str, number: int) -> set[str]:
    row = await c.v.own.row(
        "SELECT also FROM builder.use_case_versions WHERE use_case_id = %s AND version = %s",
        use_case_id,
        number,
    )
    assert row is not None
    return {a["by"] for a in row["also"]}


# Test 1: it opens in the sandbox


async def test_an_operator_opens_a_planner_draft_in_the_sandbox(c: ChangeLab):
    use_case_id = await planner_draft(c)
    sent = len(c.v.n8n.workflows)

    offer = (await c.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}/change")).json()
    change = await c.open(use_case_id, "carol")
    bob = await c.call("bob", "POST", f"/api/v1/use-cases/{use_case_id}/changes")

    assert (offer["can_change"], offer["why_not"]) == (True, None)
    assert (change["state"], change["base_version"]) == ("open", 1)
    assert change["editor_url"], "the draft's blocks, in Carol's space in the sandbox"
    assert bob.status_code == 403, "an Approver never edits a workflow"
    assert len(c.v.n8n.workflows) == sent, "the platform's n8n holds nothing new"


# Test 2: Done keeps the next version of the draft


async def test_done_keeps_the_read_back_as_the_draft_s_next_version(c: ChangeLab):
    use_case_id, done = await edited(c)

    assert done["said"] == kept_as_draft(2)
    row = await c.v.own.row(
        "SELECT draft, current_version FROM builder.use_cases WHERE use_case_id = %s",
        use_case_id,
    )
    assert row == {"draft": True, "current_version": 2}, "still a draft"
    second = await version(c, use_case_id, 2)
    assert second is not None
    assert (second["made"], second["made_by"], second["n8n_version_id"]) == (
        "changed",
        "carol",
        None,
    ), "made by Carol, held by nothing"
    first = await version(c, use_case_id, 1)
    assert first is not None
    assert changes_between(first["document"], second["document"]) == ["Now runs every day at 7:30."]


async def test_the_draft_s_versions_list_the_edit_with_who_made_it_and_what_changed(c: ChangeLab):
    """Walk, 12 Dec 2026: after Done, the draft's page showed a Versions heading with no rows,
    because no draft listed its versions. The person sees their edit kept as a version, made by
    them, with what it changed. A draft runs nothing, so none of its versions is in use."""
    use_case_id, _ = await edited(c)

    listed = (await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")).json()

    newest, first = listed["versions"]
    assert {k: newest[k] for k in ("version", "made", "by", "changes", "running")} == {
        "version": 2,
        "made": "changed",
        "by": "carol",
        "changes": ["Now runs every day at 7:30."],
        "running": False,
    }
    assert (first["version"], first["running"]) == (1, False)


async def test_the_draft_s_page_says_when_the_edited_version_runs(c: ChangeLab):
    """Principle 7: the page says what Deploy to live would put in n8n, the edited version."""
    use_case_id, _ = await edited(c)

    shown = await c.v.view(use_case_id)

    assert (shown["state"], shown["schedule"]["day"], shown["schedule"]["at"]) == (
        "draft",
        "every_day",
        "07:30",
    )


async def test_done_tries_the_new_version_on_practice_systems(c: ChangeLab):
    use_case_id, _ = await edited(c)
    second = await version(c, use_case_id, 2)
    assert second is not None
    tried = await c.simulations.view(workflow_digest(second["document"]), True)
    assert tried.state in ("running", "done")


async def test_done_on_a_draft_with_nothing_changed_keeps_nothing(c: ChangeLab):
    use_case_id = await planner_draft(c)
    change = await c.open(use_case_id, "carol")

    r = await c.call("carol", "POST", f"/api/v1/changes/{change['change_id']}/done")

    assert r.status_code == 409
    assert (await version(c, use_case_id, 2)) is None


# Test 3: Deploy to live asks an Approver, and the editor is a party


async def test_the_draft_s_deploy_asks_an_approver_and_its_editor_is_a_party(c: ChangeLab):
    use_case_id, _ = await edited(c, "carol")
    planner = c.v.own.planner

    pressed = await planner.press(use_case_id, "alice")
    assert pressed.status_code == 200, pressed.text
    await planner.work()

    deploy = await planner.deploys.of_subject(use_case_id)
    assert deploy is not None and deploy.state == "waiting", "it waits for an Approver"
    assert deploy.revision == 2
    ask = await c.v.own.lab.app.state.planner_deploys.ask(deploy)
    assert "carol" in ask.parties and "alice" in ask.parties


async def test_safety_everyone_who_edited_the_draft_is_a_party_to_its_deploy(c: ChangeLab):
    """Nobody approves their own work. Carol edits version 2 and Alice edits version 3, so version
    3 holds Carol's blocks too, and Carol, an Approver by now, can't approve it."""
    use_case_id, _ = await edited(c, "carol")
    await edit(c, use_case_id, "alice", at_nine)
    await now_an_approver(c, "carol")
    approval_id = await sent(c, use_case_id)

    carol = await c.v.own.planner.approve(approval_id, user="carol")
    bob = await c.v.own.planner.approve(approval_id, user="bob")

    assert carol.status_code == 403, "her blocks are in it"
    assert bob.status_code == 201, bob.text


async def test_safety_an_editor_kept_only_as_the_version_s_maker_is_still_a_party(c: ChangeLab):
    """A version kept before its editor was written among its authors names them only as the
    person who made it. They stay a party to its Deploy to live."""
    use_case_id, _ = await edited(c, "carol")
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET also = '[]' WHERE use_case_id = %s"
            " AND version = 2 AND made = 'changed' AND made_by = 'carol'",
            (use_case_id,),
        )
    assert await authors(c, use_case_id, 2) == set()
    await now_an_approver(c, "carol")
    approval_id = await sent(c, use_case_id)

    assert (await c.v.own.planner.approve(approval_id, user="carol")).status_code == 403


async def test_safety_the_last_editor_can_t_approve_their_own_edit(c: ChangeLab):
    use_case_id, _ = await edited(c, "carol")
    await now_an_approver(c, "carol")
    approval_id = await sent(c, use_case_id)

    assert (await c.v.own.planner.approve(approval_id, user="carol")).status_code == 403


async def test_safety_whoever_saved_the_draft_s_time_stays_a_party_after_an_edit(c: ChangeLab):
    """I8 made the saver a party to the version they saved the time on. The next version keeps
    that time's version as its start, so they stay one."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    await c.control.always_ask(BOB)
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    await edit(c, use_case_id, "carol")
    approval_id = await sent(c, use_case_id, "carol")

    assert (await c.v.own.planner.approve(approval_id, user="alice")).status_code == 403
    assert (await c.v.own.planner.approve(approval_id, user="bob")).status_code == 201


async def test_an_edit_that_changes_the_time_names_its_editor_under_when(c: ChangeLab):
    """Walk, 12 Dec 2026: Alice saved the time on Carol's draft, then Carol moved it in the
    sandbox. The page said "Set by Alice", who never set the new time, and "A scheduled run
    starts as Alice", though a draft runs nothing until someone deploys it. A time changed in the
    sandbox is saved as a time saved on the page is, so its editor owns the schedule
    (principle 7)."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Alice"

    await edit(c, use_case_id, "carol")

    schedule = (await c.v.view(use_case_id))["schedule"]
    assert (schedule["at"], schedule["owner_name"], schedule["starts_as"]) == (
        "07:30",
        "Carol",
        None,
    )


async def test_a_time_saved_on_the_page_after_done_names_its_saver(c: ChangeLab):
    """Done saves its editor's time under the workflow's lock, before it lets go, so a time
    someone saves on the page once Done has kept its version is the one When names (review, 12
    Dec 2026)."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    saved: list[int] = []

    async def alice_saves_hers(changed: str) -> None:
        if changed == use_case_id and not saved:
            saved.append((await saves_the_time(c, use_case_id, "alice", 2)).status_code)

    c.changes.when_draft_changed(alice_saves_hers)

    await edit(c, use_case_id, "carol")

    schedule = (await c.v.view(use_case_id))["schedule"]
    assert saved == [200]
    assert (schedule["at"], schedule["owner_name"]) == ("17:30", "Alice")


async def test_a_time_done_can_t_save_keeps_nothing(c: ChangeLab, monkeypatch: pytest.MonkeyPatch):
    """When the editor's time can't be saved, Done fails and keeps no version, so When never
    names whoever set the time before (review, 12 Dec 2026)."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    change = await c.open(use_case_id, "carol")
    c.edit(change, at_seven_thirty)

    async def down(*_: object) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(ScheduleBook, "save", down)
    with pytest.raises(RuntimeError):
        await c.call("carol", "POST", f"/api/v1/changes/{change['change_id']}/done")
    monkeypatch.undo()

    assert await current(c, use_case_id) == 1
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Alice"


async def test_an_edit_that_keeps_the_time_keeps_whoever_set_it(c: ChangeLab):
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200

    await edit(c, use_case_id, "carol", renamed_read)

    schedule = (await c.v.view(use_case_id))["schedule"]
    assert (schedule["at"], schedule["owner_name"]) == ("17:30", "Alice")


async def test_a_scheduled_run_of_the_live_draft_starts_as_whoever_deployed_it(c: ChangeLab):
    """D5: a scheduled run starts as whoever put the version in use live, here Alice, who pressed
    Deploy to live on Carol's edit. The page names her, not whoever owns the schedule."""
    use_case_id, _ = await edited(c, "carol")
    approval_id = await sent(c, use_case_id, "alice")
    assert (await c.v.own.planner.approve(approval_id, user="bob")).status_code == 201
    await c.v.own.planner.work()

    schedule = (await c.v.view(use_case_id))["schedule"]

    assert (schedule["owner_name"], schedule["starts_as"]) == ("Carol", "alice")


async def test_safety_an_editor_stays_an_author_once_the_draft_is_live(c: ChangeLab):
    """A run's write steps ask Approvers who aren't its authors (ADR 0026). Carol wrote the
    blocks, Alice edited them after and pressed, so a run of the live version is their work."""
    use_case_id, _ = await edited(c, "carol")
    await edit(c, use_case_id, "alice", at_nine)
    assert await authors(c, use_case_id, 3) == {"carol", "alice"}

    approval_id = await sent(c, use_case_id)
    assert (await c.v.own.planner.approve(approval_id)).status_code == 201
    await c.v.own.planner.work()

    row = await c.v.own.row(
        "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert row is not None
    assert {"carol", "alice"} <= await c.v.parties(use_case_id, 3, row["n8n_workflow_id"])


# Test 4: what goes live is the edited version, and only after that yes


async def test_bob_s_yes_takes_the_edited_draft_live(c: ChangeLab):
    use_case_id, _ = await edited(c, "carol")
    approval_id = await sent(c, use_case_id)
    assert all(held["activeVersionId"] is None for held in c.v.n8n.workflows.values())

    approved = await c.v.own.planner.approve(approval_id, user="bob")
    assert approved.status_code == 201, approved.text
    await c.v.own.planner.work()

    shown = await c.v.view(use_case_id)
    assert (shown["state"], shown["version"], shown["schedule"]["at"]) == ("on", 2, "07:30")
    second = await version(c, use_case_id, 2)
    assert second is not None and second["n8n_version_id"] is not None
    row = await c.v.own.row(
        "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert row is not None
    held = c.v.n8n.workflows[row["n8n_workflow_id"]]
    assert held["activeVersionId"] == second["n8n_version_id"]
    runs_at = schedule_of(held, TEAM_ZONE)
    assert runs_at is not None and runs_at.at == "07:30", "n8n runs what Carol drew and Bob read"
    listed = (await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")).json()
    newest = listed["versions"][0]
    assert (newest["by"], newest["made"]) == ("carol", "changed")
    assert newest["changes"] == ["Now runs every day at 7:30."], "compared with the draft before"


async def test_safety_a_banned_block_added_in_the_sandbox_is_refused_at_done(c: ChangeLab):
    """It would never pass Deploy to live, and a draft has no way back to the version before. So
    Done keeps nothing, says why, and the copy is back in Carol's space to put right."""
    use_case_id = await planner_draft(c)
    change = await c.open(use_case_id, "carol")
    c.edit(change, held_off)

    refused = await c.call("carol", "POST", f"/api/v1/changes/{change['change_id']}/done")

    assert refused.status_code == 409
    why = refused.json()["detail"]
    assert why.startswith(FLAGGED) and "“Run another workflow”" in why, why
    assert await version(c, use_case_id, 2) is None
    assert await current(c, use_case_id) == 1
    open_still = await c.change(change["change_id"], "carol")
    assert (open_still["state"], open_still["can_done"]) == ("open", True)

    def put_right(workflow: dict[str, Any]) -> None:
        workflow["nodes"] = [n for n in workflow["nodes"] if n["name"] != "Run another workflow"]
        at_seven_thirty(workflow)

    c.edit(open_still, put_right)
    assert (await c.done(open_still, "carol"))["said"] == kept_as_draft(2)


async def test_roll_back_to_a_version_n8n_never_held_is_refused(c: ChangeLab):
    """While it is a draft there is nothing to roll back. Once version 2 is live, version 1 still
    never went through Deploy to live, so nothing puts it in n8n."""
    use_case_id, _ = await edited(c)

    draft = await c.v.rollback("alice", use_case_id, 2, 2)
    assert draft.status_code == 404, draft.text

    approval_id = await sent(c, use_case_id)
    assert (await c.v.own.planner.approve(approval_id)).status_code == 201
    await c.v.own.planner.work()
    live = await c.v.rollback("alice", use_case_id, 1, 2)

    assert live.status_code == 404, live.text
    assert await current(c, use_case_id) == 2
    first = await version(c, use_case_id, 1)
    assert first is not None and first["n8n_version_id"] is None


# Test 5: one version waits at a time


async def test_done_ends_the_request_that_waits_for_the_version_before(c: ChangeLab):
    """Alice sent version 1. Carol's Done makes version 2, so Bob isn't left a request he can't
    approve, and Alice presses again to ask about version 2. Opening the copy changes nothing,
    so the request waits until Done."""
    use_case_id = await planner_draft(c)
    first = await sent(c, use_case_id)
    change = await c.open(use_case_id, "carol")
    assert (await c.v.own.planner.read(use_case_id))["approval_link"] is not None

    c.edit(change, at_seven_thirty)
    await c.done(change, "carol")

    shown = await c.v.own.planner.read(use_case_id)
    assert shown["approval_link"] is None, "it waits for nobody"
    assert shown["can_deploy"], shown["why_not_deploy"]
    assert (await c.v.own.planner.approve(first)).status_code == 403
    await c.v.own.planner.work()
    assert (await c.v.view(use_case_id))["state"] == "draft"
    second = await sent(c, use_case_id)
    assert second != first
    assert (await c.v.own.planner.approve(second)).status_code == 201


async def test_a_time_saved_while_the_copy_is_open_is_never_lost(c: ChangeLab):
    """A time saved on a draft changes its version in place (I8). Carol's copy was made before it
    and doesn't hold it, so her Done would take it out again. It is dropped, as a change to a
    live workflow is once a new version came first."""
    use_case_id = await planner_draft(c)
    change = await c.open(use_case_id, "carol")
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    c.edit(change, at_seven_thirty)

    refused = await c.call("carol", "POST", f"/api/v1/changes/{change['change_id']}/done")

    assert (refused.status_code, refused.json()["detail"]) == (409, STALE)
    assert await current(c, use_case_id) == 1
    assert (await c.v.view(use_case_id))["schedule"]["at"] == "17:30"


async def test_safety_a_done_that_waits_while_the_draft_goes_live_keeps_nothing(
    c: ChangeLab, monkeypatch: pytest.MonkeyPatch
):
    """The safety review of #422. Done waits for the workflow's lock while Bob's yes turns
    version 1 on, since the turn on holds that lock across n8n's answer. Once Done has the lock,
    the workflow is live: Carol's copy of the draft is dropped, nothing is kept, and the version
    Bob approved stays the one in use and the one n8n runs."""
    use_case_id = await planner_draft(c)
    approval_id = await sent(c, use_case_id)
    change = await c.open(use_case_id, "carol")
    c.edit(change, at_seven_thirty)
    real = changes_module.hold_workflow
    went_live = False

    async def waits_while_it_turns_on(conn: Any, key: str, *, alone: bool) -> None:
        nonlocal went_live
        if key == use_case_id and not went_live:
            went_live = True
            yes = await c.v.own.planner.approve(approval_id, user="bob")
            assert yes.status_code == 201, yes.text
            await c.v.own.planner.work()
            row = await c.v.own.row(
                "SELECT draft, current_version FROM builder.use_cases WHERE use_case_id = %s",
                use_case_id,
            )
            assert row == {"draft": False, "current_version": 1}, "version 1 went live meanwhile"
        await real(conn, key, alone=alone)

    monkeypatch.setattr(changes_module, "hold_workflow", waits_while_it_turns_on)
    done = await c.call("carol", "POST", f"/api/v1/changes/{change['change_id']}/done")
    monkeypatch.setattr(changes_module, "hold_workflow", real)

    assert went_live
    assert (done.status_code, done.json().get("detail")) == (409, STALE)
    assert await current(c, use_case_id) == 1, "no version Bob never approved"
    assert await version(c, use_case_id, 2) is None
    shown = await c.v.view(use_case_id)
    assert (shown["state"], shown["version"]) == ("on", 1)
    first = await version(c, use_case_id, 1)
    assert first is not None
    workflow = await c.v.own.row(
        "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert workflow is not None
    held = c.v.n8n.workflows[workflow["n8n_workflow_id"]]
    assert held["activeVersionId"] == first["n8n_version_id"], "n8n runs what Bob approved"
    ended = await c.change(change["change_id"], "carol")
    assert ended["state"] != "checked" and not ended["can_deploy"], "nor a live change"


# Test 6: which drafts


async def gone_in_n8n(c: ChangeLab, use_case_id: str) -> None:
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET deleted_in_n8n_at = %s WHERE use_case_id = %s",
            (uow.now, use_case_id),
        )


async def test_safety_done_never_keeps_a_draft_s_copy_as_a_live_change(c: ChangeLab):
    """A draft the page can't keep a version of, here one n8n lost while the copy was open, is
    refused at Done. Its read-back never becomes a change that Deploy to live could press."""
    use_case_id = await planner_draft(c)
    change = await c.open(use_case_id, "carol")
    c.edit(change, at_nine)
    await gone_in_n8n(c, use_case_id)

    done = await c.call("carol", "POST", f"/api/v1/changes/{change['change_id']}/done")

    assert (done.status_code, done.json()["detail"]) == (409, GONE)
    shown = await c.change(change["change_id"], "carol")
    assert (shown["state"], shown["can_deploy"]) == ("open", False), "nothing was kept"
    assert await current(c, use_case_id) == 1


async def kept_as_a_change(c: ChangeLab, use_case_id: str) -> tuple[dict[str, Any], str]:
    """A draft's read-back kept as a change, checked, as a Done before this fix kept it."""
    change = await c.open(use_case_id, "carol")
    copy = deepcopy(c.sandbox.held[change["editor_url"].rsplit("/", 1)[-1]])
    at_nine(copy)
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.changes SET document = %s, digest = %s, grade = 'can_run',"
            " findings = '[]', read_back_at = %s WHERE change_id = %s",
            (json(copy), workflow_digest(copy), uow.now, change["change_id"]),
        )
        claimed = await c.simulations.claim(uow.conn, copy, uow.now)
    await c.simulations.start(claimed)
    await c.simulations.settle()
    return change, workflow_digest(copy)


async def test_safety_a_change_of_a_draft_never_deploys_as_a_live_change(c: ChangeLab):
    """Should a draft's read-back ever be kept as a change, the change's Deploy to live is
    refused: a draft goes live only through its own."""
    use_case_id = await planner_draft(c)
    change, _ = await kept_as_a_change(c, use_case_id)

    shown = await c.change(change["change_id"], "carol")
    pressed = await c.press(shown, "carol")

    assert shown["can_deploy"] is False, "no button that would be refused"
    assert (pressed.status_code, pressed.json()["detail"]) == (409, DRAFT_DEPLOYS_ITSELF)


async def test_safety_the_deploy_worker_never_moves_a_change_of_a_draft(c: ChangeLab):
    """Where the deploy runs, under the workflow's lock, a change's version is tried and put
    live only on a workflow that is on, paused or changed outside: never on a draft, even for a
    deploy that got past the press. Already so before this fix (`Builder.try_beside` and
    `put_tried_live` take only those states), and kept so by this test."""
    use_case_id = await planner_draft(c)
    change, digest = await kept_as_a_change(c, use_case_id)
    held = deepcopy(c.v.n8n.workflows)
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, subject_id, revision, digest,"
            " state, pressed_by, pressed_at, approval, approval_off_by, approval_off_at,"
            " version) VALUES ('dep_draft', %s, %s, 2, %s, 'approved', 'carol', %s, 'off',"
            " 'bob', %s, 1)",
            (use_case_id, change["change_id"], digest, uow.now, uow.now),
        )

    await c.work()

    deploy = await c.deploy_of(change["change_id"])
    assert deploy.state == "approved", "the builder refuses the try, so it never gets further"
    assert await current(c, use_case_id) == 1, "no version was added"
    draft = await c.v.own.row(
        "SELECT draft FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert draft == {"draft": True}
    assert c.v.n8n.workflows == held, "nothing was written to the platform's n8n"


async def test_a_drafted_workflow_s_draft_is_edited_on_its_own_card_only(c: ChangeLab):
    """A workflow the AI drafter built has its own Edit in the sandbox, whose Done makes its next
    revision. A version made here would be one no Deploy to live sends."""
    use_case_id, _ = await drafted(c.v.own, set_up_before_adr_0061=False)
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        # The drafter's own blocks are laid out from no card, as its deploy keeps them.
        await uow.conn.execute(
            "DELETE FROM builder.use_case_cards WHERE use_case_id = %s", (use_case_id,)
        )

    offer = (await c.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}/change")).json()
    opened = await c.call("carol", "POST", f"/api/v1/use-cases/{use_case_id}/changes")

    assert (offer["can_change"], offer["why_not"]) == (False, NOT_FROM_HERE)
    assert (opened.status_code, opened.json()["detail"]) == (409, NOT_FROM_HERE)


# Test 7: a draft whose deploy's test run failed, so the platform's n8n holds an earlier version


async def its_test_run_fails(c: ChangeLab, use_case_id: str) -> None:
    """Deployed with approval off, and its test run stopped, so it is a draft in the platform's
    n8n. Approval is back on."""
    planner = c.v.own.planner
    planner.runs.fails = True
    await planner.approval_off()
    assert (await planner.press(use_case_id)).status_code == 200
    await planner.work()
    planner.runs.fails = False
    await c.control.always_ask(BOB)


async def edited_after_a_failed_test(c: ChangeLab) -> tuple[str, str]:
    created = await c.v.own.create()
    use_case_id = created.json()["use_case_id"]
    await its_test_run_fails(c, use_case_id)
    await edit(c, use_case_id, "carol")
    row = await c.v.own.row(
        "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert row is not None
    return use_case_id, row["n8n_workflow_id"]


async def test_a_time_is_saved_on_a_version_n8n_doesn_t_hold_yet(c: ChangeLab):
    use_case_id, workflow_id = await edited_after_a_failed_test(c)
    in_n8n = deepcopy(c.v.n8n.workflows[workflow_id]["nodes"])

    saved = await saves_the_time(c, use_case_id, "alice", 2)

    assert saved.status_code == 200, saved.text
    assert (await c.v.view(use_case_id))["schedule"]["at"] == "17:30"
    assert await authors(c, use_case_id, 2) == {"carol", "alice"}
    assert c.v.n8n.workflows[workflow_id]["nodes"] == in_n8n, "only Deploy to live writes there"


async def test_safety_a_restore_never_puts_an_edited_draft_in_the_platform_s_n8n(c: ChangeLab):
    """Delete takes the workflow out of n8n, and Restore puts back the version n8n held. Version 2
    was never there, so only its own Deploy to live puts it there."""
    use_case_id, _ = await edited_after_a_failed_test(c)
    planner = c.v.own.planner
    assert (await planner.move("delete", use_case_id)).status_code == 200
    held = dict(c.v.n8n.workflows)

    assert (await planner.move("restore", use_case_id)).status_code == 200

    assert c.v.n8n.workflows == held, "nothing new in n8n"
    second = await version(c, use_case_id, 2)
    assert second is not None and second["n8n_version_id"] is None
    approval_id = await sent(c, use_case_id)
    assert (await planner.approve(approval_id)).status_code == 201
    await planner.work()
    assert (await c.v.view(use_case_id))["state"] == "on"


async def test_safety_whoever_saves_the_time_on_a_draft_in_n8n_is_a_party(c: ChangeLab):
    """I8's rule for a draft an earlier deploy moved into n8n: the time is their work too."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    use_case_id = created.json()["use_case_id"]
    await its_test_run_fails(c, use_case_id)

    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    approval_id = await sent(c, use_case_id, "carol")

    assert (await c.v.own.planner.approve(approval_id, user="alice")).status_code == 403
