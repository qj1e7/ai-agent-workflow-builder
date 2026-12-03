"""Turn back on, the builder's half (ADR 0055, section 7): after an Approver's yes, the fixed
version is put in n8n as the workflow's draft, beside the version in use, and tried with the one
real test run, which stops at the yes and writes nothing (ADR 0044). Only once it passed does the
fixed version go live, as a new version whose authors are the fix's parties."""

from copy import deepcopy
from typing import Any

import pytest

from platform_api.builder.fixes import STALE, Trying, WentLive
from platform_api.builder.layout import RECORD, record_runs
from platform_api.builder.service import NOT_TAKEN
from platform_api.orchestration import TYPE_OF
from platform_api.orchestration.jira import PRACTICE_SITE
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import (
    VERSION_FAILED,
    ExecutionFacts,
    NodeCall,
    NodeCatalog,
    RecordCall,
    Recorded,
    StartKind,
)
from platform_api.orchestration.runs import Failed, Working
from platform_api.shared import N8nExecutionId, RunId, UserId
from tests import support
from tests.test_n8n_builder import WRITES
from tests.test_n8n_calls import FakeN8n as Executions
from tests.test_n8n_calls import FakeSources
from tests.test_n8n_lifecycle import MONDAY_NINE, made, version_row
from tests.test_n8n_versions import Versions, lab, v
from tests.test_orchestrator import mint

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]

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
        use_case_id, with_a_new_note(first["document"]), CAROL_ON, stopped_version=1
    )
    assert isinstance(trying, Trying), trying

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

    refused = await v.builder.put_tried_live(
        use_case_id, trying, fixed, CAROL, frozenset({ALICE, CAROL}), stopped_version=1
    )
    assert refused == WentLive(paused=False, version=2)
    view = await v.view(use_case_id)
    assert (view["state"], view["version"]) == ("on", 2)
    second = await version_row(v.own, use_case_id, 2)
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
    assert put == WentLive(paused=True, version=2)
    view = await v.view(use_case_id)
    assert (view["state"], view["version"]) == ("paused", 2)
    second = await version_row(v.own, use_case_id, 2)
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
    executions = Executions(
        {TEST_EXECUTION: ExecutionFacts(workflow_id, mode, None, start.nonce, ran)}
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


async def test_the_test_run_of_an_approved_fix_passes_the_version_check(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    first = await version_row(v.own, use_case_id, 1)
    fixed = record_runs(fields_set_first(first["document"]), use_case_id)
    assert RECORD in {node["name"] for node in fixed["nodes"]}
    trying = await v.builder.try_beside(use_case_id, fixed, CAROL_ON, stopped_version=1)
    assert isinstance(trying, Trying), trying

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

    assert answer == VERSION_FAILED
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

    assert answer == VERSION_FAILED
    run = await v.own.lab.h.orchestrator.get_run(RunId(trying.run_id))
    assert run is not None and isinstance(run.record.state, Failed)
    assert await v.builder.facts.version(workflow_id, unapproved) is None
