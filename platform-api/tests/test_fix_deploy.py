"""Deploy to live for a fix (ADR 0055, section 7, and ADR 0061, DEPLOY-GATE-PLAN DG6). A fix that
is ready goes live through Deploy to live: with the approval switch on, one Approver who isn't a
party says yes first; with it off, one press takes it live. Its deploy's move puts the fixed
version in n8n as the workflow's draft, beside the version in use, and tries it with the one real
test run, which stops at the yes and writes nothing (ADR 0044). Only once that passed does the
turn on put it live, as a new version whose authors are the fix's parties. A fix an Approver
approved before Deploy to live waits for a press, and needs no new approval."""

import importlib
from copy import deepcopy
from typing import Any, LiteralString, cast

import psycopg
import pytest

from platform_api.builder.beside_deploys import NOT_AS_PRESSED, Trying, WentLive
from platform_api.builder.deploys import TEST_FAILED as DEPLOY_TEST_FAILED
from platform_api.builder.deploys import Passed, Stop
from platform_api.builder.fixes import APPROVED, FIX_NAME, IN_SHORT, STALE, TEST_FAILED
from platform_api.builder.layout import RECORD, record_runs
from platform_api.builder.service import NOT_TAKEN
from platform_api.db import json
from platform_api.orchestration import TYPE_OF
from platform_api.orchestration.deploy_approvals import DeployAsk
from platform_api.orchestration.jira import PRACTICE_SITE
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import (
    NOT_DEPLOYED_VERSION,
    ExecutionFacts,
    NodeCall,
    NodeCatalog,
    RecordCall,
    Recorded,
    StartKind,
)
from platform_api.orchestration.runs import Failed, Working
from platform_api.shared import Digest, N8nExecutionId, RunId, UserId
from tests import support
from tests.conftest import PostgresUrls
from tests.support import line_text
from tests.test_fix_approval import TRIED_DRAFT, FixLab, approved, fix_lab
from tests.test_n8n_builder import WRITES, as_linked
from tests.test_n8n_calls import FakeN8n as Executions
from tests.test_n8n_calls import FakeSources
from tests.test_n8n_lifecycle import MONDAY_NINE, made, version_row
from tests.test_n8n_versions import Versions, lab, v
from tests.test_orchestrator import mint

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab", "lab", "v"]

ALICE, CAROL = UserId("alice"), UserId("carol")
CAROL_ON = support.CAROL


def fields_set_first(document: dict[str, Any]) -> dict[str, Any]:
    """n8n's own Edit Fields block put before the Read, which Record the run then comes before,
    as a person's change or a fix may lay it out."""
    shaped = deepcopy(document)
    read = next(n["name"] for n in shaped["nodes"] if n["type"] == TYPE_OF["read"])
    for outputs in shaped["connections"].values():
        for targets in outputs["main"]:
            for target in targets:
                if target["node"] == read:
                    target["node"] = "Set fields"
    shaped["connections"]["Set fields"] = {"main": [[{"node": read, "type": "main", "index": 0}]]}
    shaped["nodes"].append(
        {
            "id": "set-fields",
            "name": "Set fields",
            "type": "n8n-nodes-base.set",
            "typeVersion": 3.4,
            "position": [0, 0],
            "parameters": {},
        }
    )
    return shaped


def with_a_new_note(document: dict[str, Any]) -> dict[str, Any]:
    fixed = deepcopy(document)
    for node in fixed["nodes"]:
        if node["type"] == "n8n-nodes-base.stickyNote":
            node["parameters"]["content"] = node["parameters"].get("content", "") + " Fixed."
    return fixed


async def test_the_fix_is_tried_as_a_test_run_that_stops_at_the_yes_while_the_old_one_runs(
    v: Versions,
):
    use_case_id, workflow_id = await made(v.own, on=True)
    live = v.n8n.workflows[workflow_id]["activeVersionId"]
    first = await version_row(v.own, use_case_id, 1)

    trying = await v.builder.try_beside(
        use_case_id,
        with_a_new_note(first["document"]),
        CAROL_ON,
        stopped_version=1,
        key="deploy-test:dep_1",
    )
    assert isinstance(trying, Trying), trying
    again = await v.builder.try_beside(
        use_case_id,
        with_a_new_note(first["document"]),
        CAROL_ON,
        stopped_version=1,
        key="deploy-test:dep_1",
    )
    assert again == trying, "a retry of the deploy's move finds the same test run"

    held = v.n8n.workflows[workflow_id]
    assert held["activeVersionId"] == live, "the version in use stays live while it is tried"
    assert held["versionId"] == trying.draft
    run = await v.own.lab.h.orchestrator.get_run(RunId(trying.run_id))
    assert run is not None
    spec = run.record.spec
    assert (spec.test, spec.stops_at_gate) == (True, True)
    assert spec.n8n is not None and spec.n8n.draft_version == trying.draft
    assert (await v.view(use_case_id))["version"] == 1


async def test_only_then_the_fix_goes_live_as_a_new_version_with_the_fix_s_parties(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    first = await version_row(v.own, use_case_id, 1)
    fixed = with_a_new_note(first["document"])
    trying = await v.builder.try_beside(use_case_id, fixed, CAROL_ON, stopped_version=1)
    assert isinstance(trying, Trying)

    put = await v.builder.put_tried_live(
        use_case_id, trying, fixed, CAROL, frozenset({ALICE, CAROL}), stopped_version=1
    )
    second = await version_row(v.own, use_case_id, 2)
    assert put == WentLive(paused=False, version=2, n8n_version_id=second["n8n_version_id"])
    view = await v.view(use_case_id)
    assert (view["state"], view["version"]) == ("on", 2)
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == second["n8n_version_id"]
    assert {ALICE, CAROL} <= await v.parties(use_case_id, 2, workflow_id)


async def test_a_version_a_person_made_meanwhile_keeps_the_fix_from_being_tried_or_going_live(
    v: Versions,
):
    """The check and the act are one, under the workflow's lock: a fix made for version 1 never
    goes live over a version 2 a person made while it waited or was tried."""
    use_case_id, workflow_id = await made(v.own, on=True)
    first = await version_row(v.own, use_case_id, 1)
    fixed = with_a_new_note(first["document"])
    trying = await v.builder.try_beside(use_case_id, fixed, CAROL_ON, stopped_version=1)
    assert isinstance(trying, Trying)

    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await v.call("carol", "PUT", path, {**MONDAY_NINE, "expected_version": 1})
    assert saved.status_code == 200, saved.text
    live = v.n8n.workflows[workflow_id]["activeVersionId"]

    refused = await v.builder.put_tried_live(
        use_case_id, trying, fixed, CAROL, frozenset({ALICE, CAROL}), stopped_version=1
    )
    assert refused == STALE
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == live
    assert (await v.view(use_case_id))["version"] == 2
    again = await v.builder.try_beside(use_case_id, fixed, CAROL_ON, stopped_version=1)
    assert again == STALE


async def test_a_workflow_an_operator_paused_stays_paused_with_the_fix_saved_for_its_resume(
    v: Versions,
):
    use_case_id, workflow_id = await made(v.own, on=True)
    assert (await v.own.lab.move("alice", "pause", use_case_id)).status_code == 200
    first = await version_row(v.own, use_case_id, 1)
    fixed = with_a_new_note(first["document"])
    trying = await v.builder.try_beside(use_case_id, fixed, CAROL_ON, stopped_version=1)
    assert isinstance(trying, Trying), trying

    put = await v.builder.put_tried_live(
        use_case_id, trying, fixed, CAROL, frozenset({ALICE, CAROL}), stopped_version=1
    )
    second = await version_row(v.own, use_case_id, 2)
    assert put == WentLive(paused=True, version=2, n8n_version_id=second["n8n_version_id"])
    view = await v.view(use_case_id)
    assert (view["state"], view["version"]) == ("paused", 2)
    assert second["published_by"] is None, "nobody put it live"


TEST_EXECUTION = N8nExecutionId("21")


async def record_the_run(
    v: Versions, workflow_id: str, run_id: str, ran: str, kind: StartKind = "test"
) -> object:
    """n8n runs version `ran` for the run, with the start our API issued for it, as the
    walkthrough's execution 21 did by hand for a test run, and Record the run, the block after
    the trigger, makes the run's first call. It goes through the version check like every
    block's first call."""
    h = v.own.lab.h
    async with h.db.transaction("orchestration") as uow:
        start = await CallBook().issue_start(uow, RunId(run_id), kind, workflow_id)
    mode = "manual" if kind == "test" else "webhook"
    settings = v.n8n.workflows[workflow_id].get("settings")
    executions = Executions(
        {TEST_EXECUTION: ExecutionFacts(workflow_id, mode, None, start.nonce, ran, settings)}
    )
    facts, sources = v.builder.facts, FakeSources()
    calls = NodeCalls(
        h.db,
        h.log,
        h.agent,
        mint,
        NodeCatalog(facts, sources, WRITES),
        facts,
        executions,
        sources,
        {"jira": PRACTICE_SITE},
    )
    return await calls.call(NodeCall(TEST_EXECUTION, RECORD, RecordCall()))


async def its_deploy_tests(v: Versions, use_case_id: str, workflow_id: str, trying: Trying) -> None:
    """A deploy moved the tried version and keeps its test run, as the deploy's move does. A
    version no record makes deployed counts only for its own deploy's test run (ADR 0061, amended
    6 Dec 2026)."""
    settings = v.n8n.workflows[workflow_id].get("settings") or {}
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, approval_off_by, approval_off_at, version, n8n_workflow_id,"
            " n8n_version_id, settings, test_run_id) VALUES ('dep_tried', %s, 'moved', 'carol',"
            " %s, 'off', 'bob', %s, 2, %s, %s, %s, %s)",
            (
                use_case_id,
                uow.now,
                uow.now,
                workflow_id,
                trying.draft,
                json(settings),
                trying.run_id,
            ),
        )


async def test_the_test_run_of_an_approved_fix_passes_the_version_check(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    first = await version_row(v.own, use_case_id, 1)
    fixed = record_runs(fields_set_first(first["document"]), use_case_id)
    assert RECORD in {node["name"] for node in fixed["nodes"]}
    trying = await v.builder.try_beside(use_case_id, fixed, CAROL_ON, stopped_version=1)
    assert isinstance(trying, Trying), trying
    await its_deploy_tests(v, use_case_id, workflow_id, trying)

    answer = await record_the_run(v, workflow_id, trying.run_id, trying.draft)

    assert answer == Recorded(goes_on=True)
    run = await v.own.lab.h.orchestrator.get_run(RunId(trying.run_id))
    assert run is not None and isinstance(run.record.state, Working)


async def test_safety_an_approved_draft_runs_only_as_its_test_run(v: Versions):
    """The safety review's m1: the version tried beside the one in use counts in the version
    check only for its test run. Published in n8n before its test run passed, by someone in
    n8n's editor or by a put live whose transaction then failed, Run now of it is refused at its
    first block, as it was before its yes."""
    use_case_id, workflow_id = await made(v.own, on=True)
    first = await version_row(v.own, use_case_id, 1)
    trying = await v.builder.try_beside(
        use_case_id, with_a_new_note(first["document"]), CAROL_ON, stopped_version=1
    )
    assert isinstance(trying, Trying), trying
    path = f"/api/v1/use-cases/{use_case_id}/runs"
    started = await v.call("alice", "POST", path, {"test": False})
    assert started.status_code == 201, started.text
    run_id = started.json()["run_id"]

    answer = await record_the_run(v, workflow_id, run_id, trying.draft, kind="run_now")

    assert answer == NOT_DEPLOYED_VERSION
    run = await v.own.lab.h.orchestrator.get_run(RunId(run_id))
    assert run is not None and isinstance(run.record.state, Failed)


async def test_safety_the_same_draft_tried_for_another_document_is_refused(v: Versions):
    """n8n keeps a draft's version id when only the name or settings change, so the record of
    what was tried there names another document. It never counts as this one's."""
    use_case_id, _ = await made(v.own, on=True)
    first = await version_row(v.own, use_case_id, 1)
    fixed = with_a_new_note(first["document"])
    trying = await v.builder.try_beside(use_case_id, fixed, CAROL_ON, stopped_version=1)
    assert isinstance(trying, Trying), trying

    renamed = {**fixed, "name": f"{fixed['name']}, renamed"}
    again = await v.builder.try_beside(use_case_id, renamed, CAROL_ON, stopped_version=1)

    assert again == NOT_TAKEN
    kept = await v.own.row(
        "SELECT document FROM builder.tried_versions WHERE n8n_version_id = %s", trying.draft
    )
    assert kept == {"document": fixed}, "the first try's record stands"


async def test_safety_a_version_nobody_approved_is_still_refused_at_its_first_block(v: Versions):
    """Someone saves the draft in n8n's editor over the version an Approver said yes to: what n8n
    runs then is a version nobody approved, and its run stops at Record the run."""
    use_case_id, workflow_id = await made(v.own, on=True)
    first = await version_row(v.own, use_case_id, 1)
    trying = await v.builder.try_beside(
        use_case_id, with_a_new_note(first["document"]), CAROL_ON, stopped_version=1
    )
    assert isinstance(trying, Trying), trying
    v.n8n.edit(workflow_id)
    unapproved = v.n8n.workflows[workflow_id]["versionId"]
    assert unapproved != trying.draft

    answer = await record_the_run(v, workflow_id, trying.run_id, unapproved)

    assert answer == NOT_DEPLOYED_VERSION
    run = await v.own.lab.h.orchestrator.get_run(RunId(trying.run_id))
    assert run is not None and isinstance(run.record.state, Failed)
    assert await as_linked(v.own.lab.h.db, v.builder.facts, workflow_id, unapproved) is None


# Deploy to live, end to end with the builder's half faked


async def test_with_approval_off_one_press_takes_the_fix_live_in_the_presser_s_name(
    fix_lab: FixLab,
):
    await fix_lab.set_up_and_stop()
    assert fix_lab.lab.control is not None
    await support.approval_off(fix_lab.lab.control)
    ready = await fix_lab.handed_in()
    assert (ready["state"], ready["approval_off"], ready["can_deploy"]) == ("ready", True, True)

    pressed = await fix_lab.deploy(ready["fix_id"], user="carol")
    assert pressed.status_code == 202, pressed.text
    assert pressed.json()["approval_id"] is None
    await fix_lab.work()
    assert fix_lab.tries.done == ["check"], "it goes at once, and waits for its check"
    fix_lab.trials.answer = Passed()
    await fix_lab.work()

    assert (await fix_lab.view(ready["fix_id"]))["state"] == "on"
    assert await fix_lab.lab.approvals.latest(ready["fix_id"]) is None, "no Approver was asked"
    fix_card = FIX_NAME.format(name="Release check")
    asked = [line_text(n.card.model_dump()["title"]) for n in fix_lab.lab.channel.posted]
    assert not any(fix_card in title for title in asked), "no card"
    [(by, authors)] = fix_lab.tries.put_by
    assert by == "carol" and {"alice", "carol"} <= authors
    deploy = await fix_lab.deploys.of_subject(ready["fix_id"])
    assert deploy is not None
    assert (deploy.state, deploy.approval, deploy.approval_off_by) == ("on", "off", "bob")
    assert await fix_lab.deploys.steps(deploy.deploy_id) == [
        ("pressed", "carol"),
        ("approval_off", "carol"),
        ("moved", None),
        ("tested", None),
        ("on", "carol"),
    ]


async def test_with_approval_on_one_approver_who_isn_t_a_party_takes_it_live(fix_lab: FixLab):
    """The person who asked, everyone who changed the stopped version and the person who pressed
    are parties. One yes from anyone else is enough."""
    await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed(user="dave")
    assert view["state"] == "waiting" and view["approval_off"] is False
    state = await fix_lab.lab.approvals.latest(view["fix_id"])
    assert state is not None and state.request.parties == {"alice", "carol", "dave"}

    for party in ("alice", "dave"):
        page = await fix_lab.page(view["approval_id"], user=party)
        assert page["you_can_decide"] is False, party
        refused = await fix_lab.decide(view["approval_id"], party)
        assert refused.status_code == 403, party
    assert (await fix_lab.decide(view["approval_id"], "bob")).status_code == 201
    fix_lab.trials.answer = Passed()
    await fix_lab.work()

    assert (await fix_lab.view(view["fix_id"]))["state"] == "on"
    deploy = await fix_lab.deploys.of_subject(view["fix_id"])
    assert deploy is not None
    assert (deploy.approval, deploy.approved_by, deploy.pressed_by) == ("asked", "bob", "dave")
    assert ("approved", "bob") in await fix_lab.deploys.steps(deploy.deploy_id)
    assert fix_lab.tries.put_by[0][0] == "dave", "it goes live as the presser's"


async def test_a_test_run_that_fails_leaves_the_version_in_use_and_says_why(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await approved(fix_lab)
    fix_lab.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await fix_lab.work()

    after = await fix_lab.view(view["fix_id"])
    assert (after["state"], after["said"], after["can_deploy"]) == (
        "test_failed",
        TEST_FAILED,
        False,
    )
    assert fix_lab.tries.put_by == [], "never put in use"
    deploy = await fix_lab.deploys.of_subject(view["fix_id"])
    assert deploy is not None and (deploy.state, deploy.words) == (
        "test_failed",
        DEPLOY_TEST_FAILED,
    )


async def test_a_fix_s_deploy_whose_test_run_failed_puts_the_version_in_use_back(
    fix_lab: FixLab,
):
    """Test 19 (ADR 0061, amended 6 Dec 2026, m6), a fix's: once its deploy's test run failed,
    the version in use goes back over n8n's draft, once."""
    await fix_lab.set_up_and_stop()
    view = await approved(fix_lab)
    fix_lab.trials.answer = Stop(DEPLOY_TEST_FAILED)

    await fix_lab.work()
    await fix_lab.work()

    deploy = await fix_lab.deploys.of_subject(view["fix_id"])
    assert deploy is not None and deploy.state == "test_failed"
    assert fix_lab.tries.put_back == [(deploy.use_case_id, TRIED_DRAFT, deploy.deploy_id)]


async def test_a_fixed_version_that_changed_after_the_press_is_never_tried(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed()
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.fixes SET document = jsonb_set(document, '{name}', '\"Other\"')"
            " WHERE fix_id = %s",
            (view["fix_id"],),
        )
    assert (await fix_lab.decide(view["approval_id"], "bob")).status_code == 201
    await fix_lab.work()

    after = await fix_lab.view(view["fix_id"])
    assert (after["state"], after["said"]) == ("test_failed", NOT_AS_PRESSED)
    assert fix_lab.tries.done == [], "nothing was written beside the version in use"


FIXES = cast(
    LiteralString,
    importlib.import_module(
        "platform_api.migrations.builder.versions.0039_change_and_fix_deploys"
    ).FIXES,
)


async def approved_before_deploy_to_live(fix_lab: FixLab) -> dict[str, Any]:
    """A fix whose proposal sent its own request, which Bob approved, as Fix it for me did before
    DG6, and that waited for Turn back on as builder 0039 found it."""
    view = await fix_lab.handed_in()
    async with fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT digest FROM builder.fixes WHERE fix_id = %s", (view["fix_id"],)
            )
        ).fetchone()
    assert row is not None
    request = await fix_lab.lab.approvals.send(
        DeployAsk(
            drafted_id=view["fix_id"],
            revision=2,
            digest=Digest(row["digest"]),
            name=FIX_NAME.format(name="Release check"),
            in_short=IN_SHORT,
            parties=frozenset({UserId("alice"), UserId("carol")}),
            sent_by=UserId("alice"),
        ),
        "dep_before",
    )
    assert (await fix_lab.decide(request.id, "bob")).status_code == 201
    await fix_lab.lab.approvals.work_once()
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.fixes SET approval_id = %s, approved_at = %s WHERE fix_id = %s",
            (request.id, uow.now, view["fix_id"]),
        )
    return {**view, "approval_id": request.id}


async def test_a_fix_approved_before_deploy_to_live_goes_live_on_a_press_with_no_new_approval(
    fix_lab: FixLab, postgres: PostgresUrls
):
    await fix_lab.set_up_and_stop()
    before = await approved_before_deploy_to_live(fix_lab)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(FIXES)
    posted = len(fix_lab.lab.channel.posted)

    held = await fix_lab.view(before["fix_id"])
    assert (held["state"], held["said"], held["approval_id"]) == (
        "approved",
        APPROVED,
        before["approval_id"],
    )
    assert (held["can_deploy"], held["why_not_deploy"]) == (True, None)
    await fix_lab.work()
    assert fix_lab.tries.done == [], "it waits for a press, as it waited for Turn back on"

    pressed = await fix_lab.deploy(before["fix_id"], user="carol")
    assert pressed.status_code == 202, pressed.text
    await fix_lab.work()
    fix_lab.trials.answer = Passed()
    await fix_lab.work()

    assert (await fix_lab.view(before["fix_id"]))["state"] == "on"
    latest = await fix_lab.lab.approvals.latest(before["fix_id"])
    assert latest is not None and latest.request.id == before["approval_id"], "no new request"
    assert len(fix_lab.lab.channel.posted) == posted, "no new card"
    assert fix_lab.tries.put_by[0][0] == "carol", "the press makes it the presser's"
    deploy = await fix_lab.deploys.of_subject(before["fix_id"])
    assert deploy is not None
    assert (deploy.approval_id, deploy.approved_by) == (before["approval_id"], "bob")
    assert await fix_lab.deploys.steps(deploy.deploy_id) == [
        ("pressed", "alice"),
        ("waiting", None),
        ("approved", "bob"),
        ("pressed", "carol"),
        ("moved", None),
        ("tested", None),
        ("on", "carol"),
    ]


@pytest.mark.parametrize("decided", support.RESENT)
async def test_a_fix_s_deploy_cut_off_after_its_send_goes_live_on_its_one_request(
    fix_lab: FixLab, decided: str
):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed(user="dave")
    approval_id = view["approval_id"]
    await support.stopped_before_it_was_kept(fix_lab.db, approval_id)
    if decided == "after the resend":
        await fix_lab.work()

    assert (await fix_lab.decide(approval_id, "bob")).status_code == 201
    fix_lab.trials.answer = Passed()
    await fix_lab.work()

    assert await support.deploy_requests(fix_lab.db, view["fix_id"]) == [(approval_id, None)]
    deploy = await fix_lab.deploys.of_subject(view["fix_id"])
    assert deploy is not None
    assert (deploy.state, deploy.approval_id, deploy.approved_by) == ("on", approval_id, "bob")


async def test_presses_at_the_same_moment_are_each_answered_and_make_one_request(
    fix_lab: FixLab,
):
    """I20: seven presses at the same moment used up the platform's database connections, and
    some failed after 30 seconds."""
    await fix_lab.set_up_and_stop()
    view = await fix_lab.handed_in()

    codes = await support.pressed_at_once(lambda: fix_lab.deploy(view["fix_id"]))

    assert set(codes) <= {202, 409}, (
        "a press that read the fix before the first was kept answers its deploy"
    )
    assert len(await support.deploy_requests(fix_lab.db, view["fix_id"])) == 1
    assert await support.deploys_of(fix_lab.db, view["fix_id"]) == 1
