"""Make the approved changes (ENGINE-PLAN 2.3.8, 2.3.11 and 2.3.13): the write at the moment it
is made, checked against our records alone, through our API and a fake n8n at the HTTP edge."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from typing import Any, cast

import httpx
import psycopg
import pytest

from platform_api.builder.deploys import HeldNow
from platform_api.builder.n8n_facts import BuilderWorkflowFacts
from platform_api.db import json
from platform_api.orchestration.approvals import Decision, Ended, Refusal, Verdict
from platform_api.orchestration.dispatch import N8nWaker
from platform_api.orchestration.jira import PRACTICE_SITE
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import (
    ANOTHER_EXECUTION,
    DENIED,
    NO_YES,
    NOT_DEPLOYED_VERSION,
    NOT_THE_RUNNING_BLOCK,
    TEST_RUN_WRITES_NOTHING,
    AskCall,
    Deployed,
    ExecutionFacts,
    NodeCatalog,
    NothingToChange,
    Refused,
    WouldMake,
    WriteAnswer,
    WriteCall,
)
from platform_api.orchestration.runs import (
    NO_ANSWER,
    Acting,
    AwaitingApproval,
    Expired,
    Failed,
    FailureReason,
    Lost,
    Outcome,
    Pending,
    Rejected,
    Succeeded,
)
from platform_api.orchestration.service import Decided, DecisionRefused, Orchestrator
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.write_actions import (
    DenyReason,
    WriteAction,
    WriteGateway,
    WriteKey,
)
from platform_api.shared import ApprovalId, N8nExecutionId, RunId
from tests.conftest import PostgresUrls
from tests.practice import PracticeKit
from tests.support import ALICE, BOB, NOW, SPEC
from tests.test_n8n_calls import JIRA, SAFE_BY_ALICE, WORKFLOW, FakeN8n, FakeSources
from tests.test_n8n_wait import (
    ERIN,
    N8N,
    NODE_KEY,
    PROPOSE,
    READ,
    TWO_STEPS,
    TWO_WORKING_DAYS_LATER,
    FakeLanding,
    FakeN8nWaits,
    SpecWorkflows,
    Wait,
    resume_url,
)
from tests.test_orchestrator import PUBLIC_BASE_URL, mint, open_harness

pytestmark = pytest.mark.anyio

MAKE = "Make the approved changes"


class Flaky:
    """The practice Jira, which fails each title in `down` while it is there."""

    name = "jira"
    operations = PracticeKit.operations
    site = PRACTICE_SITE

    def __init__(self, jira: PracticeKit) -> None:
        self.jira = jira
        self.down: set[str] = set()

    async def execute(self, action: WriteAction, key: WriteKey) -> str:
        if action.fields["title"] in self.down:
            raise RuntimeError("Jira is down")
        return await self.jira.execute(action, key)

    def link(self, reference: str) -> str:
        return self.jira.link(reference)


class Writes(Wait):
    flaky: Flaky
    nudged: list[int]
    """Each time the node calls woke the orchestrator to send what they put in its outbox."""

    async def write(self, execution: str = "101", node: str = MAKE) -> object:
        return await self.call(execution, WriteCall(), node)

    async def acting(self, execution: str = "101") -> RunRecord:
        """A run asked, said yes to, and woken in n8n, ready to make its change."""
        await self.ask(execution)
        await self.decide(BOB)
        await self.tick()
        run = await self.run_of(execution)
        assert isinstance(run.state, Acting)
        return run

    async def run_of(self, execution: str) -> RunRecord:
        [row] = await self.rows(
            "SELECT run_id FROM orchestration.executions WHERE execution_id = %s", execution
        )
        async with self.h.db.transaction("orchestration") as uow:
            record = await Store().load_run(uow, RunId(row["run_id"]))
        assert record is not None
        return record

    async def approval_of(self, execution: str) -> ApprovalId:
        run = await self.run_of(execution)
        [row] = await self.rows(
            "SELECT approval_id FROM orchestration.approval_requests WHERE run_id = %s",
            run.run_id,
        )
        return ApprovalId(row["approval_id"])

    async def tickets(self) -> list[str]:
        return [ticket.key for ticket in await self.h.jira.tickets()]

    def retried(self, execution: str, of: str) -> None:
        self.n8n.executions[execution] = ExecutionFacts(
            WORKFLOW, "retry", N8nExecutionId(of), None, None
        )


@pytest.fixture
async def w(postgres: PostgresUrls) -> AsyncIterator[Writes]:
    async with open_writes(postgres) as writes:
        yield writes


@asynccontextmanager
async def open_writes(postgres: PostgresUrls) -> AsyncIterator[Writes]:
    async with open_harness(postgres) as h:
        box = KeyBox("test-settings-key")
        n8n, workflows, sources = FakeN8n(), SpecWorkflows(), FakeSources()
        flaky = Flaky(h.jira)
        gateway = WriteGateway(h.db, [flaky], poll=0.05)
        nudged: list[int] = []
        calls = NodeCalls(
            h.db,
            h.log,
            h.agent,
            mint,
            NodeCatalog(workflows, sources, [JIRA]),
            workflows,
            n8n,
            sources,
            {"jira": PRACTICE_SITE},
            box=box,
            gateway=gateway,
            nudge=lambda: nudged.append(1),
        )
        waits = FakeN8nWaits()
        client = httpx.AsyncClient(transport=httpx.MockTransport(waits.handle))
        orchestrator = Orchestrator(
            h.db,
            h.log,
            h.engine,
            h.teams,
            h.agent,
            gateway,
            mint,
            public_base_url=PUBLIC_BASE_URL,
            waker=N8nWaker(N8N, NODE_KEY, box, client),
        )
        writes = Writes(h, n8n, workflows, calls, waits, orchestrator, FakeLanding())
        writes.flaky = flaky
        writes.nudged = nudged
        yield writes


async def test_a_yes_n8n_took_makes_the_approved_change_once(w: Writes):
    run = await w.acting()
    answer = await w.write()
    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)
    [change] = answer.results
    assert (change.change, change.status, change.reference) == (
        "Create Jira ticket in MOCK: Upgrade LangGraph",
        "made",
        "MOCK-1",
    )
    assert await w.write() == answer, "n8n's retryOnFail gets the first answer"
    done = await w.run()
    assert isinstance(done.state, Succeeded) and done.state.outcome is Outcome.WRITTEN
    assert [d.external_reference for d in done.state.written] == ["MOCK-1"]
    assert (await w.h.kinds(run.run_id))[-2:] == ["write_action_done", "run_succeeded"]
    assert await w.tickets() == ["MOCK-1"]


async def test_safety_two_make_blocks_after_one_yes_write_once(w: Writes):
    await w.acting()
    first = await w.write(node="Create ticket")
    second = await w.write(node="Create ticket again")
    assert isinstance(second, WriteAnswer) and (second.made, second.of) == (1, 1)
    assert isinstance(first, WriteAnswer) and second.results[0].reference == "MOCK-1"
    assert await w.tickets() == ["MOCK-1"]


async def test_safety_a_write_before_any_yes_stops_the_run_and_writes_nothing(w: Writes):
    """A version whose Ask for a yes was deleted or moved (ENGINE-PLAN 2.3.11)."""
    w.started("101")
    await w.call("101", READ, "Read release")
    await w.call("101", PROPOSE, "Propose a change")
    assert await w.write() == NO_YES
    assert await w.write() == NO_YES, "a repeat gets the same refusal"
    run = await w.run()
    assert isinstance(run.state, Failed)
    assert (run.state.failure.reason, run.state.failure.retryable) == (
        FailureReason.SAFETY_DENIED,
        False,
    )
    assert await w.tickets() == []


async def test_safety_a_write_while_the_request_is_open_writes_nothing(w: Writes):
    """Something woke the execution without our yes. The run still waits for the real one."""
    await w.ask()
    assert await w.write() == NO_YES
    assert isinstance((await w.run()).state, AwaitingApproval)
    assert await w.tickets() == []


async def test_safety_the_access_review_writes_only_after_two_approvers_in_turn(w: Writes):
    w.workflows.spec = replace(SPEC, approval_policy=TWO_STEPS)
    await w.ask()
    await w.decide(BOB, step=0)
    assert await w.write(node="Too early") == NO_YES
    assert isinstance((await w.run()).state, AwaitingApproval)
    await w.decide(ERIN, step=1)
    await w.tick()
    answer = await w.write()
    assert isinstance(answer, WriteAnswer) and answer.made == 1
    assert await w.tickets() == ["MOCK-1"]


async def test_safety_a_partys_yes_found_at_the_write_never_writes(w: Writes):
    """The gateway reads the decisions again at the moment of writing, so a record changed
    after the wake, here to the owner's own yes, writes nothing."""
    w.workflows.spec = replace(SPEC, approval_policy=TWO_STEPS)
    await w.ask()
    await w.decide(BOB, step=0)
    await w.decide(ERIN, step=1)
    await w.tick()
    assert isinstance((await w.run()).state, Acting)
    async with w.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.approval_decisions SET decided_by = %s WHERE step_index = 1",
            (SPEC.owner,),
        )
    words = DENIED[DenyReason.INVALID_DECISIONS]
    assert await w.write() == Refused(403, words)
    run = await w.run()
    assert isinstance(run.state, Failed) and run.state.failure.message == words
    assert (await w.h.kinds(run.run_id))[-2:] == ["write_action_denied", "run_failed"]
    assert await w.tickets() == []


async def test_safety_a_declined_request_never_writes(w: Writes):
    await w.ask()
    await w.decide(BOB, Verdict.DECLINE)
    assert isinstance((await w.run()).state, Rejected)
    assert await w.write() == Refused(403, "An Approver said no. Nothing was written.")
    assert await w.tickets() == []


async def test_safety_a_cancelled_request_never_writes_though_its_yes_was_recorded(w: Writes):
    await w.ask()
    w.waits.answer = "down"
    await w.decide(BOB)
    async with w.h.db.transaction("orchestration") as uow:
        await Store().end_request(uow, await w.approval_id(), Ended.CANCELLED)
    assert await w.write() == NO_YES
    assert isinstance((await w.run()).state, AwaitingApproval)
    assert await w.tickets() == []


async def test_safety_an_expired_request_never_writes(w: Writes):
    await w.ask()
    await w.tick(TWO_WORKING_DAYS_LATER - NOW)
    assert isinstance((await w.run()).state, Expired)
    assert await w.write() == Refused(403, NO_ANSWER)
    assert await w.tickets() == []


@pytest.mark.parametrize("step", [0, 1])
async def test_safety_a_yes_after_the_expiry_is_refused_and_recorded_nowhere(w: Writes, step: int):
    """The tick ends a request a few seconds after its expiry. A yes in between is refused, so
    a late first yes never sends the second Approver a request that has already run out."""
    w.workflows.spec = replace(SPEC, approval_policy=TWO_STEPS)
    await w.ask()
    if step == 1:
        assert isinstance(await w.decide(BOB, step=0), Decided)
    w.h.clock["now"] = TWO_WORKING_DAYS_LATER
    late = ERIN if step == 1 else BOB
    assert await w.decide(late, step=step) == DecisionRefused(Refusal.NOT_OPEN)
    decided = await w.rows("SELECT step_index FROM orchestration.approval_decisions")
    assert decided == ([{"step_index": 0}] if step == 1 else [])
    await w.tick()
    assert isinstance((await w.run()).state, Expired)
    await w.tick()
    assert w.waits.decisions == ["no_answer"]
    assert await w.tickets() == []


async def test_safety_a_late_yes_found_in_the_records_never_writes(w: Writes):
    """Defence in depth: a yes the records hold from after the expiry, however it got there,
    is refused at the write."""
    await w.ask()
    approval_id = await w.approval_id()
    w.h.clock["now"] = TWO_WORKING_DAYS_LATER + timedelta(seconds=1)
    async with w.h.db.transaction("orchestration") as uow:
        request = await Store().load_approval(uow, approval_id)
        assert request is not None
        yes = Decision(approval_id, 0, BOB.user_id, Verdict.APPROVE, request.digest, uow.now)
        await Store().insert_decision(uow, yes)
    words = DENIED[DenyReason.EXPIRED]
    assert await w.write() == Refused(403, words)
    run = await w.run()
    assert isinstance(run.state, Failed) and run.state.failure.reason is FailureReason.SAFETY_DENIED
    assert await w.tickets() == []


async def test_safety_a_test_run_never_writes_even_with_a_yes_on_record(w: Writes):
    run = await w.acting()
    async with w.h.db.transaction("orchestration") as uow:
        await CallBook().issue_start(uow, run.run_id, "test", WORKFLOW)
    assert await w.write() == TEST_RUN_WRITES_NOTHING
    failed = await w.run()
    assert isinstance(failed.state, Failed)
    assert failed.state.failure.message == TEST_RUN_WRITES_NOTHING.detail
    assert await w.tickets() == []


async def test_a_test_run_that_stopped_at_the_gate_refuses_a_write(w: Writes):
    run_id = RunId("run_test")
    pending = Pending(run_id, 1, None, NOW)
    record = RunRecord(run_id, SPEC, BOB.user_id, NOW, NOW, 1, pending, (), None)
    async with w.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    w.started("101", "manual", start.nonce)
    await w.ask()
    assert await w.write() == TEST_RUN_WRITES_NOTHING
    assert await w.tickets() == []


async def test_safety_a_subject_an_earlier_run_made_is_left_out_before_anyone_is_asked(
    w: Writes,
):
    first = await w.acting("101")
    await w.write("101")
    w.started("102")
    await w.call("102", READ, "Read release")
    await w.call("102", PROPOSE, "Propose a change")
    answer = await w.call("102", AskCall(resume_url("102")), "Ask for a yes")
    assert answer == NothingToChange()
    second = await w.run_of("102")
    assert isinstance(second.state, Succeeded)
    assert second.state.outcome is Outcome.NOTHING_TO_WRITE
    events = await w.h.log.read_after(second.run_id, 0)
    assert events[-1].summary == (
        "The run succeeded. There was nothing to change. Left out, already made in run "
        f"{first.run_id}: Create Jira ticket in MOCK: Upgrade LangGraph."
    )
    assert len(await w.rows("SELECT 1 FROM orchestration.approval_requests")) == 1
    assert await w.tickets() == ["MOCK-1"]


async def test_safety_a_subject_made_while_a_later_run_waited_is_skipped_at_its_write(
    w: Writes,
):
    first = await w.acting("101")
    w.started("102")
    await w.call("102", READ, "Read release")
    await w.call("102", PROPOSE, "Propose a change")
    await w.call("102", AskCall(resume_url("102")), "Ask for a yes")
    approval = await w.approval_of("102")
    async with w.h.db.transaction("orchestration") as uow:
        request = await Store().load_approval(uow, approval)
    assert request is not None
    await w.orchestrator.decide(approval, ERIN, 0, Verdict.APPROVE, request.digest)
    await w.tick()
    assert isinstance((await w.run_of("102")).state, Acting)
    await w.write("101")
    answer = await w.write("102")
    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)
    [change] = answer.results
    assert (change.status, change.reference, change.made_in) == (
        "already_made",
        "MOCK-1",
        first.run_id,
    )
    second = await w.run_of("102")
    assert isinstance(second.state, Succeeded)
    assert second.state.outcome is Outcome.NOTHING_TO_WRITE
    assert await w.tickets() == ["MOCK-1"]


async def test_safety_a_part_done_write_says_2_of_3_and_a_retry_makes_only_the_rest(w: Writes):
    w.started("101")
    await w.call("101", READ, "Read release")
    for title in ("A", "B", "C"):
        propose = replace(PROPOSE, title=title, subject=None)
        await w.call("101", propose, f"Propose {title}")
    await w.call("101", AskCall(resume_url("101")), "Ask for a yes")
    await w.decide(BOB)
    await w.tick()
    w.flaky.down = {"C"}
    answer = await w.write()
    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (2, 3)
    assert [c.status for c in answer.results] == ["made", "made", "not_made"]
    run = await w.run()
    assert isinstance(run.state, Failed) and run.state.failure.retryable
    assert run.state.failure.message.startswith("2 of 3 made. ")
    assert await w.tickets() == ["MOCK-1", "MOCK-2"]
    assert (await w.h.kinds(run.run_id)).count("write_action_done") == 2

    w.flaky.down = set()
    w.retried("201", of="101")
    again = await w.write("201")
    assert isinstance(again, WriteAnswer) and (again.made, again.of) == (3, 3)
    assert await w.tickets() == ["MOCK-1", "MOCK-2", "MOCK-3"]
    done = await w.run()
    assert isinstance(done.state, Succeeded) and len(done.state.written) == 3
    assert (await w.h.kinds(run.run_id)).count("write_action_done") == 3


async def test_a_lost_run_carries_on_when_its_waiting_execution_writes(w: Writes):
    """n8n took the yes, but our record of the wake was lost, and the retried wake met a 409."""
    await w.ask()
    w.waits.answer = "gone"
    await w.decide(BOB)
    await w.tick()
    run = await w.run()
    assert isinstance(run.state, Lost)
    answer = await w.write()
    assert isinstance(answer, WriteAnswer) and answer.made == 1
    assert isinstance((await w.run()).state, Succeeded)
    kinds = await w.h.kinds(run.run_id)
    assert kinds[kinds.index("run_lost") + 1] == "execution_resumed"
    assert await w.tickets() == ["MOCK-1"]


async def test_a_write_that_beats_the_wakes_answer_carries_the_run_on(w: Writes):
    """n8n took the wake, but its answer never reached us, so the run still waits."""
    await w.ask()
    w.waits.answer = "down"
    await w.decide(BOB)
    await w.tick()
    assert isinstance((await w.run()).state, AwaitingApproval)
    answer = await w.write()
    assert isinstance(answer, WriteAnswer) and answer.made == 1
    w.waits.answer = "ok"
    await w.tick(timedelta(minutes=10))
    assert isinstance((await w.run()).state, Succeeded)
    assert await w.tickets() == ["MOCK-1"]


async def retried_before_the_ask(w: Writes) -> None:
    """101 reads and stops past its deadline. n8n's retry of it, 201, asks and waits, so both
    executions are the run's, and only 201 waits for the yes."""
    w.started("101")
    await w.call("101", READ, "Read release")
    await w.tick(timedelta(minutes=9))
    w.retried("201", of="101")
    await w.ask("201")


async def test_safety_only_the_execution_the_run_acts_in_writes(w: Writes):
    await retried_before_the_ask(w)
    await w.decide(BOB)
    await w.tick()
    run = await w.run()
    assert isinstance(run.state, Acting) and run.state.claimant == "201"
    assert await w.write("101") == ANOTHER_EXECUTION
    assert await w.tickets() == []
    assert isinstance(await w.write("201"), WriteAnswer)
    assert await w.tickets() == ["MOCK-1"]


async def test_safety_only_the_execution_that_waited_may_take_a_yes_our_records_missed(
    w: Writes,
):
    await retried_before_the_ask(w)
    w.waits.answer = "down"
    await w.decide(BOB)
    await w.tick()
    assert await w.write("101") == NO_YES
    assert isinstance((await w.run()).state, AwaitingApproval)
    w.waits.answer = "gone"
    await w.tick(timedelta(minutes=10))
    assert isinstance((await w.run()).state, Lost)
    refused = await w.write("101", node="Make the changes again")
    assert isinstance(refused, Refused) and refused.status == 409
    w.retried("301", of="201")
    assert await w.write("301") == Refused(409, "This run cannot take a retry while it is lost.")
    w.started("102")
    assert await w.write("102") == NO_YES, "a new execution is a new run with no yes"
    assert isinstance((await w.run_of("201")).state, Lost)
    assert await w.tickets() == []
    assert isinstance(await w.write("201"), WriteAnswer)
    assert await w.tickets() == ["MOCK-1"]


async def test_safety_a_lost_run_past_its_requests_expiry_never_carries_on(w: Writes):
    await w.ask()
    w.waits.answer = "gone"
    await w.decide(BOB)
    await w.tick()
    w.h.clock["now"] = TWO_WORKING_DAYS_LATER + timedelta(seconds=1)
    refused = await w.write()
    assert isinstance(refused, Refused) and refused.status == 409
    assert isinstance((await w.run()).state, Lost)
    assert await w.tickets() == []


def deployed_with_no_ask(w: Writes) -> None:
    """The version's deploy record names Make the approved changes as a write some path reaches
    with no Ask an Approver step, fed by Propose a change, as DG10 lets one be deployed. Alice
    deployed it."""
    unasked = {MAKE: frozenset({"Propose a change"})}
    w.workflows.versions["v1"] = replace(
        SAFE_BY_ALICE, deployed=Deployed("dep_v1", ALICE.user_id, unasked)
    )


def running(w: Writes, execution: str, block: str) -> None:
    """n8n's saved stack says `block` runs now in the execution."""
    w.n8n.executions[execution] = replace(w.n8n.executions[execution], running=block)


async def read_and_propose(w: Writes, execution: str, write: str = MAKE) -> None:
    if execution not in w.n8n.executions:
        w.started(execution)
    await w.call(execution, READ, "Read release")
    await w.call(execution, PROPOSE, "Propose a change")
    running(w, execution, write)


async def test_a_deployed_version_with_no_ask_writes_once_in_the_deployer_s_name(w: Writes):
    """DG7: a write the deploy record doesn't ask an Approver for makes its proposal at the
    write and makes it under the deploy, with no request. The log names who deployed it."""
    deployed_with_no_ask(w)
    await read_and_propose(w, "101")

    answer = await w.write()

    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)
    assert await w.write() == answer, "n8n's retryOnFail gets the first answer"
    run = await w.run()
    assert isinstance(run.state, Succeeded) and run.state.outcome is Outcome.WRITTEN
    [written] = run.state.written
    assert (written.approved_by, written.deployed_by) == ((), ALICE.user_id)
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
    events = await w.h.log.read_after(run.run_id, 0)
    proposed = next(e for e in events if e.kind == "write_action_proposed")
    assert "It writes with no approval on this run, as alice deployed it to live." in (
        proposed.summary
    )
    done = next(e for e in events if e.kind == "write_action_done")
    assert done.summary == (
        "jira create_ticket done: MOCK-1, with no approval on this run, deployed to live by alice."
    )
    assert await w.tickets() == ["MOCK-1"]


async def test_a_rerun_of_a_deployed_version_makes_nothing_its_subject_already_has(w: Writes):
    deployed_with_no_ask(w)
    await read_and_propose(w, "101")
    await w.write("101")
    await read_and_propose(w, "102")

    again = await w.write("102")

    assert again == WriteAnswer(0, 0, ())
    second = await w.run_of("102")
    assert isinstance(second.state, Succeeded)
    assert second.state.outcome is Outcome.NOTHING_TO_WRITE
    assert await w.tickets() == ["MOCK-1"]


async def test_safety_a_write_the_record_asks_for_stops_the_run_reached_with_no_request(
    w: Writes,
):
    """Another write of the version may go with no request, but this one has an Ask before it
    on every path: a run reaching it without asking, as by an error output, writes nothing."""
    w.workflows.versions["v1"] = replace(
        SAFE_BY_ALICE,
        deployed=Deployed(
            "dep_v1", ALICE.user_id, {"Another write": frozenset({"Propose a change"})}
        ),
    )
    await read_and_propose(w, "101")

    assert await w.write() == NO_YES

    run = await w.run()
    assert isinstance(run.state, Failed)
    assert await w.tickets() == []


async def test_a_failed_write_under_a_deploy_is_retried_and_makes_the_ticket_once(w: Writes):
    deployed_with_no_ask(w)
    await read_and_propose(w, "101")
    w.flaky.down = {"Upgrade LangGraph"}
    failed = await w.write()
    assert isinstance(failed, WriteAnswer) and (failed.made, failed.of) == (0, 1)
    assert isinstance((await w.run()).state, Failed)

    w.flaky.down = set()
    w.retried("201", of="101")
    running(w, "201", MAKE)
    again = await w.write("201")

    assert isinstance(again, WriteAnswer) and (again.made, again.of) == (1, 1)
    done = await w.run()
    assert isinstance(done.state, Succeeded)
    assert [d.deployed_by for d in done.state.written] == [ALICE.user_id]
    assert await w.tickets() == ["MOCK-1"]


async def test_a_test_run_ends_at_its_first_write_passed_with_what_it_would_make(w: Writes):
    """Spike DG-S2's design: the gateway answers would make N, kept as the block's answer, so
    n8n's retries of the block get it again, and the test passed with nothing written."""
    deployed_with_no_ask(w)
    run_id = RunId("run_test")
    pending = Pending(run_id, 1, None, NOW)
    record = RunRecord(run_id, SPEC, BOB.user_id, NOW, NOW, 1, pending, (), None)
    async with w.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    w.started("101", "manual", start.nonce)
    await read_and_propose(w, "101")

    answer = await w.write()

    assert answer == WouldMake(1)
    assert await w.write() == WouldMake(1), "n8n's retries get the same answer"
    run = await w.run()
    assert isinstance(run.state, Succeeded) and run.state.outcome is Outcome.TEST_PASSED
    events = await w.h.log.read_after(run_id, 0)
    assert events[-1].summary == "Test run passed. It would make 1 change. Nothing was written."
    assert await w.tickets() == []


ASKED_WRITE, UNASKED_WRITE = "Write 1", "Write 2"
PROPOSE_A = replace(PROPOSE, title="A", subject="a")
PROPOSE_B = replace(PROPOSE, title="B", subject="b")


async def test_a_test_run_counts_only_what_its_write_would_make_with_no_request(w: Writes):
    """DG7 safety review, minor 9. A test run's version is on its way to live, so no record
    makes it deployed yet, and its deploy says what the write would make. Propose B feeds no
    write that goes with no request, so live its change waits for an Approver, and the test
    leaves it out of what it would make."""
    unasked = {MAKE: frozenset({"Propose a change"})}
    trial = Deployed("dep_v1", ALICE.user_id, unasked)
    w.workflows.versions["v1"] = replace(SAFE_BY_ALICE, deployed=None, trial=trial)
    run_id = RunId("run_test")
    pending = Pending(run_id, 1, None, NOW)
    record = RunRecord(run_id, SPEC, BOB.user_id, NOW, NOW, 1, pending, (), None)
    async with w.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    w.started("101", "manual", start.nonce)
    await w.call("101", READ, "Read release")
    await w.call("101", PROPOSE, "Propose a change")
    await w.call("101", PROPOSE_B, "Propose B")
    running(w, "101", MAKE)

    answer = await w.write()

    assert answer == WouldMake(1)
    events = await w.h.log.read_after(run_id, 0)
    assert events[-1].summary == "Test run passed. It would make 1 change. Nothing was written."
    proposed = next(e for e in events if e.kind == "write_action_proposed")
    assert "Left out, it needs an Approver to approve it: Create Jira ticket in MOCK: B." in (
        proposed.summary
    )


def two_writes(w: Writes) -> None:
    """The lead's security review of DG7: Propose A, then Ask, then Write 1, which the record
    asks an Approver for, and Propose B, then Write 2, which it doesn't. Write 2 may make only
    what Propose B proposed."""
    unasked = {UNASKED_WRITE: frozenset({"Propose B"})}
    w.workflows.versions["v1"] = replace(
        SAFE_BY_ALICE, deployed=Deployed("dep_v1", ALICE.user_id, unasked)
    )


async def test_safety_a_write_with_no_ask_never_makes_what_an_asked_write_s_block_proposed(
    w: Writes,
):
    two_writes(w)
    w.started("101")
    await w.call("101", READ, "Read release")
    await w.call("101", PROPOSE_A, "Propose A")
    await w.call("101", PROPOSE_B, "Propose B")
    running(w, "101", UNASKED_WRITE)

    answer = await w.write(node=UNASKED_WRITE)

    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)
    assert [r.change for r in answer.results] == ["Create Jira ticket in MOCK: B"]
    assert [t.title for t in await w.h.jira.tickets()] == ["B"], "A waits for an Approver"
    events = await w.h.log.read_after((await w.run()).run_id, 0)
    proposed = next(e for e in events if e.kind == "write_action_proposed")
    assert "Left out, it needs an Approver to approve it: Create Jira ticket in MOCK: A." in (
        proposed.summary
    )


async def test_safety_a_write_call_naming_a_block_n8n_isn_t_running_is_refused(w: Writes):
    """The call's block comes from its body. A write with no Ask is let through by its name, so
    the name must be the block n8n runs now, as n8n's own record of the execution says."""
    two_writes(w)
    w.started("101")
    await w.call("101", READ, "Read release")
    await w.call("101", PROPOSE_B, "Propose B")
    running(w, "101", ASKED_WRITE)

    refused = await w.write(node=UNASKED_WRITE)

    assert refused == NOT_THE_RUNNING_BLOCK
    assert await w.tickets() == []
    run = await w.run()
    assert not isinstance(run.state, Succeeded)


async def test_safety_a_propose_call_naming_a_block_n8n_isn_t_running_is_refused(w: Writes):
    """The lead's third security finding on DG7: a write with no Ask makes what its feeding
    blocks proposed, so each proposal's block must be the one n8n runs, never the call's word
    for it. A call that names Propose B while n8n runs Propose A is refused, and nothing of it
    is made."""
    two_writes(w)
    w.started("101")
    await w.call("101", READ, "Read release")
    running(w, "101", "Propose A")

    forged = await w.call("101", PROPOSE_A, "Propose B")

    assert forged == NOT_THE_RUNNING_BLOCK
    running(w, "101", UNASKED_WRITE)
    answer = await w.write(node=UNASKED_WRITE)
    assert answer == WriteAnswer(0, 0, ())
    assert await w.tickets() == []


HERE, LONDON = {"timezone": "Asia/Singapore"}, {"timezone": "Europe/London"}


def two_records(postgres: PostgresUrls, older_asks: bool) -> None:
    """n8n keeps a version's id when only its settings change, so two records that count name
    n8n's v1: the older one, Carol's, for the settings the run runs with, and the newer one,
    Dave's, for other settings. Each says the other thing about whether Make the approved changes
    waits for an Approver, as a record from before a description and one after might."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version,"
            " left_out, draft, engine, n8n_workflow_id) VALUES ('uc_two', 'alice', %s, 2, '{}',"
            " false, 'own', %s)",
            (NOW, WORKFLOW),
        )
        for number, settings, by, asks in (
            (1, HERE, "carol", older_asks),
            (2, LONDON, "dave", not older_asks),
        ):
            conn.execute(
                "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
                " instruction, params, created_at, n8n_version_id, grade, document, digest,"
                " published_by, published_in) VALUES ('uc_two', %s, 'agent_cards', 'n', 'i',"
                " '{}', %s, 'v1', 'can_run', %s, %s, 'alice', 'portal')",
                (number, NOW, json({"settings": settings}), f"digest{number}"),
            )
            writes = [{"block": MAKE, "asked": asks, "from": ["Propose a change"]}]
            conn.execute(
                "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by,"
                " pressed_at, approval, version, n8n_workflow_id, n8n_version_id, settings,"
                " run_digest, systems, writes, asks) VALUES (%s, 'uc_two', 'on', %s, %s,"
                " 'before_adr_0061', %s, %s, 'v1', %s, %s, '[]', %s, %s)",
                (
                    f"dep_{by}",
                    by,
                    NOW + timedelta(minutes=number),
                    number,
                    WORKFLOW,
                    json(settings),
                    f"digest{number}",
                    json(writes),
                    json({"Ask for a yes": {"approvers": 1, "guards": []}}),
                ),
            )


@pytest.mark.parametrize("older_asks", [False, True], ids=["older skips", "older asks"])
async def test_safety_a_run_s_writes_are_judged_by_the_record_its_first_call_found(
    w: Writes, postgres: PostgresUrls, older_asks: bool
):
    """The lead's security review of the DG7 fixes. The first call finds the newest record whose
    settings the run runs with, here the older one, and every later check of the run must reload
    exactly that record, never the newest, whose writes may say otherwise."""
    two_records(postgres, older_asks)
    w.workflows.recorded = BuilderWorkflowFacts(
        w.h.db, cast(Any, None), None, (), systems=HeldNow({})
    )
    w.started("101")
    w.n8n.executions["101"] = replace(w.n8n.executions["101"], settings=HERE)
    await read_and_propose(w, "101")

    answer = await w.write()

    if older_asks:
        assert answer == NO_YES, "the older record waits for an Approver"
        assert await w.tickets() == []
    else:
        assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)
        run = await w.run()
        assert isinstance(run.state, Succeeded)
        assert [d.deployed_by for d in run.state.written] == ["carol"]


async def test_safety_a_retry_runs_under_its_run_s_record_or_not_at_all(
    w: Writes, postgres: PostgresUrls
):
    """A retry n8n runs with the workflow as it is now may run with other settings, here the
    newer record's, which makes Make the approved changes write with no request. It carries the
    run on only under the record the run is linked to, whose settings it no longer runs with."""
    two_records(postgres, older_asks=True)
    w.workflows.recorded = BuilderWorkflowFacts(
        w.h.db, cast(Any, None), None, (), systems=HeldNow({})
    )
    w.started("101")
    w.n8n.executions["101"] = replace(w.n8n.executions["101"], settings=HERE)
    w.flaky.down = {"Upgrade LangGraph"}
    await w.acting()
    failed = await w.write()
    assert isinstance(failed, WriteAnswer) and (failed.made, failed.of) == (0, 1)
    w.flaky.down = set()

    w.retried("201", of="101")
    w.n8n.executions["201"] = replace(w.n8n.executions["201"], settings=LONDON)
    running(w, "201", MAKE)
    again = await w.write("201")

    assert again == NOT_DEPLOYED_VERSION
    assert await w.tickets() == []


def carried_from_carol_s_press(postgres: PostgresUrls) -> None:
    """Carol pressed Deploy to live on version 1, n8n's v0, and Bob approved it. Alice's Save
    schedule then carried it to version 2, n8n's v1, whose Make the approved changes some path
    reaches with no Ask an Approver step."""
    unasked = [{"block": MAKE, "asked": False, "from": ["Propose a change"]}]
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version,"
            " left_out, draft, engine, n8n_workflow_id) VALUES ('uc_kept', 'carol', %s, 2, '{}',"
            " false, 'own', %s)",
            (NOW, WORKFLOW),
        )
        for number in (1, 2):
            conn.execute(
                "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
                " instruction, params, created_at, n8n_version_id, grade, document, digest,"
                " published_by, published_in) VALUES ('uc_kept', %s, 'agent_cards', 'n', 'i',"
                " '{}', %s, %s, 'can_run', %s, %s, 'carol', 'portal')",
                (number, NOW, f"v{number - 1}", json({"settings": HERE}), f"digest{number}"),
            )
        conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, approved_by, version, n8n_workflow_id, n8n_version_id, settings,"
            " run_digest, systems, writes) VALUES ('dep_pressed', 'uc_kept', 'on', 'carol', %s,"
            " 'asked', 'bob', 1, %s, 'v0', %s, 'digest1', '[]', %s)",
            (NOW, WORKFLOW, json(HERE), json(unasked)),
        )
        conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, approved_by, version, n8n_workflow_id, n8n_version_id, settings,"
            " run_digest, systems, writes, carried_path, carried_from) VALUES ('dep_carried',"
            " 'uc_kept', 'carried', 'alice', %s, 'asked', 'bob', 2, %s, 'v1', %s, 'digest2',"
            " '[]', %s, 'save_schedule', 'dep_pressed')",
            (NOW + timedelta(minutes=1), WORKFLOW, json(HERE), json(unasked)),
        )


async def test_a_write_under_a_carried_record_names_who_deployed_and_approved_its_source(
    w: Writes, postgres: PostgresUrls
):
    """DG7 safety review, minor 8. A write with no request on this run is logged under the deploy
    that let it go: the press Carol made and Bob approved, never Alice, who only saved a new
    schedule on it."""
    carried_from_carol_s_press(postgres)
    w.workflows.recorded = BuilderWorkflowFacts(
        w.h.db, cast(Any, None), None, (), systems=HeldNow({})
    )
    w.started("101")
    w.n8n.executions["101"] = replace(w.n8n.executions["101"], settings=HERE)
    await read_and_propose(w, "101")

    answer = await w.write()

    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)
    run = await w.run()
    assert isinstance(run.state, Succeeded)
    [written] = run.state.written
    assert (written.deployed_by, written.approved_by) == ("carol", ("bob",))
    events = await w.h.log.read_after(run.run_id, 0)
    done = next(e for e in events if e.kind == "write_action_done")
    assert done.summary == (
        "jira create_ticket done: MOCK-1, with no approval on this run, deployed to live by carol,"
        " approved by bob."
    )
