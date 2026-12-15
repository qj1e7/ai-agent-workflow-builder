"""Invariant: only whose work is in the version in use is refused its runs and its deploys, and
nobody ever approves a run or a deploy of a version that holds their own work (ADR 0061, amended
for I28). A roll back's authors are the older version's, the Software watchlist's are its time's,
an owner who took a time over is one of its authors wherever that time runs again, and a save
that is refused adds nobody."""

from typing import Any

import pytest

from platform_api.builder.deploys import Deploys, HeldNow, Passed
from platform_api.builder.service import Builder
from platform_api.builder.watchlist import MovedToN8n, ScheduleSaveIn, WatchlistView
from platform_api.builder.work import settle
from platform_api.db import json
from platform_api.shared import UserId
from tests.invariants.test_no_self_approval_of_a_moved_time import (
    dave_takes_it_over,
    erin_is_an_operator,
    live_with_the_time_dave_took_over,
    lost_after_the_save,
    none_approves_a_scheduled_run,
    saves_a_new_time,
    saves_the_time,
)
from tests.support import ALICE, BOB, CAROL
from tests.test_changes import ChangeLab, renamed_read
from tests.test_draft_sandbox_edit import c, now_an_approver
from tests.test_drafted_workflows import HELD, Rules
from tests.test_n8n_builder import BODY, as_linked
from tests.test_n8n_lifecycle import Workflows
from tests.test_n8n_versions import lab, v, without_start_from_the_portal
from tests.test_watchlist_n8n import Starts, World, watchlist_before_the_move, world

__all__ = ["c", "lab", "v", "world"]

pytestmark = pytest.mark.anyio


async def test_a_roll_back_s_runs_are_the_work_of_the_older_version_s_authors(c: ChangeLab):
    """Alice set the time in version 2 and Dave took it over, which added no version. Carol
    saves a new time, then rolls back to version 2. Its scheduled runs are Alice's and Dave's
    work again, Dave's too though he joined version 2 after it was made, and Bob may decide
    them."""
    use_case_id = await live_with_the_time_dave_took_over(c)
    assert (await saves_a_new_time(c, use_case_id, "carol", 2)).status_code == 200
    rolled = await c.v.rollback("carol", use_case_id, 2, 3)
    assert rolled.status_code == 200, rolled.text
    assert (await c.v.view(use_case_id))["version"] == 4

    await none_approves_a_scheduled_run(c, use_case_id, ("alice", "dave"))


async def test_a_roll_back_s_runs_are_the_work_of_who_took_its_time_over_in_a_later_version(
    c: ChangeLab,
):
    """Alice set the time in version 2. Carol's change renames a block, as version 3, with the
    same time, which Dave then takes over. Erin saves a new time, and Carol rolls back to
    version 2. It runs the time Dave took over, so its scheduled runs are his work too, though
    version 2 was made before he joined, and Bob may decide them."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    planner = c.v.own.planner
    await planner.approval_off()
    assert (await planner.press(use_case_id, "carol")).status_code == 200
    await planner.work()
    await c.control.always_ask(BOB)
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    change = await c.open(use_case_id, "carol")
    c.edit(change, renamed_read)
    await c.done(change, "carol")
    # Done starts the change's practice trial, and Deploy to live waits for it (#489).
    await c.simulations.settle()
    deployed = await c.deploy(change, "carol")
    assert (await c.decide(deployed["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    await c.work()
    assert (await c.v.view(use_case_id))["version"] == 3
    await dave_takes_it_over(c, use_case_id, 3)
    await erin_is_an_operator(c)
    assert (await saves_a_new_time(c, use_case_id, "erin", 3)).status_code == 200
    rolled = await c.v.rollback("carol", use_case_id, 2, 4)
    assert rolled.status_code == 200, rolled.text
    assert (await c.v.view(use_case_id))["version"] == 5

    await none_approves_a_scheduled_run(c, use_case_id, ("alice", "dave"))


async def test_a_time_set_back_is_the_work_of_whoever_had_it_before(c: ChangeLab):
    """Carol saves a new time over the one Dave took over, then saves Dave's time again. It is
    Dave's work as much as hers, so neither approves its scheduled runs."""
    use_case_id = await live_with_the_time_dave_took_over(c)
    assert (await saves_a_new_time(c, use_case_id, "carol", 2)).status_code == 200
    assert (await saves_the_time(c, use_case_id, "carol", 3)).status_code == 200
    assert (await c.v.view(use_case_id))["version"] == 4

    await none_approves_a_scheduled_run(c, use_case_id, ("alice", "dave", "carol"))


async def test_who_took_a_time_over_and_whose_time_it_was_approve_no_deploy_that_keeps_it(
    c: ChangeLab,
):
    """Carol's change renames a block of the live workflow, whose time Alice set and Dave took
    over. The version it deploys keeps their time, so neither approves its Deploy to live, and
    Bob may."""
    use_case_id = await live_with_the_time_dave_took_over(c)
    change = await c.open(use_case_id, "carol")
    c.edit(change, renamed_read)
    await c.done(change, "carol")
    await c.simulations.settle()
    deployed = await c.deploy(change, "carol")
    for person in ("alice", "dave"):
        await now_an_approver(c, person)
        refused = await c.decide(deployed["approval_id"], person)
        assert refused.status_code == 403, (person, refused.text)
    assert (await c.decide(deployed["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    await c.work()
    assert (await c.change(deployed["change_id"]))["state"] == "live"


@pytest.mark.parametrize("time", ["same", "new"])
async def test_a_refused_save_adds_nobody_to_the_version_s_authors(
    c: ChangeLab, monkeypatch: pytest.MonkeyPatch, time: str
):
    """Erin saves a time on the page, the time that runs or a new one, and n8n refuses it. The
    version in use names nobody it didn't before: not Erin, and not Dave, who owns the schedule
    but took it over before the platform kept who did."""
    use_case_id = await live_with_the_time_dave_took_over(c)
    await erin_is_an_operator(c)
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET also = '[]', work = NULL"
            " WHERE use_case_id = %s AND version = 2",
            (use_case_id,),
        )
    before = await authors(c, use_case_id)

    async def no_error_workflow(_: Any) -> None:
        return None

    monkeypatch.setattr(Workflows, "error_workflow_id", no_error_workflow)
    save = saves_the_time if time == "same" else saves_a_new_time
    refused = await save(c, use_case_id, "erin", 2)
    assert refused.status_code != 200, refused.text

    assert await authors(c, use_case_id) == before
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Dave"


async def authors(c: ChangeLab, use_case_id: str) -> tuple[object, object, object]:
    row = await c.v.own.row(
        "SELECT also, work, published_by FROM builder.use_case_versions"
        " WHERE use_case_id = %s AND version = 2",
        use_case_id,
    )
    assert row is not None
    return row["also"], row["work"], row["published_by"]


async def test_the_watchlist_s_checks_are_the_work_of_whose_time_runs(world: World):
    """The Software watchlist has no roll back. Alice takes Carol's Tuesday time over, then
    saves Friday, which is hers alone, so Carol may decide its scheduled checks. Alice then
    saves Tuesday again, which is Carol's work as much as hers, so Carol is a party again."""
    await watchlist_before_the_move(world)
    moved = await world.on_n8n.move_to_n8n()
    assert isinstance(moved, MovedToN8n)
    version = moved.version
    for day in ("tuesday", "friday", "tuesday"):
        at = ScheduleSaveIn(day=day, at="07:30", expected_version=version)
        saved = await world.on_n8n.save_schedule(ALICE, at)
        assert isinstance(saved, WatchlistView) and saved.schedule is not None
        version = saved.version
        parties = await checks_parties(world, moved.workflow_id, version)
        assert ALICE.user_id in parties
        assert (CAROL.user_id in parties) == (day == "tuesday"), day
        assert BOB.user_id not in parties


async def checks_parties(world: World, workflow_id: str, version: int) -> frozenset[UserId]:
    """Who is a party to a scheduled check of `version`, once it is live."""
    unused: Any = None
    await Deploys(world.db, unused, unused, unused, unused, Rules(), HeldNow(HELD)).work_once()
    [row] = await world.rows(
        "SELECT n8n_version_id FROM builder.use_case_versions WHERE version = %s", version
    )
    facts = Builder(world.db, Starts(), world.on_n8n, "", systems=HeldNow(HELD)).facts
    ran = await as_linked(world.db, facts, workflow_id, row["n8n_version_id"])
    assert ran is not None
    return frozenset(ran.parties)


async def test_who_only_deleted_a_block_approves_no_scheduled_run_of_the_version_without_it(
    c: ChangeLab,
):
    """Security review, 13 Dec 2026: on Carol's live workflow, Alice's change only deletes a
    block nothing leads to, Start from the Portal, and Carol presses its Deploy to live. The
    live version holds Alice's removal, so she is a party to its scheduled runs, and Bob may
    decide them."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    planner = c.v.own.planner
    await planner.approval_off()
    assert (await planner.press(use_case_id, "carol")).status_code == 200
    await planner.work()
    await c.control.always_ask(BOB)
    change = await c.open(use_case_id, "alice")
    c.edit(change, without_start_from_the_portal)
    await c.done(change, "alice")
    await c.simulations.settle()
    deployed = await c.deploy(change, "carol")
    assert (await c.decide(deployed["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    await c.work()
    assert (await c.change(deployed["change_id"]))["state"] == "live"

    await none_approves_a_scheduled_run(c, use_case_id, ("alice",))


async def test_who_only_reset_a_setting_is_an_author_while_it_stays_reset(c: ChangeLab):
    """Security review, 13 Dec 2026: Erin's version only drops a setting, and Carol's next one
    changes a block. Both versions hold Erin's removal, so she is one of their authors."""
    use_case_id = await live_with_the_time_dave_took_over(c)
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        for version, made_by, edit in ((3, "erin", "drop"), (4, "carol", "rename")):
            await uow.conn.execute(
                "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
                " instruction, params, created_at, n8n_version_id, grade, document, digest,"
                " also, work) SELECT use_case_id, %s, template, name, instruction, params,"
                " created_at, n8n_version_id, grade, document, digest, also, work"
                " FROM builder.use_case_versions"
                " WHERE use_case_id = %s AND version = %s",
                (version, use_case_id, version - 1),
            )
            row = await (
                await uow.conn.execute(
                    "SELECT document FROM builder.use_case_versions"
                    " WHERE use_case_id = %s AND version = %s",
                    (use_case_id, version),
                )
            ).fetchone()
            assert row is not None
            document = row["document"]
            if edit == "drop":
                assert document["settings"].pop("saveExecutionProgress") is True
            else:
                renamed_read(document)
            await uow.conn.execute(
                "UPDATE builder.use_case_versions SET document = %s"
                " WHERE use_case_id = %s AND version = %s",
                (json(document), use_case_id, version),
            )
            await settle(uow.conn, use_case_id, version, version - 1, [UserId(made_by)])

    for version in (3, 4):
        row = await c.v.own.row(
            "SELECT also FROM builder.use_case_versions WHERE use_case_id = %s AND version = %s",
            use_case_id,
            version,
        )
        assert row is not None
        assert "erin" in {a["by"] for a in row["also"]}, version


async def test_who_took_the_time_over_stays_a_party_when_the_save_is_lost_after_it_went(
    c: ChangeLab,
):
    """Security review, 13 Dec 2026: Erin saves the time Dave took over, before the platform
    kept who took a time over. The schedule saves, in its own transaction, and the page's save
    is then lost. Dave, who owned it, stays a party to its scheduled runs."""
    use_case_id = await live_with_the_time_dave_took_over(c)
    await erin_is_an_operator(c)
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET also = '[]', work = NULL"
            " WHERE use_case_id = %s AND version = 2",
            (use_case_id,),
        )
    with lost_after_the_save(), pytest.raises(RuntimeError):
        await saves_the_time(c, use_case_id, "erin", 2)
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Erin", "the save went"

    await none_approves_a_scheduled_run(c, use_case_id, ("dave", "erin"))
