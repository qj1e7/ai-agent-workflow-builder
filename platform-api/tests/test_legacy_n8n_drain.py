"""The drain of what staff access to the platform's n8n left behind (ADR 0058, as amended 3 Dec
2026), on a fake n8n: a workflow held in someone's space comes home off, and only the version in
use goes live again; a stranded one comes home too; a staff account ends once its live workflows
are off; a record clears only once n8n confirms each step; and until then no write or run acts on
a held workflow, while Pause still works."""

import asyncio
import json
from datetime import timedelta
from typing import Any

import httpx
import pytest

from platform_api.builder.held_before import HELD_BEFORE
from platform_api.legacy_n8n_drain import LegacyN8nDrain
from platform_api.orchestration.workflow_check import NO_ADDRESSES
from platform_api.settings import Context
from platform_api.shared import TEAM_TIME_ZONE, Principal, Role, UserId
from tests.test_draft_turn_on import RUNS_PATH
from tests.test_n8n_access import PLATFORM_PROJECT, in_the_platforms_project, lab, s
from tests.test_n8n_api import api_for
from tests.test_n8n_keys import Keyed, k, member, settled
from tests.test_n8n_lifecycle import Workflows, version_row
from tests.test_n8n_versions import at_seven_thirty

pytestmark = pytest.mark.anyio

__all__ = ["k", "lab", "s"]

ELSEWHERE = "proj-elsewhere"
ALICE = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")


def drain_of(k: Keyed) -> LegacyN8nDrain:
    return LegacyN8nDrain(
        k.s.lab.h.db,
        api_for(k.n8n),
        Workflows(k.n8n, k.s.lab.h.db),
        k.keys,
        TEAM_TIME_ZONE.key,
        NO_ADDRESSES,
    )


def in_project(k: Keyed, workflow_id: str, project: str) -> None:
    workflow = k.n8n.workflows[workflow_id]
    workflow["projectId"] = project
    workflow["shared"] = [{"projectId": project, "role": "workflow:owner"}]


def noted(workflow: dict[str, Any]) -> None:
    workflow["nodes"][0]["notes"] = "changed by Carol in her space"


async def sql(k: Keyed, context: Context, statement: Any, args: tuple[object, ...]) -> None:
    async with k.s.lab.h.db.transaction(context) as uow:
        await uow.conn.execute(statement, args)


async def held_by_carol(k: Keyed, paused: bool = False) -> tuple[str, str, str]:
    """Carol held the workflow in her own n8n space before staff access went, with her staff
    account still there: the use case, the workflow and her n8n user id."""
    await settled(k)
    carol = await member(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    if paused:
        assert (await k.s.lab.move("alice", "pause", use_case_id)).status_code == 200
    in_project(k, workflow_id, k.n8n.personal_project(carol))
    await sql(
        k,
        "builder",
        "UPDATE builder.use_cases SET held_by = 'carol', held_since = now() WHERE use_case_id = %s",
        (use_case_id,),
    )
    await sql(
        k,
        "builder",
        "INSERT INTO builder.n8n_holds (use_case_id, held_by, opened_at)"
        " VALUES (%s, 'carol', now())",
        (use_case_id,),
    )
    await sql(
        k,
        "orchestration",
        "UPDATE orchestration.people SET n8n_access = true, n8n_user_id = %s WHERE id = 'carol'",
        (carol,),
    )
    return use_case_id, workflow_id, carol


async def marks(k: Keyed, use_case_id: str) -> dict[str, Any]:
    row = await k.s.own.row(
        "SELECT u.held_by, u.n8n_stranded_at, h.taken_back_at FROM builder.use_cases u"
        " LEFT JOIN builder.n8n_holds h ON h.use_case_id = u.use_case_id"
        " WHERE u.use_case_id = %s",
        use_case_id,
    )
    assert row is not None
    return row


async def account_of(k: Keyed, person: str = "carol") -> str | None:
    async with k.s.lab.h.db.connection("orchestration") as conn:
        row = await (
            await conn.execute(
                "SELECT n8n_user_id FROM orchestration.people WHERE id = %s", (person,)
            )
        ).fetchone()
    assert row is not None
    return row["n8n_user_id"]


async def test_safety_a_held_workflow_comes_home_and_only_the_version_in_use_goes_live(k: Keyed):
    use_case_id, workflow_id, carol = await held_by_carol(k)
    in_use = (await version_row(k.s.own, use_case_id, 1))["n8n_version_id"]
    hers = k.n8n.publish_as(workflow_id, carol, noted)
    k.n8n.calls.clear()

    drained = await drain_of(k).drain()

    assert drained.taken_back == (use_case_id,)
    assert k.n8n.home_of(workflow_id) == PLATFORM_PROJECT
    assert k.n8n.workflows[workflow_id]["activeVersionId"] == in_use != hers
    calls = k.n8n.calls
    off = calls.index(f"POST /api/v1/workflows/{workflow_id}/unpublish")
    assert off < calls.index(f"PUT /api/v1/workflows/{workflow_id}/transfer"), "off before home"
    held = await marks(k, use_case_id)
    assert (held["held_by"], held["n8n_stranded_at"]) == (None, None)
    assert held["taken_back_at"] is not None, "the hold's record is kept, and closed"
    assert drained.ended == ("carol",) and await account_of(k) is None
    assert k.n8n.deleted_users == [(carol, PLATFORM_PROJECT)]
    assert drained.left == 0
    assert (await k.s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()[
        "state"
    ] == "on"


async def test_a_workflow_paused_before_comes_home_off(k: Keyed):
    use_case_id, workflow_id, carol = await held_by_carol(k, paused=True)
    k.n8n.publish_as(workflow_id, carol, noted)
    assert (await drain_of(k).drain()).taken_back == (use_case_id,)
    assert k.n8n.home_of(workflow_id) == PLATFORM_PROJECT
    assert k.n8n.workflows[workflow_id]["activeVersionId"] is None
    assert (await marks(k, use_case_id))["held_by"] is None


async def test_the_draft_gets_the_platform_s_keys_and_the_approved_settings_back(k: Keyed):
    use_case_id, workflow_id, _ = await held_by_carol(k)
    approved = (await version_row(k.s.own, use_case_id, 1))["document"]["settings"]
    workflow = k.n8n.workflows[workflow_id]
    workflow["settings"] = {**workflow["settings"], "timezone": "Europe/London"}
    for node in workflow["nodes"]:
        node.pop("credentials", None)
    assert (await drain_of(k).drain()).taken_back == (use_case_id,)
    workflow = k.n8n.workflows[workflow_id]
    assert workflow["settings"] == approved
    keyed = [n for n in workflow["nodes"] if "credentials" in n]
    original = [
        n
        for n in (await version_row(k.s.own, use_case_id, 1))["document"]["nodes"]
        if "credentials" in n
    ]
    assert json.dumps([n["credentials"] for n in keyed]) == json.dumps(
        [n["credentials"] for n in original]
    )


async def test_a_stranded_workflow_nobody_holds_comes_home(k: Keyed):
    await settled(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    in_project(k, workflow_id, ELSEWHERE)
    await sql(
        k,
        "builder",
        "UPDATE builder.use_cases SET n8n_stranded_at = now() WHERE use_case_id = %s",
        (use_case_id,),
    )
    drained = await drain_of(k).drain()
    assert (drained.taken_back, drained.left) == ((use_case_id,), 0)
    assert k.n8n.home_of(workflow_id) == PLATFORM_PROJECT
    assert (await marks(k, use_case_id))["n8n_stranded_at"] is None


async def test_a_held_workflow_n8n_no_longer_has_only_loses_its_marks(k: Keyed):
    use_case_id, workflow_id, _ = await held_by_carol(k)
    k.n8n.workflows.pop(workflow_id)
    assert (await drain_of(k).drain()).taken_back == (use_case_id,)
    assert (await marks(k, use_case_id))["held_by"] is None


async def test_safety_n8n_not_answering_clears_nothing_and_the_next_tick_finishes(k: Keyed):
    use_case_id, workflow_id, carol = await held_by_carol(k)
    k.n8n.transfer_answers = [503]
    drain = drain_of(k)
    first = await drain.drain()
    assert (first.taken_back, first.ended, first.left) == ((), (), 2)
    assert (await marks(k, use_case_id))["held_by"] == "carol", "kept until n8n confirms"
    assert await account_of(k) == carol, "her account waits while she still holds a workflow"
    assert k.n8n.deleted_users == []
    second = await drain.drain()
    assert (second.taken_back, second.ended, second.left) == ((use_case_id,), ("carol",), 0)
    assert k.n8n.home_of(workflow_id) == PLATFORM_PROJECT


async def test_safety_an_account_ends_only_once_its_live_workflows_are_off(k: Keyed):
    """n8n moves what the space holds into the platform's project as the account ends, where n8n
    lets a workflow use every key there is, so nothing may arrive there live."""
    await settled(k)
    carol = await member(k)
    space = k.n8n.personal_project(carol)
    hers = k.n8n.add_credential(space, "slackApi")
    _, laid_out = await in_the_platforms_project(k.s)
    document = {
        key: k.n8n.workflows[laid_out][key] for key in ("name", "nodes", "connections", "settings")
    }
    left = k.n8n.make_in(space, document, published_by=carol)
    await sql(
        k,
        "orchestration",
        "UPDATE orchestration.people SET n8n_access = true, n8n_user_id = %s WHERE id = 'carol'",
        (carol,),
    )
    k.n8n.user_delete_answers = [500]
    drain = drain_of(k)
    assert (await drain.drain()).ended == ()
    assert await account_of(k) == carol, "kept until n8n confirms"
    assert (await drain.drain()).ended == ("carol",)
    assert k.n8n.home_of(left) == PLATFORM_PROJECT and not k.n8n.workflows[left]["active"]
    assert await account_of(k) is None
    swept = await k.sweep.sweep()
    assert hers not in {r.id for r in swept.removed}, "her key is kept unused, never deleted"


async def test_the_drain_stops_once_nothing_is_left(k: Keyed, caplog: pytest.LogCaptureFixture):
    use_case_id, _, _ = await held_by_carol(k)
    k.n8n.transfer_answers = [503]
    stop = asyncio.Event()
    await asyncio.wait_for(drain_of(k).drain_forever(stop, every=timedelta(0)), 10)
    assert not stop.is_set(), "it stopped itself"
    assert (await marks(k, use_case_id))["held_by"] is None
    assert "the legacy n8n drain has nothing left" in caplog.text


async def runs(k: Keyed, use_case_id: str, test: bool) -> httpx.Response:
    path = f"/api/v1/use-cases/{use_case_id}/runs"
    return await k.s.lab.call("alice", "POST", path, {"test": test}, template=RUNS_PATH)


async def test_safety_nothing_acts_on_a_held_workflow_until_it_is_back_but_pause(k: Keyed):
    use_case_id, _, _ = await held_by_carol(k)
    schedule = {"day": "monday", "at": "07:30", "via": "page", "expected_version": 1}
    refused = [
        await runs(k, use_case_id, test=True),
        await runs(k, use_case_id, test=False),
        await k.s.call("alice", "PUT", f"/api/v1/use-cases/{use_case_id}/schedule", schedule),
        await k.s.lab.move("alice", "delete", use_case_id),
    ]
    assert [(r.status_code, r.json()["detail"]) for r in refused] == [(409, HELD_BEFORE)] * 4
    assert (await k.s.lab.move("alice", "pause", use_case_id)).status_code == 200, "Pause works"
    resumed = await k.s.lab.move("alice", "resume", use_case_id)
    assert (resumed.status_code, resumed.json()["detail"]) == (409, HELD_BEFORE)
    document = (await version_row(k.s.own, use_case_id, 1))["document"]
    tried = await k.s.lab.builder.try_beside(use_case_id, document, ALICE, 1)
    assert tried == HELD_BEFORE
    await drain_of(k).drain()
    assert (await k.s.lab.move("alice", "resume", use_case_id)).status_code == 200
    saved = await k.s.call("alice", "PUT", f"/api/v1/use-cases/{use_case_id}/schedule", schedule)
    assert saved.status_code == 200, saved.text


async def test_safety_a_workflow_published_between_the_turn_off_and_the_delete_ends_up_off(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    """n8n's public API can't disable a member or end their sessions, so Carol could publish
    again after the turn-off. What came from her space is read after the delete and taken off,
    and her record stays until n8n shows each of them off, after a restart too."""
    await settled(k)
    carol = await member(k)
    space = k.n8n.personal_project(carol)
    _, laid_out = await in_the_platforms_project(k.s)
    kept = ("name", "nodes", "connections", "settings")
    document = {key: k.n8n.workflows[laid_out][key] for key in kept}
    hers = k.n8n.make_in(space, document)
    await sql(
        k,
        "orchestration",
        "UPDATE orchestration.people SET n8n_access = true, n8n_user_id = %s WHERE id = 'carol'",
        (carol,),
    )
    api = api_for(k.n8n)
    delete = api.delete_user
    late: list[str] = []

    async def published_just_before(user_id: str, transfer_to: str) -> None:
        k.n8n.publish_as(hers, carol, noted)
        late.append(k.n8n.make_in(space, document, published_by=carol))
        k.n8n.unpublish_answers = [502]
        await delete(user_id, transfer_to)

    monkeypatch.setattr(api, "delete_user", published_just_before)
    drain = LegacyN8nDrain(
        k.s.lab.h.db, api, Workflows(k.n8n, k.s.lab.h.db), k.keys, TEAM_TIME_ZONE.key, NO_ADDRESSES
    )
    assert (await drain.drain()).ended == ()
    assert await account_of(k) == carol, "kept until n8n shows each one off"
    assert k.n8n.deleted_users == [(carol, PLATFORM_PROJECT)]

    restarted = await drain_of(k).drain()

    assert restarted.ended == ("carol",)
    for workflow_id in (hers, *late):
        assert k.n8n.home_of(workflow_id) == PLATFORM_PROJECT
        assert k.n8n.workflows[workflow_id]["activeVersionId"] is None, workflow_id
    assert k.n8n.workflows[laid_out]["activeVersionId"] is not None, "a use case's stays on"
    assert await account_of(k) is None


async def test_safety_a_held_workflow_whose_version_in_use_n8n_changed_comes_home_off(
    k: Keyed, caplog: pytest.LogCaptureFixture
):
    """n8n holds the version in use by its id, but someone could have changed what that id runs.
    The drain compares what n8n would run with the run digest the platform recorded, and leaves
    the workflow off when they differ."""
    use_case_id, workflow_id, _ = await held_by_carol(k)
    in_use = (await version_row(k.s.own, use_case_id, 1))["n8n_version_id"]
    at_seven_thirty(k.n8n.history[workflow_id][in_use])

    assert (await drain_of(k).drain()).taken_back == (use_case_id,)

    assert k.n8n.home_of(workflow_id) == PLATFORM_PROJECT
    assert k.n8n.workflows[workflow_id]["activeVersionId"] is None, "it stays off"
    assert f"left {workflow_id} off in n8n: what n8n would run isn't" in caplog.text
