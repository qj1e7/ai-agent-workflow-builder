"""Turn on and Deploy to live (ADR 0061, DG4 safety review M2). A drafted workflow goes on only
as the last step of its Deploy to live, and that step publishes the exact version the deploy
moved, never one saved since."""

import pytest

from platform_api.builder.deploys import NOT_THE_MOVED_VERSION, Deploy, Live, Stop
from platform_api.db import json
from platform_api.wiring import BuilderTrials
from tests.support import CAROL, NOW
from tests.test_n8n_builder import N8nLab, lab
from tests.test_n8n_lifecycle import made as laid_out
from tests.test_n8n_lifecycle import move, own, version_row

pytestmark = pytest.mark.anyio

__all__ = ["lab", "own"]

DEPLOY_FIRST = "Only Deploy to live turns a draft on."


def deploy_that_tested(use_case_id: str, n8n_version_id: str) -> Deploy:
    """Carol's deploy of version 1, moved as `n8n_version_id` and tested, due to turn on."""
    return Deploy(
        deploy_id="dep_1",
        use_case_id=use_case_id,
        subject_id=f"dw_{use_case_id}",
        revision=1,
        digest=None,
        state="tested",
        pressed_by=CAROL.user_id,
        pressed_at=NOW,
        approval="off",
        approval_id=None,
        approved_by=None,
        approval_off_by=CAROL.user_id,
        approval_off_at=NOW,
        version=1,
        n8n_workflow_id=None,
        n8n_version_id=n8n_version_id,
        settings=None,
        run_digest=None,
        described=None,
        test_run_id=None,
        words=None,
        gave_up=False,
        held_for_a_press=False,
    )


async def drafted(own: N8nLab, *, set_up_before_adr_0061: bool) -> tuple[str, str]:
    """A Draft in the platform's n8n that a drafted workflow owns: set up before ADR 0061 and
    never turned on, or moved by a deploy whose test failed."""
    use_case_id, workflow_id = await laid_out(own)
    async with own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id,"
            " set_up_at) VALUES (%s, 'alice', %s, %s, %s)",
            (f"dw_{use_case_id}", NOW, use_case_id, NOW if set_up_before_adr_0061 else None),
        )
    return use_case_id, workflow_id


@pytest.mark.parametrize("set_up_before_adr_0061", [True, False], ids=["set up", "test failed"])
async def test_turn_on_refuses_a_draft_a_drafted_workflow_owns(
    own: N8nLab, set_up_before_adr_0061: bool
):
    use_case_id, workflow_id = await drafted(own, set_up_before_adr_0061=set_up_before_adr_0061)

    refused = await move(own, "turn-on", use_case_id, "carol")

    assert (refused.status_code, refused.json()) == (409, {"detail": DEPLOY_FIRST})
    still = await own.row("SELECT draft FROM builder.use_cases WHERE use_case_id = %s", use_case_id)
    assert still == {"draft": True}
    assert own.n8n.workflows[workflow_id]["activeVersionId"] is None, "nothing went live"


async def test_the_deploy_turns_on_the_version_it_moved_and_never_one_saved_since(own: N8nLab):
    """A new schedule saved on a Draft keeps its version number and gives it a new n8n version,
    so the turn on compares both."""
    use_case_id, workflow_id = await drafted(own, set_up_before_adr_0061=False)
    moved = (await version_row(own, use_case_id, 1))["n8n_version_id"]
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call(
        "alice", "PUT", path, {"day": "friday", "at": "17:30", "expected_version": 1}
    )
    assert saved.status_code == 200, saved.text
    since = (await version_row(own, use_case_id, 1))["n8n_version_id"]
    assert since != moved
    trials = BuilderTrials(own.lab.builder, own.lab.h.orchestrator)

    stopped = await trials.turn_on(deploy_that_tested(use_case_id, moved), CAROL)

    assert stopped == Stop(NOT_THE_MOVED_VERSION)
    assert own.n8n.workflows[workflow_id]["activeVersionId"] is None, "nothing went live"
    assert await trials.turn_on(deploy_that_tested(use_case_id, since), CAROL) == Live(1, since)
    assert own.n8n.workflows[workflow_id]["activeVersionId"] == since
    published = await version_row(own, use_case_id, 1)
    assert published["published_by"] == "carol", "on in the presser's name"


async def test_safety_a_schedule_saved_on_a_drafted_draft_keeps_every_author(own: N8nLab):
    """The Fable review of DG10, M2. Dave and Carol drafted it, and its deploy's test failed, so
    it is a Draft with both as authors. Alice saves its schedule, then Carol's deploy turns it on.
    Its runs are Dave's work too, so Dave can't approve them (ADR 0026)."""
    use_case_id, _ = await drafted(own, set_up_before_adr_0061=False)
    authors = [{"by": "dave", "in": "portal"}, {"by": "carol", "in": "portal"}]
    async with own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET also = %s WHERE use_case_id = %s AND version = 1",
            (json(authors), use_case_id),
        )
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call(
        "alice", "PUT", path, {"day": "friday", "at": "17:30", "expected_version": 1}
    )
    assert saved.status_code == 200, saved.text
    since = (await version_row(own, use_case_id, 1))["n8n_version_id"]
    trials = BuilderTrials(own.lab.builder, own.lab.h.orchestrator)
    assert await trials.turn_on(deploy_that_tested(use_case_id, since), CAROL) == Live(1, since)

    row = await own.row(
        "SELECT also, published_by FROM builder.use_case_versions"
        " WHERE use_case_id = %s AND version = 1",
        use_case_id,
    )

    assert row is not None
    assert row["published_by"] == "carol"
    assert {"dave", "carol"} <= {a["by"] for a in row["also"]}, "both stay its authors"
