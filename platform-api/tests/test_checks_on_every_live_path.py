"""Walk 6, M1: every path that puts a version live runs the checks Deploy to live runs, and refuses
with the same words. Deploy to live again put a version that calls mock-github, a practice address
only the sandbox reaches, up for an Approver's yes, because only the sandbox's paths ran them.

Each test deploys the release check with every check passing, then a place it reads goes missing,
or its version in use is one that calls a practice address, as the workflow walk 6 found went live
before the check existed. A drafted workflow, a Planner layout, a change and a fix run the checks
at the press: tests/test_checks_before_deploy.py, test_draft_turn_on.py, test_changes.py and
test_fix_approval.py hold them."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest

from platform_api.builder.deploys import HeldNow, SystemPlace, again_of
from platform_api.db import json
from tests.fake_n8n import FakeN8n
from tests.held_connections import tracked
from tests.test_builder_lifecycle import Lab
from tests.test_checks_before_deploy import UNFIT, FakePlaces, unfit
from tests.test_drafted_workflows import HELD
from tests.test_n8n_builder import N8nLab, lab
from tests.test_n8n_lifecycle import made, move
from tests.test_n8n_versions import Accounts, Requests, Versions, monday_at_nine, on_n8n
from tests.test_put_back import drifted, put_back
from tests.test_redeploys import again, off_for_jira

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

GONE = "GitHub repository langchain-ai/langgraph not found."
PRACTICE = (
    "“Get practice releases” calls mock-github, a practice address that live runs can’t reach. "
    "Change it to the real address through a sandbox copy."
)
AS_IT_IS = "It can’t go live again as it is."
AGAIN_GONE = f"{AS_IT_IS} {GONE} Change it through a sandbox copy, then deploy the change to live."
AGAIN_PRACTICE = f"{AS_IT_IS} {PRACTICE} Then deploy the change to live."
"""Deploy to live again's refusal (walk 7, minor 2): only a change clears a place not found or a
practice address, so it says why, then that way back, naming the sandbox once."""


@dataclass
class Checked:
    v: Versions
    held: dict[str, SystemPlace]
    places: FakePlaces


@pytest.fixture
async def checked(lab: Lab) -> AsyncIterator[Checked]:
    """The builder and its deploys reading places through the team's keys, as the platform wires
    them, with every check passing until a test says otherwise."""
    n8n, held, places = FakeN8n(), dict(HELD), FakePlaces()
    requests = Requests(n8n)
    on_n8n(lab, n8n, requests, systems=HeldNow(held), places=places)
    own = N8nLab(lab, n8n, HeldNow(held), places)
    yield Checked(Versions(own, Accounts(), requests), held, places)


def gone(c: Checked) -> None:
    c.places.places = {}


async def calling_mock_github(c: Checked, use_case_id: str) -> None:
    """Its version in use is kept with an HTTP Request to mock-github, as walk 6's "Weekly closed
    tickets to Teams" was: it went live before Deploy to live checked practice addresses."""
    c.places.practice = frozenset({"mock-github"})
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        row = await (
            await uow.conn.execute(
                "SELECT v.version, v.document FROM builder.use_cases u"
                " JOIN builder.use_case_versions v ON v.use_case_id = u.use_case_id"
                " AND v.version = u.current_version WHERE u.use_case_id = %s",
                (use_case_id,),
            )
        ).fetchone()
        assert row is not None
        document: dict[str, Any] = row["document"]
        ours = [n["name"] for n in document["nodes"] if n["type"].startswith("CUSTOM.wab")]
        after = ours[-1]
        document["nodes"].append(
            {
                "name": "Get practice releases",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "position": [0, 400],
                "parameters": {
                    "url": "http://mock-github:8200/repos/langchain-ai/langgraph/releases"
                },
            }
        )
        leads = document["connections"].setdefault(after, {"main": [[]]})
        leads["main"][0].append({"node": "Get practice releases", "type": "main", "index": 0})
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = %s"
            " WHERE use_case_id = %s AND version = %s",
            (json(document), use_case_id, row["version"]),
        )


def live_now(c: Checked, workflow_id: str) -> str | None:
    return c.v.n8n.workflows[workflow_id]["activeVersionId"]


async def test_deploy_to_live_again_waits_for_every_check_and_says_which_failed(checked: Checked):
    c = checked
    use_case_id, _ = await off_for_jira(c.v, c.held)
    gone(c)

    shown = (await again(c.v, use_case_id)).json()
    pressed = await again(c.v, use_case_id, method="POST")

    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, AGAIN_GONE)
    assert shown["through_sandbox"] is True, "Home's button names the way back (item 2)"
    assert (pressed.status_code, pressed.json()["detail"]) == (409, AGAIN_GONE)


async def test_deploy_to_live_again_never_asks_an_approver_for_a_version_calling_a_practice_address(
    checked: Checked,
):
    c = checked
    use_case_id, _ = await off_for_jira(c.v, c.held)
    await calling_mock_github(c, use_case_id)

    shown = (await again(c.v, use_case_id)).json()
    pressed = await again(c.v, use_case_id, user="carol", method="POST")

    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, AGAIN_PRACTICE)
    assert shown["through_sandbox"] is True, "Home's button names the way back (item 2)"
    assert (pressed.status_code, pressed.json()["detail"]) == (409, AGAIN_PRACTICE)
    assert AGAIN_PRACTICE.count("sandbox") == 1
    assert await c.v.own.planner.approvals.latest(again_of(use_case_id)) is None


async def test_put_back_of_a_version_calling_a_practice_address_says_it_can_t_go_live_as_it_is(
    checked: Checked,
):
    c = checked
    use_case_id, workflow_id = await drifted(c.v)
    await calling_mock_github(c, use_case_id)

    answer = await put_back(c.v, use_case_id)

    assert (answer.status_code, answer.json()["detail"]) == (409, PRACTICE)
    assert live_now(c, workflow_id) is None, "nothing went live"
    assert (await c.v.view(use_case_id))["state"] == "changed_outside"


async def test_put_back_of_a_workflow_off_for_a_moved_system_names_the_step_deploy_again_leaves(
    checked: Checked,
):
    """W9a's M2 follow-up: off for a moved Jira, its version calls a practice address, so a check
    refuses Deploy to live again. Put back's 409 still said "Deploy to live again to turn it back
    on." It now says the step Deploy to live again's answer leaves, in the same words."""
    c = checked
    use_case_id, workflow_id = await off_for_jira(c.v, c.held)
    await calling_mock_github(c, use_case_id)

    shown = (await again(c.v, use_case_id)).json()
    put = await put_back(c.v, use_case_id)

    assert shown["why_not_deploy"] == AGAIN_PRACTICE
    assert (put.status_code, put.json()["detail"]) == (
        409,
        f"Jira’s address or account changed. {AGAIN_PRACTICE}",
    )
    assert "Deploy to live again" not in put.json()["detail"]
    assert live_now(c, workflow_id) is None
    assert (await c.v.view(use_case_id))["state"] == "changed_outside"


async def test_put_back_runs_the_checks(checked: Checked):
    c = checked
    use_case_id, workflow_id = await drifted(c.v)
    gone(c)

    answer = await put_back(c.v, use_case_id)

    assert (answer.status_code, answer.json()["detail"]) == (409, GONE)
    assert live_now(c, workflow_id) is None


async def test_roll_back_runs_the_checks(checked: Checked):
    c = checked
    use_case_id, workflow_id = await made(c.v.own, on=True)
    await monday_at_nine(c.v, use_case_id, 1)
    live = live_now(c, workflow_id)
    gone(c)

    rolled = await c.v.rollback("carol", use_case_id, 1, in_use=2)

    assert (rolled.status_code, rolled.json()["detail"]) == (409, GONE)
    assert live_now(c, workflow_id) == live


async def test_undo_runs_the_checks(checked: Checked):
    c = checked
    use_case_id, workflow_id = await made(c.v.own, on=True)
    await monday_at_nine(c.v, use_case_id, 1)
    live = live_now(c, workflow_id)
    gone(c)

    path = f"/api/v1/use-cases/{use_case_id}/versions/2/undo"
    undone = await c.v.call("carol", "POST", path, {"via": "page"})

    assert (undone.status_code, undone.json()["detail"]) == (409, GONE)
    assert live_now(c, workflow_id) == live


async def test_save_schedule_runs_the_checks_before_it_carries_the_version(checked: Checked):
    c = checked
    use_case_id, workflow_id = await made(c.v.own, on=True)
    live = live_now(c, workflow_id)
    gone(c)

    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {"day": "monday", "at": "09:00", "expected_version": 1}
    saved = await c.v.call("carol", "PUT", path, body)

    assert (saved.status_code, saved.json()["detail"]) == (409, GONE)
    assert live_now(c, workflow_id) == live
    carried = await c.v.own.row(
        "SELECT count(*) AS n FROM builder.deploys WHERE use_case_id = %s AND state = 'carried'",
        use_case_id,
    )
    assert carried == {"n": 0}


async def test_resume_runs_the_checks(checked: Checked):
    c = checked
    use_case_id, workflow_id = await made(c.v.own, on=True)
    assert (await move(c.v.own, "pause", use_case_id)).status_code == 200
    gone(c)

    resumed = await move(c.v.own, "resume", use_case_id)

    assert (resumed.status_code, resumed.json()["detail"]) == (409, GONE)
    assert live_now(c, workflow_id) is None
    assert (await c.v.view(use_case_id))["state"] == "paused"


async def test_restore_runs_the_checks(checked: Checked):
    c = checked
    use_case_id, _ = await made(c.v.own, on=True)
    assert (await move(c.v.own, "delete", use_case_id)).status_code == 200
    gone(c)

    restored = await move(c.v.own, "restore", use_case_id)

    assert (restored.status_code, restored.json()["detail"]) == (409, GONE)


async def test_pause_needs_no_check(checked: Checked):
    """Taking a workflow off puts nothing live, so it stays instant (decision 5)."""
    c = checked
    use_case_id, workflow_id = await made(c.v.own, on=True)
    gone(c)

    paused = await move(c.v.own, "pause", use_case_id)

    assert paused.status_code == 200, paused.text
    assert live_now(c, workflow_id) is None


# ADR 0067, section 7: each way to live waits while a write of the version it would put live no
# longer fits, with the line's words. It asks the live check before it takes the workflow's lock
# or a connection (#495): `unfit` fails a test whose check is asked while one is held.


async def test_deploy_to_live_again_waits_while_a_write_doesn_t_fit(checked: Checked):
    c = checked
    use_case_id, _ = await off_for_jira(c.v, c.held)
    asked = unfit(c.places)

    with tracked():
        shown = (await again(c.v, use_case_id)).json()
        pressed = await again(c.v, use_case_id, method="POST")

    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, UNFIT.words)
    assert (pressed.status_code, pressed.json()["detail"]) == (409, UNFIT.words)
    assert len(asked.asked) == 2, "the page and the press each asked"


async def test_put_back_waits_while_a_write_doesn_t_fit(checked: Checked):
    c = checked
    use_case_id, workflow_id = await drifted(c.v)
    asked = unfit(c.places)

    with tracked():
        answer = await put_back(c.v, use_case_id)

    assert (answer.status_code, answer.json()["detail"]) == (409, UNFIT.words)
    assert live_now(c, workflow_id) is None
    assert asked.asked


async def test_put_back_off_for_a_moved_system_names_the_write_deploy_again_waits_for(
    checked: Checked,
):
    c = checked
    use_case_id, _ = await off_for_jira(c.v, c.held)
    unfit(c.places)

    with tracked():
        put = await put_back(c.v, use_case_id)

    assert (put.status_code, put.json()["detail"]) == (
        409,
        f"Jira’s address or account changed. {UNFIT.words}",
    )


async def test_roll_back_waits_while_a_write_of_the_version_it_names_doesn_t_fit(
    checked: Checked,
):
    c = checked
    use_case_id, workflow_id = await made(c.v.own, on=True)
    await monday_at_nine(c.v, use_case_id, 1)
    live = live_now(c, workflow_id)
    asked = unfit(c.places)

    with tracked():
        rolled = await c.v.rollback("carol", use_case_id, 1, in_use=2)

    assert (rolled.status_code, rolled.json()["detail"]) == (409, UNFIT.words)
    assert live_now(c, workflow_id) == live
    assert len(asked.asked) == 1, "the version in use and the one it names, in one ask"


async def test_undo_waits_while_a_write_doesn_t_fit(checked: Checked):
    c = checked
    use_case_id, workflow_id = await made(c.v.own, on=True)
    await monday_at_nine(c.v, use_case_id, 1)
    live = live_now(c, workflow_id)
    unfit(c.places)

    path = f"/api/v1/use-cases/{use_case_id}/versions/2/undo"
    with tracked():
        undone = await c.v.call("carol", "POST", path, {"via": "page"})

    assert (undone.status_code, undone.json()["detail"]) == (409, UNFIT.words)
    assert live_now(c, workflow_id) == live


async def test_save_schedule_waits_while_a_write_doesn_t_fit(checked: Checked):
    c = checked
    use_case_id, workflow_id = await made(c.v.own, on=True)
    live = live_now(c, workflow_id)
    unfit(c.places)

    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {"day": "monday", "at": "09:00", "expected_version": 1}
    with tracked():
        saved = await c.v.call("carol", "PUT", path, body)

    assert (saved.status_code, saved.json()["detail"]) == (409, UNFIT.words)
    assert live_now(c, workflow_id) == live


async def test_resume_waits_while_a_write_doesn_t_fit(checked: Checked):
    c = checked
    use_case_id, workflow_id = await made(c.v.own, on=True)
    assert (await move(c.v.own, "pause", use_case_id)).status_code == 200
    unfit(c.places)

    with tracked():
        resumed = await move(c.v.own, "resume", use_case_id)

    assert (resumed.status_code, resumed.json()["detail"]) == (409, UNFIT.words)
    assert live_now(c, workflow_id) is None


async def test_restore_waits_while_a_write_doesn_t_fit(checked: Checked):
    c = checked
    use_case_id, _ = await made(c.v.own, on=True)
    assert (await move(c.v.own, "delete", use_case_id)).status_code == 200
    unfit(c.places)

    with tracked():
        restored = await move(c.v.own, "restore", use_case_id)

    assert (restored.status_code, restored.json()["detail"]) == (409, UNFIT.words)


async def test_pause_asks_nothing_about_writes(checked: Checked):
    c = checked
    use_case_id, _ = await made(c.v.own, on=True)
    asked = unfit(c.places)

    with tracked():
        paused = await move(c.v.own, "pause", use_case_id)

    assert paused.status_code == 200, paused.text
    assert asked.asked == []
