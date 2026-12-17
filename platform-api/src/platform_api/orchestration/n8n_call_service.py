"""Answers our node pack's calls (ENGINE-PLAN 2.3 and 2.4): links each n8n execution to a run on
its first call, then answers each block once.

A block's first answer is kept by (execution, block), so n8n's retryOnFail gets that same answer,
a refusal included, and nothing runs twice. A retry execution of the same run gets the answer an
earlier execution already had for that block, so a retry never runs an agent or adds an action
twice. Each call that finds the run working moves its deadline on.
"""

import asyncio
import contextlib
import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, Final, Literal, cast
from zoneinfo import ZoneInfo

from platform_api.db import Database, UnitOfWork
from platform_api.monitoring import (
    PLATFORM,
    AgentEvent,
    CannotRetry,
    PendingEvent,
    ReadData,
    ReadItem,
    user_actor,
)
from platform_api.orchestration import live_check_words
from platform_api.orchestration.agents import (
    AgentRejected,
    AgentRuntime,
    AgentUnavailable,
    Callback,
    CardsInputs,
    CardToRun,
    CarryForward,
    TaskFailed,
    TaskFinished,
    TaskRequest,
    WatchlistInputs,
)
from platform_api.orchestration.cards import ReviewedCards, bind_cards, review_cards
from platform_api.orchestration.dispatch import HeldWait, Sealer
from platform_api.orchestration.keys_in_use import KeyRefusals
from platform_api.orchestration.live_check_lines import TEAMS_SAID, changes_there
from platform_api.orchestration.live_check_run_start import RunStartChecks, StartChecked
from platform_api.orchestration.n8n_call_book import (
    CLAIM_LEASE,
    CallBook,
    OwedStop,
    UnusedStart,
    actions_adapter,
    answer_of,
    replayed,
    replays,
)
from platform_api.orchestration.n8n_calls import (
    ANOTHER_EXECUTION,
    BUSY,
    CHANGED_CALL,
    CLOCKS_DIFFER,
    CONFLUENCE_PAGE,
    DELETED_BEFORE,
    GITHUB_RELEASES,
    JIRA_TICKETS,
    N8N_BEHIND_AT_MOST,
    NAMED_BY_N8N,
    NO_EXECUTION,
    NO_TEAMS,
    NO_YES,
    NOT_A_WATCHLIST_RUN,
    NOT_BOUND_YET,
    NOT_DEPLOYED_VERSION,
    NOT_FAILED,
    NOT_OUR_ERROR_WORKFLOW,
    NOT_OURS,
    NOT_THE_RUNNING_BLOCK,
    RETRY_DELETED,
    RETRY_NOTHING_TO_CARRY_ON,
    RETRY_PAST_A_WAIT,
    RETRY_STILL_RUNNING,
    RETRY_UNREAD,
    RETRY_WAITS_WITHOUT_LIMIT,
    SELF_TEST_FAILS,
    START_TOO_LATE,
    START_USED,
    STILL_CHECKING,
    TEST_RUN_STOPS,
    VERSION_FAILED,
    WATCHLIST_CHECKER,
    WATCHLIST_PLACE,
    ActAsDeployed,
    AgentCall,
    AgentToRun,
    Answer,
    Answered,
    AskAnswer,
    AskCall,
    Asked,
    AskStep,
    ByRetry,
    ByStart,
    CallResult,
    CannotRun,
    Carry,
    Counted,
    Deployed,
    EndTest,
    ExecutionFacts,
    FailedExecution,
    Finished,
    FromTheStop,
    FromTheTrigger,
    IssuedStart,
    Linked,
    N8nFailures,
    N8nReads,
    N8nSwitch,
    NewRun,
    NodeCall,
    NodeCatalog,
    NodeKind,
    NodeOption,
    NotAsked,
    NothingToChange,
    NothingToRun,
    OptionKind,
    OwnWorkflow,
    PinnedReads,
    PlatformWorkflow,
    ProposeCall,
    RanVersion,
    RanWith,
    ReadCall,
    ReadRefused,
    RecordCall,
    Recorded,
    Refused,
    RetryFrom,
    SourceRead,
    SourceReads,
    StillRunning,
    StopRun,
    StopStart,
    TellCall,
    TheRequest,
    TryLater,
    Waiting,
    WorkflowFacts,
    WouldMake,
    WriteAnswer,
    WriteCall,
    WritingAs,
    admit_write,
    after_write,
    block_failure,
    bound_test,
    carries_on,
    counted_for,
    decide_link,
    denied_words,
    fail_by_report,
    missing_failure,
    not_shown,
    read_answer,
    rejoin,
    release_compared,
    retry_refusal,
    run_stopped,
    step_of,
    unknown,
    write_answer,
)
from platform_api.orchestration.repository_pins import not_checked, other_repository
from platform_api.orchestration.runs import (
    Acting,
    AwaitingApproval,
    ByApproval,
    ByCount,
    ByDeploy,
    Expired,
    Failed,
    Failure,
    FailureReason,
    Lost,
    Moved,
    NobodyAsked,
    Pending,
    Proposed,
    Rejected,
    RunState,
    Skipped,
    StepName,
    Succeeded,
    Working,
    holder_of,
    key_renewed,
    linked_events,
    run_created,
    skipped_events,
    state_name,
    step_finished,
    teams_address_renewed,
    working_on,
    write_done,
)
from platform_api.orchestration.schedule_store import saved_schedule
from platform_api.orchestration.self_test import SelfTests
from platform_api.orchestration.service import (
    DENIED_ON_THE_WIRE,
    ActiveModel,
    ActivityLogPort,
    CallbackMinter,
    approval_link,
    enqueue_announcement,
    request_for,
    steps_view,
    write_denied,
)
from platform_api.orchestration.spec import CardsTask, Task, WatchlistTask
from platform_api.orchestration.step_counts import StepCall, StepCounts, counted_at, records_at
from platform_api.orchestration.stop_cards import StopCards
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.system_keys import renewals_in
from platform_api.orchestration.teams_setup import TELL_SYSTEMS, tell_renewed
from platform_api.orchestration.tell import (
    EMAIL_NOT_CONNECTED,
    NOT_EMAILED,
    NOT_POSTED,
    NOTHING_TO_REPORT,
    REACH,
    SENDING_LINE,
    TEAMS_NOT_CONNECTED,
    NotConfirmed,
    Reach,
    TellMessage,
    TellOutlet,
    TellsNow,
    Told,
    compose,
    ending_of,
    not_confirmed_line,
    posted_in_practice_line,
    sent_line,
    something_to_report,
    told_event,
    would_have_line,
)
from platform_api.orchestration.watch import (
    Reviewed,
    Unusable,
    all_could_not_read,
    listed,
    review,
    ticket_subject,
    tickets_in,
    watchlist_inputs,
)
from platform_api.orchestration.watch_store import WatchStore
from platform_api.orchestration.workflow_check import (
    ERROR_WORKFLOW,
    SELF_TEST,
    TYPE_OF,
    calls_platform,
    makes_approved_changes,
)
from platform_api.orchestration.write_actions import (
    AuthorizedWrite,
    Carried,
    Deny,
    DeployedBy,
    Evidence,
    OnRequest,
    Proposal,
    ProposedIntent,
    Sites,
    UnboundIntent,
    WriteAction,
    WriteGateway,
    WritingRun,
    at_sites,
    bind,
    check,
    describe,
    digest,
    made_subjects,
    one_line,
    still_to_make,
    subject_key,
)
from platform_api.shared import (
    CANNOT_SEAL,
    TEAM_TIME_ZONE,
    CountId,
    Digest,
    N8nExecutionId,
    ProposalId,
    RunId,
    TaskId,
    UserId,
    new_id,
)

log = logging.getLogger(__name__)

SWEEP_EVERY = timedelta(seconds=5)
"""How often the sweep reads how each open run's execution ended, so a run that ended with no
call or report saying so shows its end within seconds (ENGINE-PLAN 2.3.3 and 2.8)."""


@dataclass(frozen=True)
class Admitted:
    run_id: RunId
    call_id: str
    task_id: TaskId
    record: RunRecord
    step: AskStep | None = None
    """For an ask, its step as the deploy record of the version that runs names it."""


@dataclass(frozen=True)
class AtFirstCall:
    """What a block's call found before it took a database connection for its answer (ADR 0067,
    section 5): the live check of the deploy record its execution would run under, when the
    execution isn't linked yet. None when there was nothing to check, as for an execution already
    linked, a test run, or a held schedule's slot."""

    checked: StartChecked | None = None


@dataclass(frozen=True)
class Writing:
    """A write the safety checker allowed, claimed by this call."""

    run_id: RunId
    call_id: str
    write: AuthorizedWrite


@dataclass(frozen=True)
class Done:
    answer: Answer | Recorded
    actions: tuple[Mapping[str, Any], ...] = ()
    events: tuple[AgentEvent, ...] = ()


@dataclass(frozen=True)
class Stopped:
    failure: Failure
    events: tuple[AgentEvent, ...] = ()


@dataclass(frozen=True)
class Asking:
    """Ask for a yes, done in the finishing transaction, under the run's lock."""

    resume_url: str


@dataclass(frozen=True)
class FailedRun:
    run_id: RunId


@dataclass(frozen=True)
class LeftAsIs:
    detail: str


@dataclass(frozen=True)
class SelfTestArrived:
    """The daily self-test's failure, reported by the error workflow. No run failed."""


type FailureResult = FailedRun | LeftAsIs | SelfTestArrived | Refused | TryLater


@dataclass(frozen=True)
class Kept:
    """An answer the block's own work already kept, as a Tell keeps each of its answers."""

    answer: Told | Refused


type Work = Done | Stopped | Asking | Kept | Refused | TryLater


def _ran_in(executions: Sequence[FailedExecution | None]) -> tuple[str, ...] | None:
    """n8n's own blocks that could change or send something which any of the executions ran,
    oldest first. None when nobody can tell for one of them: n8n no longer holds it or ran it to
    its end, or its record holds no workflow."""
    ran: dict[str, None] = {}
    for each in executions:
        if each is None or each.changed is None:
            return None
        ran.update(dict.fromkeys(each.changed))
    return tuple(ran)


MAY_HAVE_SENT: frozenset[str] = frozenset({"sent", "sending", "not_confirmed"})


def _again_from_the_start(
    changed: tuple[str, ...] | None, in_use: Mapping[str, Any] | None, told: Mapping[str, str]
) -> tuple[str, ...] | None:
    """What a start again runs again that could change or send something. It runs the version in
    use, so n8n's own blocks the run ran run again only where that version still has them. A Tell
    the run answered gives its answer again by its name and sends nothing, so once a Tell of the
    run sent, a Tell of the version in use posts again only where the run holds no answer for it.
    With no version in use to read, every block the run ran counts."""
    if changed is None or in_use is None:
        return changed
    listed = in_use.get("nodes")
    every = [
        cast(Mapping[str, Any], node)
        for node in cast(list[object], listed if isinstance(listed, list) else [])
        if isinstance(node, Mapping)
    ]
    nodes = [node for node in every if node.get("disabled") is not True]
    names = {str(node.get("name")) for node in nodes}
    sent = any(status in MAY_HAVE_SENT for status in told.values())
    tells = [str(node.get("name")) for node in nodes if node.get("type") == TYPE_OF["tell"]]
    posts = [name for name in tells if sent and name not in told]
    return (*(name for name in changed if name in names), *posts)


def _not_in(
    earlier: tuple[str, ...] | None, newest: tuple[str, ...] | None
) -> tuple[str, ...] | None:
    """Those `earlier` executions ran that the newest didn't, all of them when nobody can tell
    what the newest ran."""
    if earlier is None:
        return None
    return tuple(name for name in earlier if newest is None or name not in newest)


class NodeCalls:
    def __init__(
        self,
        db: Database,
        activity: ActivityLogPort,
        agents: AgentRuntime,
        mint_callback: CallbackMinter,
        catalog: NodeCatalog,
        workflows: WorkflowFacts,
        n8n: N8nReads,
        sources: SourceReads,
        sites: Sites,
        models: ActiveModel | None = None,
        *,
        box: Sealer | None = None,
        time_zone: ZoneInfo = TEAM_TIME_ZONE,
        gateway: WriteGateway | None = None,
        tells: TellsNow | None = None,
        failures: N8nFailures | None = None,
        switch: N8nSwitch | None = None,
        nudge: Callable[[], None] | None = None,
        pinned: PinnedReads | None = None,
        stop_cards: StopCards | None = None,
        refusals: KeyRefusals | None = None,
    ) -> None:
        self._stop_cards = stop_cards
        self._refusals = refusals
        self._pinned = pinned
        """GitHub read by each repository's id (ADR 0065). With none, every read is by name."""
        self._db = db
        self._activity = activity
        self._agents = agents
        self._mint_callback = mint_callback
        self._catalog = catalog
        self._workflows = workflows
        self._n8n = n8n
        self._sources = sources
        self._sites = sites
        self._models = models
        self._box = box
        self._time_zone = time_zone
        self._gateway = gateway
        self._tells = tells
        self._failures = failures
        self._switch = switch
        self._nudge = nudge
        """Wakes the orchestrator to send what a call put in its outbox now, as its own steps do."""
        self._store = Store()
        self._watch = WatchStore()
        self._book = CallBook()
        self._counts = StepCounts()
        self._self_tests = SelfTests()
        self._unlinked: Counter[str] = Counter()
        """How many sweeps in a row could not link each start's execution, by its nonce."""
        self._live: RunStartChecks | None = None

    @property
    def can_write(self) -> bool:
        """Whether there is a write gateway, without which no change is ever made."""
        return self._gateway is not None

    def check_writes_with(self, live: RunStartChecks) -> None:
        """The live check at a run's first call (ADR 0067, section 5), bound once the use case
        builder's deploy records are built (wiring.py). Without it, no first call asks."""
        self._live = live

    async def options(self, kind: OptionKind, of: Mapping[str, str]) -> list[NodeOption]:
        return await self._catalog.options(kind, of)

    async def report(self, reporter: N8nExecutionId, failed: N8nExecutionId) -> FailureResult:
        """Report a failure, from the error workflow (ENGINE-PLAN 2.8). Nothing in the report is
        taken as said: the reporter must be an execution of our error workflow, and the failed
        block and its words come from n8n's own record of a failed execution. While n8n cannot
        say where it holds our workflows, the block is asked to send the report again."""
        if self._failures is None:
            return NOT_OUR_ERROR_WORKFLOW
        platform = await self._failures.platform_workflows()
        ours = platform.get(ERROR_WORKFLOW)
        facts = await self._n8n.execution(reporter)
        if ours is None or facts is None or facts.workflow_id != ours.id:
            return NOT_OUR_ERROR_WORKFLOW
        match await self._failures.in_place(ours):
            case TryLater() as later:
                return later
            case False:
                return NOT_OUR_ERROR_WORKFLOW
            case True:
                pass
        match await self._failures.failure(failed):
            case TryLater() as later:
                return later
            case None | StillRunning():
                return NOT_FAILED
            case found:
                pass
        match await self._self_test(platform, found.facts.workflow_id):
            case TryLater() as later:
                return later
            case True:
                async with self._db.transaction("orchestration") as uow:
                    await self._self_tests.arrived(uow, found.execution_id, found.facts.workflow_id)
                return SelfTestArrived()
            case False:
                pass
        leg = await self._fail_leg(found)
        return leg if leg is not None else await self._fail_run(found)

    async def _fail_leg(self, failed: FailedExecution) -> FailureResult | None:
        """A failure of the shared run workflow, until E10 moves its last use case: the run the
        leg carried fails with the block's words. None when no leg carried the execution."""
        async with self._db.transaction("orchestration") as uow:
            run_id = await self._store.run_for_execution(uow, failed.execution_id)
            if run_id is None:
                return None
            record = await self._store.load_run(uow, run_id, lock=True)
            assert record is not None
            state = record.state
            if not isinstance(state, Pending | Working | Proposed | Acting) or holder_of(
                state
            ) not in (None, failed.execution_id):
                return LeftAsIs(f"The run is {state_name(state)}, so it stays as it is.")
            refused = await self._book.refused_read(uow, failed.execution_id, failed.node)
            failure = block_failure(failed, read_anything=True, refused_read=refused)
            await self._commit(uow, record, state.fail(failure))
            await self._store.cancel_outbox(uow, run_id)
        return FailedRun(run_id)

    async def _fail_run(self, failed: FailedExecution) -> FailureResult:
        """Fails the run a failed execution carried, with the node's words (ENGINE-PLAN 2.3.9 and
        2.8). An execution none of whose blocks had called is linked first, from n8n's record of
        its failure, as its first call would have linked it, so the Portal shows the run that
        stopped."""
        execution = failed.execution_id
        key_refused = await self._why_refused(failed)
        async with self._db.nesting("orchestration") as uow:
            await self._book.hold_execution(uow, execution)
            run_id = await self._book.linked_run(uow, execution) or await self._book.claimed_run(
                uow, execution
            )
            if run_id is None:
                match await self._link(uow, execution, failed.facts, failed.node):
                    case TryLater() as later:
                        return later
                    case Refused(detail=detail) | NothingToRun(why=detail):
                        return LeftAsIs(detail)
                    case linked:
                        run_id = linked
            record = await self._store.load_run(uow, run_id, lock=True)
            assert record is not None
            read = await self._book.results_in_run(uow, run_id)
            refused = await self._book.refused_read(uow, execution, failed.node)
            read_anything = bool(read) or failed.may_have_read
            failure = block_failure(
                failed,
                read_anything=read_anything,
                refused_read=refused,
                key_refused=key_refused,
            )
            writing = await self._book.writing(uow, execution)
            moved = fail_by_report(record.state, execution, failure, writing)
            if moved is None and writing and isinstance(record.state, Acting):
                return LeftAsIs("Its changes are being made, so the write’s own outcome decides.")
            if moved is None:
                return LeftAsIs(f"The run is {state_name(record.state)}, so it stays as it is.")
            await self._commit(uow, record, moved)
            await self._store.cancel_outbox(uow, run_id)
        return FailedRun(run_id)

    async def _why_refused(self, failed: FailedExecution) -> str | None:
        """Why a system that signs in refused the step, in the words of the stop. It asks the
        provider, so it runs before any transaction."""
        if self._refusals is None or not failed.refused_keys:
            return None
        found = await self._refusals.why_refused(failed.refused_keys)
        if found is None:
            return None
        match found.found:
            case "over":
                said = live_check_words.KEY_REFUSED
            case "cant_tell":
                said = live_check_words.CANT_TELL_WHY
            case "works":
                only_reads = not found.may_change and changes_there(failed.block or {})
                if not only_reads:
                    said = live_check_words.SIGN_IN_WORKS
                elif found.system == TEAMS_SAID:
                    said = live_check_words.TEAMS_ONLY_READS
                else:
                    said = live_check_words.READ_ONLY_SIGN_IN
        return said.format(system=found.system)

    async def retry_from(
        self,
        workflow_id: str,
        execution: N8nExecutionId | None,
        test: bool,
        starts_again: bool,
        earlier: Sequence[N8nExecutionId],
    ) -> RetryFrom | CannotRetry:
        """Where a failed run may carry on from, or why not, with what its blocks ran either way:
        what ran is a fact of the run, not of whether a retry is allowed (walk 8, S3-40)."""
        found = await self._carry_on_from(workflow_id, execution, test, starts_again, earlier)
        if not isinstance(found, CannotRetry) or execution is None or self._failures is None:
            return found
        try:
            ran = await self._ran_by((*earlier, execution))
        except Exception:
            log.exception("could not read what the executions of %s ran", workflow_id)
            ran = None
        return replace(found, ran=ran)

    async def _changed_in_run(
        self,
        uow: UnitOfWork,
        record: RunRecord,
        execution: N8nExecutionId,
        changed: tuple[str, ...] | None,
    ) -> tuple[str, ...] | None:
        """n8n's own blocks that could change or send something which the run ran, in this
        execution, as `changed` says, and in its earlier tries. A test run ran each only by its
        pin. None when nobody can tell."""
        run_id = record.run_id
        if record.spec.stops_at_gate or await self._book.started_as_test(uow, run_id):
            return ()
        tries = (await self._store.executions_of(uow, [run_id])).get(run_id, ())
        before = await self._ran_by([each for each in tries if each != execution])
        if before is None or changed is None:
            return None
        return tuple(dict.fromkeys((*before, *changed)))

    async def _ran_by(self, executions: Sequence[N8nExecutionId]) -> tuple[str, ...] | None:
        """n8n's own blocks that could change or send something which these executions ran. None
        when n8n can't say, or one is still running."""
        if not executions:
            return ()
        assert self._failures is not None
        read = [await self._failures.failure(each) for each in executions]
        if any(isinstance(each, TryLater | StillRunning) for each in read):
            return None
        return _ran_in([each for each in read if each is None or isinstance(each, FailedExecution)])

    async def _carry_on_from(
        self,
        workflow_id: str,
        execution: N8nExecutionId | None,
        test: bool,
        starts_again: bool,
        earlier: Sequence[N8nExecutionId],
    ) -> RetryFrom | CannotRetry:
        """Where a failed run of this workflow may carry on from, by the checks its first call
        makes, made before n8n is asked for anything. n8n's own retry only from a stop at one of
        ours that calls the platform, whose call checks the version again. From any other stop,
        or one n8n has no failure for, the run starts again from its trigger when `starts_again`
        says it may, as only a run that stopped before its write step may. n8n retries only an
        execution that failed, so a run that may not, with no failure n8n holds, can't be
        retried. A test run always starts again from its trigger, once n8n has ended its run:
        n8n's retry isn't a run by hand, so n8n may run a block that has pinned output for real,
        and the start checks every block has its pin. `earlier`: the run's other executions,
        oldest first. A start again makes a new execution whose run data starts fresh, so what
        the run ran is read from every one, and none may still be running."""
        if await self._workflows.deleted(workflow_id):
            return CannotRetry(RETRY_DELETED)
        own = await self._workflows.workflow(workflow_id)
        version = None
        if execution is not None:
            async with self._db.transaction("orchestration") as uow:
                ran = await self._book.ran(uow, execution)
            if ran is not None and ran.version_id is not None:
                version = await self._workflows.version(workflow_id, ran.version_id, ran.record)
        if (refused := retry_refusal(own, version, execution is not None, test)) is not None:
            return CannotRetry(refused)
        if self._failures is None:
            return FromTheTrigger()
        if execution is None:
            if starts_again or test:
                return FromTheTrigger()
            return CannotRetry(RETRY_NOTHING_TO_CARRY_ON)
        found = [await self._failures.failure(each) for each in (*earlier, execution)]
        ended = [each for each in found if each is None or isinstance(each, FailedExecution)]
        if any(isinstance(each, TryLater) for each in found):
            return CannotRetry(RETRY_UNREAD)
        if any(isinstance(each, StillRunning) and each.waits_without_limit for each in found):
            return CannotRetry(RETRY_WAITS_WITHOUT_LIMIT, "report")
        if len(ended) < len(found):
            return CannotRetry(RETRY_STILL_RUNNING, "wait")
        if test:
            return FromTheTrigger()
        *before, newest = ended
        ran = _ran_in(ended)
        again = await self._again(workflow_id, ran, (*earlier, execution)) if starts_again else ()
        match newest:
            case FailedExecution(waited=True) if starts_again:
                return FromTheTrigger(ran, again=again)
            case FailedExecution(waited=True):
                return CannotRetry(RETRY_PAST_A_WAIT)
            case FailedExecution(block=block) as failed if block is not None and calls_platform(
                str(block.get("type"))
            ):
                at_our_write = makes_approved_changes(str(block.get("type")))
                return FromTheStop(ran, at_our_write, _not_in(_ran_in(before), failed.changed))
            case FailedExecution(block=None, end="canceled" | "crashed") if not starts_again:
                return CannotRetry(RETRY_NOTHING_TO_CARRY_ON)
            case FailedExecution(block=block) as failed:
                stopped_at = None if block is None else str(block.get("name"))
                earlier_ran = _not_in(_ran_in(before), failed.changed)
                return FromTheTrigger(ran, stopped_at, earlier_ran, again)
            case None if not starts_again:
                return CannotRetry(RETRY_NOTHING_TO_CARRY_ON)
            case None:
                return FromTheTrigger(None, again=again)

    async def _again(
        self, workflow_id: str, ran: tuple[str, ...] | None, executions: Sequence[N8nExecutionId]
    ) -> tuple[str, ...] | None:
        async with self._db.transaction("orchestration") as uow:
            told = await self._book.tells_answered(uow, executions)
        return _again_from_the_start(ran, await self._workflows.in_use(workflow_id), told)

    async def sweep(self) -> list[RunId]:
        """Settles each open run whose execution n8n says ended, for an end no call or report
        brought: a failure fails it with the block's words, and an execution that ran to its end
        without asking for a yes closes it, since nothing waits for a change (ENGINE-PLAN 2.3.3
        and 2.8). A run that has ended is not open, so it is never settled twice. An execution
        no block of ours called is linked first, so it is open too, and one the link refused is
        stopped in n8n."""
        if self._failures is None:
            return []
        settled = await self._link_started()
        await self._stop_refused()
        async with self._db.transaction("orchestration") as uow:
            open_ = await self._book.open_executions(uow)
        for execution in open_:
            match await self._failures.ended(execution):
                case FailedExecution() as found:
                    result = await self._fail_run(found)
                    run_id = result.run_id if isinstance(result, FailedRun) else None
                case Finished() as finished:
                    run_id = await self._close(finished)
                case None:
                    run_id = None
            if run_id is not None:
                settled.append(run_id)
        return settled

    async def _link_started(self) -> list[RunId]:
        """Links each execution n8n started from one of our starts that no block of ours called,
        from n8n's own record, as its first call would have, the version check included: in a
        workflow whose start leads to none, no block ever calls (walk 7, major 2). One the link
        refuses is to be stopped in n8n, since no refused call of a block of ours ends it. A
        start is looked for until an execution used it or it lapsed, whatever its run did
        meanwhile, so n8n's API or ours being down hides no execution from the version check.
        One start that fails counts against it alone, and the others go on. The runs the check
        stopped as it linked them."""
        async with self._db.transaction("orchestration") as uow:
            unused = await self._book.unused_starts(uow)
        stopped: list[RunId] = []
        for start in unused:
            try:
                run_id = await self._link_start(start)
            except Exception:
                self._unlinked[start.nonce] += 1
                log.exception(
                    "could not link the execution of start %s of run %s, %d sweeps in a row",
                    start.nonce,
                    start.run_id,
                    self._unlinked[start.nonce],
                )
                continue
            self._unlinked.pop(start.nonce, None)
            if run_id is not None:
                stopped.append(run_id)
        return stopped

    async def _link_start(self, start: UnusedStart) -> RunId | None:
        """The start's run, when the check stopped it as it linked the start's execution."""
        assert self._failures is not None
        since = start.issued_at - N8N_BEHIND_AT_MOST
        found = await self._failures.started_by(start.workflow_id, start.nonce, since)
        if isinstance(found, TryLater):
            return None
        if found is None:
            if self._db.clock() > start.expires_at + CLOCKS_DIFFER + N8N_BEHIND_AT_MOST:
                async with self._db.transaction("orchestration") as uow:
                    await self._book.lapse(uow, start.nonce)
            return None
        execution = found.execution_id
        async with self._db.nesting("orchestration") as uow:
            await self._book.hold_execution(uow, execution)
            if await self._book.linked_run(uow, execution) is not None:
                return None
            linked = await self._link(uow, execution, found.facts, None)
            if isinstance(linked, TryLater):
                return None
            # A start the check refused as it came too late is used up too, so the sweep is done
            # with it.
            await self._book.use_start(uow, start.nonce, execution)
            if not isinstance(linked, Refused):
                return None
            await self._book.owe_stop(uow, execution, start.workflow_id, linked.detail)
            linked_to = await self._book.linked_run(uow, execution)
            return start.run_id if linked_to == start.run_id else None

    async def _stop_refused(self) -> None:
        """Asks n8n to stop each execution the link refused, until n8n says it stopped it or it
        had ended. One n8n could not be asked about, or whose stop failed, is asked again at the
        next sweep, and the others go on."""
        async with self._db.transaction("orchestration") as uow:
            owed = await self._book.stops_owed(uow)
        for each in owed:
            try:
                await self._stop(each)
            except Exception:
                log.exception(
                    "could not stop n8n execution %s of %s, so the sweep asks again",
                    each.execution_id,
                    each.workflow_id,
                )

    async def _stop(self, each: OwedStop) -> None:
        assert self._failures is not None
        match await self._failures.stop(each.execution_id):
            case TryLater(detail=detail):
                log.warning(
                    "could not stop n8n execution %s of %s yet, so the sweep asks again: %s",
                    each.execution_id,
                    each.workflow_id,
                    detail,
                )
                return
            case True:
                log.warning(
                    "stopped n8n execution %s of %s, which the platform refused: %s",
                    each.execution_id,
                    each.workflow_id,
                    each.why,
                )
            case False:
                log.warning(
                    "n8n execution %s of %s, which the platform refused, had ended already: %s",
                    each.execution_id,
                    each.workflow_id,
                    each.why,
                )
        async with self._db.transaction("orchestration") as uow:
            await self._book.stopped(uow, each.execution_id)

    async def _close(self, ended: Finished) -> RunId | None:
        """A run whose execution n8n ran to its end while the run was still working never asked
        for a yes. It had nothing to change, as a Tell-only workflow or a branch that ended at
        Nothing to change has, unless n8n's own blocks that could change or send something ran,
        or nobody can tell: then they may have changed data in another system. A test run ran
        each of them only by its pin, which n8n lists as run, so it still had nothing to change.
        A test run n8n finished before any of its blocks called passed: it reached no yes and
        wrote nothing. A run whose steps named a field their data didn't have ended somewhere
        nobody meant it to, so it fails, and says what else ran."""
        execution = ended.execution_id
        async with self._db.transaction("orchestration") as uow:
            await self._book.hold_execution(uow, execution)
            run_id = await self._book.linked_run(uow, execution) or await self._book.claimed_run(
                uow, execution
            )
            record = None if run_id is None else await self._store.load_run(uow, run_id, lock=True)
            if record is None:
                return None
            match record.state:
                case Working(execution=live) as working if live == execution:
                    test = record.spec.stops_at_gate or await self._book.started_as_test(
                        uow, record.run_id
                    )
                    changed = () if test else ended.changed
                    if ended.missing:
                        ran = await self._changed_in_run(uow, record, execution, ended.changed)
                        moved = working.fail(missing_failure(ended.missing[0], ran))
                    else:
                        moved = working.ran_to_its_end(changed)
                case Pending(claimant=claimant) as pending if claimant == execution:
                    if ended.missing:
                        moved = pending.fail(missing_failure(ended.missing[0], ()))
                    else:
                        moved = pending.passed_test()
                case _:
                    return None
            await self._commit(uow, record, moved)
            await self._store.cancel_outbox(uow, record.run_id)
            return record.run_id

    async def sweep_forever(self, stop: asyncio.Event, every: timedelta = SWEEP_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.sweep()
            except Exception:
                log.exception("the failure sweep failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())

    async def call(self, call: NodeCall) -> CallResult:
        if isinstance(call.work, WriteCall):
            return await self._write(call)
        ran_as = None
        facts: ExecutionFacts | None = None
        if call.kind in NAMED_BY_N8N:
            named = await self._running_block(call)
            if not isinstance(named, ExecutionFacts):
                return named
            facts, ran_as = named, named.running
        elif call.kind == "tell":
            facts = await self._n8n.execution(call.execution_id)
        first = await self._check_at_start(call, facts)
        async with self._db.nesting("orchestration") as uow:
            admitted = await self._admit(uow, call, ran_as, first)
        await self._name_the_stop(call, first)
        if admitted == NOT_OURS:
            await self._take_off_if_deleted(call.execution_id)
        if not isinstance(admitted, Admitted):
            return admitted
        record = admitted.record
        if facts is not None and facts.missing and isinstance(record.state, Working):
            async with self._db.transaction("orchestration") as uow:
                ran = await self._changed_in_run(uow, record, call.execution_id, facts.changed)
            work: Work = Stopped(missing_failure(facts.missing[0], ran))
        else:
            work = await self._work(admitted, call)
        async with self._db.transaction("orchestration") as uow:
            result = await self._finish(uow, admitted, call, work)
        if isinstance(result, Waiting) and self._nudge is not None:
            self._nudge()
        return result

    async def _take_off_if_deleted(self, execution: N8nExecutionId) -> None:
        """A deleted use case whose workflow n8n still runs, because the delete could not take it
        off then, is taken off now, so it stops starting runs our API refuses."""
        facts = await self._n8n.execution(execution)
        if self._switch is None or facts is None:
            return
        if not await self._workflows.deleted(facts.workflow_id):
            return
        try:
            await self._switch.go_off(facts.workflow_id)
        except Exception as error:
            log.warning(
                "could not take deleted workflow %s off in n8n: %s", facts.workflow_id, error
            )

    async def _check_at_start(self, call: NodeCall, facts: ExecutionFacts | None) -> AtFirstCall:
        """The live check a run's first call makes before any block of its workflow runs (ADR
        0067, section 5), asked before the call takes the transaction that links the run, so no
        connection, transaction or lock is held while a system is asked. A peek, which reads
        only: an execution already linked, or ended quietly, asks nothing. Nor does a held
        schedule's slot, which ends quietly first, or a version no record makes deployed, which
        the link refuses or runs only as its deploy's test run, which writes nothing."""
        if self._live is None:
            return AtFirstCall()
        async with self._db.transaction("orchestration") as uow:
            linked = await self._book.linked_run(uow, call.execution_id)
            quiet = await self._book.quiet(uow, call.execution_id)
        if linked is not None or quiet is not None:
            return AtFirstCall()
        facts = facts or await self._n8n.execution(call.execution_id)
        record = None if facts is None else await self._record_to_check(facts)
        if record is None:
            return AtFirstCall()
        return AtFirstCall(await self._live.check(record))

    async def _record_to_check(self, facts: ExecutionFacts) -> str | None:
        """The deploy record an execution would run under, as its link finds it: a retry under
        its original's record."""
        own = await self._workflows.workflow(facts.workflow_id)
        if not isinstance(own, OwnWorkflow):
            return None
        version_id, record = facts.version_id, None
        if facts.retry_of is not None:
            async with self._db.transaction("orchestration") as uow:
                original = await self._book.ran(uow, facts.retry_of)
            if original is not None:
                version_id = version_id or original.version_id
                record = original.record
        elif facts.start_nonce is None and facts.mode == "trigger":
            async with self._db.transaction("orchestration") as uow:
                saved = await saved_schedule(uow.conn, own.spec.use_case_id)
            if saved is not None and saved.held_words is not None:
                return None
        if version_id is None:
            return None
        version = await self._workflows.version(
            facts.workflow_id, version_id, RanWith(facts.settings, record)
        )
        deployed = None if version is None else version.deployed
        return None if deployed is None else deployed.record

    async def _name_the_stop(self, call: NodeCall, first: AtFirstCall) -> None:
        """Once the transaction that stopped a run at its first call has ended, the run is named
        on its deploy record, so Home shows the record's row and the run as one item."""
        checked = first.checked
        if self._live is None or checked is None or checked.stop is None:
            return
        async with self._db.transaction("orchestration") as uow:
            run_id = await self._book.linked_run(uow, call.execution_id)
            ran = await self._book.ran(uow, call.execution_id)
            record = None if run_id is None else await self._store.load_run(uow, run_id)
        if record is None or ran is None or ran.record.record != checked.record:
            return
        match record.state:
            case Failed(failure=failure) if failure.reason is FailureReason.LIVE_CHECK:
                await self._live.stopped(checked.record, record.run_id)
            case _:
                pass

    async def _admit(
        self,
        uow: UnitOfWork,
        call: NodeCall,
        ran_as: str | None = None,
        first: AtFirstCall | None = None,
    ) -> Admitted | CallResult:
        linked = await self._linked_run(uow, call, first)
        if not isinstance(linked, str):
            return linked
        run_id = linked
        record = await self._store.load_run(uow, run_id, lock=True)
        assert record is not None
        record = await self._take_a_yes_to_carry_on(uow, record, call.execution_id)
        match record.state:
            case Skipped():
                skipped = _quiet(call.kind)
                await self._book.keep(uow, call, run_id, skipped)
                return skipped
            case Working(execution=live) if live == call.execution_id:
                record = await self._touch_record(uow, record)
            case Succeeded() | Rejected() | Expired() if call.kind == "tell":
                if not await self._book.carried_last(uow, run_id, call.execution_id):
                    return await self._refuse(uow, call, run_id, ANOTHER_EXECUTION)
            case Working():
                return await self._refuse(uow, call, run_id, ANOTHER_EXECUTION)
            case Failed(failure=failure):
                return await self._refuse(uow, call, run_id, run_stopped(failure.message))
            case _:
                why = f"it is {state_name(record.state)}, not working."
                return await self._refuse(uow, call, run_id, run_stopped(why))
        step = None
        if call.kind == "ask" and isinstance(record.state, Working):
            test = record.spec.stops_at_gate or await self._book.started_as_test(uow, run_id)
            found = await self._ran_version(uow, call.execution_id, test)
            if isinstance(found, Refused):
                return await self._stop_writes(uow, call, record, found)
            match step_of(found, call.node_name):
                case TryLater() as later:
                    return later
                case Refused() as refused:
                    return await self._stop_writes(uow, call, record, refused)
                case AskStep() as named:
                    step = named
                case None:
                    pass  # A version only tried runs only as a test, which stops at the step.
        earlier = await self._book.answered_in_run(uow, run_id, call)
        if earlier is not None and replays(call.kind, earlier):
            answer = replayed(call.kind, earlier)
            await self._book.keep(uow, call, run_id, answer)
            return answer
        if await self._book.working_in_run(uow, run_id, call):
            return BUSY
        call_id = await self._book.claim(uow, call, run_id, ran_as)
        return Admitted(run_id, call_id, TaskId(f"{run_id}/{call_id}"), record, step)

    async def _take_a_yes_to_carry_on(
        self, uow: UnitOfWork, record: RunRecord, execution: N8nExecutionId
    ) -> RunRecord:
        """The run works again when the execution that waited for its approved request to carry
        on calls, even before our record of the wake (DG-ASK). Only a run that carries on by Yes
        reads its request here: one whose Yes makes a proposal takes it at its write."""
        state = record.state
        if not isinstance(state, AwaitingApproval | Lost) or state.on_yes != "carry_on":
            return record
        held = await self._the_request(uow, state)
        moved = carries_on(record.state, execution, held, uow.now)
        return record if moved is None else await self._commit(uow, record, moved)

    async def still_deployed(self, run_id: RunId) -> Refused | None:
        found = await self.record_for_reads(run_id)
        return found if isinstance(found, Refused) else None

    async def record_for_reads(self, run_id: RunId) -> Deployed | Refused | None:
        """Why a run may not read now, or the record its reads keep to (ADR 0065). A system's key
        is read at each call, so each read asks again whether the record the run's first call
        linked it to still makes its version deployed, with each system it names at that place:
        a run in flight never reads a place an Operator moved since, under its old record (the
        Fable review of DG13, minor 2). A run no execution of ours is linked to is judged as
        before, with no record."""
        async with self._db.nesting("orchestration") as uow:
            record = await self._store.load_run(uow, run_id)
            if record is None or not isinstance(record.state, Working):
                return None
            execution = record.state.execution
            if await self._book.ran(uow, execution) is None:
                return None
            test = record.spec.stops_at_gate or await self._book.started_as_test(uow, run_id)
            found = await self._ran_version(uow, execution, test)
        return found if isinstance(found, Refused) else found.deployed or found.trial

    async def read_github(self, record: Deployed | None, repo: str) -> SourceRead:
        """A repository's releases, by the id the run's record keeps for it, or by name for a
        record with none recorded yet (ADR 0065). A move is kept on the record, once."""
        if record is None or record.repositories is None or self._pinned is None:
            return await self._sources.read(GITHUB_RELEASES, repo, None)
        pin = record.repositories.get(repo.casefold())
        if pin is None:
            return ReadRefused(not_checked(repo))
        if pin.id is None:
            return ReadRefused(other_repository(repo))
        read, now = await self._pinned.read_pinned(repo, pin.id)
        if now is not None and now != pin.moved_to:
            await self._pinned.note_moved(record.record, repo, now)
        return read

    async def _ran_version(
        self, uow: UnitOfWork, execution: N8nExecutionId, test: bool
    ) -> RanVersion | Refused:
        """The version a linked execution runs, as it may ask for a yes or write now, or why it
        may not: its workflow was deleted, it is no longer deployed, as when a system its record
        names moved since the run began, or the sweep graded it with a stop since. Only a test run
        runs a version no record makes deployed."""
        ran = await self._book.ran(uow, execution)
        assert ran is not None, "only a linked execution asks or writes"
        if await self._workflows.deleted(ran.workflow_id):
            return DELETED_BEFORE
        version = None
        if ran.version_id is not None:
            bound = None
            if test and not ran.retried:
                bound = await self._book.linked_run(uow, execution)
            check = replace(ran.record, test_run=bound)
            version = await self._workflows.version(ran.workflow_id, ran.version_id, check)
        version = counted_for(version, test)
        if version is None:
            return NOT_DEPLOYED_VERSION
        if version.grade != "can_run":
            return VERSION_FAILED
        return version

    async def _stop_writes(
        self, uow: UnitOfWork, call: NodeCall, record: RunRecord, problem: Refused
    ) -> Refused:
        """The run stops with the words, and the block shows them (ENGINE-PLAN 2.3.11)."""
        failure = Failure(FailureReason.SAFETY_DENIED, problem.detail, False, call.node_name)
        match record.state:
            case Working() | Acting() as live:
                await self._commit(uow, record, live.fail(failure))
                await self._store.cancel_outbox(uow, record.run_id)
            case _:
                pass
        return await self._refuse(uow, call, record.run_id, problem)

    async def _linked_run(
        self, uow: UnitOfWork, call: NodeCall, first: AtFirstCall | None
    ) -> RunId | CallResult:
        """The run a block's call is for, linking its execution on the first call. A call this
        block already had an answer or a refusal for gets that same one again."""
        await self._book.hold_execution(uow, call.execution_id)
        row = await self._book.call(uow, call)
        if row is not None and (row.kind, row.content_hash) != (call.kind, call.content_hash):
            return CHANGED_CALL
        if row is not None:
            await self._book.count_again(uow, call)
        if row is not None and row.outcome != "working":
            if row.run_id is not None:
                await self._touch(uow, row.run_id, call.execution_id)
            return row.result()
        if row is not None and row.claimed_at > uow.now - CLAIM_LEASE:
            return BUSY
        run_id = await self._book.linked_run(uow, call.execution_id)
        if run_id is None:
            facts = await self._n8n.execution(call.execution_id)
            if facts is None:
                return NO_EXECUTION
            linked = await self._link(uow, call.execution_id, facts, call.node_name, first)
            if isinstance(linked, TryLater):
                return linked
            if isinstance(linked, NothingToRun):
                return self._nothing_to_run(call, linked)
            if isinstance(linked, Refused):
                run_id = await self._book.linked_run(uow, call.execution_id)
                return await self._refuse(uow, call, run_id, linked)
            run_id = linked
        if (refused := await self._catalog.unknown_in(call.work)) is not None:
            return await self._refuse(uow, call, run_id, refused)
        return run_id

    async def _refuse(
        self, uow: UnitOfWork, call: NodeCall, run_id: RunId | None, refused: Refused
    ) -> Refused:
        log.info(
            "refused %s call %r of n8n execution %s: %s",
            call.kind,
            call.node_name,
            call.execution_id,
            refused.detail,
        )
        await self._book.keep(uow, call, run_id, refused)
        return refused

    def _nothing_to_run(self, call: NodeCall, nothing: NothingToRun) -> CallResult:
        """Each block gets the answer that ends its path without a fault, and no run is made. The
        execution is kept as ended quietly, so every later block of it gets the same answer,
        whatever changed meanwhile."""
        log.info("%s of n8n execution %s: %s", call.node_name, call.execution_id, nothing.why)
        match call.kind:
            case "write":
                return NO_YES
            case "tell":
                return Told("nothing_to_report", NOTHING_TO_REPORT)
            case kind:
                return _quiet(kind)

    async def _link(
        self,
        uow: UnitOfWork,
        execution: N8nExecutionId,
        facts: ExecutionFacts,
        node: str | None,
        first: AtFirstCall | None = None,
    ) -> RunId | Refused | TryLater | NothingToRun:
        """The run an execution belongs to. `node` is the block whose call or failure links it,
        and a start refused here stops its run at that block. `first`: the live check a block's
        call made before it, which a scheduled run, Run now and n8n's retry meet at their first
        call (ADR 0067, section 5). None for a link the sweep or a failure report makes, when no
        block runs after it: the execution ended, or Run now checked before its start went."""
        quiet = await self._book.quiet(uow, execution)
        if quiet is not None:
            return NothingToRun(quiet)
        own = await self._workflows.workflow(facts.workflow_id)
        if own is None:
            return await self._not_ours(uow, execution, facts.workflow_id)
        if isinstance(own, NothingToRun):
            return await self._end_quietly(uow, execution, own)
        retried, version_id, record = None, facts.version_id, None
        if facts.retry_of is not None:
            retried = await self._book.linked_run(uow, facts.retry_of)
            original = await self._book.ran(uow, facts.retry_of)
            if original is not None:
                version_id = version_id or original.version_id
                record = original.record
        start = None
        if facts.start_nonce is not None:
            start = await self._book.start(uow, facts.start_nonce)
        test_run = bound_test(facts, start, uow.now)
        version = None
        if version_id is not None:
            ran_with = RanWith(facts.settings, record, test_run)
            version = await self._workflows.version(facts.workflow_id, version_id, ran_with)
        starting = version is None and test_run is not None
        if starting and await self._workflows.test_starting(facts.workflow_id):
            return NOT_BOUND_YET
        link = decide_link(facts, retried, start, version, uow.now, own.on)
        found = Linked(
            None if version is None or version.deployed is None else version.deployed.record
        )

        async def linked(run_id: RunId) -> RunId:
            await self._book.link(
                uow,
                execution,
                run_id,
                facts.workflow_id,
                facts.mode,
                facts.retry_of,
                version_id,
                found,
            )
            deployed = None if version is None else version.deployed
            # A retry's run said it at its own first call.
            if deployed is not None and facts.retry_of is None:
                renewed = await self._renewed_since(uow, deployed)
                if renewed:
                    await self._activity.append(uow, run_id, renewed)
            return run_id

        match link:
            case Refused():
                return link
            case NewRun(started_by, trigger, joined):
                if trigger == "schedule":
                    # The schedule's owner, as the Portal names them, is a party to every run it
                    # starts, even when someone else published the version that runs (D5). While
                    # the owner can no longer run it, its slot ends quietly until another
                    # Operator takes it over.
                    saved = await saved_schedule(uow.conn, own.spec.use_case_id)
                    if saved is not None and saved.held_words is not None:
                        return await self._end_quietly(
                            uow, execution, NothingToRun(saved.held_words)
                        )
                    joined = (*joined, *_one(None if saved is None else saved.owner))
                if (unchecked := self._unchecked(first, found)) is not None:
                    return unchecked
                run_id = await linked(
                    await self._new_run(
                        uow, own, started_by, trigger, execution, facts.mode, joined
                    )
                )
                return await self._live_check_at_start(uow, run_id, first, found, node)
            case StopStart(issued, why):
                record = await self._pending_for(uow, issued, execution)
                if isinstance(record, Refused):
                    return record
                assert isinstance(record.state, Pending)
                failure = Failure(FailureReason.SAFETY_DENIED, why.detail, False, node)
                await self._commit(uow, record, record.state.fail(failure))
                await self._store.cancel_outbox(uow, record.run_id)
                await linked(record.run_id)
                return why
            case ByStart(issued, joined):
                test = issued.kind == "test"
                if not test and (unchecked := self._unchecked(first, found)) is not None:
                    return unchecked
                record = await self._pending_for(uow, issued, execution)
                if isinstance(record, Refused):
                    return record
                pending = record.state
                assert isinstance(pending, Pending)
                waiting = None
                if issued.kind != "test":
                    waiting = await self._book.waiting_run(uow, record.spec.use_case_id)
                moved = (
                    pending.link(execution, facts.mode, uow.now)
                    if waiting is None
                    else pending.skip(execution, facts.mode, waiting)
                )
                await self._commit(uow, record, moved, joined=joined)
                run_id = await linked(record.run_id)
                if test:
                    return run_id
                return await self._live_check_at_start(uow, run_id, first, found, node)
            case ByRetry(run_id):
                if (unchecked := self._unchecked(first, found)) is not None:
                    return unchecked
                record = await self._store.load_run(uow, run_id, lock=True)
                assert record is not None
                match rejoin(record.state, execution, facts.mode, uow.now):
                    case Refused() as refused:
                        return refused
                    case Moved() as moved:
                        await self._commit(uow, record, moved)
                        await linked(run_id)
                        return await self._live_check_at_start(uow, run_id, first, found, node)

    def _unchecked(self, first: AtFirstCall | None, found: Linked) -> TryLater | None:
        """A first call that would link a run under a record its live check didn't ask about is
        asked again, and checks again first: no run goes on unchecked."""
        if self._live is None or first is None or found.record is None:
            return None
        checked = first.checked
        if checked is None or checked.record != found.record:
            return STILL_CHECKING
        return None

    async def _live_check_at_start(
        self,
        uow: UnitOfWork,
        run_id: RunId,
        first: AtFirstCall | None,
        found: Linked,
        node: str | None,
    ) -> RunId | Refused:
        """The run's line of what the live check asked, and its stop when the result isn't Fits:
        the run is recorded, and it stops before any block of the workflow runs, with the
        result's words (ADR 0067, section 5). Nothing was read or written, so it can be retried,
        and the retry is checked again. A run skipped for an earlier one runs nothing, so it
        stays as it is."""
        checked = None if first is None else first.checked
        if self._live is None or checked is None or checked.record != found.record:
            return run_id
        record = await self._store.load_run(uow, run_id, lock=True)
        assert record is not None
        state = record.state
        if not isinstance(state, Working | Acting):
            return run_id
        await self._activity.append(uow, run_id, checked.events(state.attempt))
        stop = checked.stop
        if stop is None:
            return run_id
        failure = Failure(FailureReason.LIVE_CHECK, stop.words, True, node, live_check=stop.result)
        await self._commit(uow, record, state.fail(failure))
        await self._store.cancel_outbox(uow, run_id)
        return Refused(409, live_check_words.STOPPED.format(words=stop.words))

    async def _renewed_since(self, uow: UnitOfWork, deployed: Deployed) -> list[PendingEvent]:
        """A note for each system the record names whose key was renewed after the record took
        its address and account."""
        if deployed.pressed_at is None:
            return []
        renewals = await renewals_in(uow.conn)
        notes = [
            key_renewed(system, *renewals[system], self._time_zone)
            for system in deployed.systems
            if system in renewals and renewals[system][1] > deployed.pressed_at
        ]
        tell = await tell_renewed(uow.conn)
        if (
            tell is not None
            and tell[1] > deployed.pressed_at
            and any(system in TELL_SYSTEMS for system in deployed.systems)
        ):
            notes.append(teams_address_renewed(*tell, self._time_zone))
        return notes

    async def _end_quietly(
        self, uow: UnitOfWork, execution: N8nExecutionId, nothing: NothingToRun
    ) -> NothingToRun:
        await self._book.keep_quiet(uow, execution, nothing.why)
        return nothing

    async def _not_ours(
        self, uow: UnitOfWork, execution: N8nExecutionId, workflow_id: str
    ) -> Refused | TryLater:
        """A workflow no use case runs. The platform's daily self-test is one: its Read is
        refused on purpose, so the execution fails and the error workflow reports it."""
        if self._failures is None:
            return NOT_OURS
        match await self._self_test(await self._failures.platform_workflows(), workflow_id):
            case TryLater() as later:
                return later
            case False:
                return NOT_OURS
            case True:
                await self._self_tests.sent(uow, execution, workflow_id)
                return SELF_TEST_FAILS

    async def _self_test(
        self, platform: Mapping[str, PlatformWorkflow], workflow_id: str
    ) -> bool | TryLater:
        """Whether the workflow is the platform's daily self-test. n8n is asked where it holds
        the self-test only for the self-test's own executions."""
        self_test = platform.get(SELF_TEST)
        if self._failures is None or self_test is None or self_test.id != workflow_id:
            return False
        return await self._failures.in_place(self_test)

    async def _pending_for(
        self, uow: UnitOfWork, issued: IssuedStart, execution: N8nExecutionId
    ) -> RunRecord | Refused:
        """The run a start was issued for, while it still waits to start. The start is used up
        either way, so it never starts anything twice."""
        if not await self._book.use_start(uow, issued.nonce, execution):
            return START_USED
        record = await self._store.load_run(uow, issued.run_id, lock=True)
        assert record is not None
        return record if isinstance(record.state, Pending) else START_TOO_LATE

    async def _new_run(
        self,
        uow: UnitOfWork,
        own: OwnWorkflow,
        started_by: UserId,
        trigger: Literal["person", "schedule"],
        execution: N8nExecutionId,
        mode: str,
        joined: tuple[UserId, ...],
    ) -> RunId:
        spec = replace(own.spec, trigger=trigger)
        names = await self._store.names(uow, [started_by])
        created = run_created(
            spec.use_case_id,
            spec.use_case_version,
            spec.use_case_name,
            user_actor(started_by, names[started_by]),
            trigger,
        )
        run_id = RunId(new_id("run"))
        waiting = await self._book.waiting_run(uow, spec.use_case_id)
        state: RunState
        if waiting is None:
            state = working_on(run_id, execution, 1, uow.now)
            events = linked_events(created, execution, mode)
        else:
            state = Skipped(run_id, waiting)
            events = skipped_events(created, execution, mode, waiting)
        parties = tuple(dict.fromkeys(joined))
        record = RunRecord(
            run_id, spec, started_by, uow.now, uow.now, 1, state, (), None, joined_by=parties
        )
        await self._store.insert_run(uow, record, f"n8n:{execution}")
        await self._activity.append(uow, run_id, events)
        return run_id

    async def _touch(self, uow: UnitOfWork, run_id: RunId, execution: N8nExecutionId) -> None:
        record = await self._store.load_run(uow, run_id, lock=True)
        if record is None:
            return
        match record.state:
            case Working(execution=live) if live == execution:
                await self._touch_record(uow, record)
            case _:
                pass

    async def _touch_record(self, uow: UnitOfWork, record: RunRecord) -> RunRecord:
        assert isinstance(record.state, Working)
        return await self._store.save_run(uow, record, record.state.touch(uow.now))

    async def _work(self, admitted: Admitted, call: NodeCall) -> Work:
        reading = await self.record_for_reads(admitted.run_id) if call.kind in READS else None
        if isinstance(reading, Refused):
            return Stopped(
                Failure(FailureReason.SAFETY_DENIED, reading.detail, False, call.node_name)
            )
        match call.work:
            case RecordCall():
                return Done(Recorded(goes_on=True))
            case ReadCall(source, place) if (
                source == GITHUB_RELEASES and place == WATCHLIST_PLACE.id
            ):
                return _read_watchlist(admitted.record.spec.task)
            case ReadCall(source, place) if source == GITHUB_RELEASES:
                answer = read_answer(await self.read_github(reading, place))
                return Done(answer) if isinstance(answer, Answer) else answer
            case ReadCall(source, place, query):
                answer = read_answer(await self._sources.read(source, place, query))
                return Done(answer) if isinstance(answer, Answer) else answer
            case AgentCall(agent) if agent == WATCHLIST_CHECKER.id:
                return await self._check_watchlist(admitted)
            case AgentCall(agent, inputs):
                return await self._run_agent(admitted, agent, inputs, reading)
            case AskCall(resume_url):
                return Asking(resume_url)
            case WriteCall():
                raise AssertionError("a write is carried by _write, never by _work")
            case TellCall() as tell:
                return await self._tell(admitted, call, tell)
            case ProposeCall(action, place, title, body, subject):
                entry = self._catalog.write(action)
                proposed = WriteAction(
                    entry.connector,
                    entry.operation,
                    {entry.target_key: place},
                    {"title": title, "body": body},
                )
                return Done(Answer(()), _recorded(at_sites((proposed,), self._sites), subject))

    async def _run_agent(
        self,
        admitted: Admitted,
        agent: str,
        inputs: Mapping[str, str],
        reading: Deployed | None = None,
    ) -> Work:
        record = admitted.record
        task = record.spec.task
        pinned = (
            next((run.card for run in task.agents if run.card.id == agent), None)
            if isinstance(task, CardsTask)
            else None
        )
        match await self._workflows.agent_run(agent, inputs, pinned):
            case None:
                return unknown("agent", agent)
            case CannotRun(detail):
                return Refused(422, detail)
            case AgentToRun(card_run, release_of):
                pass
        release = None if release_of is None else await self._newest_release(release_of, reading)
        if isinstance(release, Refused | TryLater):
            return release
        card = CardToRun(card=card_run.card, values=dict(card_run.values))
        request = await self._request(admitted, CardsInputs(agents=[card]))
        match await self._agents.run_task(request):
            case AgentUnavailable(detail):
                return TryLater(detail)
            case AgentRejected(detail):
                return Stopped(Failure(FailureReason.AGENT_ERROR, detail, retryable=False))
            case TaskFailed(error=error, events=events):
                detail = f"{error.type}: {error.message}"
                failure = Failure(FailureReason.AGENT_ERROR, detail, retryable=error.retryable)
                return Stopped(failure, tuple(events))
            case TaskFinished(output=output, events=events):
                task = CardsTask((card_run,))
                match review_cards(task, output.proposed):
                    case Unusable(detail):
                        failure = Failure(FailureReason.AGENT_ERROR, detail, retryable=False)
                        return Stopped(failure, tuple(events))
                    case ReviewedCards() as reviewed:
                        bound = bind_cards(task, reviewed)
                if isinstance(bound, UnboundIntent):
                    detail = f"No connector is bound for {', '.join(bound.kinds)}"
                    failure = Failure(FailureReason.UNBOUND_INTENT, detail, retryable=False)
                    return Stopped(failure, tuple(events))
                # The agent's whole report, so the Approvers of an Ask an Approver step after it
                # read all of it (DG-ASK). The summary is its first 300 characters.
                found: dict[str, Any] = {
                    "summary": output.report or output.summary,
                    "findings": [f.model_dump(mode="json") for f in output.findings],
                }
                subject = None if release is None else f"{release_of}@{release}"
                actions = _recorded(at_sites(bound, self._sites), subject)
                if release_of is not None:
                    found = release_compared(found, newer=bool(actions), version=release)
                return Done(Answer((found,)), actions, tuple(events))

    async def _request(
        self, admitted: Admitted, inputs: CardsInputs | WatchlistInputs
    ) -> TaskRequest:
        record = admitted.record
        async with self._db.transaction("orchestration") as uow:
            model = None if self._models is None else await self._models.access(uow)
            last_start = await self._store.last_finished_start(
                uow, record.spec.use_case_id, record.run_id
            )
        # The last run's own day in the team's zone, as the old engine tells the agent, so a card
        # that searches since its last run leaves no gap.
        last_run_on = None if last_start is None else last_start.astimezone(self._time_zone).date()
        assert isinstance(record.state, Working)
        url, token = self._mint_callback(
            admitted.run_id, admitted.task_id, record.state.callback_expires_at
        )
        return TaskRequest(
            task_id=admitted.task_id,
            run_id=admitted.run_id,
            instruction=record.spec.instruction,
            inputs=inputs,
            carry_forward=CarryForward(last_run_on=last_run_on),
            time_zone=self._time_zone.key,
            callback=Callback(url=url, token=token),
            model=model,
        )

    async def _check_watchlist(self, admitted: Admitted) -> Work:
        """The watchlist's one Agent block (D11). The agents check every listed software, the same
        review as before the move reads their answer, and each upgrade ticket names its software
        and version as its subject, so a use case never raises it twice."""
        record = admitted.record
        task = record.spec.task
        if not isinstance(task, WatchlistTask):
            return NOT_A_WATCHLIST_RUN
        match await self._agents.run_task(await self._request(admitted, watchlist_inputs(task))):
            case AgentUnavailable(detail):
                return TryLater(detail)
            case AgentRejected(detail):
                return Stopped(Failure(FailureReason.AGENT_ERROR, detail, retryable=False))
            case TaskFailed(error=error, events=events, findings=findings):
                unread = all_could_not_read(task, error, findings)
                if unread is not None:
                    await self._learn(record, unread)
                detail = f"{error.type}: {error.message}"
                failure = Failure(FailureReason.AGENT_ERROR, detail, retryable=error.retryable)
                return Stopped(failure, tuple(events))
            case TaskFinished(output=output, events=events):
                pass
        match review(task, output.findings, output.proposed):
            case Unusable(detail):
                failure = Failure(FailureReason.AGENT_ERROR, detail, retryable=False)
                return Stopped(failure, tuple(events))
            case Reviewed() as reviewed:
                pass
        intents = [ProposedIntent(p.kind, dict(p.fields), p.reason) for p in output.proposed]
        bound = bind(intents, record.spec.bindings)
        if isinstance(bound, UnboundIntent):
            detail = f"No connector is bound for {', '.join(bound.kinds)}"
            failure = Failure(FailureReason.UNBOUND_INTENT, detail, retryable=False)
            return Stopped(failure, tuple(events))
        await self._learn(record, reviewed)
        subjects = {ticket.action_index: ticket_subject(ticket) for ticket in reviewed.tickets}
        tickets = tuple(
            replace(action, subject=subjects.get(index))
            for index, action in enumerate(at_sites(bound, self._sites))
        )
        found = {
            "summary": output.summary,
            "findings": [f.model_dump(mode="json") for f in output.findings],
        }
        actions = tuple(actions_adapter.dump_python(tickets, mode="json"))
        return Done(Answer((found,)), actions, tuple(events))

    async def _learn(self, record: RunRecord, reviewed: Reviewed) -> None:
        """What the check read about each software, kept once it is known, as before the move.
        The same review again changes nothing."""
        async with self._db.transaction("orchestration") as uow:
            await self._watch.record_review(uow, record, reviewed, None)

    async def _newest_release(
        self, repo: str, reading: Deployed | None
    ) -> str | None | Refused | TryLater:
        """Read by our API, not taken from the agent's words, so it can key the change across
        runs. None when the repository has no release the tag rule counts. A Read block would get
        the same refusal or try again (`read_answer`)."""
        match read_answer(await self.read_github(reading, repo)):
            case Answer(items):
                newest = items[0].get("id") if items else None
                return newest if isinstance(newest, str) else None
            case not_read:
                return not_read

    async def _tell(self, admitted: Admitted, call: NodeCall, tell: TellCall) -> Kept | TryLater:
        """A notice under the Tell rule (ENGINE-PLAN 2.3.12, D19): composed from what the run
        read, with what the gateway made after a yes once the run has succeeded, and sent
        nowhere in a test run. A Tell keeps each of its answers here, a refusal too."""
        record = admitted.record
        ending = ending_of(record.state)
        async with self._db.transaction("orchestration") as uow:
            results = await self._book.results_in_run(uow, record.run_id)
            test = record.spec.stops_at_gate or await self._book.started_as_test(uow, record.run_id)
        if not results and not ending.made:
            # Nothing read and nothing made: no notice may carry anything, and that is no fault
            # of the run (W16h A7).
            return await self._keep_tell(
                admitted, call, Told("nothing_to_report", NOTHING_TO_REPORT)
            )
        if self._tells is None:
            return await self._keep_tell(admitted, call, NO_TEAMS)
        reach = REACH[tell.where]
        if tell.what == "only_when_something_to_report" and not something_to_report(
            results, ending.made
        ):
            return await self._keep_tell(
                admitted, call, Told("nothing_to_report", NOTHING_TO_REPORT)
            )
        outlet = await self._tells.now()
        setup = outlet.setup
        left_out = None
        if reach.email and not setup.email_to and not outlet.practice:
            if not reach.card:
                return await self._keep_tell(
                    admitted, call, Told("not_set_up", EMAIL_NOT_CONNECTED)
                )
            reach, left_out = REACH["channel"], NOT_EMAILED
        if test:
            line = would_have_line(reach, setup.channel)
            return await self._keep_tell(admitted, call, Told("would_have_sent", line))
        message = compose(record.spec.use_case_name, results, reach, setup, record.run_id, ending)
        return await self._send(admitted, call, outlet, message, reach, left_out)

    async def _keep_tell(
        self, admitted: Admitted, call: NodeCall, answer: Told | Refused
    ) -> Kept | TryLater:
        async with self._db.transaction("orchestration") as uow:
            kept = await self._book.keep(
                uow, call, admitted.run_id, answer, call_id=admitted.call_id
            )
            if kept and isinstance(answer, Told):
                await self._note_told(uow, admitted.run_id, call.node_name, answer)
        return Kept(answer) if kept else BUSY

    async def _note_told(self, uow: UnitOfWork, run_id: RunId, block: str, told: Told) -> None:
        event = told_event(block, told)
        if event is not None:
            await self._activity.append(uow, run_id, [event])

    async def _send(
        self,
        admitted: Admitted,
        call: NodeCall,
        outlet: TellOutlet,
        message: TellMessage,
        reach: Reach,
        left_out: str | None = None,
    ) -> Kept | TryLater:
        """Keeps the Tell as sending before the post, so a flow that posted and then answered 5xx,
        or a stop mid-post, is never posted again: a repeat gets "sending, not confirmed"."""
        sending = Told("sending", SENDING_LINE)
        async with self._db.transaction("orchestration") as uow:
            kept = await self._book.keep(
                uow, call, admitted.run_id, sending, call_id=admitted.call_id
            )
        if not kept:
            return BUSY
        try:
            await outlet.send(admitted.run_id, call.node_name, message)
            channel = outlet.setup.channel
            if not outlet.practice:
                sent = sent_line(reach, channel)
                told = Told("sent", sent if left_out is None else f"{sent} {left_out}")
            elif outlet.in_teams_panel and reach.card:
                told = Told("posted_in_practice", posted_in_practice_line(reach, channel))
            else:
                said = (
                    NOT_POSTED
                    if reach.card
                    else would_have_line(reach, channel, TEAMS_NOT_CONNECTED)
                )
                told = Told("not_set_up", said)
        except NotConfirmed as why:
            told = Told("not_confirmed", not_confirmed_line(str(why)))
        async with self._db.transaction("orchestration") as uow:
            if await self._book.settle(uow, admitted.call_id, told):
                await self._note_told(uow, admitted.run_id, call.node_name, told)
        return Kept(told)

    async def _finish(
        self, uow: UnitOfWork, admitted: Admitted, call: NodeCall, work: Work
    ) -> CallResult:
        record = await self._store.load_run(uow, admitted.run_id, lock=True)
        assert record is not None
        if isinstance(work, TryLater):
            await self._book.release(uow, admitted.call_id)
            return work
        if isinstance(work, Kept):
            return work.answer
        events = work.events if isinstance(work, Done | Stopped) else ()
        if events:
            await self._activity.ingest_agent_events(uow, admitted.run_id, admitted.task_id, events)
        state = record.state
        if not (isinstance(state, Working) and state.execution == call.execution_id):
            why = run_stopped(f"it moved on while this block worked: it is {state_name(state)}.")
            await self._book.keep(uow, call, admitted.run_id, why, call_id=admitted.call_id)
            return why
        match work:
            case Asking(resume_url):
                return await self._ask(uow, record, admitted, call, resume_url)
            case Refused():
                await self._book.keep(uow, call, admitted.run_id, work, call_id=admitted.call_id)
                return work
            case Stopped(failure):
                stopped = run_stopped(failure.message)
                if not await self._book.keep(
                    uow, call, admitted.run_id, stopped, call_id=admitted.call_id
                ):
                    return BUSY
                await self._commit(uow, record, state.fail(failure))
                await self._store.cancel_outbox(uow, admitted.run_id)
                return stopped
            case Done(answer, actions):
                earlier = await self._book.answered_in_run(uow, admitted.run_id, call)
                if earlier is not None and isinstance(answer, Answer):
                    answer, actions = answer_of(earlier, replayed=True), ()
                if not await self._book.keep(
                    uow, call, admitted.run_id, answer, actions, call_id=admitted.call_id
                ):
                    return BUSY
                if earlier is None and isinstance(answer, Answer):
                    lines = (_found(call, state, answer, actions), _read(call, answer))
                    said = [line for line in lines if line is not None]
                    if said:
                        await self._activity.append(uow, admitted.run_id, said)
                return answer

    async def _ask(
        self, uow: UnitOfWork, record: RunRecord, admitted: Admitted, call: NodeCall, url: str
    ) -> CallResult:
        """Asks for a yes on the run's proposal, held in n8n (ENGINE-PLAN 2.3.4), and before the
        steps the deploy record says this step guards (DG-ASK). With nothing proposed, a step
        after a proposal asks only when one of n8n's own blocks that could change something comes
        after its Yes exit, and leaves by Nothing to change otherwise. Any other step asks about
        the items it holds (walk 9, major M1). On a yes with nothing proposed the run carries on.
        A test run stops here and asks nobody. A step with a number, as the deploy record of the
        version that runs names it, asks nobody when our own count of the run's records is at or
        under it, and the run goes on as after a yes (ADR 0070, section 5)."""
        working = record.state
        assert isinstance(working, Working) and isinstance(call.work, AskCall)
        actions, left_out = await self._still_to_make(uow, record)
        unread = await self._watch.unread(uow, record)
        proposal = Proposal(ProposalId(new_id("prp")), record.run_id, actions, digest(actions))
        shown = (proposal.id, proposal.digest, tuple(describe(action) for action in actions))
        test = record.spec.stops_at_gate or await self._book.started_as_test(uow, record.run_id)
        step = admitted.step
        assert step is not None or test, "only a check asks with no step its record names"
        asked = Asked(() if step is None else step.guards, call.work.items)
        request = None
        result: AskAnswer | Refused
        moved: Moved[Any]
        if step is not None and not actions and not step.asks_with_nothing_proposed:
            result, moved = NothingToChange(), working.nothing_to_change(left_out)
        elif step is None or test:
            result, moved = TEST_RUN_STOPS, working.stop_at_gate(shown, left_out, unread)
        elif self._box is None:
            failure = Failure(FailureReason.SAFETY_DENIED, CANNOT_SEAL, False, call.node_name)
            result, moved = run_stopped(CANNOT_SEAL), working.fail(failure)
        elif (waiting := await self._book.waiting_run(uow, record.spec.use_case_id)) is not None:
            result, moved = NothingToChange(), working.skip(waiting)
        elif (refused := not_shown(asked.items)) is not None:
            failure = Failure(FailureReason.SAFETY_DENIED, refused.detail, False, call.node_name)
            result, moved = refused, working.fail(failure)
        else:
            binds = None if actions else asked.digest
            seen = binds or proposal.digest
            counted, count_id = await self._count(
                uow, record, call, step, asked, len(actions), seen
            )
            if counted is not None and not counted.asks:
                let_on = NobodyAsked(count_id, call.node_name, counted)
                result = NotAsked()
                moved = working.go_on_unasked(shown, let_on, uow.now, left_out, unread)
            else:
                asked = replace(asked, counted=counted)
                request = request_for(
                    record, proposal, uow.now, self._time_zone, step.approvers, binds
                )
                summary = await self._book.found(uow, record.run_id)
                steps = steps_view(request, ())
                result = Waiting(request.id)
                link = approval_link(request.id)
                on_yes = "act" if actions else "carry_on"
                moved = working.ask(
                    shown, request.id, steps, link, summary, left_out, unread, on_yes
                )
        if not await self._book.keep(uow, call, record.run_id, result, call_id=admitted.call_id):
            return BUSY
        if actions or request is not None:
            await self._store.insert_proposal(uow, proposal)
        if request is not None and self._box is not None:
            held = HeldWait(call.execution_id, self._box.seal(url))
            await self._store.insert_approval(uow, request, held)
            await self._store.insert_asked(uow, request.id, asked)
        if isinstance(moved.state, AwaitingApproval | Acting) and isinstance(
            task := record.spec.task, WatchlistTask
        ):
            tickets = tickets_in(task, [action.subject for action in proposal.actions])
            await self._watch.record_review(uow, record, Reviewed((), tickets), proposal)
        record = await self._commit(uow, record, moved)
        if isinstance(moved.state, AwaitingApproval) and request is not None:
            await enqueue_announcement(uow, self._store, record.run_id, request.id)
        return result

    async def _count(
        self,
        uow: UnitOfWork,
        record: RunRecord,
        call: NodeCall,
        step: AskStep,
        asked: Asked,
        changes: int,
        seen: Digest,
    ) -> tuple[Counted | None, CountId]:
        """Counts the run's records at the step and keeps the count, whether the step asks or not,
        since the steps and the tries of a run add up. `seen` is the digest of what it asks about
        or lets go on."""
        one = StepCall(record.run_id, call.node_name, call.execution_id)
        held = await self._counts.before(uow, one, records_at(step, changes, len(asked.items)))
        counted = counted_at(step, held, asked.items)
        return counted, await self._counts.keep(uow, one, held, counted, seen)

    async def _still_to_make(
        self, uow: UnitOfWork, record: RunRecord
    ) -> tuple[tuple[WriteAction, ...], tuple[str, ...]]:
        """What the run's blocks proposed, less each change whose subject is made already, so the
        Approvers see only what will be made (ENGINE-PLAN 2.3.8)."""
        proposed = await self._book.proposed(uow, record.run_id)
        use_case = record.spec.use_case_id
        subjects = {subject_key(use_case, a.subject) for a in proposed if a.subject is not None}
        return still_to_make(use_case, proposed, await made_subjects(uow, subjects))

    async def _write(self, call: NodeCall) -> CallResult:
        """Make the approved changes (ENGINE-PLAN 2.3.8). The gateway makes the run's own approved
        proposal, checked against our records as it is made. The call says nothing about what."""
        if self._gateway is None:
            return TryLater("This platform has no write gateway, so it makes no changes.")
        first = await self._check_at_start(call, None)
        async with self._db.nesting("orchestration") as uow:
            admitted = await self._admit_write(uow, call, self._gateway, first)
        await self._name_the_stop(call, first)
        if not isinstance(admitted, Writing):
            return admitted
        carried = await self._gateway.execute(admitted.write)
        async with self._db.transaction("orchestration") as uow:
            return await self._finish_write(uow, admitted, call, carried)

    async def _admit_write(
        self, uow: UnitOfWork, call: NodeCall, gateway: WriteGateway, first: AtFirstCall
    ) -> Writing | CallResult:
        linked = await self._linked_run(uow, call, first)
        if not isinstance(linked, str):
            return linked
        run_id = linked
        record = await self._store.load_run(uow, run_id, lock=True)
        assert record is not None
        record = await self._take_a_yes_to_carry_on(uow, record, call.execution_id)
        test = record.spec.stops_at_gate or await self._book.started_as_test(uow, run_id)
        version: RanVersion | None = None
        if isinstance(record.state, Working | Acting | AwaitingApproval | Lost):
            found = await self._ran_version(uow, call.execution_id, test)
            if isinstance(found, Refused):
                return await self._stop_writes(uow, call, record, found)
            version = found
        deployed = None if version is None else version.deployed
        writing = WritingAs(call.node_name, test, deployed)
        held = await self._the_request(uow, record.state)
        if writing.unasked and not test and held is None:
            named = await self._running_block(call)
            if not isinstance(named, ExecutionFacts):
                return named
        if (
            isinstance(record.state, Working)
            and record.state.passed is not None
            and record.state.execution == call.execution_id
            and not writing.unasked
            and not (await self._still_to_make(uow, record))[0]
        ):
            # After a yes to carry on, or a step nobody was asked at, nothing of the run waits for
            # this write: it makes nothing, and the run goes on (DG-ASK). With something still to
            # make it needed a yes of its own, and admit_write stops the run.
            nothing = WriteAnswer(0, 0, ())
            await self._book.keep(uow, call, run_id, nothing)
            return nothing
        match admit_write(record.state, call.execution_id, held, uow.now, writing):
            case Refused() as refused:
                return await self._refuse(uow, call, run_id, refused)
            case StopRun(refused, moved):
                await self._commit(uow, record, moved)
                await self._store.cancel_outbox(uow, run_id)
                return await self._refuse(uow, call, run_id, refused)
            case Answered(answer):
                await self._book.keep(uow, call, run_id, answer)
                return answer
            case EndTest(working):
                trial = None if version is None else version.deployed or version.trial
                makes = WritingAs(call.node_name, test, trial).makes
                return await self._end_test(uow, call, record, working, makes)
            case ActAsDeployed(working, by, makes):
                acting_now = await self._act_as_deployed(uow, call, record, working, by, makes)
                if not isinstance(acting_now, tuple):
                    return acting_now
                record, acting = acting_now
            case Carry(acting, took_yes):
                if took_yes is not None:
                    record = await self._commit(uow, record, took_yes)
        proposal = await self._store.load_proposal(uow, acting.proposal_id)
        assert proposal is not None
        standing = (
            None
            if deployed is None
            else DeployedBy(deployed.by, writing.unasked, deployed.approvers)
        )
        verdict = check(
            acting,
            WritingRun(record.spec.use_case_id, test, standing),
            proposal,
            await self._evidence(uow, acting, held),
            gateway.registry,
            gateway.sites,
        )
        match verdict:
            case Deny(reason):
                words = denied_words(reason, acting.proof)
                failure = Failure(FailureReason.SAFETY_DENIED, words, False, call.node_name)
                denied = write_denied(DENIED_ON_THE_WIRE[reason], words)
                await self._commit(uow, record, acting.fail(failure).preceded_by(denied))
                await self._store.cancel_outbox(uow, run_id)
                return await self._refuse(uow, call, run_id, Refused(403, words))
            case AuthorizedWrite() as write:
                return Writing(run_id, await self._book.claim(uow, call, run_id), write)

    async def _end_test(
        self,
        uow: UnitOfWork,
        call: NodeCall,
        record: RunRecord,
        working: Working,
        makes: frozenset[str],
    ) -> CallResult:
        """A test run's first write ends it, passed, with what the write would make live with no
        request, the proposals of the blocks `makes` names, and makes nothing (spike DG-S2). The
        block keeps the answer, so n8n's retries of it get the same."""
        actions, left_out = await self._made_with_no_request(uow, record, makes)
        unread = await self._watch.unread(uow, record)
        proposal = Proposal(ProposalId(new_id("prp")), record.run_id, actions, digest(actions))
        shown = (proposal.id, proposal.digest, tuple(describe(action) for action in actions))
        answer = WouldMake(len(actions))
        await self._book.keep(uow, call, record.run_id, answer)
        if actions:
            await self._store.insert_proposal(uow, proposal)
        await self._commit(uow, record, working.would_make(shown, left_out, unread))
        return answer

    async def _running_block(self, call: NodeCall) -> ExecutionFacts | CallResult:
        """The facts of the execution, whose running block, by n8n's own record, must be the one
        the call's body names: for a write with no Ask, which is let through by that name, and
        for a call that may propose changes, which such a write makes by that name. One n8n
        can't show is refused too, as n8n retries it. Neither is kept, so the real block's own
        call still gets its answer. It costs one read of the execution from n8n."""
        facts = await self._n8n.execution(call.execution_id)
        if facts is None:
            return NO_EXECUTION
        if facts.running is None or facts.running != call.node_name:
            log.warning(
                "refused %s call %r of n8n execution %s: n8n runs %r",
                call.kind,
                call.node_name,
                call.execution_id,
                facts.running,
            )
            return NOT_THE_RUNNING_BLOCK
        return facts

    async def _act_as_deployed(
        self,
        uow: UnitOfWork,
        call: NodeCall,
        record: RunRecord,
        working: Working,
        by: UserId,
        makes: frozenset[str],
    ) -> tuple[RunRecord, Acting] | CallResult:
        """The run's proposal, made at the write (`_made_with_no_request`). With nothing left to
        make the run succeeds with nothing to change."""
        actions, left_out = await self._made_with_no_request(uow, record, makes)
        if not actions:
            nothing = WriteAnswer(0, 0, ())
            await self._book.keep(uow, call, record.run_id, nothing)
            await self._commit(uow, record, working.nothing_to_change(left_out))
            return nothing
        proposal = Proposal(ProposalId(new_id("prp")), record.run_id, actions, digest(actions))
        shown = (proposal.id, proposal.digest, tuple(describe(action) for action in actions))
        await self._store.insert_proposal(uow, proposal)
        moved = working.act_as_deployed(shown, by, uow.now, left_out)
        return await self._commit(uow, record, moved), moved.state

    async def _made_with_no_request(
        self, uow: UnitOfWork, record: RunRecord, makes: frozenset[str]
    ) -> tuple[tuple[WriteAction, ...], tuple[str, ...]]:
        """What a write makes with no request: what the blocks `makes` names proposed, less each
        change whose subject a run of the workflow made already, so a rerun makes nothing twice.
        A change any other block proposed waits for an Approver's yes and is left out."""
        proposed = await self._book.proposed_by(uow, record.run_id)
        own = [action for block, action in proposed if block in makes]
        held_back = tuple(
            f"Left out, it needs an Approver to approve it: {describe(action).line}."
            for block, action in proposed
            if block not in makes
        )
        use_case = record.spec.use_case_id
        subjects = {subject_key(use_case, a.subject) for a in own if a.subject is not None}
        actions, left_out = still_to_make(use_case, own, await made_subjects(uow, subjects))
        return actions, (*left_out, *held_back)

    async def _evidence(self, uow: UnitOfWork, acting: Acting, held: TheRequest | None) -> Evidence:
        """What our own records hold behind the proof the run names."""
        match acting.proof:
            case ByCount(count_id):
                return await self._counts.let_go_on(uow, count_id)
            case ByApproval() | ByDeploy():
                return None if held is None else OnRequest(held.request, held.decisions)

    async def _the_request(self, uow: UnitOfWork, state: RunState) -> TheRequest | None:
        match state:
            case (
                AwaitingApproval(approval_id=approval_id)
                | Acting(proof=ByApproval(approval_id))
                | Lost(approval_id=approval_id)
            ):
                pass
            case _:
                return None
        request = await self._store.load_approval(uow, approval_id)
        assert request is not None
        decisions = tuple(await self._store.load_decisions(uow, approval_id))
        held = await self._store.held_wait(uow, approval_id)
        return TheRequest(request, decisions, None if held is None else held.execution_id)

    async def _finish_write(
        self, uow: UnitOfWork, writing: Writing, call: NodeCall, carried: Carried
    ) -> CallResult:
        """Keeps the answer and moves the run. What this try made is logged even when the run
        moved on meanwhile, such as past its deadline."""
        record = await self._store.load_run(uow, writing.run_id, lock=True)
        assert record is not None
        answer = write_answer(carried)
        if not await self._book.keep(uow, call, writing.run_id, answer, call_id=writing.call_id):
            await self._activity.append(uow, writing.run_id, [write_done(w) for w in carried.fresh])
            return BUSY
        match record.state:
            case Acting(claimant=claimant) as acting if claimant == call.execution_id:
                await self._commit(uow, record, after_write(acting, carried))
                if carried.failure is not None:
                    await self._store.cancel_outbox(uow, writing.run_id)
            case _:
                await self._activity.append(
                    uow, writing.run_id, [write_done(w) for w in carried.fresh]
                )
        return answer

    async def _commit(
        self,
        uow: UnitOfWork,
        record: RunRecord,
        moved: Moved[Any],
        *,
        joined: Sequence[UserId] = (),
    ) -> RunRecord:
        saved = await self._store.save_run(uow, record, moved.state, joined=joined)
        await self._activity.append(uow, record.run_id, moved.events)
        await self._watch.run_moved(uow, record, moved.state)
        if self._stop_cards is not None:
            await self._stop_cards.run_moved(uow, record, moved.state)
        return saved


READS: Final[frozenset[NodeKind]] = frozenset({"read", "agent"})
"""The calls that read a system with its key: our Read block, and an agent, which reads through
our API while its block works."""


def _one(person: UserId | None) -> tuple[UserId, ...]:
    return () if person is None else (person,)


def _quiet(kind: NodeKind) -> Recorded | Answer | NothingToChange:
    """What a block gets in an execution that ends at its first call, so its path ends there
    without a fault."""
    match kind:
        case "record":
            return Recorded(goes_on=False)
        case "ask":
            return NothingToChange()
        case _:
            return Answer(())


FOUND_LINE: Final = 300
"""As long as the agent runtime's own one-line summary."""


def _found(
    call: NodeCall, working: Working, answer: Answer, actions: Sequence[Mapping[str, Any]]
) -> PendingEvent | None:
    """What an Agent block's agents found, kept in the run's log, which outlives the request
    that shows it only while it waits. The Portal reads it from the agents' step, as before. The
    log keeps one line of it: the item holds the whole report, for the Approvers."""
    summary = answer.items[0].get("summary") if call.kind == "agent" and answer.items else None
    if not isinstance(summary, str) or not summary:
        return None
    outcome = "proposed" if actions else "nothing_to_write"
    return step_finished(
        StepName.RUN_AGENTS,
        call.execution_id,
        working.try_number,
        outcome,
        one_line(summary, FOUND_LINE),
    )


READ_FROM: Mapping[str, tuple[str, str, str]] = {
    GITHUB_RELEASES: ("GitHub", "release", "releases"),
    JIRA_TICKETS: ("Jira", "ticket", "tickets"),
    CONFLUENCE_PAGE: ("Confluence", "page", "pages"),
}
"""Each Read source's system, and what one and many of its items are called."""


READ_ITEMS_KEPT: Final = 50
"""How many of a Read's items its event names. The run page lists a few and offers the rest."""
READ_TITLE_LIMIT: Final = 200


def _read_items(answer: Answer) -> list[ReadItem]:
    kept: list[ReadItem] = []
    for item in answer.items[:READ_ITEMS_KEPT]:
        key = item.get("id")
        if not isinstance(key, str) or not key:
            continue
        title = item.get("title")
        kept.append(
            ReadItem(
                key=key, title=one_line(title, READ_TITLE_LIMIT) if isinstance(title, str) else ""
            )
        )
    return kept


def _read(call: NodeCall, answer: Answer) -> PendingEvent | None:
    """What a Read block found, for the run's history. The software watchlist's own Read lists
    the software it checks, which the checker's lines say."""
    match call.work:
        case ReadCall(source, place) if source in READ_FROM and place != WATCHLIST_PLACE.id:
            system, one, many = READ_FROM[source]
        case _:
            return None
    count = len(answer.items)
    found = f"no {many}" if count == 0 else f"{count} {one if count == 1 else many}"
    most = ", the most a Read passes on" if answer.cut_off else ""
    line = f"Found {found} in {system}{most}."
    return PendingEvent(
        PLATFORM,
        "read",
        line,
        ReadData(block=call.node_name, found=count, line=line, items=_read_items(answer)),
    )


def _read_watchlist(task: Task) -> Done | Refused:
    """The software this check reads, from the run's own list, so the Read and the Agent block
    name the same software."""
    if not isinstance(task, WatchlistTask):
        return NOT_A_WATCHLIST_RUN
    return Done(Answer(listed(task)))


def _recorded(actions: Sequence[WriteAction], subject: str | None) -> tuple[Mapping[str, Any], ...]:
    """The actions a block adds to the run's proposal, each with what it is about, so a later
    change is never made twice for one subject (ENGINE-PLAN 2.3.8)."""
    about = tuple(replace(action, subject=subject) for action in actions)
    return tuple(actions_adapter.dump_python(about, mode="json"))
