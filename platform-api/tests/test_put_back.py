"""Put back the approved version (ADR 0058, as amended 3 Dec 2026): on a workflow the drift check
turned off because it was changed outside the platform, n8n runs the version an Approver approved
again, read back by its run digest, and the workflow is as it was before: on, or paused if an
Operator had paused it. It needs no sandbox n8n, so it works where there is none, as on Azure."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from platform_api.builder.service import (
    NO_APPROVED_RECORD,
    NOT_CHANGED_OUTSIDE,
    NOT_PUT_BACK,
)
from platform_api.builder.sweep import UNNAMED, Drifted
from platform_api.builder.versions import run_digest
from platform_api.orchestration import N8nError
from tests.test_n8n_api import api_for
from tests.test_n8n_lifecycle import Workflows, made, move, version_row
from tests.test_n8n_versions import (
    DAVE_IN_N8N,
    Versions,
    at_seven_thirty,
    lab,
    recorded_before_approvers,
    v,
    without_yes,
)

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]


async def put_back(v: Versions, use_case_id: str, user: str = "alice") -> httpx.Response:
    return await v.call(user, "POST", f"/api/v1/use-cases/{use_case_id}/put-back")


async def drifted(
    v: Versions, paused: bool = False, change: Callable[[dict[str, Any]], None] = without_yes
) -> tuple[str, str]:
    """On, or paused by Alice, then changed and published in n8n's editor, and turned off."""
    use_case_id, workflow_id = await made(v.own, on=True)
    if paused:
        assert (await move(v.own, "pause", use_case_id)).status_code == 200
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, change)
    assert v.builder.sweep is not None
    [seen] = await v.builder.sweep.sweep()
    assert isinstance(seen, Drifted)
    return use_case_id, workflow_id


async def approved_digest(v: Versions, use_case_id: str) -> str:
    return run_digest((await version_row(v.own, use_case_id, 1))["document"])


async def running_digest(v: Versions, workflow_id: str) -> str | None:
    """The run digest of what n8n runs now, or None while it runs nothing."""
    live = v.n8n.workflows[workflow_id]["activeVersionId"]
    if live is None:
        return None
    running = await Workflows(v.n8n, v.own.lab.h.db).kept(workflow_id, live)
    assert running is not None
    return run_digest(running)


def writes(v: Versions, workflow_id: str) -> list[str]:
    return [c for c in v.n8n.calls if workflow_id in c and c.startswith(("PUT", "POST"))]


@pytest.mark.parametrize("paused", [False, True], ids=["on before", "paused before"])
async def test_safety_put_back_runs_the_approved_version_again_and_clears_the_mark(
    v: Versions, paused: bool
):
    use_case_id, workflow_id = await drifted(v, paused)
    approved = await approved_digest(v, use_case_id)
    assert await running_digest(v, workflow_id) is None, "the drift check turned it off"

    answer = await put_back(v, use_case_id)

    assert answer.status_code == 200, answer.text
    view = answer.json()
    assert (view["state"], view["changed_outside"]) == ("paused" if paused else "on", [])
    assert view["version"] == 1, "no new version: the version in use is the approved one"
    if paused:
        assert await running_digest(v, workflow_id) is None, "a pause is never lost"
        assert (await move(v.own, "resume", use_case_id)).status_code == 200
    assert await running_digest(v, workflow_id) == approved
    assert await v.sweep() == 0, "what n8n runs is the approved version"
    assert (await v.view(use_case_id))["state"] == "on"
    moved = await v.own.row(
        "SELECT move, moved_by, via FROM builder.use_case_moves"
        " WHERE use_case_id = %s AND move = 'put_back'",
        use_case_id,
    )
    assert moved == {"move": "put_back", "moved_by": "alice", "via": "page"}


async def test_put_back_writes_the_approved_settings_too(v: Versions):
    """The digest covers the settings n8n runs with, so a time zone changed in n8n goes back too."""

    def zone_changed(workflow: dict[str, Any]) -> None:
        workflow["settings"] = {**workflow["settings"], "timezone": "Europe/London"}

    use_case_id, workflow_id = await drifted(v, change=zone_changed)
    assert (await put_back(v, use_case_id)).status_code == 200
    assert await running_digest(v, workflow_id) == await approved_digest(v, use_case_id)
    assert v.n8n.workflows[workflow_id]["settings"]["timezone"] != "Europe/London"


async def turned_off_for_nothing(v: Versions, use_case_id: str, workflow_id: str) -> None:
    """As a sweep that compared a digest stored under an older rule left the Software watchlist
    on 4 Dec 2026: off in n8n and marked, though n8n holds the version the platform wrote."""
    await Workflows(v.n8n, v.own.lab.h.db).go_off(workflow_id)
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET changed_outside_at = %s, changed_outside = %s::jsonb,"
            " n8n_draft_id = %s WHERE use_case_id = %s",
            (
                uow.now,
                json.dumps([UNNAMED]),
                v.n8n.workflows[workflow_id]["versionId"],
                use_case_id,
            ),
        )


@pytest.mark.parametrize("changed", [True, False], ids=["changed in n8n", "for nothing"])
async def test_put_back_writes_back_a_version_recorded_under_an_older_digest_rule(
    v: Versions, monkeypatch: pytest.MonkeyPatch, changed: bool
):
    """Turned off under a release whose run digest left out a default this one fills in. A
    restart sweeps before the Portal can ask, and then n8n keeps the version as written."""
    use_case_id, workflow_id = await recorded_before_approvers(v, monkeypatch, change=changed)
    if not changed:
        await turned_off_for_nothing(v, use_case_id, workflow_id)
    assert await v.sweep() == 0, "off, so nothing runs that could differ"

    answer = await put_back(v, use_case_id)

    assert answer.status_code == 200, answer.text
    assert (answer.json()["state"], answer.json()["changed_outside"]) == ("on", [])
    assert await running_digest(v, workflow_id) == await approved_digest(v, use_case_id)
    assert await v.sweep() == 0, "what n8n runs is the approved version"


async def test_put_back_is_refused_on_a_workflow_not_changed_outside(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    before = writes(v, workflow_id)
    answer = await put_back(v, use_case_id)
    assert (answer.status_code, answer.json()["detail"]) == (409, NOT_CHANGED_OUTSIDE)
    assert writes(v, workflow_id) == before, "nothing written to n8n"


async def test_put_back_is_refused_when_n8n_won_t_take_the_approved_version(
    v: Versions, monkeypatch: pytest.MonkeyPatch
):
    use_case_id, workflow_id = await drifted(v)
    drafts = v.builder._n8n  # pyright: ignore[reportPrivateUsage]
    assert drafts is not None

    async def refused(*_: object, **__: object) -> None:
        raise N8nError("n8n refused the workflow")

    monkeypatch.setattr(drafts, "put_back", refused)
    answer = await put_back(v, use_case_id)
    assert (answer.status_code, answer.json()["detail"]) == (503, NOT_PUT_BACK)
    assert (await v.view(use_case_id))["state"] == "changed_outside"
    assert await running_digest(v, workflow_id) is None, "it stays off"


async def test_put_back_is_refused_when_the_platform_has_no_approved_record_it_can_write(
    v: Versions,
):
    use_case_id, workflow_id = await drifted(v)
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = '{}' WHERE use_case_id = %s",
            (use_case_id,),
        )
    answer = await put_back(v, use_case_id)
    assert (answer.status_code, answer.json()["detail"]) == (409, NO_APPROVED_RECORD)
    assert (await v.view(use_case_id))["state"] == "changed_outside"
    assert await running_digest(v, workflow_id) is None


async def test_put_back_asked_again_answers_the_same_and_writes_nothing_more(v: Versions):
    use_case_id, workflow_id = await drifted(v, change=at_seven_thirty)
    first = await put_back(v, use_case_id)
    assert first.status_code == 200
    written = writes(v, workflow_id)
    again = await put_back(v, use_case_id)
    assert (again.status_code, again.json()) == (200, first.json())
    assert writes(v, workflow_id) == written
    assert (await move(v.own, "pause", use_case_id)).status_code == 200
    refused = await put_back(v, use_case_id)
    assert (refused.status_code, refused.json()["detail"]) == (409, NOT_CHANGED_OUTSIDE)


async def test_a_put_back_cut_off_after_n8n_took_it_is_finished_by_the_next(v: Versions):
    """n8n runs the approved version again, but the mark was never cleared. The next press finds
    the approved version in n8n's history and publishes it as it is, with no new write."""
    use_case_id, workflow_id = await drifted(v)
    approved_n8n = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    await api_for(v.n8n).publish(workflow_id, approved_n8n)
    puts = [c for c in v.n8n.calls if c.startswith("PUT") and workflow_id in c]
    answer = await put_back(v, use_case_id)
    assert (answer.status_code, answer.json()["state"]) == (200, "on")
    assert [c for c in v.n8n.calls if c.startswith("PUT") and workflow_id in c] == puts
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == approved_n8n
    assert await running_digest(v, workflow_id) == await approved_digest(v, use_case_id)


async def test_only_an_operator_puts_it_back(v: Versions):
    use_case_id, _ = await drifted(v)
    assert (await put_back(v, use_case_id, "bob")).status_code == 403
    assert (await v.view(use_case_id))["state"] == "changed_outside"


async def test_a_pause_made_while_it_is_marked_is_kept_through_put_back(v: Versions):
    use_case_id, workflow_id = await drifted(v)

    paused = await move(v.own, "pause", use_case_id)

    assert (paused.status_code, paused.json()["state"]) == (200, "changed_outside")
    answer = await put_back(v, use_case_id)
    assert (answer.status_code, answer.json()["state"]) == (200, "paused")
    assert await running_digest(v, workflow_id) is None, "the pause made while marked is kept"


async def deployed(v: Versions, use_case_id: str, approval: str) -> None:
    """Its version 1 went live by Deploy to live with Bob's approval, while Bob had turned approval
    off, or with nobody asked as it only reads: the one record that counts for it."""
    off, unasked = approval == "off", approval == "not_needed"
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET state = 'withdrawn'"
            " WHERE use_case_id = %s AND version = 1 AND state = 'on'",
            (use_case_id,),
        )
        await uow.conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, approved_by, approval_off_by, approval_off_at, version, n8n_version_id,"
            " choice, level, run_digest) SELECT 'dep_test_' || use_case_id, use_case_id, 'on',"
            " 'alice', %s, %s, %s, %s, %s, version, n8n_version_id, %s, %s, digest"
            " FROM builder.use_case_versions"
            " WHERE use_case_id = %s AND version = 1",
            (
                uow.now,
                approval,
                None if off or unasked else "bob",
                "bob" if off else None,
                uow.now if off else None,
                "ask_by_risk" if unasked else None,
                "reads_and_reports" if unasked else None,
                use_case_id,
            ),
        )


async def use_case(v: Versions, use_case_id: str) -> dict[str, Any]:
    answer = await v.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.mark.parametrize("approval", ["off", "not_needed"])
async def test_put_back_writes_back_a_version_nobody_approved_and_says_so(
    v: Versions, approval: str
):
    use_case_id, workflow_id = await drifted(v)
    await deployed(v, use_case_id, approval)
    approved = await approved_digest(v, use_case_id)

    before = await use_case(v, use_case_id)
    answer = await put_back(v, use_case_id)

    assert (before["state"], before["deployed_without_approver"]) == ("changed_outside", True)
    assert answer.status_code == 200, answer.text
    assert (answer.json()["state"], answer.json()["version"]) == ("on", 1)
    assert await running_digest(v, workflow_id) == approved


async def test_a_version_an_approver_approved_reads_as_approved_once_changed_outside(v: Versions):
    use_case_id, _ = await drifted(v)
    await deployed(v, use_case_id, "asked")

    assert (await use_case(v, use_case_id))["deployed_without_approver"] is False
