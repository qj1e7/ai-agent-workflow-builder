"""Nothing runs in the platform's n8n that the platform didn't put live (ADR 0058, decision 5). The
versions sweep takes off a draft n8n runs, and each live workflow in the platform's project that
is neither a workflow's nor the platform's own, and names each in its log."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from platform_api.bootstrap import LoadedWorkflow, record_status
from platform_api.builder.deploys import APPROVED_JIRA, HeldNow, SystemPlace
from platform_api.builder.redeploys import TURN_BACK_ON
from platform_api.builder.sweep import Drifted, VersionsSweep, strangers, what_moved
from platform_api.db import json
from platform_api.orchestration.workflow_check import ERROR_WORKFLOW as ERROR_WORKFLOW_NAME
from platform_api.orchestration.workflow_check import platform_document
from platform_api.shared import TEAM_TIME_ZONE
from tests.fake_n8n import OWNER_ID, FakeN8n
from tests.test_builder_lifecycle import Lab
from tests.test_drafted_workflows import HELD
from tests.test_n8n_access import PLATFORM_PROJECT, InN8n, in_the_platforms_project, s
from tests.test_n8n_builder import ERROR_WORKFLOW, N8nLab
from tests.test_n8n_lifecycle import Workflows, made
from tests.test_n8n_versions import (
    DAVE_IN_N8N,
    Accounts,
    Requests,
    Versions,
    at_seven_thirty,
    lab,
    on_n8n,
    v,
)
from tests.test_put_back import put_back

pytestmark = pytest.mark.anyio

__all__ = ["lab", "s", "v"]


def sweep_of(sweep: VersionsSweep | None) -> VersionsSweep:
    assert sweep is not None
    return sweep


async def test_safety_a_draft_n8n_runs_is_taken_off(v: Versions, caplog: pytest.LogCaptureFixture):
    use_case_id, workflow_id = await made(v.own)
    assert (await v.view(use_case_id))["state"] == "draft"
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, at_seven_thirty)

    assert await sweep_of(v.builder.sweep).sweep() == []

    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None
    assert (await v.view(use_case_id))["state"] == "draft", "still a draft, never marked"
    assert f"n8n ran {use_case_id}, a draft nobody has turned on: off again" in caplog.text


def document_of(s: InN8n, workflow_id: str, name: str) -> dict[str, Any]:
    held = s.n8n.workflows[workflow_id]
    return {**{key: held[key] for key in ("nodes", "connections", "settings")}, "name": name}


async def test_safety_a_live_workflow_neither_a_workflow_s_nor_the_platform_s_is_taken_off(
    s: InN8n, caplog: pytest.LogCaptureFixture
):
    use_case_id, ours = await in_the_platforms_project(s)
    stranger = s.n8n.make_in(
        PLATFORM_PROJECT, document_of(s, ours, "Left by staff"), published_by=OWNER_ID
    )
    error = s.n8n.make_in(
        PLATFORM_PROJECT,
        dict(platform_document(ERROR_WORKFLOW_NAME, None, TEAM_TIME_ZONE.key)),
        published_by=OWNER_ID,
    )
    spoof = s.n8n.make_in(
        PLATFORM_PROJECT, document_of(s, ours, ERROR_WORKFLOW_NAME), published_by=OWNER_ID
    )
    recorded = s.n8n.make_in(
        PLATFORM_PROJECT, document_of(s, ours, "Recorded by bootstrap"), published_by=OWNER_ID
    )
    record_status(
        s.postgres.owner,
        ready=True,
        detail="d",
        workflows=[
            LoadedWorkflow(ERROR_WORKFLOW_NAME, ERROR_WORKFLOW, True, "sha", PLATFORM_PROJECT),
            LoadedWorkflow("Recorded by bootstrap", recorded, True, "sha", PLATFORM_PROJECT),
        ],
    )
    sweep = sweep_of(s.lab.builder.sweep)

    await sweep.sweep(use_case_id)
    assert s.n8n.workflows[stranger]["activeVersionId"] is not None, "only a look at all"
    await sweep.sweep()

    assert s.n8n.workflows[stranger]["activeVersionId"] is None
    assert f"took {stranger} off: it was live in the platform's n8n project" in caplog.text
    assert s.n8n.workflows[spoof]["activeVersionId"] is None, (
        "the error workflow's name alone spares nothing"
    )
    for kept in (ours, error, recorded):
        assert s.n8n.workflows[kept]["activeVersionId"] is not None, kept


async def deleted(s: InN8n, use_case_id: str) -> None:
    """Deleted in the Portal, with its workflow left in n8n, as an archive n8n refused leaves it."""
    async with s.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET deleted_at = now(), deleted_by = 'alice'"
            " WHERE use_case_id = %s",
            (use_case_id,),
        )


async def test_safety_a_deleted_workflow_s_live_workflow_is_taken_off(
    s: InN8n, caplog: pytest.LogCaptureFixture
):
    use_case_id, workflow_id = await in_the_platforms_project(s)
    await deleted(s, use_case_id)

    await sweep_of(s.lab.builder.sweep).sweep()

    assert s.n8n.workflows[workflow_id]["activeVersionId"] is None
    assert f"took {workflow_id} off: it was live in the platform's n8n project" in caplog.text


async def test_a_workflow_a_write_is_putting_live_is_never_taken_for_a_stranger(s: InN8n):
    """Restoring a deleted workflow saves it again in n8n and puts it live before its
    transaction names it and clears the delete. The check reads the use cases under a share lock,
    so it waits for that write and counts its workflow."""
    _, ours = await in_the_platforms_project(s)
    restoring, _ = await made(s.own)
    await deleted(s, restoring)
    restored = s.n8n.make_in(
        PLATFORM_PROJECT, document_of(s, ours, "Restored"), published_by=OWNER_ID
    )
    workflows = Workflows(s.n8n, s.lab.h.db)
    listed = await workflows.workflows_in(PLATFORM_PROJECT)
    async with s.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET n8n_workflow_id = %s, deleted_at = NULL,"
            " deleted_by = NULL WHERE use_case_id = %s",
            (restored, restoring),
        )
        finding = asyncio.ensure_future(
            strangers(s.lab.h.db, workflows, listed, TEAM_TIME_ZONE.key)
        )
        for _ in range(500):
            waiting = await s.own.row(
                "SELECT count(*) AS n FROM pg_locks WHERE NOT granted"
                " AND locktype IN ('transactionid', 'tuple')"
            )
            if finding.done() or (waiting is not None and waiting["n"] > 0):
                break
            await asyncio.sleep(0.01)
        assert not finding.done(), "it waits for the write"
    assert await asyncio.wait_for(finding, 5) == set()


@pytest.fixture
async def moving(lab: Lab) -> AsyncIterator[tuple[Versions, dict[str, SystemPlace]]]:
    """A builder and deploys whose Systems port reads `held`, which a test changes as Settings,
    Systems would (DG9)."""
    n8n, held = FakeN8n(), dict(HELD)
    accounts, requests = Accounts(), Requests(n8n)
    on_n8n(lab, n8n, requests, systems=HeldNow(held))
    yield Versions(N8nLab(lab, n8n, HeldNow(held)), accounts, requests), held


JIRA_MOVED = what_moved(["Jira"])


async def test_safety_a_changed_address_turns_off_each_live_workflow_that_uses_it(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """ADR 0061, section 4: a change to a system's address pauses the deployed workflows that
    use it within one sweep, with why. Resume and Put back don't turn it back on: the version's
    record names the old address, so only Deploy to live does."""
    v, held = moving
    use_case_id, workflow_id = await made(v.own, on=True)
    jira = held["Jira"]
    held["Jira"] = SystemPlace("Jira", "https://elsewhere.example.test", jira.account)

    seen = await sweep_of(v.builder.sweep).sweep()

    assert seen == [Drifted(use_case_id, (JIRA_MOVED,))]
    assert JIRA_MOVED == "Jira’s address or account changed.", (
        "W9a's M2 follow-up: the sweep keeps what moved, not a step that may stop working"
    )
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None
    view = await v.view(use_case_id)
    assert (view["state"], view["changed_outside"]) == ("changed_outside", [JIRA_MOVED])
    resumed = await v.own.lab.move("alice", "resume", use_case_id)
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None, resumed.text
    put = await put_back(v, use_case_id)
    assert (put.status_code, put.json()["detail"]) == (409, f"{JIRA_MOVED} {TURN_BACK_ON}")
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None


async def test_words_the_sweep_stored_with_a_step_before_read_back_without_it(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """W9a's M2 follow-up: until 4 Dec 2026 the sweep stored "Deploy to live again to turn it
    back on." after what moved, and rows stored then stay until each workflow goes back on, as
    three do on the local stack, with a straight apostrophe. The platform reads them without
    that step, so no page shows a step Deploy to live again's answer may refuse."""
    v, held = moving
    use_case_id, _ = await made(v.own, on=True)
    held["Jira"] = SystemPlace("Jira", "https://elsewhere.example.test", held["Jira"].account)
    await sweep_of(v.builder.sweep).sweep()
    stored = "Jira's address or account changed. Deploy to live again to turn it back on."
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET changed_outside = %s WHERE use_case_id = %s",
            (json([stored]), use_case_id),
        )

    view = await v.view(use_case_id)

    assert view["changed_outside"] == ["Jira's address or account changed."]


async def test_a_renewed_key_for_the_same_address_and_account_keeps_it_on(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    v, held = moving
    use_case_id, workflow_id = await made(v.own, on=True)
    held["Jira"] = SystemPlace("Jira", held["Jira"].address, held["Jira"].account)

    assert await sweep_of(v.builder.sweep).sweep() == []

    assert v.n8n.workflows[workflow_id]["activeVersionId"] is not None
    assert (await v.view(use_case_id))["state"] == "on"


async def test_a_paused_workflow_whose_system_changed_stays_off_after_resume(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    v, held = moving
    use_case_id, workflow_id = await made(v.own, on=True)
    assert (await v.own.lab.move("alice", "pause", use_case_id)).status_code == 200
    held["Jira"] = SystemPlace("Jira", held["Jira"].address, "someone-else@example.test")

    await sweep_of(v.builder.sweep).sweep()
    await v.own.lab.move("alice", "resume", use_case_id)

    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None
    assert (await v.view(use_case_id))["changed_outside"] == [JIRA_MOVED]


async def test_a_system_no_deployed_version_uses_changes_nothing(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    v, held = moving
    use_case_id, _ = await made(v.own, on=True)
    held["Zendesk"] = SystemPlace("Zendesk", "https://acme.zendesk.com", "ops@example.test")

    assert await sweep_of(v.builder.sweep).sweep() == []
    assert (await v.view(use_case_id))["state"] == "on"


def test_the_words_for_a_moved_system_read_well_for_a_name_of_several_words():
    """DG13: where approved Jira changes go is a system of its own in the record, and its name is
    a phrase, which takes no 's."""
    assert what_moved(["Jira"]) == "Jira’s address or account changed."
    assert what_moved([APPROVED_JIRA]) == (
        "The address or account of Jira, for approved changes, changed."
    )
    assert what_moved(["GitHub Enterprise"]) == (
        "The address or account of GitHub Enterprise changed."
    )
    assert what_moved(["Teams and email"]) == "Teams posts go through another flow now.", (
        "a Tell goes by its flow, so its words say the flow (ADR 0063, section 5)"
    )
