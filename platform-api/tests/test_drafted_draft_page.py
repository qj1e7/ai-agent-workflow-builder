"""A drafted workflow whose deploy's test run failed stays a draft workflow (walk 5, M3-01). Its
page must offer the drafted workflow's own Deploy to live, so the workflow names the drafted
workflow it was set up from while it is a draft. A Planner layout has none, and its page asks
GET /api/v1/use-cases/{id}/deploy instead."""

from typing import Any, cast

import pytest

from platform_api.builder.deploys import TEST_FAILED, Passed, Stop, never_live, newest_and_going
from platform_api.builder.service import Builder
from platform_api.db import json
from platform_api.orchestration.version_digest import workflow_digest
from tests.support import CAROL
from tests.test_drafted_workflows import Lab, lab

pytestmark = pytest.mark.anyio

__all__ = ["lab"]


def builder(lab: Lab) -> Builder:
    return Builder(lab.db, cast(Any, None), cast(Any, None), "http://localhost:8000")


async def test_a_draft_whose_deploy_test_failed_names_the_drafted_workflow_that_deploys_it(
    lab: Lab,
):
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    await lab.deployed(view, user="carol")
    [use_case] = await lab.use_cases()

    shown = await builder(lab).get_use_case(use_case["use_case_id"], CAROL)

    assert shown is not None
    assert (shown.state, shown.drafted_id) == ("draft", view["drafted_id"])
    [listed] = (await builder(lab).list_use_cases(CAROL)).use_cases
    assert listed.drafted_id == view["drafted_id"]


async def test_a_draft_that_never_was_live_does_not_say_the_workflow_stays_as_it_was(lab: Lab):
    """W16h B5: a new workflow has nothing to stay as. The sentence stays for a workflow that was
    live (a fix, a change, a deploy again)."""
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    set_up = await lab.deployed(view, user="carol")

    mine = await lab.mine(set_up["drafted_id"])

    assert mine["deploy"]["words"] == "The test run stopped, so it never went live."
    assert never_live(TEST_FAILED) == "The test run stopped, so it never went live."
    assert never_live("It never went live. The workflow stays as it was. Press again.") == (
        "It never went live. Press again."
    )


CHANGED_SINCE_SET_UP = (
    "It changed after it was set up, so it can’t go live as it is. Delete it and draft it again."
)


async def test_an_answer_after_a_failed_test_deploys_from_its_card_never_from_the_old_page(
    lab: Lab,
):
    """Walk 5 review, m7, then W16h A1: the draft's page draws the version its deploy moved, and
    an answer on the card after the failed test makes a newer revision. Deploy to live on the
    card puts that revision into the same workflow (W16h A1). The page names the version it
    drew, so its press is refused before anyone is asked, and the card shows the newer one."""
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    set_up = await lab.deployed(view, user="carol")

    await lab.answer(set_up, "approvers", choice="2 Approvers, one after the other")
    answered = await lab.mine(set_up["drafted_id"])

    assert answered["revision"] == set_up["revision"] + 1
    assert (answered["can_deploy"], answered["moved_revision"]) == (True, set_up["revision"])
    [use_case] = await lab.use_cases()
    drawn = await builder(lab).get_use_case(use_case["use_case_id"], CAROL)
    assert drawn is not None
    asked = len(lab.channel.posted)
    path = f"/api/v1/drafted-workflows/{set_up['drafted_id']}/deploy"
    body = {"revision": answered["revision"], "digest": drawn.digest}
    from_page = await lab.call("carol", "POST", path, body)
    assert (from_page.status_code, from_page.json()["detail"]) == (409, NOT_AS_DRAWN)
    assert len(lab.channel.posted) == asked
    from_card = await lab.deploy(answered["drafted_id"], answered["revision"])
    assert from_card.status_code == 200, from_card.text


NOT_AS_DRAWN = "It changed after you looked at it. Look again before you deploy it."


async def test_the_draft_s_page_deploys_only_the_version_it_drew(lab: Lab):
    """Walk 5 review, m7: the draft's page names the version it drew with its Deploy to live, so
    a press that would put any other live is refused before anyone is asked."""
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    set_up = await lab.deployed(view, user="carol")
    [use_case] = await lab.use_cases()
    drawn = await builder(lab).get_use_case(use_case["use_case_id"], CAROL)
    assert drawn is not None
    path = f"/api/v1/drafted-workflows/{set_up['drafted_id']}/deploy"

    other = await lab.call("carol", "POST", path, {"revision": 2, "digest": "0" * 64})

    assert (other.status_code, other.json()["detail"]) == (409, NOT_AS_DRAWN)
    lab.trials.answer = Passed()
    pressed = await lab.call("carol", "POST", path, {"revision": 2, "digest": drawn.digest})
    assert pressed.status_code == 200, pressed.text


async def _failed(lab: Lab) -> dict[str, Any]:
    """Alice's draft, deployed by Carol and approved by Bob, whose deploy's test run stopped."""
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    failed = await lab.deployed(view, user="carol")
    assert (failed["state"], failed["deploy"]["state"]) == ("draft", "test_failed")
    return await lab.mine(view["drafted_id"])


def _at_hour(document: dict[str, Any], hour: int) -> None:
    for node in document["nodes"]:
        for rule in (node.get("parameters", {}).get("rule") or {}).get("interval", []):
            rule["triggerAtHour"] = hour


async def test_w16h_a1_a_draft_whose_test_stopped_changes_in_the_sandbox_and_deploys_again(
    lab: Lab,
):
    """W16h A1: "Walk18 broken" offered no way to change it by hand once its deploy's test run
    stopped, and its sandbox copy was gone. An Operator with n8n access opens it in the sandbox,
    Done makes the next revision of the same draft, and Deploy to live puts that revision into
    the same n8n workflow as its next version, after an Approver who is no party says yes."""
    failed = await _failed(lab)
    drafted_id = failed["drafted_id"]
    assert (failed["can_edit_in_n8n"], failed["moved_revision"]) == (True, failed["revision"])
    assert failed["can_discard"] is False, "Delete on its workflow's page removes it"

    path = f"/api/v1/drafted-workflows/{drafted_id}/n8n"
    opened = await lab.call("alice", "POST", path, {"revision": failed["revision"]})
    assert opened.status_code == 200, opened.text
    copy = opened.json()["sandbox"]["workflow_id"]
    _at_hour(lab.sandbox.held[copy], 17)
    done = await lab.call("alice", "POST", f"{path}/done")
    assert done.status_code == 200, done.text
    after = await lab.mine(drafted_id)
    assert (after["revision"], after["made_by"], after["state"]) == (
        failed["revision"] + 1,
        "n8n",
        "draft",
    )
    assert (after["can_deploy"], after["why_not_deploy"]) == (True, None)
    assert after["moved_revision"] == failed["revision"], "its page still draws the one moved"
    [use_case] = await lab.use_cases()
    async with lab.db.connection("builder") as conn:
        stopped, _ = await newest_and_going(conn, use_case["use_case_id"])
    assert stopped is not None and lab.deploys is not None
    assert await lab.deploys.still_newest(stopped) is False, (
        "a new revision ends the draft's test runs (ADR 0061, amended 6 Dec 2026)"
    )
    await lab.drafted.copies.sweep()
    assert (await lab.mine(drafted_id))["sandbox"]["state"] == "built", "the sweep keeps it"

    lab.trials.answer = Passed()
    pressed = await lab.deploy(drafted_id, after["revision"], user="carol")
    assert pressed.status_code == 200, pressed.text
    asked = pressed.json()["approval"]["approval_id"]
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{asked}")).json()
    own = await lab.call(
        "alice",
        "POST",
        f"/api/v1/deploy-approvals/{asked}/decisions",
        {"verdict": "approve", "digest": page["digest"]},
    )
    assert own.status_code == 403, "Alice changed it in the sandbox, so she can't approve it"
    assert (await lab.approve(asked)).status_code == 201
    await lab.work()

    live = await lab.read(drafted_id)
    assert live["state"] == "deployed"
    assert len(lab.n8n.saved) == 1, "the same n8n workflow, never a second one"
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT u.current_version, v.document FROM builder.use_cases u"
                " JOIN builder.use_case_versions v ON v.use_case_id = u.use_case_id"
                " AND v.version = u.current_version"
            )
        ).fetchone()
    assert row is not None
    assert row["current_version"] == 2, "its next version, which the turn on publishes"
    assert workflow_digest(row["document"]) == workflow_digest(lab.n8n.held["wf1"].document)
    assert any(
        rule.get("triggerAtHour") == 17
        for node in lab.n8n.held["wf1"].document["nodes"]
        for rule in (node.get("parameters", {}).get("rule") or {}).get("interval", [])
    )


async def test_w16h_a1_a_draft_whose_workflow_changed_since_takes_no_new_revision(lab: Lab):
    """Once its workflow holds a version no revision of the draft is, as after Save schedule on
    Workflows, Deploy to live can't put a revision there without losing that change. The card
    says so, and offers no Edit in the sandbox it could not finish."""
    failed = await _failed(lab)
    async with lab.db.transaction("builder") as uow:
        row = await (
            await uow.conn.execute(
                "SELECT use_case_id, current_version, document FROM builder.use_case_versions"
                " JOIN builder.use_cases USING (use_case_id)"
                " WHERE version = current_version"
            )
        ).fetchone()
        assert row is not None
        document = row["document"]
        _at_hour(document, 6)
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = %s"
            " WHERE use_case_id = %s AND version = %s",
            (json(document), row["use_case_id"], row["current_version"]),
        )

    now = await lab.mine(failed["drafted_id"])

    assert (now["can_deploy"], now["why_not_deploy"]) == (False, CHANGED_SINCE_SET_UP)
    assert now["can_edit_in_n8n"] is False
    path = f"/api/v1/drafted-workflows/{failed['drafted_id']}/n8n"
    opened = await lab.call("alice", "POST", path, {"revision": failed["revision"]})
    assert (opened.status_code, opened.json()["detail"]) == (409, CHANGED_SINCE_SET_UP)
