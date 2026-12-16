"""Failures reported through Report a failure, or found by the sweep (ENGINE-PLAN 2.3.9 and 2.8):
each fails the run its execution carried, with the block's words, and never a run that ended."""

import asyncio
from collections.abc import AsyncIterator
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from json import loads
from pathlib import Path
from typing import Any

import pytest

from platform_api.db import json
from platform_api.monitoring.troubleshooter import CannotRetry, answers
from platform_api.orchestration.approvals import Verdict
from platform_api.orchestration.jira_tickets import QUERY_REFUSED
from platform_api.orchestration.missing_fields import MissingField
from platform_api.orchestration.n8n_call_service import (
    CallBook,
    FailedRun,
    FailureResult,
    LeftAsIs,
    NodeCalls,
    SelfTestArrived,
)
from platform_api.orchestration.n8n_calls import (
    NOT_FAILED,
    NOT_OUR_ERROR_WORKFLOW,
    NOT_OURS,
    SELF_TEST_FAILS,
    AskCall,
    Ended,
    ExecutionFacts,
    FailedExecution,
    Finished,
    NodeCall,
    NodeCatalog,
    PlatformWorkflow,
    ProposeCall,
    ReadCall,
    Refused,
    StartedExecution,
    StillRunning,
    TryLater,
)
from platform_api.orchestration.runs import (
    Acting,
    ByApproval,
    Failed,
    FailureReason,
    Leg,
    Outcome,
    Pending,
    RunState,
    Stage,
    Succeeded,
    Working,
    failed_data,
)
from platform_api.orchestration.self_test import SelfTests, SelfTestsSeen
from platform_api.orchestration.service import Retried
from platform_api.orchestration.spec import N8nTarget
from platform_api.orchestration.stop_cards import StopCards
from platform_api.orchestration.store import RunRecord, Store
from platform_api.shared import (
    VERSION_FAILED_CHECK,
    VERSION_NOT_DEPLOYED,
    ApprovalId,
    N8nExecutionId,
    ProposalId,
    RunId,
)
from tests.conftest import PostgresUrls
from tests.declared import NODE_KEY, NODE_KEY_ENV, FakeNodeCalls, app_with, declared_status
from tests.fake_n8n import FakeN8n as N8nServer
from tests.support import ALICE, BOB, NOW, SPEC, TestClient
from tests.test_n8n_api import failures_for
from tests.test_n8n_calls import JIRA, REPO, WORKFLOW, FakeN8n, FakeSources, FakeWorkflows
from tests.test_orchestrator import (
    WRITE_ACTION,
    Harness,
    mint,
    open_harness,
    start,
    work_leg_to_approval,
)

pytestmark = pytest.mark.anyio

READ = ReadCall("github_releases", REPO, None)
PROPOSE = ProposeCall("jira.create_ticket", "MOCK", "Upgrade LangGraph", "1.2.16 is out.", None)
ASK = AskCall("http://n8n:5678/webhook-waiting/101?signature=abc")
ERROR_WORKFLOW = "wf_errors"
SELF_TEST = "wf_self_test"
REPORTER = N8nExecutionId("900")


@dataclass
class FakeFailures:
    """n8n's record of each failed execution, and which workflows are the platform's error
    workflow and daily self-test."""

    failed: dict[str, FailedExecution] = field(default_factory=dict[str, FailedExecution])
    error_workflow: str | None = ERROR_WORKFLOW
    self_test: str | None = SELF_TEST
    read: list[str] = field(default_factory=list[str])
    finished: set[str] = field(default_factory=set[str])
    missing: dict[str, tuple[MissingField, ...]] = field(
        default_factory=dict[str, tuple[MissingField, ...]]
    )
    """The fields each finished execution's blocks named that their data didn't have."""
    changed: dict[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    """n8n's own blocks each finished execution ran that could change or send something."""
    unreadable: set[str] = field(default_factory=set[str])
    """The platform workflows n8n cannot say where it holds just now."""
    unread: set[str] = field(default_factory=set[str])
    """The executions n8n cannot be read for just now."""
    running: set[str] = field(default_factory=set[str])
    """The executions n8n still runs or waits in."""
    waits_for_good: set[str] = field(default_factory=set[str])
    """The executions n8n waits in with no time limit."""
    held: dict[str, asyncio.Event] = field(default_factory=dict[str, asyncio.Event])
    """The executions n8n answers for only once their event is set."""
    answering: int = 0
    most_at_once: int = 0
    """The most reads n8n was answering at the same time."""
    where_read: list[str] = field(default_factory=list[str])
    starts: dict[str, StartedExecution] = field(default_factory=dict[str, StartedExecution])
    """The execution n8n started for each start, by its nonce."""
    stops: list[str] = field(default_factory=list[str])
    """Each execution n8n was asked to stop."""
    cannot_stop: set[str] = field(default_factory=set[str])
    """The executions n8n cannot be asked to stop just now."""

    async def stop(self, execution_id: N8nExecutionId) -> bool | TryLater:
        self.stops.append(execution_id)
        if execution_id in self.broken:
            raise RuntimeError("n8n's answer to the stop could not be read")
        if execution_id in self.cannot_stop:
            return TryLater("n8n cannot be asked.")
        going = execution_id in self.running | self.waits_for_good
        self.running.discard(execution_id)
        self.waits_for_good.discard(execution_id)
        return going

    n8n_down: bool = False
    """n8n's API cannot be read just now."""
    looked_for: list[str] = field(default_factory=list[str])
    """Each start whose execution was looked for, by its nonce."""

    broken: set[str] = field(default_factory=set[str])
    """The starts whose lookup, by their nonce, and the executions whose stop, break in a way
    nobody foresaw."""

    async def started_by(
        self, workflow_id: str, nonce: str, since: datetime
    ) -> StartedExecution | TryLater | None:
        self.looked_for.append(nonce)
        if nonce in self.broken:
            raise RuntimeError("n8n's record of it could not be read as an execution")
        if self.n8n_down:
            return TryLater("n8n cannot be read.")
        found = self.starts.get(nonce)
        if found is None or found.facts.workflow_id != workflow_id:
            return None
        started_at = found.facts.started_at
        return None if started_at is not None and started_at < since else found

    async def platform_workflows(self) -> dict[str, PlatformWorkflow]:
        recorded = {
            "run_failure_reporter": self.error_workflow,
            "self_test_failure": self.self_test,
        }
        return {
            name: PlatformWorkflow(workflow_id, "P-owner")
            for name, workflow_id in recorded.items()
            if workflow_id is not None
        }

    async def in_place(self, workflow: PlatformWorkflow) -> bool | TryLater:
        self.where_read.append(workflow.id)
        return TryLater("n8n cannot be read.") if workflow.id in self.unreadable else True

    async def ended(self, execution_id: N8nExecutionId) -> Ended | None:
        if execution_id in self.finished:
            changed, missing = self.changed.get(execution_id, ()), self.missing.get(execution_id)
            return Finished(execution_id, changed, missing or ())
        found = await self.failure(execution_id)
        return found if isinstance(found, FailedExecution) else None

    async def failure(
        self, execution_id: N8nExecutionId
    ) -> FailedExecution | StillRunning | TryLater | None:
        self.read.append(execution_id)
        self.answering += 1
        self.most_at_once = max(self.most_at_once, self.answering)
        try:
            if execution_id in self.held:
                await self.held[execution_id].wait()
        finally:
            self.answering -= 1
        if execution_id in self.unread:
            return TryLater("n8n cannot be read.")
        if execution_id in self.waits_for_good:
            return StillRunning(waits_without_limit=True)
        if execution_id in self.running:
            return StillRunning()
        return self.failed.get(execution_id)


@dataclass
class Reports:
    h: Harness
    n8n: FakeN8n
    workflows: FakeWorkflows
    failures: FakeFailures
    calls: NodeCalls

    def started(self, execution: str, mode: str = "trigger", nonce: str | None = None) -> None:
        self.n8n.executions[execution] = ExecutionFacts(WORKFLOW, mode, None, nonce, "v1")

    async def call(self, execution: str, work: Any, node: str) -> object:
        self.n8n.calling[execution] = node
        return await self.calls.call(NodeCall(N8nExecutionId(execution), node, work))

    def errored(
        self,
        execution: str = "101",
        node: str = "Compare",
        message: str = "The agent is down",
        workflow: str = WORKFLOW,
        block: dict[str, Any] | None = None,
        may_have_read: bool = False,
    ) -> None:
        """n8n's record: the execution ended in an error at this block, with these words. As in
        n8n, an execution that failed no longer reads as running, so only this record of its
        failure carries what it ran."""
        ran = self.n8n.executions.pop(execution, None)
        facts = ran or ExecutionFacts(workflow, "trigger", None, None, "v1")
        self.failures.failed[execution] = FailedExecution(
            N8nExecutionId(execution), facts, node, message, block, may_have_read=may_have_read
        )

    async def report(self, execution: str = "101", **said: Any) -> FailureResult:
        """Report a failure, run by our error workflow's execution 900."""
        self.errored(execution, **said)
        self.n8n.executions[REPORTER] = ExecutionFacts(ERROR_WORKFLOW, "error", None, None, None)
        return await self.calls.report(REPORTER, N8nExecutionId(execution))

    async def runs(self) -> list[RunRecord]:
        async with self.h.db.transaction("orchestration") as uow:
            return await Store().list_runs(uow)

    async def state(self) -> RunState:
        [run] = await self.runs()
        return run.state

    async def test_run(self) -> RunId:
        """A test run whose execution 101 has read its release."""
        run_id = RunId("run_test")
        pending = Pending(run_id, 1, None, NOW)
        record = RunRecord(run_id, SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
        async with self.h.db.transaction("orchestration") as uow:
            await Store().insert_run(uow, record, "portal:test")
            start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
        self.started("101", "manual", start.nonce)
        await self.call("101", READ, "Read release")
        return run_id

    async def test_run_at_the_gate(self) -> RunId:
        """A test run that passed up to the yes: n8n shows its Ask for a yes red (409)."""
        run_id = await self.test_run()
        await self.call("101", PROPOSE, "Propose a change")
        await self.call("101", ASK, "Ask for a yes")
        return run_id


def reports_for(
    h: Harness, sources: FakeSources | None = None, stop_cards: StopCards | None = None
) -> Reports:
    n8n, workflows, failures = FakeN8n(), FakeWorkflows(), FakeFailures()
    calls = NodeCalls(
        h.db,
        h.log,
        h.agent,
        mint,
        NodeCatalog(workflows, FakeSources(), [JIRA]),
        workflows,
        n8n,
        sources or FakeSources(),
        {},
        failures=failures,
        stop_cards=stop_cards,
    )
    return Reports(h, n8n, workflows, failures, calls)


async def failed_in_n8n(h: Harness, execution: str, node: str, message: str) -> FailureResult:
    """n8n's error workflow reports that the execution failed at this block, with these words:
    the one way a failure in n8n reaches the platform."""
    return await reports_for(h).report(execution, node=node, message=message)


@pytest.fixture
async def r(postgres: PostgresUrls) -> AsyncIterator[Reports]:
    async with open_harness(postgres) as h:
        yield reports_for(h)


async def test_a_report_fails_the_linked_run_with_the_blocks_words(r: Reports):
    r.started("101")
    await r.call("101", READ, "Read release")
    result = await r.report()
    [run] = await r.runs()
    assert result == FailedRun(run.run_id)
    assert isinstance(run.state, Failed)
    failure = run.state.failure
    assert failure.reason is FailureReason.WORKFLOW_NODE_ERROR
    assert failure.message == "“Compare” failed in n8n: The agent is down."
    assert failure.retryable
    assert (await r.h.kinds(run.run_id))[-1] == "run_failed"


async def test_a_place_the_source_does_not_have_fails_the_run_with_no_retry(r: Reports):
    """Re-check of dadc3812: a repository GitHub doesn't have failed the run as one to retry, so
    the Portal showed a Retry button under "Safe to retry? No". A retry reads the same name and
    stops the same way, so the run can't be retried, and every screen reads that one fact."""
    r.started("101")
    await r.call("101", READ, "Read release")
    block = {"name": "Read release", "type": "CUSTOM.wabRead", "parameters": {"place": REPO}}
    said = f"GitHub can’t find {REPO}."
    assert isinstance(await r.report(node="Read release", message=said, block=block), FailedRun)
    [run] = await r.runs()
    assert isinstance(run.state, Failed)
    failure = run.state.failure
    assert failure.message.startswith(f"GitHub can’t find {REPO}, so “Read release” stopped.")
    assert not failure.retryable


JIRA_READ = ReadCall("jira_tickets", "MOCK", "nosuchfield = 1")
JIRA_REFUSED = QUERY_REFUSED.format(project="MOCK")
OUR_JIRA_READ = {
    "name": "Read stale open tickets",
    "type": "CUSTOM.wabRead",
    "parameters": {"source": "jira_tickets", "place": "MOCK"},
}


async def test_a_read_its_source_refused_fails_the_run_with_no_retry(postgres: PostgresUrls):
    """W16d item 7, as in run_01M92EHNAF9SWTFG731THEV85S: Jira answered 400 to the block's query,
    so our platform refused the read and the block stopped. A retry asks the same and is refused
    the same way, so the run can't be retried."""
    async with open_harness(postgres) as h:
        r = reports_for(h, FakeSources(refusing=JIRA_REFUSED))
        r.started("101")
        assert await r.call("101", JIRA_READ, "Read stale open tickets") == Refused(
            422, JIRA_REFUSED
        )
        reported = await r.report(
            node="Read stale open tickets", message=JIRA_REFUSED, block=OUR_JIRA_READ
        )
        assert isinstance(reported, FailedRun)
        failure = (await r.runs())[0].state
        assert isinstance(failure, Failed)
        assert failure.failure.message.startswith(
            "Stopped before it read anything. "
            "Jira refused to read MOCK in “Read stale open tickets”."
        )
        assert not failure.failure.retryable
        check = await h.orchestrator.check_retry(failure.run_id)
        assert isinstance(check, CannotRetry)
        assert check.next == "change"
        said = answers(failed_data(failure.stage, failure.failure), check=check)
        assert said.safe_to_retry == (
            "No. This kind of stop can’t be retried. Change the query or setting with Open in n8n."
        )
        assert (said.retry.possible, said.next) == (False, "change"), "Change it, never Retry"


async def test_a_stop_at_another_block_after_a_refused_read_can_still_be_retried(
    postgres: PostgresUrls,
):
    """Only the block whose read our platform refused stops for good."""
    async with open_harness(postgres) as h:
        r = reports_for(h, FakeSources(refusing=JIRA_REFUSED))
        r.started("101")
        await r.call("101", JIRA_READ, "Read stale open tickets")
        assert isinstance(await r.report(node="Compare"), FailedRun)
        failure = (await r.runs())[0].state
        assert isinstance(failure, Failed)
        assert failure.failure.retryable


async def test_a_read_whose_source_is_down_names_it_and_can_be_retried(postgres: PostgresUrls):
    """#554: the run page blamed our platform for a GitHub outage."""
    async with open_harness(postgres) as h:
        r = reports_for(h, FakeSources(down=True))
        r.started("101")
        answer = await r.call("101", READ, "Read release")
        assert isinstance(answer, TryLater)
        block = {"name": "Read release", "type": "CUSTOM.wabRead", "parameters": {}}
        reported = await r.report(node="Read release", message=answer.detail, block=block)
        assert isinstance(reported, FailedRun)
        failure = (await r.runs())[0].state
        assert isinstance(failure, Failed)
        assert failure.failure.message == (
            "Stopped before it read anything. GitHub didn’t answer, so “Read release” stopped. "
            "It may be down or busy, so a retry may work."
        )
        assert failure.failure.retryable


async def test_a_run_n8n_s_own_block_read_for_is_never_said_to_have_read_nothing(r: Reports):
    """#554: n8n's own GitHub block had read the releases, and a later step stopped."""
    r.started("101")
    await r.report(node="Is it full?", message="Wrong type.", may_have_read=True)
    state = (await r.runs())[0].state
    assert isinstance(state, Failed)
    assert state.failure.message == "“Is it full?” failed in n8n: Wrong type."


async def test_a_report_without_a_link_shows_the_run_that_stopped_before_reading(r: Reports):
    """The schedule fired, and Read could not reach our API, so no block ever called. n8n no
    longer reads it as running, so it is linked from n8n's record of its failure (#265)."""
    r.started("101")
    assert isinstance(await r.report(node="Read release", message="ECONNREFUSED"), FailedRun)
    assert await r.n8n.execution(N8nExecutionId("101")) is None, "n8n shows it failed"
    [run] = await r.runs()
    assert run.spec.trigger == "schedule"
    assert isinstance(run.state, Failed)
    assert run.state.failure.message == (
        "Stopped before it read anything. “Read release” failed in n8n: ECONNREFUSED."
    )
    assert await r.h.kinds(run.run_id) == ["run_created", "execution_linked", "run_failed"]


async def test_a_report_without_a_link_fails_the_pending_run_its_start_was_for(r: Reports):
    run_id = RunId("run_portal")
    pending = Pending(run_id, 1, None, NOW)
    async with r.h.db.transaction("orchestration") as uow:
        record = RunRecord(run_id, SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
        await Store().insert_run(uow, record, "portal:run-now")
        start = await CallBook().issue_start(uow, run_id, "run_now", WORKFLOW)
    r.started("101", "webhook", start.nonce)
    assert await r.report(node="Read release") == FailedRun(run_id)
    [run] = await r.runs()
    assert run.run_id == run_id and isinstance(run.state, Failed)


@pytest.mark.parametrize(
    ("node", "message"),
    [
        ("Ask an Approver", "Check passed up to the approval step."),
        ("Make the approved changes", "Check passed. It would make 1 change."),
    ],
)
async def test_a_report_for_a_run_that_passed_its_test_up_to_the_yes_changes_nothing(
    r: Reports, node: str, message: str
):
    """E2b's review: a test run ends with a 409 at the gate, so its execution ends in an error and
    the error workflow reports it. Make the approved changes stops a test run's execution the same
    way once it passed (DG7 safety review, minor 3)."""
    run_id = await r.test_run_at_the_gate()
    result = await r.report(node=node, message=message)
    assert isinstance(result, LeftAsIs)
    assert await r.state() == Succeeded(run_id, Outcome.TEST_PASSED, ())


async def acting_with_a_write(r: Reports, in_flight: bool) -> RunState:
    """The run took its yes in execution 101, whose Make the approved changes has called."""
    r.started("101")
    await r.call("101", READ, "Read release")
    [run] = await r.runs()
    acting = Acting(
        run.run_id,
        ProposalId("prp_1"),
        ByApproval(ApprovalId("apr_1")),
        1,
        N8nExecutionId("101"),
        NOW,
    )
    answer = None if in_flight else json({"made": 1, "of": 2})
    async with r.h.db.transaction("orchestration") as uow:
        await Store().save_run(uow, run, acting)
        await uow.conn.execute(
            "INSERT INTO orchestration.node_calls (execution_id, node_name, run_id, kind, "
            "content_hash, attempts, outcome, call_id, claimed_at, answer, answered_at) "
            "VALUES ('101', 'Make the approved changes', %s, 'write', 'h', 1, %s, 'c_w', %s, "
            "%s, %s)",
            (
                run.run_id,
                "working" if in_flight else "answered",
                NOW,
                answer,
                None if in_flight else NOW,
            ),
        )
    return acting


async def test_a_report_during_a_live_write_leaves_the_run_to_the_writes_outcome(r: Reports):
    """The run never reads failed and retryable while its changes are being made."""
    acting = await acting_with_a_write(r, in_flight=True)
    assert isinstance(await r.report(node="Make the approved changes"), LeftAsIs)
    assert await r.state() == acting


async def test_a_report_for_an_acting_run_with_no_write_in_flight_fails_it(r: Reports):
    await acting_with_a_write(r, in_flight=False)
    assert isinstance(await r.report(node="Make the approved changes"), FailedRun)
    state = await r.state()
    assert isinstance(state, Failed) and state.stage is Stage.ACTING


async def test_a_report_for_a_run_that_succeeded_changes_nothing(r: Reports):
    r.started("101")
    await r.call("101", READ, "Read release")
    await r.call("101", ASK, "Ask for a yes")
    [run] = await r.runs()
    assert run.state == Succeeded(run.run_id, Outcome.NOTHING_TO_WRITE, ())
    assert isinstance(await r.report(node="Nothing to change"), LeftAsIs)
    assert await r.state() == run.state


async def test_a_repeated_report_leaves_the_first_failure(r: Reports):
    r.started("101")
    await r.call("101", READ, "Read release")
    await r.report()
    first = await r.state()
    assert isinstance(await r.report(message="Something else"), LeftAsIs)
    assert await r.state() == first


async def test_a_report_for_a_workflow_that_is_not_ours_makes_no_run(r: Reports):
    """Refused plainly, by n8n's record of the failure, and never asked for again (#265)."""
    r.n8n.executions["101"] = ExecutionFacts("wf_theirs", "trigger", None, None, "v1")
    assert await r.report() == LeftAsIs(NOT_OURS.detail)
    assert await r.runs() == []


async def test_a_report_n8n_cannot_be_read_for_is_asked_again_and_fails_the_run_then(
    r: Reports,
):
    """A failure no block linked is found by no sweep, so a brief n8n error must leave the block
    to send the report again, never answer "n8n does not say this execution failed"."""
    r.started("101")
    r.failures.unread.add("101")
    assert isinstance(await r.report(), TryLater)
    assert await r.runs() == []
    r.failures.unread.clear()
    assert isinstance(await r.report(), FailedRun)
    assert isinstance(await r.state(), Failed)


async def test_a_report_takes_the_block_and_its_words_from_n8n_never_from_the_body(r: Reports):
    """The body's block and words never reach the run: only n8n's own record does."""
    r.started("101")
    await r.call("101", READ, "Read release")
    await r.report(node="Read release", message="GitHub had a problem")
    state = await r.state()
    assert isinstance(state, Failed)
    assert state.failure.message == "“Read release” failed in n8n: GitHub had a problem."


@pytest.mark.parametrize(
    "reporter_workflow",
    [WORKFLOW, "wf_someone_elses", ""],
    ids=["a-workflow-of-ours", "another-workflow", "n8n-not-read-yet"],
)
async def test_a_report_from_anything_but_our_error_workflow_is_refused(
    r: Reports, reporter_workflow: str
):
    """The node key alone is not enough to fail a run: the reporter must be our error workflow."""
    r.started("101")
    await r.call("101", READ, "Read release")
    r.errored("101")
    r.n8n.executions[REPORTER] = ExecutionFacts(reporter_workflow, "error", None, None, None)
    before = await r.state()
    assert await r.calls.report(REPORTER, N8nExecutionId("101")) == NOT_OUR_ERROR_WORKFLOW
    assert await r.state() == before


async def test_a_report_is_refused_while_our_error_workflow_is_not_known(r: Reports):
    """Until n8n's records are read (E3, E4), no report is trusted."""
    r.started("101")
    await r.call("101", READ, "Read release")
    r.failures.error_workflow = None
    r.errored("101")
    r.n8n.executions[REPORTER] = ExecutionFacts("", "", None, None, None)
    before = await r.state()
    assert await r.calls.report(REPORTER, N8nExecutionId("101")) == NOT_OUR_ERROR_WORKFLOW
    assert await r.state() == before


async def test_a_report_for_an_execution_n8n_does_not_say_failed_is_refused(r: Reports):
    r.started("101")
    await r.call("101", READ, "Read release")
    r.n8n.executions[REPORTER] = ExecutionFacts(ERROR_WORKFLOW, "error", None, None, None)
    before = await r.state()
    assert await r.calls.report(REPORTER, N8nExecutionId("101")) == NOT_FAILED
    assert await r.state() == before


async def test_a_platform_with_no_failure_reads_refuses_every_report(r: Reports):
    r.calls = NodeCalls(
        r.h.db,
        r.h.log,
        r.h.agent,
        mint,
        NodeCatalog(r.workflows, FakeSources(), [JIRA]),
        r.workflows,
        r.n8n,
        FakeSources(),
        {},
    )
    r.started("101")
    await r.call("101", READ, "Read release")
    before = await r.state()
    assert await r.report() == NOT_OUR_ERROR_WORKFLOW
    assert await r.state() == before


@pytest.mark.parametrize("now", ["pending", "acting"])
async def test_a_failure_of_an_earlier_attempt_never_fails_the_next_one(r: Reports, now: str):
    """Once 101's run moved on to an attempt nobody carries yet, a late failure of 101, from a
    report or the sweep, leaves it alone."""
    r.started("101")
    await r.call("101", READ, "Read release")
    [run] = await r.runs()
    next_attempt: RunState = (
        Pending(run.run_id, 2, None, NOW)
        if now == "pending"
        else Acting(run.run_id, ProposalId("prp_1"), ByApproval(ApprovalId("apr_1")), 1, None, NOW)
    )
    async with r.h.db.transaction("orchestration") as uow:
        await Store().save_run(uow, run, next_attempt)
    assert isinstance(await r.report(), LeftAsIs)
    assert await r.calls.sweep() == []
    assert await r.state() == next_attempt


async def test_the_sweep_fails_an_open_run_from_its_error_execution(r: Reports):
    """The fallback for a workflow held in a member's project and a failing run by hand, which
    reach no error workflow."""
    r.started("101")
    await r.call("101", READ, "Read release")
    r.errored("99")
    r.errored("101", "Read release", "GitHub did not answer")
    [run] = await r.runs()
    assert await r.calls.sweep() == [run.run_id]
    state = await r.state()
    assert isinstance(state, Failed)
    assert state.failure.message == "“Read release” failed in n8n: GitHub did not answer."
    assert r.failures.read == ["101"]
    assert await r.calls.sweep() == []


async def test_the_sweep_closes_a_run_whose_execution_ended_without_asking_for_a_yes(r: Reports):
    """A Tell-only workflow, or a branch that ended at Nothing to change: n8n ran to its end, and
    nothing waits for a change, so the run never times out (ENGINE-PLAN 2.3)."""
    r.started("101")
    await r.call("101", READ, "Read release")
    [run] = await r.runs()
    assert await r.calls.sweep() == [], "n8n still runs it"
    r.failures.finished.add("101")
    assert await r.calls.sweep() == [run.run_id]
    assert await r.state() == Succeeded(run.run_id, Outcome.NOTHING_TO_WRITE, ())
    assert (await r.h.kinds(run.run_id))[-1] == "run_succeeded"
    assert await r.calls.sweep() == []


NO_TAG = MissingField("Is it stable", "prerelease", "Fetch releases")
NO_TAG_WORDS = (
    "In “Is it stable”, the field “prerelease” is missing from what “Fetch releases” passed on."
)


async def test_a_run_that_ended_after_a_field_was_missing_failed_and_never_reads_succeeded(
    r: Reports,
):
    """A condition on a field its data no longer has takes a branch nobody meant, and the run
    read "There was nothing to change."."""
    r.started("101")
    await r.call("101", READ, "Read release")
    [run] = await r.runs()
    r.failures.finished.add("101")
    r.failures.missing["101"] = (NO_TAG,)

    assert await r.calls.sweep() == [run.run_id]
    state = await r.state()
    assert isinstance(state, Failed)
    failure = state.failure
    assert (failure.message, failure.block) == (NO_TAG_WORDS, "Is it stable")
    assert not failure.retryable, "a retry holds the same data"
    assert (await r.h.kinds(run.run_id))[-1] == "run_failed"
    assert await r.calls.sweep() == []


async def test_a_run_that_ended_after_a_field_was_missing_says_what_may_have_changed(r: Reports):
    r.started("101")
    await r.call("101", READ, "Read release")
    r.failures.finished.add("101")
    r.failures.missing["101"] = (NO_TAG,)
    r.failures.changed["101"] = ("Create an issue",)

    await r.calls.sweep()
    state = await r.state()
    assert isinstance(state, Failed)
    assert state.failure.message == (
        f"{NO_TAG_WORDS} “Create an issue” ran, and it may have changed data in another system."
    )


@pytest.mark.parametrize(
    ("ran", "after"),
    [
        (
            ("Create an issue",),
            " “Create an issue” ran, and it may have changed data in another system.",
        ),
        (
            None,
            " The platform can’t tell which steps ran, so it may have changed data in another "
            "system.",
        ),
        ((), ""),
    ],
)
async def test_a_stop_at_our_block_says_what_n8ns_own_blocks_ran_before_it(
    r: Reports, ran: tuple[str, ...] | None, after: str
):
    r.started("101")
    await r.call("101", READ, "Read release")
    facts = r.n8n.executions["101"]
    r.n8n.executions["101"] = replace(facts, missing=(NO_TAG,), changed=ran)
    await r.call("101", PROPOSE, "Propose a change")
    state = await r.state()
    assert isinstance(state, Failed)
    assert state.failure.message == NO_TAG_WORDS + after


async def test_a_test_run_s_stop_names_no_block_it_only_skipped(r: Reports):
    """n8n lists a pinned block as run, and it changed nothing."""
    await r.test_run()
    skipped = ("Create an issue",)
    facts = r.n8n.executions["101"]
    r.n8n.executions["101"] = replace(facts, missing=(NO_TAG,), changed=skipped)
    await r.call("101", PROPOSE, "Propose a change")
    state = await r.state()
    assert isinstance(state, Failed)
    assert state.failure.message == NO_TAG_WORDS


async def test_a_test_run_none_of_our_blocks_called_fails_on_a_missing_field(r: Reports):
    run_id = RunId("run_test")
    claimed = Pending(run_id, 1, N8nExecutionId("101"), NOW)
    own = replace(SPEC, n8n=N8nTarget(WORKFLOW, "hook-1"))
    record = RunRecord(run_id, own, SPEC.owner, NOW, NOW, 1, claimed, (), None)
    async with r.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
    r.failures.finished.add("101")
    r.failures.missing["101"] = (NO_TAG,)

    assert await r.calls.sweep() == [run_id]
    state = await r.state()
    assert isinstance(state, Failed) and state.failure.message == NO_TAG_WORDS


async def test_the_sweep_fails_a_test_run_whose_execution_failed_before_any_block_called(
    r: Reports,
):
    """A failing run by hand reaches no error workflow (P7 Q22), so our API watches the test
    run's execution by the id n8n answered the run with."""
    run_id = RunId("run_test")
    claimed = Pending(run_id, 1, N8nExecutionId("101"), NOW)
    own = replace(SPEC, n8n=N8nTarget(WORKFLOW, "hook-1"))
    record = RunRecord(run_id, own, SPEC.owner, NOW, NOW, 1, claimed, (), None)
    async with r.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
    r.errored("101", "Read release", "The node is not set up")
    assert await r.calls.sweep() == [run_id]
    state = await r.state()
    assert isinstance(state, Failed) and state.stage is Stage.PENDING
    assert state.failure.message == (
        "Stopped before it read anything. “Read release” failed in n8n: The node is not set up."
    )


async def test_the_sweep_passes_a_test_run_n8n_finished_before_any_block_called(r: Reports):
    """It reached no yes and wrote nothing, so it is not left to time out."""
    run_id = RunId("run_test")
    claimed = Pending(run_id, 1, N8nExecutionId("101"), NOW)
    own = replace(SPEC, n8n=N8nTarget(WORKFLOW, "hook-1"))
    record = RunRecord(run_id, own, SPEC.owner, NOW, NOW, 1, claimed, (), None)
    async with r.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
    r.failures.finished.add("101")
    assert await r.calls.sweep() == [run_id]
    assert await r.state() == Succeeded(run_id, Outcome.TEST_PASSED, ())
    assert await r.calls.sweep() == []


KEPT = Path(__file__).parent / "golden" / "n8n_executions"
N8N_BLOCKS = ("HTTP Request", "Code in JavaScript")


def pinned_test_run() -> dict[str, Any]:
    """n8n's own record of test run run_01M8ZRA1074BSRV4P4CDQWY21Z on the team lead's stack
    (execution 57, 4 Dec 2026), with its start nonce and resume token kept out. Its HTTP Request
    and Code in JavaScript show among the blocks n8n ran, each with its pinned output, "skipped in
    the test run", in place of what it does."""
    return loads((KEPT / "pinned_test_run.json").read_text())


def ran_for_real(record: dict[str, Any], *left_out: str) -> dict[str, Any]:
    """The same record as the deployed version's run on its schedule would leave it, with n8n's
    own blocks run for real, all but those left out, which n8n never reached."""
    live = deepcopy(record)
    live["mode"] = "trigger"
    ran = live["data"]["resultData"]["runData"]
    for name in N8N_BLOCKS:
        ran[name][0]["data"] = {"main": [[{"json": {"tag": "1.2.25"}, "pairedItem": {"item": 0}}]]}
    for name in left_out:
        del ran[name]
    return live


@dataclass
class FromN8n:
    """The sweep reading how each execution ended from n8n's own record, through n8n's API."""

    r: Reports
    server: N8nServer


@pytest.fixture
async def n(postgres: PostgresUrls) -> AsyncIterator[FromN8n]:
    async with open_harness(postgres) as h:
        n8n, workflows, server = FakeN8n(), FakeWorkflows(), N8nServer()
        calls = NodeCalls(
            h.db,
            h.log,
            h.agent,
            mint,
            NodeCatalog(workflows, FakeSources(), [JIRA]),
            workflows,
            n8n,
            FakeSources(),
            {},
            failures=failures_for(server),
        )
        # The sweep reads n8n's record through `server`; the fake failures go unused.
        yield FromN8n(Reports(h, n8n, workflows, FakeFailures(), calls), server)


async def ended_by_the_sweep(n: FromN8n, record: dict[str, Any]) -> tuple[RunState, Any]:
    """The live run of execution 57, linked by its first call, after the sweep read that n8n ran
    it to its end, as `record` says: its state and its last event."""
    n.r.started("57")
    await n.r.call("57", READ, "Read latest releases")
    [run] = await n.r.runs()
    n.server.executions["57"] = record
    assert await n.r.calls.sweep() == [run.run_id]
    events = await n.r.h.log.read_after(run.run_id, 0)
    return await n.r.state(), events[-1]


async def test_a_live_run_whose_n8n_blocks_ran_says_they_may_have_changed_data(n: FromN8n):
    """Walk 7, W9a open point 5: a deployed workflow whose own n8n blocks may change data in
    another system, with no Ask an Approver step, ran to its end, and every page said "Nothing to
    write" and "Done. Nothing was written.", which is untrue once they ran. The platform saw no
    write of its own, so it never claims one: it says those blocks ran and may have changed
    data, by their names."""
    state, ended = await ended_by_the_sweep(n, ran_for_real(pinned_test_run()))

    assert isinstance(state, Succeeded) and state.written == ()
    assert (state.outcome.value, ended.kind, ended.data.model_dump(), ended.summary) == (
        "may_have_changed",
        "run_succeeded",
        {"outcome": "may_have_changed", "blocks": list(N8N_BLOCKS)},
        "The run succeeded. “HTTP Request” and “Code in JavaScript” ran, and they may have "
        "changed data in another system.",
    )


async def test_a_live_run_names_only_the_n8n_blocks_n8n_reached(n: FromN8n):
    state, ended = await ended_by_the_sweep(
        n, ran_for_real(pinned_test_run(), "Code in JavaScript")
    )

    assert isinstance(state, Succeeded) and state.outcome.value == "may_have_changed"
    assert ended.summary == (
        "The run succeeded. “HTTP Request” ran, and it may have changed data in another system."
    )


async def test_a_live_run_whose_record_can_t_say_what_ran_never_reads_nothing_to_write(n: FromN8n):
    """n8n's record holds no workflow, so nobody can tell which of its blocks ran."""
    record = ran_for_real(pinned_test_run())
    del record["workflowData"]

    state, ended = await ended_by_the_sweep(n, record)

    assert isinstance(state, Succeeded) and state.outcome.value == "may_have_changed"
    assert (ended.data.model_dump(), ended.summary) == (
        {"outcome": "may_have_changed", "blocks": None},
        "The run succeeded. The platform can’t tell which steps ran, so it may have changed "
        "data in another system.",
    )


async def test_a_live_run_where_only_our_blocks_ran_still_had_nothing_to_change(n: FromN8n):
    record = ran_for_real(pinned_test_run(), *N8N_BLOCKS)

    state, ended = await ended_by_the_sweep(n, record)

    assert state == Succeeded(state.run_id, Outcome.NOTHING_TO_WRITE, ())
    assert ended.summary == "The run succeeded. There was nothing to change."


async def test_safety_a_test_run_whose_pinned_blocks_show_as_run_still_wrote_nothing(n: FromN8n):
    """P5. n8n lists a pinned block among those it ran, with its pinned output, as test run 57's
    own record shows. A test run ran none of them for real, so it still had nothing to change."""
    run_id = RunId("run_test")
    record = RunRecord(
        run_id, SPEC, SPEC.owner, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
    )
    async with n.r.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    n.r.started("57", "manual", start.nonce)
    await n.r.call("57", READ, "Read latest releases")
    n.server.executions["57"] = pinned_test_run()

    assert await n.r.calls.sweep() == [run_id]

    assert await n.r.state() == Succeeded(run_id, Outcome.NOTHING_TO_WRITE, ())
    [*_, ended] = await n.r.h.log.read_after(run_id, 0)
    assert (ended.kind, ended.summary) == (
        "run_succeeded",
        "The run succeeded. There was nothing to change.",
    )


PORTAL_RUN = RunId("run_portal")


async def run_now_waiting(r: Reports, run_id: RunId = PORTAL_RUN) -> tuple[RunId, str]:
    """A Run now whose signed start n8n took: the run waits for its execution."""
    own = replace(SPEC, n8n=N8nTarget(WORKFLOW, "hook-1"))
    pending = Pending(run_id, 1, None, NOW + timedelta(minutes=4))
    record = RunRecord(run_id, own, SPEC.owner, NOW, NOW, 1, pending, (), None)
    async with r.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, f"portal:run-now:{run_id}")
        start = await CallBook().issue_start(uow, run_id, "run_now", WORKFLOW)
    return run_id, start.nonce


def ran_with_no_call(
    r: Reports, nonce: str, version: str = "v1", started_at: datetime | None = None
) -> N8nExecutionId:
    """n8n ran execution 101 from the start, and no block of ours called: its Start from the
    Portal leads to none, as in a workflow built of n8n's own blocks whose start is not wired.
    `started_at`: when n8n's record says it started, by n8n's clock."""
    execution = N8nExecutionId("101")
    facts = ExecutionFacts(WORKFLOW, "webhook", None, nonce, version, started_at=started_at)
    r.failures.starts[nonce] = StartedExecution(execution, facts)
    return execution


async def used_by(r: Reports, nonce: str) -> N8nExecutionId | None:
    async with r.h.db.transaction("orchestration") as uow:
        start = await CallBook().start(uow, nonce)
    assert start is not None
    return start.used_by


async def test_the_sweep_links_a_run_now_no_block_called_and_ends_it_as_n8n_ended_it(r: Reports):
    """Walk 7, major 2: n8n ran "New workflow" in 36 ms, but no block of ours called, so nothing
    linked the execution, and the run waited 4 minutes and timed out as if n8n never came back.
    The sweep finds the execution by its start's nonce, links it as a first call would, and
    ends the run as n8n ended it."""
    run_id, nonce = await run_now_waiting(r)
    assert await r.calls.sweep() == [], "n8n has started nothing for it yet"
    assert isinstance(await r.state(), Pending)

    execution = ran_with_no_call(r, nonce)
    r.failures.finished.add(execution)

    assert await r.calls.sweep() == [run_id]
    assert await r.state() == Succeeded(run_id, Outcome.NOTHING_TO_WRITE, ())
    assert (await r.h.kinds(run_id))[-2:] == ["execution_linked", "run_succeeded"]
    assert await used_by(r, nonce) == execution, "its start is used, so nothing else takes it"
    assert await r.calls.sweep() == []
    assert r.failures.stops == [], "a run linked as it should be is never stopped"


async def test_the_sweep_fails_a_run_now_whose_execution_failed_before_any_block_of_ours(
    r: Reports,
):
    run_id, nonce = await run_now_waiting(r)
    execution = ran_with_no_call(r, nonce)
    r.errored(execution, "Code in JavaScript", "Cannot read properties of undefined")

    assert await r.calls.sweep() == [run_id]
    state = await r.state()
    assert isinstance(state, Failed)
    assert state.failure.message.endswith(
        "“Code in JavaScript” failed in n8n: Cannot read properties of undefined."
    )


async def test_safety_a_run_now_of_a_version_with_no_record_no_block_called_never_reads_passed(
    r: Reports,
):
    """P1. No first call checked the version n8n ran, so the link checks it, as that call would
    have: a version no record makes deployed fails its run with the check's words, never a run
    that succeeded."""
    run_id, nonce = await run_now_waiting(r)
    execution = ran_with_no_call(r, nonce, version="v-edited-in-n8n")
    r.failures.finished.add(execution)

    assert await r.calls.sweep() == [run_id]
    state = await r.state()
    assert isinstance(state, Failed)
    assert (state.failure.reason, state.failure.message, state.failure.retryable) == (
        FailureReason.SAFETY_DENIED,
        VERSION_NOT_DEPLOYED,
        False,
    )
    assert await r.calls.sweep() == []
    assert await r.state() == state


async def test_safety_the_sweep_stops_in_n8n_an_execution_it_refused_until_n8n_stops_it(
    r: Reports, caplog: pytest.LogCaptureFixture
):
    """P1, the Fable review of W9b, finding 1. Someone published a version no record names after
    the check before the start, and n8n took the start with it, so it runs there and waits before
    it sends anything. The link refuses it, and with no block of ours nothing else would end it,
    so n8n is asked to stop it, at each sweep until n8n says it did, and never after."""
    run_id, nonce = await run_now_waiting(r)
    execution = ran_with_no_call(r, nonce, version="v-published-meanwhile")
    r.failures.running.add(execution)
    r.failures.cannot_stop.add(execution)

    assert await r.calls.sweep() == [run_id]
    failed = await r.state()
    assert isinstance(failed, Failed) and failed.failure.reason is FailureReason.SAFETY_DENIED
    assert r.failures.stops == [execution]
    assert execution in r.failures.running, "n8n could not be asked, so it still runs"

    r.failures.cannot_stop.clear()
    assert await r.calls.sweep() == []
    assert r.failures.stops == [execution, execution]
    assert execution not in r.failures.running
    assert f"stopped n8n execution {execution} of {WORKFLOW}" in caplog.text

    assert await r.calls.sweep() == []
    assert r.failures.stops == [execution, execution], "never asked again once n8n stopped it"
    assert await r.state() == failed


@pytest.mark.parametrize(
    ("version", "ends"),
    [
        pytest.param("v1", "succeeded", id="the deployed version"),
        pytest.param("v-edited-in-n8n", "stopped, not deployed", id="a version no record names"),
    ],
)
async def test_a_start_n8n_took_in_time_is_linked_after_an_outage_past_its_expiry(
    r: Reports, version: str, ends: str
):
    """The Fable review of W9b, finding 2. n8n took the start a second after our API sent it,
    then its API could not be read for 5 minutes, past the start's 4. Whether a start came too
    late is when n8n's own record says it started, against the start's expiry, never when the
    platform links it, so the outage hides nothing from the version check."""
    run_id, nonce = await run_now_waiting(r)
    execution = ran_with_no_call(r, nonce, version, started_at=NOW + timedelta(seconds=1))
    r.failures.finished.add(execution)
    r.failures.n8n_down = True
    assert await r.calls.sweep() == []
    r.h.advance(timedelta(minutes=5))
    r.failures.n8n_down = False

    assert await r.calls.sweep() == [run_id]

    state = await r.state()
    if ends == "succeeded":
        assert state == Succeeded(run_id, Outcome.NOTHING_TO_WRITE, ())
    else:
        assert isinstance(state, Failed)
        assert (state.failure.reason, state.failure.message) == (
            FailureReason.SAFETY_DENIED,
            VERSION_NOT_DEPLOYED,
        )


async def test_safety_an_execution_whose_run_timed_out_in_an_outage_is_still_found_and_stopped(
    r: Reports,
):
    """Finding 2: the run gave up waiting while n8n's API could not be read, though n8n had taken
    its start and still holds the execution, a version no record names, waiting. The sweep still
    finds it, and the run no longer waits for it, so the link refuses it and n8n stops it, as a
    block of ours that called this late would stop it."""
    run_id, nonce = await run_now_waiting(r)
    execution = ran_with_no_call(r, nonce, "v-edited-in-n8n", started_at=NOW + timedelta(seconds=1))
    r.failures.running.add(execution)
    r.failures.n8n_down = True
    r.h.advance(timedelta(minutes=5))
    await r.h.orchestrator.tick()
    timed_out = await r.state()
    assert isinstance(timed_out, Failed) and timed_out.failure.reason is FailureReason.TIMED_OUT
    r.failures.n8n_down = False

    await r.calls.sweep()

    assert r.failures.stops == [execution]
    assert execution not in r.failures.running
    assert await used_by(r, nonce) == execution
    assert await r.state() == timed_out


@pytest.mark.parametrize(
    ("n8n_ahead", "in_time"),
    [
        pytest.param(timedelta(seconds=-110), True, id="n8n 110 s behind ours"),
        pytest.param(timedelta(0), True, id="the same time"),
        pytest.param(timedelta(seconds=230), True, id="n8n 230 s ahead, in time by its clock"),
        pytest.param(timedelta(seconds=250), False, id="n8n 250 s ahead, past the expiry"),
    ],
)
async def test_whether_a_start_came_in_time_is_n8n_s_start_time_whatever_the_clocks(
    r: Reports, n8n_ahead: timedelta, in_time: bool
):
    """Findings 2 and 7. n8n took the start 10 s after our API sent it, and its record says when
    by n8n's own clock. Start from the Portal takes a start only while n8n's clock runs at most
    120 s behind ours: ours live 240 s, and it refuses one that lives longer than its 300 s and
    60 s for clocks that differ (StartFromPortal.node.ts). So the sweep looks back that far, and
    finds every execution of a start n8n took. A start counts in time while n8n's clock says it
    started by the expiry. With n8n's clock ahead of ours that is earlier by ours, and a start n8n
    took past the expiry by its own clock is refused and stopped, never run unchecked. With it
    behind, a start counts in time for that much longer by ours, as long as n8n takes it."""
    run_id, nonce = await run_now_waiting(r)
    started_at = NOW + timedelta(seconds=10) + n8n_ahead
    execution = ran_with_no_call(r, nonce, started_at=started_at)
    r.failures.running.add(execution)

    await r.calls.sweep()

    state = await r.state()
    if in_time:
        assert isinstance(state, Working) and state.execution == execution
        assert r.failures.stops == []
    else:
        assert isinstance(state, Pending), "the run waits on until its own time runs out"
        assert r.failures.stops == [execution]
        assert await used_by(r, nonce) == execution, "so the sweep is done with the start"


async def test_a_start_n8n_never_took_is_looked_for_until_n8n_could_no_longer_take_it(r: Reports):
    """No execution is ever found for a start n8n never took, so the sweep stops looking for it
    once n8n, read after the last moment Start from the Portal could take it, holds none: 60 s
    past its expiry by a clock 120 s behind ours. Until n8n is read, it goes on looking."""
    _, nonce = await run_now_waiting(r)
    r.failures.n8n_down = True
    r.h.advance(timedelta(minutes=10))

    await r.calls.sweep()
    await r.calls.sweep()
    assert r.failures.looked_for == [nonce, nonce], "n8n could not be read, so it looks again"

    r.failures.n8n_down = False
    await r.calls.sweep()
    await r.calls.sweep()
    assert r.failures.looked_for == [nonce, nonce, nonce], "n8n held none, so it is done"


async def test_a_start_is_looked_for_while_n8n_could_still_take_it(r: Reports):
    _, nonce = await run_now_waiting(r)
    r.h.advance(timedelta(seconds=240 + 179))

    await r.calls.sweep()
    await r.calls.sweep()

    assert r.failures.looked_for == [nonce, nonce]


async def test_one_start_the_sweep_cannot_link_holds_up_no_other_run(
    r: Reports, caplog: pytest.LogCaptureFixture
):
    """The Fable review of W9b, finding 4. Something nobody foresaw goes wrong as the sweep looks
    for one start's execution. It counts against that start alone, and the other runs settle on
    the same sweep."""
    stuck, broken = await run_now_waiting(r, RunId("run_stuck"))
    run_id, nonce = await run_now_waiting(r)
    r.failures.broken.add(broken)
    execution = ran_with_no_call(r, nonce)
    r.failures.finished.add(execution)

    assert await r.calls.sweep() == [run_id]
    assert f"could not link the execution of start {broken} of run {stuck}, 1 sweeps" in caplog.text

    await r.calls.sweep()
    assert f"of run {stuck}, 2 sweeps in a row" in caplog.text
    states = {run.run_id: run.state for run in await r.runs()}
    assert isinstance(states[stuck], Pending), "its start is looked for again at the next sweep"
    assert states[run_id] == Succeeded(run_id, Outcome.NOTHING_TO_WRITE, ())


async def test_one_stop_that_breaks_holds_up_no_other_run(
    r: Reports, caplog: pytest.LogCaptureFixture
):
    """Finding 4, for the stops of finding 1: a stop that breaks is asked again at the next
    sweep, and the other runs settle on this one."""
    refused = N8nExecutionId("99")
    async with r.h.db.transaction("orchestration") as uow:
        await CallBook().owe_stop(uow, refused, WORKFLOW, VERSION_FAILED_CHECK)
    r.failures.broken.add(refused)
    run_id, nonce = await run_now_waiting(r)
    execution = ran_with_no_call(r, nonce)
    r.failures.finished.add(execution)

    assert await r.calls.sweep() == [run_id]
    assert f"could not stop n8n execution {refused} of {WORKFLOW}" in caplog.text
    await r.calls.sweep()
    assert r.failures.stops == [refused, refused]


async def test_a_first_call_after_the_sweep_linked_its_execution_joins_the_same_run(r: Reports):
    """n8n may still run the execution when the sweep links it. A block of ours that calls
    then joins that run, as it would have after its own first call."""
    run_id, nonce = await run_now_waiting(r)
    execution = ran_with_no_call(r, nonce)
    r.failures.running.add(execution)
    r.started(execution, "webhook", nonce)

    assert await r.calls.sweep() == []
    await r.call(execution, READ, "Read release")

    [run] = await r.runs()
    assert run.run_id == run_id
    assert isinstance(run.state, Working) and run.state.execution == execution


async def test_the_sweep_never_fails_a_run_that_finished(r: Reports):
    run_id = await r.test_run_at_the_gate()
    r.errored("101")
    assert await r.calls.sweep() == []
    assert await r.state() == Succeeded(run_id, Outcome.TEST_PASSED, ())
    assert r.failures.read == []


async def self_tests_seen(r: Reports) -> SelfTestsSeen:
    async with r.h.db.transaction("orchestration") as uow:
        return await SelfTests().seen(uow)


async def outbox_and_events(r: Reports) -> tuple[int, int]:
    """Everything a failed run would leave: a Teams card or a wake waiting to go, and an event
    for the run page, the troubleshooter and the live view."""
    async with r.h.db.transaction("orchestration") as uow:
        outbox = await (
            await uow.conn.execute("SELECT count(*) AS n FROM orchestration.outbox")
        ).fetchone()
    async with r.h.db.transaction("monitoring") as uow:
        events = await (
            await uow.conn.execute("SELECT count(*) AS n FROM monitoring.run_events")
        ).fetchone()
    assert outbox is not None and events is not None
    return outbox["n"], events["n"]


SELF_TEST_READ = ReadCall("github_releases", "self-test", None)


async def test_the_self_test_s_read_is_refused_on_purpose_and_kept_as_sent(r: Reports):
    r.n8n.executions["301"] = ExecutionFacts(SELF_TEST, "trigger", None, None, "v1")
    assert await r.call("301", SELF_TEST_READ, "Fail on purpose") == SELF_TEST_FAILS
    seen = await self_tests_seen(r)
    assert seen.last_arrived is None and seen.last_unreported is not None
    assert await r.runs() == []


async def test_a_self_test_s_report_is_kept_as_its_arrival_and_fails_no_run(r: Reports):
    """No failed run, so nothing for the Portal, the troubleshooter or the Approvers."""
    r.n8n.executions["301"] = ExecutionFacts(SELF_TEST, "trigger", None, None, "v1")
    await r.call("301", SELF_TEST_READ, "Fail on purpose")
    reported = await r.report(
        "301", node="Fail on purpose", message=SELF_TEST_FAILS.detail, workflow=SELF_TEST
    )
    assert reported == SelfTestArrived()
    first = await self_tests_seen(r)
    assert first.last_arrived is not None and first.last_unreported is None
    assert await r.runs() == []
    assert await outbox_and_events(r) == (0, 0)

    assert await r.report("301", workflow=SELF_TEST) == SelfTestArrived()
    assert await self_tests_seen(r) == first, "a repeated report keeps the first arrival"


async def test_a_self_test_whose_read_never_reached_us_still_arrives(r: Reports):
    """Our API was down when the schedule fired, and back by the time the report came."""
    assert await r.report("302", workflow=SELF_TEST) == SelfTestArrived()
    seen = await self_tests_seen(r)
    assert seen.last_arrived is not None and seen.last_unreported is None


@pytest.mark.parametrize("unreadable", [ERROR_WORKFLOW, SELF_TEST])
async def test_a_self_test_report_n8n_cannot_place_yet_is_asked_again_and_arrives(
    r: Reports, unreadable: str
):
    """A brief n8n error never turns a self-test into a report of nothing, which the block would
    not send again: the block is asked to send it again, and it arrives then."""
    r.failures.unreadable.add(unreadable)
    assert isinstance(await r.report("301", workflow=SELF_TEST), TryLater)
    assert await self_tests_seen(r) == SelfTestsSeen(None, None)
    r.failures.unreadable.clear()
    assert await r.report("301", workflow=SELF_TEST) == SelfTestArrived()
    assert (await self_tests_seen(r)).last_arrived is not None
    assert await r.runs() == []


async def test_the_self_test_s_read_n8n_cannot_place_yet_is_asked_again(r: Reports):
    r.n8n.executions["301"] = ExecutionFacts(SELF_TEST, "trigger", None, None, "v1")
    r.failures.unreadable.add(SELF_TEST)
    assert isinstance(await r.call("301", SELF_TEST_READ, "Fail on purpose"), TryLater)
    r.failures.unreadable.clear()
    assert await r.call("301", SELF_TEST_READ, "Fail on purpose") == SELF_TEST_FAILS


async def test_a_run_s_report_asks_n8n_only_where_the_error_workflow_is(r: Reports):
    """Where n8n holds the self-test matters only for the self-test's own failure."""
    r.started("101")
    await r.call("101", READ, "Read release")
    await r.report()
    assert r.failures.where_read == [ERROR_WORKFLOW]


async def test_a_report_is_a_self_test_only_by_n8n_s_record_of_its_workflow(r: Reports):
    r.failures.self_test = None
    r.n8n.executions["301"] = ExecutionFacts(SELF_TEST, "trigger", None, None, "v1")
    assert await r.call("301", SELF_TEST_READ, "Fail on purpose") == NOT_OURS
    assert isinstance(await r.report("301", workflow=SELF_TEST), LeftAsIs)
    assert await self_tests_seen(r) == SelfTestsSeen(None, None)


async def test_a_report_fails_a_run_of_the_shared_run_workflow_with_n8n_s_words(r: Reports):
    """Until E10 moves the last use case off the shared run workflow, its legs report through
    Report a failure too."""
    run_id = await start(r.h)
    await r.h.orchestrator.tick()
    assert await r.report("41", node="Run agents", message="ECONNREFUSED") == FailedRun(run_id)
    state = await r.h.state(run_id)
    assert isinstance(state, Failed)
    assert state.failure.reason is FailureReason.WORKFLOW_NODE_ERROR
    assert state.failure.message == "“Run agents” failed in n8n: ECONNREFUSED."
    assert isinstance(await r.report("41"), LeftAsIs), "a run that failed stays as it failed"
    assert await r.h.state(run_id) == state


async def test_a_failed_write_is_retried_as_acting_and_makes_one_ticket(r: Reports):
    h = r.h
    run_id, _, approval_id = await work_leg_to_approval(h)
    detail = await h.orchestrator.get_approval(approval_id, BOB)
    assert detail is not None
    await h.orchestrator.decide(approval_id, BOB, 0, Verdict.APPROVE, detail.request.digest)
    await h.orchestrator.tick()
    assert await r.report("42", node="Do write action", message="timed out") == FailedRun(run_id)
    failed = await h.state(run_id)
    assert isinstance(failed, Failed)
    assert await h.orchestrator.retry(run_id, ALICE) == Retried("acting")
    acting = await h.state(run_id)
    assert isinstance(acting, Acting) and acting.attempt == 2
    h.advance(timedelta(seconds=3))
    await h.orchestrator.tick()
    assert h.engine.legs[-1][1] is Leg.ACT
    reply = await h.orchestrator.on_step(run_id, WRITE_ACTION, N8nExecutionId("43"))
    assert reply.outcome == "written"
    assert [t.key for t in await h.jira.tickets()] == ["MOCK-1"]
    kinds = await h.kinds(run_id)
    assert kinds.count("approval_decided") == 1 and kinds[-1] == "run_succeeded"


REPORT = {
    "execution_id": "900",
    "workflow_id": "wf_errors",
    "node_name": "Report a failure",
    "mode": "error",
    "failed_execution_id": "101",
    "failed_mode": "trigger",
    "retry_of": None,
    "last_node_executed": "Compare",
    "error_message": "The agent is down",
    "failed_workflow_id": "wf_7",
    "failed_workflow_name": "Release check",
}


@pytest.mark.parametrize(
    ("result", "status", "answer"),
    [
        (
            FailedRun(RunId("run_1")),
            200,
            {"status": "failed", "run_id": "run_1", "detail": "The run failed."},
        ),
        (LeftAsIs("The run is succeeded."), 200, {"status": "left_as_is", "run_id": None}),
        (SelfTestArrived(), 200, {"status": "self_test", "run_id": None}),
        (TryLater("n8n has no record of this execution yet."), 503, {"retryable": True}),
        (NOT_OUR_ERROR_WORKFLOW, 403, {"detail": NOT_OUR_ERROR_WORKFLOW.detail}),
        (NOT_FAILED, 409, {"detail": NOT_FAILED.detail}),
    ],
    ids=["failed", "left-as-is", "self-test", "try-later", "not-our-error-workflow", "not-failed"],
)
def test_the_failure_route_maps_the_error_triggers_item(
    result: FailureResult, status: int, answer: dict[str, Any]
):
    calls = FakeNodeCalls(failure=result)
    app = app_with(env=NODE_KEY_ENV, node_calls=calls)
    response = TestClient(app).post("/internal/v1/n8n/failures", headers=NODE_KEY, json=REPORT)
    assert response.status_code == status
    assert answer.items() <= response.json().items()
    declared_status(app, "POST", "/internal/v1/n8n/failures", response)
    assert calls.reports == [(REPORTER, N8nExecutionId("101"))], "only ids, never the words"


def test_the_failure_route_takes_reports_only_with_the_node_key():
    calls = FakeNodeCalls()
    client = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls))
    assert client.post("/internal/v1/n8n/failures", json=REPORT).status_code == 401
    assert calls.reports == []


def test_the_reports_words_are_dropped_at_the_route_and_never_checked_or_passed_on():
    calls = FakeNodeCalls()
    client = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls))
    body = {**REPORT, "error_message": "x" * 10_000, "last_node_executed": "Anything"}
    response = client.post("/internal/v1/n8n/failures", headers=NODE_KEY, json=body)
    assert response.status_code == 200
    assert calls.reports == [(REPORTER, N8nExecutionId("101"))]


def test_a_report_with_no_failed_execution_changes_nothing():
    calls = FakeNodeCalls()
    client = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls))
    body = {**REPORT, "failed_execution_id": None}
    response = client.post("/internal/v1/n8n/failures", headers=NODE_KEY, json=body)
    assert response.json()["status"] == "left_as_is"
    assert calls.reports == []
