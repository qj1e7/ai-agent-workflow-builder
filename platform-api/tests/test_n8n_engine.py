"""Run now, a test run and a retry of a use case's own n8n workflow (ENGINE-PLAN 2.3.2, 2.3.3 and
2.3.10): from the orchestrator's outbox through n8n's trigger, its run of a draft and its retry,
as spike P7 recorded n8n answering, to our API's node calls."""

import asyncio
import gc
import json
import logging
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any, Literal

import anyio
import httpx
import pytest

from platform_api.monitoring.troubleshooter import CannotRetry, CanRetry
from platform_api.orchestration import TYPE_OF
from platform_api.orchestration.agents import CardsInputs, CardSpec
from platform_api.orchestration.dispatch import RETRY_POLICY, N8nWaker
from platform_api.orchestration.jira import PRACTICE_SITE
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n import N8nApi, N8nWorkflows
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import (
    NOT_ON,
    NOT_OURS,
    RETRY_DELETED,
    RETRY_NOT_ON,
    RETRY_NOTHING_TO_CARRY_ON,
    RETRY_PAST_A_WAIT,
    RETRY_STILL_RUNNING,
    RETRY_UNCOUNTED,
    RETRY_UNKNOWN_PUBLISHER,
    RETRY_UNREAD,
    RETRY_VERSION_FAILED,
    RETRY_WAITS_WITHOUT_LIMIT,
    START_OTHER_WORKFLOW,
    TEST_RUN_STOPS,
    TEST_RUN_WRITES_NOTHING,
    AgentCall,
    AgentToRun,
    AskCall,
    CannotRun,
    ExecutionFacts,
    FailedExecution,
    NewRun,
    NodeCatalog,
    NothingToRun,
    OwnWorkflow,
    Publisher,
    RanVersion,
    RetryFrom,
    StartedExecution,
    TellCall,
    WriteAnswer,
    decide_link,
    start_signature,
)
from platform_api.orchestration.n8n_starts import DRAFT_GONE, DRAFT_MOVED, NO_START, N8nStarts
from platform_api.orchestration.runs import (
    Acting,
    AwaitingApproval,
    ByCount,
    ByDeploy,
    Failed,
    Failure,
    FailureReason,
    Outcome,
    Pending,
    ResumeAct,
    Succeeded,
    Working,
    fail,
)
from platform_api.orchestration.service import (
    DRAFT_TEST_NEW,
    NO_EXECUTION,
    NOT_CHECKED,
    NOT_CHECKED_IN_TIME,
    TEST_STARTS_AGAIN,
    NotRetryable,
    Orchestrator,
    Retried,
)
from platform_api.orchestration.spec import CardRun, CardsTask, N8nTarget, RunSpec
from platform_api.orchestration.store import RETRY, START, RunRecord, Store
from platform_api.orchestration.teams_posts import TellFlowPost
from platform_api.orchestration.teams_setup import FlowPoster
from platform_api.orchestration.tell import FixedTells, Told
from platform_api.orchestration.write_actions import (
    WriteAction,
    WriteGateway,
    WriteKey,
    WriteUnconfirmed,
)
from platform_api.settings import N8nOwner
from platform_api.shared import (
    NO_START_BLOCK,
    TEAM_TIME_ZONE,
    VERSION_NOT_DEPLOYED,
    WRITE_STOP_ADVICE,
    WRITE_STOP_ADVICE_UNASKED,
    CountId,
    N8nExecutionId,
    Principal,
    ProposalId,
    RunId,
    UserId,
)
from tests.conftest import PostgresUrls
from tests.fake_n8n import OWNER_EMAIL, OWNER_PASSWORD
from tests.fake_n8n import FakeN8n as N8nRecords
from tests.support import ALICE, BOB, NOW, SPEC
from tests.test_monitoring_http import ALICE as DEV_ALICE
from tests.test_monitoring_http import app_for
from tests.test_n8n_api import stopped_at
from tests.test_n8n_calls import (
    CARD,
    DEPLOYED,
    JIRA,
    OTHER_WORKFLOW,
    REPO,
    WORKFLOW,
    FakeN8n,
    FakeSources,
)
from tests.test_n8n_failures import FakeFailures
from tests.test_n8n_tell import FLOW_URL, SETUP, Flow
from tests.test_n8n_wait import (
    N8N,
    NODE_KEY,
    PROPOSE,
    READ,
    FakeLanding,
    FakeN8nWaits,
    SpecWorkflows,
    resume_url,
)
from tests.test_n8n_write import Flaky, Writes
from tests.test_orchestrator import PUBLIC_BASE_URL, mint, open_harness
from tests.test_workflow_check import RUN_FOR_REAL

pytestmark = pytest.mark.anyio

SECRET = "test-start-secret"
HOOK = "hook-7"
OWN = replace(SPEC, n8n=N8nTarget(WORKFLOW, HOOK))
PINNED = CARD.model_copy(update={"version": 3})
READ_BLOCK = {
    "name": "Read release",
    "type": TYPE_OF["read"],
    "typeVersion": 1,
    "parameters": {"source": "github_releases", "place": REPO},
}
TOP_STORIES = {
    "name": "Top stories",
    "type": "n8n-nodes-base.hackerNews",
    "typeVersion": 1,
    "parameters": {},
}
"""One of n8n's own blocks, which never calls the platform."""


@dataclass
class Trigger:
    """Start from the Portal's webhook, checking a start as the block does
    (n8n-node-pack/src/nodes/StartFromPortal.node.ts): signed for its own workflow and webhook.
    Each start it takes is an execution, as mode webhook, that our node calls then read."""

    reads: FakeN8n
    hooks: Mapping[str, str]
    """Each webhook id, and the workflow whose trigger it is."""
    answer: int = 200
    posts: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    executions: list[str] = field(default_factory=list[str])
    lose_answer: bool = False
    """n8n takes each start, but its answer never reaches our API."""

    def handle(self, request: httpx.Request) -> httpx.Response:
        _, _, hook, path = request.url.path.split("/")
        if self.answer != 200:
            return httpx.Response(self.answer)
        if path != "start" or hook not in self.hooks:
            return httpx.Response(404)
        body = json.loads(request.content)
        self.posts.append(body)
        signed = start_signature(
            SECRET, self.hooks[hook], hook, body["nonce"], body["kind"], body["expires"]
        )
        if request.headers.get("X-Wab-Signature") != signed:
            return httpx.Response(401, json={"message": "The signature does not match."})
        execution = str(201 + len(self.executions))
        self.executions.append(execution)
        self.reads.executions[execution] = ExecutionFacts(
            self.hooks[hook], "webhook", None, body["nonce"], "v1"
        )
        if self.lose_answer:
            raise httpx.ReadTimeout("n8n's answer never came", request=request)
        return httpx.Response(200, json={"message": "Workflow was started"})


@dataclass
class PinnedWorkflows(SpecWorkflows):
    """Runs the card the run's spec pinned, as the builder's facts do."""

    ran: list[CardSpec | None] = field(default_factory=list[CardSpec | None])
    on: bool = True
    """Turned on, and neither paused nor a draft."""

    async def workflow(self, n8n_workflow_id: str) -> OwnWorkflow | NothingToRun | None:
        own = await super().workflow(n8n_workflow_id)
        return replace(own, on=self.on) if isinstance(own, OwnWorkflow) else own

    async def agent_run(
        self, agent_id: str, values: Mapping[str, str], pinned: CardSpec | None = None
    ) -> AgentToRun | CannotRun | None:
        self.ran.append(pinned)
        card = pinned or CARD
        return AgentToRun(CardRun(card, dict(values), {}))


@dataclass
class Switch:
    """n8n's unpublish, as the platform asks for it."""

    off: list[str] = field(default_factory=list[str])

    async def go_off(self, workflow_id: str) -> None:
        self.off.append(workflow_id)


class Engine(Writes):
    trigger: Trigger
    records: N8nRecords
    api: N8nApi
    starts: N8nStarts
    pinned: PinnedWorkflows
    sources: FakeSources
    switch: Switch
    failures: FakeFailures
    flow: Flow
    """The Tell flow, with each notice posted to it."""

    async def failed_run(self) -> tuple[RunId, str]:
        """A run n8n started, whose Read failed and whose execution stopped."""
        run_id = await self.start()
        await self.tick()
        execution = self.trigger.executions[-1]
        self.records.execution(execution, "error", workflow_id=WORKFLOW)
        self.sources.down = True
        await self.call(execution, READ, "Read release")
        await self.failed_by_its_deadline(run_id)
        self.sources.down = False
        self.stopped_at(execution, READ_BLOCK)
        return run_id, execution

    def stopped_at(self, execution: str, block: Mapping[str, Any]) -> None:
        """n8n's record: the execution ended in an error at this block, as the execution ran it."""
        facts = self.n8n.executions[execution]
        self.failures.failed[execution] = FailedExecution(
            N8nExecutionId(execution), facts, str(block["name"]), "It did not answer.", block
        )

    async def stopped_at_n8n_s_own_block(self, spec: RunSpec = OWN) -> tuple[RunId, str]:
        """A run whose Read answered, then n8n's own block after it failed, as the sweep reads
        n8n's record of it."""
        run_id = await self.start(spec)
        await self.tick()
        pending = await self.state(run_id)
        assert isinstance(pending, Pending)
        execution = pending.claimant or self.trigger.executions[-1]
        await self.call(execution, READ, "Read release")
        self.stopped_at(execution, TOP_STORIES)
        await self.calls.sweep()
        failed = await self.state(run_id)
        assert isinstance(failed, Failed) and failed.failure.retryable
        return run_id, execution

    async def start(self, spec: RunSpec = OWN, by: Principal = ALICE) -> RunId:
        started = await self.orchestrator.start_run(spec, by, f"portal:{len(await self.runs())}")
        return started.run_id

    async def state(self, run_id: RunId) -> object:
        return (await self.record(run_id)).state

    async def record(self, run_id: RunId) -> RunRecord:
        async with self.h.db.transaction("orchestration") as uow:
            record = await Store().load_run(uow, run_id)
        assert record is not None
        return record

    async def outbox(self, kind: str) -> list[dict[str, Any]]:
        return await self.rows(
            "SELECT payload, status, last_error FROM orchestration.outbox WHERE kind = %s "
            "ORDER BY id",
            kind,
        )

    async def failed_by_its_deadline(self, run_id: RunId) -> None:
        await self.tick(timedelta(minutes=9))
        state = await self.state(run_id)
        assert isinstance(state, Failed) and state.failure.retryable


@pytest.fixture
async def e(postgres: PostgresUrls) -> AsyncIterator[Engine]:
    async with open_harness(postgres) as h:
        box = KeyBox("test-settings-key")
        reads, sources = FakeN8n(), FakeSources()
        workflows = PinnedWorkflows(spec=OWN)
        flaky = Flaky(h.jira)
        gateway = WriteGateway(h.db, [flaky], poll=0.05)
        calls = NodeCalls(
            h.db,
            h.log,
            h.agent,
            mint,
            NodeCatalog(workflows, sources, [JIRA]),
            workflows,
            reads,
            sources,
            {"jira": PRACTICE_SITE},
            box=box,
            gateway=gateway,
            failures=(failures := FakeFailures()),
            switch=(switch := Switch()),
            tells=FixedTells(
                TellFlowPost(
                    FLOW_URL,
                    SETUP,
                    FlowPoster(httpx.MockTransport((flow := Flow()).handle)),
                )
            ),
        )
        records = N8nRecords()
        records.workflows[WORKFLOW] = {
            "id": WORKFLOW,
            "name": "Weekly releases",
            "nodes": [],
            "connections": {},
            "settings": {},
            "versionId": "v1",
            "activeVersionId": "v1",
            "checksum": "c1",
        }
        records.keys.append("seed")

        def ran(execution: str, item: dict[str, Any] | None, retry_of: str | None) -> None:
            """A run of the draft is mode manual and starts from our item. A retry with
            loadWorkflow false names its original and no version of its own (P7 Q5, Q6)."""
            if retry_of is not None:
                facts = ExecutionFacts(WORKFLOW, "retry", N8nExecutionId(retry_of), None, None)
            else:
                assert item is not None
                facts = ExecutionFacts(item["workflow_id"], "manual", None, item["nonce"], "v1")
            reads.executions[execution] = facts

        records.on_run = ran
        api = N8nApi("http://n8n", N8nOwner(OWNER_EMAIL, OWNER_PASSWORD), records.client())
        trigger = Trigger(reads, {HOOK: WORKFLOW, "hook-8": OTHER_WORKFLOW})
        starts = N8nStarts(
            h.db,
            api,
            N8N,
            SECRET,
            httpx.AsyncClient(transport=httpx.MockTransport(trigger.handle)),
        )
        starts.check_versions_with(workflows)
        waits = FakeN8nWaits()
        waker_client = httpx.AsyncClient(transport=httpx.MockTransport(waits.handle))
        orchestrator = Orchestrator(
            h.db,
            h.log,
            h.engine,
            h.teams,
            h.agent,
            gateway,
            mint,
            public_base_url=PUBLIC_BASE_URL,
            waker=N8nWaker(N8N, NODE_KEY, box, waker_client),
            starts=starts,
        )
        orchestrator.serve_retries(calls)
        engine = Engine(h, reads, workflows, calls, waits, orchestrator, FakeLanding())
        engine.flaky, engine.trigger, engine.records = flaky, trigger, records
        engine.api, engine.starts = api, starts
        engine.pinned, engine.sources, engine.switch = workflows, sources, switch
        engine.failures, engine.flow = failures, flow
        yield engine
        await starts.close()


async def test_run_now_starts_the_workflow_through_its_own_signed_trigger(e: Engine):
    run_id = await e.start()
    assert isinstance(await e.state(run_id), Pending)
    assert await e.h.kinds(run_id) == ["run_created"]
    await e.tick()
    assert [post["kind"] for post in e.trigger.posts] == ["run_now"], "signed for its workflow"
    [execution] = e.trigger.executions
    assert e.n8n.executions[execution].mode == "webhook"
    await e.call(execution, READ, "Read release")
    state = await e.state(run_id)
    assert isinstance(state, Working) and state.execution == execution
    assert (await e.record(run_id)).started_by == ALICE.user_id


async def test_run_now_of_a_workflow_whose_start_leads_to_no_block_of_ours_ends_as_n8n_ended_it(
    e: Engine,
):
    """Walk 7, major 2: Start from the Portal checks the start's signature and passes its nonce
    on, and calls nothing. In "New workflow" it led to no block of ours, so n8n ran execution 81
    to its end in 36 ms, no call linked it, and the run timed out 4 minutes later as if n8n had
    not come back."""
    run_id = await e.start()
    await e.tick()
    [execution] = e.trigger.executions
    [post] = e.trigger.posts
    facts = e.n8n.executions.pop(execution)
    e.failures.starts[post["nonce"]] = StartedExecution(N8nExecutionId(execution), facts)
    e.failures.finished.add(execution)

    await e.calls.sweep()

    assert await e.state(run_id) == Succeeded(run_id, Outcome.NOTHING_TO_WRITE, ())
    await e.tick(timedelta(minutes=9))
    assert await e.state(run_id) == Succeeded(run_id, Outcome.NOTHING_TO_WRITE, ())


async def test_a_start_n8n_took_whose_answer_was_lost_is_not_sent_again(e: Engine):
    """The Fable review of W9b, finding 3. n8n took the start but its answer was lost, so the
    outbox tries again. A workflow whose start leads to no block of ours would run in full twice,
    so before a start goes again n8n is asked whether it took the run's earlier one, as a retry
    asks whether n8n retried. It did, so nothing is sent, and the sweep links that execution."""
    e.trigger.lose_answer = True
    run_id = await e.start()
    await e.tick()
    [execution] = e.trigger.executions
    [post] = e.trigger.posts
    started_at = e.h.clock["now"].isoformat()
    e.records.execution(
        execution, "running", workflow_id=WORKFLOW, nonce=post["nonce"], started_at=started_at
    )

    for delay in (2, 5, 15, 30):
        await e.tick(timedelta(seconds=delay))

    assert len(e.trigger.posts) == 1, "the start is never sent again"
    assert isinstance(await e.state(run_id), Pending)
    facts = e.n8n.executions.pop(execution)
    e.failures.starts[post["nonce"]] = StartedExecution(N8nExecutionId(execution), facts)
    e.failures.finished.add(execution)
    await e.calls.sweep()
    assert await e.state(run_id) == Succeeded(run_id, Outcome.NOTHING_TO_WRITE, ())


async def test_safety_run_now_of_a_version_no_record_names_is_never_sent_to_n8n(e: Engine):
    """P1. Start from the Portal calls nothing, so a version whose start leads straight to n8n's
    own blocks makes no first call, and nothing there would check it. The start checks the
    version n8n runs live first, as that call would, and a version no record makes deployed
    stops the run before n8n is asked to run anything."""
    e.records.workflows[WORKFLOW]["activeVersionId"] = "v-edited-in-n8n"
    run_id = await e.start()
    await e.tick()

    assert e.trigger.posts == [], "n8n is never asked to run it"
    failed = await e.state(run_id)
    assert isinstance(failed, Failed)
    assert (failed.failure.reason, failed.failure.message, failed.failure.retryable) == (
        FailureReason.SAFETY_DENIED,
        VERSION_NOT_DEPLOYED,
        False,
    )


async def test_run_now_goes_from_the_trigger_to_bob_s_yes_and_one_ticket(e: Engine):
    run_id = await e.start()
    await e.tick()
    [execution] = e.trigger.executions
    await e.ask(execution)
    assert isinstance(await e.state(run_id), AwaitingApproval)
    await e.decide(BOB)
    await e.tick()
    answer = await e.write(execution)
    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)
    assert await e.tickets() == ["MOCK-1"]
    done = await e.state(run_id)
    assert isinstance(done, Succeeded) and done.outcome is Outcome.WRITTEN


def nodes_of(blocks: Mapping[str, tuple[str, float, dict[str, Any]]]) -> list[dict[str, Any]]:
    return [
        {"name": name, "type": block_type, "typeVersion": version, "parameters": parameters}
        for name, (block_type, version, parameters) in blocks.items()
    ]


async def test_safety_a_pin_on_a_tool_is_no_pin_so_its_agent_s_test_run_never_starts(e: Engine):
    """Spike DG-S1, R1: n8n keeps a pin on a block an AI Agent runs inside it, and never reads
    it, so the tool wrote. Only a pin on the agent stops its model and its tools."""
    e.records.workflows[WORKFLOW]["nodes"] = [
        *nodes_of({"AI Agent": RUN_FOR_REAL["AI Agent"]}),
        {"name": "Write tool", "type": "n8n-nodes-base.jiraTool", "typeVersion": 1},
    ]
    e.records.workflows[WORKFLOW]["connections"] = {
        "Write tool": {"ai_tool": [[{"node": "AI Agent", "type": "ai_tool", "index": 0}]]}
    }
    e.records.workflows[WORKFLOW]["pinData"] = {"Write tool": [{"json": {"made": "up"}}]}
    run_id = await e.start(replace(OWN, stops_at_gate=True))
    await e.tick()

    assert e.records.draft_runs == []
    failed = await e.state(run_id)
    assert isinstance(failed, Failed) and "“AI Agent”" in failed.failure.message


async def test_safety_a_test_run_runs_the_draft_by_hand_asks_nobody_and_writes_nothing(
    e: Engine,
):
    """ENGINE-PLAN 2.3.3, with P7's body: n8n runs the stored draft from Start from the Portal
    with our start item, and answers the execution's id at once."""
    run_id = await e.start(replace(OWN, stops_at_gate=True))
    await e.tick()
    assert e.trigger.posts == [], "a draft has no live trigger, so nothing goes to it"
    [(workflow, body)] = e.records.draft_runs
    item = body["triggerToStartFrom"]["data"]["data"]["main"][0][0]["json"]
    assert (workflow, body["triggerToStartFrom"]["name"]) == (WORKFLOW, "Start from the Portal")
    assert (item["kind"], item["workflow_id"]) == ("test", WORKFLOW)
    pending = await e.state(run_id)
    assert isinstance(pending, Pending) and pending.claimant is not None, "watched by its id"
    execution = pending.claimant
    assert e.n8n.executions[execution].mode == "manual"

    assert await e.ask(execution) == TEST_RUN_STOPS
    assert await e.write(execution) == TEST_RUN_WRITES_NOTHING
    assert await e.state(run_id) == Succeeded(run_id, Outcome.TEST_PASSED, ())
    await e.tick()
    assert await e.rows("SELECT 1 FROM orchestration.approval_requests") == []
    assert await e.h.teams.messages() == [], "nobody was asked"
    assert await e.tickets() == []


async def test_safety_a_start_is_signed_for_its_own_workflow_and_no_other_takes_it(e: Engine):
    run_id = await e.start()
    await e.tick()
    [post] = e.trigger.posts
    for workflow, hook in ((OTHER_WORKFLOW, HOOK), (WORKFLOW, "hook-8")):
        forged = start_signature(
            SECRET, workflow, hook, post["nonce"], post["kind"], post["expires"]
        )
        sent = start_signature(SECRET, WORKFLOW, HOOK, post["nonce"], post["kind"], post["expires"])
        assert forged != sent, "the signature names the workflow and its trigger"
    stolen = "999"
    e.n8n.executions[stolen] = ExecutionFacts(OTHER_WORKFLOW, "webhook", None, post["nonce"], "v1")
    assert await e.call(stolen, READ, "Read release") == START_OTHER_WORKFLOW
    assert isinstance(await e.state(run_id), Pending), "the start still waits for its own run"


async def test_a_start_n8n_does_not_take_fails_the_run_in_its_words_and_a_retry_starts_again(
    e: Engine,
):
    e.trigger.answer = 502
    run_id = await e.start()
    for delay in (0, 2, 5, 15, 30, 60):
        await e.tick(timedelta(seconds=delay))
    failed = await e.state(run_id)
    assert isinstance(failed, Failed)
    assert (failed.failure.reason, failed.failure.retryable) == (
        FailureReason.DISPATCH_FAILED,
        True,
    )
    assert failed.failure.message == "n8n did not take the start: n8n answered the start with 502"

    e.trigger.answer = 200
    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    assert isinstance(await e.state(run_id), Pending), "n8n never ran it, so it starts again"
    await e.tick(timedelta(seconds=3))
    assert [post["kind"] for post in e.trigger.posts] == ["retry"]
    [execution] = e.trigger.executions
    await e.call(execution, READ, "Read release")
    assert isinstance(await e.state(run_id), Working)


async def test_a_workflow_with_no_start_from_the_portal_stops_at_once_and_says_so(e: Engine):
    """Trying again could never start it, so the run stops on the first try, and a retry is
    not offered until someone adds the block."""
    run_id = await e.start(replace(SPEC, n8n=N8nTarget(WORKFLOW, None)))
    await e.tick()
    failed = await e.state(run_id)
    assert isinstance(failed, Failed)
    assert (failed.failure.reason, failed.failure.retryable) == (
        FailureReason.DISPATCH_FAILED,
        False,
    )
    assert failed.failure.message == f"n8n did not take the start: {NO_START_BLOCK}"
    assert e.trigger.posts == []


async def test_retry_is_n8n_s_own_retry_of_the_run_s_newest_execution_from_the_outbox(e: Engine):
    """ENGINE-PLAN 2.3.10: never Failed.retry(). The run stays failed until the retry's first call
    joins it, and it picks up at the block that stopped."""
    run_id = await e.start()
    await e.tick()
    [execution] = e.trigger.executions
    e.sources.down = True
    await e.call(execution, READ, "Read release")
    await e.failed_by_its_deadline(run_id)
    e.stopped_at(execution, READ_BLOCK)

    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending"), "pressed twice"
    assert isinstance(await e.state(run_id), Failed), "nothing ran yet"
    assert [row["payload"] for row in await e.outbox(RETRY)] == [
        {"execution_id": execution, "workflow_id": WORKFLOW}
    ]
    assert (await e.h.kinds(run_id))[-1] == "run_retried"
    assert e.records.retries == [], "after the short delay, never inside the request"

    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [execution]
    assert [row["status"] for row in await e.outbox(RETRY)] == ["sent"]
    retry = next(x for x, facts in e.n8n.executions.items() if facts.mode == "retry")
    e.sources.down = False
    await e.call(retry, READ, "Read release")
    joined = await e.state(run_id)
    assert isinstance(joined, Working) and joined.execution == retry
    assert ALICE.user_id in (await e.record(run_id)).retried_by
    await e.call(retry, PROPOSE, "Propose a change")
    await e.call(retry, AskCall(resume_url(retry)), "Ask for a yes")
    assert isinstance(await e.state(run_id), AwaitingApproval)


async def test_a_retry_n8n_still_runs_after_the_wait_counts_once_n8n_lists_it(e: Engine):
    run_id, execution = await e.failed_run()
    e.records.retry_answer = "slow"
    await e.orchestrator.retry(run_id, ALICE)
    await e.tick(timedelta(seconds=3))
    assert [row["status"] for row in await e.outbox(RETRY)] == ["sent"]
    assert e.records.retries == [execution]


async def test_safety_a_retry_n8n_had_not_answered_in_time_is_never_read_as_taken(e: Engine):
    """A refusal n8n gives slowly must not leave the run looking retried. The retry counts only
    once n8n lists an execution that retries it, and a try that finds one asks nothing more."""
    run_id, execution = await e.failed_run()
    e.records.retry_answer = "slow refusal"
    await e.orchestrator.retry(run_id, ALICE)
    await e.tick(timedelta(seconds=3))
    [row] = await e.outbox(RETRY)
    assert row["status"] == "pending" and "lists no retry" in row["last_error"]
    e.records.retry_answer = "succeeded"
    await e.tick(timedelta(seconds=2))
    [row] = await e.outbox(RETRY)
    assert row["status"] == "given_up" and "409" in row["last_error"]
    assert isinstance(await e.state(run_id), Failed)


async def test_safety_a_second_press_after_n8n_took_the_retry_asks_n8n_nothing(e: Engine):
    """The run stays failed until the retry's first call, so a second press then could start a
    second retry of the same execution."""
    run_id, execution = await e.failed_run()
    await e.orchestrator.retry(run_id, ALICE)
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [execution]
    assert isinstance(await e.state(run_id), Failed), "n8n took it, and nothing called yet"
    assert await e.orchestrator.retry(run_id, BOB) == Retried("pending")
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [execution], "the second press asked n8n nothing"
    assert len(await e.outbox(RETRY)) == 1

    await e.tick(timedelta(minutes=11))
    await e.orchestrator.retry(run_id, ALICE)
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [execution], "n8n already lists a retry of it, so none is sent"


async def test_a_deleted_workflow_n8n_still_runs_is_taken_off_at_its_first_refused_call(
    e: Engine,
):
    """The delete takes it off as best it can. When that failed, the first run n8n still starts
    is refused, and n8n is told again."""
    gone = "wf_gone"
    e.pinned.gone.add(gone)
    e.n8n.executions["901"] = ExecutionFacts(gone, "trigger", None, None, "v1")
    assert await e.call("901", READ, "Read release") == NOT_OURS
    assert e.switch.off == [gone]
    e.n8n.executions["902"] = ExecutionFacts("wf_made_in_n8n", "trigger", None, None, "v1")
    assert await e.call("902", READ, "Read release") == NOT_OURS
    assert e.switch.off == [gone], "a workflow that is not a deleted use case is left alone"


async def test_a_retry_n8n_refuses_is_given_up_and_the_run_stays_failed(e: Engine):
    run_id = await e.start()
    await e.tick()
    [execution] = e.trigger.executions
    e.sources.down = True
    await e.call(execution, READ, "Read release")
    await e.failed_by_its_deadline(run_id)
    e.stopped_at(execution, READ_BLOCK)
    e.records.retry_answer = "succeeded"
    await e.orchestrator.retry(run_id, ALICE)
    await e.tick(timedelta(seconds=3))
    [row] = await e.outbox(RETRY)
    assert row["status"] == "given_up" and "409" in row["last_error"]
    assert isinstance(await e.state(run_id), Failed)


async def test_safety_a_retry_of_a_stop_at_n8n_s_own_block_starts_again_from_the_trigger(
    e: Engine,
):
    """n8n's retry picks up at the block that stopped and keeps every block before it as it ran
    (n8n 2.42.6, run in a throwaway container): Record the run, or our first block, would not run
    again, and n8n's own blocks would run with no check of the version. So the run starts again
    from its trigger, and its first call checks it."""
    run_id, _ = await e.stopped_at_n8n_s_own_block()

    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    assert isinstance(await e.state(run_id), Pending), "it starts again"
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [], "n8n's own retry is never asked"
    assert [post["kind"] for post in e.trigger.posts] == ["run_now", "retry"]
    again = e.trigger.executions[-1]
    await e.call(again, READ, "Read release")
    joined = await e.state(run_id)
    assert isinstance(joined, Working) and joined.execution == again


async def test_a_retry_from_the_first_step_names_n8n_s_own_post_that_ran_before_the_stop(
    e: Engine, postgres: PostgresUrls
):
    """Walk 5: a stop at n8n's own block starts again from the trigger, so n8n's post that ran
    before it posts again. The answer names it and says so, never that nothing was written."""
    run_id, execution = await e.stopped_at_n8n_s_own_block()
    e.failures.failed[execution] = replace(e.failures.failed[execution], changed=("Slack post",))

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["retry"]["possible"] is True
    assert not said["safe_to_retry"].startswith("Yes")
    assert "“Slack post”" in said["safe_to_retry"]
    assert "“Slack post”" in said["what_affected"]


async def test_a_retry_from_the_first_step_n8n_holds_no_failure_for_says_check_first(
    e: Engine, postgres: PostgresUrls
):
    """Walk 5 review, M1: n8n holds no error for the execution (it no longer has it, or it ran to
    its end), so nobody can tell which of n8n's own blocks ran before the stop. The answer never
    says that nothing was written."""
    run_id, execution = await e.stopped_at_n8n_s_own_block()
    del e.failures.failed[execution]

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["retry"]["possible"] is True
    assert said["safe_to_retry"].startswith("Check first.")
    assert "Nothing was written" not in said["safe_to_retry"]
    assert "Nothing was written" not in said["what_affected"]


async def test_a_run_n8n_cancelled_while_its_own_post_ran_never_says_nothing_was_written(
    e: Engine, postgres: PostgresUrls
):
    """W7c review, M1: n8n keeps no run data for the block it was running when it cancelled the
    execution, so its post read as never run and Safe to retry said a retry is safe, though a
    start again posts again."""
    run_id, execution = await e.stopped_at_n8n_s_own_block()
    stopped_at(e.records, execution, "canceled", "Slack post")
    read = await N8nWorkflows(e.api, e.h.db).failure(N8nExecutionId(execution))
    assert isinstance(read, FailedExecution)
    e.failures.failed[execution] = read

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["safe_to_retry"] != "Yes. Nothing was written, so a retry is safe."
    assert said["safe_to_retry"].startswith("Check first.")
    assert "“Slack post”" in said["safe_to_retry"]


async def test_a_retry_while_n8n_still_runs_the_execution_is_refused_with_a_next_step(
    e: Engine, postgres: PostgresUrls
):
    """Walk 5 review, M1: a start again would run beside an execution n8n still runs, whose
    blocks may still change or send something."""
    run_id, execution = await e.stopped_at_n8n_s_own_block()
    del e.failures.failed[execution]
    e.failures.running.add(execution)

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert (said["retry"]["possible"], said["next"]) == (False, "wait")
    assert said["safe_to_retry"].startswith("No. ")
    assert "still running in n8n" in said["safe_to_retry"]
    refused = await e.orchestrator.retry(run_id, ALICE)
    assert isinstance(refused, NotRetryable) and "still running in n8n" in refused.detail
    await e.tick(timedelta(seconds=3))
    assert [post["kind"] for post in e.trigger.posts] == ["run_now"], "nothing started again"
    assert e.records.retries == []


async def test_a_run_n8n_waits_in_with_no_time_limit_offers_report_instead_of_waiting(
    e: Engine, postgres: PostgresUrls
):
    """W7c review, minor 4: n8n waits with no time limit for an answer nobody sends a stopped run,
    so the page waited for n8n to end the run, reading again every 3 s with no button."""
    run_id, execution = await e.stopped_at_n8n_s_own_block()
    del e.failures.failed[execution]
    e.failures.waits_for_good.add(execution)
    waits = (
        "This run is still waiting in n8n for an answer, with no time limit, so it can’t be "
        "retried."
    )

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert (said["retry"]["possible"], said["next"]) == (False, "report")
    assert said["safe_to_retry"] == f"No. {waits}"
    assert await e.orchestrator.retry(run_id, ALICE) == NotRetryable(waits)
    await e.tick(timedelta(seconds=3))
    assert [post["kind"] for post in e.trigger.posts] == ["run_now"], "nothing started again"


async def test_safety_a_run_stopped_while_it_waited_for_a_yes_starts_again_and_asks_again(
    e: Engine,
):
    """Spikes, 4 Dec 2026, n8n 2.42.6: n8n's own retry of an execution stopped while our Ask
    waited passes it by No answer, so that branch would run with nobody deciding. Such a run starts
    again from its trigger, where its Ask asks again, and n8n's retry is never asked."""
    run_id, execution = await e.stopped_at_n8n_s_own_block()
    ask = {"name": "Ask an Approver", "type": TYPE_OF["ask"]}
    e.failures.failed[execution] = replace(e.failures.failed[execution], block=ask, waited=True)

    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    await e.tick(timedelta(seconds=3))

    assert e.records.retries == [] and await e.outbox(RETRY) == []
    assert [post["kind"] for post in e.trigger.posts] == ["run_now", "retry"]


async def test_a_start_again_from_the_first_step_never_posts_a_tell_that_already_sent(e: Engine):
    """Walk 5 review, not verified there: a start again is a new execution of the same run, so a
    Tell keyed by its call alone would post again. The run's Tell gives its first answer to every
    later execution of the run, so nothing is posted twice."""
    run_id = await e.start()
    await e.tick()
    first = e.trigger.executions[-1]
    await e.call(first, READ, "Read release")
    told = await e.call(first, TellCall("channel", "result"), "Tell you")
    assert isinstance(told, Told) and told.status == "sent"
    e.stopped_at(first, TOP_STORIES)
    await e.calls.sweep()
    assert isinstance(await e.state(run_id), Failed)

    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    await e.tick(timedelta(seconds=3))
    again = e.trigger.executions[-1]
    assert again != first
    await e.call(again, READ, "Read release")

    assert await e.call(again, TellCall("channel", "result"), "Tell you") == told
    assert len(e.flow.posts) == 1, "posted once"


def in_a_line(*blocks: Mapping[str, Any]) -> dict[str, Any]:
    """An n8n workflow of these blocks, each leading to the next."""
    names = [str(block["name"]) for block in blocks]
    return {
        "name": "Release check",
        "nodes": [dict(block) for block in blocks],
        "connections": {
            a: {"main": [[{"node": b, "type": "main", "index": 0}]]}
            for a, b in zip(names, names[1:], strict=False)
        },
    }


def tell_block(name: str) -> dict[str, Any]:
    return {"name": name, "type": TYPE_OF["tell"], "typeVersion": 1, "parameters": {}}


START_BLOCK = {"name": "Start from the Portal", "type": TYPE_OF["start"], "typeVersion": 1}


@pytest.mark.parametrize(
    ("tell", "top_stories", "safe"),
    [
        (
            "Tell the team",
            False,
            "Check first. A retry starts again from the first step, so “Tell the team” runs again.",
        ),
        (
            "Tell you",
            False,
            "Yes. A retry starts again from the first step of the version in use, which no "
            "longer has “Top stories”, so it doesn’t run again.",
        ),
        (
            "Tell you",
            True,
            "Check first. A retry starts again from the first step, so “Top stories” runs again.",
        ),
    ],
    ids=["tell-renamed", "post-gone", "same-version"],
)
async def test_a_start_again_names_what_the_version_in_use_runs_again(
    e: Engine, postgres: PostgresUrls, tell: str, top_stories: bool, safe: str
):
    """Walk 6, S4-03: a start again runs the version in use, which may not be the one the run
    ran. n8n's own block the run ran runs again only where that version still has it, and a Tell
    answered in the run gives its answer again, so only one the version in use names otherwise
    posts again."""
    run_id = await e.start()
    await e.tick()
    first = e.trigger.executions[-1]
    await e.call(first, READ, "Read release")
    told = await e.call(first, TellCall("channel", "result"), "Tell you")
    assert isinstance(told, Told) and told.status == "sent"
    e.stopped_at(first, TOP_STORIES)
    e.failures.failed[first] = replace(e.failures.failed[first], changed=("Top stories",))
    await e.calls.sweep()
    after_tell = [TOP_STORIES] if top_stories else []
    e.pinned.in_use_workflow = in_a_line(START_BLOCK, READ_BLOCK, tell_block(tell), *after_tell)

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["safe_to_retry"] == safe
    assert said["what_affected"] == (
        "The run stopped at “Top stories”, which may have done part of its work first."
    )


async def started_again_and_stopped(e: Engine) -> tuple[RunId, str, str]:
    """A run whose first execution stopped at n8n's own block, then started again from its trigger
    as a second execution, whose run data starts fresh, which stopped there too."""
    run_id, first = await e.stopped_at_n8n_s_own_block()
    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    await e.tick(timedelta(seconds=3))
    second = e.trigger.executions[-1]
    await e.call(second, READ, "Read release")
    e.stopped_at(second, TOP_STORIES)
    await e.calls.sweep()
    assert isinstance(await e.state(run_id), Failed)
    return run_id, first, second


async def started_again_and_stopped_at_the_write(e: Engine) -> tuple[RunId, str, str]:
    """A run whose first execution stopped at n8n's own block, and whose start again, a second
    execution, stopped at our write while it made the approved changes."""
    run_id, first = await e.stopped_at_n8n_s_own_block()
    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    await e.tick(timedelta(seconds=3))
    second = e.trigger.executions[-1]
    await stop_while_acting(e, run_id, second)
    e.stopped_at(second, {"name": "Make the changes", "type": TYPE_OF["write"]})
    return run_id, first, second


async def test_a_start_again_names_n8n_s_post_an_earlier_execution_of_the_run_made(
    e: Engine, postgres: PostgresUrls
):
    """W7c review, minor 1: a start again makes a new execution whose run data starts fresh, so
    reading only the newest missed the post the first execution made, and Safe to retry said a
    retry is safe though a start again posts again. Lists say what the run's page says."""
    run_id, first, _ = await started_again_and_stopped(e)
    e.failures.failed[first] = replace(e.failures.failed[first], changed=("Slack post",))

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["safe_to_retry"] == (
        "Check first. A retry starts again from the first step, so “Slack post” runs again."
    )
    assert "“Slack post”" in said["what_affected"]
    [listed] = [run for run in await e.orchestrator.list_runs() if run.record.run_id == run_id]
    assert isinstance(listed.retry, CanRetry) and listed.retry.ran == ("Slack post",)


@pytest.mark.parametrize(
    ("first_ran", "safe"),
    [
        (
            ("Slack post",),
            "Check first. “Slack post” ran in an earlier try of this run, and a retry may run it "
            "again.",
        ),
        (
            None,
            "Check first. The platform can’t tell which steps an earlier try of this run ran. A "
            "step that changes or sends something may run again.",
        ),
    ],
    ids=["earlier-post", "earlier-gone-from-n8n"],
)
async def test_n8n_s_retry_after_an_earlier_execution_of_the_run_says_check_first(
    e: Engine, postgres: PostgresUrls, first_ran: tuple[str, ...] | None, safe: str
):
    """W7c review, minor 1: n8n's retry carries the newest execution on, and n8n's post that an
    earlier execution of the run made, which the newest didn't, may run again. An earlier
    execution n8n no longer holds can't be read. Neither says Yes."""
    run_id, first, _ = await started_again_and_stopped_at_the_write(e)
    if first_ran is None:
        del e.failures.failed[first]
    else:
        e.failures.failed[first] = replace(e.failures.failed[first], changed=first_ran)

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["safe_to_retry"] == safe
    assert said["retry"]["possible"] is True


@pytest.mark.parametrize(
    ("unended", "why"),
    [("running", RETRY_STILL_RUNNING), ("unread", RETRY_UNREAD)],
    ids=["running", "unread"],
)
async def test_a_retry_waits_while_any_execution_of_the_run_hasn_t_ended(
    e: Engine, postgres: PostgresUrls, unended: str, why: str
):
    """W7c review, minor 1: a start again would run beside the run's earlier execution, whose
    blocks may still change or send something."""
    run_id, first, _ = await started_again_and_stopped(e)
    getattr(e.failures, unended).add(first)

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["retry"]["possible"] is False
    assert await e.orchestrator.retry(run_id, ALICE) == NotRetryable(why)
    await e.tick(timedelta(seconds=3))
    assert [post["kind"] for post in e.trigger.posts] == ["run_now", "retry"], "nothing started"


async def test_a_queued_retry_waits_while_an_earlier_execution_of_the_run_can_t_be_read(
    e: Engine,
):
    """The checks are made again when n8n is asked, over every execution of the run, as the
    press made them."""
    run_id, first, second = await started_again_and_stopped_at_the_write(e)
    assert await e.orchestrator.retry(run_id, ALICE) == Retried("acting")
    e.failures.unread.add(first)

    await e.tick(timedelta(seconds=3))

    [row] = await e.outbox(RETRY)
    assert row["status"] == "pending" and e.records.retries == []
    e.failures.unread.clear()
    await e.tick(timedelta(seconds=5))
    assert e.records.retries == [second]


async def test_safety_a_draft_s_test_run_never_starts_again(e: Engine):
    """Never the live version through its trigger, nor the draft by hand again: its version
    counted only for the run its record bound, so the next step is a new test run (ADR 0061,
    amended 6 Dec 2026)."""
    e.pinned.on = False
    run_id, _ = await e.stopped_at_n8n_s_own_block(replace(OWN, stops_at_gate=True))

    assert await e.orchestrator.retry(run_id, ALICE) == NotRetryable(DRAFT_TEST_NEW)
    await e.tick(timedelta(seconds=3))
    assert e.trigger.posts == [] and e.records.retries == []
    assert len(e.records.draft_runs) == 1, "never the draft by hand again"


async def failed_test_run(
    e: Engine, checked: str | None = None, beside: bool = False
) -> tuple[RunId, str]:
    """A test run of a paused workflow whose Read failed, as n8n ran the draft by hand. `checked`
    is the draft's version id the platform checked before it, as a test run asked for in the
    Portal holds. `beside`: the test run of a new version beside the one in use, as Deploy to
    live starts for a change or a fix. A draft's test run, which stops at the approval step,
    never starts again: its next step is a new test run (ADR 0061, amended 6 Dec 2026, test 15
    in tests/invariants/test_test_run_writes_nothing.py)."""
    e.pinned.on = False
    target = OWN.n8n
    assert target is not None
    draft = replace(target, draft_version=checked)
    run_id = await e.start(replace(OWN, test=True, stops_at_gate=beside, beside=beside, n8n=draft))
    await e.tick()
    pending = await e.state(run_id)
    assert isinstance(pending, Pending) and pending.claimant is not None
    execution = pending.claimant
    e.sources.down = True
    await e.call(execution, READ, "Read release")
    await e.failed_by_its_deadline(run_id)
    e.sources.down = False
    e.stopped_at(execution, READ_BLOCK)
    return run_id, execution


async def test_safety_a_test_run_stopped_at_one_of_ours_starts_again_from_its_trigger(e: Engine):
    """n8n's own retry picks up at the block that stopped and runs n8n's blocks after it in a run
    that isn't by hand, where n8n may not use their pinned output. So a test run starts again
    from its trigger, as a run by hand of the draft, and the pin check sees every start (DG-PIN)."""
    run_id, _ = await failed_test_run(e)
    assert len(e.records.draft_runs) == 1

    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    await e.tick(timedelta(seconds=3))

    assert e.records.retries == [] and await e.outbox(RETRY) == [], "n8n's own retry is never asked"
    assert len(e.records.draft_runs) == 2, "the draft, run by hand again"


async def test_the_test_run_of_a_version_that_isn_t_live_offers_the_sandbox_copy_not_retry(
    e: Engine, postgres: PostgresUrls
):
    """Walk 12, minor 3, and walk 11, minor 6: a change's test run of a version that never went
    live read "Yes. Nothing was written, so a retry is safe." and offered Retry beside the
    sandbox step. Its deploy decided once that the version doesn't go live, so a retry would run
    the same test again and put nothing live."""
    run_id, _ = await failed_test_run(e, beside=True)

    said = (await troubleshoot(e, postgres, run_id))["answers"]
    refused = await e.orchestrator.retry(run_id, ALICE)
    await e.tick(timedelta(seconds=3))

    assert (said["retry"]["possible"], said["next"]) == (False, "change")
    assert said["safe_to_retry"].startswith("No. A retry can’t put this version live.")
    assert isinstance(refused, NotRetryable)
    assert len(e.records.draft_runs) == 1, "the test isn't run again"


@pytest.mark.parametrize(
    ("unended", "why"),
    [("running", RETRY_STILL_RUNNING), ("unread", RETRY_UNREAD)],
    ids=["running", "unread"],
)
async def test_a_test_run_starts_again_only_once_n8n_has_ended_its_run(
    e: Engine, unended: str, why: str
):
    """W7c review, minor 5: a test run's start again skipped the check that its execution has
    ended, so a new run of the draft could run beside one n8n still ran."""
    run_id, execution = await failed_test_run(e)
    getattr(e.failures, unended).add(execution)

    assert await e.orchestrator.retry(run_id, ALICE) == NotRetryable(why)
    await e.tick(timedelta(seconds=3))
    assert len(e.records.draft_runs) == 1, "nothing started again"


async def troubleshoot(e: Engine, postgres: PostgresUrls, run_id: RunId) -> dict[str, Any]:
    """The AI troubleshooter's answer to the run, through its route, as the Portal reads it."""
    application = app_for(e.h.log, postgres)
    application.state.orchestrator = e.orchestrator
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        got = await client.get(f"/api/v1/runs/{run_id}/troubleshoot", headers=DEV_ALICE)
    assert got.status_code == 200, got.text
    return got.json()


async def test_a_test_run_whose_draft_moved_since_its_check_says_no_before_the_press(
    e: Engine, postgres: PostgresUrls
):
    """Walk 5, M3-03 then M3-14 (run_01M8ZFG139665AKD7H451ZRF1S): a later deploy changed the
    draft the test run was held to. The page said Yes and offered Retry, and the press started
    a run whose start was refused. The answer is No before the press, with Do a test run again,
    and the press starts nothing."""
    run_id, _ = await failed_test_run(e, checked="v1")
    e.records.workflows[WORKFLOW]["versionId"] = "v2"

    said = (await troubleshoot(e, postgres, run_id))["answers"]
    assert (said["retry"]["possible"], said["next"]) == (False, "test_again")
    assert said["safe_to_retry"].startswith("No. ")
    assert "Do a check again" in said["safe_to_retry"]

    refused = await e.orchestrator.retry(run_id, ALICE)
    assert isinstance(refused, NotRetryable) and "Do a check again" in refused.detail
    await e.tick(timedelta(seconds=3))
    assert len(e.records.draft_runs) == 1, "nothing started again"
    assert isinstance(await e.state(run_id), Failed)


async def test_every_read_that_offers_a_retry_says_what_the_press_does(
    e: Engine, postgres: PostgresUrls
):
    """The run view's failure, Home's stopped row and the workflow's last run read the same check
    the press acts on, so none offers a Retry the press would refuse."""
    run_id, _ = await failed_test_run(e, checked="v1")
    e.records.workflows[WORKFLOW]["versionId"] = "v2"

    application = app_for(e.h.log, postgres)
    application.state.orchestrator = e.orchestrator
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        view = (await client.get(f"/api/v1/runs/{run_id}", headers=DEV_ALICE)).json()
    assert (view["state"], view["retryable"]) == ("failed", False)
    [stopped] = (await e.orchestrator.runs_for(ALICE)).stopped
    assert (stopped.run.run_id, stopped.retryable) == (run_id, False)
    last = (await e.orchestrator.newest_runs([OWN.use_case_id], ALICE))[OWN.use_case_id]
    assert (last.run_id, last.retryable) == (run_id, False)

    e.records.workflows[WORKFLOW]["versionId"] = "v1"
    [stopped] = (await e.orchestrator.runs_for(ALICE)).stopped
    last = (await e.orchestrator.newest_runs([OWN.use_case_id], ALICE))[OWN.use_case_id]
    assert stopped.retryable and last.retryable, "the draft is as checked again"


async def test_a_test_run_whose_draft_is_as_checked_still_offers_a_retry(
    e: Engine, postgres: PostgresUrls
):
    run_id, _ = await failed_test_run(e, checked="v1")

    said = (await troubleshoot(e, postgres, run_id))["answers"]
    assert (said["retry"]["possible"], said["next"]) == (True, "retry")
    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    await e.tick(timedelta(seconds=3))
    assert len(e.records.draft_runs) == 2, "the checked draft, run by hand again"


async def stopped_at_the_write_kept_retryable(e: Engine) -> tuple[RunId, str]:
    """Walk 5 (run_01M8ZEY46TV28T20ZEXHHV7JVE): after the yes, n8n finished the execution and no
    step made the change. The run stopped when the engine didn't come back, kept as one that can
    be retried by a release that didn't ask n8n how the execution ended."""
    run_id = await e.start()
    await e.tick()
    execution = e.trigger.executions[-1]
    await stop_while_acting(e, run_id, execution)
    return run_id, execution


async def stop_while_acting(e: Engine, run_id: RunId, execution: str) -> None:
    """The execution asks, is said yes to and makes the approved changes, and the run stops there
    when the engine doesn't come back, kept as one that can be retried."""
    acting = (await e.acting(execution)).state
    assert isinstance(acting, Acting)
    gone = Failure(
        FailureReason.TIMED_OUT,
        "The workflow engine did not come back while the run was acting",
        retryable=True,
    )
    moved = fail(acting, gone)
    async with e.h.db.transaction("orchestration") as uow:
        record = await Store().load_run(uow, run_id, lock=True)
        assert record is not None
        await Store().save_run(uow, record, moved.state)
        await e.h.log.append(uow, run_id, moved.events)


async def test_a_stop_at_the_write_whose_execution_n8n_finished_says_no_before_the_press(
    e: Engine, postgres: PostgresUrls
):
    """n8n retries only an execution that failed, and a run at the write step can't start
    again, so the press asked n8n for a retry it refuses. The answer is No before the press,
    with what to check in Jira, and n8n is never asked."""
    run_id, _ = await stopped_at_the_write_kept_retryable(e)

    said = (await troubleshoot(e, postgres, run_id))["answers"]
    assert (said["retry"]["possible"], said["next"]) == (False, "report")
    assert said["safe_to_retry"].startswith("No. ")
    assert WRITE_STOP_ADVICE in said["safe_to_retry"]

    refused = await e.orchestrator.retry(run_id, ALICE)
    assert isinstance(refused, NotRetryable) and WRITE_STOP_ADVICE in refused.detail
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [] and await e.outbox(RETRY) == []
    assert isinstance(await e.state(run_id), Failed)


def test_the_advice_after_a_stop_at_the_write_fits_any_write():
    """Walk 5 review, minor 1: a workflow's approved change may be n8n's own post or row, not a
    Jira ticket, so the advice asks after the change itself."""
    first = WRITE_STOP_ADVICE.split(". ")[0]
    assert "the approved change" in first


async def test_a_retry_queued_for_an_execution_n8n_has_no_failure_for_is_given_up(e: Engine):
    """A retry an earlier release queued for such a run is given up, not sent to n8n."""
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    async with e.h.db.transaction("orchestration") as uow:
        payload = {"execution_id": execution, "workflow_id": WORKFLOW}
        await Store().enqueue(uow, run_id, RETRY, payload, uow.now)

    await e.tick(timedelta(seconds=3))

    assert e.records.retries == [], "n8n's own retry is never asked"
    [row] = await e.outbox(RETRY)
    assert row["status"] == "given_up" and WRITE_STOP_ADVICE in row["last_error"]


async def test_a_stop_at_the_write_n8n_failed_at_one_of_ours_is_carried_on_by_n8n(e: Engine):
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    e.stopped_at(execution, {"name": "Make the changes", "type": TYPE_OF["write"]})

    assert await e.orchestrator.retry(run_id, ALICE) == Retried("acting")
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [execution]


KEYED = "It checks for an unconfirmed ticket"
"""Safe to retry's claim for a retry at the write step, which holds only where our keyed write
is what runs again."""


async def test_a_retry_at_the_write_that_runs_n8n_s_own_post_again_makes_no_keyed_claim(
    e: Engine, postgres: PostgresUrls
):
    """n8n's retry picks up at n8n's own block that stopped. Our write is keyed, so it never
    makes a second ticket, but n8n's post runs again and may have posted before it stopped."""
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    slack = {"name": "Slack post", "type": RUN_FOR_REAL["Slack post"][0]}
    e.stopped_at(execution, slack)
    e.failures.failed[execution] = replace(e.failures.failed[execution], changed=("Slack post",))

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert (said["retry"]["possible"], said["retry"]["asks_again"]) == (True, False)
    assert KEYED not in said["safe_to_retry"]
    assert said["safe_to_retry"].startswith("Check first.")
    assert "“Slack post”" in said["safe_to_retry"]
    assert await e.orchestrator.retry(run_id, ALICE) == Retried("acting")
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [execution], "n8n's own retry, from the post"


async def let_on_by_its_count(e: Engine, run_id: RunId) -> None:
    """The run stands as one its count let go on with the changes it proposed, so nobody was
    asked (ADR 0070, section 5)."""
    async with e.h.db.transaction("orchestration") as uow:
        record = await Store().load_run(uow, run_id, lock=True)
        assert record is not None and isinstance(record.state, Failed)
        assert isinstance(record.state.resume, ResumeAct)
        resume = replace(record.state.resume, proof=ByCount(CountId("cnt_1")))
        await Store().save_run(uow, record, replace(record.state, resume=resume))


@pytest.mark.parametrize("ran", [("Slack post",), None], ids=["it-ran", "nobody-can-tell"])
async def test_safety_n8n_s_retry_never_makes_uncounted_changes_nobody_was_asked_about(
    e: Engine, postgres: PostgresUrls, ran: tuple[str, ...] | None
):
    """ADR 0070, section 5: a run tried again counts its records again. n8n's retry picks up at
    the post, after the step, so no step would count what the post makes again."""
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    await let_on_by_its_count(e, run_id)
    e.stopped_at(execution, {"name": "Slack post", "type": RUN_FOR_REAL["Slack post"][0]})
    e.failures.failed[execution] = replace(e.failures.failed[execution], changed=ran)

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["retry"]["possible"] is False
    assert said["safe_to_retry"] == f"No. {RETRY_UNCOUNTED}"
    assert await e.orchestrator.retry(run_id, ALICE) == NotRetryable(RETRY_UNCOUNTED)
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [] and await e.outbox(RETRY) == []


@pytest.mark.parametrize("waited", [False, True], ids=["no-failed-step", "stopped-at-a-wait"])
async def test_a_refused_retry_names_no_approval_where_nobody_was_asked(e: Engine, waited: bool):
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    e.stopped_at(execution, {"name": "Make the changes", "type": TYPE_OF["write"]})
    held = e.failures.failed[execution]
    e.failures.failed[execution] = (
        replace(held, waited=True) if waited else replace(held, block=None, end="canceled")
    )
    asked = await e.orchestrator.retry(run_id, ALICE)
    assert isinstance(asked, NotRetryable) and WRITE_STOP_ADVICE in asked.detail

    await let_on_by_its_count(e, run_id)

    unasked = await e.orchestrator.retry(run_id, ALICE)
    assert isinstance(unasked, NotRetryable) and WRITE_STOP_ADVICE_UNASKED in unasked.detail
    assert "approved" not in unasked.detail


async def test_safety_a_retry_pressed_before_n8n_s_record_changed_is_checked_again(e: Engine):
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    await let_on_by_its_count(e, run_id)
    e.stopped_at(execution, {"name": "Make the changes", "type": TYPE_OF["write"]})
    assert await e.orchestrator.retry(run_id, ALICE) == Retried("acting")
    e.stopped_at(execution, {"name": "Slack post", "type": RUN_FOR_REAL["Slack post"][0]})
    e.failures.failed[execution] = replace(e.failures.failed[execution], changed=("Slack post",))

    await e.tick(timedelta(seconds=3))

    [row] = await e.outbox(RETRY)
    assert (row["status"], row["last_error"]) == ("given_up", RETRY_UNCOUNTED)
    assert e.records.retries == []


@pytest.mark.parametrize(
    "block",
    [
        {"name": "Make the changes", "type": TYPE_OF["write"]},
        {"name": "Check", "type": "n8n-nodes-base.if"},
    ],
    ids=["our-write", "changes-nothing"],
)
async def test_a_run_its_count_let_go_on_is_retried_where_no_change_is_made_again(
    e: Engine, block: dict[str, Any]
):
    """Our write finds what an earlier try made, and n8n keeps the post as it ran."""
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    await let_on_by_its_count(e, run_id)
    e.stopped_at(execution, block)
    e.failures.failed[execution] = replace(e.failures.failed[execution], changed=("Slack post",))

    assert await e.orchestrator.retry(run_id, ALICE) == Retried("acting")
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [execution]


async def test_a_retry_at_the_write_that_carries_on_at_our_write_keeps_the_keyed_claim(
    e: Engine, postgres: PostgresUrls
):
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    e.stopped_at(execution, {"name": "Make the changes", "type": TYPE_OF["write"]})

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["safe_to_retry"].startswith("Yes. ") and KEYED in said["safe_to_retry"]


async def test_a_retry_at_the_write_that_carries_on_at_n8n_s_own_block_makes_no_keyed_claim(
    e: Engine, postgres: PostgresUrls
):
    """Walk 5 review, minor 3: n8n's retry picks up at n8n's own block that stopped, which changes
    nothing. Our keyed write isn't what it carries on at, so the answer makes no claim about it."""
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    e.stopped_at(execution, {"name": "Check", "type": "n8n-nodes-base.if"})

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["safe_to_retry"].startswith("Yes. ")
    assert KEYED not in said["safe_to_retry"]


async def test_a_retry_at_the_write_n8n_can_t_say_where_it_carries_on_names_each_post_that_ran(
    e: Engine, postgres: PostgresUrls
):
    """Walk 5 review, minor 1: n8n's record of a crashed or cancelled execution may hold no block
    its retry picks up at. Any of n8n's own blocks that ran and could change or send something
    may then run again, so the answer is Check first and names each."""
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    facts = e.n8n.executions[execution]
    e.failures.failed[execution] = FailedExecution(
        N8nExecutionId(execution), facts, "Make the changes", None, None, ("Slack post",)
    )

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["safe_to_retry"].startswith("Check first.")
    assert "“Slack post”" in said["safe_to_retry"]
    assert KEYED not in said["safe_to_retry"]


@pytest.mark.parametrize("end", ["canceled", "crashed"])
async def test_safety_a_stop_at_the_write_n8n_holds_no_step_for_is_never_n8n_s_retry(
    e: Engine, postgres: PostgresUrls, end: Literal["canceled", "crashed"]
):
    """W7c review, minor 2: n8n's record of a cancelled or crashed execution names no step its
    retry would carry on at, so nobody can say where n8n's retry would go on."""
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    facts = e.n8n.executions[execution]
    e.failures.failed[execution] = FailedExecution(
        N8nExecutionId(execution), facts, None, None, None, (), end=end
    )

    said = (await troubleshoot(e, postgres, run_id))["answers"]
    refused = await e.orchestrator.retry(run_id, ALICE)

    assert said["safe_to_retry"] == f"No. {RETRY_NOTHING_TO_CARRY_ON}"
    assert refused == NotRetryable(RETRY_NOTHING_TO_CARRY_ON)
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [] and await e.outbox(RETRY) == []


async def test_safety_a_stop_at_the_write_while_a_block_waited_is_never_n8n_s_retry(e: Engine):
    run_id, execution = await stopped_at_the_write_kept_retryable(e)
    e.stopped_at(execution, {"name": "Ask an Approver", "type": TYPE_OF["ask"]})
    e.failures.failed[execution] = replace(e.failures.failed[execution], waited=True)

    refused = await e.orchestrator.retry(run_id, ALICE)

    assert isinstance(refused, NotRetryable)
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [] and await e.outbox(RETRY) == []


async def test_safety_a_test_run_that_can_t_start_again_is_never_n8n_s_retry(e: Engine):
    """Only a run that stopped while making changes can't start again, which a test run never
    reaches today. Were one to, it is refused rather than carried on by n8n's retry, which isn't a
    run by hand."""
    run_id, _ = await failed_test_run(e)
    async with e.h.db.transaction("orchestration") as uow:
        record = await Store().load_run(uow, run_id, lock=True)
        assert record is not None and isinstance(record.state, Failed)
        acting = replace(
            record.state, resume=ResumeAct(ProposalId("prop_1"), ByDeploy(ALICE.user_id), 1)
        )
        await Store().save_run(uow, record, acting)

    assert await e.orchestrator.retry(run_id, ALICE) == NotRetryable(TEST_STARTS_AGAIN)
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [] and await e.outbox(RETRY) == []


async def test_safety_a_retry_queued_for_a_test_run_is_never_sent_to_n8n(e: Engine):
    """A retry an earlier release queued from the stop of a test run is given up, not sent."""
    run_id, execution = await failed_test_run(e)
    async with e.h.db.transaction("orchestration") as uow:
        payload = {"execution_id": execution, "workflow_id": WORKFLOW}
        await Store().enqueue(uow, run_id, RETRY, payload, uow.now)

    await e.tick(timedelta(seconds=3))

    assert e.records.retries == [], "n8n's own retry is never asked"
    [row] = await e.outbox(RETRY)
    assert (row["status"], row["last_error"]) == ("given_up", TEST_STARTS_AGAIN)


def cant_run(e: Engine) -> None:
    e.pinned.versions["v1"] = RanVersion("cant_run", Publisher(ALICE.user_id), deployed=DEPLOYED)


def by_someone_unknown(e: Engine) -> None:
    e.pinned.versions["v1"] = RanVersion("can_run", Publisher(None), deployed=DEPLOYED)


def tried_beside(e: Engine) -> None:
    """The draft an Approver said yes to, tried beside the version in use, counts only for its
    test run."""
    e.pinned.versions["v1"] = RanVersion("can_run", None)


def paused(e: Engine) -> None:
    e.pinned.on = False


def deleted(e: Engine) -> None:
    e.pinned.gone.add(WORKFLOW)


@pytest.mark.parametrize(
    ("since", "said"),
    [
        (cant_run, "This version failed the check, so the run can’t be retried."),
        (
            by_someone_unknown,
            "Someone we don’t know published this version, so the run can’t be retried.",
        ),
        (tried_beside, "This version isn’t live, so the run can’t be retried."),
        (paused, "This workflow is not on, so the run can’t be retried."),
        (deleted, "This workflow was deleted, so the run can’t be retried."),
    ],
)
async def test_safety_a_retry_is_refused_before_n8n_is_asked_when_its_first_call_would_be(
    e: Engine, since: Callable[[Engine], None], said: str
):
    """The checks the first call of a run makes, made again before n8n is asked to carry it on:
    the version as the sweep graded it, whether the workflow is on, and whether it was deleted."""
    run_id, _ = await e.failed_run()
    since(e)

    assert await e.orchestrator.retry(run_id, ALICE) == NotRetryable(said)
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [] and await e.outbox(RETRY) == []
    assert [post["kind"] for post in e.trigger.posts] == ["run_now"]
    assert isinstance(await e.state(run_id), Failed)


@pytest.mark.parametrize(
    ("since", "said"),
    [
        (paused, "This workflow is not on, so the run can’t be retried."),
        (deleted, "This workflow was deleted, so the run can’t be retried."),
        (cant_run, "This version failed the check, so the run can’t be retried."),
    ],
)
async def test_safety_a_retry_is_checked_again_when_n8n_is_asked_after_the_delay(
    e: Engine, since: Callable[[Engine], None], said: str
):
    """The safety review's m2: a pause or a delete in the seconds between the press and the
    retry stops it, as it stops a run's first call."""
    run_id, _ = await e.failed_run()
    assert await e.orchestrator.retry(run_id, ALICE) == Retried("pending")
    since(e)

    await e.tick(timedelta(seconds=3))

    assert e.records.retries == [], "n8n was never asked"
    [row] = await e.outbox(RETRY)
    assert (row["status"], row["last_error"]) == ("given_up", said)
    assert isinstance(await e.state(run_id), Failed)


async def test_a_retry_n8n_can_t_say_where_stopped_at_the_delay_is_asked_again_later(e: Engine):
    run_id, execution = await e.failed_run()
    await e.orchestrator.retry(run_id, ALICE)
    e.failures.unread.add(execution)
    await e.tick(timedelta(seconds=3))
    [row] = await e.outbox(RETRY)
    assert row["status"] == "pending" and e.records.retries == []

    e.failures.unread.clear()
    await e.tick(timedelta(seconds=5))
    assert e.records.retries == [execution]


async def test_a_retry_while_n8n_can_t_say_where_the_run_stopped_asks_again_later(
    e: Engine, postgres: PostgresUrls
):
    """Said before the press as after it, so neither claims a retry was tried."""
    run_id, execution = await e.failed_run()
    e.failures.unread.add(execution)
    unread = "n8n can’t be read just now, so the run can’t be retried yet. Try again in a minute."

    said = (await troubleshoot(e, postgres, run_id))["answers"]
    refused = await e.orchestrator.retry(run_id, ALICE)

    assert said["safe_to_retry"] == f"No. {unread}"
    assert refused == NotRetryable(unread)
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == [] and await e.outbox(RETRY) == []


async def test_a_refused_retry_still_says_which_of_n8n_s_blocks_ran(
    e: Engine, postgres: PostgresUrls
):
    """Walk 8, S3-40 and S1e-07: what ran is a fact of the run, not of whether a retry is allowed.
    A paused workflow's Code block that ran read "Nothing was written." """
    run_id, execution = await e.stopped_at_n8n_s_own_block()
    e.failures.failed[execution] = replace(
        e.failures.failed[execution], changed=("Code in JavaScript",)
    )
    paused(e)

    said = (await troubleshoot(e, postgres, run_id))["answers"]

    assert said["retry"]["possible"] is False
    assert "“Code in JavaScript”" in said["what_affected"]
    assert "Nothing was written" not in said["what_affected"]


RETRY_REFUSALS = (
    RETRY_DELETED,
    RETRY_NOT_ON,
    RETRY_UNKNOWN_PUBLISHER,
    RETRY_VERSION_FAILED,
    RETRY_UNREAD,
    RETRY_NOTHING_TO_CARRY_ON,
    RETRY_STILL_RUNNING,
    RETRY_WAITS_WITHOUT_LIMIT,
    RETRY_PAST_A_WAIT,
    NOT_CHECKED,
    NO_EXECUTION,
    TEST_STARTS_AGAIN,
    *(start.retry.why for start in (NO_START, DRAFT_MOVED, DRAFT_GONE)),
)
"""Every reason the platform gives for refusing a retry, which Safe to retry shows."""


def test_every_reason_a_retry_is_refused_reads_with_curly_apostrophes():
    """Safe to retry shows each in the Portal, before the press as after it."""
    for words in RETRY_REFUSALS:
        assert "'" not in words and "\u2014" not in words, words


def test_no_reason_a_retry_is_refused_sends_anyone_to_n8n():
    """Spike, 4 Dec 2026, n8n 2.42.6: n8n's own Retry passes our Ask an Approver by its No answer
    exit with nobody deciding, so nothing sends a person to n8n to retry or stop a run. Each
    reason says only what the person can do here."""
    for words in RETRY_REFUSALS:
        assert "n8n access" not in words and "stop it" not in words, words


async def test_a_start_names_its_kind_and_a_test_run_never_goes_to_the_trigger(e: Engine):
    await e.start()
    await e.start(replace(OWN, test=True))
    starts = [row["payload"]["kind"] for row in await e.outbox(START)]
    assert starts == ["run_now", "test"]


async def test_the_agent_runs_the_card_the_use_case_pinned_and_knows_the_last_run_s_day(
    e: Engine,
):
    """An Operator may save a newer version of the card. The use case runs the one it pinned."""
    spec = replace(OWN, task=CardsTask((CardRun(PINNED, {"Project": "MOCK"}, {}),)))
    e.pinned.spec = spec
    first = await e.start(spec)
    await e.tick()
    async with e.h.db.transaction("orchestration") as uow:
        record = await Store().load_run(uow, first)
        assert record is not None
        await Store().save_run(uow, record, Succeeded(first, Outcome.NOTHING_TO_WRITE, ()))
    e.h.advance(timedelta(days=1))
    await e.start(spec)
    await e.tick()
    execution = e.trigger.executions[-1]
    await e.call(execution, AgentCall(CARD.id, {"Project": "MOCK"}), "Compare")
    assert e.pinned.ran == [PINNED]
    [request] = e.h.agent.requests
    assert isinstance(request.inputs, CardsInputs)
    assert [agent.card.version for agent in request.inputs.agents] == [3]
    assert request.carry_forward.last_run_on == NOW.astimezone(TEAM_TIME_ZONE).date()


def test_safety_a_schedule_never_starts_a_workflow_that_is_not_on():
    """Our records decide, whatever n8n has live: a publish that never finished, or a pause n8n
    did not take."""
    facts = ExecutionFacts(WORKFLOW, "trigger", None, None, "v1")
    version = RanVersion("can_run", Publisher(UserId("alice")), deployed=DEPLOYED)
    assert decide_link(facts, None, None, version, NOW, on=False) == NOT_ON
    assert decide_link(facts, None, None, version, NOW) == NewRun(UserId("alice"), "schedule")


async def test_safety_a_test_run_runs_only_the_draft_the_platform_checked(e: Engine):
    """The draft could change between the check and the run, so the run is held to the draft's
    version id at the check, and one changed since does not start (ADR 0045, as amended)."""
    target = OWN.n8n
    assert target is not None
    checked = replace(OWN, stops_at_gate=True, n8n=replace(target, draft_version="v0"))
    await e.start(checked)
    await e.tick()
    assert e.records.draft_runs == [], "the draft is v1 now, not the v0 that was checked"
    await e.start(replace(checked, n8n=replace(target, draft_version="v1")))
    await e.tick()
    assert len(e.records.draft_runs) == 1


async def test_a_list_asks_n8n_about_its_stopped_runs_together_and_waits_only_briefly(e: Engine):
    """Walk 5 review, minor 4: Home, the Workflows list and the run lists read the retry check of
    each stopped run. They ask n8n about the runs together, and a run n8n doesn't answer for in
    time offers no Retry there."""
    stopped = [await e.stopped_at_n8n_s_own_block() for _ in range(3)]
    for _, execution in stopped:
        e.failures.held[execution] = asyncio.Event()

    with anyio.fail_after(10):
        runs = await e.orchestrator.list_runs()

    assert e.failures.most_at_once == 3, "asked together"
    assert [run.retry for run in runs] == [NOT_CHECKED_IN_TIME] * 3
    for event in e.failures.held.values():
        event.set()
    assert all(isinstance(run.retry, CanRetry) for run in await e.orchestrator.list_runs())


@dataclass
class OneCheckBreaks:
    """The platform's retry checks, where the check of one execution raises, as a bug in it
    would."""

    checks: NodeCalls
    breaks: str

    async def retry_from(
        self,
        workflow_id: str,
        execution: N8nExecutionId | None,
        test: bool,
        starts_again: bool,
        earlier: Sequence[N8nExecutionId],
    ) -> RetryFrom | CannotRetry:
        if execution == self.breaks:
            raise RuntimeError("the check broke")
        return await self.checks.retry_from(workflow_id, execution, test, starts_again, earlier)


async def test_a_list_still_lists_every_run_when_one_run_s_retry_check_breaks(
    e: Engine, caplog: pytest.LogCaptureFixture
):
    """W7c review, minor 8: one check that raised failed the whole list, so Home and the
    Workflows list failed for one run. That run offers no Retry there, the others still do, and
    the error is logged, never left for asyncio to call unretrieved."""
    stopped = [await e.stopped_at_n8n_s_own_block() for _ in range(3)]
    broken, execution = stopped[1]
    e.orchestrator.serve_retries(OneCheckBreaks(e.calls, execution))

    with caplog.at_level(logging.WARNING):
        runs = {run.record.run_id: run.retry for run in await e.orchestrator.list_runs()}
        gc.collect()

    assert runs[broken] == CannotRetry(NOT_CHECKED)
    assert all(isinstance(runs[run_id], CanRetry) for run_id, _ in stopped if run_id != broken)
    assert broken in caplog.text and "the check broke" in caplog.text
    assert "never retrieved" not in caplog.text


async def test_a_run_s_own_page_waits_for_its_retry_check(e: Engine):
    """Only a list gives up on a slow check. The run's page says what the press would do."""
    run_id, execution = await e.stopped_at_n8n_s_own_block()
    e.failures.held[execution] = asyncio.Event()

    page = asyncio.ensure_future(e.orchestrator.get_run(run_id))
    await asyncio.sleep(RETRY_POLICY.list_check_wait.total_seconds() + 0.5)
    assert not page.done(), "still checking"
    e.failures.held[execution].set()

    detail = await page
    assert detail is not None and isinstance(detail.retry, CanRetry)


async def test_only_an_operator_can_check_the_stopped_jira_action_without_resuming_it(
    e: Engine,
    postgres: PostgresUrls,
    monkeypatch: pytest.MonkeyPatch,
):
    attempts: list[tuple[WriteAction, WriteKey]] = []
    checks: list[tuple[WriteAction, WriteKey]] = []

    async def lose_reply(action: WriteAction, key: WriteKey) -> str:
        attempts.append((action, key))
        raise WriteUnconfirmed("Jira did not answer.")

    async def find(action: WriteAction, key: WriteKey) -> str | None:
        checks.append((action, key))
        if len(checks) == 1:
            raise WriteUnconfirmed("Cannot reach Jira.")
        return None if len(checks) == 2 else "MOCK-1"

    monkeypatch.setattr(e.flaky, "execute", lose_reply)
    monkeypatch.setattr(e.flaky, "check_existing", find, raising=False)
    run = await e.start()
    await e.tick()
    execution = e.trigger.executions[-1]
    await e.acting(execution)
    app = app_for(e.h.log, postgres)
    app.state.orchestrator = e.orchestrator
    path = f"/api/v1/runs/{run}/jira-status"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as reader:
        assert (await reader.get(path, headers=DEV_ALICE)).status_code == 409
        await e.write(execution)
        e.stopped_at(execution, {"name": "Make the changes", "type": TYPE_OF["write"]})
        before = await e.h.kinds(run)
        assert (await reader.get(path, headers={"X-Dev-User": "bob"})).status_code == 403
        assert (await reader.get(path, headers=DEV_ALICE)).status_code == 503
        assert (await reader.get(path, headers=DEV_ALICE)).json() == {"reference": None}
        assert (await reader.get(path, headers=DEV_ALICE)).json() == {"reference": "MOCK-1"}
        assert len(attempts) == 1 and checks == attempts * 3
        assert await e.h.kinds(run) == before
        assert (await reader.get(f"/api/v1/runs/{run}", headers=DEV_ALICE)).json()[
            "state"
        ] == "failed"
