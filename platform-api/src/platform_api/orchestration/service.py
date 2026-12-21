import asyncio
import contextlib
import logging
import traceback
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo

from platform_api.db import Database, UnitOfWork
from platform_api.decision_card import DecisionCard, GateAnswer, moment
from platform_api.monitoring import (
    PLATFORM,
    SAFETY_CHECKER,
    ActivityEvent,
    Actor,
    AgentEvent,
    ApprovalAdminsToldData,
    ApprovalAnnouncedData,
    ApprovalAnnounceFailedData,
    ApprovalDecidedData,
    ApprovalOutcomeNotPostedData,
    ApprovalRemindedData,
    ApprovalReminderFailedData,
    CannotRetry,
    CanRetry,
    DeniedReason,
    PendingEvent,
    RetryCheck,
    WireVerdict,
    WriteActionDeniedData,
    next_step,
    person_actor,
)
from platform_api.orchestration import approvals, live_check_words
from platform_api.orchestration.agents import (
    AgentRejected,
    AgentRuntime,
    AgentUnavailable,
    Callback,
    CardsInputs,
    CardToRun,
    CarryForward,
    ModelAccess,
    TaskFailed,
    TaskFinished,
    TaskOutput,
    TaskRequest,
    WatchlistInputs,
)
from platform_api.orchestration.approvals import (
    AlreadyRecorded,
    AnsweredIn,
    ApprovalRequest,
    ApprovalStatus,
    Approved,
    Closed,
    Decision,
    Declined,
    Ended,
    Invalid,
    Open,
    Refusal,
    Refused,
    Verdict,
    approval_status,
)
from platform_api.orchestration.cards import (
    ReviewedCards,
    bind_cards,
    review_cards,
    with_approvers,
)
from platform_api.orchestration.dispatch import (
    RETRY_POLICY,
    UNCONFIRMED_POST,
    WAKE_POLICY,
    ApprovalChannel,
    AskedStep,
    CardNotice,
    Delivered,
    DeliveryUnconfirmed,
    DispatchFailure,
    DispatchRefused,
    Gone,
    HeldWait,
    MessageRef,
    RetryPolicy,
    WakeDecision,
    WakeLanding,
    WakePolicy,
    Waker,
    WorkflowEngine,
    without_addresses,
)
from platform_api.orchestration.ended_tests import named
from platform_api.orchestration.live_check_run_start import RunStartChecks
from platform_api.orchestration.n8n_calls import (
    RETRY_UNREAD,
    Asked,
    FromTheStop,
    FromTheTrigger,
    RetryFrom,
    StartKind,
    unless_uncounted,
)
from platform_api.orchestration.n8n_starts import (
    RunStarts,
    StoppedByTheCheck,
    StoppedByTheLiveCheck,
)
from platform_api.orchestration.person_runs import (
    NeedsYouReason,
    PersonRuns,
    runs_of,
    without_stops_of,
    workflows_needing_you,
)
from platform_api.orchestration.questions import (
    Answer,
    AnswerRefusal,
    Question,
    QuestionId,
    answer_refusal,
    asked_with,
    insert_question,
    load_question,
    load_questions_for,
    repeats,
    requester_of,
    save_answer,
)
from platform_api.orchestration.reminders import (
    Due,
    Go,
    Later,
    Moment,
    Reminders,
    Wait,
    first_lines,
    names_of,
    next_try,
    reminded_words,
    team_now,
    told_words,
    wait_of,
)
from platform_api.orchestration.run_decision import RunAsked, run_card
from platform_api.orchestration.run_gist import RunGist, gist_of
from platform_api.orchestration.runs import (
    PLANNER,
    TEST_PASSED,
    Acting,
    AwaitingApproval,
    Begin,
    ByApproval,
    Expired,
    Failed,
    Failure,
    FailureReason,
    Leg,
    Lost,
    Moved,
    Pending,
    Proposed,
    Refuse,
    Rejected,
    Replay,
    ResumeAct,
    RunState,
    StepName,
    Succeeded,
    Supersede,
    Working,
    cannot_retry,
    created_events,
    deadline,
    fail,
    failed_data,
    referee,
    run_created,
    state_name,
    step_finished,
    stop_for_update,
    unread_in,
)
from platform_api.orchestration.spec import (
    CardsTask,
    RunSpec,
    RunStarted,
    WatchlistTask,
)
from platform_api.orchestration.stop_cards import StopCards
from platform_api.orchestration.store import (
    ANNOUNCE,
    REMIND,
    RETRY,
    SHOW_OUTCOME,
    START,
    START_LEG,
    TELL_STOPPED,
    WAKE,
    DecisionConflict,
    OutboxRow,
    RunRecord,
    Store,
)
from platform_api.orchestration.watch import (
    Reviewed,
    Unusable,
    all_could_not_read,
    review,
    unread_of,
    watchlist_inputs,
)
from platform_api.orchestration.watch_store import WatchStore
from platform_api.orchestration.working_hours import after_working_time
from platform_api.orchestration.write_actions import (
    AuthorizedWrite,
    Deny,
    DenyReason,
    OnRequest,
    OnTheSharedEngine,
    Proposal,
    ProposedIntent,
    UnboundIntent,
    WriteGateway,
    WriteRefused,
    WritingRun,
    at_sites,
    bind,
    check,
    describe,
    describe_at,
    digest,
    site_name,
)
from platform_api.shared import (
    FINISHED_WITHOUT_THE_CHANGE,
    JIRA_SITE_CHANGED,
    TEAM_TIME_ZONE,
    ApprovalId,
    Digest,
    N8nExecutionId,
    Principal,
    ProposalId,
    Role,
    RunId,
    TaskId,
    UseCaseId,
    UserId,
    new_id,
)
from platform_api.wire import (
    ApprovalStepStatus,
    ApprovalStepView,
    ApproverRef,
    StepOutcome,
    TeamsPost,
)
from platform_api.wire import RunState as RunStateName

log = logging.getLogger(__name__)


class ActivityLogPort(Protocol):
    async def append(
        self, uow: UnitOfWork, run_id: RunId, events: Iterable[PendingEvent]
    ) -> list[ActivityEvent]: ...

    async def last_seqs(self, uow: UnitOfWork, run_ids: Collection[RunId]) -> dict[RunId, int]: ...

    async def ingest_agent_events(
        self, uow: UnitOfWork, run_id: RunId, task_id: TaskId, events: Iterable[AgentEvent]
    ) -> list[ActivityEvent]: ...


type CallbackMinter = Callable[[RunId, TaskId, datetime], tuple[str, str]]
"""Mints the agent's callback `(url, token)` for a task. The same inputs give the same token."""


@dataclass(frozen=True)
class StepReply:
    proceed: bool
    outcome: StepOutcome
    detail: str


class RetryLater(Exception): ...


@dataclass(frozen=True)
class Sent:
    """A request posted to Teams: when, and everyone on the People list with the Approver role
    now, by name."""

    at: datetime
    approvers: Mapping[UserId, str]


@dataclass(frozen=True)
class NotSent:
    """A request whose post to Teams failed after every try. An Approver can still decide it in
    the app."""

    unconfirmed: bool = False


type Post = Sent | NotSent
"""How a request's post to Teams went. A request not tried yet has none."""


@dataclass(frozen=True)
class RunDetail:
    record: RunRecord
    last_seq: int
    proposal: Proposal | None
    approval: ApprovalRequest | None
    decisions: tuple[Decision, ...]
    post: Post | None = None
    retry: RetryCheck | None = None
    """For a stopped run, the check the retry press would make now (`check_retry`), which every
    read that offers Retry says. None for a run read without it, which offers no Retry."""


@dataclass(frozen=True)
class PastDecision:
    decision: Decision
    run: RunDetail
    gist: RunGist

    @property
    def connector(self) -> str | None:
        """Where the run wrote, or would write: its first write, else its first proposed one."""
        state = self.run.record.state
        if isinstance(state, Succeeded) and state.written:
            return state.written[0].connector
        actions = self.run.proposal.actions if self.run.proposal is not None else ()
        return actions[0].connector if actions else None


@dataclass(frozen=True)
class PastDecisions:
    decisions: tuple[PastDecision, ...]
    total: int


def _links(state: RunState) -> tuple[ProposalId | None, ApprovalId | None]:
    match state:
        case Proposed(proposal_id=pid):
            return pid, None
        case (
            AwaitingApproval(proposal_id=pid, approval_id=aid)
            | Acting(proposal_id=pid, proof=ByApproval(aid))
            | Rejected(proposal_id=pid, approval_id=aid)
            | Expired(proposal_id=pid, approval_id=aid)
            | Lost(proposal_id=pid, approval_id=aid)
        ):
            return pid, aid
        case Acting(proposal_id=pid):
            return pid, None
        case _:
            return None, None


@dataclass(frozen=True)
class ApprovalDetail:
    request: ApprovalRequest
    proposal: Proposal
    decisions: tuple[Decision, ...]
    why_not: Refusal | None
    run: RunRecord
    found: str
    not_checked: tuple[str, ...]
    """What the run couldn't check, by name, kept once the request is decided."""
    site_names: tuple[str, ...]
    """Where each action writes, as people read it, in the order of the proposal's actions."""
    questions: tuple[Question, ...]
    requester: UserId
    post: Post | None
    asked: Asked
    """What an Ask an Approver step showed beside the proposal: the steps it guards, and what
    the run brought to it (DG-ASK)."""
    card: DecisionCard


@dataclass(frozen=True)
class AskedOnRecord:
    """A run's request with all its decision card is made from, read at one moment."""

    request: ApprovalRequest
    proposal: Proposal
    record: RunRecord
    decisions: tuple[Decision, ...]
    asked: Asked
    names: Mapping[UserId, str]
    approvers: frozenset[UserId]
    """The request's parties who are Approvers now: only their own work keeps them from it."""

    @property
    def found(self) -> str:
        """What the agents wrote, while the request waits."""
        match self.record.state:
            case AwaitingApproval(approval_id=waiting, summary=summary) if (
                waiting == self.request.id
            ):
                return summary
            case _:
                return ""


@dataclass(frozen=True)
class Decided:
    status: ApprovalStatus
    decision: Decision
    repeated: bool


@dataclass(frozen=True)
class DecisionRefused:
    reason: Refusal


@dataclass(frozen=True)
class DecisionRace:
    pass


@dataclass(frozen=True)
class NotFound:
    pass


@dataclass(frozen=True)
class LiveCheckRefused:
    """An Approver's yes the live check didn't let through (ADR 0067, section 6): no decision
    was taken, nothing woke, and the request stays open."""

    words: str


type DecisionResult = Decided | DecisionRefused | DecisionRace | LiveCheckRefused | NotFound


@dataclass(frozen=True)
class _CheckTheYes:
    """A yes the live check must see before it is taken, with nothing written yet: the deploy
    record whose writes it asks, or None when the waiting run's record can't be found."""

    record: str | None


@dataclass(frozen=True)
class QuestionAsked:
    question: Question
    repeated: bool


@dataclass(frozen=True)
class QuestionRefused:
    reason: Refusal


@dataclass(frozen=True)
class KeyAskedAnother:
    """The Idempotency-Key already asked a question with other words, which is kept as it was."""


type AskResult = QuestionAsked | QuestionRefused | KeyAskedAnother | NotFound


@dataclass(frozen=True)
class QuestionAnswered:
    question: Question
    repeated: bool


@dataclass(frozen=True)
class AnswerRefused:
    reason: AnswerRefusal


type AnswerResult = QuestionAnswered | AnswerRefused | NotFound


RETRY_PATIENCE = timedelta(minutes=10)
"""How long a retry n8n took may take to call our API before a new press asks n8n again."""


@dataclass(frozen=True)
class Retried:
    resumes: Literal["pending", "acting"]
    """Where the run picks up: before n8n has run it, or while it makes the approved changes."""


@dataclass(frozen=True)
class NotRetryable:
    detail: str


type RetryResult = Retried | NotRetryable | NotFound


class RetryChecks(Protocol):
    async def retry_from(
        self,
        workflow_id: str,
        execution: N8nExecutionId | None,
        test: bool,
        starts_again: bool,
        earlier: Sequence[N8nExecutionId],
    ) -> RetryFrom | CannotRetry:
        """Where a failed run may carry on from, or why not, by the checks its first call makes:
        its workflow deleted or not on, the version that ran graded failed, and the block it
        stopped at. `execution` is the run's newest, or None when n8n never ran it, and
        `earlier` the run's other executions, oldest first. `starts_again`: whether the run may
        start again from its trigger, which a run at its write step may not, so only n8n's retry
        of a failed execution carries it on."""
        ...


NOT_CHECKED = "The platform can’t check this run just now, so it can’t be retried yet."
DRAFT_TEST_NEW = "A draft’s check can’t be retried. Do a check again."
"""A draft's test run counts its version only for the run its record binds (ADR 0061, amended
6 Dec 2026), so once it stops the next step is a new test run, which checks the draft again."""
TEST_STARTS_AGAIN = (
    "A check can only start again from its first step, and this one can’t. Do a check again."
)
"""n8n's own retry of a test run would run n8n's blocks in a run that isn't by hand, where their
pinned output may not stand in for them (DG-PIN)."""
NO_EXECUTION = "n8n holds no execution of this run to retry."
TRIED_NOT_LIVE = (
    "A retry can’t put this version live. Change it with Open in n8n, then deploy it again."
)
"""The test run of a new version beside the one in use: its deploy decides once whether that
version goes live, and a retry would only run the same test again (walk 12, minor 3)."""
NOT_CHECKED_IN_TIME = CannotRetry(
    "n8n didn’t answer in time. Open the run to see whether it can be retried."
)
"""A list's answer for a run whose retry check n8n didn't answer in time: no Retry there. The run's
own page and the press wait for the check."""
CHECKS_AT_ONCE = 4
"""How many retry checks a list makes at once, so a long list keeps database connections and n8n
free for everyone else."""


def approval_link(approval_id: ApprovalId) -> str:
    return f"/approvals/{approval_id}"


async def _through_channel[T](call: Awaitable[T]) -> T:
    """An adapter's call, with any error it raises as a DispatchFailure. Anything else would end
    the whole tick, and the next tick would meet the same message first."""
    try:
        return await call
    except DispatchFailure:
        raise
    except Exception as error:
        # The traceback helps a maintainer, but an adapter's error may name a secret address.
        log.error("the Teams adapter failed: %s", without_addresses(traceback.format_exc()))
        raise DispatchFailure(f"the Teams adapter failed ({type(error).__name__})") from None


def _asked_steps(request: ApprovalRequest, names: Mapping[UserId, str]) -> tuple[AskedStep, ...]:
    steps: list[AskedStep] = []
    for step in request.policy.steps:
        match step.eligible:
            case approvals.AnyApprover():
                who: list[str] = []
            case approvals.OneOf(users):
                who = sorted({names[u] for u in users})
        steps.append(AskedStep(step.label, tuple(who)))
    return tuple(steps)


def _notice_people(request: ApprovalRequest) -> set[UserId]:
    people = set(request.parties)
    for step in request.policy.steps:
        if isinstance(step.eligible, approvals.OneOf):
            people |= step.eligible.users
    return people


def wake_decision(request: ApprovalRequest, decisions: Iterable[Decision]) -> WakeDecision | None:
    """What the execution that waits for a request is told, read from the records alone. A
    request that is still open, or was cancelled, tells it nothing."""
    match approval_status(request, decisions):
        case Approved():
            return "yes"
        case Declined():
            return "no"
        case Closed(ended=Ended.EXPIRED):
            return "no_answer"
        case Open() | Invalid() | Closed():
            return None


def request_for(
    record: RunRecord,
    proposal: Proposal,
    now: datetime,
    time_zone: ZoneInfo,
    approvers: int = 1,
    binds: Digest | None = None,
) -> ApprovalRequest:
    """The request for a run's proposal. Everyone whose work the run is stays out of it, and it
    keeps the expiry it was made with (ADR 0024). `approvers` is the count of the Ask an Approver
    step that asks, from the deploy record: the request asks at least that many, one after the
    other, and at least as many as the run's own policy. `binds` is what an Approver's decision
    names in place of the proposal's digest, for a step that asks with nothing proposed."""
    return ApprovalRequest(
        id=ApprovalId(new_id("apr")),
        run_id=record.run_id,
        proposal_id=proposal.id,
        digest=binds or proposal.digest,
        policy=with_approvers(record.spec.approval_policy, approvers),
        parties=record.parties,
        expires_at=after_working_time(now, record.spec.expires_after, time_zone),
    )


async def enqueue_announcement(
    uow: UnitOfWork, store: Store, run_id: RunId, approval_id: ApprovalId
) -> None:
    """The Teams card that asks for a yes. The tick draws it when it sends it."""
    await store.enqueue(uow, run_id, ANNOUNCE, {"approval_id": approval_id}, uow.now)


ENDED_STEPS: Mapping[Ended, ApprovalStepStatus] = {
    Ended.EXPIRED: "expired",
    Ended.CANCELLED: "cancelled",
    Ended.CLOSED: "closed",
}
"""What a step nobody decided reads once its request ended."""


def _sent_to(
    request: ApprovalRequest,
    index: int,
    decided_before: Collection[UserId],
    approvers: Mapping[UserId, str],
) -> list[ApproverRef]:
    """Who may decide a step, by the rules approvals.decide applies: the Approvers the step
    allows, minus the run's parties and whoever decided an earlier step. By name, then by id."""
    match request.policy.steps[index].eligible:
        case approvals.AnyApprover():
            allowed = set(approvers)
        case approvals.OneOf(users):
            allowed = users & approvers.keys()
    may = allowed - request.parties - set(decided_before)
    return [
        ApproverRef(id=user, display=approvers[user])
        for user in sorted(may, key=lambda user: (approvers[user], user))
    ]


def _post_on_the_wire(post: Post | None) -> TeamsPost:
    match post:
        case Sent():
            return "sent"
        case NotSent(unconfirmed=unknown):
            return "unconfirmed" if unknown else "failed"
        case None:
            return "waiting"


def steps_view(
    request: ApprovalRequest, decisions: Iterable[Decision], post: Post | None = None
) -> list[ApprovalStepView]:
    by_step = {d.step_index: d for d in decisions if d.approval_id == request.id}
    views: list[ApprovalStepView] = []
    open_seen = False
    for index, step in enumerate(request.policy.steps):
        before = [d.by for i, d in by_step.items() if i < index]
        sent = post if isinstance(post, Sent) else None
        names = [] if sent is None else _sent_to(request, index, before, sent.approvers)
        sent_at = None if sent is None else sent.at
        how = _post_on_the_wire(post)
        decision = by_step.get(index)
        if decision is not None:
            status = "approved" if decision.verdict is Verdict.APPROVE else "declined"
            views.append(
                ApprovalStepView(
                    index=index,
                    label=step.label,
                    status=status,
                    decided_by=decision.by,
                    decided_at=decision.at,
                    reason=decision.reason,
                    post=how,
                    sent_to=names,
                    sent_at=sent_at,
                )
            )
            if status == "declined":
                open_seen = True
            continue
        status = "waiting" if open_seen else "open"
        if request.ended is not None:
            status = ENDED_STEPS[request.ended]
        open_seen = True
        views.append(
            ApprovalStepView(
                index=index,
                label=step.label,
                status=status,
                post=how,
                sent_to=names,
                sent_at=sent_at,
            )
        )
    return views


DENIED_ON_THE_WIRE: Mapping[DenyReason, DeniedReason] = {
    DenyReason.RUN_MISMATCH: "run_mismatch",
    DenyReason.NOT_APPROVED: "not_approved",
    DenyReason.INVALID_DECISIONS: "invalid_decisions",
    DenyReason.DIGEST_MISMATCH: "digest_mismatch",
    DenyReason.UNREGISTERED_ACTION: "unregistered_action",
    DenyReason.TARGET_CHANGED: "target_changed",
    DenyReason.EXPIRED: "expired",
    DenyReason.TEST_RUN: "test_run",
    DenyReason.NOT_DEPLOYED: "not_deployed",
    DenyReason.OVER_ITS_NUMBER: "not_approved",
    DenyReason.NOT_WHAT_WAS_COUNTED: "digest_mismatch",
}


def write_denied(reason: DeniedReason, detail: str) -> PendingEvent:
    return PendingEvent(
        SAFETY_CHECKER,
        "write_action_denied",
        f"The safety checker blocked a write action: {detail}.",
        WriteActionDeniedData(reason=reason, detail=detail),
    )


def _decided(request: ApprovalRequest, decision: Decision, by: Actor) -> PendingEvent:
    verdict: WireVerdict = "approve" if decision.verdict is Verdict.APPROVE else "decline"
    steps = request.policy.steps
    which = "the request" if len(steps) == 1 else f"step {decision.step_index + 1} of {len(steps)}"
    return PendingEvent(
        by,
        "approval_decided",
        f"{by.subject} {verdict}d {which} ({steps[decision.step_index].label}).",
        ApprovalDecidedData(
            approval_id=request.id,
            step=decision.step_index,
            verdict=verdict,
            by=decision.by,
            digest=decision.seen_digest,
        ),
    )


def _cant_tell_yet(check: RetryCheck | None) -> bool:
    """n8n hasn't ended the run yet, or can't be read just now, so nobody can say what ran or
    what helps."""
    if not isinstance(check, CannotRetry):
        return False
    return check.next == "wait" or check.why in (NOT_CHECKED, RETRY_UNREAD)


class ActiveModel(Protocol):
    async def access(self, uow: UnitOfWork) -> ModelAccess | None: ...


class RolesNow(Protocol):
    """The People list, read inside the deciding transaction (ADR 0029)."""

    async def roles_now(self, uow: UnitOfWork, person_id: UserId) -> frozenset[Role] | None: ...


async def approvers_among(
    people: RolesNow | None, uow: UnitOfWork, ids: Iterable[UserId]
) -> frozenset[UserId]:
    """Who of them is an Approver on the People list now. All of them with no People list."""
    if people is None:
        return frozenset(ids)
    return frozenset([p for p in ids if Role.APPROVER in (await people.roles_now(uow, p) or ())])


def _answered(run_id: RunId, task: asyncio.Future[RetryCheck]) -> RetryCheck:
    """A list's answer from one run's check. A check that broke fails only its own run, and its
    error is read here, so asyncio never reports it as never retrieved."""
    if not task.done() or task.cancelled():
        return NOT_CHECKED_IN_TIME
    if (error := task.exception()) is not None:
        log.warning("could not check whether run %s can be retried", run_id, exc_info=error)
        return CannotRetry(NOT_CHECKED)
    return task.result()


class Orchestrator:
    def __init__(
        self,
        db: Database,
        activity: ActivityLogPort,
        engine: WorkflowEngine,
        channel: ApprovalChannel,
        agents: AgentRuntime,
        gateway: WriteGateway,
        mint_callback: CallbackMinter,
        retry_policy: RetryPolicy = RETRY_POLICY,
        models: ActiveModel | None = None,
        people: RolesNow | None = None,
        *,
        public_base_url: str,
        time_zone: ZoneInfo = TEAM_TIME_ZONE,
        waker: Waker | None = None,
        wake_policy: WakePolicy = WAKE_POLICY,
        landing: WakeLanding | None = None,
        starts: RunStarts | None = None,
        stop_cards: StopCards | None = None,
    ) -> None:
        self._db = db
        self._stop_cards = stop_cards
        self._public_base_url = public_base_url.rstrip("/")
        self._time_zone = time_zone
        self._models = models
        self._people = people
        self._store = Store()
        self._reminders = Reminders(time_zone)
        self._watch = WatchStore()
        self._activity = activity
        self._engine = engine
        self._channel = channel
        self._agents = agents
        self._gateway = gateway
        self._mint_callback = mint_callback
        self._retry = retry_policy
        self._waker = waker
        self._wake_policy = wake_policy
        self._landing = landing
        self._starts = starts
        self._retries: RetryChecks | None = None
        self._live: RunStartChecks | None = None
        self._wake = asyncio.Event()
        self._aside: set[asyncio.Task[None]] = set()
        """The starts, stop cards and reminders being sent, each in a task of its own
        (`_send_aside`)."""

    def serve_retries(self, checks: RetryChecks) -> None:
        """The node calls' side, bound once both are built."""
        self._retries = checks

    def check_writes_with(self, live: RunStartChecks) -> None:
        """The live check an Approver's yes waits for (ADR 0067, section 6), bound once the
        deploy records are built."""
        self._live = live

    async def start_run(
        self, spec: RunSpec, principal: Principal, idempotency_key: str
    ) -> RunStarted:
        async with self._db.transaction("orchestration") as uow:
            run_id = RunId(new_id("run"))
            pending = Pending(run_id, 1, None, deadline(Pending, uow.now))
            record = RunRecord(
                run_id=run_id,
                spec=spec,
                started_by=principal.user_id,
                started_at=uow.now,
                updated_at=uow.now,
                version=1,
                state=pending,
                retried_by=(),
                carry_forward=None,
            )
            record, created = await self._store.insert_run(uow, record, idempotency_key)
            if not created:
                return RunStarted(record.run_id, False)
            by = person_actor(principal)
            if spec.n8n is None:
                await self._store.record_leg_attempt(uow, run_id, Leg.WORK, 1, None)
                await self._enqueue_leg(uow, record, Leg.WORK, uow.now)
                events = created_events(
                    spec.use_case_id,
                    spec.use_case_version,
                    spec.use_case_name,
                    by,
                    1,
                    spec.trigger,
                )
            else:
                kind: StartKind = "test" if spec.test or spec.stops_at_gate else "run_now"
                await self._enqueue_start(uow, run_id, kind, 1, uow.now)
                events = (
                    run_created(
                        spec.use_case_id,
                        spec.use_case_version,
                        spec.use_case_name,
                        by,
                        spec.trigger,
                    ),
                )
            await self._activity.append(uow, run_id, events)
        self.nudge()
        return RunStarted(run_id, True)

    async def on_step(self, run_id: RunId, step: StepName, execution: N8nExecutionId) -> StepReply:
        match step:
            case StepName.RUN_AGENTS:
                return await self._run_agents(run_id, execution)
            case StepName.ASK_APPROVAL:
                return await self._ask_approval(run_id, execution)
            case StepName.WRITE_ACTION:
                return await self._write_action(run_id, execution)

    async def _admit(
        self, uow: UnitOfWork, run_id: RunId, step: StepName, execution: N8nExecutionId
    ) -> RunRecord | StepReply:
        record = await self._store.load_run(uow, run_id, lock=True)
        if record is None:
            return StepReply(False, "refused", f"Unknown run {run_id}")
        match referee(record.state, step, execution):
            case Begin():
                return record
            case Replay(proceed):
                return StepReply(proceed, "replayed", f"{step.value} was already answered")
            case Supersede(holder):
                return StepReply(False, "superseded", f"Execution {holder} holds this leg")
            case Refuse(fails_run):
                return await self._refuse(uow, record, step, execution, fails_run)

    async def _refuse(
        self,
        uow: UnitOfWork,
        record: RunRecord,
        step: StepName,
        execution: N8nExecutionId,
        fails_run: bool,
    ) -> StepReply:
        detail = f"{step.value} is not allowed while the run is {state_name(record.state)}"
        events: list[PendingEvent] = []
        if step is StepName.WRITE_ACTION:
            events.append(write_denied("out_of_order", detail))
        events.append(step_finished(step, execution, 1, "refused", detail))
        if fails_run:
            # The referee refuses only before the work is approved, so nothing can be written yet.
            active = _active(record.state)
            failure = Failure(
                FailureReason.OUT_OF_ORDER_STEP,
                f"The workflow called {step.value} out of order. Reload it from git, then start "
                "a new run",
                retryable=False,
            )
            moved = fail(active, failure).preceded_by(*events)
            await self._commit(uow, record, moved)
            await self._store.cancel_outbox(uow, record.run_id)
        else:
            await self._activity.append(uow, record.run_id, events)
        return StepReply(False, "refused", detail)

    async def _run_agents(self, run_id: RunId, execution: N8nExecutionId) -> StepReply:
        async with self._db.transaction("orchestration") as uow:
            admitted = await self._admit(uow, run_id, StepName.RUN_AGENTS, execution)
            if isinstance(admitted, StepReply):
                return admitted
            record = admitted
            match record.state:
                case Pending() as pending:
                    moved = pending.begin_work(execution, uow.now)
                    await self._store.record_leg_attempt(
                        uow, run_id, Leg.WORK, pending.attempt, execution
                    )
                case Working() as working:
                    moved = working.retry_step()
                case _:
                    raise AssertionError("the referee admits run_agents only in Pending or Working")
            record = await self._commit(uow, record, moved)
            model = await self._models.access(uow) if self._models is not None else None
            last_start = await self._store.last_finished_start(uow, record.spec.use_case_id, run_id)
        working = moved.state
        # The last run's own day in the team's zone, so it is the day the run list shows. It
        # starts at or before the run did, so created_since on it leaves no gap.
        last_run_on = None if last_start is None else last_start.astimezone(self._time_zone).date()
        request = self._task_request(record, working, model, last_run_on)
        reply = await self._agents.run_task(request)

        async with self._db.transaction("orchestration") as uow:
            current = await self._store.load_run(uow, run_id, lock=True)
            if (
                current is None
                or current.version != record.version
                or not isinstance(current.state, Working)
            ):
                return StepReply(False, "superseded", "The run moved on while the agents ran")
            working = current.state
            match reply:
                case AgentUnavailable(detail):
                    raise RetryLater(detail)
                case AgentRejected(detail):
                    moved2 = working.fail(
                        Failure(FailureReason.AGENT_ERROR, detail, retryable=False)
                    ).preceded_by(self._finished(working, "failed", detail))
                    await self._commit(uow, current, moved2)
                    await self._store.cancel_outbox(uow, run_id)
                    return StepReply(False, "failed", detail)
                case TaskFailed(error=error, events=events, findings=findings):
                    await self._activity.ingest_agent_events(uow, run_id, working.task_id, events)
                    task = current.spec.task
                    unread = (
                        all_could_not_read(task, error, findings)
                        if isinstance(task, WatchlistTask)
                        else None
                    )
                    if unread is not None:
                        await self._watch.record_review(uow, current, unread, None)
                    detail = f"{error.type}: {error.message}"
                    moved2 = working.fail(
                        Failure(FailureReason.AGENT_ERROR, detail, retryable=error.retryable)
                    ).preceded_by(self._finished(working, "failed", detail))
                    await self._commit(uow, current, moved2)
                    await self._store.cancel_outbox(uow, run_id)
                    return StepReply(False, "failed", detail)
                case TaskFinished(output=output, events=events):
                    await self._activity.ingest_agent_events(uow, run_id, working.task_id, events)
                    return await self._finish_work(uow, current, working, output.summary, output)

    def _finished(self, working: Working, outcome: StepOutcome, detail: str) -> PendingEvent:
        return step_finished(
            StepName.RUN_AGENTS, working.execution, working.try_number, outcome, detail
        )

    async def _finish_work(
        self,
        uow: UnitOfWork,
        record: RunRecord,
        working: Working,
        summary: str,
        output: TaskOutput,
    ) -> StepReply:
        reviewed: Reviewed | None = None
        unread: tuple[str, ...] = ()
        task = record.spec.task
        if isinstance(task, CardsTask):
            match review_cards(task, output.proposed):
                case Unusable(detail):
                    return await self._fail_work(
                        uow, record, working, FailureReason.AGENT_ERROR, detail
                    )
                case ReviewedCards() as checked:
                    bound = bind_cards(task, checked)
        else:
            match review(task, output.findings, output.proposed):
                case Unusable(detail):
                    return await self._fail_work(
                        uow, record, working, FailureReason.AGENT_ERROR, detail
                    )
                case Reviewed() as reviewed:
                    unread = unread_of(task, reviewed)
            intents = [ProposedIntent(p.kind, dict(p.fields), p.reason) for p in output.proposed]
            bound = bind(intents, record.spec.bindings)
        proposal: Proposal | None = None
        match bound:
            case UnboundIntent(kinds):
                detail = f"No connector is bound for {', '.join(kinds)}"
                return await self._fail_work(
                    uow, record, working, FailureReason.UNBOUND_INTENT, detail
                )
            case ():
                moved = working.finish_with_nothing_to_write(summary)
                reply = StepReply(False, "nothing_to_write", summary)
            case actions:
                actions = at_sites(actions, self._gateway.sites)
                proposal = Proposal(
                    ProposalId(new_id("prp")), record.run_id, actions, digest(actions)
                )
                await self._store.insert_proposal(uow, proposal)
                lines = tuple(describe(action) for action in actions)
                moved = working.propose(
                    proposal.id, proposal.digest, lines, PLANNER, summary, uow.now, unread
                )
                reply = StepReply(True, "proposed", summary)
        if reviewed is not None:
            await self._watch.record_review(uow, record, reviewed, proposal)
        await self._commit(uow, record, moved)
        return reply

    async def _fail_work(
        self,
        uow: UnitOfWork,
        record: RunRecord,
        working: Working,
        reason: FailureReason,
        detail: str,
    ) -> StepReply:
        moved = working.fail(Failure(reason, detail, retryable=False)).preceded_by(
            self._finished(working, "failed", detail)
        )
        await self._commit(uow, record, moved)
        await self._store.cancel_outbox(uow, record.run_id)
        return StepReply(False, "failed", detail)

    def _task_request(
        self,
        record: RunRecord,
        working: Working,
        model: ModelAccess | None,
        last_run_on: date | None,
    ) -> TaskRequest:
        url, token = self._mint_callback(
            record.run_id, working.task_id, working.callback_expires_at
        )
        spec = record.spec
        inputs: WatchlistInputs | CardsInputs
        match spec.task:
            case WatchlistTask() as task:
                inputs = watchlist_inputs(task)
            case CardsTask(agents):
                inputs = CardsInputs(
                    agents=[CardToRun(card=a.card, values=dict(a.values)) for a in agents]
                )
        return TaskRequest(
            task_id=working.task_id,
            run_id=record.run_id,
            instruction=spec.instruction,
            inputs=inputs,
            carry_forward=CarryForward(last_run_on=last_run_on),
            time_zone=self._time_zone.key,
            callback=Callback(url=url, token=token),
            model=model,
        )

    async def _ask_approval(self, run_id: RunId, execution: N8nExecutionId) -> StepReply:
        async with self._db.transaction("orchestration") as uow:
            admitted = await self._admit(uow, run_id, StepName.ASK_APPROVAL, execution)
            if isinstance(admitted, StepReply):
                return admitted
            record = admitted
            assert isinstance(record.state, Proposed)
            proposed = record.state
            if record.spec.stops_at_gate:
                await self._commit(uow, record, proposed.stop_for_test())
                return StepReply(False, "test_passed", TEST_PASSED)
            proposal = await self._store.load_proposal(uow, proposed.proposal_id)
            assert proposal is not None
            request = request_for(record, proposal, uow.now, self._time_zone)
            await self._store.insert_approval(uow, request)
            link = approval_link(request.id)
            moved = proposed.open_approval(request.id, steps_view(request, ()), link)
            record = await self._commit(uow, record, moved)
            await enqueue_announcement(uow, self._store, run_id, request.id)
        self.nudge()
        return StepReply(False, "approval_opened", f"Approval {request.id} opened")

    async def _write_action(self, run_id: RunId, execution: N8nExecutionId) -> StepReply:
        async with self._db.transaction("orchestration") as uow:
            admitted = await self._admit(uow, run_id, StepName.WRITE_ACTION, execution)
            if isinstance(admitted, StepReply):
                return admitted
            record = admitted
            assert isinstance(record.state, Acting)
            moved = record.state.begin_write(execution)
            acting = moved.state
            await self._store.record_leg_attempt(uow, run_id, Leg.ACT, acting.attempt, execution)
            record = await self._commit(uow, record, moved)
            proposal = await self._store.load_proposal(uow, acting.proposal_id)
            assert isinstance(acting.proof, ByApproval), (
                "the shared run workflow writes only with an approval"
            )
            request = await self._store.load_approval(uow, acting.proof.approval_id)
            assert proposal is not None and request is not None
            decisions = await self._store.load_decisions(uow, request.id)
            verdict = check(
                acting,
                WritingRun(record.spec.use_case_id, record.spec.stops_at_gate, OnTheSharedEngine()),
                proposal,
                OnRequest(request, tuple(decisions)),
                self._gateway.registry,
                self._gateway.sites,
            )
            match verdict:
                case Deny(reason):
                    detail = f"the safety checker denied the write: {reason.value}"
                    why = JIRA_SITE_CHANGED if reason is DenyReason.TARGET_CHANGED else detail
                    moved2 = acting.fail(
                        Failure(FailureReason.SAFETY_DENIED, why, retryable=False)
                    ).preceded_by(
                        write_denied(DENIED_ON_THE_WIRE[reason], detail),
                        step_finished(StepName.WRITE_ACTION, execution, 1, "refused", detail),
                    )
                    await self._commit(uow, record, moved2)
                    await self._store.cancel_outbox(uow, run_id)
                    return StepReply(False, "refused", detail)
                case AuthorizedWrite() as authorized:
                    pass
        carried = await self._gateway.execute(authorized)
        if carried.failure is not None:
            async with self._db.transaction("orchestration") as uow:
                current = await self._store.load_run(uow, run_id, lock=True)
                if current is None or current.version != record.version:
                    return StepReply(False, "superseded", "The run moved on during the write")
                detail = carried.failure.message
                moved2 = acting.fail(carried.failure).preceded_by(
                    step_finished(StepName.WRITE_ACTION, execution, 1, "failed", detail)
                )
                await self._commit(uow, current, moved2)
                await self._store.cancel_outbox(uow, run_id)
            return StepReply(False, "failed", detail)

        written = carried.written
        async with self._db.transaction("orchestration") as uow:
            current = await self._store.load_run(uow, run_id, lock=True)
            if current is None or current.version != record.version:
                return StepReply(False, "superseded", "The run moved on during the write")
            detail = "Created " + ", ".join(w.external_reference for w in written)
            moved3 = acting.succeed(execution, written, detail)
            await self._commit(uow, current, moved3)
        return StepReply(True, "written", detail)

    async def get_approval(
        self, approval_id: ApprovalId, principal: Principal
    ) -> ApprovalDetail | None:
        async with self._db.transaction("orchestration") as uow:
            on_record = await self._asked_on_record(uow, approval_id)
            if on_record is None:
                return None
            asked = await load_questions_for(uow, [approval_id])
            post = await self._posts(uow, [approval_id])
        request, proposal, record = on_record.request, on_record.proposal, on_record.record
        decisions, sites = on_record.decisions, self._gateway.sites
        return ApprovalDetail(
            request,
            proposal,
            decisions,
            approvals.why_not(request, decisions, principal),
            record,
            on_record.found,
            unread_in(record.state),
            tuple(site_name(action, sites) for action in proposal.actions),
            asked.get(approval_id, ()),
            requester_of(record.spec, record.started_by),
            post.get(approval_id),
            on_record.asked,
            self._card(on_record),
        )

    async def _asked_on_record(
        self, uow: UnitOfWork, approval_id: ApprovalId
    ) -> AskedOnRecord | None:
        request = await self._store.load_approval(uow, approval_id)
        if request is None:
            return None
        proposal = await self._store.load_proposal(uow, request.proposal_id)
        record = await self._store.load_run(uow, request.run_id)
        assert proposal is not None and record is not None
        decisions = await self._store.load_decisions(uow, approval_id)
        asked = await self._store.load_asked(uow, approval_id)
        people = {
            *_notice_people(request),
            record.started_by,
            record.spec.owner,
            *(d.by for d in decisions),
        }
        names = await self._store.names(uow, people)
        approvers = await approvers_among(self._people, uow, request.parties)
        return AskedOnRecord(request, proposal, record, decisions, asked, names, approvers)

    def _card(self, on_record: AskedOnRecord, kept: bool = False) -> DecisionCard:
        request, record, names = on_record.request, on_record.record, on_record.names
        scheduled = record.spec.trigger == "schedule"
        return run_card(
            RunAsked(
                name=record.spec.use_case_name,
                whose=names[record.spec.owner],
                started_by=None if scheduled else names[record.started_by],
                started_at=record.started_at,
                parties=tuple(sorted({names[p] for p in on_record.approvers})),
                changes=tuple(
                    describe_at(a, self._gateway.sites).line for a in on_record.proposal.actions
                ),
                asked=on_record.asked,
                not_checked=unread_in(record.state),
                found=on_record.found,
                steps=_asked_steps(request, names),
                answers=tuple(
                    GateAnswer(names[d.by], d.verdict is Verdict.APPROVE, d.at, d.reason)
                    for d in on_record.decisions
                ),
                expires_at=request.expires_at,
                status=approval_status(request, on_record.decisions),
                run=record.state,
                zone=self._time_zone,
                kept=kept,
            )
        )

    async def decide(
        self,
        approval_id: ApprovalId,
        principal: Principal,
        step_index: int,
        verdict: Verdict,
        seen_digest: Digest,
        decline_reason: str | None = None,
        answered_in: AnsweredIn = "app",
    ) -> DecisionResult:
        """The gate's rules decide alone. A reason only rides along on a decline it recorded.

        A yes the rules would take on a run waiting at Ask an Approver first waits for the live
        check of the deploy record the run runs under (ADR 0067, section 6). The check is asked
        between two transactions, with no connection, transaction or lock held, and the yes is
        judged again under the run's lock once it passes. Unless it passes, no decision is taken,
        nothing wakes and the request stays open. A no is never checked."""
        checked: str | None = None
        # At most two goes and one check: the record a waiting run runs under never changes, so
        # a second go that wants another check found a record it can't trust, and refuses.
        for _ in range(2):
            async with self._db.transaction("orchestration") as uow:
                result = await self._decide(
                    uow,
                    approval_id,
                    principal,
                    step_index,
                    verdict,
                    seen_digest,
                    decline_reason,
                    answered_in,
                    checked,
                )
            if not isinstance(result, _CheckTheYes):
                if isinstance(result, Decided) and not result.repeated:
                    self.nudge()
                return result
            if checked is not None:
                break
            refused = await self._check_the_yes(approval_id, result.record)
            if refused is not None:
                return refused
            checked = result.record
        log.warning("approval %s: its run's record changed while the live check ran", approval_id)
        return LiveCheckRefused(live_check_words.YES_CHECK_FAILED)

    async def _decide(
        self,
        uow: UnitOfWork,
        approval_id: ApprovalId,
        principal: Principal,
        step_index: int,
        verdict: Verdict,
        seen_digest: Digest,
        decline_reason: str | None,
        answered_in: AnsweredIn,
        checked: str | None,
    ) -> DecisionResult | _CheckTheYes:
        """One go at the decision, in one transaction with the run locked. `checked` is the
        record whose live check passed for this press, if one did."""
        request = await self._store.load_approval(uow, approval_id)
        if request is None:
            return NotFound()
        record = await self._store.load_run(uow, request.run_id, lock=True)
        assert record is not None
        # Read again under the run's lock, which the tick takes to end a request unanswered.
        request = await self._store.load_approval(uow, approval_id)
        assert request is not None
        decisions = await self._store.load_decisions(uow, approval_id)
        if self._people is not None:
            roles = await self._people.roles_now(uow, principal.user_id)
            principal = replace(principal, roles=roles or frozenset())
        outcome = approvals.decide(
            request, decisions, principal, step_index, verdict, seen_digest, uow.now
        )
        if isinstance(outcome, Refused):
            return DecisionRefused(outcome.reason)
        if isinstance(outcome, AlreadyRecorded):
            return Decided(approval_status(request, decisions), outcome.decision, True)
        decision = replace(outcome.decision, answered_in=answered_in)
        # Only the request the run waits on can move it. A decision on any other request of the
        # run is recorded on that request alone, so a page showing one request never carries on
        # another (Planner plan, step 1).
        waits_on_it = (
            isinstance(record.state, AwaitingApproval) and record.state.approval_id == request.id
        )
        if verdict is Verdict.APPROVE and waits_on_it:
            unchecked = await self._yes_to_check(uow, record, request.id, checked)
            if unchecked is not None:
                return unchecked
        if decline_reason is not None and verdict is Verdict.DECLINE:
            decision = replace(decision, reason=decline_reason)
        try:
            await self._store.insert_decision(uow, decision)
        except DecisionConflict:
            return DecisionRace()
        all_decisions = (*decisions, decision)
        status = approval_status(request, all_decisions)
        decider = person_actor(principal)
        decided = _decided(request, decision, decider)
        if not waits_on_it or not isinstance(record.state, AwaitingApproval):
            await self._activity.append(uow, record.run_id, [decided])
            return Decided(status, decision, False)
        if isinstance(status, Approved | Declined):
            await self._show_outcome(uow, record.run_id, request.id)
        held = await self._store.held_wait(uow, request.id)
        wake = wake_decision(request, all_decisions)
        if held is not None and wake is not None:
            await self._enqueue_wake(uow, record.run_id, request.id, wake)
        match status:
            case Approved() if held is not None:
                # n8n holds the wait, so the run acts only once n8n takes the yes.
                await self._activity.append(uow, record.run_id, [decided])
            case Approved():
                moved = record.state.approve(uow.now).preceded_by(decided)
                record = await self._commit(uow, record, moved)
                await self._store.record_leg_attempt(uow, record.run_id, Leg.ACT, 1, None)
                await self._enqueue_leg(uow, record, Leg.ACT, uow.now)
            case Declined(by, step):
                moved_r = record.state.reject(by, decider.subject, step, decision.reason)
                await self._commit(uow, record, moved_r.preceded_by(decided))
            case Open() | Invalid() | Closed():
                await self._activity.append(uow, record.run_id, [decided])
        return Decided(status, decision, False)

    async def _yes_to_check(
        self, uow: UnitOfWork, record: RunRecord, approval_id: ApprovalId, checked: str | None
    ) -> _CheckTheYes | None:
        """What the live check must still see before this yes is taken, or None once it has seen
        it. A run of the old engine has no deploy record, so nothing asks it, as at a run's
        start. A run n8n carries whose wait names no record can't be checked, so its yes is
        refused, never taken unchecked."""
        if self._live is None:
            return None
        under = await self._store.held_under(uow, approval_id)
        if under is None:
            return None if record.spec.n8n is None else _CheckTheYes(None)
        if under.record is None or under.record != checked:
            return _CheckTheYes(under.record)
        return None

    async def _check_the_yes(
        self, approval_id: ApprovalId, record: str | None
    ) -> LiveCheckRefused | None:
        """The live check of the waiting run's record, asked afresh with no connection held. None
        when every line fits or says Not checked. A record that can't be found, a check that
        breaks or runs out of time, and every other result refuse the yes."""
        if record is None or self._live is None:
            log.warning("approval %s: no deploy record to check the approval against", approval_id)
            return LiveCheckRefused(live_check_words.YES_CHECK_FAILED)
        try:
            checked = await self._live.check(record, fresh=True)
        except Exception as error:
            log.warning(
                "approval %s: the live check broke: %s",
                approval_id,
                type(error).__name__,
            )
            return LiveCheckRefused(live_check_words.YES_CHECK_FAILED)
        stop = checked.stop
        if stop is None:
            return None
        return LiveCheckRefused(
            live_check_words.yes_not_taken(stop.result, stop.words, stop.system)
        )

    async def ask(
        self, approval_id: ApprovalId, principal: Principal, text: str, idempotency_key: str
    ) -> AskResult:
        """Only someone the gate would let decide the open step may ask. The question goes on the
        request and nothing else: the run, the approval and its decisions stay as they were."""
        async with self._db.transaction("orchestration") as uow:
            request = await self._store.load_approval(uow, approval_id)
            if request is None:
                return NotFound()
            await self._store.load_run(uow, request.run_id, lock=True)
            kept = await asked_with(uow, approval_id, principal.user_id, idempotency_key)
            # A replay hands back what this person already asked and writes nothing, so it needs
            # no fresh check, even after the request is decided or their role is taken away.
            if kept is not None:
                return QuestionAsked(kept, True) if kept.text == text else KeyAskedAnother()
            if self._people is not None:
                roles = await self._people.roles_now(uow, principal.user_id)
                principal = replace(principal, roles=roles or frozenset())
            decisions = await self._store.load_decisions(uow, approval_id)
            reason = approvals.why_not(request, decisions, principal)
            if reason is not None:
                return QuestionRefused(reason)
            question = await insert_question(
                uow, approval_id, principal.user_id, text, idempotency_key
            )
        return QuestionAsked(question, repeated=False)

    async def answer(
        self, approval_id: ApprovalId, question_id: QuestionId, principal: Principal, text: str
    ) -> AnswerResult:
        """Only the requester answers, once, while the request waits. The answer is kept on the
        question and nothing else changes. The run's lock keeps it from landing after a
        decision."""
        async with self._db.transaction("orchestration") as uow:
            request = await self._store.load_approval(uow, approval_id)
            if request is None:
                return NotFound()
            record = await self._store.load_run(uow, request.run_id, lock=True)
            assert record is not None
            question = await load_question(uow, approval_id, question_id)
            if question is None:
                return NotFound()
            if repeats(question, principal.user_id, text):
                return QuestionAnswered(question, repeated=True)
            decisions = await self._store.load_decisions(uow, approval_id)
            refusal = answer_refusal(
                question,
                requester_of(record.spec, record.started_by),
                approval_status(request, decisions),
                principal.user_id,
            )
            if refusal is not None:
                return AnswerRefused(refusal)
            answered = await save_answer(uow, question, Answer(text, principal.user_id, uow.now))
        if answered is None:
            return AnswerRefused(AnswerRefusal.ANSWERED)
        return QuestionAnswered(answered, repeated=False)

    async def retry(self, run_id: RunId, principal: Principal) -> RetryResult:
        """The press acts on the one check every read says (`check_retry`). A run of its own n8n
        workflow is never Failed.retry(): it starts again with a new start, or n8n's own retry of
        its newest execution picks up at the block that stopped (2.3.10) and the retry execution
        joins the run on its first call. A second press while a retry of the same execution is on
        its way, or was taken by n8n and has not called yet, asks n8n nothing, so the run never
        carries two retries."""
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, run_id, lock=True)
            if record is None:
                return NotFound()
            state = record.state
            if not isinstance(state, Failed):
                return NotRetryable(f"The run is {state_name(state)}, not failed")
            resumes: Literal["pending", "acting"] = (
                "acting" if isinstance(state.resume, ResumeAct) else "pending"
            )
            target = record.spec.n8n
            executions = () if target is None else await self._executions(uow, run_id)
            execution = executions[-1] if executions else None
            since = uow.now - RETRY_PATIENCE
            if (
                state.failure.retryable
                and execution is not None
                and await self._store.retry_asked(uow, run_id, execution, since)
            ):
                return Retried(resumes)
            by = person_actor(principal)
            at = uow.now + self._retry.operator_retry_delay
            match await self._check(record, state, executions):
                case CannotRetry(why=why):
                    return NotRetryable(why)
                case CanRetry() if target is None:
                    moved = state.retry(by, uow.now)
                    record = await self._commit(uow, record, moved, retried_by=principal.user_id)
                    leg = Leg.ACT if isinstance(moved.state, Acting) else Leg.WORK
                    attempt = moved.state.attempt
                    await self._store.record_leg_attempt(uow, run_id, leg, attempt, None)
                    await self._enqueue_leg(uow, record, leg, at)
                case CanRetry(starts_again=True):
                    started = state.start_again(by, uow.now)
                    assert started is not None
                    await self._commit(uow, record, started, retried_by=principal.user_id)
                    test = record.spec.test or record.spec.stops_at_gate
                    kind: StartKind = "test" if test else "retry"
                    await self._enqueue_start(uow, run_id, kind, started.state.attempt, at)
                case CanRetry():
                    assert target is not None and execution is not None
                    await self._store.save_run(uow, record, state, retried_by=principal.user_id)
                    await self._activity.append(uow, run_id, [state.retry_in_n8n(by)])
                    payload = {"execution_id": execution, "workflow_id": target.workflow_id}
                    await self._store.enqueue(uow, run_id, RETRY, payload, at)
        self.nudge()
        return Retried(resumes)

    async def check_jira(self, run_id: RunId) -> str | None | NotFound:
        """Read the stopped action from the run. Release the transaction before calling Jira."""
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, run_id)
            if record is None:
                return NotFound()
            state = record.state
            if (
                not isinstance(state, Failed)
                or state.failure.reason != FailureReason.WRITE_UNCONFIRMED
                or state.failure.unconfirmed_index is None
                or not isinstance(state.resume, ResumeAct)
            ):
                raise WriteRefused("This run has no unconfirmed Jira action to check.")
            proposal = await self._store.load_proposal(uow, state.resume.proposal_id)
            if proposal is None or proposal.run_id != run_id:
                raise WriteRefused("The original proposal is unavailable.")
        return await self._gateway.check_jira(
            record.spec.use_case_id, proposal, state.failure.unconfirmed_index
        )

    async def check_retry(self, run_id: RunId) -> RetryCheck | None:
        """The one answer to whether a stopped run can be retried now, which the press acts on and
        every read that offers Retry says. None for a run that hasn't stopped."""
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, run_id)
            if record is None or not isinstance(record.state, Failed):
                return None
            executions = await self._executions(uow, run_id)
        return await self._check(record, record.state, executions)

    async def _executions(self, uow: UnitOfWork, run_id: RunId) -> tuple[N8nExecutionId, ...]:
        return (await self._store.executions_of(uow, [run_id])).get(run_id, ())

    async def _check(
        self, record: RunRecord, state: Failed, executions: Sequence[N8nExecutionId]
    ) -> RetryCheck:
        """The one answer to whether the run can be retried now. The test run of a version
        beside the one in use never is: its next step is a sandbox copy. Nor is a test run of a
        draft in n8n, its deploy's or an Operator's: its version counts only for the run its
        record binds, which ended, so its next step is a new test run, Do a test run again (ADR
        0061, amended 6 Dec 2026), unless a block in it must change first. What ran before it
        stopped is still said, as the stop's own check finds it."""
        check = await self._stop_check(record, state, executions)
        if (later := await self._finished_after(record)) is not None:
            at = moment(later, self._time_zone)
            why = f"A later run, started {at}, finished, so this one isn’t retried."
            return CannotRetry(why, "none", check.ran)
        if record.spec.beside:
            return CannotRetry(TRIED_NOT_LIVE, "change", check.ran)
        draft = record.spec.n8n is not None and record.spec.stops_at_gate
        if draft and not (isinstance(check, CannotRetry) and check.next == "change"):
            return CannotRetry(DRAFT_TEST_NEW, "test_again", check.ran)
        return check

    async def _finished_after(self, record: RunRecord) -> datetime | None:
        """When a later run of the same workflow that finished started. None for a test run, whose
        next step is its own."""
        if record.spec.test or record.spec.stops_at_gate or record.spec.beside:
            return None
        async with self._db.transaction("orchestration") as uow:
            return await self._store.finished_after(uow, record.spec.use_case_id, record.run_id)

    async def _stop_check(
        self, record: RunRecord, state: Failed, executions: Sequence[N8nExecutionId]
    ) -> RetryCheck:
        """Every check a retry would meet, made before it is pressed: the stop's own kind, the
        checks the run's first call makes, where n8n can carry it on from, and for a run that
        starts again from its trigger, the start's own check, such as a test run's draft. A test
        run only ever starts again from its first step: n8n's own retry isn't a run by hand, so n8n
        may run a block that has pinned output for real (DG-PIN). `executions`: the run's,
        oldest first, whose newest a retry picks up."""
        if not state.failure.retryable:
            stopped = failed_data(state.stage, state.failure, state.resume)
            why = cannot_retry(state.stage, state.failure, state.resume)
            return CannotRetry(why, next_step(stopped))
        starts_again = not isinstance(state.resume, ResumeAct)
        target = record.spec.n8n
        if target is None:
            return CanRetry(starts_again, at_our_write=not starts_again)
        if self._retries is None:
            return CannotRetry(NOT_CHECKED)
        test = record.spec.test or record.spec.stops_at_gate
        execution = executions[-1] if executions else None
        found = await self._retries.retry_from(
            target.workflow_id, execution, test, starts_again, executions[:-1]
        )
        match unless_uncounted(state, found):
            case CannotRetry() as refused:
                return refused
            case FromTheTrigger(changed=changed, again=again) if starts_again:
                kind: StartKind = "test" if test else "retry"
                start = None if self._starts is None else await self._starts.refusal(target, kind)
                return CanRetry(True, changed, again) if start is None else start.retry
            case FromTheStop() | FromTheTrigger() if test:
                return CannotRetry(TEST_STARTS_AGAIN, "test_again")
            case FromTheStop() | FromTheTrigger() if execution is None:
                return CannotRetry(NO_EXECUTION)
            case FromTheStop(changed=changed, at_our_write=at_our_write, earlier=earlier):
                return CanRetry(False, changed, at_our_write=at_our_write, earlier=earlier)
            case FromTheTrigger(changed=changed, earlier=earlier) as carried:
                return CanRetry(False, changed, carried.runs_again_in_n8n(), earlier=earlier)

    async def get_run(self, run_id: RunId) -> RunDetail | None:
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, run_id)
            if record is None:
                return None
            detail = await self._detail(uow, record)
        (checked,) = await self._checked([detail], in_full=True)
        return checked

    async def list_runs(
        self,
        *,
        use_case_id: UseCaseId | None = None,
        states: Collection[RunStateName] = (),
        limit: int | None = None,
        before: tuple[datetime, str] | None = None,
    ) -> list[RunDetail]:
        async with self._db.transaction("orchestration") as uow:
            records = await self._store.list_runs(
                uow, use_case_id=use_case_id, states=states, limit=limit, before=before
            )
            details = await self._details(uow, records)
        return await self._checked(details)

    async def use_cases_of(self, run_ids: Collection[RunId]) -> dict[RunId, UseCaseId]:
        """Whose run each id is. An id that is no run of ours is left out."""
        async with self._db.transaction("orchestration") as uow:
            return await self._store.use_cases_of(uow, run_ids)

    async def newest_runs(
        self, use_case_ids: Sequence[UseCaseId], viewer: Principal | None = None
    ) -> dict[UseCaseId, RunGist]:
        """The newest run of each named workflow, with only those runs read in full."""
        if not use_case_ids:
            return {}
        async with self._db.transaction("orchestration") as uow:
            records = await self._store.newest_runs(uow, use_case_ids)
            details = await self._details(uow, records)
        return {d.record.spec.use_case_id: gist_of(d, viewer) for d in await self._checked(details)}

    async def scheduled_starts(
        self, use_case_ids: Sequence[UseCaseId], since: datetime
    ) -> dict[UseCaseId, list[datetime]]:
        """When each run a schedule started of these workflows began, since `since`, oldest
        first."""
        if not use_case_ids:
            return {}
        async with self._db.transaction("orchestration") as uow:
            return await self._store.scheduled_starts(uow, use_case_ids, since)

    async def decisions_of(
        self, viewer: Principal, verdict: Verdict | None, limit: int
    ) -> PastDecisions:
        """The viewer's own decisions, newest first, each with the run it decided as it stands
        now, so a line can say what the decision led to."""
        async with self._db.transaction("orchestration") as uow:
            page = await self._store.decided_by(uow, viewer.user_id, verdict, limit)
            records = await self._store.load_runs(uow, {run_id for run_id, _ in page.decided})
            read = await self._details(uow, records)
        details = {d.record.run_id: d for d in await self._checked(read)}
        return PastDecisions(
            tuple(
                PastDecision(decision, details[run_id], gist_of(details[run_id], viewer))
                for run_id, decision in page.decided
            ),
            page.total,
        )

    async def needing_you(
        self, viewer: Principal, off: Collection[UseCaseId]
    ) -> dict[UseCaseId, NeedsYouReason]:
        return workflows_needing_you(without_stops_of(await self.runs_for(viewer), off))

    async def runs_for(self, viewer: Principal) -> PersonRuns:
        async with self._db.transaction("orchestration") as uow:
            details = await self._details(uow, await self._store.open_runs(uow, viewer.user_id))
            waiting = [
                d.approval.id
                for d in details
                if d.approval is not None and isinstance(d.record.state, AwaitingApproval)
            ]
            asked = await load_questions_for(uow, waiting)
        return runs_of(await self._checked(details), viewer, asked)

    async def _checked(
        self, details: Sequence[RunDetail], in_full: bool = False
    ) -> list[RunDetail]:
        """Each stopped run with the check the press would make now. Read after the run's own
        transaction, so n8n is never asked while one is open. The runs are checked together, a
        few at a time, and a list waits for them only `list_check_wait`: a run whose check
        doesn't answer by then offers no Retry there, nor does one whose check broke. `in_full`
        waits for every check, as the run's own page does."""
        stopped = [
            (d.record, d.record.state) for d in details if isinstance(d.record.state, Failed)
        ]
        if not stopped:
            return list(details)
        async with self._db.transaction("orchestration") as uow:
            executions = await self._store.executions_of(
                uow, [r.run_id for r, _ in stopped if r.spec.n8n is not None]
            )
        at_once = asyncio.Semaphore(CHECKS_AT_ONCE)

        async def check(record: RunRecord, state: Failed) -> RetryCheck:
            async with at_once:
                return await self._check(record, state, executions.get(record.run_id, ()))

        asked = {r.run_id: asyncio.ensure_future(check(r, state)) for r, state in stopped}
        wait = None if in_full else self._retry.list_check_wait.total_seconds()
        try:
            await asyncio.wait(asked.values(), timeout=wait)
        finally:
            for task in asked.values():
                task.cancel()
            checks = {run_id: _answered(run_id, task) for run_id, task in asked.items()}
        return [replace(d, retry=checks.get(d.record.run_id)) for d in details]

    async def _detail(self, uow: UnitOfWork, record: RunRecord) -> RunDetail:
        (detail,) = await self._details(uow, [record])
        return detail

    async def _details(self, uow: UnitOfWork, records: Sequence[RunRecord]) -> list[RunDetail]:
        """One query per table, however many runs, so the run list stays cheap as history grows."""
        links = [_links(record.state) for record in records]
        proposal_ids = [pid for pid, _ in links if pid is not None]
        approval_ids = [aid for _, aid in links if aid is not None]
        last_seqs = await self._activity.last_seqs(uow, [record.run_id for record in records])
        proposals = await self._store.load_proposals(uow, proposal_ids)
        approvals = await self._store.load_approvals(uow, approval_ids)
        decisions = await self._store.load_decisions_for(uow, approval_ids)
        posts = await self._posts(uow, approval_ids)
        return [
            RunDetail(
                record,
                last_seqs[record.run_id],
                proposals.get(pid) if pid is not None else None,
                approvals.get(aid) if aid is not None else None,
                decisions.get(aid, ()) if aid is not None else (),
                posts.get(aid) if aid is not None else None,
            )
            for record, (pid, aid) in zip(records, links, strict=True)
        ]

    async def _posts(
        self, uow: UnitOfWork, approval_ids: Collection[ApprovalId]
    ) -> dict[ApprovalId, Post]:
        """How each request's post to Teams went. One posted after a failed try was sent. The
        Approvers are read only when one was."""
        posted = await self._store.posted_at(uow, approval_ids)
        posts: dict[ApprovalId, Post] = {
            aid: NotSent(unknown)
            for aid, unknown in (await self._store.announce_given_up(uow, approval_ids)).items()
        }
        if posted:
            approvers = await self._store.approvers(uow)
            posts |= {aid: Sent(at, approvers) for aid, at in posted.items()}
        return posts

    def nudge(self) -> None:
        self._wake.set()

    async def run_forever(self, stop: asyncio.Event) -> None:
        """A tick never waits for what it sent aside, so a start's live check, which waits on the
        real systems, never holds the next tick (ADR 0067, section 5)."""
        while not stop.is_set():
            try:
                await self._tick()
            except Exception:
                log.exception("tick failed")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self._retry.tick_interval.total_seconds())
        await self._aside_sent()

    async def tick(self, now: datetime | None = None) -> None:
        """One tick, which ends once the starts and cards it sent aside are done."""
        await self._tick(now)
        await self._aside_sent()

    async def _tick(self, now: datetime | None = None) -> None:
        now = now or self._db.clock()
        async with self._db.transaction("orchestration") as uow:
            due = await self._store.take_due_outbox(uow, now, self._retry.lease, self._retry.batch)
        for row in due:
            # Sends before this one may have taken a while, so the lease is renewed first, and a
            # row another replica took meanwhile is left to it.
            async with self._db.transaction("orchestration") as uow:
                held = await self._store.renew_lease(
                    uow, row, max(now, self._db.clock()) + self._retry.lease
                )
            if held is None:
                log.info("another tick took outbox row %s, so this one leaves it", row.id)
                continue
            if held.kind in (START, TELL_STOPPED, REMIND):
                self._send_aside(held, now)
            else:
                await self._send(held, now)
        async with self._db.transaction("orchestration") as uow:
            overdue = await self._store.runs_past_deadline(uow, now)
        for run_id in overdue:
            await self._expire(run_id, now)
        async with self._db.transaction("orchestration") as uow:
            unanswered = await self._store.requests_past_expiry(uow, now)
        for run_id in unanswered:
            await self._expire_request(run_id, now)
        await self._queue_reminders(now)

    async def _waits(
        self, uow: UnitOfWork, now: datetime, only: ApprovalId | None = None
    ) -> dict[ApprovalId, tuple[RunId, Wait]]:
        """What each waiting request waits for now, or only this one's, with its run."""
        asked = await self._store.waiting_requests(uow, now, only)
        requests = await self._store.load_approvals(uow, asked)
        decisions = await self._store.load_decisions_for(uow, list(asked))
        if not asked:
            return {}
        team = await team_now(uow)
        waits: dict[ApprovalId, tuple[RunId, Wait]] = {}
        for approval_id, (run_id, asked_at, remind_after) in asked.items():
            decided = decisions.get(approval_id, ())
            wait = wait_of(requests[approval_id], decided, asked_at, remind_after, team, now)
            if wait is not None:
                waits[approval_id] = (run_id, wait)
        return waits

    async def _queue_reminders(self, now: datetime) -> None:
        """Queues each reminder that is due, once (ADR 0076). The next tick sends it."""
        async with self._db.transaction("orchestration") as uow:
            waits = await self._waits(uow, now)
            for due in await self._reminders.due(uow, [wait for _, wait in waits.values()], now):
                run_id, _ = waits[due.approval_id]
                key = f"{REMIND}:{due.approval_id}:{due.step}:{due.moment}"
                await self._store.enqueue(uow, run_id, REMIND, asdict(due), uow.now, once_as=key)

    def _send_aside(self, row: OutboxRow, now: datetime) -> None:
        """A start is checked live before it is posted to n8n, which waits up to 10 seconds on
        the real systems, so it is sent in a task of its own, and the rows behind it, such as a
        wake after an Approver's yes, are not held. Its lease covers it: the check, n8n's read
        and the post end well inside it, and no other tick takes the row meanwhile. A stop's card
        reads n8n and posts to Teams, and a reminder posts to Teams, so neither holds anything
        up."""
        task = asyncio.create_task(self._send(row, now))
        self._aside.add(task)
        task.add_done_callback(self._aside.discard)

    async def _aside_sent(self) -> None:
        while going := [task for task in self._aside if not task.done()]:
            await asyncio.gather(*going, return_exceptions=True)

    async def _send(self, row: OutboxRow, now: datetime) -> None:
        try:
            await self._dispatch(row, now)
        except Exception as error:
            # One broken row must not stop the rest. It counts as a failed try, as a
            # DispatchFailure does, so it waits, is given up after the usual tries, and its run
            # hears so. Only the error's type is kept, as it may name an address.
            log.error(
                "outbox row %s could not be sent: %s",
                row.id,
                without_addresses(traceback.format_exc()),
            )
            detail = f"the outbox could not send it ({type(error).__name__})"
            try:
                await self._dispatch_failed(row, now, detail)
            except Exception:
                log.error(
                    "outbox row %s could not be retried: %s",
                    row.id,
                    without_addresses(traceback.format_exc()),
                )

    async def _dispatch(self, row: OutboxRow, now: datetime) -> None:
        try:
            if row.kind == START_LEG:
                await self._dispatch_leg(row)
            elif row.kind == ANNOUNCE:
                await self._dispatch_announcement(row, max(now, self._db.clock()))
            elif row.kind == SHOW_OUTCOME:
                await self._dispatch_outcome(row)
            elif row.kind == WAKE:
                await self._dispatch_wake(row)
            elif row.kind == START:
                await self._dispatch_start(row)
            elif row.kind == RETRY:
                await self._dispatch_retry(row)
            elif row.kind == TELL_STOPPED:
                await self._dispatch_stopped(row)
            elif row.kind == REMIND:
                await self._dispatch_reminder(row, max(now, self._db.clock()))
            else:
                raise DispatchFailure(f"unknown outbox kind {row.kind}")
        except DispatchFailure as error:
            await self._dispatch_failed(
                row,
                now,
                str(error),
                retryable=not isinstance(error, (DispatchRefused, DeliveryUnconfirmed)),
                unconfirmed=isinstance(error, DeliveryUnconfirmed),
            )

    async def _dispatch_leg(self, row: OutboxRow) -> None:
        leg = Leg(row.payload["leg"])
        attempt = int(row.payload["attempt"])
        execution = await self._engine.start_leg(row.payload["workflow"], leg, row.run_id)
        async with self._db.transaction("orchestration") as uow:
            await self._store.outbox_sent(uow, row.id)
            # The run first, then its leg attempt: the order every step call takes. n8n can call
            # a step before this transaction ends, and the opposite order deadlocked with it.
            record = await self._store.load_run(uow, row.run_id, lock=True)
            if record is None:
                return
            await self._store.record_leg_attempt(uow, row.run_id, leg, attempt, execution)
            match record.state:
                case Pending(claimant=None, attempt=a) as pending if a == attempt:
                    await self._store.save_run(uow, record, pending.claim(execution))
                case Acting(claimant=None, attempt=a) as acting if a == attempt:
                    await self._store.save_run(uow, record, acting.claim(execution))
                case _:
                    pass

    async def _dispatch_start(self, row: OutboxRow) -> None:
        """Starts a pending run in its own n8n workflow. A run that moved on since is left."""
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, row.run_id)
        attempt = int(row.payload["attempt"])
        target = None if record is None else record.spec.n8n
        if record is None or target is None or not _pending_at(record.state, attempt):
            async with self._db.transaction("orchestration") as uow:
                await self._store.outbox_sent(uow, row.id)
            return
        if self._starts is None:
            raise DispatchFailure("this platform cannot start n8n workflows of their own")
        try:
            execution = await self._starts.start(row.run_id, target, row.payload["kind"])
        except StoppedByTheCheck as stopped:
            await self._stopped_by_the_check(row, attempt, str(stopped))
            return
        except StoppedByTheLiveCheck as stopped:
            if await self._stopped_by_the_check(row, attempt, str(stopped), stopped):
                await stopped.name_the_run(row.run_id)
            return
        async with self._db.transaction("orchestration") as uow:
            await self._store.outbox_sent(uow, row.id)
            record = await self._store.load_run(uow, row.run_id, lock=True)
            if execution is None or record is None:
                return
            if record.spec.test or record.spec.stops_at_gate:
                # Kept for the ended test runs' sweep whatever the run does next (B1).
                await named(uow.conn, str(execution), row.run_id, uow.now)
            match record.state:
                case Pending(claimant=None) as pending if pending.attempt == attempt:
                    await self._store.save_run(uow, record, pending.claim(execution))
                case _:
                    pass

    async def _stopped_by_the_check(
        self,
        row: OutboxRow,
        attempt: int,
        words: str,
        live: StoppedByTheLiveCheck | None = None,
    ) -> bool:
        """The run stops as its first call would stop it, with the check's own words, and n8n
        was asked for nothing. The live check's stop can be retried, and the retry is checked
        again (ADR 0067, section 5). Whether the run stopped here."""
        async with self._db.transaction("orchestration") as uow:
            await self._store.outbox_give_up(uow, row.id, words)
            record = await self._store.load_run(uow, row.run_id, lock=True)
            if record is None or not _pending_at(record.state, attempt):
                return False
            pending = record.state
            assert isinstance(pending, Pending)
            if live is None:
                failure = Failure(FailureReason.SAFETY_DENIED, words, retryable=False)
            else:
                assert live.checked.stop is not None
                failure = Failure(
                    FailureReason.LIVE_CHECK,
                    words,
                    retryable=True,
                    live_check=live.checked.stop.result,
                )
                await self._activity.append(uow, row.run_id, live.checked.events(pending.attempt))
            await self._commit(uow, record, pending.fail(failure))
            await self._store.cancel_outbox(uow, row.run_id)
        return True

    async def _dispatch_retry(self, row: OutboxRow) -> None:
        """n8n answers its retry only once the retry stops, so the outbox waits on it a while and
        no request ever does. What the retry does, the run hears from its blocks' calls. The
        press's checks are made again first, so a pause, a delete or a failed grade in the short
        delay stops it, and so does an execution n8n holds no failure for, which n8n won't retry.
        n8n not saying where the run stopped is tried again later."""
        if self._starts is None:
            raise DispatchFailure("this platform cannot retry n8n workflows of their own")
        execution = N8nExecutionId(row.payload["execution_id"])
        workflow_id = row.payload["workflow_id"]
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, row.run_id)
            executions = await self._executions(uow, row.run_id)
        test = record is not None and (record.spec.test or record.spec.stops_at_gate)
        earlier = [each for each in executions if each != execution]
        checked = (
            CannotRetry(NOT_CHECKED)
            if self._retries is None
            else await self._retries.retry_from(workflow_id, execution, test, False, earlier)
        )
        match unless_uncounted(None if record is None else record.state, checked):
            case CannotRetry(why=why) if why == RETRY_UNREAD:
                raise DispatchFailure(why)
            case CannotRetry(why=why):
                refused: str | None = why
            case FromTheStop() | FromTheTrigger() if test:
                refused = TEST_STARTS_AGAIN
            case FromTheStop() | FromTheTrigger():
                answer = await self._starts.retry(execution, workflow_id)
                refused = None if answer is None else answer.detail
        async with self._db.transaction("orchestration") as uow:
            if refused is None:
                await self._store.outbox_sent(uow, row.id)
                return
            await self._store.outbox_give_up(uow, row.id, refused)
        log.warning("the retry of n8n execution %s was not made: %s", execution, refused)

    def approval_url(self, approval_id: ApprovalId) -> str:
        """The approval page as an absolute address, for a card read outside the Portal."""
        return f"{self._public_base_url}{approval_link(approval_id)}"

    async def _dispatch_announcement(self, row: OutboxRow, now: datetime) -> None:
        """Posts the card that asks. With too few people to decide it, it tells the Admins."""
        approval_id = ApprovalId(row.payload["approval_id"])
        notice = await self._card_notice(approval_id)
        async with self._db.transaction("orchestration") as uow:
            waits = await self._waits(uow, now, approval_id)
        _, wait = waits.get(approval_id, (None, None))
        ref = await _through_channel(
            self._channel.announce(replace(notice, first=first_lines(wait)))
        )
        async with self._db.transaction("orchestration") as uow:
            await self._store.save_message_ref(uow, approval_id, ref)
            await self._store.outbox_sent(uow, row.id)
            request = await self._store.load_approval(uow, approval_id)
            decisions = await self._store.load_decisions(uow, approval_id)
            sent = Sent(uow.now, await self._store.approvers(uow))
            steps = [] if request is None else steps_view(request, decisions, sent)
            await self._activity.append(
                uow,
                row.run_id,
                [
                    PendingEvent(
                        PLATFORM,
                        "approval_announced",
                        f"The approval request was posted to the Teams channel {ref.channel}.",
                        ApprovalAnnouncedData(
                            approval_id=notice.approval_id,
                            channel=ref.channel,
                            link=notice.link,
                            sent_to=[step.sent_to for step in steps],
                            sent_at=sent.at,
                        ),
                        dedupe_key=f"announced:{notice.approval_id}",
                    ),
                    *_admins_told(wait, ref.channel, notice.link, "asked"),
                ],
            )

    async def _dispatch_reminder(self, row: OutboxRow, now: datetime) -> None:
        """Posts a reminder that still holds. Its request is read again once the card is ready,
        and no lock is held while Teams answers, so an answer never waits for it."""
        due = _reminder_in(row)
        notice = await self._card_notice(due.approval_id)
        async with self._db.transaction("orchestration") as uow:
            waits = await self._waits(uow, now, due.approval_id)
            _, wait = waits.get(due.approval_id, (None, None))
            go = await self._reminders.standing(uow, due, wait, now)
            match go:
                case None:
                    await self._store.outbox_sent(uow, row.id)
                    return
                case Later(when):
                    await self._store.outbox_retry(uow, row.id, when, "it waits for working hours")
                    return
                case Go():
                    pass
        ref = await _through_channel(self._channel.announce(replace(notice, reminder=go.lines)))
        async with self._db.transaction("orchestration") as uow:
            await self._store.outbox_sent(uow, row.id)
            await self._reminders.came_of(uow, due, "sent", go.people, ref.channel, go.said)
            await self._activity.append(
                uow,
                row.run_id,
                [
                    *_reminded(go, ref.channel, notice.link, due.moment),
                    *_admins_told(go.wait, ref.channel, notice.link, due.moment),
                ],
            )

    async def _reminder_failed(
        self, row: OutboxRow, now: datetime, error: str, unconfirmed: bool
    ) -> None:
        """A reminder is tried until an hour before the next one, or until the request ends. It
        never changes the request."""
        due = _reminder_in(row)
        channel = await self._channel.name_now()
        async with self._db.transaction("orchestration") as uow:
            waits = await self._waits(uow, now, due.approval_id)
            _, wait = waits.get(due.approval_id, (None, None))
            go = await self._reminders.standing(uow, due, wait, now)
            again_at = go.at if isinstance(go, Later) else None
            if isinstance(go, Go):
                again_at = next_try(row.attempt + 1, now, go.until, self._time_zone)
            if again_at is not None and not unconfirmed:
                await self._store.outbox_retry(uow, row.id, again_at, error)
                return
            await self._store.outbox_give_up(uow, row.id, error)
            if not isinstance(go, Go):
                return
            await self._reminders.came_of(uow, due, "gave_up", go.people, channel)
            await self._activity.append(
                uow,
                row.run_id,
                [
                    PendingEvent(
                        PLATFORM,
                        "approval_reminder_failed",
                        "Teams reminder delivery is unconfirmed."
                        if unconfirmed
                        else f"The reminder to {names_of(go.people)} could not be posted to Teams.",
                        ApprovalReminderFailedData(
                            approval_id=due.approval_id,
                            step=due.step,
                            channel=channel,
                            message=error,
                        ),
                    )
                ],
            )

    async def _card_notice(self, approval_id: ApprovalId) -> CardNotice:
        """The request's decision card as it stands now, for Teams to keep (ADR 0075)."""
        async with self._db.transaction("orchestration") as uow:
            asked = await self._asked_on_record(uow, approval_id)
        if asked is None:
            raise DispatchFailure("the approval request is not on record")
        return CardNotice(
            approval_id,
            approval_link(approval_id),
            self.approval_url(approval_id),
            self._card(asked, kept=True),
            asked.record.run_id,
        )

    async def _show_outcome(self, uow: UnitOfWork, run_id: RunId, approval_id: ApprovalId) -> None:
        """Once a request is decided or ended, its card in Teams says so."""
        await self._store.enqueue(uow, run_id, SHOW_OUTCOME, {"approval_id": approval_id}, uow.now)

    async def _dispatch_stopped(self, row: OutboxRow) -> None:
        """The stop as it stands now. A run that goes on again has nothing to tell. While n8n
        can't say what ran, the card waits about two minutes, then says what is known. A stop
        nobody was told leaves the next one to be told."""
        detail = await self.get_run(row.run_id)
        stop = None if detail is None else detail.record.state
        posted = False
        if self._stop_cards is not None and detail is not None and isinstance(stop, Failed | Lost):
            if _cant_tell_yet(detail.retry) and row.attempt < len(self._retry.delays):
                raise DispatchFailure("n8n can’t say yet what the stopped run ran")
            posted = await _through_channel(
                self._stop_cards.post(detail.record, stop, detail.retry)
            )
        async with self._db.transaction("orchestration") as uow:
            await self._store.outbox_sent(uow, row.id)
            if not posted:
                await self._store.outbox_free_key(uow, row.id)

    async def _dispatch_outcome(self, row: OutboxRow) -> None:
        approval_id = ApprovalId(row.payload["approval_id"])
        async with self._db.transaction("orchestration") as uow:
            ref: MessageRef | None = await self._store.message_ref(uow, approval_id)
            waiting = ref is None and await self._store.announcement_pending(uow, approval_id)
            if ref is None and not waiting:
                # The request was never posted, so there is no card to show it on.
                await self._store.outbox_sent(uow, row.id)
                return
        if ref is None:
            raise DispatchFailure("the approval request is not in Teams yet")
        if ref.identity != await self._channel.identity_now():
            async with self._db.transaction("orchestration") as uow:
                await self._store.outbox_sent(uow, row.id)
                await self._activity.append(
                    uow,
                    row.run_id,
                    [
                        PendingEvent(
                            PLATFORM,
                            "approval_outcome_not_posted",
                            "The outcome card could not go to the Teams channel that had the "
                            "approval card, because the channel set up now does not match it. It "
                            "was not posted to any other channel.",
                            ApprovalOutcomeNotPostedData(
                                approval_id=approval_id, channel=ref.channel
                            ),
                            dedupe_key=f"outcome_not_posted:{approval_id}",
                        )
                    ],
                )
            return
        await _through_channel(self._channel.update(ref, await self._card_notice(approval_id)))
        async with self._db.transaction("orchestration") as uow:
            await self._store.outbox_sent(uow, row.id)

    async def _dispatch_wake(self, row: OutboxRow) -> None:
        approval_id = ApprovalId(row.payload["approval_id"])
        decision: WakeDecision = row.payload["decision"]
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, row.run_id)
            request = await self._store.load_approval(uow, approval_id)
            assert record is not None and request is not None
            held = await self._store.held_wait(uow, approval_id)
            decisions = await self._store.load_decisions(uow, approval_id)
            passed_on = (await self._store.load_asked(uow, approval_id)).items
            if (
                held is None
                or isinstance(record.state, Lost)
                or wake_decision(request, decisions) != decision
            ):
                await self._store.outbox_give_up(uow, row.id, "the records hold no such decision")
                log.warning(
                    "did not wake n8n for %s: the records hold no %s", approval_id, decision
                )
                return
        if self._waker is None:
            raise DispatchFailure("this platform has no WAB_NODE_KEY to sign a wake")
        items = passed_on if decision == "yes" else ()
        answer = await self._waker.wake(held, request.id, decision, items)
        if isinstance(answer, Gone) and await self._earlier_wake_landed(row, held):
            answer = Delivered()
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, row.run_id, lock=True)
            assert record is not None
            match answer:
                case Delivered():
                    await self._store.outbox_sent(uow, row.id)
                    match record.state:
                        case AwaitingApproval(on_yes="carry_on") as waiting if (
                            decision == "yes" and waiting.approval_id == approval_id
                        ):
                            await self._commit(
                                uow, record, waiting.carry_on(held.execution_id, uow.now)
                            )
                        case AwaitingApproval() as waiting if (
                            decision == "yes" and waiting.approval_id == approval_id
                        ):
                            await self._commit(
                                uow, record, waiting.woken(held.execution_id, uow.now)
                            )
                        case _:
                            pass
                case Gone():
                    await self._store.outbox_give_up(uow, row.id, "n8n answered 409")
                    why = "the waiting execution was resumed by something else, or has finished"
                    await self._lose(uow, record, approval_id, decision, why)

    async def _earlier_wake_landed(self, row: OutboxRow, held: HeldWait) -> bool:
        """A 409 after an earlier try may only mean that try's answer was lost: n8n took the
        wake and resumed the execution, and then the line dropped. n8n's own record decides, and
        only one of a running or finished execution counts as delivered."""
        if row.attempt == 0 or self._landing is None:
            return False
        return await self._landing.landed(held.execution_id)

    async def _lose(
        self,
        uow: UnitOfWork,
        record: RunRecord,
        approval_id: ApprovalId,
        decision: WakeDecision,
        why: str,
    ) -> None:
        """A yes n8n can no longer take loses the run. A no or no answer ended the run already,
        so its execution is only left waiting."""
        match record.state:
            case AwaitingApproval() as waiting if (
                decision == "yes" and waiting.approval_id == approval_id
            ):
                await self._commit(uow, record, waiting.lose(why))
            case _:
                log.warning("n8n did not take the %s for %s: %s", decision, approval_id, why)

    async def _wake_failed(self, row: OutboxRow, now: datetime, error: str) -> None:
        assert row.created_at is not None
        again_at = self._wake_policy.next_try(row.attempt + 1, row.created_at, now)
        async with self._db.transaction("orchestration") as uow:
            if again_at is not None:
                await self._store.outbox_retry(uow, row.id, again_at, error)
                return
            await self._store.outbox_give_up(uow, row.id, error)
            record = await self._store.load_run(uow, row.run_id, lock=True)
            assert record is not None
            approval_id = ApprovalId(row.payload["approval_id"])
            why = "n8n could not be reached for a day"
            await self._lose(uow, record, approval_id, row.payload["decision"], why)

    async def _stop_card_failed(
        self, row: OutboxRow, now: datetime, error: str, unconfirmed: bool
    ) -> None:
        """A stop's card is tried for a day, as a wake is, so a Teams outage never loses it. It
        never changes the run."""
        assert row.created_at is not None
        again_at = self._wake_policy.next_try(row.attempt + 1, row.created_at, now)
        async with self._db.transaction("orchestration") as uow:
            if again_at is not None and not unconfirmed:
                await self._store.outbox_retry(uow, row.id, again_at, error)
                return
            await self._store.outbox_give_up(uow, row.id, error)
            await self._store.outbox_free_key(uow, row.id)
        log.warning(
            "gave up telling Teams that %s stopped: %s", row.run_id, without_addresses(error)
        )

    async def _dispatch_failed(
        self,
        row: OutboxRow,
        now: datetime,
        error: str,
        retryable: bool = True,
        *,
        unconfirmed: bool = False,
    ) -> None:
        tried = row.attempt + 1
        said = without_addresses(error)
        log.warning("outbox %s for %s failed on try %d: %s", row.kind, row.run_id, tried, said)
        if row.kind == WAKE:
            await self._wake_failed(row, now, error)
            return
        if row.kind == TELL_STOPPED:
            await self._stop_card_failed(row, now, error, unconfirmed)
            return
        if row.kind == REMIND:
            await self._reminder_failed(row, max(now, self._db.clock()), error, unconfirmed)
            return
        failures = row.attempt + 1
        if retryable and failures <= len(self._retry.delays):
            async with self._db.transaction("orchestration") as uow:
                await self._store.outbox_retry(
                    uow, row.id, now + self._retry.delays[failures - 1], error
                )
            return
        if row.kind == SHOW_OUTCOME:
            async with self._db.transaction("orchestration") as uow:
                await self._store.outbox_give_up(uow, row.id, error)
            log.warning("gave up showing the outcome of %s in Teams: %s", row.payload, error)
            return
        async with self._db.transaction("orchestration") as uow:
            await self._store.outbox_give_up(
                uow, row.id, UNCONFIRMED_POST if unconfirmed else error
            )
            record = await self._store.load_run(uow, row.run_id, lock=True)
            if record is None:
                return
            if row.kind == ANNOUNCE:
                approval_id = row.payload.get("approval_id")
                if approval_id is None:
                    return
                await self._activity.append(
                    uow,
                    row.run_id,
                    [
                        PendingEvent(
                            PLATFORM,
                            "approval_announce_failed",
                            "Check Teams before sharing the link. Delivery is unconfirmed."
                            if unconfirmed
                            else "The approval request could not be posted to Teams. Share the "
                            "approval link by hand.",
                            ApprovalAnnounceFailedData(
                                unconfirmed=unconfirmed,
                                approval_id=ApprovalId(approval_id),
                                channel=await self._channel.name_now(),
                                message=error,
                            ),
                        )
                    ],
                )
                return
            # A row whose payload is broken is given up all the same.
            attempt = row.payload.get("attempt")
            match record.state:
                case Pending() | Acting() as state if attempt is not None and state.attempt == int(
                    attempt
                ):
                    what = (
                        "n8n did not take the start"
                        if row.kind == START
                        else f"The workflow engine did not take the "
                        f"{row.payload.get('leg', 'next')} leg"
                    )
                    failure = Failure(
                        FailureReason.DISPATCH_FAILED, f"{what}: {error}", retryable=retryable
                    )
                    await self._commit(uow, record, fail(state, failure))
                    await self._store.cancel_outbox(uow, row.run_id)
                case _:
                    pass

    async def _expire(self, run_id: RunId, now: datetime) -> None:
        ended = await self._ended_without_the_change(run_id)
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, run_id, lock=True)
            if record is None:
                return
            match record.state:
                case Pending() | Working() | Proposed() | Acting() as state:
                    if state.deadline_at > now:
                        return
                    if isinstance(state, Acting) and ended and state.claimant == ended:
                        failure = Failure(
                            FailureReason.WORKFLOW_NODE_ERROR,
                            FINISHED_WITHOUT_THE_CHANGE,
                            retryable=False,
                        )
                    else:
                        failure = Failure(
                            FailureReason.TIMED_OUT,
                            "The workflow engine did not come back while the run was "
                            f"{state_name(state)}",
                            retryable=True,
                        )
                    await self._commit(uow, record, fail(state, failure))
                    await self._store.cancel_outbox(uow, run_id)
                case _:
                    return

    async def _ended_without_the_change(self, run_id: RunId) -> N8nExecutionId | None:
        """The execution of a run waiting for its approved change, when n8n says it finished: the
        change never comes, as when the Ask step's Yes exit leads nowhere. Read before the run's
        lock, so n8n is never asked while the lock is held."""
        if self._landing is None:
            return None
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, run_id)
        if record is None or not isinstance(record.state, Acting):
            return None
        execution = record.state.claimant
        if execution is None or not await self._landing.ended_well(execution):
            return None
        return execution

    async def _expire_request(self, run_id: RunId, now: datetime) -> None:
        """Ends a request nobody answered (ADR 0024). Nothing is written, and the execution that
        waits for it, if n8n holds the wait, takes its No answer exit."""
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, run_id, lock=True)
            if record is None or not isinstance(record.state, AwaitingApproval):
                return
            request = await self._store.load_approval(uow, record.state.approval_id)
            assert request is not None
            decisions = await self._store.load_decisions(uow, request.id)
            due = request.expires_at is not None and request.expires_at <= now
            if not due or not isinstance(approval_status(request, decisions), Open):
                return
            await self._store.end_request(uow, request.id, Ended.EXPIRED)
            await self._commit(uow, record, record.state.expire())
            await self._show_outcome(uow, run_id, request.id)
            wake = wake_decision(replace(request, ended=Ended.EXPIRED), decisions)
            if wake is not None and await self._store.held_wait(uow, request.id) is not None:
                await self._enqueue_wake(uow, run_id, request.id, wake)

    async def cancel_for_deleted(self, use_case_id: UseCaseId) -> int:
        """A workflow deleted while a request waits (ENGINE-PLAN D7). Each open request ends
        cancelled, "Deleted before an answer. Nothing was written.", and its Approvers see that
        on its card. The execution that waits for it is never woken, because n8n would still
        run an archived workflow's write (P7 Q17). A yes n8n has not taken yet is lost the same
        way, its wake held back. Asked again, it changes nothing. How many requests it ended."""
        async with self._db.transaction("orchestration") as uow:
            waiting = await self._store.waiting_runs(uow, use_case_id)
        ended = 0
        for run_id in waiting:
            async with self._db.transaction("orchestration") as uow:
                record = await self._store.load_run(uow, run_id, lock=True)
                if record is None or not isinstance(record.state, AwaitingApproval):
                    continue
                request = await self._store.load_approval(uow, record.state.approval_id)
                assert request is not None
                decisions = await self._store.load_decisions(uow, request.id)
                await self._store.cancel_outbox(uow, run_id)
                match approval_status(request, decisions):
                    case Open():
                        await self._store.end_request(uow, request.id, Ended.CANCELLED)
                        await self._commit(uow, record, record.state.cancel())
                        await self._show_outcome(uow, run_id, request.id)
                        ended += 1
                    case Approved():
                        why = "its workflow was deleted before n8n took the approval."
                        await self._commit(uow, record, record.state.lose(why))
                    case _:
                        pass
        return ended

    async def stop_old_engine_runs(self) -> list[RunId]:
        """Ends every run still on the shared run workflow, made of blocks the allow list turns
        off (ENGINE-PLAN E11), so none waits for a workflow that is gone. Nothing is written by
        it: a waiting request ends closed and its Approvers see that on its card, and a run that
        was making its changes says to check Jira first. Asked again, it changes nothing. The
        runs it ended."""
        async with self._db.transaction("orchestration") as uow:
            open_runs = await self._store.old_engine_runs(uow)
        stopped: list[RunId] = []
        for run_id in open_runs:
            async with self._db.transaction("orchestration") as uow:
                record = await self._store.load_run(uow, run_id, lock=True)
                if record is None or record.spec.n8n is not None:
                    continue
                match record.state:
                    case Pending() | Working() | Proposed() | Acting() as state:
                        await self._commit(uow, record, stop_for_update(state))
                    case AwaitingApproval() as state:
                        await self._store.end_request(uow, state.approval_id, Ended.CLOSED)
                        await self._commit(uow, record, state.stop_for_update())
                        await self._show_outcome(uow, run_id, state.approval_id)
                    case _:
                        continue
                await self._store.cancel_outbox(uow, run_id)
                stopped.append(run_id)
        if stopped:
            self.nudge()
        return stopped

    async def _enqueue_wake(
        self, uow: UnitOfWork, run_id: RunId, approval_id: ApprovalId, decision: WakeDecision
    ) -> None:
        """One wake per request, whatever asks for a second. It names no address: the tick reads
        the sealed one from the request."""
        payload = {"approval_id": approval_id, "decision": decision}
        await self._store.enqueue(
            uow, run_id, WAKE, payload, uow.now, once_as=f"wake:{approval_id}"
        )

    async def _commit(
        self,
        uow: UnitOfWork,
        record: RunRecord,
        moved: Moved[Any],
        *,
        retried_by: UserId | None = None,
    ) -> RunRecord:
        saved = await self._store.save_run(uow, record, moved.state, retried_by=retried_by)
        await self._activity.append(uow, record.run_id, moved.events)
        await self._watch.run_moved(uow, record, moved.state)
        if self._stop_cards is not None:
            await self._stop_cards.run_moved(uow, record, moved.state)
        return saved

    async def _enqueue_start(
        self, uow: UnitOfWork, run_id: RunId, kind: StartKind, attempt: int, at: datetime
    ) -> None:
        await self._store.enqueue(uow, run_id, START, {"kind": kind, "attempt": attempt}, at)

    async def _enqueue_leg(
        self, uow: UnitOfWork, record: RunRecord, leg: Leg, next_at: datetime
    ) -> None:
        attempt = record.state.attempt if isinstance(record.state, Pending | Acting) else 1
        await self._store.enqueue(
            uow,
            record.run_id,
            START_LEG,
            {"workflow": record.spec.workflow, "leg": leg.value, "attempt": attempt},
            next_at,
        )


def _admins_told(
    wait: Wait | None, channel: str, link: str, on: Moment | Literal["asked"]
) -> list[PendingEvent]:
    """The log's line about the Admins, on the card that asked or on a reminder. None when enough
    people may decide it."""
    if wait is None or not wait.told:
        return []
    return [
        PendingEvent(
            PLATFORM,
            "approval_admins_told",
            told_words(wait),
            ApprovalAdminsToldData(
                approval_id=wait.approval_id,
                step=wait.step,
                channel=channel,
                link=link,
                admins=list(wait.told),
            ),
            dedupe_key=f"admins_told:{wait.approval_id}:{wait.step}:{on}",
        )
    ]


def _reminded(go: Go, channel: str, link: str, on: Moment) -> list[PendingEvent]:
    wait = go.wait
    if not wait.may_decide:
        return []
    return [
        PendingEvent(
            PLATFORM,
            "approval_reminded",
            reminded_words(wait, go.newly),
            ApprovalRemindedData(
                approval_id=wait.approval_id,
                step=wait.step,
                channel=channel,
                link=link,
                sent_to=list(wait.may_decide),
            ),
            dedupe_key=f"reminded:{wait.approval_id}:{wait.step}:{on}",
        )
    ]


def _reminder_in(row: OutboxRow) -> Due:
    payload = row.payload
    return Due(ApprovalId(payload["approval_id"]), int(payload["step"]), payload["moment"])


def _pending_at(state: RunState, attempt: int) -> bool:
    return isinstance(state, Pending) and state.attempt == attempt


def _active(state: RunState) -> Pending | Working | Proposed | Acting:
    match state:
        case Pending() | Working() | Proposed() | Acting():
            return state
        case _:
            raise AssertionError(f"{type(state).__name__} is not an active state")
