"""P1. Only a deployed version runs live ("Hold one meaning of deployed version",
DEPLOY-GATE-PLAN): a version of a workflow is deployed when it matches a deploy record of that
workflow that counts, one that Deploy to live took to on, that the backfill of builder 0037 wrote,
or, from DG7, that a carry path wrote. Spike DG-S2 found n8n fills defaults into what it runs, so
the record keeps n8n's version id and the settings it was deployed with, and DG7's first call
matches on those. Until DG7 the first call still reads the stored version (builder/n8n_facts.py
version), so these tests hold both: a version with no record stops at its first call, Record the
run, before any block reads or writes, and a recorded one goes on. The drift check turns off a
workflow whose live version differs from the recorded one."""

import importlib
from dataclasses import replace
from typing import Any, LiteralString, cast

import httpx
import psycopg
import pytest

from platform_api.builder.layout import RECORD
from platform_api.orchestration.jira import PRACTICE_SITE
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import (
    NOT_ON,
    VERSION_FAILED,
    ExecutionFacts,
    NodeCatalog,
    Refused,
)
from platform_api.shared import N8nExecutionId, RunId
from tests.conftest import PostgresUrls
from tests.invariants.conftest import until
from tests.test_n8n_builder import WRITES
from tests.test_n8n_calls import FakeN8n as Executions
from tests.test_n8n_calls import FakeSources
from tests.test_n8n_lifecycle import made, version_row
from tests.test_n8n_versions import (
    DAVE_IN_N8N,
    Versions,
    lab,
    no_error_workflow,
    v,
    without_yes,
)
from tests.test_orchestrator import mint

pytestmark = pytest.mark.anyio

BACKFILL = cast(
    LiteralString,
    importlib.import_module("platform_api.migrations.builder.versions.0037_deploys").BACKFILL,
)

__all__ = ["lab", "v"]

EXECUTION = N8nExecutionId("21")
NODE_KEY = "test-node-key"


def published_without_the_yes(v: Versions, workflow_id: str) -> None:
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, without_yes)


def settings_saved(v: Versions, workflow_id: str) -> None:
    v.n8n.save_settings(workflow_id, no_error_workflow)


EDITS_IN_N8N = [
    pytest.param(published_without_the_yes, id="published in n8n without the yes"),
    pytest.param(settings_saved, id="settings saved in n8n, nothing published"),
]


async def first_call(
    v: Versions, workflow_id: str, mode: str, ran: str, nonce: str | None = None
) -> tuple[httpx.Response, FakeSources]:
    """n8n runs version `ran`, and Record the run, the block after its trigger, makes the run's
    first call to our API's node route."""
    h, app = v.own.lab.h, v.own.lab.app
    sources = FakeSources()
    executions = Executions({EXECUTION: ExecutionFacts(workflow_id, mode, None, nonce, ran)})
    facts = v.builder.facts
    app.state.node_calls = NodeCalls(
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
    app.state.settings = replace(app.state.settings, node_key=NODE_KEY)
    body = {"execution_id": EXECUTION, "workflow_id": workflow_id, "node_name": RECORD}
    answer = await v.own.lab.client.post(
        "/internal/v1/n8n/calls/record",
        headers={"X-Wab-Node-Key": NODE_KEY},
        json={**body, "mode": mode},
    )
    return answer, sources


def refused(answer: httpx.Response, refusal: Refused) -> bool:
    return (answer.status_code, answer.json()) == (refusal.status, {"detail": refusal.detail})


async def nothing_written(v: Versions) -> bool:
    return await v.own.lab.h.jira.tickets() == []


def recorded(postgres: PostgresUrls, workflow_id: str, version_id: str) -> bool:
    """A deploy record that counts names this n8n version, after the backfill's own rule ran
    again, as the owner, on what the platform holds now."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(BACKFILL)
        row = conn.execute(
            "SELECT 1 FROM builder.deploys WHERE n8n_workflow_id = %s AND n8n_version_id = %s"
            " AND state = 'on'",
            (workflow_id, version_id),
        ).fetchone()
    return row is not None


async def test_a_schedule_run_of_a_version_with_no_record_stops_at_its_first_call(
    v: Versions, postgres: PostgresUrls
):
    _, workflow_id = await made(v.own, on=True)
    published_without_the_yes(v, workflow_id)
    live = v.n8n.workflows[workflow_id]["activeVersionId"]
    assert await v.builder.facts.version(workflow_id, live) is None, "the platform never stored it"
    assert not recorded(postgres, workflow_id, live), "and no deploy record names it"

    answer, sources = await first_call(v, workflow_id, "trigger", live)

    assert refused(answer, VERSION_FAILED), answer.text
    assert await v.own.lab.runs() == [], "no run was made"
    assert sources.reads == [], "nothing was read"
    assert await nothing_written(v)


async def test_run_now_of_a_version_with_no_record_fails_at_its_first_call(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    started = await v.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs")
    assert started.status_code == 201, started.text
    run_id = RunId(started.json()["run_id"])
    published_without_the_yes(v, workflow_id)
    live = v.n8n.workflows[workflow_id]["activeVersionId"]
    async with v.own.lab.h.db.transaction("orchestration") as uow:
        start = await CallBook().issue_start(uow, run_id, "run_now", workflow_id)

    answer, sources = await first_call(v, workflow_id, "webhook", live, start.nonce)

    assert refused(answer, VERSION_FAILED), answer.text
    [run] = await v.own.lab.runs()
    assert (run["run_id"], run["state"]) == (run_id, "failed")
    assert sources.reads == []
    assert await nothing_written(v)


async def test_a_schedule_run_of_the_deployed_version_goes_on(v: Versions, postgres: PostgresUrls):
    """The other side of the rule, so the refusals above are about the version and nothing
    else."""
    use_case_id, workflow_id = await made(v.own, on=True)
    stored = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == stored
    assert recorded(postgres, workflow_id, stored), "a deploy record names it"

    answer, _ = await first_call(v, workflow_id, "trigger", stored)

    assert (answer.status_code, answer.json()) == (200, {"goes_on": True})
    assert len(await v.own.lab.runs()) == 1


@pytest.mark.parametrize("edit", EDITS_IN_N8N)
async def test_the_drift_check_turns_off_a_workflow_whose_live_version_differs(
    v: Versions, edit: Any
):
    use_case_id, workflow_id = await made(v.own, on=True)
    stored = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    edit(v, workflow_id)

    assert await v.sweep() == 1, "one sweep finds it"

    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None, "off in n8n"
    view = await v.view(use_case_id)
    assert (view["state"], view["next_run_at"]) == ("changed_outside", None)
    answer, sources = await first_call(v, workflow_id, "trigger", stored)
    assert refused(answer, NOT_ON), answer.text
    assert await v.own.lab.runs() == []
    assert sources.reads == []
    assert await nothing_written(v)


@until("DG7", "the first call compares the run digest with the deployed version's")
async def test_a_run_whose_digest_differs_stops_at_its_first_call_before_any_sweep(v: Versions):
    """n8n runs the live version with the workflow's settings now, so a save in n8n changes what
    runs without a new live version id. Today only the drift check catches it, within a minute."""
    use_case_id, workflow_id = await made(v.own, on=True)
    stored = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    settings_saved(v, workflow_id)
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == stored

    answer, sources = await first_call(v, workflow_id, "trigger", stored)

    assert refused(answer, VERSION_FAILED), answer.text
    assert sources.reads == []
