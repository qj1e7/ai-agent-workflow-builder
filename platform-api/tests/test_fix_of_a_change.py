"""Fix it for me on a change whose test run failed (ADR 0055, amended 6 Dec 2026). A change's
Deploy to live tried its version beside the version in use, and that test run stopped. A fix
starts from the change's version, keeps the change's edits and changes only the failed part. It
goes live as any fix does, beside the version in use it was made from, with the change's people
among its parties. A new workflow's draft, a fix of a fix and a version that isn't live stay
refused, each in its own words."""

from collections.abc import Callable
from typing import Any

import pytest

from platform_api.builder.changes import candidate_of
from platform_api.builder.fixes import NOT_DEPLOYED, NOT_IN_THE_WORKFLOW, OUTSIDE
from platform_api.db import json
from platform_api.monitoring import FixStartedData, RunFailedData
from platform_api.orchestration import WorkflowPlan, sandbox_form, workflow_digest
from platform_api.shared import OLD_VERSION_NOT_DEPLOYED, VERSION_NOT_DEPLOYED
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import drafted
from tests.test_fix_after_a_change import document_of
from tests.test_fix_approval import (
    ASK,
    PROPOSE,
    READ,
    RUN,
    FixLab,
    asking,
    fix_lab,
    fixed,
)

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab"]

CHANGE = "chg_01CAROL"
CHANGE_DEPLOY = "dep_01CHANGE"
CHANGE_DRAFT = "v-change"
"""The n8n draft the change's deploy wrote beside the version in use, which its test run ran."""
CAROLS_SUBJECT = "={{ 'Release ' + $json.tag }}"

type Edit = Callable[[dict[str, Any]], None]


def carols_subject(copy: dict[str, Any]) -> None:
    """Carol's change sets the ticket's subject, on the block where its test run then stops."""
    [propose] = [n for n in copy["nodes"] if n["name"] == PROPOSE]
    propose["parameters"]["subject"] = CAROLS_SUBJECT


def one_approver(copy: dict[str, Any]) -> None:
    """Carol's change lowers the Ask an Approver step from two Approvers to one."""
    [ask] = [n for n in copy["nodes"] if n["name"] == ASK]
    ask["parameters"]["approvers"] = 1


async def change_failed_its_test_run(
    fix_lab: FixLab,
    use_case_id: str,
    edit: Edit = carols_subject,
    *,
    state: str = "test_failed",
    pressed_by: str = "dave",
) -> dict[str, Any]:
    """Carol changed version 1 through a sandbox copy, Dave pressed its Deploy to live with
    approval off, and the deploy wrote it over n8n's draft and ran it as its test run, RUN, which
    stopped: the deploy ended as `state`."""
    base = await document_of(fix_lab, use_case_id, 1)
    copy = sandbox_form(base)
    edit(copy)
    document = candidate_of(copy, base, {}, use_case_id)
    digest = workflow_digest(document)
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.changes (change_id, use_case_id, name, base_version,"
            " base_digest, opened_by, opened_at, copy_id, document, digest, grade, findings,"
            " read_back_at, test_failed_at) VALUES (%s, %s, 'Release check', 1, %s, 'carol', %s,"
            " 'copy', %s, %s, 'can_run', '[]', %s, %s)",
            (
                CHANGE,
                use_case_id,
                workflow_digest(base),
                uow.now,
                json(document),
                digest,
                uow.now,
                uow.now if state == "test_failed" else None,
            ),
        )
        await uow.conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, subject_id, revision, digest,"
            " state, pressed_by, pressed_at, approval, approval_off_by, approval_off_at, version,"
            " n8n_version_id, test_run_id) VALUES (%s, %s, %s, 2, %s, %s, %s, %s, 'off', 'bob',"
            " %s, 1, %s, %s)",
            (
                CHANGE_DEPLOY,
                use_case_id,
                CHANGE,
                digest,
                state,
                pressed_by,
                uow.now,
                uow.now,
                CHANGE_DRAFT,
                RUN,
            ),
        )
        await uow.conn.execute(
            "INSERT INTO builder.tried_versions (n8n_version_id, use_case_id, document, digest,"
            " tried_by, tried_at) VALUES (%s, %s, %s, %s, %s, %s)",
            (CHANGE_DRAFT, use_case_id, json(document), digest, pressed_by, uow.now),
        )
    return document


async def stopped_in_the_change(fix_lab: FixLab, edit: Edit = carols_subject) -> str:
    """Version 1 is live, Carol's change of it failed its test run at Propose a ticket."""
    use_case_id = await fix_lab.set_up()
    await change_failed_its_test_run(fix_lab, use_case_id, edit)
    await fix_lab.stop(use_case_id, ran=CHANGE_DRAFT)
    return use_case_id


def subject_of(plan: WorkflowPlan) -> object:
    return next(b for b in plan.blocks if b.name == PROPOSE).parameters["subject"]


# Test 1: offered, from the change's version


async def test_a_change_s_failed_test_run_is_offered_a_fix_that_starts_from_the_change(
    fix_lab: FixLab,
):
    """Test 1. The run is the change's deploy's own test run and ran the change's version, so
    the fix starts from the change's copy as Done read it back, and its start names the change."""
    use_case_id = await stopped_in_the_change(fix_lab)

    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (True, None)
    asked = await fix_lab.ask()

    change = await fix_lab.lab.drafted.change_plan(CHANGE)
    in_use = await fix_lab.lab.drafted.version_plan(use_case_id, 1)
    assert change is not None and in_use is not None
    assert fix_lab.stopped() == change.plan, "the change's read-back plan"
    assert subject_of(fix_lab.stopped()) == CAROLS_SUBJECT != subject_of(in_use.plan)
    [started] = [e.data for e in await fix_lab.fix_events() if e.kind == "fix_started"]
    assert isinstance(started, FixStartedData)
    assert (started.fix_id, started.change_id) == (asked["fix_id"], CHANGE)


async def test_the_fix_of_a_change_keeps_the_change_s_edits_and_is_the_next_version(
    fix_lab: FixLab,
):
    await stopped_in_the_change(fix_lab)
    await fix_lab.ask()
    await fix_lab.proven()

    stored = await fix_lab.store()

    assert stored.status_code == 200, stored.text
    assert stored.json()["version"] == 2, "the next version of the version in use"


# Test 2: the scope is the change's version


async def test_a_store_that_changes_another_block_of_the_change_is_refused(fix_lab: FixLab):
    """Test 2. The scope check measures against the change's version, not the version in use."""
    await stopped_in_the_change(fix_lab)
    await fix_lab.ask()
    stopped = fix_lab.stopped()
    wider = fixed(stopped).model_copy(
        update={
            "blocks": [
                b.model_copy(update={"parameters": {**b.parameters, "note": "also"}})
                if b.name == READ
                else b
                for b in fixed(stopped).blocks
            ]
        }
    )
    await fix_lab.proven(wider)

    refused = await fix_lab.store(wider)

    assert (refused.status_code, refused.json()["detail"]) == (422, OUTSIDE)


async def test_a_store_that_puts_the_change_s_other_block_back_as_in_use_is_refused(
    fix_lab: FixLab,
):
    """Test 2, red team. Carol's change lowered the Ask an Approver step, then its test run
    stopped at Propose a ticket. A "fix" that also puts the step back as the version in use had
    it reaches past the failed part, though it matches the version in use there."""
    fix_lab.lab.drafter.answers = [drafted(asking(release_check()))]
    await stopped_in_the_change(fix_lab, one_approver)
    await fix_lab.ask()
    stopped = fix_lab.stopped()
    assert next(b for b in stopped.blocks if b.name == ASK).parameters["approvers"] == 1
    put_back = asking(fixed(stopped), 2)
    await fix_lab.proven(put_back)

    refused = await fix_lab.store(put_back)

    assert (refused.status_code, refused.json()["detail"]) == (422, OUTSIDE)


# Test 8: a version that isn't live


@pytest.mark.parametrize("message", [VERSION_NOT_DEPLOYED, OLD_VERSION_NOT_DEPLOYED])
async def test_a_stop_because_the_version_isn_t_live_says_so(fix_lab: FixLab, message: str):
    """Test 8 (W16d, follow-up 8). The cause is which version ran, not a block, so the offer
    says so in the run page's own words, never the general refusal. The run's next step says
    what to do."""
    stop = RunFailedData.model_validate(
        {"stage": "pending", "reason": "SafetyDenied", "retryable": False, "message": message}
    )
    await fix_lab.set_up_and_stop(failed=stop)

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not, offer.instead) == (False, NOT_DEPLOYED, None)
    assert NOT_DEPLOYED == "This version isn’t live, so a fix can’t help."
    assert offer.why_not != NOT_IN_THE_WORKFLOW
    assert (await fix_lab.ask(status=409))["detail"] == NOT_DEPLOYED
    assert fix_lab.runtime.started == []
