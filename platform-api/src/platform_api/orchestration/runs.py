from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import AfterValidator

from platform_api.key_shapes import keys_hidden
from platform_api.monitoring import (
    PLATFORM,
    WORKFLOW,
    ActionLine,
    Actor,
    ApprovalRequestedData,
    ExecutionLinkedData,
    ExecutionResumedData,
    KeyRenewedData,
    LegDispatchedData,
    NotAskedData,
    PendingEvent,
    RunCreatedData,
    RunExpiredData,
    RunFailedData,
    RunLostData,
    RunRejectedData,
    RunRetriedData,
    RunSkippedData,
    RunSucceededData,
    StepFinishedData,
    StepRetriedData,
    StepStartedData,
    WriteActionDoneData,
    WriteActionProposedData,
    agent_actor,
)
from platform_api.shared import (
    ApprovalId,
    CountId,
    Digest,
    N8nExecutionId,
    ProposalId,
    RunId,
    TaskId,
    UserId,
    named,
    sentence,
    stop_advice,
)
from platform_api.wire import ApprovalStepView, LiveCheckStop, OwnError, StepOutcome, Trigger
from platform_api.wire import RunState as RunStateName


class Leg(Enum):
    WORK = "work"
    ACT = "act"


class StepName(Enum):
    RUN_AGENTS = "run_agents"
    ASK_APPROVAL = "ask_approval"
    WRITE_ACTION = "write_action"


LEG_STEPS: Mapping[Leg, tuple[StepName, ...]] = {
    Leg.WORK: (StepName.RUN_AGENTS, StepName.ASK_APPROVAL),
    Leg.ACT: (StepName.WRITE_ACTION,),
}
STEP_LEG: Mapping[StepName, Leg] = {step: leg for leg, steps in LEG_STEPS.items() for step in steps}


class FailureReason(Enum):
    AGENT_ERROR = "AgentError"
    WORKFLOW_NODE_ERROR = "WorkflowNodeError"
    TIMED_OUT = "TimedOut"
    DISPATCH_FAILED = "DispatchFailed"
    WRITE_FAILED = "WriteFailed"
    WRITE_UNCONFIRMED = "WriteUnconfirmed"
    SAFETY_DENIED = "SafetyDenied"
    UNBOUND_INTENT = "UnboundIntent"
    OUT_OF_ORDER_STEP = "OutOfOrderStep"
    STOPPED_BY_UPDATE = "StoppedByUpdate"
    LIVE_CHECK = "LiveCheck"
    """The live check at the run's start found a write that doesn't fit, a refused key, or no
    answer, so no block of the workflow ran (ADR 0067, section 5). It can be retried."""


class Stage(Enum):
    PENDING = "pending"
    WORKING = "working"
    PROPOSED = "proposed"
    ACTING = "acting"


class Outcome(Enum):
    WRITTEN = "written"
    NOTHING_TO_WRITE = "nothing_to_write"
    TEST_PASSED = "test_passed"
    MAY_HAVE_CHANGED = "may_have_changed"
    """n8n ran it to its end, and its own blocks that could change or send something ran, or
    nobody can tell which ran. The platform made no write of its own, and saw none."""


TEST_PASSED = "Check passed up to the approval step. Changed nothing."
"""A test run that stopped at its approval step, which asks nobody."""
TESTED = "Check passed. Changed nothing."
"""A test run that reached no approval step."""
NO_APPROVAL_ON_THIS_RUN = "It writes with no approval on this run, as {who} deployed it to live."
SKIPPED = "An earlier run is still waiting for approval."
NO_ANSWER = "No answer. Nothing was written."
DELETED_BEFORE_AN_ANSWER = "Deleted before an answer. Nothing was written."
CANT_TELL_WHAT_RAN = (
    "The platform can’t tell which steps ran, so it may have changed data in another system."
)


def may_have_changed(changed: tuple[str, ...] | None) -> str:
    """What a run says when n8n ran it to its end and its own blocks that could change or send
    something ran, by their names, or nobody can tell which ran. The platform saw no write, so it
    never says what was written, and never that nothing was."""
    if changed is None:
        return CANT_TELL_WHAT_RAN
    they = "it" if len(changed) == 1 else "they"
    return f"{named(changed)} ran, and {they} may have changed data in another system."


STOPPED_BEFORE_WRITING = (
    "This run started before the update and couldn’t finish. Nothing was written. Start it again."
)
STOPPED_WHILE_WRITING = (
    "This run started before the update and may have partly finished. Check Jira before you "
    "start it again."
)
"""What a run on the shared run workflow says when an update ends it (ENGINE-PLAN E11): the
workflow it would carry on in is made of blocks the allow list turns off."""


@dataclass(frozen=True)
class Failure:
    reason: FailureReason
    message: Annotated[str, AfterValidator(keys_hidden)]
    """Hidden again as a run is read: one that stopped before 17 Dec 2026 may hold a key."""
    retryable: bool
    block: str | None = None
    """The block the run stopped at, by its name in n8n, when a block's call was refused or
    n8n says which block failed."""
    own_error: OwnError | None = None
    """Where n8n says that block's own error is, when it stopped on one."""
    live_check: LiveCheckStop | None = None
    """What the live check found, when it stopped the run (reason LiveCheck)."""
    unconfirmed_index: int | None = None
    """Position in the saved proposal. A read-only check never accepts an action from a caller."""


@dataclass(frozen=True)
class WriteDone:
    connector: str
    operation: str
    external_reference: str
    approved_by: tuple[UserId, ...]
    url: str | None = None
    """Where people open what was written, such as the ticket's page in Jira (ADR 0035)."""
    deployed_by: UserId | None = None
    """Who deployed the version that made it with no approval on this run (ADR 0061), whose
    Approver, if approval was on, `approved_by` names. None for a change an Approver approved
    on this run."""


@dataclass(frozen=True)
class Moved[S]:
    state: S
    events: tuple[PendingEvent, ...]

    def __post_init__(self) -> None:
        if not self.events:
            raise ValueError("a transition always reports at least one event")

    def preceded_by(self, *events: PendingEvent) -> Moved[S]:
        return Moved(self.state, (*events, *self.events))

    def followed_by(self, *events: PendingEvent) -> Moved[S]:
        return Moved(self.state, (*self.events, *events))


type OnYes = Literal["act", "carry_on"]
"""What a run does once its request is approved. act: it makes its proposal. carry_on: nothing was
proposed, so it carries on working in the same n8n execution, and the steps after its Ask an
Approver step make their own changes (DG-ASK)."""


@dataclass(frozen=True)
class ByApproval:
    """An Approver's yes to the run's own request."""

    approval_id: ApprovalId
    under: Literal["approval"] = "approval"


@dataclass(frozen=True)
class ByDeploy:
    """The deploy of the version the run is of, for a write its record asks nobody for on some
    path (ADR 0061)."""

    by: UserId
    """Who deployed it."""
    under: Literal["deploy"] = "deploy"


@dataclass(frozen=True)
class ByCount:
    """Our API's own count of the run's records, at or under the number its Ask an Approver step
    asks above, so nobody was asked (ADR 0070, section 5)."""

    count_id: CountId
    under: Literal["count"] = "count"


type Proof = ByApproval | ByDeploy | ByCount
"""What lets a run make its proposal. A run holds one, never two and never none, and the gateway
checks it against our own records at the write (ADR 0026)."""


@dataclass(frozen=True)
class Counted:
    """What a run held at an Ask an Approver step with a number: the records it brought there, and
    those it had brought to such a step before (ADR 0070, section 5)."""

    records: int
    above: int
    not_plain: tuple[str, int] | None = None
    """The first field n8n puts in a web address after the step whose value isn't a plain id, with
    its item's number. The step asks then, whatever the count."""
    tries_before: int = 0
    """How many of the records the run's tries before this one brought, each a new n8n execution.
    A step that makes a record would make it again."""
    steps_before: int = 0
    """How many this try brought to its other steps."""

    @property
    def asks(self) -> bool:
        return self.records > self.above or self.not_plain is not None

    @property
    def words(self) -> str:
        """The count, which says what it holds beside the records the step shows."""
        before = [
            what
            for what, records in (
                ("the tries", self.tries_before),
                ("the Ask an Approver steps", self.steps_before),
            )
            if records
        ]
        counting = f", counting {' and '.join(before)} before this one" if before else ""
        return records_words(self.records) + counting

    @property
    def why(self) -> str:
        """Why the step asked, for the approval page and Teams."""
        said = f"{self.words}. This step asks above {self.above}."
        if self.records > self.above or self.not_plain is None:
            return said
        field, item = self.not_plain
        return (
            f"{said} It asked because “{field}” in item {item} isn’t a plain id, so the next "
            "steps could change something else."
        )


@dataclass(frozen=True)
class NobodyAsked:
    """The count that let a run past its Ask an Approver step, as its log says it."""

    id: CountId
    step: str
    counted: Counted


@dataclass(frozen=True)
class ResumeWork:
    attempt: int


@dataclass(frozen=True)
class ResumeAct:
    proposal_id: ProposalId
    proof: Proof
    attempt: int
    unread: tuple[str, ...] = ()


def _resumed(execution: N8nExecutionId, how: str) -> PendingEvent:
    return PendingEvent(
        WORKFLOW,
        "execution_resumed",
        f"n8n execution {execution} {how}.",
        ExecutionResumedData(execution_id=execution),
    )


def _carried_on(
    run_id: RunId, approval_id: ApprovalId, execution: N8nExecutionId, now: datetime, how: str
) -> Moved[Working]:
    working = replace(working_on(run_id, execution, 1, now), passed=ByApproval(approval_id))
    return Moved(working, (_resumed(execution, how),))


def write_done(written: WriteDone) -> PendingEvent:
    """One change made, with who approved it, or with no approval on this run who deployed the
    version that made it and who approved that deploy (AGENTS.md: log every agent action)."""
    approved = f"approved by {', '.join(written.approved_by)}"
    if written.deployed_by is None:
        who = approved
    else:
        who = f"with no approval on this run, deployed to live by {written.deployed_by}"
        if written.approved_by:
            who = f"{who}, {approved}"
    return PendingEvent(
        PLATFORM,
        "write_action_done",
        f"{written.connector} {written.operation} done: {written.external_reference}, {who}.",
        WriteActionDoneData(
            connector=written.connector,
            operation=written.operation,
            external_reference=written.external_reference,
            approved_by=list(written.approved_by),
            url=written.url,
            deployed_by=written.deployed_by,
        ),
    )


def _run_written(count: int) -> PendingEvent:
    return PendingEvent(
        PLATFORM,
        "run_succeeded",
        f"The run succeeded. {count} write action was done."
        if count == 1
        else f"The run succeeded. {count} write actions were done.",
        RunSucceededData(outcome=Outcome.WRITTEN.value),
    )


def _step_started(step: StepName, execution: N8nExecutionId, try_number: int) -> PendingEvent:
    return PendingEvent(
        WORKFLOW,
        "step_started",
        f"Workflow step {step.value} started (n8n execution {execution}).",
        StepStartedData(step=step.value, n8n_execution_id=execution, try_number=try_number),
    )


def step_finished(
    step: StepName,
    execution: N8nExecutionId,
    try_number: int,
    outcome: StepOutcome,
    detail: str,
) -> PendingEvent:
    return PendingEvent(
        WORKFLOW,
        "step_finished",
        f"Workflow step {step.value} finished: {sentence(detail)}",
        StepFinishedData(
            step=step.value,
            n8n_execution_id=execution,
            try_number=try_number,
            outcome=outcome,
            detail=detail,
        ),
    )


def _leg_dispatched(leg: Leg, attempt: int) -> PendingEvent:
    return PendingEvent(
        PLATFORM,
        "leg_dispatched",
        f"The {leg.value} leg was queued for the workflow engine (attempt {attempt}).",
        LegDispatchedData(leg=leg.value, attempt=attempt),
    )


def _what_next(stage: Stage, failure: Failure, resume: ResumeWork | ResumeAct | None) -> str:
    """Before the write step nothing can have been written, so a new run is safe. At the write
    step a new run can make a second ticket, so the advice is to look for this run's ticket
    first. A stop that can be retried says so, because a retry resumes the same approved
    proposal."""
    if failure.retryable:
        return " You can retry."
    return " " + stop_advice(stage is Stage.ACTING, nobody_asked(resume))


def cannot_retry(
    stage: Stage, failure: Failure, resume: ResumeWork | ResumeAct | None = None
) -> str:
    return (
        f"{failure.reason.value} cannot be retried: {sentence(failure.message)} "
        f"{stop_advice(stage is Stage.ACTING, nobody_asked(resume))}"
    )


def nobody_asked(resume: ResumeWork | ResumeAct | None) -> bool:
    """The run stopped as it made changes its count let go on, so no Approver was asked."""
    return isinstance(resume, ResumeAct) and isinstance(resume.proof, ByCount)


def failed_data(
    stage: Stage, failure: Failure, resume: ResumeWork | ResumeAct | None = None
) -> RunFailedData:
    """A stop as its run_failed event records it, which the AI troubleshooter reads. `resume` is
    where a retry carries on, whose proof says whether anybody was asked."""
    return RunFailedData(
        stage=stage.value,
        reason=failure.reason.value,
        retryable=failure.retryable,
        message=failure.message,
        block=failure.block,
        own_error=failure.own_error,
        live_check=failure.live_check,
        nobody_asked=nobody_asked(resume),
    )


def run_failed(
    stage: Stage, failure: Failure, resume: ResumeWork | ResumeAct | None = None
) -> PendingEvent:
    tail = _what_next(stage, failure, resume)
    return PendingEvent(
        PLATFORM,
        "run_failed",
        f"The run failed ({failure.reason.value}): {sentence(failure.message)}{tail}",
        failed_data(stage, failure, resume),
    )


@dataclass(frozen=True)
class Failed:
    run_id: RunId
    stage: Stage
    failure: Failure
    resume: ResumeWork | ResumeAct

    def retry(self, by: Actor, now: datetime) -> Moved[Pending] | Moved[Acting]:
        match self.resume:
            case ResumeWork(attempt):
                pending = Pending(self.run_id, attempt, None, deadline(Pending, now))
                return Moved(pending, _retried(by, Leg.WORK, attempt))
            case ResumeAct(proposal_id, proof, attempt, unread):
                acting = Acting(
                    self.run_id, proposal_id, proof, attempt, None, deadline(Acting, now), unread
                )
                return Moved(acting, _retried(by, Leg.ACT, attempt))

    def retry_in_n8n(self, by: Actor) -> PendingEvent:
        """A retry n8n carries itself, from the block that stopped, on the version that ran. The
        run stays failed until the retry's first call joins it (ENGINE-PLAN 2.3.10)."""
        leg = Leg.ACT if isinstance(self.resume, ResumeAct) else Leg.WORK
        return PendingEvent(
            by,
            "run_retried",
            f"{by.subject} retried the run. n8n picks it up at the block that stopped.",
            RunRetriedData(leg=leg.value, attempt=self.resume.attempt),
        )

    def start_again(self, by: Actor, now: datetime) -> Moved[Pending] | None:
        """A run that stopped before n8n ran any of it starts again with a new start. None when
        it stopped while making changes, which only n8n's retry of its execution may carry on."""
        match self.resume:
            case ResumeWork(attempt):
                pending = Pending(self.run_id, attempt, None, deadline(Pending, now))
                retried = PendingEvent(
                    by,
                    "run_retried",
                    f"{by.subject} retried the run. It starts again in n8n.",
                    RunRetriedData(leg=Leg.WORK.value, attempt=attempt),
                )
                return Moved(pending, (retried,))
            case ResumeAct():
                return None


def _retried(by: Actor, leg: Leg, attempt: int) -> tuple[PendingEvent, ...]:
    retried = PendingEvent(
        by,
        "run_retried",
        f"{by.subject} retried the run. The {leg.value} leg starts again (attempt {attempt}).",
        RunRetriedData(leg=leg.value, attempt=attempt),
    )
    return (retried, _leg_dispatched(leg, attempt))


@dataclass(frozen=True)
class Skipped:
    """A run n8n started while an earlier run of the same workflow waited for a yes. It ends at
    its first call, so the Approvers never see two requests for one change."""

    run_id: RunId
    waiting: RunId


@dataclass(frozen=True)
class Expired:
    """Nobody answered the request before it expired (ADR 0024). Nothing was written."""

    run_id: RunId
    proposal_id: ProposalId
    approval_id: ApprovalId
    unread: tuple[str, ...] = ()


@dataclass(frozen=True)
class Lost:
    """Approved, but the waiting n8n execution could not take the yes (ENGINE-PLAN 2.3.13).
    Nothing was written, and the approved proposal stays on the record."""

    run_id: RunId
    proposal_id: ProposalId
    approval_id: ApprovalId
    unread: tuple[str, ...] = ()
    on_yes: OnYes = "act"

    def carry_on(self, execution: N8nExecutionId, now: datetime) -> Moved[Working]:
        """n8n took a yes to carry on after all: the execution that waited for it calls again."""
        return _carried_on(
            self.run_id,
            self.approval_id,
            execution,
            now,
            "took the approval after all and carries on",
        )

    def taken(self, execution: N8nExecutionId, now: datetime) -> Moved[Acting]:
        """n8n took the yes after all: the execution that waited for it asks to make the
        changes. Our record of the wake was lost, or the wake met the 409 of a resume already
        done."""
        acting = Acting(
            self.run_id,
            self.proposal_id,
            ByApproval(self.approval_id),
            1,
            execution,
            deadline(Acting, now),
            self.unread,
        )
        return Moved(acting, (_resumed(execution, "took the approval after all and carries on"),))


@dataclass(frozen=True)
class Succeeded:
    run_id: RunId
    outcome: Outcome
    written: tuple[WriteDone, ...]
    unread: tuple[str, ...] = ()


@dataclass(frozen=True)
class Rejected:
    run_id: RunId
    proposal_id: ProposalId
    approval_id: ApprovalId
    by: UserId
    step: int
    unread: tuple[str, ...] = ()


@dataclass(frozen=True)
class Acting:
    """Making the run's proposal, under the one proof that lets it."""

    run_id: RunId
    proposal_id: ProposalId
    proof: Proof
    attempt: int
    claimant: N8nExecutionId | None
    deadline_at: datetime
    unread: tuple[str, ...] = ()

    def claim(self, execution: N8nExecutionId) -> Acting:
        return replace(self, claimant=execution)

    def begin_write(self, execution: N8nExecutionId) -> Moved[Acting]:
        return Moved(self.claim(execution), (_step_started(StepName.WRITE_ACTION, execution, 1),))

    def succeed(
        self, execution: N8nExecutionId, written: tuple[WriteDone, ...], detail: str
    ) -> Moved[Succeeded]:
        return Moved(
            Succeeded(self.run_id, Outcome.WRITTEN, written, self.unread),
            (
                *(write_done(w) for w in written),
                step_finished(StepName.WRITE_ACTION, execution, 1, "written", detail),
                _run_written(len(written)),
            ),
        )

    def made(
        self, written: tuple[WriteDone, ...], fresh: tuple[WriteDone, ...]
    ) -> Moved[Succeeded]:
        """Make the approved changes made the last of the run's changes in n8n. It logs only
        what this try made: an earlier try logged its own, and a change another run made first
        is in that run's log."""
        if not written:
            already = PendingEvent(
                PLATFORM,
                "run_succeeded",
                "The run succeeded. Another run had already made its changes.",
                RunSucceededData(outcome=Outcome.NOTHING_TO_WRITE.value),
            )
            return Moved(
                Succeeded(self.run_id, Outcome.NOTHING_TO_WRITE, (), self.unread), (already,)
            )
        return Moved(
            Succeeded(self.run_id, Outcome.WRITTEN, written, self.unread),
            (*(write_done(w) for w in fresh), _run_written(len(written))),
        )

    def fail(self, failure: Failure) -> Moved[Failed]:
        resume = ResumeAct(self.proposal_id, self.proof, self.attempt + 1, self.unread)
        return Moved(
            Failed(self.run_id, Stage.ACTING, failure, resume),
            (run_failed(Stage.ACTING, failure, resume),),
        )


@dataclass(frozen=True)
class AwaitingApproval:
    run_id: RunId
    proposal_id: ProposalId
    approval_id: ApprovalId
    summary: str = ""
    unread: tuple[str, ...] = ()
    on_yes: OnYes = "act"
    """A run saved before DG-ASK reads act."""

    def carry_on(self, execution: N8nExecutionId, now: datetime) -> Moved[Working]:
        """n8n took a yes to carry on: the run works again in the execution that waited, so the
        blocks after the Ask an Approver step run and may call our API."""
        return _carried_on(
            self.run_id, self.approval_id, execution, now, "took the approval and carries on"
        )

    def approve(self, now: datetime) -> Moved[Acting]:
        state = Acting(
            self.run_id,
            self.proposal_id,
            ByApproval(self.approval_id),
            1,
            None,
            deadline(Acting, now),
            self.unread,
        )
        return Moved(state, (_leg_dispatched(Leg.ACT, 1),))

    def woken(self, execution: N8nExecutionId, now: datetime) -> Moved[Acting]:
        """n8n took the yes. The write's deadline starts now, not at the decision, so an n8n
        outage while it waits does not use it up."""
        acting = Acting(
            self.run_id,
            self.proposal_id,
            ByApproval(self.approval_id),
            1,
            execution,
            deadline(Acting, now),
            self.unread,
        )
        return Moved(acting, (_resumed(execution, "took the approval and carries on"),))

    def lose(self, why: str) -> Moved[Lost]:
        lost = PendingEvent(
            PLATFORM,
            "run_lost",
            f"Approved, but n8n lost the run, because {sentence(why)} Nothing was written.",
            RunLostData(approval_id=self.approval_id, why=why),
        )
        lost_run = Lost(self.run_id, self.proposal_id, self.approval_id, self.unread, self.on_yes)
        return Moved(lost_run, (lost,))

    def expire(self) -> Moved[Expired]:
        expired = PendingEvent(
            PLATFORM, "run_expired", NO_ANSWER, RunExpiredData(approval_id=self.approval_id)
        )
        return Moved(
            Expired(self.run_id, self.proposal_id, self.approval_id, self.unread), (expired,)
        )

    def stop_for_update(self) -> Moved[Failed]:
        """An update ended the shared run workflow it waited in (ENGINE-PLAN E11). Nothing was
        written, and its request ends closed, so a late yes is refused."""
        failure = Failure(FailureReason.STOPPED_BY_UPDATE, STOPPED_BEFORE_WRITING, retryable=False)
        failed = Failed(self.run_id, Stage.PROPOSED, failure, ResumeWork(1))
        return Moved(failed, (run_failed(Stage.PROPOSED, failure),))

    def cancel(self) -> Moved[Expired]:
        """Its workflow was deleted before anyone answered (ENGINE-PLAN D7). Nothing was
        written, and the request ends cancelled."""
        cancelled = PendingEvent(
            PLATFORM,
            "run_expired",
            DELETED_BEFORE_AN_ANSWER,
            RunExpiredData(approval_id=self.approval_id),
        )
        return Moved(
            Expired(self.run_id, self.proposal_id, self.approval_id, self.unread), (cancelled,)
        )

    def reject(
        self, by: UserId, by_display: str, step: int, reason: str | None = None
    ) -> Moved[Rejected]:
        """by_display names the decliner as the summary starts, "Alice, acting as Bob," while
        Alice acts as Bob."""
        because = f" Reason: {sentence(reason)}" if reason else ""
        rejected = PendingEvent(
            PLATFORM,
            "run_rejected",
            f"{by_display} declined the request. Nothing was written.{because}",
            RunRejectedData(by=by, step=step, reason=reason),
        )
        return Moved(
            Rejected(self.run_id, self.proposal_id, self.approval_id, by, step, self.unread),
            (rejected,),
        )


@dataclass(frozen=True)
class Proposed:
    run_id: RunId
    proposal_id: ProposalId
    execution: N8nExecutionId
    attempt: int
    deadline_at: datetime
    # The agents' summary, for the approval message. Runs saved before it existed load with "".
    summary: str = ""
    # The software a check couldn't read, by name, for the approval's Not checked. Runs saved
    # before it existed load with none.
    unread: tuple[str, ...] = ()

    def open_approval(
        self, approval_id: ApprovalId, steps: list[ApprovalStepView], link: str
    ) -> Moved[AwaitingApproval]:
        requested = _approval_requested(approval_id, steps, link)
        return Moved(
            AwaitingApproval(self.run_id, self.proposal_id, approval_id, self.summary, self.unread),
            (
                _step_started(StepName.ASK_APPROVAL, self.execution, 1),
                requested,
                step_finished(
                    StepName.ASK_APPROVAL,
                    self.execution,
                    1,
                    "approval_opened",
                    f"Approval {approval_id} opened",
                ),
            ),
        )

    def stop_for_test(self) -> Moved[Succeeded]:
        """A test run of a draft ends at the approval gate. Nobody is asked for a yes, so the
        write can never be made (ADR 0044)."""
        return Moved(
            Succeeded(self.run_id, Outcome.TEST_PASSED, (), self.unread),
            (
                _step_started(StepName.ASK_APPROVAL, self.execution, 1),
                step_finished(
                    StepName.ASK_APPROVAL,
                    self.execution,
                    1,
                    "test_passed",
                    "A check of a draft asks nobody for approval",
                ),
                _test_passed(),
            ),
        )

    def fail(self, failure: Failure) -> Moved[Failed]:
        return Moved(
            Failed(self.run_id, Stage.PROPOSED, failure, ResumeWork(self.attempt + 1)),
            (run_failed(Stage.PROPOSED, failure),),
        )


@dataclass(frozen=True)
class Working:
    run_id: RunId
    execution: N8nExecutionId
    attempt: int
    try_number: int
    deadline_at: datetime
    callback_expires_at: datetime
    passed: ByApproval | ByCount | None = None
    """What let it past an Ask an Approver step with nothing proposed: a yes to carry on
    (DG-ASK), or a count nobody had to be asked at. A write of ours after it with nothing still
    to make makes nothing."""

    @property
    def task_id(self) -> TaskId:
        return TaskId(f"{self.run_id}/work/{self.attempt}")

    def touch(self, now: datetime) -> Working:
        """A run n8n carries stays alive while its nodes keep calling."""
        return replace(self, deadline_at=deadline(Working, now))

    def retry_step(self) -> Moved[Working]:
        next_try = self.try_number + 1
        retried = PendingEvent(
            WORKFLOW,
            "step_retried",
            f"Workflow step run_agents is trying again (try {next_try}, n8n execution "
            f"{self.execution}).",
            StepRetriedData(
                step=StepName.RUN_AGENTS.value,
                n8n_execution_id=self.execution,
                try_number=next_try,
            ),
        )
        return Moved(replace(self, try_number=next_try), (retried,))

    def propose(
        self,
        proposal_id: ProposalId,
        digest: Digest,
        lines: tuple[ActionLine, ...],
        proposer: Actor,
        summary: str,
        now: datetime,
        unread: tuple[str, ...] = (),
    ) -> Moved[Proposed]:
        count = len(lines)
        proposed = PendingEvent(
            proposer,
            "write_action_proposed",
            f"The agents proposed {count} write action{'' if count == 1 else 's'}: "
            + "; ".join(line.line for line in lines)
            + ".",
            WriteActionProposedData(proposal_id=proposal_id, digest=digest, actions=list(lines)),
        )
        return Moved(
            Proposed(
                self.run_id,
                proposal_id,
                self.execution,
                self.attempt,
                deadline(Proposed, now),
                summary,
                unread,
            ),
            (
                proposed,
                step_finished(
                    StepName.RUN_AGENTS, self.execution, self.try_number, "proposed", summary
                ),
            ),
        )

    def ask(
        self,
        proposal: tuple[ProposalId, Digest, tuple[ActionLine, ...]],
        approval_id: ApprovalId,
        steps: list[ApprovalStepView],
        link: str,
        summary: str,
        left_out: tuple[str, ...] = (),
        unread: tuple[str, ...] = (),
        on_yes: OnYes = "act",
    ) -> Moved[AwaitingApproval]:
        """Ask for a yes in n8n: the run's proposal is what its blocks proposed, less what was
        already made. The Approver also sees what the run could not read. A step with nothing
        proposed asks before the steps after it, and proposes nothing."""
        requested = _approval_requested(approval_id, steps, link)
        waiting = AwaitingApproval(self.run_id, proposal[0], approval_id, summary, unread, on_yes)
        if not proposal[2]:
            return Moved(waiting, (requested,))
        return Moved(waiting, (_workflow_proposed(*proposal, left_out), requested))

    def stop_at_gate(
        self,
        proposal: tuple[ProposalId, Digest, tuple[ActionLine, ...]],
        left_out: tuple[str, ...] = (),
        unread: tuple[str, ...] = (),
    ) -> Moved[Succeeded]:
        """A test run shows what it would ask, asks nobody and writes nothing."""
        passed = Succeeded(self.run_id, Outcome.TEST_PASSED, (), unread)
        if not proposal[2]:
            return Moved(passed, (_test_passed(),))
        return Moved(passed, (_workflow_proposed(*proposal, left_out), _test_passed()))

    def would_make(
        self,
        proposal: tuple[ProposalId, Digest, tuple[ActionLine, ...]],
        left_out: tuple[str, ...] = (),
        unread: tuple[str, ...] = (),
    ) -> Moved[Succeeded]:
        """A test run that reaches a write with no Ask an Approver step before it ends there,
        passed, and says what it would make. Nothing was written (spike DG-S2)."""
        count = len(proposal[2])
        passed = PendingEvent(
            PLATFORM,
            "run_succeeded",
            would_make_words(count),
            RunSucceededData(outcome=Outcome.TEST_PASSED.value),
        )
        return Moved(
            Succeeded(self.run_id, Outcome.TEST_PASSED, (), unread),
            (_workflow_proposed(*proposal, left_out), passed),
        )

    def act_as_deployed(
        self,
        proposal: tuple[ProposalId, Digest, tuple[ActionLine, ...]],
        deployed_by: UserId,
        now: datetime,
        left_out: tuple[str, ...] = (),
    ) -> Moved[Acting]:
        """A write with no Ask an Approver step before it, in a run of a deployed version, makes
        the run's proposal now and makes it under that version's deploy (ADR 0061)."""
        acting = Acting(
            self.run_id,
            proposal[0],
            ByDeploy(deployed_by),
            1,
            self.execution,
            deadline(Acting, now),
        )
        said = NO_APPROVAL_ON_THIS_RUN.format(who=deployed_by)
        return Moved(acting, (_workflow_proposed(*proposal, (*left_out, said)),))

    def go_on_unasked(
        self,
        proposal: tuple[ProposalId, Digest, tuple[ActionLine, ...]],
        count: NobodyAsked,
        now: datetime,
        left_out: tuple[str, ...] = (),
        unread: tuple[str, ...] = (),
    ) -> Moved[Working] | Moved[Acting]:
        """An Ask an Approver step at or under its number asks nobody, and the run goes on in the
        same execution. It makes exactly the changes it proposed up to the step, if it proposed
        any, so one proposed later is refused, as after a yes."""
        passed, said = ByCount(count.id), _not_asked(count)
        if not proposal[2]:
            return Moved(replace(self, passed=passed), (said,))
        acting = Acting(
            self.run_id, proposal[0], passed, 1, self.execution, deadline(Acting, now), unread
        )
        return Moved(acting, (_workflow_proposed(*proposal, left_out), said))

    def skip(self, waiting: RunId) -> Moved[Skipped]:
        """Another run of the workflow already waits for a yes (ADR 0026)."""
        return Moved(Skipped(self.run_id, waiting), (run_skipped(waiting),))

    def ran_to_its_end(self, changed: tuple[str, ...] | None) -> Moved[Succeeded]:
        """n8n ran the execution to its end and asked for no yes. With none of n8n's own blocks
        that could change or send something run, the run had nothing to change. With some run,
        or nobody able to tell which ran (None), they may have changed data in another system,
        where the platform sees no write, so the run never reads that nothing was written (walk
        7, W9a open point 5)."""
        if changed == ():
            return self.nothing_to_change()
        blocks = None if changed is None else list(changed)
        succeeded = PendingEvent(
            PLATFORM,
            "run_succeeded",
            f"The run succeeded. {may_have_changed(changed)}",
            RunSucceededData(outcome=Outcome.MAY_HAVE_CHANGED.value, blocks=blocks),
        )
        return Moved(Succeeded(self.run_id, Outcome.MAY_HAVE_CHANGED, ()), (succeeded,))

    def nothing_to_change(self, left_out: tuple[str, ...] = ()) -> Moved[Succeeded]:
        succeeded = PendingEvent(
            PLATFORM,
            "run_succeeded",
            " ".join(("The run succeeded. There was nothing to change.", *left_out)),
            RunSucceededData(outcome=Outcome.NOTHING_TO_WRITE.value),
        )
        return Moved(Succeeded(self.run_id, Outcome.NOTHING_TO_WRITE, ()), (succeeded,))

    def finish_with_nothing_to_write(self, summary: str) -> Moved[Succeeded]:
        succeeded = PendingEvent(
            PLATFORM,
            "run_succeeded",
            f"The run succeeded. There was nothing to write: {sentence(summary)}",
            RunSucceededData(outcome=Outcome.NOTHING_TO_WRITE.value),
        )
        return Moved(
            Succeeded(self.run_id, Outcome.NOTHING_TO_WRITE, ()),
            (
                step_finished(
                    StepName.RUN_AGENTS,
                    self.execution,
                    self.try_number,
                    "nothing_to_write",
                    summary,
                ),
                succeeded,
            ),
        )

    def fail(self, failure: Failure) -> Moved[Failed]:
        return Moved(
            Failed(self.run_id, Stage.WORKING, failure, ResumeWork(self.attempt + 1)),
            (run_failed(Stage.WORKING, failure),),
        )


@dataclass(frozen=True)
class Pending:
    run_id: RunId
    attempt: int
    claimant: N8nExecutionId | None
    deadline_at: datetime

    def claim(self, execution: N8nExecutionId) -> Pending:
        return replace(self, claimant=execution)

    def link(self, execution: N8nExecutionId, mode: str, now: datetime) -> Moved[Working]:
        working = working_on(self.run_id, execution, self.attempt, now)
        return Moved(working, (execution_linked(execution, mode),))

    def skip(self, execution: N8nExecutionId, mode: str, waiting: RunId) -> Moved[Skipped]:
        return Moved(
            Skipped(self.run_id, waiting), (execution_linked(execution, mode), run_skipped(waiting))
        )

    def passed_test(self) -> Moved[Succeeded]:
        """A test run n8n ran to its end before any block called: it reached no yes and wrote
        nothing, so its words name no approval step."""
        return Moved(Succeeded(self.run_id, Outcome.TEST_PASSED, ()), (_test_passed(TESTED),))

    def begin_work(self, execution: N8nExecutionId, now: datetime) -> Moved[Working]:
        working = Working(
            self.run_id,
            execution,
            self.attempt,
            1,
            deadline(Working, now),
            now + CALLBACK_LIFETIME,
        )
        return Moved(working, (_step_started(StepName.RUN_AGENTS, execution, 1),))

    def fail(self, failure: Failure) -> Moved[Failed]:
        return Moved(
            Failed(self.run_id, Stage.PENDING, failure, ResumeWork(self.attempt + 1)),
            (run_failed(Stage.PENDING, failure),),
        )


type RunState = (
    Pending
    | Working
    | Proposed
    | AwaitingApproval
    | Acting
    | Succeeded
    | Rejected
    | Failed
    | Skipped
    | Expired
    | Lost
)
type ActiveState = Pending | Working | Proposed | Acting


def unread_in(state: RunState) -> tuple[str, ...]:
    """The software the run's check couldn't read. It is kept from the proposal to the run's end,
    so a decided request still says what its Approver was told."""
    match state:
        case (
            Proposed(unread=unread)
            | AwaitingApproval(unread=unread)
            | Acting(unread=unread)
            | Rejected(unread=unread)
            | Expired(unread=unread)
            | Lost(unread=unread)
            | Succeeded(unread=unread)
            | Failed(resume=ResumeAct(unread=unread))
        ):
            return unread
        case _:
            return ()


STATE_NAMES: Mapping[type[RunState], RunStateName] = {
    Pending: "pending",
    Working: "working",
    Proposed: "proposed",
    AwaitingApproval: "awaiting_approval",
    Acting: "acting",
    Succeeded: "succeeded",
    Rejected: "rejected",
    Failed: "failed",
    Skipped: "skipped",
    Expired: "expired",
    Lost: "lost",
}


def state_name(state: RunState) -> RunStateName:
    return STATE_NAMES[type(state)]


CALLBACK_LIFETIME = timedelta(hours=2)

DEADLINES: Mapping[type[ActiveState], timedelta] = {
    Pending: timedelta(minutes=4),
    Working: timedelta(minutes=8),
    Proposed: timedelta(minutes=3),
    Acting: timedelta(minutes=8),
}


def deadline(state: type[ActiveState], now: datetime) -> datetime:
    return now + DEADLINES[state]


def fail(state: ActiveState, failure: Failure) -> Moved[Failed]:
    return state.fail(failure)


def stop_for_update(state: ActiveState) -> Moved[Failed]:
    """An update ended the shared run workflow it ran in (ENGINE-PLAN E11). Only a run already
    making its changes may have written some of them."""
    words = STOPPED_WHILE_WRITING if isinstance(state, Acting) else STOPPED_BEFORE_WRITING
    return state.fail(Failure(FailureReason.STOPPED_BY_UPDATE, words, retryable=False))


def run_created(
    use_case_id: str,
    use_case_version: int,
    use_case_name: str,
    by: Actor,
    trigger: Trigger = "person",
) -> PendingEvent:
    summary = (
        f"{by.subject} started a run of the {use_case_name}."
        if trigger == "person"
        else f"{by.display}’s schedule started a check of the {use_case_name}."
    )
    return PendingEvent(
        by,
        "run_created",
        summary,
        RunCreatedData(
            use_case_id=use_case_id,
            use_case_version=use_case_version,
            started_by=UserId(by.id),
            trigger=trigger,
        ),
    )


def created_events(
    use_case_id: str,
    use_case_version: int,
    use_case_name: str,
    by: Actor,
    attempt: int,
    trigger: Trigger = "person",
) -> tuple[PendingEvent, ...]:
    created = run_created(use_case_id, use_case_version, use_case_name, by, trigger)
    return (created, _leg_dispatched(Leg.WORK, attempt))


def execution_linked(execution: N8nExecutionId, mode: str) -> PendingEvent:
    return PendingEvent(
        WORKFLOW,
        "execution_linked",
        f"n8n execution {execution} is carrying the run ({mode}).",
        ExecutionLinkedData(execution_id=execution, mode=mode),
    )


def key_renewed(system: str, by: str, at: datetime, zone: ZoneInfo) -> PendingEvent:
    """A system the run's version uses had its key renewed after that version was deployed,
    which pauses nothing (ADR 0061, section 4)."""
    shown = at.astimezone(zone)
    return PendingEvent(
        PLATFORM,
        "key_renewed",
        f"{system}’s key was renewed by {by} on {shown.day} {shown:%b}, {shown:%H:%M}, after "
        "this version was deployed.",
        KeyRenewedData(system=system, by=by, at=at),
    )


def teams_address_renewed(by: str, at: datetime, zone: ZoneInfo) -> PendingEvent:
    """The Tell flow's address was renewed after the run's version was deployed, which pauses
    nothing (ADR 0063, section 5)."""
    shown = at.astimezone(zone)
    return PendingEvent(
        PLATFORM,
        "key_renewed",
        f"The Teams address was renewed by {by} on {shown.day} {shown:%b}, {shown:%H:%M}, after "
        "this version was deployed.",
        KeyRenewedData(system="Teams", by=by, at=at),
    )


def _approval_requested(
    approval_id: ApprovalId, steps: list[ApprovalStepView], link: str
) -> PendingEvent:
    return PendingEvent(
        PLATFORM,
        "approval_requested",
        f"Approval requested. Waiting for the {steps[0].label}.",
        ApprovalRequestedData(approval_id=approval_id, steps=steps, link=link),
    )


def _not_asked(count: NobodyAsked) -> PendingEvent:
    """One line for each count: the same call in the same execution finds its line there already,
    and a new try of the run has a count of its own."""
    counted = count.counted
    return PendingEvent(
        PLATFORM,
        "not_asked",
        f"Nobody was asked. {counted.words}, and it asks above {counted.above}.",
        NotAskedData(step=count.step, records=counted.records, number=counted.above),
        dedupe_key=f"not_asked:{count.id}",
    )


def records_words(records: int) -> str:
    return "1 record" if records == 1 else f"{records} records"


def _workflow_proposed(
    proposal_id: ProposalId,
    digest: Digest,
    lines: tuple[ActionLine, ...],
    left_out: tuple[str, ...] = (),
) -> PendingEvent:
    count = len(lines)
    proposed = (
        f"The workflow proposed {count} change{'' if count == 1 else 's'}: "
        + "; ".join(line.line for line in lines)
        + "."
    )
    return PendingEvent(
        WORKFLOW,
        "write_action_proposed",
        " ".join((proposed, *left_out)),
        WriteActionProposedData(proposal_id=proposal_id, digest=digest, actions=list(lines)),
    )


def would_make_words(count: int) -> str:
    return (
        f"Check passed. It would make {count} change{'' if count == 1 else 's'}. "
        "Nothing was written."
    )


def _test_passed(words: str = TEST_PASSED) -> PendingEvent:
    return PendingEvent(
        PLATFORM, "run_succeeded", words, RunSucceededData(outcome=Outcome.TEST_PASSED.value)
    )


def run_skipped(waiting: RunId) -> PendingEvent:
    return PendingEvent(PLATFORM, "run_skipped", SKIPPED, RunSkippedData(waiting_run_id=waiting))


def working_on(run_id: RunId, execution: N8nExecutionId, attempt: int, now: datetime) -> Working:
    return Working(run_id, execution, attempt, 1, deadline(Working, now), now + CALLBACK_LIFETIME)


def linked_events(
    created: PendingEvent, execution: N8nExecutionId, mode: str
) -> tuple[PendingEvent, ...]:
    """A run n8n started itself: on a schedule, or by hand in the editor."""
    return (created, execution_linked(execution, mode))


def skipped_events(
    created: PendingEvent, execution: N8nExecutionId, mode: str, waiting: RunId
) -> tuple[PendingEvent, ...]:
    return (*linked_events(created, execution, mode), run_skipped(waiting))


PLANNER = agent_actor("planner", "Planner")


class Caller(Enum):
    UNCLAIMED = "unclaimed"
    CLAIMANT = "claimant"
    OTHER = "other"


def caller_of(state: RunState, execution: N8nExecutionId) -> Caller:
    match state:
        case Pending(claimant=None) | Acting(claimant=None):
            return Caller.UNCLAIMED
        case Pending(claimant=holder) | Acting(claimant=holder):
            return Caller.CLAIMANT if holder == execution else Caller.OTHER
        case Working(execution=holder) | Proposed(execution=holder):
            return Caller.CLAIMANT if holder == execution else Caller.OTHER
        case (
            AwaitingApproval()
            | Succeeded()
            | Rejected()
            | Failed()
            | Skipped()
            | Expired()
            | Lost()
        ):
            return Caller.OTHER


def holder_of(state: RunState) -> N8nExecutionId | None:
    match state:
        case Pending(claimant=holder) | Acting(claimant=holder):
            return holder
        case Working(execution=holder) | Proposed(execution=holder):
            return holder
        case (
            AwaitingApproval()
            | Succeeded()
            | Rejected()
            | Failed()
            | Skipped()
            | Expired()
            | Lost()
        ):
            return None


@dataclass(frozen=True)
class Begin:
    pass


@dataclass(frozen=True)
class Replay:
    proceed: bool


@dataclass(frozen=True)
class Supersede:
    holder: N8nExecutionId


@dataclass(frozen=True)
class Refuse:
    fails_run: bool


type Verdict = Begin | Replay | Supersede | Refuse


class RowVerdict(Enum):
    BEGIN = "begin"
    REPLAY_TRUE = "replay proceed"
    REPLAY_FALSE = "replay stop"
    SUPERSEDE = "supersede"
    REFUSE = "refuse"


ANY_CALLER = frozenset(Caller)
CLAIM_OR_UNCLAIMED = frozenset({Caller.UNCLAIMED, Caller.CLAIMANT})
CLAIMANT = frozenset({Caller.CLAIMANT})
OTHER = frozenset({Caller.OTHER})


def _written(state: RunState) -> bool:
    return isinstance(state, Succeeded) and state.outcome is Outcome.WRITTEN


def _not_written(state: RunState) -> bool:
    return not _written(state)


@dataclass(frozen=True)
class RefereeRow:
    steps: frozenset[StepName]
    states: tuple[type[RunState], ...]
    callers: frozenset[Caller]
    verdict: RowVerdict
    only_if: Callable[[RunState], bool] = lambda _: True

    def matches(self, state: RunState, step: StepName, caller: Caller) -> bool:
        return (
            step in self.steps
            and isinstance(state, self.states)
            and caller in self.callers
            and self.only_if(state)
        )


RUN_AGENTS = frozenset({StepName.RUN_AGENTS})
ASK_APPROVAL = frozenset({StepName.ASK_APPROVAL})
WRITE_ACTION = frozenset({StepName.WRITE_ACTION})

REFEREE_TABLE: tuple[RefereeRow, ...] = (
    RefereeRow(
        frozenset(StepName),
        (Failed, Rejected, Skipped, Expired, Lost),
        ANY_CALLER,
        RowVerdict.REPLAY_FALSE,
    ),
    RefereeRow(RUN_AGENTS, (Pending,), CLAIM_OR_UNCLAIMED, RowVerdict.BEGIN),
    RefereeRow(RUN_AGENTS, (Pending,), OTHER, RowVerdict.SUPERSEDE),
    RefereeRow(RUN_AGENTS, (Working,), CLAIMANT, RowVerdict.BEGIN),
    RefereeRow(RUN_AGENTS, (Proposed,), CLAIMANT, RowVerdict.REPLAY_TRUE),
    RefereeRow(
        RUN_AGENTS | ASK_APPROVAL,
        (Working, Proposed),
        OTHER,
        RowVerdict.SUPERSEDE,
    ),
    RefereeRow(
        RUN_AGENTS,
        (AwaitingApproval, Acting, Succeeded),
        ANY_CALLER,
        RowVerdict.REPLAY_FALSE,
    ),
    RefereeRow(ASK_APPROVAL, (Proposed,), CLAIMANT, RowVerdict.BEGIN),
    RefereeRow(
        ASK_APPROVAL,
        (AwaitingApproval, Acting, Succeeded),
        ANY_CALLER,
        RowVerdict.REPLAY_FALSE,
    ),
    RefereeRow(ASK_APPROVAL, (Pending, Working), ANY_CALLER, RowVerdict.REFUSE),
    RefereeRow(WRITE_ACTION, (Acting,), CLAIM_OR_UNCLAIMED, RowVerdict.BEGIN),
    RefereeRow(WRITE_ACTION, (Acting,), OTHER, RowVerdict.SUPERSEDE),
    RefereeRow(
        WRITE_ACTION,
        (Succeeded,),
        ANY_CALLER,
        RowVerdict.REPLAY_FALSE,
        _written,
    ),
    RefereeRow(
        WRITE_ACTION,
        (Pending, Working, Proposed, AwaitingApproval, Succeeded),
        ANY_CALLER,
        RowVerdict.REFUSE,
        _not_written,
    ),
)


def _first_matching_row(state: RunState, step: StepName, caller: Caller) -> RefereeRow:
    for row in REFEREE_TABLE:
        if row.matches(state, step, caller):
            return row
    raise AssertionError(f"the referee table has no row for {step} in {type(state).__name__}")


def referee(state: RunState, step: StepName, execution: N8nExecutionId) -> Verdict:
    caller = caller_of(state, execution)
    row = _first_matching_row(state, step, caller)
    match row.verdict:
        case RowVerdict.BEGIN:
            return Begin()
        case RowVerdict.REPLAY_TRUE:
            return Replay(True)
        case RowVerdict.REPLAY_FALSE:
            return Replay(False)
        case RowVerdict.SUPERSEDE:
            holder = holder_of(state)
            assert holder is not None
            return Supersede(holder)
        case RowVerdict.REFUSE:
            return Refuse(fails_run=caller is Caller.CLAIMANT)
