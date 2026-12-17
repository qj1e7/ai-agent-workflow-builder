"""A workflow that went live between 16 Nov and 12 Dec 2026 with n8n's own Slack, GitHub or Jira
block names the platform's key as n8n held it then. n8n holds it by its system's name since #551,
and writes that name over the old one on every save. So each way the platform writes such a version
again ended with "Changed again since, in n8n", though nobody had changed anything."""

import copy
from collections.abc import Callable
from typing import Any

import pytest

from platform_api.builder import versions
from platform_api.builder.deploys import counted_for
from platform_api.builder.sweep import Drifted
from platform_api.builder.versions import changes_between
from platform_api.orchestration import KEYS
from tests.test_n8n_access import in_the_platforms_project, lab, s
from tests.test_n8n_builder import planner_for
from tests.test_n8n_keys import Keyed, k, settled
from tests.test_n8n_lifecycle import Workflows, move, version_row

pytestmark = pytest.mark.anyio

__all__ = ["k", "lab", "s"]

OLD_NAME = "The platform's Slack key, posts only"


def slack_key(document: dict[str, Any]) -> dict[str, Any]:
    [block] = [n for n in document["nodes"] if n["name"] == "Tell Slack"]
    return block["credentials"]["slackApi"]


def with_today_s_name(document: dict[str, Any]) -> dict[str, Any]:
    document = copy.deepcopy(document)
    slack_key(document)["name"] = "Slack"
    return document


def with_the_old_slack_block(document: dict[str, Any]) -> None:
    document["nodes"].append(
        {
            "id": "slack",
            "name": "Tell Slack",
            "type": "n8n-nodes-base.slack",
            "typeVersion": 2.7,
            "position": [900, 0],
            "parameters": {
                "select": "channel",
                "channelId": {"__rl": True, "value": "C1", "mode": "id"},
            },
            "credentials": {"slackApi": {"id": KEYS["slack"].id, "name": OLD_NAME}},
        }
    )
    document["connections"]["Nothing to change"] = {
        "main": [[{"node": "Tell Slack", "type": "main", "index": 0}]]
    }


async def stored_then(
    k: Keyed, monkeypatch: pytest.MonkeyPatch, use_case_id: str, document: dict[str, Any]
) -> None:
    """Kept as the release of then kept it: its run digest counted the name a block gives the
    platform's key."""
    with monkeypatch.context() as then:
        then.setattr(versions, "named_as_n8n_holds_them", dict)
        digest = versions.run_digest(document)
    async with k.s.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = %s, digest = %s"
            " WHERE use_case_id = %s",
            (versions.json(document), digest, use_case_id),
        )
        await uow.conn.execute(
            "UPDATE builder.deploys SET run_digest = %s WHERE use_case_id = %s AND state = 'on'",
            (digest, use_case_id),
        )


async def live_since_november(
    k: Keyed, monkeypatch: pytest.MonkeyPatch, looked: bool = True
) -> tuple[str, str]:
    """On in n8n, in the records and under its deploy record, and looked at since the update."""
    await settled(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    live = k.n8n.workflows[workflow_id]["activeVersionId"]
    for held in (k.n8n.workflows[workflow_id], k.n8n.history[workflow_id][live]):
        with_the_old_slack_block(held)
    document = await Workflows(k.n8n, k.s.lab.h.db).kept(workflow_id, live)
    assert document is not None
    await stored_then(k, monkeypatch, use_case_id, document)
    if looked:
        await looked_at(k)
        assert k.n8n.workflows[workflow_id]["activeVersionId"] == live, "nobody changed it"
    return use_case_id, workflow_id


async def looked_at(k: Keyed) -> None:
    assert k.s.lab.builder.sweep is not None
    assert not [s for s in await k.s.lab.builder.sweep.sweep() if isinstance(s, Drifted)]


async def record_of(k: Keyed, use_case_id: str, workflow_id: str, version: int) -> Any:
    """The record that lets a run of the stored version through."""
    row = await version_row(k.s.own, use_case_id, version)
    async with k.s.lab.h.db.connection("builder") as conn:
        return next(iter(await counted_for(conn, workflow_id, row["n8n_version_id"])), None)


async def monday(k: Keyed, use_case_id: str, expected: int) -> Any:
    body = {"day": "monday", "at": "09:00", "expected_version": expected}
    return await k.s.call("carol", "PUT", f"/api/v1/use-cases/{use_case_id}/schedule", body)


def forgotten(k: Keyed, workflow_id: str, version_id: str) -> None:
    """n8n keeps a version it doesn't run for a day."""
    del k.n8n.history[workflow_id][version_id]


async def test_save_schedule_changes_the_time_and_says_which_version_it_came_from(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    use_case_id, workflow_id = await live_since_november(k, monkeypatch)
    first = await version_row(k.s.own, use_case_id, 1)
    deployed = await record_of(k, use_case_id, workflow_id, 1)

    saved = await monday(k, use_case_id, 1)

    assert saved.status_code == 200, saved.text
    second = await version_row(k.s.own, use_case_id, 2)
    assert k.n8n.workflows[workflow_id]["activeVersionId"] == second["n8n_version_id"]
    assert slack_key(second["document"]) == {**slack_key(first["document"]), "name": "Slack"}
    said = changes_between(first["document"], second["document"])
    assert said and not [line for line in said if "Tell Slack" in line], said
    carried = await record_of(k, use_case_id, workflow_id, 2)
    assert (carried.carried_path, carried.carried_from) == ("save_schedule", deployed.deploy_id)
    await looked_at(k)


async def test_undo_and_roll_back_put_it_back_once_n8n_has_forgotten_it(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    use_case_id, workflow_id = await live_since_november(k, monkeypatch)
    first = await version_row(k.s.own, use_case_id, 1)
    deployed = await record_of(k, use_case_id, workflow_id, 1)
    assert (await monday(k, use_case_id, 1)).status_code == 200
    forgotten(k, workflow_id, first["n8n_version_id"])

    path = f"/api/v1/use-cases/{use_case_id}/versions"
    undone = await k.s.call("carol", "POST", f"{path}/2/undo", {"via": "page"})
    assert undone.status_code == 200, undone.text
    assert (await monday(k, use_case_id, 3)).status_code == 200
    rolled = await k.s.call("carol", "POST", f"{path}/1/rollback", {"via": "page", "in_use": 4})

    assert rolled.status_code == 200, rolled.text
    for version in (3, 5):
        back = await version_row(k.s.own, use_case_id, version)
        assert back["document"] == with_today_s_name(first["document"])
        record = await record_of(k, use_case_id, workflow_id, version)
        assert record.deploy_id == deployed.deploy_id
    await looked_at(k)


async def test_the_version_in_use_goes_back_over_n8n_s_draft_after_a_failed_deploy(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    use_case_id, workflow_id = await live_since_november(k, monkeypatch)
    deployed = await record_of(k, use_case_id, workflow_id, 1)
    k.n8n.save_draft(workflow_id, lambda workflow: workflow["nodes"].pop())
    tried = k.n8n.workflows[workflow_id]["versionId"]
    async with k.s.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET n8n_draft_id = %s WHERE use_case_id = %s",
            (tried, use_case_id),
        )

    await k.s.lab.builder.put_in_use_back(use_case_id, tried, deployed.deploy_id)

    draft = k.n8n.workflows[workflow_id]
    assert slack_key(draft)["name"] == "Slack"
    async with k.s.lab.h.db.connection("builder") as conn:
        records = await counted_for(conn, workflow_id, draft["versionId"])
    assert [r.deploy_id for r in records] == [deployed.deploy_id], "Test run runs the draft"


async def test_put_back_the_approved_version_puts_it_back(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    use_case_id, workflow_id = await live_since_november(k, monkeypatch)
    k.n8n.publish_as(workflow_id, "dave", lambda workflow: workflow["nodes"].pop())
    assert k.s.lab.builder.sweep is not None
    [seen] = await k.s.lab.builder.sweep.sweep()
    assert isinstance(seen, Drifted)
    first = await version_row(k.s.own, use_case_id, 1)
    forgotten(k, workflow_id, first["n8n_version_id"])

    put = await k.s.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/put-back")

    assert (put.status_code, put.json().get("state")) == (200, "on"), put.text
    assert await record_of(k, use_case_id, workflow_id, 1) is not None
    await looked_at(k)


async def test_a_deleted_one_comes_back_under_its_record(k: Keyed, monkeypatch: pytest.MonkeyPatch):
    use_case_id, _ = await live_since_november(k, monkeypatch)
    assert (await move(k.s.own, "delete", use_case_id)).status_code == 200

    restored = await move(k.s.own, "restore", use_case_id)

    assert (restored.status_code, restored.json().get("state")) == (200, "on"), restored.text
    [workflow_id] = [w for w, held in k.n8n.workflows.items() if held["activeVersionId"]]
    assert await record_of(k, use_case_id, workflow_id, 1) is not None


async def test_one_deleted_under_an_earlier_release_comes_back_under_its_record_too(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    """The sweep never looks at a deleted workflow, so its digests are the earlier release's."""
    use_case_id, _ = await live_since_november(k, monkeypatch, looked=False)
    assert (await move(k.s.own, "delete", use_case_id)).status_code == 200

    restored = await move(k.s.own, "restore", use_case_id)

    assert (restored.status_code, restored.json().get("state")) == (200, "on"), restored.text
    [workflow_id] = [w for w, held in k.n8n.workflows.items() if held["activeVersionId"]]
    assert await record_of(k, use_case_id, workflow_id, 1) is not None


async def test_a_draft_n8n_never_held_goes_live(k: Keyed, monkeypatch: pytest.MonkeyPatch):
    """A Planner's draft someone put n8n's own Slack block in, in the sandbox, before #551."""
    await settled(k)
    created = await k.s.own.create()
    use_case_id = created.json()["use_case_id"]
    document = (await version_row(k.s.own, use_case_id, 1))["document"]
    with_the_old_slack_block(document)
    await stored_then(k, monkeypatch, use_case_id, document)
    await looked_at(k)

    await planner_for(k.s.lab, k.n8n).deployed(use_case_id)

    assert (await k.s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()[
        "state"
    ] == "on"
    first = await version_row(k.s.own, use_case_id, 1)
    assert first["document"]["nodes"] == with_today_s_name(document)["nodes"]


def another_key(document: dict[str, Any]) -> None:
    slack_key(document)["id"] = "wab-s-0123456789"


def a_name_the_platform_never_gave(document: dict[str, Any]) -> None:
    slack_key(document)["name"] = "My Slack"


def another_channel(document: dict[str, Any]) -> None:
    document["nodes"][-1]["parameters"]["channelId"]["value"] = "C2"


CHANGES = [another_key, a_name_the_platform_never_gave, another_channel]


@pytest.mark.parametrize("change", CHANGES)
async def test_safety_anything_else_changed_in_n8n_still_turns_it_off(
    k: Keyed, monkeypatch: pytest.MonkeyPatch, change: Callable[[dict[str, Any]], None]
):
    _, workflow_id = await live_since_november(k, monkeypatch)
    k.n8n.publish_as(workflow_id, "dave", change)
    assert k.s.lab.builder.sweep is not None

    [seen] = await k.s.lab.builder.sweep.sweep()

    assert isinstance(seen, Drifted)
    assert k.n8n.workflows[workflow_id]["activeVersionId"] is None


@pytest.mark.parametrize("change", CHANGES)
async def test_safety_a_schedule_save_n8n_keeps_otherwise_is_still_refused(
    k: Keyed, monkeypatch: pytest.MonkeyPatch, change: Callable[[dict[str, Any]], None]
):
    use_case_id, workflow_id = await live_since_november(k, monkeypatch)
    live = k.n8n.workflows[workflow_id]["activeVersionId"]

    def otherwise(document: dict[str, Any]) -> dict[str, Any]:
        change(document)
        return document

    k.n8n.keeps = otherwise

    saved = await monday(k, use_case_id, 1)

    assert saved.status_code == 409
    assert k.n8n.workflows[workflow_id]["activeVersionId"] == live
