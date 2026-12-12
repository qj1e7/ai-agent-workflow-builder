"""Invariant: nobody who set a workflow's time approves a scheduled run of it, however often the
time moved, on a draft or by a change to the live workflow (review, 12 Dec 2026).

Alice saves the time, and Carol moves it in the sandbox, which makes her the schedule's owner
(the walk's fix). Once Carol's version is live, a scheduled run is the work of both: Carol pressed
Deploy to live and owns the schedule, and Alice is one of the version's authors. So the approval
gate refuses each of them a write of that run, and Bob, who is neither, may decide it.
"""

import pytest

from platform_api.builder.deploys import Passed
from platform_api.orchestration.approvals import (
    AnyApprover,
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalStep,
    Refusal,
    why_not,
)
from platform_api.orchestration.store import Store
from platform_api.shared import ApprovalId, Digest, Principal, ProposalId, Role, UserId
from tests.invariants.test_only_deployed_runs import first_call
from tests.support import BOB
from tests.test_changes import ChangeLab
from tests.test_draft_sandbox_edit import c, edit, now_an_approver, saves_the_time, sent
from tests.test_n8n_builder import BODY
from tests.test_n8n_versions import at_seven_thirty, lab, v

__all__ = ["c", "lab", "v"]

pytestmark = pytest.mark.anyio

APPROVER = frozenset({Role.OPERATOR, Role.APPROVER})


async def test_neither_who_set_the_time_nor_who_moved_it_approves_a_scheduled_run(c: ChangeLab):
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    await c.switch.turn_on(BOB)
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    await edit(c, use_case_id, "carol")
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Carol"
    approval_id = await sent(c, use_case_id, "carol")
    assert (await c.v.own.planner.approve(approval_id, user="bob")).status_code == 201
    await c.v.own.planner.work()
    assert (await c.v.view(use_case_id))["state"] == "on"

    await neither_approves_a_scheduled_run(c, use_case_id)


async def test_neither_who_set_the_time_nor_whose_change_moved_it_approves_a_scheduled_run(
    c: ChangeLab,
):
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    planner = c.v.own.planner
    await planner.approval_off()
    assert (await planner.press(use_case_id, "carol")).status_code == 200
    await planner.work()
    await c.switch.turn_on(BOB)
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Alice"
    change = await c.open(use_case_id, "carol")
    c.edit(change, at_seven_thirty)
    await c.done(change, "carol")
    deployed = await c.deploy(change, "carol")
    assert (await c.decide(deployed["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    await c.work()
    view = await c.v.view(use_case_id)
    assert (view["state"], view["version"], view["schedule"]["owner_name"]) == ("on", 3, "Carol")

    await neither_approves_a_scheduled_run(c, use_case_id)


async def neither_approves_a_scheduled_run(c: ChangeLab, use_case_id: str) -> None:
    """A scheduled run of the version in use is Alice's and Carol's work, so the gate refuses
    each of them, as Approvers, a write of it, and lets Bob decide it."""
    row = await c.v.own.row(
        "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert row is not None
    workflow_id = str(row["n8n_workflow_id"])
    db = c.v.own.lab.h.db
    async with db.transaction("orchestration") as uow:
        before = {run.run_id for run in await Store().list_runs(uow)}

    live = c.v.n8n.workflows[workflow_id]["activeVersionId"]
    answer, _ = await first_call(c.v, workflow_id, "trigger", live)
    assert (answer.status_code, answer.json()) == (200, {"goes_on": True}), answer.text
    async with db.transaction("orchestration") as uow:
        [scheduled] = [run for run in await Store().list_runs(uow) if run.run_id not in before]
    assert {UserId("alice"), UserId("carol")} <= scheduled.parties
    await now_an_approver(c, "carol")
    asked = ApprovalRequest(
        ApprovalId("apr_scheduled"),
        scheduled.run_id,
        ProposalId("prop_scheduled"),
        Digest("a" * 64),
        ApprovalPolicy((ApprovalStep("Ask an Approver", AnyApprover()),)),
        scheduled.parties,
    )
    for person in ("alice", "carol"):
        principal = Principal(UserId(person), APPROVER, person.title())
        assert why_not(asked, [], principal) == Refusal.OWN_WORK, person
    assert why_not(asked, [], BOB) is None
