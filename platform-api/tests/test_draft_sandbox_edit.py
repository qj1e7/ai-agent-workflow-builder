"""Edit in the sandbox for a Planner-built draft (ADR 0058, amended 9 Dec 2026, I1). A draft the
Planner laid out opens in the sandbox n8n as a live workflow's change does. Done keeps the
read-back as the draft's next version, still a draft, and tries it on practice systems. The
platform's n8n never holds it until the draft's own Deploy to live, which an Approver who isn't
a party approves, and the person who edited it is a party."""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from platform_api.builder.changes import kept_as_draft
from platform_api.builder.versions import changes_between
from platform_api.orchestration import workflow_digest
from tests.support import BOB
from tests.test_changes import ChangeLab, lab_of
from tests.test_drafted_simulations import Driver
from tests.test_drafted_workflows import Sandbox
from tests.test_n8n_versions import Versions, at_seven_thirty, lab, v

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]


@pytest.fixture
async def c(v: Versions) -> AsyncIterator[ChangeLab]:
    yield lab_of(v, Sandbox(), Driver())


async def planner_draft(c: ChangeLab) -> str:
    """Alice set up a release check from the Planner's card. It stays a draft: nothing is in the
    platform's n8n, and approval is on."""
    created = await c.v.own.create()
    assert created.status_code == 201, created.text
    await c.switch.turn_on(BOB)
    return str(created.json()["use_case_id"])


async def version(c: ChangeLab, use_case_id: str, number: int) -> dict[str, Any] | None:
    return await c.v.own.row(
        "SELECT made, made_by, n8n_version_id, document, digest FROM builder.use_case_versions"
        " WHERE use_case_id = %s AND version = %s",
        use_case_id,
        number,
    )


async def edited(c: ChangeLab, user: str = "carol") -> tuple[str, dict[str, Any]]:
    """The draft, edited in the sandbox by `user` to run at 7:30, and Done pressed."""
    use_case_id = await planner_draft(c)
    change = await c.open(use_case_id, user)
    c.edit(change, at_seven_thirty)
    return use_case_id, await c.done(change, user)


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


# Test 4: nothing writes the edited version without that yes


async def test_roll_back_to_the_edited_version_is_refused_while_n8n_never_held_it(c: ChangeLab):
    use_case_id, _ = await edited(c)

    r = await c.v.rollback("alice", use_case_id, 2, 2)

    assert r.status_code != 200
    second = await version(c, use_case_id, 2)
    assert second is not None and second["n8n_version_id"] is None
