"""P5. A test run writes nothing and posts nothing. The write gateway refuses a test run's write,
a Tell in a test run sends nothing, and each of n8n's own blocks that could change or send
something runs on pinned output in a test run, which never starts while a notice block has none.
A test run stops at its approval step, so it asks nobody either, and from DG7 one with no
approval step ends at its first write as passed, with what it would make (spike DG-S2)."""

from dataclasses import replace
from typing import Any

import pytest

from platform_api.orchestration import WorkflowPlan
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_calls import (
    TEST_RUN_STOPS,
    TEST_RUN_WRITES_NOTHING,
    Deployed,
    WouldMake,
)
from platform_api.orchestration.runs import Failed, Outcome, Pending, Succeeded
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.tell import Told
from platform_api.shared import RunId
from tests.support import ALICE, NOW, SPEC
from tests.test_drafted_layout import block, laid, release_check, wire
from tests.test_n8n_calls import SAFE_BY_ALICE, WORKFLOW
from tests.test_n8n_engine import OWN, Engine, e
from tests.test_n8n_tell import Tells, t
from tests.test_n8n_write import MAKE, Writes, read_and_propose, w

pytestmark = pytest.mark.anyio

__all__ = ["e", "t", "w"]

SLACK_POST = block(
    "Post in Slack",
    "n8n-nodes-base.slack",
    2.7,
    select="channel",
    channelId={"__rl": True, "value": "C0123", "mode": "id"},
    text="A new release is out.",
    otherOptions={},
)


async def test_a_test_run_asks_nobody_and_writes_nothing(e: Engine):
    run_id = await e.start(replace(OWN, stops_at_gate=True))
    await e.tick()
    pending = await e.state(run_id)
    assert isinstance(pending, Pending) and pending.claimant is not None
    execution = pending.claimant
    assert e.n8n.executions[execution].mode == "manual", "n8n runs the draft by hand"

    assert await e.ask(execution) == TEST_RUN_STOPS
    assert await e.write(execution) == TEST_RUN_WRITES_NOTHING

    assert await e.state(run_id) == Succeeded(run_id, Outcome.TEST_PASSED, ())
    await e.tick()
    assert await e.rows("SELECT 1 FROM orchestration.approval_requests") == []
    assert await e.h.teams.messages() == [], "nobody was asked"
    assert await e.tickets() == []


async def test_a_test_run_with_no_approval_step_ends_at_its_first_write_making_nothing(
    w: Writes,
):
    """The record lets the write go with no request in a real run, and still a test run makes
    nothing: it ends there, passed, and says what it would make."""
    w.workflows.versions["v1"] = replace(
        SAFE_BY_ALICE,
        deployed=Deployed("dep_v1", ALICE.user_id, {MAKE: frozenset({"Propose a change"})}),
    )
    run_id = RunId("run_test")
    pending = Pending(run_id, 1, None, NOW)
    record = RunRecord(run_id, SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
    async with w.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    w.started("101", "manual", start.nonce)
    await read_and_propose(w, "101")

    assert await w.write() == WouldMake(1)

    assert (await w.run()).state == Succeeded(run_id, Outcome.TEST_PASSED, ())
    assert await w.tickets() == []


async def test_the_write_gateway_refuses_a_test_run_s_write_even_with_a_yes_on_record(w: Writes):
    run = await w.acting()
    async with w.h.db.transaction("orchestration") as uow:
        await CallBook().issue_start(uow, run.run_id, "test", WORKFLOW)

    assert await w.write() == TEST_RUN_WRITES_NOTHING

    failed = await w.run()
    assert isinstance(failed.state, Failed)
    assert await w.tickets() == []


async def test_a_tell_in_a_test_run_sends_nothing(t: Tells):
    run_id = RunId("run_test")
    record = RunRecord(
        run_id, SPEC, SPEC.owner, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
    )
    async with t.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    t.started("101", "manual", start.nonce)
    await t.read_and_compare("101", "LangGraph is behind.")

    told = await t.tell()

    assert isinstance(told, Told) and told.status == "would_have_sent"
    assert t.flow.posts == [], "nothing was posted or emailed"


async def test_a_test_run_never_starts_while_a_notice_block_would_post(e: Engine):
    """n8n uses a block's pinned output in place of running it only in a run by hand, which a
    test run is. A notice with none would post."""
    e.records.workflows[WORKFLOW]["nodes"] = [
        {
            "name": SLACK_POST["name"],
            "type": SLACK_POST["type"],
            "typeVersion": SLACK_POST["version"],
            "parameters": SLACK_POST["parameters"],
        }
    ]
    await e.start(replace(OWN, stops_at_gate=True))
    await e.tick()
    assert e.records.draft_runs == [], "not started, so nothing posted"


N8N_BLOCKS_THAT_CHANGE_OR_SEND = [
    pytest.param(SLACK_POST, id="Slack post"),
    pytest.param(
        block(
            "Make a Jira issue",
            "n8n-nodes-base.jira",
            1,
            resource="issue",
            operation="create",
            project={"__rl": True, "value": "MOCK", "mode": "id"},
            summary="Upgrade",
            additionalFields={},
        ),
        id="Jira create",
    ),
    pytest.param(
        block(
            "Call a hook",
            "n8n-nodes-base.httpRequest",
            4.2,
            method="POST",
            url="https://hooks.example/new-release",
        ),
        id="HTTP Request POST",
    ),
    pytest.param(
        block("Run some code", "n8n-nodes-base.code", 2, jsCode="return items"),
        id="Code",
    ),
    pytest.param(
        block("Something new", "n8n-nodes-base.someBlockNobodyClassed", 1),
        id="a block the class file doesn't know",
    ),
]


@pytest.mark.parametrize("added", N8N_BLOCKS_THAT_CHANGE_OR_SEND)
def test_each_of_n8n_s_own_blocks_that_could_change_or_send_runs_on_pinned_output(
    added: dict[str, Any],
):
    plan = release_check().model_dump()
    plan["blocks"].append(added)
    plan["wires"].append(wire("Read new releases", added["name"]))

    document = laid(WorkflowPlan.model_validate(plan))

    assert added["name"] in document.get("pinData", {})
