"""A deploy approval ends when its deploy does (ADR 0061, amended 13 Dec 2026, I19). The safety
review of #441 found the gap: the platform restarted after it sent the request and before the
deploy kept it, and by then the person who pressed was no longer an Operator or the draft had
changed. The deploy ended, and the request went on as if it hadn't."""

import psycopg
import pytest

from platform_api.builder.deploys import NO_LONGER_AN_OPERATOR, never_live
from platform_api.builder.drafted_workflows import CHANGED
from platform_api.db import Database
from platform_api.orchestration.deploy_approvals import ended_words
from platform_api.shared import ApprovalId
from tests.conftest import PostgresUrls
from tests.support import BOB, deploy_requests, stands, stopped_before_it_was_kept
from tests.test_deploys import record, restarted
from tests.test_drafted_workflows import Lab, lab
from tests.test_one_deploy_request import decide, pressed

__all__ = ["lab"]

pytestmark = pytest.mark.anyio

WHY: dict[str, str] = {"not an Operator": NO_LONGER_AN_OPERATOR, "changed": CHANGED}
"""What ended the deploy while the platform was down, and the words its record keeps."""


def happened(postgres: PostgresUrls, why: str, drafted_id: str) -> None:
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        if why == "not an Operator":
            conn.execute("UPDATE orchestration.people SET is_operator = false WHERE id = 'carol'")
        else:
            conn.execute(
                "UPDATE builder.drafted_revisions SET digest = 'changed' WHERE drafted_id = %s",
                (drafted_id,),
            )


def said(why: str) -> str:
    """The deploy's own line, as the draft's card and the approval page show it."""
    return ended_words(never_live(WHY[why]))


@pytest.mark.parametrize("why", list(WHY))
async def test_a_request_nobody_decided_ends_with_a_deploy_a_restart_ended(
    lab: Lab, db: Database, postgres: PostgresUrls, why: str
):
    view = await lab.start(user="alice")
    approval_id = await pressed(lab, view)
    await stopped_before_it_was_kept(lab.db, approval_id)
    happened(postgres, why, view["drafted_id"])

    restarted(lab, db)
    await lab.work()

    assert (await record(lab, view["drafted_id"])).state == "failed"
    assert await deploy_requests(lab.db, view["drafted_id"]) == [(approval_id, "ended")]
    assert await lab.approvals.waiting_for(BOB) == [], "it left Bob's Needs you"
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    assert (page["approval"]["status"], page["you_can_decide"]) == ("ended", False)
    assert page["deploy"]["words"] == never_live(WHY[why]), "the deploy's own line says why"
    last = lab.channel.updated[-1]
    assert last.card.state == "ended", "its Teams card says it ended"
    assert stands(last) == f"Cancelled before an answer. {said(why)}"
    late = await lab.approve(approval_id)
    assert late.status_code == 403, late.text
    assert late.json()["detail"] == said(why)
    assert lab.n8n.saved == [] and lab.trials.on == []


@pytest.mark.parametrize("why", list(WHY))
async def test_a_yes_a_restart_left_behind_says_on_the_teams_card_that_nothing_went_live(
    lab: Lab, db: Database, postgres: PostgresUrls, why: str
):
    view = await lab.start(user="alice")
    approval_id = await pressed(lab, view)
    await stopped_before_it_was_kept(lab.db, approval_id)
    await decide(lab, approval_id, "approve")
    happened(postgres, why, view["drafted_id"])

    restarted(lab, db)
    await lab.work()

    assert (await record(lab, view["drafted_id"])).state == "failed"
    last = lab.channel.updated[-1]
    assert stands(last).startswith("Approved by Bob ")
    assert stands(last).endswith(said(why))
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    assert (page["approval"]["status"], page["deploy"]["words"]) == (
        "approved",
        never_live(WHY[why]),
    )
    assert lab.n8n.saved == [] and lab.trials.on == []


async def test_a_late_yes_before_the_request_ended_is_refused_and_a_restart_ends_it(
    lab: Lab, db: Database, postgres: PostgresUrls, monkeypatch: pytest.MonkeyPatch
):
    """The platform stopped again after the deploy ended and before its request was told."""
    view = await lab.start(user="alice")
    approval_id = await pressed(lab, view)
    await stopped_before_it_was_kept(lab.db, approval_id)
    happened(postgres, "not an Operator", view["drafted_id"])

    async def stopped(approval_id: ApprovalId) -> None:
        raise ConnectionError("the process stopped")

    with monkeypatch.context() as cut:
        cut.setattr(lab.approvals, "deploy_ended", stopped, raising=False)
        restarted(lab, db)
        await lab.work()
        assert (await record(lab, view["drafted_id"])).state == "failed"
        late = await lab.approve(approval_id)
        assert late.status_code == 403, late.text
        assert late.json()["detail"] == said("not an Operator")

    restarted(lab, db)
    await lab.work()

    assert await deploy_requests(lab.db, view["drafted_id"]) == [(approval_id, "ended")]
    assert lab.channel.updated[-1].card.state == "ended"
    assert lab.n8n.saved == [] and lab.trials.on == []


def test_an_ended_deploy_says_nothing_went_live_once():
    assert ended_words(CHANGED) == CHANGED
