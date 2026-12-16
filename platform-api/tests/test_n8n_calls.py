import json
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from platform_api.orchestration.agents import (
    REPORT_LIMIT,
    CardBlock,
    CardInput,
    CardSpec,
    CarryForward,
    ProposedIntentIn,
    TaskOutput,
)
from platform_api.orchestration.cards import card_bindings
from platform_api.orchestration.jira import PRACTICE_SITE
from platform_api.orchestration.missing_fields import MissingField
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import (
    ANOTHER_EXECUTION,
    ASKED_BYTES_LIMIT,
    BY_HAND,
    NOT_DEPLOYED_VERSION,
    NOT_OURS,
    START_EXPIRED,
    START_LIFETIME,
    START_OTHER_WORKFLOW,
    START_UNKNOWN,
    START_USED,
    UNKNOWN_PUBLISHER,
    UNKNOWN_START,
    VERSION_FAILED,
    WATCHLIST_CHECKER,
    WATCHLIST_PLACE,
    AgentCall,
    AgentToRun,
    Answer,
    AskCall,
    AskStep,
    CannotRun,
    Deployed,
    ExecutionFacts,
    IssuedStart,
    NodeCall,
    NodeCatalog,
    NodeOption,
    NotFoundAtSource,
    NothingToRun,
    OwnWorkflow,
    ProposeCall,
    Publisher,
    RanVersion,
    ReadCall,
    ReadFailed,
    ReadItems,
    ReadRefused,
    RecordCall,
    Recorded,
    Refused,
    SettingsCheck,
    TryLater,
    Work,
    WorkflowFacts,
    WriteEntry,
    check_start,
    no_answer,
    run_stopped,
    start_signature,
)
from platform_api.orchestration.n8n_starts import issue_start
from platform_api.orchestration.runs import (
    DEADLINES,
    AwaitingApproval,
    Failed,
    FailureReason,
    Pending,
    Skipped,
    Working,
    working_on,
)
from platform_api.orchestration.spec import CardRun
from platform_api.orchestration.store import RunRecord, Store
from platform_api.shared import ApprovalId, N8nExecutionId, ProposalId, RunId, UserId
from tests.conftest import PostgresUrls
from tests.support import NOW, SPEC
from tests.test_orchestrator import Harness, mint, open_harness

pytestmark = pytest.mark.anyio

WORKFLOW = "wf_7"
WATCHLIST_WORKFLOW = "wf_watch"
OTHER_WORKFLOW = "wf_8"
ALICE, BOB, DAVE = UserId("alice"), UserId("bob"), UserId("dave")
REPO = "langchain-ai/langgraph"
RELEASE = {"kind": "release", "id": "1.2.16", "tag": "1.2.16"}
CARD = CardSpec(
    id="crd_compare",
    version=1,
    name="Compare",
    purpose="Compares releases.",
    inputs=[CardInput(name="Project", kind="jira_project")],
    blocks=[
        CardBlock(say="Read.", tool="github.read_releases"),
        CardBlock(say="Raise.", tool="jira.create_ticket"),
    ],
)
CARD_RUN = CardRun(CARD, {"Project": "MOCK"}, card_bindings(CARD, {"Project": "MOCK"}))
JIRA = WriteEntry(
    "jira.create_ticket",
    "Create a Jira ticket",
    "jira",
    "create_ticket",
    "project",
    (NodeOption("MOCK", "MOCK"),),
)
DEPLOYED = Deployed(
    "dep_v1", ALICE, {}, asks={"Ask for a yes": AskStep(1, (), after_a_proposal=True)}
)
"""The record that makes a version deployed: Alice pressed Deploy to live, and an Approver is asked
before every write, as for every version until DG10. Propose a change comes before its step."""
SAFE_BY_ALICE = RanVersion("can_run", Publisher(ALICE), deployed=DEPLOYED)


@dataclass
class FakeN8n:
    executions: dict[str, ExecutionFacts] = field(default_factory=dict[str, ExecutionFacts])
    calling: dict[str, str] = field(default_factory=dict[str, str])
    """The block that calls our API now in each execution, which n8n runs now, as the
    harnesses set it. A block a test pins in ExecutionFacts.running wins."""

    async def execution(self, execution_id: N8nExecutionId) -> ExecutionFacts | None:
        facts = self.executions.get(execution_id)
        if facts is None or facts.running is not None:
            return facts
        return replace(facts, running=self.calling.get(execution_id))


@dataclass
class FakeWorkflows:
    versions: dict[str, RanVersion] = field(default_factory=lambda: {"v1": SAFE_BY_ALICE})
    release_of: str | None = None
    gone: set[str] = field(default_factory=set[str])
    """Workflows whose use case was deleted."""
    recorded: WorkflowFacts | None = None
    """The use case builder's own facts, which find each version by its deploy records, for a
    test that needs them in place of `versions`."""
    in_use_workflow: Mapping[str, Any] | None = None
    """The n8n workflow of the version in use, when a test names one."""

    async def workflow(self, n8n_workflow_id: str) -> OwnWorkflow | NothingToRun | None:
        if n8n_workflow_id not in (WORKFLOW, OTHER_WORKFLOW):
            return None
        return OwnWorkflow(SPEC)

    async def in_use(self, n8n_workflow_id: str) -> Mapping[str, Any] | None:
        return self.in_use_workflow

    async def version(
        self, n8n_workflow_id: str, version_id: str, settings: SettingsCheck
    ) -> RanVersion | None:
        if self.recorded is not None:
            return await self.recorded.version(n8n_workflow_id, version_id, settings)
        return self.versions.get(version_id)

    async def test_starting(self, n8n_workflow_id: str) -> bool:
        return False

    async def agents(self) -> Sequence[NodeOption]:
        return [NodeOption(CARD.id, CARD.name)]

    async def watchlist(self, n8n_workflow_id: str) -> bool:
        return n8n_workflow_id == WATCHLIST_WORKFLOW

    async def deleted(self, n8n_workflow_id: str) -> bool:
        return n8n_workflow_id in self.gone

    async def agent_inputs(self, agent_id: str) -> Sequence[CardInput]:
        return CARD.inputs if agent_id == CARD.id else []

    async def agent_run(
        self, agent_id: str, values: Mapping[str, str], pinned: CardSpec | None = None
    ) -> AgentToRun | CannotRun | None:
        if agent_id != CARD.id:
            return None
        if "Project" not in values:
            return CannotRun(
                "“Compare” needs “Project”, so our platform knows where its change goes."
            )
        return AgentToRun(CARD_RUN, self.release_of)


@dataclass
class FakeSources:
    items: list[dict[str, Any]] = field(default_factory=lambda: [RELEASE])
    down: bool = False
    gone: bool = False
    refusing: str | None = None
    reads: list[tuple[str, str, str | None]] = field(
        default_factory=list[tuple[str, str, str | None]]
    )

    async def places(self, source: str) -> Sequence[NodeOption]:
        return [NodeOption(REPO, "LangGraph")] if source == "github_releases" else []

    async def read(
        self, source: str, place: str, query: str | None
    ) -> ReadItems | ReadFailed | ReadRefused | NotFoundAtSource:
        self.reads.append((source, place, query))
        if self.gone:
            return NotFoundAtSource("GitHub", place)
        if self.refusing is not None:
            return ReadRefused(self.refusing)
        return no_answer("GitHub", 503) if self.down else self.items


@dataclass
class Calls:
    h: Harness
    n8n: FakeN8n
    workflows: FakeWorkflows
    sources: FakeSources
    calls: NodeCalls

    def started(
        self,
        execution: str,
        mode: str = "trigger",
        *,
        retry_of: str | None = None,
        nonce: str | None = None,
        version: str | None = "v1",
        workflow: str = WORKFLOW,
    ) -> None:
        self.n8n.executions[execution] = ExecutionFacts(
            workflow,
            mode,
            None if retry_of is None else N8nExecutionId(retry_of),
            nonce,
            version,
        )

    async def call(
        self, execution: str, work: Work | None = None, node: str = "Read release"
    ) -> object:
        work = work or ReadCall("github_releases", REPO, None)
        self.n8n.calling[execution] = node
        return await self.calls.call(NodeCall(N8nExecutionId(execution), node, work))

    async def runs(self) -> list[RunRecord]:
        async with self.h.db.transaction("orchestration") as uow:
            return await Store().list_runs(uow)

    async def only_run(self) -> RunRecord:
        [run] = await self.runs()
        return run

    async def kinds(self, run_id: RunId) -> list[str]:
        return await self.h.kinds(run_id)

    async def pending_run(self, run_id: str = "run_portal") -> RunId:
        run = RunId(run_id)
        record = RunRecord(run, SPEC, BOB, NOW, NOW, 1, Pending(run, 1, None, NOW), (), None)
        async with self.h.db.transaction("orchestration") as uow:
            await Store().insert_run(uow, record, f"portal:{run_id}")
        return run

    async def node_calls(self) -> list[dict[str, Any]]:
        async with self.h.db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT execution_id, node_name, run_id, outcome, attempts, status, actions "
                    "FROM orchestration.node_calls ORDER BY execution_id, node_name"
                )
            ).fetchall()
        return [dict(row) for row in rows]


@pytest.fixture
async def t(postgres: PostgresUrls) -> AsyncIterator[Calls]:
    async with open_harness(postgres) as h:
        n8n, workflows, sources = FakeN8n(), FakeWorkflows(), FakeSources()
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
        )
        yield Calls(h, n8n, workflows, sources, calls)


async def test_a_scheduled_first_call_makes_a_run_of_the_publisher_and_reads(t: Calls):
    t.started("101")
    assert await t.call("101") == Answer((RELEASE,))
    run = await t.only_run()
    assert (run.started_by, run.spec.trigger) == (ALICE, "schedule")
    assert run.state == working_on(run.run_id, N8nExecutionId("101"), 1, NOW)
    assert await t.kinds(run.run_id) == ["run_created", "execution_linked", "read"]
    assert t.sources.reads == [("github_releases", REPO, None)]


async def test_a_webhook_execution_without_a_start_is_refused_and_credited_to_nobody(t: Calls):
    """Run now and our Start from the Portal arrive as webhook, and each carries a start our API
    issued. Only the Schedule Trigger's run is credited to the publisher."""
    t.started("101", "webhook")
    assert await t.call("101") == UNKNOWN_START
    assert await t.runs() == []
    assert t.sources.reads == []


@pytest.mark.parametrize(
    "work",
    [
        ReadCall("github_releases", "someone/else", None),
        ReadCall("jira_tickets", "OPS", "statusCategory = Done"),
        ReadCall("confluence_page", "987654", None),
    ],
)
async def test_a_read_of_a_place_no_list_holds_goes_to_its_source_which_its_key_decides(
    t: Calls, work: ReadCall
):
    """Our Read block reads what its key can reach (ADR 0061, section 4): no list of places
    stops it before its source is asked."""
    t.started("101")
    assert await t.call("101", work) == Answer((RELEASE,))
    assert t.sources.reads == [(work.source, work.place, work.query)]


@pytest.mark.parametrize(
    ("work", "refused"),
    [
        pytest.param(
            ReadCall("gitlab_issues", "team/repo", None),
            "Our platform does not know the source “gitlab_issues”.",
            id="read-source",
        ),
        pytest.param(
            AgentCall("crd_unknown", {}),
            "Our platform does not know the agent “crd_unknown”.",
            id="agent",
        ),
        pytest.param(
            ProposeCall("http.request", "MOCK", "t", "b", None),
            "Our platform does not know the change “http.request”.",
            id="propose-action",
        ),
        pytest.param(
            ProposeCall("jira.create_ticket", "PROD", "t", "b", None),
            "Our platform does not know the place “PROD”.",
            id="propose-place",
        ),
        pytest.param(
            AgentCall(CARD.id, {"Project": "PROD"}),
            "Our platform does not know the place “PROD”.",
            id="agent-write-target",
        ),
        pytest.param(
            AgentCall(CARD.id, {"Project": "MOCK", "Repo": "evil/repo"}),
            "Our platform does not know the input “Repo”.",
            id="agent-input",
        ),
    ],
)
async def test_an_unknown_option_id_is_refused_and_nothing_is_read_run_or_proposed(
    t: Calls, work: Work, refused: str
):
    t.started("101")
    assert await t.call("101", work) == Refused(422, refused)
    assert t.sources.reads == []
    assert t.h.agent.requests == []
    [row] = await t.node_calls()
    run = await t.only_run()
    assert (row["run_id"], row["outcome"], row["actions"]) == (run.run_id, "refused", [])


async def test_nothing_is_kept_for_an_execution_n8n_does_not_know(t: Calls):
    """The catalog is asked only once n8n vouches for the execution, so a caller with the node
    key alone leaves no row behind, whatever it names."""
    unknown_place = ReadCall("github_releases", "evil/repo", None)
    assert isinstance(await t.call("999", unknown_place), TryLater)
    assert await t.node_calls() == []
    assert await t.runs() == []


async def test_a_repeat_of_a_block_with_other_content_is_refused_and_changes_nothing(t: Calls):
    t.started("101")
    first = await t.call("101")
    other_place = ReadCall("github_releases", "langchain-ai/langchain", None)
    changed = Refused(409, "This block already called with other content in this execution.")
    assert await t.call("101", other_place) == changed
    assert await t.call("101", AgentCall(CARD.id, {})) == changed, "another kind, same name"
    [row] = await t.node_calls()
    assert (row["outcome"], row["attempts"]) == ("answered", 1)
    assert await t.call("101") == replace(first, replayed=True)  # type: ignore[arg-type]
    assert len(t.sources.reads) == 1


async def test_a_refusal_n8n_repeats_gets_the_same_answer_and_is_kept_once(t: Calls):
    t.started("101")
    unknown_source = ReadCall("gitlab_issues", "team/repo", None)
    first = await t.call("101", unknown_source)
    assert await t.call("101", unknown_source) == first
    assert await t.call("101", unknown_source) == first
    [row] = await t.node_calls()
    assert (row["outcome"], row["status"], row["attempts"]) == ("refused", 422, 3)


async def test_a_run_while_an_earlier_one_waits_for_a_yes_is_skipped(t: Calls):
    waiting = RunId("run_waiting")
    state = AwaitingApproval(waiting, ProposalId("prp_w"), ApprovalId("apr_w"))
    async with t.h.db.transaction("orchestration") as uow:
        await Store().insert_run(
            uow, RunRecord(waiting, SPEC, ALICE, NOW, NOW, 1, state, (), None), "earlier"
        )
    t.started("101")
    assert await t.call("101") == Answer(())
    [skipped] = [run for run in await t.runs() if run.run_id != waiting]
    assert skipped.state == Skipped(skipped.run_id, waiting)
    assert await t.kinds(skipped.run_id) == ["run_created", "execution_linked", "run_skipped"]
    assert t.sources.reads == []
    assert await t.call("101", node="Compare", work=AgentCall(CARD.id, {})) == Answer(())
    assert t.h.agent.requests == [], "a skipped run runs no agent either"


async def test_a_version_published_by_someone_we_dont_know_stops_before_anything_runs(t: Calls):
    t.workflows.versions["v2"] = RanVersion("can_run", Publisher(None), deployed=DEPLOYED)
    t.started("101", version="v2")
    assert await t.call("101") == UNKNOWN_PUBLISHER
    assert await t.runs() == []
    assert t.sources.reads == []


@pytest.mark.parametrize(
    ("version", "refused"),
    [
        pytest.param(
            RanVersion("cant_run", Publisher(ALICE), deployed=DEPLOYED),
            VERSION_FAILED,
            id="failed-the-check",
        ),
        pytest.param(None, NOT_DEPLOYED_VERSION, id="not-deployed"),
    ],
)
async def test_a_version_that_may_not_run_stops_before_reading_and_says_why(
    t: Calls, version: RanVersion | None, refused: Refused
):
    if version is not None:
        t.workflows.versions["v2"] = version
    t.started("101", version="v2")
    assert await t.call("101") == refused
    assert await t.runs() == []
    assert t.sources.reads == []


async def test_a_workflow_that_is_not_ours_is_refused(t: Calls):
    t.started("101", workflow="wf_someone_elses")
    assert await t.call("101") == NOT_OURS
    assert await t.runs() == []


async def test_a_run_by_hand_in_n8n_is_refused(t: Calls):
    """Nobody works in the platform's n8n (ADR 0058, decision 5), so nobody runs a workflow by
    hand there."""
    t.started("101", "manual")
    assert await t.call("101") == BY_HAND
    assert await t.runs() == []


async def test_a_start_links_the_pending_run_it_was_issued_for_and_is_used_once(t: Calls):
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "run_now", WORKFLOW, "hook-1")
    t.started("101", "webhook", nonce=str(start.body["nonce"]))
    assert await t.call("101") == Answer((RELEASE,))
    run = await t.only_run()
    assert (run.run_id, run.started_by) == (run_id, BOB)
    assert isinstance(run.state, Working) and run.state.execution == "101"


async def test_a_replayed_start_is_refused_and_starts_nothing(t: Calls):
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "run_now", WORKFLOW, "hook-1")
    nonce = str(start.body["nonce"])
    t.started("101", "webhook", nonce=nonce)
    t.started("102", "webhook", nonce=nonce)
    await t.call("101")
    assert await t.call("102") == START_USED
    [run] = await t.runs()
    assert isinstance(run.state, Working) and run.state.execution == "101"
    assert len(t.sources.reads) == 1


def test_a_start_used_once_is_refused_by_our_own_record():
    used = IssuedStart("start_1", RunId("run_1"), "run_now", WORKFLOW, NOW, N8nExecutionId("101"))
    assert check_start(used, WORKFLOW, NOW) == START_USED
    assert check_start(replace(used, used_by=None), WORKFLOW, NOW) == replace(used, used_by=None)


async def test_only_one_execution_can_use_a_start(t: Calls):
    run_id = await t.pending_run()
    async with t.h.db.transaction("orchestration") as uow:
        start = await CallBook().issue_start(uow, run_id, "run_now", WORKFLOW)
        assert await CallBook().use_start(uow, start.nonce, N8nExecutionId("101"))
        assert not await CallBook().use_start(uow, start.nonce, N8nExecutionId("102"))


async def test_a_forged_start_is_refused_and_never_taken_for_a_trigger(t: Calls):
    t.started("101", "webhook", nonce="start_made_up")
    assert await t.call("101") == START_UNKNOWN
    assert await t.runs() == []


async def test_a_start_made_for_another_workflow_is_refused_and_stays_unused(t: Calls):
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "run_now", WORKFLOW, "hook-1")
    nonce = str(start.body["nonce"])
    t.started("101", "webhook", nonce=nonce, workflow=OTHER_WORKFLOW)
    assert await t.call("101") == START_OTHER_WORKFLOW
    assert isinstance((await t.only_run()).state, Pending)
    t.started("102", "webhook", nonce=nonce)
    assert await t.call("102") == Answer((RELEASE,)), "its own workflow can still use it"


async def test_an_expired_start_is_refused(t: Calls):
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "run_now", WORKFLOW, "hook-1")
    t.h.advance(START_LIFETIME + timedelta(seconds=1))
    t.started("101", "webhook", nonce=str(start.body["nonce"]))
    assert await t.call("101") == START_EXPIRED


async def test_a_start_for_a_version_that_failed_the_check_stops_its_pending_run(t: Calls):
    t.workflows.versions["v2"] = RanVersion("cant_run", Publisher(ALICE), deployed=DEPLOYED)
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "run_now", WORKFLOW, "hook-1")
    t.started("101", "webhook", nonce=str(start.body["nonce"]), version="v2")
    assert await t.call("101") == VERSION_FAILED
    run = await t.only_run()
    assert isinstance(run.state, Failed)
    assert run.state.failure.reason is FailureReason.SAFETY_DENIED
    assert not run.state.failure.retryable
    assert t.sources.reads == []
    [stop] = [e for e in await t.h.log.read_after(run_id, 0) if e.kind == "run_failed"]
    assert stop.data.model_dump()["block"] == "Read release", "the block whose call was refused"


async def test_a_start_stopped_at_record_the_run_names_that_block(t: Calls):
    t.workflows.versions["v2"] = RanVersion("cant_run", Publisher(ALICE), deployed=DEPLOYED)
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "test", WORKFLOW, "hook-1")
    t.started("101", "manual", nonce=str(start.body["nonce"]), version="v2")
    assert await t.call("101", RECORD, "Record the run") == VERSION_FAILED
    [stop] = [e for e in await t.h.log.read_after(run_id, 0) if e.kind == "run_failed"]
    assert stop.data.model_dump()["block"] == "Record the run"


async def test_a_retry_joins_its_original_run_and_gets_the_blocks_earlier_answers(t: Calls):
    t.started("101")
    await t.call("101")
    t.h.advance(DEADLINES[Working] + timedelta(seconds=1))
    await t.h.orchestrator.tick()
    run = await t.only_run()
    assert isinstance(run.state, Failed) and run.state.failure.retryable
    t.started("102", "retry", retry_of="101")
    assert await t.call("102") == Answer((RELEASE,), replayed=True)
    joined = await t.only_run()
    assert joined.run_id == run.run_id
    assert isinstance(joined.state, Working) and joined.state.execution == "102"
    assert len(t.sources.reads) == 1, "the retry never reads twice"
    assert await t.call("101", node="Compare", work=AgentCall(CARD.id, {})) == ANOTHER_EXECUTION


async def stopped_on_timeout(t: Calls) -> None:
    t.started("101")
    await t.call("101")
    t.h.advance(DEADLINES[Working] + timedelta(seconds=1))
    await t.h.orchestrator.tick()


async def test_a_retry_carries_no_version_of_its_own_and_runs_on_its_originals(t: Calls):
    await stopped_on_timeout(t)
    t.started("102", "retry", retry_of="101", version=None)
    assert await t.call("102") == Answer((RELEASE,), replayed=True)


@pytest.mark.parametrize(
    "work",
    [ReadCall("jira_tickets", "OPS", None), AgentCall(CARD.id, {"Project": "MOCK"})],
    ids=["read", "agent"],
)
async def test_a_read_after_a_system_the_record_names_moved_stops_the_run_and_reads_nothing(
    t: Calls, work: Work
):
    """The Fable review of DG13, minor 2. A system's key is read at each call, so each read checks
    the record again, not only the run's first call: a run in flight never reads a place an
    Operator moved since, under its old record."""
    t.started("101")
    assert await t.call("101") == Answer((RELEASE,))
    del t.workflows.versions["v1"]  # Jira's key was renewed at another Jira: no longer deployed.

    assert await t.call("101", work, node="Read again") == run_stopped(NOT_DEPLOYED_VERSION.detail)

    assert t.sources.reads == [("github_releases", REPO, None)], "only the first read"
    assert isinstance((await t.only_run()).state, Failed)


@pytest.mark.parametrize("state", ["moved", "kept"])
async def test_an_agent_reads_through_our_api_only_while_its_record_is_in_place(
    t: Calls, state: str
):
    """The agents read Jira, Confluence and GitHub through our API while their block works, so
    those reads check the record too."""
    t.started("101")
    assert await t.call("101") == Answer((RELEASE,))
    run = await t.only_run()
    if state == "moved":
        del t.workflows.versions["v1"]

    found = await t.calls.still_deployed(run.run_id)

    assert found == (NOT_DEPLOYED_VERSION if state == "moved" else None)


async def test_a_retry_of_a_version_since_graded_failed_is_refused(t: Calls):
    await stopped_on_timeout(t)
    t.workflows.versions["v1"] = RanVersion("cant_run", Publisher(ALICE), deployed=DEPLOYED)
    t.started("102", "retry", retry_of="101", version=None)
    assert await t.call("102", node="Compare", work=AgentCall(CARD.id, {})) == VERSION_FAILED
    assert isinstance((await t.only_run()).state, Failed)


async def test_a_retry_of_a_stop_that_cannot_be_retried_is_refused(t: Calls):
    t.workflows.versions["v2"] = RanVersion("cant_run", Publisher(ALICE), deployed=DEPLOYED)
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "run_now", WORKFLOW, "hook-1")
    t.started("101", "webhook", nonce=str(start.body["nonce"]), version="v2")
    await t.call("101")
    t.workflows.versions["v2"] = SAFE_BY_ALICE
    t.started("102", "retry", retry_of="101", version="v2")
    refused = await t.call("102")
    assert isinstance(refused, Refused) and refused.status == 409
    assert isinstance((await t.only_run()).state, Failed)


async def test_a_repeated_call_gets_its_first_answer_and_reads_once(t: Calls):
    t.started("101")
    first = await t.call("101")
    assert await t.call("101") == replace(first, replayed=True)  # type: ignore[arg-type]
    assert len(t.sources.reads) == 1
    [row] = await t.node_calls()
    assert (row["outcome"], row["attempts"]) == ("answered", 2)


@pytest.mark.parametrize(
    ("work", "items", "line"),
    [
        (ReadCall("github_releases", REPO, None), [RELEASE], "Found 1 release in GitHub."),
        (ReadCall("jira_tickets", "OPS", "statusCategory = Done"), [], "Found no tickets in Jira."),
    ],
    ids=["one-release", "no-tickets"],
)
async def test_what_a_read_found_is_a_line_of_the_run_s_history_once(
    t: Calls, work: ReadCall, items: list[dict[str, Any]], line: str
):
    """Walk 6, S2-01: a run whose Read answered said Run history (0 steps) beside its done Read,
    as a Read left no line in the run's log. A repeat gets the first answer and no second line."""
    t.sources.items = items
    t.started("101")
    await t.call("101", work)
    await t.call("101", work)
    run = await t.only_run()
    said = [
        (e.data.block, e.summary)
        for e in await t.h.log.read_after(run.run_id, 0)
        if e.kind == "read"
    ]
    assert said == [("Read release", line)]


async def test_a_read_event_names_the_tickets_it_found(t: Calls):
    """W16b: the run page leads with what the run found, so the read event carries each item's key
    and title, in the order the Read passed them on, and none for a read that found nothing."""
    ticket = {"kind": "ticket", "id": "OPS-7", "title": "Renew the cert", "url": "https://x"}
    work = ReadCall("jira_tickets", "OPS", "statusCategory = Done")
    t.sources.items = [ticket, {**ticket, "id": "OPS-8", "title": "Patch the host"}]
    t.started("101")
    await t.call("101", work)
    run = await t.only_run()
    read = next(e for e in await t.h.log.read_after(run.run_id, 0) if e.kind == "read")
    assert [(i.key, i.title) for i in read.data.items] == [
        ("OPS-7", "Renew the cert"),
        ("OPS-8", "Patch the host"),
    ]


async def test_each_call_moves_the_working_deadline_on(t: Calls):
    t.started("101")
    await t.call("101")
    t.h.advance(timedelta(minutes=5))
    await t.call(
        "101", node="Propose", work=ProposeCall("jira.create_ticket", "MOCK", "t", "b", None)
    )
    t.h.advance(timedelta(minutes=5))
    await t.h.orchestrator.tick()
    run = await t.only_run()
    assert isinstance(run.state, Working), "ten minutes in, but five since the last call"
    assert run.state.deadline_at == NOW + timedelta(minutes=5) + DEADLINES[Working]


async def test_a_read_that_fails_is_tried_again_and_reads_once_it_answers(t: Calls):
    t.started("101")
    t.sources.down = True
    assert await t.call("101") == TryLater("GitHub didn’t answer.", shown=True)
    t.sources.down = False
    assert await t.call("101") == Answer((RELEASE,))


async def test_a_place_the_source_does_not_have_is_refused_in_words_and_read_once(t: Calls):
    """25 Nov walk-through: a repository GitHub doesn't have was answered with "try again" (503),
    so n8n showed only "Our platform could not do this step (HTTP 503)". Trying again finds
    none, so it is refused in words the Read block shows, and n8n's next try gets the same."""
    t.started("101")
    t.sources.gone = True
    refused = Refused(404, f"GitHub can’t find {REPO}.")
    assert await t.call("101") == refused
    assert await t.call("101") == refused
    assert len(t.sources.reads) == 1


async def test_a_read_the_source_refuses_is_refused_in_its_words_and_read_once(t: Calls):
    """A query Jira refuses (400) is refused the same way on every try, so n8n's next try gets
    the first answer and Jira is not asked again."""
    t.started("101")
    t.sources.refusing = "Jira refused to search (400). Jira said: Field 'x' does not exist."
    refused = Refused(422, t.sources.refusing)
    assert await t.call("101") == refused
    assert await t.call("101") == refused
    assert len(t.sources.reads) == 1


async def test_a_read_passes_on_at_most_the_cap_and_says_it_stopped_there(t: Calls):
    t.sources.items = [{"id": str(n)} for n in range(150)]
    t.started("101")
    answer = await t.call("101")
    assert isinstance(answer, Answer)
    assert (len(answer.items), answer.cut_off) == (100, True)


async def test_an_agent_block_hands_on_its_agent_s_whole_report(t: Calls):
    """Walk 4, minor 10: the item the Ask an Approver page showed was the 300 character summary,
    so the Approvers never saw the end of what the agent found."""
    whole = "I found one new release.\n\n- **Release:** 1.2.25\n" + "Checked. " * 60
    t.h.agent.output = TaskOutput(
        summary=whole[:297] + "...", new_tags=[], proposed=[], carry_forward=CarryForward()
    )
    t.h.agent.output = t.h.agent.output.model_copy(update={"report": whole})
    t.started("101")
    answer = await t.call("101", AgentCall(CARD.id, {"Project": "MOCK"}), node="Compare")
    assert answer == Answer(({"summary": whole, "findings": []},))


def test_the_longest_report_an_agent_hands_on_fits_what_an_ask_an_approver_step_shows():
    """The Fable review of walk 4's fixes, minor 5: a report had no length limit, so one could
    stop the Ask an Approver step after it, or grow the node call's store without end. The longest
    one, written with the characters compact JSON writes longest, still fits the step."""
    longest = {"summary": "\x01" * REPORT_LIMIT, "findings": []}
    written = json.dumps(longest, separators=(",", ":"), ensure_ascii=False).encode()

    assert len(written) <= ASKED_BYTES_LIMIT
    with pytest.raises(ValidationError):
        TaskOutput(
            summary="",
            new_tags=[],
            proposed=[],
            carry_forward=CarryForward(),
            report="x" * (REPORT_LIMIT + 1),
        )


async def test_an_agent_block_runs_its_card_and_keeps_the_changes_it_proposes(t: Calls):
    t.h.agent.output = TaskOutput(
        summary="LangGraph 1.2.16 is out.",
        new_tags=[],
        proposed=[
            ProposedIntentIn(
                kind="jira.create_ticket",
                fields={"title": "Upgrade LangGraph", "body": "1.2.16 is out."},
                reason="newer",
                subject=CARD.id,
            )
        ],
        carry_forward=CarryForward(),
    )
    t.started("101")
    answer = await t.call("101", AgentCall(CARD.id, {"Project": "MOCK"}), node="Compare")
    assert answer == Answer(({"summary": "LangGraph 1.2.16 is out.", "findings": []},))
    [request] = t.h.agent.requests
    assert [a.card.id for a in request.inputs.agents] == [CARD.id]  # type: ignore[union-attr]
    [row] = await t.node_calls()
    assert row["actions"] == [
        {
            "connector": "jira",
            "operation": "create_ticket",
            "target": {"project": "MOCK", "site": PRACTICE_SITE.identity},
            "fields": {"title": "Upgrade LangGraph", "body": "1.2.16 is out."},
            "subject": None,
        }
    ]


async def test_an_agent_that_fails_stops_the_run_and_its_repeat_gets_the_same_words(t: Calls):
    t.h.agent.mode = "failed"
    t.started("101")
    stopped = await t.call("101", AgentCall(CARD.id, {"Project": "MOCK"}), node="Compare")
    assert isinstance(stopped, Refused) and stopped.status == 409
    run = await t.only_run()
    assert isinstance(run.state, Failed) and run.state.failure.reason is FailureReason.AGENT_ERROR
    again = await t.call("101", AgentCall(CARD.id, {"Project": "MOCK"}), node="Compare")
    assert again == stopped
    assert len(t.h.agent.requests) == 1


async def test_a_propose_block_adds_one_change_at_an_allowed_place(t: Calls):
    t.started("101")
    work = ProposeCall("jira.create_ticket", "MOCK", "Upgrade LangGraph", "Body.", "langgraph")
    assert await t.call("101", work, node="Propose a change") == Answer(())
    [row] = await t.node_calls()
    assert row["actions"] == [
        {
            "connector": "jira",
            "operation": "create_ticket",
            "target": {"project": "MOCK", "site": PRACTICE_SITE.identity},
            "fields": {"title": "Upgrade LangGraph", "body": "Body."},
            "subject": "langgraph",
        }
    ]


@pytest.mark.parametrize(
    ("node", "work"),
    [
        (
            "Propose a change",
            ProposeCall("jira.create_ticket", "MOCK", "New release undefined", "", "undefined"),
        ),
        ("Ask for a yes", AskCall("http://n8n:5678/webhook-waiting/101?signature=abc")),
    ],
)
async def test_a_field_the_data_does_not_have_stops_the_run_before_anything_is_proposed_or_asked(
    t: Calls, node: str, work: Any
):
    """n8n reads such a field as `undefined` and goes on, so a run asked an Approver for the
    ticket "New release undefined"."""
    t.started("101")
    await t.call("101")
    missing = MissingField("Propose a change", "tag_name", "Fetch releases")
    t.n8n.executions["101"] = replace(t.n8n.executions["101"], missing=(missing,))

    said = (
        "In “Propose a change”, the field “tag_name” is missing from what “Fetch releases” "
        "passed on."
    )
    assert await t.call("101", work, node=node) == run_stopped(said)
    [run] = await t.runs()
    assert isinstance(run.state, Failed)
    failure = run.state.failure
    assert (failure.message, failure.block, failure.retryable) == (said, "Propose a change", False)
    assert all(not row["actions"] for row in await t.node_calls()), "nothing is proposed"


async def test_n8n_with_no_record_of_the_execution_yet_is_asked_again(t: Calls):
    assert isinstance(await t.call("101"), TryLater)
    assert await t.node_calls() == []


async def test_a_signed_start_lives_240_seconds_and_is_signed_as_the_block_checks():
    """The vector comes from Node's crypto, as the Start from the Portal block computes it."""
    assert start_signature(
        "test-start-secret", "wf_7", "hook-1", "start_abc", "run_now", 1793680800
    ) == ("3b3c11d837ae6b9f48c4a5b0d49b09bb8b88657677d22a947fa21c9420ed366c")
    assert timedelta(seconds=240) == START_LIFETIME


async def test_an_issued_start_expires_240_seconds_on_and_carries_its_signature(t: Calls):
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "test", WORKFLOW, "hook-1")
    expires = int((NOW + START_LIFETIME).timestamp())
    assert start.body == {"nonce": start.body["nonce"], "kind": "test", "expires": expires}
    assert start.signature == start_signature(
        "test-start-secret", WORKFLOW, "hook-1", str(start.body["nonce"]), "test", expires
    )


async def test_the_options_list_only_what_the_portal_allows(t: Calls):
    assert await t.calls.options("agents", {}) == [NodeOption(CARD.id, "Compare")]
    assert await t.calls.options("agent_inputs", {"agent": CARD.id}) == [
        NodeOption("Project", "Project")
    ]
    assert await t.calls.options("places", {"source": "github_releases"}) == [
        NodeOption(REPO, "LangGraph")
    ]
    assert await t.calls.options("places", {"action": "jira.create_ticket"}) == [
        NodeOption("MOCK", "MOCK")
    ]
    assert await t.calls.options("write_actions", {}) == [
        NodeOption("jira.create_ticket", "Create a Jira ticket")
    ]
    assert await t.calls.options("places", {"action": "http.request"}) == []


async def test_the_editor_lists_hold_the_answer_to_each_query_the_editor_can_ask():
    """The sandbox editor shows these by name, through the simulation gateway (DG12). Each list is
    the catalog's own answer, so the sandbox lists what the platform's editor lists, but the
    watchlist's own place and checker, which only the watchlist's workflow offers."""
    catalog = NodeCatalog(FakeWorkflows(), FakeSources(), [JIRA])
    lists = await catalog.editor_lists()
    for each in lists:
        assert list(each.options) == await catalog.options(each.kind, each.of), each
    asked = {(each.kind, tuple(sorted(each.of.items()))) for each in lists}
    assert asked >= {
        ("places", (("source", "github_releases"),)),
        ("places", (("source", "jira_tickets"),)),
        ("places", (("source", "confluence_page"),)),
        ("places", (("action", "jira.create_ticket"),)),
        ("agents", ()),
        ("agent_inputs", (("agent", CARD.id),)),
        ("write_actions", ()),
    }
    listed = {option for each in lists for option in each.options}
    assert NodeOption(REPO, "LangGraph") in listed
    assert not {WATCHLIST_PLACE, WATCHLIST_CHECKER} & listed


PROPOSED_TICKET = TaskOutput(
    summary="LangGraph 1.2.16 is out.",
    new_tags=[],
    proposed=[
        ProposedIntentIn(
            kind="jira.create_ticket",
            fields={"title": "Upgrade LangGraph", "body": "1.2.16 is out."},
            reason="newer",
            subject=CARD.id,
        )
    ],
    carry_forward=CarryForward(),
)


async def test_the_version_checker_s_change_is_about_the_release_our_api_read(t: Calls):
    """The subject comes from our own read of the repository, never from the agent's words, so
    E2d's subject key stops the same ticket in a later run."""
    t.workflows.release_of = REPO
    t.sources.items = [RELEASE, {"kind": "release", "id": "1.2.15"}]
    t.h.agent.output = PROPOSED_TICKET
    t.started("101")
    answer = await t.call("101", AgentCall(CARD.id, {"Project": "MOCK"}), node="Compare")
    assert answer == Answer(
        (
            {
                "summary": "LangGraph 1.2.16 is out.",
                "findings": [],
                "newer": True,
                "version": "1.2.16",
            },
        )
    )
    [row] = await t.node_calls()
    assert [a["subject"] for a in row["actions"]] == [f"{REPO}@1.2.16"]


async def test_nothing_proposed_means_not_newer_and_no_ticket(t: Calls):
    t.workflows.release_of = REPO
    t.h.agent.output = PROPOSED_TICKET.model_copy(update={"proposed": []})
    t.started("101")
    answer = await t.call("101", AgentCall(CARD.id, {"Project": "MOCK"}), node="Compare")
    assert isinstance(answer, Answer)
    assert (answer.items[0]["newer"], answer.items[0]["version"]) == (False, "1.2.16")


async def test_when_our_api_cannot_read_the_release_the_agent_does_not_run(t: Calls):
    t.workflows.release_of = REPO
    t.sources.down = True
    t.started("101")
    answer = await t.call("101", AgentCall(CARD.id, {"Project": "MOCK"}), node="Compare")
    assert answer == TryLater("GitHub didn’t answer.", shown=True)
    assert t.h.agent.requests == []


async def test_an_agent_whose_write_target_is_left_out_is_refused_not_defaulted(t: Calls):
    t.started("101")
    refused = await t.call("101", AgentCall(CARD.id, {}), node="Compare")
    assert refused == Refused(
        422, "“Compare” needs “Project”, so our platform knows where its change goes."
    )
    assert t.h.agent.requests == []


async def test_only_the_watchlist_s_own_workflow_is_offered_its_checker_and_its_place(t: Calls):
    """Anywhere else they would only be refused at run time, so the editor never offers them."""
    releases = {"source": "github_releases"}
    mine = {"workflow": WATCHLIST_WORKFLOW}
    assert await t.calls.options("agents", mine) == [
        WATCHLIST_CHECKER,
        NodeOption(CARD.id, "Compare"),
    ]
    assert await t.calls.options("places", {**releases, **mine}) == [
        WATCHLIST_PLACE,
        NodeOption(REPO, "LangGraph"),
    ]
    for other in ({"workflow": WORKFLOW}, {}):
        assert WATCHLIST_CHECKER not in await t.calls.options("agents", other)
        assert WATCHLIST_PLACE not in await t.calls.options("places", {**releases, **other})


RECORD = RecordCall()


async def test_record_the_run_links_the_run_and_lets_the_blocks_after_it_go_on(t: Calls):
    t.started("101")
    assert await t.call("101", RECORD, "Record the run") == Recorded(goes_on=True)
    run = await t.only_run()
    assert run.state == working_on(run.run_id, N8nExecutionId("101"), 1, NOW)
    assert await t.kinds(run.run_id) == ["run_created", "execution_linked"]
    assert t.sources.reads == [], "it reads nothing itself"
    assert await t.call("101", RECORD, "Record the run") == Recorded(goes_on=True)
    assert await t.call("101") == Answer((RELEASE,)), "a block after it joins the same run"
    assert [r["run_id"] for r in await t.node_calls()] == [run.run_id, run.run_id]


async def test_record_the_run_stops_a_version_that_did_not_pass_the_check(t: Calls):
    t.workflows.versions["v2"] = RanVersion("cant_run", Publisher(ALICE), deployed=DEPLOYED)
    t.started("101", version="v2")
    assert await t.call("101", RECORD, "Record the run") == VERSION_FAILED
    assert await t.runs() == []


async def test_record_the_run_passes_nothing_on_in_a_run_that_is_skipped(t: Calls):
    waiting = RunId("run_waiting")
    state = AwaitingApproval(waiting, ProposalId("prp_w"), ApprovalId("apr_w"))
    async with t.h.db.transaction("orchestration") as uow:
        await Store().insert_run(
            uow, RunRecord(waiting, SPEC, ALICE, NOW, NOW, 1, state, (), None), "earlier"
        )
    t.started("101")
    assert await t.call("101", RECORD, "Record the run") == Recorded(goes_on=False)
    assert await t.call("101", RECORD, "Record the run") == Recorded(goes_on=False)
