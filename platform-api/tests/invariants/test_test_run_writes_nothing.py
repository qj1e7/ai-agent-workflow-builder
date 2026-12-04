"""P5. A test run writes nothing and posts nothing. The write gateway refuses a test run's write,
a Tell in a test run sends nothing, and every block a test run would run for real runs on pinned
output instead, as a test run is a run by hand, the only run in which n8n uses it. Since DG-PIN
that is every block but ours, n8n's triggers and data blocks and a read the class file names, and
a block that runs others inside it is pinned as a whole. A test run never starts while one has no
pin, and starts again only from its trigger. A test run stops at its approval step, so it asks
nobody either, and from DG7 one with no approval step ends at its first write as passed, with
what it would make (spike DG-S2)."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Literal, get_args

import pytest

from platform_api.orchestration import WorkflowPlan, pin_for_tests, unpinned_for_tests
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_calls import (
    TEST_RUN_STOPS,
    TEST_RUN_WRITES_NOTHING,
    AskCall,
    AskStep,
    Deployed,
    RecordCall,
    WouldMake,
)
from platform_api.orchestration.node_classes import (
    NODE_CLASSES,
    BlockKind,
    Classed,
    OnType,
    Operations,
    Resources,
    Runs,
)
from platform_api.orchestration.runs import Failed, Outcome, Pending, Succeeded
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.tell import Told
from platform_api.orchestration.workflow_check import KEEPS_WHAT_IT_SAW, public_address
from platform_api.shared import RunId
from tests.invariants.test_no_self_approval import ASKS_WITH_NOTHING_PROPOSED
from tests.support import ALICE, NOW, SPEC
from tests.test_drafted_layout import block, laid, release_check, wire
from tests.test_n8n_calls import SAFE_BY_ALICE, WORKFLOW
from tests.test_n8n_engine import OWN, Engine, e, nodes_of
from tests.test_n8n_tell import Tells, t
from tests.test_n8n_wait import resume_url
from tests.test_n8n_write import MAKE, Writes, read_and_propose, w
from tests.test_workflow_check import RUN_FOR_REAL, with_block
from tests.test_workflow_check import release_check as golden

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


@pytest.mark.parametrize("step", ASKS_WITH_NOTHING_PROPOSED)
async def test_a_test_run_stops_at_a_step_that_asks_with_nothing_proposed_and_asks_nobody(
    w: Writes, step: AskStep
):
    """The step asks with nothing proposed in a real run: n8n's own Entra block comes after its
    Yes exit (DG-ASK), or nothing before it proposes (W11b). A test run stops there, passed, and
    asks nobody."""
    assert step.asks_with_nothing_proposed
    asks = {"Ask 2 Approvers": step}
    w.workflows.versions["v1"] = replace(
        SAFE_BY_ALICE, deployed=Deployed("dep_v1", ALICE.user_id, {}, asks=asks)
    )
    run_id = RunId("run_test")
    pending = Pending(run_id, 1, None, NOW)
    record = RunRecord(run_id, SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
    async with w.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    w.started("101", "manual", start.nonce)
    await w.call("101", RecordCall(), "Record the run")

    assert await w.call("101", AskCall(resume_url("101")), "Ask 2 Approvers") == TEST_RUN_STOPS

    assert (await w.run()).state == Succeeded(run_id, Outcome.TEST_PASSED, ())
    await w.tick()
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
    assert await w.h.teams.messages() == [] and w.waits.posts == []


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


@pytest.mark.parametrize("name", list(RUN_FOR_REAL))
async def test_safety_a_test_run_never_starts_while_a_block_it_would_run_for_real_has_no_pin(
    e: Engine, name: str
):
    """n8n runs a block whose output is pinned only in a run by hand, a test run, and uses the
    pinned output there instead (ADR 0045, as amended). Any block but ours, n8n's triggers and
    data blocks and a read the class file names would run for real without one (DG-PIN). Trying
    again would meet the same draft, so the run stops at once with the block's name."""
    e.records.workflows[WORKFLOW]["nodes"] = nodes_of({name: RUN_FOR_REAL[name]})
    run_id = await e.start(replace(OWN, stops_at_gate=True))
    await e.tick()

    assert e.records.draft_runs == [], "not started, so nothing ran"
    failed = await e.state(run_id)
    assert isinstance(failed, Failed) and not failed.failure.retryable
    assert failed.failure.message == (
        f"n8n did not take the start: “{name}” would run for real in a test run, so the test "
        "run did not start. Pin the output of each in n8n."
    )

    e.records.workflows[WORKFLOW] |= pin_for_tests(e.records.workflows[WORKFLOW])
    await e.start(replace(OWN, stops_at_gate=True))
    await e.tick()
    assert len(e.records.draft_runs) == 1, "pinned as Deploy to live pins it, it starts"


type InATestRun = Literal["ours", "as it is", "by what it does"]

IN_A_TEST_RUN: Mapping[BlockKind, InATestRun] = {
    **dict.fromkeys(
        ("start", "record", "read", "agent", "propose", "ask", "write", "tell", "report"), "ours"
    ),
    **dict.fromkeys(
        ("schedule", "manual", "error", "branch", "merge", "end", "note", "shape"), "as it is"
    ),
    "system": "by what it does",
}
"""What a test run does with each kind of block the class file names. It runs ours, which call
our API, and that writes and tells nothing in a test run. It runs n8n's triggers, which a run by
hand from Start from the Portal never starts, and the blocks that only route or reshape items,
as it is, unless one keeps what it saw for later runs. It runs n8n's blocks for a system only for
a read the class file names, at a public address when it calls the one written in it. Anything
else, or any of these in a version or with a choice the class file doesn't let run, runs on
pinned output. A new kind fails the test below until it says."""


def test_every_kind_of_block_says_what_a_test_run_does_with_it():
    assert set(IN_A_TEST_RUN) == set(get_args(BlockKind.__value__))


def choices(classed: Classed) -> list[dict[str, Any]]:
    """Parameters for each thing a version of a type may be asked to do, as the class file
    classes it."""
    match classed:
        case Operations(by=by, classes=classes):
            return [{by: what} for what in classes]
        case Resources(operations=operations):
            return [
                {"resource": resource, **asked}
                for resource, picked in operations.items()
                for asked in ([{}] if picked == "off" else choices(picked))
            ]
        case _:
            return [{}]


def runs_as_it_is(block_type: str, version: float, parameters: dict[str, Any]) -> bool:
    kind = NODE_CLASSES.blocks().get(block_type)
    verdict = NODE_CLASSES.verdict(block_type, version, parameters)
    match None if kind is None else IN_A_TEST_RUN[kind]:
        case "ours":
            return True
        case "as it is":
            doing = NODE_CLASSES.doing(block_type, version, parameters)
            return doing is not None and (block_type, doing[0]) not in KEEPS_WHAT_IT_SAW
        case "by what it does":
            addresses = (
                () if not isinstance(verdict, Runs) or verdict.use is None else verdict.use.address
            )
            return (
                isinstance(verdict, Runs)
                and verdict.on == "read"
                and all(public_address(parameters.get(path)) for path in addresses)
            )
        case None:
            return False


@pytest.mark.parametrize("block_type", [*NODE_CLASSES.names(), "n8n-nodes-base.nobodyClassedIt"])
def test_a_test_run_runs_a_block_for_real_only_when_it_changes_and_sends_nothing(
    block_type: str,
):
    """Each version and choice of each type the class file names, and one it doesn't, after the
    release check's Compare."""
    entry = NODE_CLASSES.entry(block_type)
    asked = (
        [(float(v), p) for v, c in entry.versions.items() for p in choices(c)]
        if isinstance(entry, OnType)
        else [(1.0, {})]
    )
    wrong: list[tuple[float, dict[str, Any]]] = []
    for version, parameters in asked:
        document = with_block(golden(), block_type, "Added", version=version, parameters=parameters)
        expected = [] if runs_as_it_is(block_type, version, parameters) else ["Added"]
        if unpinned_for_tests(document) != expected or unpinned_for_tests(pin_for_tests(document)):
            wrong.append((version, parameters))
    assert wrong == []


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
