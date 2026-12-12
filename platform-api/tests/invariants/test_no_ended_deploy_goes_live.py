"""P1, for a deploy that ended (ADR 0061, amended 13 Dec 2026, I19). A deploy that ended without
going live takes no further step, so nothing on its approval request can put it live. A yes that
comes after the end is refused, and one that came before moves nothing, through any number of the
worker's rounds."""

from datetime import timedelta

import pytest

from platform_api.db import Database
from tests.conftest import PostgresUrls
from tests.support import BOB, stopped_before_it_was_kept
from tests.test_deploys import record, restarted
from tests.test_drafted_workflows import Lab, lab
from tests.test_one_deploy_request import decide, pressed
from tests.test_request_ends_with_its_deploy import WHY, happened

__all__ = ["lab"]

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("decided", [False, True], ids=["undecided", "approved"])
@pytest.mark.parametrize("why", list(WHY))
async def test_no_ended_deploy_s_approval_puts_anything_live(
    lab: Lab, db: Database, postgres: PostgresUrls, why: str, decided: bool
):
    view = await lab.start(user="alice")
    approval_id = await pressed(lab, view)
    await stopped_before_it_was_kept(lab.db, approval_id)
    if decided:
        await decide(lab, approval_id, "approve")
    happened(postgres, why, view["drafted_id"])
    restarted(lab, db)
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "failed"

    yes = await lab.approve(approval_id)

    assert yes.status_code == (200 if decided else 403), yes.text
    assert await lab.approvals.waiting_for(BOB) == []
    assert lab.deploys is not None
    for later in range(4):
        await lab.approvals.work_once(db.clock() + timedelta(minutes=10 * later))
        await lab.deploys.work_once(db.clock() + timedelta(minutes=10 * later))
    assert (await record(lab, view["drafted_id"])).state == "failed"
    assert lab.n8n.saved == [] and lab.trials.on == [], "nothing reached n8n or went on"
