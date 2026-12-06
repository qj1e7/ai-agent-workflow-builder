"""P5. A test run writes nothing and posts nothing. The write gateway refuses a test run's write,
a Tell in a test run sends nothing, and every block a test run would run for real runs on pinned
output instead, as a test run is a run by hand, the only run in which n8n uses it. Since DG-PIN
that is every block but ours, n8n's triggers and data blocks and a read the class file names, and
a block that runs others inside it is pinned as a whole. A test run never starts while one has no
pin, and starts again only from its trigger. A test run stops at its approval step, so it asks
nobody either, and from DG7 one with no approval step ends at its first write as passed, with
what it would make (spike DG-S2)."""

import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta
from typing import Any, Literal, cast, get_args

import pytest

from platform_api.monitoring.troubleshooter import CannotRetry
from platform_api.orchestration import RunSpec, WorkflowPlan, pin_for_tests, unpinned_for_tests
from platform_api.orchestration.ended_tests import RETRY_AFTER, EndedTestRuns, KeptExecutions
from platform_api.orchestration.n8n import (
    KEPT_EXECUTION_KEYS,
    N8nApi,
    N8nExecutions,
    N8nWorkflows,
    start_nonce_of,
)
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_calls import (
    TEST_RUN_STOPS,
    TEST_RUN_WRITES_NOTHING,
    AskCall,
    AskStep,
    Deployed,
    NodeCall,
    NothingToChange,
    RecordCall,
    WouldMake,
    WriteCall,
)
from platform_api.orchestration.n8n_run_view import RunsInN8n
from platform_api.orchestration.n8n_starts import DRAFT_MOVED, draft_refusal
from platform_api.orchestration.node_classes import (
    NODE_CLASSES,
    BlockKind,
    Classed,
    OnType,
    Operations,
    Resources,
    Runs,
)
from platform_api.orchestration.runs import (
    Failed,
    Failure,
    FailureReason,
    Outcome,
    Pending,
    Succeeded,
)
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.tell import Told
from platform_api.orchestration.workflow_check import KEEPS_WHAT_IT_SAW, public_address
from platform_api.shared import N8nExecutionId, RunId
from tests.fake_n8n import FakeN8n
from tests.invariants.test_no_self_approval import ASKS_WITH_NOTHING_PROPOSED
from tests.invariants.test_only_deployed_runs import (
    FIRST,
    SECOND,
    a_draft_test,
    a_failed_draft,
    bound,
    moved_version,
    state_of,
    the_run_stops,
)
from tests.support import ALICE, NOW, SPEC
from tests.test_drafted_layout import block, laid, release_check, wire
from tests.test_n8n_api import api_for
from tests.test_n8n_builder import lab
from tests.test_n8n_calls import SAFE_BY_ALICE, WORKFLOW
from tests.test_n8n_engine import OWN, READ_BLOCK, TOP_STORIES, Engine, e, nodes_of
from tests.test_n8n_tell import Tells, t
from tests.test_n8n_versions import Versions, v
from tests.test_n8n_wait import resume_url
from tests.test_n8n_write import MAKE, Writes, read_and_propose, w
from tests.test_workflow_check import RUN_FOR_REAL, with_block
from tests.test_workflow_check import release_check as golden

pytestmark = pytest.mark.anyio

__all__ = ["e", "lab", "t", "v", "w"]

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


async def test_a_fix_of_a_change_s_test_run_asks_nobody_and_writes_nothing(e: Engine):
    """Test 9 of ADR 0055's 6 Dec 2026 amendment (P5). A fix of a change's version is tried as
    any fix's is, beside the version in use, with the marks the builder's deploy starts it with
    (tests/invariants/test_only_deployed_runs.py): it stops at the step that asks, asks nobody,
    and the write gateway refuses its write."""
    run_id = await e.start(replace(OWN, test=True, **TEST_RUNS["a fix's"]))
    await e.tick()
    pending = await e.state(run_id)
    assert isinstance(pending, Pending) and pending.claimant is not None
    execution = pending.claimant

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


async def test_a_bound_draft_test_run_asks_nobody_and_writes_nothing(v: Versions):
    """Test 13. An Operator's test run of a draft after its deploy's test run failed (ADR 0061,
    amended 6 Dec 2026) ends at its Ask an Approver step and asks nobody: the step comes after a
    proposal, and nothing was proposed. Another one, which reaches its write first, makes
    nothing. Both are started as test runs, whose Tell sends nothing (above)."""
    asked = await bound(v)
    asked.executions.calling[FIRST] = "Ask an Approver"

    answer = await asked.calls.call(NodeCall(FIRST, "Ask an Approver", AskCall(resume_url("31"))))

    assert answer == NothingToChange()
    assert await state_of(v, asked.run_id) == "succeeded"
    await v.own.planner.work()
    written = await bound(v, (asked.use_case_id, asked.workflow_id), SECOND)
    assert await written.calls.call(NodeCall(SECOND, "Create ticket", WriteCall())) == WouldMake(0)
    for run_id in (asked.run_id, written.run_id):
        run = await v.own.lab.h.orchestrator.get_run(run_id)
        assert run is not None and run.record.spec.test and run.record.spec.stops_at_gate
        assert isinstance(run.record.state, Succeeded)
        assert run.record.state.outcome in (Outcome.TEST_PASSED, Outcome.NOTHING_TO_WRITE)
    assert await v.own.lab.h.teams.messages() == [], "nobody was asked"
    assert await v.own.lab.h.jira.tickets() == []


@pytest.mark.parametrize("n8n_now", ["pins changed since the press", "a block with no pin"])
async def test_safety_a_draft_test_run_never_starts_on_pins_other_than_the_press_checked(
    v: Versions, n8n_now: str
):
    """Test 14. The press keeps the draft's n8n version and the pins it checked in the run, and
    the start checks n8n's draft against them, and for a block that would run for real with no
    pin, before n8n runs anything."""
    use_case_id, workflow_id = await a_failed_draft(v)
    run_id = await a_draft_test(v, use_case_id)
    run = await v.own.lab.h.orchestrator.get_run(run_id)
    assert run is not None and run.record.spec.n8n is not None
    target = run.record.spec.n8n
    draft = dict(v.n8n.workflows[workflow_id])
    assert target.draft_version == await moved_version(v, use_case_id)
    assert draft_refusal(draft, target) is None, "as the press checked it, it starts"
    if n8n_now == "pins changed since the press":
        draft["pinData"] = {**(draft.get("pinData") or {}), "Read release": [{"json": {}}]}
        assert draft_refusal(draft, target) == DRAFT_MOVED
    else:
        draft["nodes"] = [*draft["nodes"], SLACK_POST]
        refused = draft_refusal(draft, target)
        assert refused is not None and refused.retry.next == "change"


async def test_a_stopped_draft_test_run_offers_a_new_test_run_never_retry(v: Versions):
    """Test 15. n8n's own retry would run blocks with pins for real, and the record ended with
    the run, so a stopped draft test run's next step is Do a test run again, which starts."""
    b = await bound(v)
    v.own.lab.h.orchestrator.serve_retries(b.calls)
    await the_run_stops(v, b.run_id)

    check = await v.own.lab.h.orchestrator.check_retry(b.run_id)

    assert isinstance(check, CannotRetry) and check.next == "test_again", check
    again = await a_draft_test(v, b.use_case_id)
    assert again != b.run_id


TEST_RUNS: dict[str, dict[str, bool]] = {
    "a deploy's": {"stops_at_gate": True},
    "a draft's": {"stops_at_gate": True},
    "a change's": {"stops_at_gate": True, "beside": True},
    "a fix's": {"stops_at_gate": True, "beside": True},
    "a live workflow's": {},
}
"""Each kind of test run, as its run spec marks it: a deploy's and a draft's test run of a
draft, a change's and a fix's of a version beside the one in use, and a live workflow's."""


async def a_run_in_n8n(
    e: Engine,
    n8n: FakeN8n,
    execution: str,
    spec: RunSpec,
    ended: bool = True,
    status: str = "error",
) -> RunId:
    """A run of the workflow, linked to its execution in n8n, which ended with `status` there.
    `ended`: the run ended too, as when n8n's record of its execution was read."""
    run_id = await e.start(spec)
    target = OWN.n8n
    assert target is not None
    async with e.h.db.transaction("orchestration") as uow:
        start = await CallBook().issue_start(uow, run_id, "test", target.workflow_id)
        await uow.conn.execute(
            "INSERT INTO orchestration.executions"
            " (execution_id, run_id, n8n_workflow_id, mode, version_id, linked_at)"
            " VALUES (%s, %s, %s, 'manual', 'v1', %s)",
            (execution, run_id, target.workflow_id, uow.now),
        )
    failed = ("Read release", "It did not answer.") if status == "error" else None
    n8n.execution(execution, status, workflow_id=target.workflow_id, mode="manual", failed=failed)
    ran = n8n.executions[execution]["data"]["resultData"]["runData"]
    ran["Read release"] = [
        {
            "executionStatus": status,
            "startTime": 1,
            "executionTime": 2,
            "data": {"main": [[{"json": {"summary": TICKET_BODY}}, {"json": {"error": "Gone."}}]]},
        }
    ]
    ran["Start from the Portal"] = [
        {
            "executionStatus": "success",
            "data": {"main": [[{"json": {"nonce": start.nonce, "who": TICKET_BODY}}]]},
        }
    ]
    held = n8n.executions[execution]
    held["workflowData"] = {
        "id": target.workflow_id,
        "nodes": [READ_BLOCK, TOP_STORIES],
        "connections": {},
        "settings": {"executionOrder": "v1"},
        "pinData": {"Top stories": [{"json": {"summary": TICKET_BODY}}]},
        "staticData": {"seen": TICKET_BODY},
    }
    if ended:
        stopped = Failure(FailureReason.TIMED_OUT, "n8n did not come back.", retryable=True)
        async with e.h.db.transaction("orchestration") as uow:
            record = await Store().load_run(uow, run_id, lock=True)
            assert record is not None
            moved = cast(Any, record.state).fail(stopped)
            await Store().save_run(uow, record, moved.state)
    return run_id


TICKET_BODY = "Payroll for Jane Tan, account 1234-5678"
"""Something a test run read, which the platform never keeps once n8n deletes its execution."""


def readers(e: Engine, n8n: FakeN8n) -> tuple[N8nApi, RunsInN8n, N8nWorkflows]:
    """The platform's key on n8n, and what reads an ended run's record: the run page's blocks
    and the stop's own words, each through the copy the platform keeps once n8n has none."""
    api = api_for(n8n)
    api.read_kept_from(KeptExecutions(e.h.db))
    return api, RunsInN8n(e.h.db, N8nExecutions(api)), N8nWorkflows(api, e.h.db)


async def test_safety_an_ended_test_run_s_execution_is_kept_then_gone_from_n8n(e: Engine):
    """Test 16 (ADR 0061, amended 6 Dec 2026, B1). Once any test run ends and the platform has
    read n8n's record of it, its execution is gone from the platform's n8n, so n8n has no Retry
    to press. A live run's execution and a running one stay. Each delete is logged, and the run
    page shows the same blocks and the stop the same words after it."""
    n8n = FakeN8n()
    api, view, failures = readers(e, n8n)
    tests = {
        kind: await a_run_in_n8n(e, n8n, str(100 + i), replace(OWN, test=True, **marks))
        for i, (kind, marks) in enumerate(TEST_RUNS.items())
    }
    await a_run_in_n8n(e, n8n, "200", OWN)
    await a_run_in_n8n(e, n8n, "201", replace(OWN, test=True), ended=False, status="running")
    await a_run_in_n8n(e, n8n, "202", replace(OWN, test=True, stops_at_gate=True), status="running")
    before = {kind: await view.read(run_id) for kind, run_id in tests.items()}
    stops = [await failures.failure(N8nExecutionId(str(100 + i))) for i in range(5)]

    deleted = await EndedTestRuns(e.h.db, api, KEEP_FOR).sweep()

    assert sorted(deleted) == ["100", "101", "102", "103", "104"]
    assert sorted(n8n.executions) == ["200", "201", "202"], "a live run's and running ones stay"
    after = {kind: await view.read(run_id) for kind, run_id in tests.items()}
    assert after == before and all(r is not None and r.read_n8n for r in after.values())
    fresh = N8nWorkflows(api, e.h.db)
    assert [await fresh.failure(N8nExecutionId(str(100 + i))) for i in range(5)] == stops
    logged = await e.rows(
        "SELECT t.execution_id, t.run_id, k.record ->> 'status' AS status"
        " FROM orchestration.ended_test_executions t JOIN orchestration.kept_executions k"
        " USING (execution_id) WHERE t.deleted_at IS NOT NULL ORDER BY 1"
    )
    assert logged == [
        {"execution_id": str(100 + i), "run_id": run_id, "status": "error"}
        for i, run_id in enumerate(tests.values())
    ]
    assert await EndedTestRuns(e.h.db, api, KEEP_FOR).sweep() == [], "each is deleted once"


async def a_test_run_n8n_named(e: Engine) -> tuple[RunId, str]:
    """A draft's test run that n8n started by hand and named at once, whose start item n8n
    holds, before any of our blocks called."""
    run_id = await e.start(replace(OWN, test=True, stops_at_gate=True))
    await e.tick()
    pending = await e.state(run_id)
    assert isinstance(pending, Pending) and pending.claimant is not None
    execution = str(pending.claimant)
    [start] = await e.rows("SELECT nonce FROM orchestration.starts WHERE run_id = %s", run_id)
    e.records.execution(
        execution,
        "error",
        workflow_id=WORKFLOW,
        mode="manual",
        nonce=start["nonce"],
        failed=("Top stories", "It did not answer."),
    )
    return run_id, execution


async def test_safety_a_test_run_that_ended_before_any_call_is_gone_from_n8n(e: Engine):
    """Test 16, the Fable review of D5, B1. A workflow of n8n's own blocks only behind Start from
    the Portal: no block of ours ever calls, so the run was never linked at a call. Its test
    execution failed at one of n8n's own blocks, and the platform read it so. It is still gone
    from the platform's n8n after the sweep, so n8n has no Retry to press."""
    run_id, execution = await a_test_run_n8n_named(e)
    e.stopped_at(execution, TOP_STORIES)
    await e.calls.sweep()
    assert isinstance(await e.state(run_id), Failed)
    assert await e.rows("SELECT 1 FROM orchestration.executions") == [], "never linked at a call"

    deleted = await EndedTestRuns(e.h.db, e.api, KEEP_FOR).sweep()

    assert deleted == [execution]
    assert execution not in e.records.executions


async def test_safety_a_test_run_failed_by_its_deadline_is_gone_from_n8n(e: Engine):
    """Test 16, the Fable review of D5, B1: the platform failed the test run by its deadline,
    with no call, while n8n had named its execution."""
    run_id, execution = await a_test_run_n8n_named(e)
    await e.failed_by_its_deadline(run_id)

    deleted = await EndedTestRuns(e.h.db, e.api, KEEP_FOR).sweep()

    assert deleted == [execution]
    assert execution not in e.records.executions


def a_lost_draft_run(e: Engine, status: str) -> tuple[str, str]:
    """n8n ran the draft from the last start the platform sent, and holds its execution with
    the start item, though its answer never reached our API."""
    workflow_id, body = e.records.draft_runs[-1]
    nonce = body["triggerToStartFrom"]["data"]["data"]["main"][0][0]["json"]["nonce"]
    lost = str(e.records.next_execution)
    e.records.execution(
        lost,
        status,
        workflow_id=workflow_id,
        mode="manual",
        nonce=nonce,
        started_at=e.h.clock["now"].isoformat(),
    )
    return lost, nonce


async def test_safety_a_draft_run_n8n_took_whose_answer_was_lost_is_claimed_not_run_again(
    e: Engine,
):
    """The Fable re-check of D5, N1. n8n ran the draft, but its answer was lost, so the outbox
    tries again. Before it runs the draft again, the platform looks in n8n for an execution that
    carries the earlier start's item, and claims it: the draft runs once for the test run, and
    the execution is named, so it is gone from n8n once the run ended."""
    e.records.lose_draft_answers = 1
    run_id = await e.start(replace(OWN, test=True, stops_at_gate=True))
    await e.tick()
    lost, nonce = a_lost_draft_run(e, "running")

    for delay in (2, 5, 15, 30):
        await e.tick(timedelta(seconds=delay))

    assert len(e.records.draft_runs) == 1, "the draft never runs twice"
    pending = await e.state(run_id)
    assert isinstance(pending, Pending) and pending.claimant == lost
    await e.failed_by_its_deadline(run_id)
    e.records.execution(lost, "error", workflow_id=WORKFLOW, mode="manual", nonce=nonce)
    assert await EndedTestRuns(e.h.db, e.api, KEEP_FOR).sweep() == [lost]
    assert lost not in e.records.executions


async def test_safety_a_draft_run_whose_answer_was_lost_is_gone_from_n8n_after_its_deadline(
    e: Engine,
):
    """N1's backstop. n8n ran the draft, its answer was lost, and n8n listed no executions until
    the run failed by its deadline, so no try claimed it, and none ran the draft again. The
    ended test runs' sweep finds each execution by hand or retry in n8n that carries a start the
    platform gave the run and never recorded, n8n's own Retry of it included, names it, and
    deletes it."""
    e.records.lose_draft_answers = 1
    e.records.execution_list_answers = [503] * 100
    run_id = await e.start(replace(OWN, test=True, stops_at_gate=True))
    await e.tick()
    lost, nonce = a_lost_draft_run(e, "error")
    await e.failed_by_its_deadline(run_id)
    assert len(e.records.draft_runs) == 1, "no start goes while n8n can't say"
    retried = "350"
    e.records.execution(
        retried,
        "error",
        workflow_id=WORKFLOW,
        mode="retry",
        nonce=nonce,
        retry_of=lost,
        started_at=e.h.clock["now"].isoformat(),
    )
    e.records.execution_list_answers.clear()

    deleted = await EndedTestRuns(e.h.db, e.api, KEEP_FOR).sweep()

    assert deleted == [lost, retried]
    assert lost not in e.records.executions and retried not in e.records.executions
    [start] = await e.rows("SELECT used_by FROM orchestration.starts WHERE nonce = %s", nonce)
    assert start["used_by"] == lost, "the sweep is done with the start"


@pytest.mark.parametrize("linked", [False, True], ids=["named", "named and linked"])
async def test_safety_an_execution_id_n8n_gives_again_is_swept_for_its_new_run(
    e: Engine, linked: bool
):
    """The Fable re-check of D5, N3. n8n was made afresh while the platform kept its database,
    and gave a new test run's execution an id an earlier test run's execution had, which the
    platform already deleted. The new run takes the id over, the earlier run's kept copy goes,
    and the new execution is still gone from the platform's n8n after the sweep."""
    earlier, execution = await a_test_run_n8n_named(e)
    if linked:
        async with e.h.db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.executions"
                " (execution_id, run_id, n8n_workflow_id, mode, version_id, linked_at)"
                " VALUES (%s, %s, %s, 'manual', 'v1', %s)",
                (execution, earlier, WORKFLOW, uow.now),
            )
    e.stopped_at(execution, TOP_STORIES)
    await e.calls.sweep()
    sweep = EndedTestRuns(e.h.db, e.api, KEEP_FOR)
    assert await sweep.sweep() == [execution]

    e.records.next_execution = int(execution) - 1
    run_id, again = await a_test_run_n8n_named(e)
    assert again == execution, "n8n gave the id again"
    # The earlier run's link holds the id, so the new run is never read through it and ends by
    # its deadline.
    await e.failed_by_its_deadline(run_id)
    e.h.advance(timedelta(minutes=1))

    assert await sweep.sweep() == [execution]
    assert execution not in e.records.executions
    rows = await e.rows(
        "SELECT run_id, deleted_at IS NOT NULL AS deleted FROM orchestration.ended_test_executions"
    )
    assert rows == [{"run_id": run_id, "deleted": True}]
    [start] = await e.rows("SELECT nonce FROM orchestration.starts WHERE run_id = %s", run_id)
    kept = await KeptExecutions(e.h.db).kept(execution)
    assert kept is not None and start_nonce_of(kept) == start["nonce"], "the new run's copy"


async def test_safety_the_sweep_deletes_only_the_execution_its_run_started(e: Engine):
    """The Fable review of D5, m1. n8n was made afresh while the platform kept its database, so
    an id the platform linked to a test run now names another execution: another workflow's
    scheduled run, or a run by hand from another start. The sweep checks n8n's record names the
    run's workflow and the start item the platform gave the run before it deletes, and leaves
    the execution alone otherwise, for good."""
    n8n = FakeN8n()
    api, _, _ = readers(e, n8n)
    spec = replace(OWN, test=True, stops_at_gate=True)
    await a_run_in_n8n(e, n8n, "100", spec)
    await a_run_in_n8n(e, n8n, "101", spec)
    n8n.execution("100", "error", workflow_id="wf-other", mode="trigger")
    n8n.execution("101", "error", workflow_id=WORKFLOW, mode="manual", nonce="another-start")
    sweep = EndedTestRuns(e.h.db, api, KEEP_FOR)

    assert await sweep.sweep() == []

    assert sorted(n8n.executions) == ["100", "101"] and n8n.deletes == []
    left = await e.rows(
        "SELECT execution_id, last_error, deleted_at FROM orchestration.ended_test_executions"
        " ORDER BY 1"
    )
    assert left == [
        {"execution_id": x, "last_error": "not this run’s execution", "deleted_at": None}
        for x in ("100", "101")
    ]
    e.h.advance(timedelta(days=1))
    assert await sweep.sweep() == [] and n8n.deletes == [], "never read again"


@pytest.mark.parametrize("status", ["running", "waiting", "new", "unknown"])
async def test_safety_an_execution_n8n_had_not_ended_is_read_again_soon(e: Engine, status: str):
    """The Fable review of D5, m2. The run ended at the platform a moment before n8n ended its
    execution, as at a deadline, or n8n says it doesn't know. The sweep leaves it, never deletes
    it, and reads it again within about 15 seconds, so a failed one doesn't sit in n8n with
    Retry for minutes."""
    n8n = FakeN8n()
    api, _, _ = readers(e, n8n)
    await a_run_in_n8n(e, n8n, "100", replace(OWN, test=True, stops_at_gate=True), status=status)
    sweep = EndedTestRuns(e.h.db, api, KEEP_FOR)
    assert await sweep.sweep() == [] and "100" in n8n.executions
    n8n.executions["100"]["status"] = "error"

    e.h.advance(timedelta(seconds=15))

    assert await sweep.sweep() == ["100"]


async def test_safety_deletes_that_keep_failing_never_starve_a_newer_one(e: Engine):
    """The Fable review of D5, m3. Old executions whose delete n8n always refuses wait longer
    after each try, and the sweep takes what is due first by when it is due, so they never fill
    every sweep while a newer test run's execution waits."""
    n8n = FakeN8n()
    api, _, _ = readers(e, n8n)
    spec = replace(OWN, test=True, stops_at_gate=True)
    for execution in ("100", "101"):
        await a_run_in_n8n(e, n8n, execution, spec)
    n8n.refuse_deletes = {"100", "101"}
    e.h.advance(timedelta(seconds=1))
    await a_run_in_n8n(e, n8n, "102", spec)
    sweep = EndedTestRuns(e.h.db, api, KEEP_FOR, at_most=2)
    assert await sweep.sweep() == [], "the two old ones first, and both refused"

    e.h.advance(RETRY_AFTER)

    assert await sweep.sweep() == ["102"], "the newer one is not starved"
    e.h.advance(RETRY_AFTER)
    await sweep.sweep()
    rows = await e.rows(
        "SELECT execution_id, tries, next_try_at - %s AS wait"
        " FROM orchestration.ended_test_executions WHERE deleted_at IS NULL ORDER BY 1",
        e.h.db.clock(),
    )
    # 100 failed its second try one sweep ago and 101 just now: each waits 60 seconds after
    # its second try, twice as long as after its first.
    assert rows == [
        {"execution_id": "100", "tries": 2, "wait": RETRY_AFTER * 2 - RETRY_AFTER},
        {"execution_id": "101", "tries": 2, "wait": RETRY_AFTER * 2},
    ], "each try waits twice as long as the one before"


async def test_safety_a_failed_delete_is_tried_again_after_a_short_wait(e: Engine):
    """Test 16: n8n refused the delete, so the execution is still there. The sweep tries again
    after a short wait, never at once."""
    n8n = FakeN8n()
    api, _, _ = readers(e, n8n)
    await a_run_in_n8n(e, n8n, "100", replace(OWN, test=True, stops_at_gate=True))
    n8n.delete_answers = [502]
    sweep = EndedTestRuns(e.h.db, api, KEEP_FOR)

    assert await sweep.sweep() == []
    assert await sweep.sweep() == [], "not again at once"
    assert "100" in n8n.executions and n8n.deletes == ["100"]
    [row] = await e.rows("SELECT tries, last_error FROM orchestration.ended_test_executions")
    assert row["tries"] == 1 and "502" in row["last_error"]

    e.h.advance(RETRY_AFTER)

    assert await sweep.sweep() == ["100"]
    assert "100" not in n8n.executions and n8n.deletes == ["100", "100"]


KEEP_FOR = timedelta(hours=336)


async def test_safety_the_platform_keeps_no_data_a_test_run_read(e: Engine):
    """The security review of B1: the kept copy holds only what the run page, the failure reader
    and the troubleshooter read, never an item a block put out, a pin or static data. Kept: the
    execution's ids, status, mode, times and version; each block's tries with their status,
    times, error words and the error words an item carried; the start item's nonce; n8n's error
    that ended it, with its block's name and type; the block it would run next; and the workflow
    it ran, as its blocks, wires and settings."""
    n8n = FakeN8n()
    api, _, _ = readers(e, n8n)
    await a_run_in_n8n(e, n8n, "100", replace(OWN, test=True, stops_at_gate=True))

    assert await EndedTestRuns(e.h.db, api, KEEP_FOR).sweep() == ["100"]

    [kept] = await e.rows("SELECT record FROM orchestration.kept_executions")
    assert TICKET_BODY not in json.dumps(kept), "nothing it read"
    record = kept["record"]
    assert set(record) <= set(KEPT_EXECUTION_KEYS)
    assert set(record["workflowData"]) <= {"id", "name", "nodes", "connections", "settings"}
    assert record["data"]["resultData"]["runData"]["Read release"] == [
        {
            "executionStatus": "error",
            "startTime": 1,
            "executionTime": 2,
            "data": {"main": [[{"json": {"error": "Gone."}}]]},
        }
    ]


async def test_a_kept_copy_s_age_counts_from_when_n8n_ended_the_execution(e: Engine):
    """The Fable review of D5, m4. n8n counts an execution's age from when it stopped, so the
    kept copy does too, and a delete n8n refused and the sweep tried again never makes it
    younger. A copy as old as n8n would keep is never kept again."""
    n8n = FakeN8n()
    api, _, _ = readers(e, n8n)
    await a_run_in_n8n(e, n8n, "100", replace(OWN, test=True, stops_at_gate=True))
    stopped = e.h.db.clock() - KEEP_FOR + timedelta(hours=1)
    n8n.executions["100"]["stoppedAt"] = stopped.isoformat().replace("+00:00", "Z")
    n8n.refuse_deletes = {"100"}
    sweep = EndedTestRuns(e.h.db, api, KEEP_FOR)
    assert await sweep.sweep() == []
    [kept] = await e.rows("SELECT stopped_at FROM orchestration.kept_executions")
    assert kept == {"stopped_at": stopped}

    e.h.advance(timedelta(hours=2))
    await sweep.sweep()

    assert await e.rows("SELECT 1 FROM orchestration.kept_executions") == []
    assert n8n.deletes == ["100", "100"], "the delete is still tried"


async def test_a_kept_copy_goes_once_it_is_as_old_as_n8n_would_keep_its_execution(e: Engine):
    """n8n prunes an execution after EXECUTIONS_DATA_MAX_AGE hours, 336 unless set. The kept copy
    goes then too, and the delete's log stays, so the sweep never reads the execution again."""
    n8n = FakeN8n()
    api, view, _ = readers(e, n8n)
    run_id = await a_run_in_n8n(e, n8n, "100", replace(OWN, test=True, stops_at_gate=True))
    sweep = EndedTestRuns(e.h.db, api, KEEP_FOR)
    assert await sweep.sweep() == ["100"]

    e.h.advance(KEEP_FOR - timedelta(minutes=1))
    await sweep.sweep()
    assert len(await e.rows("SELECT 1 FROM orchestration.kept_executions")) == 1

    e.h.advance(timedelta(minutes=2))
    await sweep.sweep()

    assert await e.rows("SELECT 1 FROM orchestration.kept_executions") == []
    [logged] = await e.rows(
        "SELECT deleted_at IS NOT NULL AS deleted FROM orchestration.ended_test_executions"
    )
    assert logged == {"deleted": True}
    seen = await view.read(run_id)
    assert seen is not None and not seen.read_n8n, "as when n8n has pruned it"
    assert n8n.deletes == ["100"]
