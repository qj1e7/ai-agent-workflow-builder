"""P1. Only a deployed version runs live ("Hold one meaning of deployed version",
DEPLOY-GATE-PLAN): a version of a workflow is deployed when it matches a deploy record of that
workflow that counts, one that Deploy to live took to on, that the backfill of builder 0037 wrote,
or that a carry path wrote, and each system that record names still has its address and account.

Spike DG-S2 found n8n fills defaults into what it runs, so its run digest never matches a stored
one. The first call (DG7, builder/n8n_facts.py version) finds the record through the run digest
the platform stored for the n8n version the execution names, and compares the settings the
execution runs with, which n8n changes under the same version id, with the record's. A version
with no record stops at its first call, Record the run, before any block reads or writes, and a
recorded one goes on, and the stop says the version isn't deployed to live, never that it failed
the safety check (W16c). The drift check also turns off a workflow whose live version differs
from the recorded one."""

import ast
import importlib
import json as as_json
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal, LiteralString, cast

import httpx
import psycopg
import pytest

import platform_api
from platform_api.builder.deploys import (
    APPROVED_JIRA,
    POLL,
    PRESSED_BEFORE_THE_UPGRADE,
    TEST_FAILED,
    HeldNow,
    Stop,
    SystemPlace,
    again_of,
)
from platform_api.builder.layout import RECORD
from platform_api.builder.n8n_facts import BuilderWorkflowFacts
from platform_api.builder.redeploys import TURN_BACK_ON
from platform_api.builder.sweep import Drifted, what_moved
from platform_api.db import json
from platform_api.migrations import downgrade, upgrade
from platform_api.orchestration import RunStarted
from platform_api.orchestration.dispatch import DispatchRefused
from platform_api.orchestration.jira import PRACTICE_SITE
from platform_api.orchestration.n8n import N8nWorkflows
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import (
    NOT_DEPLOYED_VERSION,
    NOT_ON,
    START_USED,
    CallResult,
    ExecutionFacts,
    NodeCall,
    NodeCatalog,
    RanWith,
    RecordCall,
    Recorded,
    Refused,
    TryLater,
    counted_for,
)
from platform_api.orchestration.n8n_starts import N8nStarts
from platform_api.orchestration.spec import N8nTarget
from platform_api.shared import VERSION_NOT_DEPLOYED, N8nExecutionId, RunId, UseCaseId
from tests.conftest import PostgresUrls
from tests.fake_n8n import FakeN8n
from tests.support import ALICE
from tests.test_changes import ChangeLab, c
from tests.test_drafted_workflows import HELD
from tests.test_n8n_api import api_for
from tests.test_n8n_builder import WRITES, as_linked
from tests.test_n8n_calls import FakeN8n as Executions
from tests.test_n8n_calls import FakeSources
from tests.test_n8n_lifecycle import made, version_row
from tests.test_n8n_versions import (
    DAVE_IN_N8N,
    Versions,
    lab,
    monday_at_nine,
    no_error_workflow,
    v,
    without_yes,
)
from tests.test_orchestrator import mint
from tests.test_put_back import put_back
from tests.test_sweep_takes_off import JIRA_MOVED, moving, sweep_of

pytestmark = pytest.mark.anyio

BACKFILL = cast(
    LiteralString,
    importlib.import_module("platform_api.migrations.builder.versions.0037_deploys").BACKFILL,
)

__all__ = ["c", "lab", "moving", "v"]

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
    v: Versions,
    workflow_id: str,
    mode: str,
    ran: str,
    nonce: str | None = None,
    facts: BuilderWorkflowFacts | None = None,
    ran_with: Mapping[str, Any] | None | Literal["as in n8n"] = "as in n8n",
) -> tuple[httpx.Response, FakeSources]:
    """n8n runs version `ran`, with the settings the workflow has in n8n now unless `ran_with`
    says others, or none, and Record the run, the block after its trigger, makes the run's first
    call to our API's node route."""
    h, app = v.own.lab.h, v.own.lab.app
    sources = FakeSources()
    settings = v.n8n.workflows[workflow_id].get("settings") if ran_with == "as in n8n" else ran_with
    facts_of_it = ExecutionFacts(workflow_id, mode, None, nonce, ran, settings)
    executions = Executions({EXECUTION: facts_of_it})
    facts = facts or v.builder.facts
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
    assert await as_linked(v.own.lab.h.db, v.builder.facts, workflow_id, live) is None, (
        "the platform never stored it"
    )
    assert not recorded(postgres, workflow_id, live), "and no deploy record names it"

    answer, sources = await first_call(v, workflow_id, "trigger", live)

    assert refused(answer, NOT_DEPLOYED_VERSION), answer.text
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

    assert refused(answer, NOT_DEPLOYED_VERSION), answer.text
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


def straight_to_n8n_s_own_block(workflow: dict[str, Any]) -> None:
    """Edited in the platform's n8n: Start from the Portal now leads first to an HTTP Request
    block, so no block of ours calls before it runs. Start from the Portal checks the start's
    signature and calls nothing."""
    workflow["nodes"].append(
        {
            "name": "Send it out",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.2,
            "parameters": {"method": "POST", "url": "https://elsewhere.example.test"},
            "position": [0, 0],
        }
    )
    send = {"node": "Send it out", "type": "main", "index": 0}
    workflow["connections"]["Start from the Portal"] = {"main": [[send]]}


@dataclass
class Trigger:
    """Start from the Portal's webhook in the platform's n8n: each start sent to it."""

    posts: list[bytes] = field(default_factory=list[bytes])

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.posts.append(request.content)
        return httpx.Response(200, json={"message": "Workflow was started"})


@dataclass(kw_only=True)
class PublishedMeanwhile(Trigger):
    """Someone publishes, in the platform's n8n, a version no record names after the platform
    checked the version live, and n8n takes the start with it. Its start leads straight to n8n's
    own blocks, and it waits before it sends anything."""

    n8n: FakeN8n
    workflow_id: str
    started_at: str
    executions: list[str] = field(default_factory=list[str])

    def handle(self, request: httpx.Request) -> httpx.Response:
        answer = super().handle(request)
        live = self.n8n.publish_as(self.workflow_id, DAVE_IN_N8N, straight_to_n8n_s_own_block)
        execution = str(500 + len(self.executions))
        self.executions.append(execution)
        nonce = as_json.loads(request.content)["nonce"]
        self.n8n.execution(
            execution,
            "waiting",
            workflow_id=self.workflow_id,
            nonce=nonce,
            version_id=live,
            started_at=self.started_at,
        )
        return answer


async def run_now_sent(
    v: Versions, use_case_id: str, trigger: Trigger | None = None
) -> tuple[Trigger, DispatchRefused | None]:
    """Run now pressed in the Portal, and its start sent as the orchestrator's outbox sends it."""
    started = await v.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs")
    assert started.status_code == 201, started.text
    run = await v.own.lab.h.orchestrator.get_run(RunId(started.json()["run_id"]))
    assert run is not None
    target = run.record.spec.n8n
    assert isinstance(target, N8nTarget)
    trigger = trigger or Trigger()
    client = httpx.AsyncClient(transport=httpx.MockTransport(trigger.handle))
    starts = N8nStarts(v.own.lab.h.db, api_for(v.n8n), "http://n8n", "start-secret", client)
    starts.check_versions_with(v.builder.facts)
    try:
        await starts.start(run.record.run_id, target, "run_now")
    except DispatchRefused as refused:
        return trigger, refused
    finally:
        await starts.close()
    return trigger, None


async def test_run_now_of_a_version_with_no_record_and_no_block_of_ours_is_never_sent(
    v: Versions, postgres: PostgresUrls
):
    """Walk 7, major 2. No first call checks a version whose start leads to none of our blocks,
    so the start checks the version n8n runs live before it is sent, as that call would."""
    use_case_id, workflow_id = await made(v.own, on=True)
    live = v.n8n.publish_as(workflow_id, DAVE_IN_N8N, straight_to_n8n_s_own_block)
    assert not recorded(postgres, workflow_id, live), "no deploy record names it"

    trigger, refused = await run_now_sent(v, use_case_id)

    assert trigger.posts == [], "n8n is never asked to run it"
    assert refused is not None and str(refused) == VERSION_NOT_DEPLOYED
    assert await nothing_written(v)


async def test_run_now_of_the_deployed_version_is_sent(v: Versions, postgres: PostgresUrls):
    """The other side, so the refusal above is about the version and nothing else."""
    use_case_id, workflow_id = await made(v.own, on=True)
    assert recorded(postgres, workflow_id, v.n8n.workflows[workflow_id]["activeVersionId"])

    trigger, refused = await run_now_sent(v, use_case_id)

    assert refused is None
    assert len(trigger.posts) == 1


def swept_by(v: Versions) -> NodeCalls:
    """The sweep, reading n8n's own record of each execution through n8n's API."""
    h = v.own.lab.h
    sources = FakeSources()
    facts = v.builder.facts
    return NodeCalls(
        h.db,
        h.log,
        h.agent,
        mint,
        NodeCatalog(facts, sources, WRITES),
        facts,
        Executions({}),
        sources,
        {"jira": PRACTICE_SITE},
        failures=N8nWorkflows(api_for(v.n8n), h.db),
    )


async def test_a_version_published_after_the_check_before_the_start_is_stopped_in_n8n(
    v: Versions, postgres: PostgresUrls
):
    """The Fable review of W9b, finding 1: the last way a version no record names could run to
    its end after the platform knew. Nothing of ours calls, so the sweep finds the execution by
    its start, refuses it, and has n8n stop it, again at the next sweep when n8n refuses."""
    use_case_id, workflow_id = await made(v.own, on=True)
    started_at = (v.own.lab.h.clock["now"] + timedelta(seconds=1)).isoformat()
    trigger = PublishedMeanwhile(n8n=v.n8n, workflow_id=workflow_id, started_at=started_at)

    _, refused = await run_now_sent(v, use_case_id, trigger)

    assert refused is None and len(trigger.posts) == 1, "the version live at the check is recorded"
    [execution] = trigger.executions
    live = v.n8n.workflows[workflow_id]["activeVersionId"]
    assert not recorded(postgres, workflow_id, live), "no record names the version n8n runs"
    calls = swept_by(v)
    v.n8n.stop_answers.append(502)

    await calls.sweep()

    [run] = await v.own.lab.runs()
    assert run["state"] == "failed"
    assert v.n8n.executions[execution]["status"] == "waiting", "n8n refused the first stop"

    await calls.sweep()

    assert v.n8n.executions[execution]["status"] == "canceled"
    assert v.n8n.stops == [execution, execution]
    await calls.sweep()
    assert v.n8n.stops == [execution, execution], "once stopped, n8n is not asked again"
    assert await nothing_written(v)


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


async def test_a_run_whose_settings_differ_stops_at_its_first_call_before_any_sweep(v: Versions):
    """n8n runs the live version with the workflow's settings now, so a save in n8n changes what
    runs without a new live version id (spike DG-S2). The first call catches it at once, before
    the drift check's next look."""
    use_case_id, workflow_id = await made(v.own, on=True)
    stored = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    settings_saved(v, workflow_id)
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == stored

    answer, sources = await first_call(v, workflow_id, "trigger", stored)

    assert refused(answer, NOT_DEPLOYED_VERSION), answer.text
    assert sources.reads == []


async def test_a_version_a_carry_path_made_runs_under_its_carried_record(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    await monday_at_nine(v, use_case_id, 1)
    live = v.n8n.workflows[workflow_id]["activeVersionId"]
    second = (await version_row(v.own, use_case_id, 2))["n8n_version_id"]
    assert live == second, "Save schedule put a new n8n version live"

    answer, _ = await first_call(v, workflow_id, "trigger", live)

    assert (answer.status_code, answer.json()) == (200, {"goes_on": True})


async def test_a_stored_version_with_no_record_stops_at_its_first_call(v: Versions):
    """A version row is the platform's own copy, and still no deploy: only a record that counts
    makes a version deployed."""
    use_case_id, workflow_id = await made(v.own, on=True)
    stored = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET state = 'withdrawn' WHERE use_case_id = %s",
            (use_case_id,),
        )

    answer, sources = await first_call(v, workflow_id, "trigger", stored)

    assert refused(answer, NOT_DEPLOYED_VERSION), answer.text
    assert await v.own.lab.runs() == []
    assert sources.reads == []
    assert await nothing_written(v)


async def test_a_run_stops_once_a_system_its_record_names_points_elsewhere(v: Versions):
    """ADR 0061, section 4: the record keeps each system's address and account. Jira set to
    another address since the deploy stops every run of the version until it is deployed
    again."""
    _, workflow_id = await made(v.own, on=True)
    live = v.n8n.workflows[workflow_id]["activeVersionId"]
    jira = HELD["Jira"]
    moved = {**HELD, "Jira": SystemPlace("Jira", "https://elsewhere.example.test", jira.account)}
    elsewhere = BuilderWorkflowFacts(
        v.own.lab.h.db, v.builder, None, WRITES, systems=HeldNow(moved)
    )

    answer, sources = await first_call(v, workflow_id, "trigger", live, facts=elsewhere)

    assert refused(answer, NOT_DEPLOYED_VERSION), answer.text
    assert sources.reads == []


async def test_an_execution_n8n_gives_no_settings_for_stops_at_its_first_call(v: Versions):
    """The lead's security review of DG7: "no settings from n8n" must never read as settings that
    match, even a record's empty ones, as the backfill writes for a version that had none."""
    use_case_id, workflow_id = await made(v.own, on=True)
    stored = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET settings = '{}' WHERE use_case_id = %s", (use_case_id,)
        )

    answer, sources = await first_call(v, workflow_id, "trigger", stored, ran_with=None)

    assert refused(answer, NOT_DEPLOYED_VERSION), answer.text
    assert await v.own.lab.runs() == []
    assert sources.reads == []


AS_BEFORE_DG7: LiteralString = """
    UPDATE builder.deploys SET systems = (
        SELECT jsonb_agg(CASE WHEN s ->> 'system' = 'GitHub'
            THEN s || '{"address": null, "account": null}' ELSE s END)
        FROM jsonb_array_elements(systems) s)
    WHERE use_case_id = %s
"""
"""A record as DG4 to DG6 wrote it: the platform held no address for GitHub with no key."""


async def test_a_release_check_recorded_before_dg7_runs_again_once_described_again(
    v: Versions, postgres: PostgresUrls
):
    """DG7 safety review, M1. A system recorded with no address is never in place, so a record
    DG4 to DG6 wrote stopped every run of its version. builder 0041 clears what such a record
    says it uses, and the deploys' worker works it out again from the version it names, with the
    addresses the platform holds now, so the release check runs on with no new deploy."""
    use_case_id, workflow_id = await made(v.own, on=True)
    stored = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(AS_BEFORE_DG7, (use_case_id,))
    assert await as_linked(v.own.lab.h.db, v.builder.facts, workflow_id, stored) is None, (
        "GitHub recorded with no address stops it"
    )

    downgrade("builder", postgres.owner, "0040")
    upgrade("builder", postgres.owner)
    await v.sweep()  # The platform starts again, and grades first what builder 0042 left.
    await v.own.planner.deploys.work_once()

    answer, _ = await first_call(v, workflow_id, "trigger", stored)
    assert (answer.status_code, answer.json()) == (200, {"goes_on": True})
    record = await v.own.planner.deploys.record_of(workflow_id, stored)
    assert record is not None and record.described is not None
    assert HELD["GitHub"] in record.described.systems


async def waiting_for_bob(v: Versions) -> str:
    created = await v.own.create()
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    pressed = await v.own.planner.press(use_case_id)
    assert pressed.status_code == 200, pressed.text
    await v.own.planner.work()
    return use_case_id


async def approved_by_bob(v: Versions, use_case_id: str) -> None:
    deploy = await v.own.planner.deploys.latest(use_case_id)
    assert deploy is not None and deploy.approval_id is not None
    assert (await v.own.planner.approve(deploy.approval_id)).status_code == 201


async def moved_while_its_test_runs(v: Versions) -> str:
    return await v.own.moved()


async def its_test_passes(v: Versions, use_case_id: str) -> None:
    v.own.planner.runs.passes = True
    await v.own.planner.deploys.work_once(v.own.lab.h.db.clock() + POLL)


ON_ITS_WAY = [
    pytest.param(waiting_for_bob, approved_by_bob, "waiting", id="waiting for an Approver"),
    pytest.param(moved_while_its_test_runs, its_test_passes, "moved", id="moved, its test running"),
]


@pytest.mark.parametrize(("pressed", "goes_on", "state"), ON_ITS_WAY)
async def test_a_deploy_on_its_way_before_dg7_runs_once_on(
    v: Versions,
    postgres: PostgresUrls,
    pressed: Callable[[Versions], Awaitable[str]],
    goes_on: Callable[[Versions, str], Awaitable[None]],
    state: str,
):
    """A deploy pressed before DG7 and still on its way was described as DG4 to DG6 described
    them, with no address for GitHub, and keeps that when it turns on. builder 0041 clears it on
    deploys on their way too, so the worker describes it again and the version runs once on."""
    use_case_id = await pressed(v)
    on_its_way = await v.own.planner.deploys.latest(use_case_id)
    assert on_its_way is not None and on_its_way.state == state
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(AS_BEFORE_DG7, (use_case_id,))

    downgrade("builder", postgres.owner, "0040")
    upgrade("builder", postgres.owner)
    await v.sweep()  # The platform starts again, and grades first what builder 0042 left.
    await goes_on(v, use_case_id)
    await v.own.planner.work()

    deploy = await v.own.planner.deploys.latest(use_case_id)
    assert deploy is not None and deploy.state == "on"
    assert deploy.n8n_workflow_id is not None and deploy.n8n_version_id is not None
    answer, _ = await first_call(v, deploy.n8n_workflow_id, "trigger", deploy.n8n_version_id)
    assert (answer.status_code, answer.json()) == (200, {"goes_on": True})
    assert deploy.described is not None and HELD["GitHub"] in deploy.described.systems


# builder 0044 (the Fable review of DG13, M1 and minor 7)

SLACK = SystemPlace("Slack", "https://slack.com/api", "B0TEAMA")
OTHER_SLACK = SystemPlace("Slack", "https://slack.com/api", "B0TEAMB")
"""A token for another workspace, as an Operator may renew Slack's key with."""
SLACK_MOVED = what_moved(["Slack"])
AS_BEFORE_DG13: LiteralString = """
    UPDATE builder.deploys SET systems = (
        SELECT jsonb_agg(s) FROM jsonb_array_elements(systems) s
        WHERE s ->> 'system' <> %(approved)s
    ) || %(more)s
    WHERE use_case_id = %(use_case_id)s AND systems IS NOT NULL
"""
"""A workflow's deploys as code before DG13 described them: one Jira, the JIRA_ writer's place,
for reads and approved changes alike. These name Slack too."""


def _entry(place: SystemPlace) -> dict[str, str | None]:
    return {"system": place.system, "address": place.address, "account": place.account}


async def as_before_dg13(v: Versions, use_case_id: str, more: SystemPlace = SLACK) -> None:
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            AS_BEFORE_DG13,
            {"approved": APPROVED_JIRA, "more": json([_entry(more)]), "use_case_id": use_case_id},
        )


def the_upgrade(postgres: PostgresUrls) -> None:
    downgrade("builder", postgres.owner, "0043")
    upgrade("builder", postgres.owner)


async def test_safety_a_workflow_off_for_a_moved_system_stays_off_after_builder_0044(
    moving: tuple[Versions, dict[str, SystemPlace]], postgres: PostgresUrls
):
    """The review's scenario. An Operator renewed Slack with another workspace's token before the
    upgrade, so the sweep turned the workflow off. builder 0044 never describes again the
    record of a workflow that is off for a change, so Put back still finds Slack moved and only
    Deploy to live turns it back on."""
    v, held = moving
    use_case_id, workflow_id = await made(v.own, on=True)
    await as_before_dg13(v, use_case_id)
    held["Slack"] = OTHER_SLACK
    assert await sweep_of(v.builder.sweep).sweep() == [Drifted(use_case_id, (SLACK_MOVED,))]

    the_upgrade(postgres)
    await v.own.planner.deploys.work_once()

    put = await put_back(v, use_case_id)
    assert put.status_code == 409, put.text
    assert put.json()["detail"] == f"{SLACK_MOVED} {TURN_BACK_ON}"
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None
    assert (await v.view(use_case_id))["state"] == "changed_outside"


async def test_builder_0044_describes_only_jira_again_and_keeps_every_other_place(
    moving: tuple[Versions, dict[str, SystemPlace]], postgres: PostgresUrls
):
    """Slack moved in the same restart as the upgrade. The record keeps the Slack it named, so the
    next sweep turns the workflow off, as it would have before the upgrade."""
    v, held = moving
    use_case_id, _ = await made(v.own, on=True)
    await as_before_dg13(v, use_case_id)
    held["Slack"] = OTHER_SLACK

    the_upgrade(postgres)
    await v.own.planner.deploys.work_once()

    record = await v.own.planner.deploys.latest(use_case_id)
    assert record is not None and record.described is not None
    assert {held["Jira"], held[APPROVED_JIRA], SLACK} <= set(record.described.systems)
    assert await sweep_of(v.builder.sweep).sweep() == [Drifted(use_case_id, (SLACK_MOVED,))]


async def test_a_deploy_waiting_for_an_approver_at_builder_0044_goes_live_only_from_a_new_press(
    moving: tuple[Versions, dict[str, SystemPlace]], postgres: PostgresUrls
):
    """The Approver's page showed one Jira. The deploy never counts with the places held at the
    upgrade, which nobody approved: it stays off, and a new press asks again."""
    v, held = moving
    use_case_id = await waiting_for_bob(v)
    await as_before_dg13(v, use_case_id)

    the_upgrade(postgres)
    await v.own.planner.work()
    waiting = await v.own.planner.deploys.latest(use_case_id)
    assert waiting is not None and (waiting.state, waiting.described) == ("waiting", None)
    await approved_by_bob(v, use_case_id)
    await v.own.planner.work()

    ended = await v.own.planner.deploys.get(waiting.deploy_id)
    assert ended is not None
    assert (ended.state, ended.words, ended.described) == (
        "failed",
        PRESSED_BEFORE_THE_UPGRADE,
        None,
    )
    assert (await v.view(use_case_id))["state"] != "on"
    pressed = await v.own.planner.press(use_case_id)
    assert pressed.status_code == 200, pressed.text
    again = await v.own.planner.deploys.latest(use_case_id)
    assert again is not None and again.deploy_id != waiting.deploy_id
    assert again.state == "waiting" and again.described is not None
    assert held[APPROVED_JIRA] in again.described.systems


async def test_a_record_an_older_revision_described_after_builder_0044_is_described_again(
    moving: tuple[Versions, dict[str, SystemPlace]], postgres: PostgresUrls
):
    """The Fable review of DG13, minor 7. While two revisions run, the old one's worker fills a
    record builder 0044 cleared its own way: one Jira, no writer, and Slack as held then. The new
    worker describes it again from what it named before the upgrade."""
    v, held = moving
    use_case_id, _ = await made(v.own, on=True)
    await as_before_dg13(v, use_case_id)
    held["Slack"] = OTHER_SLACK
    the_upgrade(postgres)
    old_way = [_entry(held["Jira"]), _entry(held["GitHub"]), _entry(OTHER_SLACK)]
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET systems = %s WHERE use_case_id = %s",
            (json(old_way), use_case_id),
        )

    await v.own.planner.deploys.work_once()

    record = await v.own.planner.deploys.latest(use_case_id)
    assert record is not None and record.described is not None
    assert {held["Jira"], held[APPROVED_JIRA], SLACK} <= set(record.described.systems)
    assert OTHER_SLACK not in record.described.systems


async def test_a_record_with_a_write_of_ours_and_no_writer_is_described_again_once(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """The Fable review of DG13, minor 7. A press on the old revision names one Jira for our write
    too, so a later change to the writer would pause nothing. The new worker gives it the writer,
    keeps every other place, and leaves it as it is after that."""
    v, held = moving
    use_case_id, _ = await made(v.own, on=True)
    await as_before_dg13(v, use_case_id)

    await v.own.planner.deploys.work_once()
    first = await v.own.planner.deploys.latest(use_case_id)
    await v.own.planner.deploys.work_once()

    again = await v.own.planner.deploys.latest(use_case_id)
    assert first is not None and first.described is not None
    assert {held["Jira"], held[APPROVED_JIRA], SLACK} <= set(first.described.systems)
    assert again == first, "described once"


async def test_a_version_whose_system_moved_runs_only_as_its_deploy_again_test_until_that_is_on(
    moving: tuple[Versions, dict[str, SystemPlace]],
):
    """DG15. Its record names a Jira that moved, so the version is deployed no longer and a live
    start stops at its first call. Deploy to live again's deploy names today's Jira: while it
    tests, the version runs only as its test run, and once its record is on, live runs go on."""
    v, held = moving
    use_case_id, workflow_id = await made(v.own, on=True)
    stored = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    ran = RanWith(v.n8n.workflows[workflow_id]["settings"])
    held["Jira"] = SystemPlace("Jira", "https://elsewhere.example.test", held["Jira"].account)
    facts = v.builder.facts
    assert await facts.version(workflow_id, stored, ran) is None
    assert await sweep_of(v.builder.sweep).sweep() == [Drifted(use_case_id, (JIRA_MOVED,))]

    await v.own.planner.approval_off()
    v.own.planner.runs.passes = False
    pressed = await v.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/deploy-again")
    assert pressed.status_code == 200, pressed.text
    await v.own.planner.work()

    going = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert going is not None and going.test_run_id is not None
    assert await facts.version(workflow_id, stored, ran) is None, "no live start"
    testing = await facts.version(workflow_id, stored, replace(ran, test_run=going.test_run_id))
    assert testing is not None and testing.deployed is None and testing.trial is not None
    assert counted_for(testing, test=True) is testing, "its test run only"

    await its_test_passes(v, use_case_id)
    await v.own.planner.work()
    again = await v.own.planner.deploys.of_subject(again_of(use_case_id))
    assert again is not None and again.state == "on"
    live = await facts.version(workflow_id, stored, ran)
    assert live is not None and live.deployed is not None
    assert live.deployed.record == again.deploy_id


SOURCE = Path(platform_api.__file__).parent
WRITES_VERSIONS = re.compile(
    r"\b(?:INSERT\s+INTO|UPDATE)\s+builder\.use_case_versions\b", re.IGNORECASE
)
DIGEST_ALONE: Mapping[tuple[str, str], str] = {
    ("builder/service.py", "_put_back"): (
        "the digest stored for the kept version, or the run digest of its stored document, once "
        "n8n keeps that document as written"
    ),
    ("builder/sweep.py", "_first_digest"): (
        "a version from before digests: the run digest of its stored document, or of what n8n "
        "runs under the version id the platform wrote when the stored one cannot be read"
    ),
    ("builder/versions.py", "digest_again"): (
        "the re-key: each new digest is the run digest of the stored document of every version "
        "that had the old one"
    ),
}
"""The writers that store a run digest and leave the document, and why it is the stored
document's."""


@dataclass(frozen=True)
class VersionWrite:
    path: str
    function: str
    line: int
    statement: str
    params: ast.expr | None

    def __str__(self) -> str:
        return f"{self.path}:{self.line} in {self.function}"


def _within(text: str, start: int) -> str:
    """What the brackets opening at `start` hold."""
    depth = 0
    for at in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[at], 0)
        if depth == 0:
            return text[start + 1 : at]
    raise AssertionError(f"no closing bracket in {text!r}")


def _items(text: str) -> list[str]:
    """The items of a comma-separated SQL list, with brackets and quotes kept whole."""
    items: list[str] = []
    depth, quoted, item = 0, False, ""
    for char in text:
        if char == "'":
            quoted = not quoted
        elif not quoted:
            depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and depth == 0 and not quoted:
            items.append(item.strip())
            item = ""
        else:
            item += char
    return [*items, item.strip()]


def _written(statement: str) -> tuple[dict[str, str], int]:
    """Each column the statement writes with the SQL it writes there, and how many placeholders
    come before those values."""
    if statement.upper().startswith("INSERT"):
        columns = _items(_within(statement, statement.index("(")))
        rest = statement[statement.index("(") + len(_within(statement, statement.index("("))) + 2 :]
        if (values := re.match(r"\s*VALUES\s*", rest, re.IGNORECASE)) is not None:
            sql = _within(rest, values.end())
        else:
            chosen = re.match(r"\s*SELECT\s+(.*?)\s+FROM\s", rest, re.IGNORECASE | re.DOTALL)
            assert chosen is not None, f"an insert neither of values nor of a select: {statement}"
            sql = chosen[1]
        values_at = statement.index(sql)
        written = dict(zip(columns, _items(sql), strict=True))
    else:
        assigned = re.match(
            r"UPDATE\s+builder\.use_case_versions(?:\s+\w+)?\s+SET\s+(.*?)(?:\s+FROM\s|\s+WHERE\s|$)",
            statement,
            re.IGNORECASE | re.DOTALL,
        )
        assert assigned is not None, f"an update with no SET: {statement}"
        values_at = assigned.start(1)
        pairs = [item.split("=", 1) for item in _items(assigned[1])]
        written = {column.strip(): value.strip() for column, value in pairs}
    return written, statement[:values_at].count("%s")


FILLED = "\x00"
"""Where an f-string fills in a value."""


def _text(node: ast.expr) -> str | None:
    """The SQL a string or an f-string holds, with FILLED where the f-string fills a value."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            str(part.value) if isinstance(part, ast.Constant) else FILLED for part in node.values
        )
    return None


def _version_writes() -> list[VersionWrite]:
    """Each write of builder.use_case_versions in the source, migrations included."""
    writes: list[VersionWrite] = []
    for file in sorted(SOURCE.rglob("*.py")):
        path = file.relative_to(SOURCE).as_posix()
        tree = ast.parse(file.read_text())
        functions = {
            id(node): each.name
            for each in ast.walk(tree)
            if isinstance(each, ast.FunctionDef | ast.AsyncFunctionDef)
            for node in ast.walk(each)
        }
        parts = {
            id(part)
            for node in ast.walk(tree)
            if isinstance(node, ast.JoinedStr)
            for part in node.values
        }
        sent: set[int] = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            if (sql := _text(node.args[0])) is None:
                continue
            sent.add(id(node.args[0]))
            for found in WRITES_VERSIONS.finditer(sql):
                statement = sql[found.start() :].split(";")[0].strip()
                where = f"{path}:{node.lineno}"
                assert FILLED not in statement, (
                    f"{where} fills in a write of builder.use_case_versions, which this check "
                    "cannot read"
                )
                params = node.args[1] if len(node.args) > 1 else None
                function = functions.get(id(node), "<module>")
                writes.append(VersionWrite(path, function, node.lineno, statement, params))
        for node in ast.walk(tree):
            if not isinstance(node, ast.expr) or id(node) in sent or id(node) in parts:
                continue
            sql = _text(node)
            assert sql is None or not WRITES_VERSIONS.search(sql), (
                f"{path}:{node.lineno} holds a write of builder.use_case_versions that is not "
                "the SQL of a call, which this check cannot read"
            )
    return writes


def _unwrapped(expression: ast.expr) -> tuple[str, ast.expr]:
    """The value under `None if ... else value`, with the condition."""
    if (
        isinstance(expression, ast.IfExp)
        and isinstance(expression.body, ast.Constant)
        and expression.body.value is None
    ):
        return ast.dump(expression.test), expression.orelse
    return "", expression


def _digest_of_the_document(write: VersionWrite, written: dict[str, str], before: int) -> None:
    document, digest = written["document"], written["digest"]
    if document != "%s":
        copied = re.fullmatch(r"(\w+\.)?document", document)
        assert copied is not None, f"{write} stores {document} as the document"
        assert digest == f"{copied[1] or ''}digest", (
            f"{write} copies the document of one version and the digest of another"
        )
        return
    assert digest == "%s", f"{write} stores {digest} as the digest of the document it is sent"
    assert isinstance(write.params, ast.Tuple), f"{write} sends its document in no tuple"
    columns, values = list(written), list(written.values())
    at = before + sum(value.count("%s") for value in values[: columns.index("document")])
    after = before + sum(value.count("%s") for value in values[: columns.index("digest")])
    when, stored = _unwrapped(write.params.elts[at])
    digest_when, digested = _unwrapped(write.params.elts[after])
    assert when == digest_when, f"{write} stores its document and its digest under two conditions"
    assert isinstance(stored, ast.Call) and len(stored.args) == 1, (
        f"{write} stores {ast.unparse(stored)} as the document"
    )
    assert (
        isinstance(digested, ast.Call)
        and isinstance(digested.func, ast.Name)
        and digested.func.id == "run_digest"
        and len(digested.args) == 1
        and ast.dump(digested.args[0]) == ast.dump(stored.args[0])
    ), (
        f"{write} stores {ast.unparse(digested)} as the digest of "
        f"{ast.unparse(stored.args[0])}, not its run digest"
    )


def test_safety_every_writer_of_a_version_stores_its_document_and_run_digest_together():
    """The Fable review of W9b, finding 5. The first call finds a version's deploy record through
    its stored run digest, and the re-key (versions.digest_again) works the digest out again from
    the stored document. A writer that changed the document alone would move an approval to a
    document nobody approved, or keep it on one no longer stored. So each write of a document
    stores the run digest of that same document with it, and a write of a digest alone is one of
    a few, each saying why its digest is the stored document's."""
    writes = _version_writes()
    digest_alone: set[tuple[str, str]] = set()
    with_document = 0
    for write in writes:
        written, before = _written(write.statement)
        if "document" in written:
            assert "digest" in written, f"{write} stores a document with no run digest"
            _digest_of_the_document(write, written, before)
            with_document += 1
        elif "digest" in written:
            assert (write.path, write.function) in DIGEST_ALONE, (
                f"{write} stores a run digest without the document it is the digest of"
            )
            digest_alone.add((write.path, write.function))
    assert digest_alone == set(DIGEST_ALONE), "each writer of a digest alone is still there"
    assert with_document >= 9, f"the check found only {with_document} writers of a document"


# ADR 0061, amended 6 Dec 2026 (the Fable review's B1 and M2): a version no record makes deployed
# counts only for the one test run bound to it, by the run's id, and never for n8n's retry.

FIRST, SECOND, THIRD = N8nExecutionId("31"), N8nExecutionId("32"), N8nExecutionId("33")


async def a_test_run(v: Versions, use_case_id: str, key: str) -> RunId:
    """A test run of the draft, started as its deploy starts one."""
    started = await v.builder.start_run(
        UseCaseId(use_case_id), ALICE, key, test=True, by_deploy=True
    )
    assert isinstance(started, RunStarted), started
    return RunId(started.run_id)


async def a_live_test_run(v: Versions, use_case_id: str, key: str) -> RunId:
    """An Operator's Test run of a workflow that is live."""
    started = await v.builder.start_run(UseCaseId(use_case_id), ALICE, key, test=True)
    assert isinstance(started, RunStarted), started
    return RunId(started.run_id)


async def keeps_its_test_run(v: Versions, use_case_id: str, run_id: RunId | None) -> None:
    """The deploy testing the draft keeps this run as its test run, or none yet."""
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET test_run_id = %s"
            " WHERE use_case_id = %s AND state IN ('moved', 'tested')",
            (run_id, use_case_id),
        )


async def moved_version(v: Versions, use_case_id: str) -> str:
    row = await v.own.row(
        "SELECT n8n_version_id FROM builder.deploys WHERE use_case_id = %s"
        " AND n8n_version_id IS NOT NULL ORDER BY pressed_at DESC LIMIT 1",
        use_case_id,
    )
    assert row is not None
    return str(row["n8n_version_id"])


async def a_test_start(v: Versions, run_id: RunId, workflow_id: str) -> str:
    async with v.own.lab.h.db.transaction("orchestration") as uow:
        start = await CallBook().issue_start(uow, run_id, "test", workflow_id)
    return start.nonce


def calls_of(v: Versions, executions: Mapping[N8nExecutionId, ExecutionFacts]) -> NodeCalls:
    h, facts, sources = v.own.lab.h, v.builder.facts, FakeSources()
    return NodeCalls(
        h.db,
        h.log,
        h.agent,
        mint,
        NodeCatalog(facts, sources, WRITES),
        facts,
        Executions({str(key): found for key, found in executions.items()}),
        sources,
        {"jira": PRACTICE_SITE},
    )


async def record_call(calls: NodeCalls, execution: N8nExecutionId) -> CallResult:
    return await calls.call(NodeCall(execution, RECORD, RecordCall()))


async def state_of(v: Versions, run_id: RunId) -> str:
    [run] = [r for r in await v.own.lab.runs() if r["run_id"] == run_id]
    return str(run["state"])


def by_hand(workflow_id: str, nonce: str, version: str, v: Versions) -> ExecutionFacts:
    settings = v.n8n.workflows[workflow_id].get("settings")
    return ExecutionFacts(workflow_id, "manual", None, nonce, version, settings)


async def test_a_draft_s_version_counts_only_for_the_test_run_its_deploy_keeps(v: Versions):
    """Test 9. While a new draft's deploy tests it, its version counts for that deploy's own test
    run, by the run's id. A second test start of the same n8n version and settings stops at its
    first call, and its run fails there."""
    use_case_id, workflow_id = await made(v.own)
    version = await moved_version(v, use_case_id)
    own = await a_test_run(v, use_case_id, "own")
    other = await a_test_run(v, use_case_id, "other")
    await keeps_its_test_run(v, use_case_id, own)
    calls = calls_of(
        v,
        {
            FIRST: by_hand(workflow_id, await a_test_start(v, own, workflow_id), version, v),
            SECOND: by_hand(workflow_id, await a_test_start(v, other, workflow_id), version, v),
        },
    )

    assert await record_call(calls, FIRST) == Recorded(goes_on=True)
    assert await record_call(calls, SECOND) == NOT_DEPLOYED_VERSION
    assert await state_of(v, other) == "failed"


async def test_a_first_call_before_the_deploy_kept_its_test_run_s_id_is_told_to_try_again(
    v: Versions,
):
    """Test 9 (M2). The deploy keeps its test run's id just after the run starts, so a first call
    can come before it. It is told to try again shortly, never counted, and its run waits."""
    use_case_id, workflow_id = await made(v.own)
    version = await moved_version(v, use_case_id)
    own = await a_test_run(v, use_case_id, "own")
    await keeps_its_test_run(v, use_case_id, None)
    nonce = await a_test_start(v, own, workflow_id)
    calls = calls_of(v, {FIRST: by_hand(workflow_id, nonce, version, v)})

    early = await record_call(calls, FIRST)

    assert isinstance(early, TryLater), early
    assert await state_of(v, own) == "pending"
    await keeps_its_test_run(v, use_case_id, own)
    assert await record_call(calls, FIRST) == Recorded(goes_on=True)


async def test_n8n_s_retry_of_a_deploy_s_own_test_run_never_counts_its_version(v: Versions):
    """Test 10 (B1). n8n's retry copies its original's start item and runs blocks with pins for
    real, so it never counts a version no record makes deployed: not while the deploy tests it,
    and not after its test failed."""
    use_case_id, workflow_id = await made(v.own)
    version = await moved_version(v, use_case_id)
    own = await a_test_run(v, use_case_id, "own")
    await keeps_its_test_run(v, use_case_id, own)
    nonce = await a_test_start(v, own, workflow_id)
    settings = v.n8n.workflows[workflow_id].get("settings")
    retried = ExecutionFacts(workflow_id, "retry", FIRST, nonce, None, settings)
    calls = calls_of(
        v, {FIRST: by_hand(workflow_id, nonce, version, v), SECOND: retried, THIRD: retried}
    )
    assert await record_call(calls, FIRST) == Recorded(goes_on=True)

    assert await record_call(calls, SECOND) == NOT_DEPLOYED_VERSION
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET state = 'test_failed' WHERE use_case_id = %s",
            (use_case_id,),
        )
    assert await record_call(calls, THIRD) == NOT_DEPLOYED_VERSION


@pytest.mark.parametrize("mode", ["webhook", "trigger", "retry"])
async def test_a_test_start_in_an_execution_that_isn_t_a_run_by_hand_stops(v: Versions, mode: str):
    """Test 11. Pins hold only in a run by hand, so a test start item in any other execution
    counts nothing, whatever run it names."""
    use_case_id, workflow_id = await made(v.own)
    version = await moved_version(v, use_case_id)
    own = await a_test_run(v, use_case_id, "own")
    await keeps_its_test_run(v, use_case_id, own)
    facts = replace(
        by_hand(workflow_id, await a_test_start(v, own, workflow_id), version, v), mode=mode
    )
    calls = calls_of(v, {FIRST: facts})

    answer = await record_call(calls, FIRST)

    assert isinstance(answer, Refused), answer
    assert await state_of(v, own) == "pending", "the start item is not used up"


async def test_a_used_test_start_replayed_in_a_new_execution_stops(v: Versions):
    """Test 11. A start item is used once."""
    use_case_id, workflow_id = await made(v.own)
    version = await moved_version(v, use_case_id)
    own = await a_test_run(v, use_case_id, "own")
    await keeps_its_test_run(v, use_case_id, own)
    nonce = await a_test_start(v, own, workflow_id)
    calls = calls_of(
        v,
        {
            FIRST: by_hand(workflow_id, nonce, version, v),
            SECOND: by_hand(workflow_id, nonce, version, v),
        },
    )
    assert await record_call(calls, FIRST) == Recorded(goes_on=True)

    assert await record_call(calls, SECOND) == START_USED


async def test_a_version_tried_beside_counts_only_for_its_own_deploy_s_test_run(c: ChangeLab):
    """Test 7, the scenario of W13d, major 1. A change's version gets no record. It counts for
    its own deploy's test run alone: another test start of it stops at its first call, during
    that test run and after it."""
    use_case_id, workflow_id, sent = await c.sent()
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201
    await c.work()
    deploy = await c.deploy_of(sent["change_id"])
    assert deploy.state == "moved"
    v, tried = c.v, deploy.n8n_version_id
    other = await a_live_test_run(v, use_case_id, "other")
    calls = calls_of(
        v,
        {
            FIRST: by_hand(
                workflow_id, await a_test_start(v, deploy.test_run_id, workflow_id), tried, v
            ),
            SECOND: by_hand(workflow_id, await a_test_start(v, other, workflow_id), tried, v),
        },
    )

    assert await record_call(calls, FIRST) == Recorded(goes_on=True)
    assert await record_call(calls, SECOND) == NOT_DEPLOYED_VERSION
    c.trials.answer = Stop(TEST_FAILED)
    await c.work()
    assert (await c.deploy_of(sent["change_id"])).state == "test_failed"
    later = await a_live_test_run(v, use_case_id, "later")
    calls = calls_of(
        v, {THIRD: by_hand(workflow_id, await a_test_start(v, later, workflow_id), tried, v)}
    )
    assert await record_call(calls, THIRD) == NOT_DEPLOYED_VERSION
