from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, TypeAdapter

from platform_api.key_shapes import keys_hidden
from platform_api.monitoring.agent_events import (
    AgentFailedData,
    AgentJoinedData,
    AgentMessageData,
    AgentStepFinishedData,
    AgentStepStartedData,
)
from platform_api.monitoring.fix_events import (
    FixDecidedData,
    FixHandedBackData,
    FixHandoffData,
    FixProposedData,
    FixRoundData,
    FixStartedData,
    FixTriedData,
)
from platform_api.shared import ApprovalId, Principal, ProposalId, RunId, UserId, acting_name
from platform_api.wire import (
    ApprovalStepView,
    ApproverRef,
    FailureReason,
    FailureStage,
    Leg,
    LiveCheckStop,
    OwnError,
    RunOutcome,
    StepName,
    StepOutcome,
    Trigger,
    WireModel,
)

type ActorKind = Literal["user", "platform", "workflow", "agent", "safety_checker"]
type DeniedReason = Literal[
    "run_mismatch",
    "not_approved",
    "invalid_decisions",
    "digest_mismatch",
    "unregistered_action",
    "target_changed",
    "out_of_order",
    "expired",
    "test_run",
    "not_deployed",
]
type WireVerdict = Literal["approve", "decline"]
type ToldStatus = Literal[
    "sent",
    "not_confirmed",
    "would_have_sent",
    "nothing_to_report",
    "not_set_up",
    "posted_in_practice",
]


class RealActor(WireModel):
    """The person really signed in, while an Admin acts as the actor on a test environment."""

    id: UserId
    display: str


class Actor(WireModel):
    kind: ActorKind
    id: str
    display: str
    real: RealActor | None = Field(
        default=None,
        description="The person really signed in, while they acted as this person on a test "
        "environment (ADR 0069, section 5). Null otherwise. The summary then names both, as "
        '"Alice, acting as Carol, ...".',
    )

    @property
    def subject(self) -> str:
        """Who did it, as a summary starts: "Alice, acting as Carol," while acting."""
        real = None if self.real is None else self.real.display
        return acting_name(self.display, real) + ("" if real is None else ",")


class ActionLine(WireModel):
    connector: str
    operation: str
    line: str


class RunCreatedData(WireModel):
    use_case_id: str
    use_case_version: int
    started_by: UserId
    trigger: Trigger = "person"


class LegDispatchedData(WireModel):
    leg: Leg
    attempt: int


class StepStartedData(WireModel):
    step: StepName
    n8n_execution_id: str
    try_number: int


class StepFinishedData(WireModel):
    step: StepName
    n8n_execution_id: str
    try_number: int
    outcome: StepOutcome
    detail: str


class StepRetriedData(WireModel):
    step: StepName
    n8n_execution_id: str
    try_number: int


class WriteActionProposedData(WireModel):
    proposal_id: ProposalId
    digest: str
    actions: list[ActionLine]


class ApprovalRequestedData(WireModel):
    approval_id: ApprovalId
    steps: list[ApprovalStepView]
    link: str


class ApprovalAnnouncedData(WireModel):
    approval_id: ApprovalId
    channel: str
    link: str
    sent_to: list[list[ApproverRef]] = Field(
        default_factory=list[list[ApproverRef]],
        description="Who may decide each step, in step order, as the request's steps named them "
        "when it was posted. Events from before names have none.",
    )
    sent_at: datetime | None = Field(
        default=None, description="When it was posted. Events from before have none."
    )


class ApprovalAnnounceFailedData(WireModel):
    unconfirmed: bool = False
    approval_id: ApprovalId
    channel: str
    message: str


class ApprovalRemindedData(WireModel):
    approval_id: ApprovalId
    step: int
    channel: str
    link: str
    sent_to: list[ApproverRef] = Field(
        description="Who it named: everyone who could decide the step as it went."
    )


class ApprovalAdminsToldData(WireModel):
    approval_id: ApprovalId
    step: int
    channel: str
    link: str
    admins: list[ApproverRef]


class ApprovalReminderFailedData(WireModel):
    approval_id: ApprovalId
    step: int
    channel: str
    message: str


class ApprovalOutcomeNotPostedData(WireModel):
    approval_id: ApprovalId
    channel: str


class ApprovalDecidedData(WireModel):
    approval_id: ApprovalId
    step: int
    verdict: WireVerdict
    by: UserId
    digest: str | None = None


class WriteActionDeniedData(WireModel):
    reason: DeniedReason
    detail: str


class WriteActionDoneData(WireModel):
    connector: str
    operation: str
    external_reference: str
    approved_by: list[UserId]
    url: str | None = None
    """Where people open it: a Jira ticket's browse address, or a path in the Portal for the
    practice Jira. Events from before links have none (ADR 0035)."""
    deployed_by: UserId | None = None
    """Who deployed the version that made it with no approval on this run (ADR 0061). None when
    an Approver approved it on this run, and for events from before."""


class RunSucceededData(WireModel):
    outcome: RunOutcome
    blocks: list[str] | None = Field(
        default=None,
        description="For may_have_changed, n8n's own blocks that could change or send something, "
        "which the run ran, by their names in n8n. Null when the platform can't tell which ran, "
        "for every other outcome, and on runs from before.",
    )


class RunRejectedData(WireModel):
    by: UserId
    step: int
    reason: str | None = Field(
        default=None, description="Why the Approver declined, when they gave a reason."
    )


StopWords = Annotated[str, AfterValidator(keys_hidden)]
"""Hidden as an event is read too: a run that stopped before 17 Dec 2026 may hold a key."""


class RunFailedData(WireModel):
    stage: FailureStage
    reason: FailureReason
    retryable: bool
    message: StopWords
    block: str | None = Field(
        default=None,
        description="The block the run stopped at, by its name in n8n: the block whose call the "
        "platform refused, or the one n8n says failed. Null when no block is known, such as when "
        "n8n never took the start, and on runs from before.",
    )
    live_check: LiveCheckStop | None = Field(
        default=None,
        description="What the live check found when it stopped the run (reason LiveCheck): a "
        "write that no longer fits, a key the system refused, or no answer. Null for any other "
        "stop, and on runs from before.",
    )
    own_error: OwnError | None = Field(
        default=None,
        description="Where n8n says the block stopped on its own error: in its code, or in one "
        "of its settings, an expression in one included. Then the cause is inside the workflow "
        "(ADR 0055, section 1), whether or not a retry may go. Null for any other stop, such as "
        "an answer from where the block called, and on runs from before.",
    )
    nobody_asked: bool = Field(
        default=False,
        description="The run was making a change that no Approver was asked about, as it was at "
        "or under its Ask an Approver step's number of records (ADR 0070, section 5). So no "
        "words about this stop name an approval.",
    )


class RunRetriedData(WireModel):
    leg: Leg
    attempt: int


class ExecutionLinkedData(WireModel):
    execution_id: str
    mode: str = Field(description="How n8n says the execution started, such as trigger or retry.")


class KeyRenewedData(WireModel):
    system: str = Field(description="As the version's deploy record names it.")
    by: str = Field(description="Who renewed the system's key last, by name.")
    at: datetime = Field(description="When that renewal was saved.")


class LiveCheckAskedData(WireModel):
    systems: list[str] = Field(
        description="The systems the live check asked at the run's start, such as Jira, "
        "as the account that makes each write (ADR 0067, section 5)."
    )


class LiveCheckStoppedData(WireModel):
    result: LiveCheckStop = Field(
        description="Why the live check stopped the run before any block of the workflow ran: "
        "a write that doesn't fit, a key the system refused, or a system that didn't answer."
    )
    words: str = Field(description="The check's own line, as the run's stop says it.")
    fields: list[str] = Field(
        default_factory=list[str],
        description="The required fields the write doesn't send, by the names Jira's create "
        "metadata gave them, each capped. Empty when the stop isn't about a field.",
    )


class RunSkippedData(WireModel):
    waiting_run_id: RunId = Field(
        description="The earlier run of the same workflow that is still waiting for approval."
    )


class RunExpiredData(WireModel):
    approval_id: ApprovalId = Field(description="The request that nobody answered in time.")


class ExecutionResumedData(WireModel):
    execution_id: str = Field(description="The waiting n8n execution that took the approval.")


class RunLostData(WireModel):
    approval_id: ApprovalId
    why: str = Field(description="Why n8n could not take the approval, in plain words.")


class SupportReportedData(WireModel):
    request_id: str
    reported_by: UserId


class ToldData(WireModel):
    block: str = Field(description="The Tell block, by its name in the workflow.")
    status: ToldStatus = Field(
        description="sent, or not_confirmed when Teams' answer didn't say. Nothing was "
        "sent otherwise: would_have_sent in a check, nothing_to_report, or not_set_up when the "
        "Teams isn't connected, so the practice copy kept the notice. posted_in_practice when the "
        "practice Teams copy shows the card, and nothing reached the real Teams."
    )
    line: str = Field(description="What the block did, in plain words.")


class ReadItem(WireModel):
    key: str = Field(description="The item's own id, such as a ticket key.")
    title: str = Field(default="", description="Its title, when it has one.")


class ReadData(WireModel):
    block: str = Field(description="The Read block, by its name in the workflow.")
    found: int = Field(description="How many items it passed on.")
    line: str = Field(description="What it found, in plain words.")
    items: list[ReadItem] = Field(
        default_factory=list[ReadItem],
        description="The first items it passed on, by key and title, so the run page can list "
        "what was found. Never more than the cap, and empty on a run from before this field.",
    )


class NotAskedData(WireModel):
    step: str = Field(description="The Ask an Approver step, by its name in the workflow.")
    records: int = Field(
        description="How many records the run held, with its earlier such steps and tries."
    )
    number: int = Field(description="The step asks above this many records.")


class _Envelope(WireModel):
    run_id: RunId
    seq: int = Field(ge=1)
    ts: datetime
    actor: Actor
    summary: str


class RunCreated(_Envelope):
    kind: Literal["run_created"] = "run_created"
    data: RunCreatedData


class LegDispatched(_Envelope):
    kind: Literal["leg_dispatched"] = "leg_dispatched"
    data: LegDispatchedData


class StepStarted(_Envelope):
    kind: Literal["step_started"] = "step_started"
    data: StepStartedData


class StepFinished(_Envelope):
    kind: Literal["step_finished"] = "step_finished"
    data: StepFinishedData


class StepRetried(_Envelope):
    kind: Literal["step_retried"] = "step_retried"
    data: StepRetriedData


class AgentJoined(_Envelope):
    kind: Literal["agent_joined"] = "agent_joined"
    data: AgentJoinedData


class AgentStepStarted(_Envelope):
    kind: Literal["agent_step_started"] = "agent_step_started"
    data: AgentStepStartedData


class AgentStepFinished(_Envelope):
    kind: Literal["agent_step_finished"] = "agent_step_finished"
    data: AgentStepFinishedData


class AgentFailed(_Envelope):
    kind: Literal["agent_failed"] = "agent_failed"
    data: AgentFailedData


class AgentMessage(_Envelope):
    kind: Literal["agent_message"] = "agent_message"
    data: AgentMessageData


class WriteActionProposed(_Envelope):
    kind: Literal["write_action_proposed"] = "write_action_proposed"
    data: WriteActionProposedData


class ApprovalRequested(_Envelope):
    kind: Literal["approval_requested"] = "approval_requested"
    data: ApprovalRequestedData


class ApprovalAnnounced(_Envelope):
    kind: Literal["approval_announced"] = "approval_announced"
    data: ApprovalAnnouncedData


class ApprovalAnnounceFailed(_Envelope):
    kind: Literal["approval_announce_failed"] = "approval_announce_failed"
    data: ApprovalAnnounceFailedData


class ApprovalDecided(_Envelope):
    kind: Literal["approval_decided"] = "approval_decided"
    data: ApprovalDecidedData


class ApprovalReminded(_Envelope):
    kind: Literal["approval_reminded"] = "approval_reminded"
    data: ApprovalRemindedData


class ApprovalAdminsTold(_Envelope):
    """Fewer people may decide the request than it needs, so the Admins were told, on the card
    that asked or on a reminder (ADR 0076, section 4)."""

    kind: Literal["approval_admins_told"] = "approval_admins_told"
    data: ApprovalAdminsToldData


class ApprovalReminderFailed(_Envelope):
    kind: Literal["approval_reminder_failed"] = "approval_reminder_failed"
    data: ApprovalReminderFailedData


class ApprovalOutcomeNotPosted(_Envelope):
    kind: Literal["approval_outcome_not_posted"] = "approval_outcome_not_posted"
    data: ApprovalOutcomeNotPostedData


class WriteActionDenied(_Envelope):
    kind: Literal["write_action_denied"] = "write_action_denied"
    data: WriteActionDeniedData


class WriteActionDone(_Envelope):
    kind: Literal["write_action_done"] = "write_action_done"
    data: WriteActionDoneData


class RunSucceeded(_Envelope):
    kind: Literal["run_succeeded"] = "run_succeeded"
    data: RunSucceededData


class RunRejected(_Envelope):
    kind: Literal["run_rejected"] = "run_rejected"
    data: RunRejectedData


class RunFailed(_Envelope):
    kind: Literal["run_failed"] = "run_failed"
    summary: StopWords
    data: RunFailedData


class RunRetried(_Envelope):
    kind: Literal["run_retried"] = "run_retried"
    data: RunRetriedData


class ExecutionLinked(_Envelope):
    kind: Literal["execution_linked"] = "execution_linked"
    data: ExecutionLinkedData


class KeyRenewed(_Envelope):
    """A system the run's deployed version uses had its key renewed after that version was
    deployed. A renewal pauses nothing (ADR 0061, section 4), so the run's log says it."""

    kind: Literal["key_renewed"] = "key_renewed"
    data: KeyRenewedData


class LiveCheckAsked(_Envelope):
    """The live check at the run's start asked the systems its writes go to (ADR 0067)."""

    kind: Literal["live_check_asked"] = "live_check_asked"
    data: LiveCheckAskedData


class LiveCheckStopped(_Envelope):
    """The live check stopped the run before any block of the workflow ran (ADR 0067)."""

    kind: Literal["live_check_stopped"] = "live_check_stopped"
    data: LiveCheckStoppedData


class RunSkipped(_Envelope):
    kind: Literal["run_skipped"] = "run_skipped"
    data: RunSkippedData


class RunExpired(_Envelope):
    kind: Literal["run_expired"] = "run_expired"
    data: RunExpiredData


class ExecutionResumed(_Envelope):
    kind: Literal["execution_resumed"] = "execution_resumed"
    data: ExecutionResumedData


class RunLost(_Envelope):
    kind: Literal["run_lost"] = "run_lost"
    data: RunLostData


class SupportReported(_Envelope):
    kind: Literal["support_reported"] = "support_reported"
    data: SupportReportedData


class Told(_Envelope):
    kind: Literal["told"] = "told"
    data: ToldData


class Read(_Envelope):
    """What a Read block found, once its source answered. A repeat of the call, or another
    execution of the run given the same answer, adds no line."""

    kind: Literal["read"] = "read"
    data: ReadData


class NotAsked(_Envelope):
    """An Ask an Approver step let the run go on at or under its number of records (ADR 0070,
    section 5). Nobody approved it. Each try of the run that reaches the step adds a line."""

    kind: Literal["not_asked"] = "not_asked"
    data: NotAskedData


class FixStarted(_Envelope):
    kind: Literal["fix_started"] = "fix_started"
    data: FixStartedData


class FixHandoff(_Envelope):
    kind: Literal["fix_handoff"] = "fix_handoff"
    data: FixHandoffData


class FixRound(_Envelope):
    kind: Literal["fix_round"] = "fix_round"
    data: FixRoundData


class FixProposed(_Envelope):
    kind: Literal["fix_proposed"] = "fix_proposed"
    data: FixProposedData


class FixHandedBack(_Envelope):
    kind: Literal["fix_handed_back"] = "fix_handed_back"
    data: FixHandedBackData


class FixDecided(_Envelope):
    kind: Literal["fix_decided"] = "fix_decided"
    data: FixDecidedData


class FixTried(_Envelope):
    kind: Literal["fix_tried"] = "fix_tried"
    data: FixTriedData


type ActivityEvent = Annotated[
    RunCreated
    | LegDispatched
    | StepStarted
    | StepFinished
    | StepRetried
    | AgentJoined
    | AgentStepStarted
    | AgentStepFinished
    | AgentFailed
    | AgentMessage
    | WriteActionProposed
    | ApprovalRequested
    | ApprovalAnnounced
    | ApprovalAnnounceFailed
    | ApprovalDecided
    | ApprovalReminded
    | ApprovalAdminsTold
    | ApprovalReminderFailed
    | ApprovalOutcomeNotPosted
    | WriteActionDenied
    | WriteActionDone
    | RunSucceeded
    | RunRejected
    | RunFailed
    | RunRetried
    | ExecutionLinked
    | KeyRenewed
    | LiveCheckAsked
    | LiveCheckStopped
    | RunSkipped
    | RunExpired
    | ExecutionResumed
    | RunLost
    | SupportReported
    | Told
    | Read
    | NotAsked
    | FixStarted
    | FixHandoff
    | FixRound
    | FixProposed
    | FixHandedBack
    | FixDecided
    | FixTried,
    Field(discriminator="kind"),
]

activity_event_adapter: TypeAdapter[ActivityEvent] = TypeAdapter(ActivityEvent)
activity_events_adapter: TypeAdapter[list[ActivityEvent]] = TypeAdapter(list[ActivityEvent])


@dataclass(frozen=True)
class PendingEvent:
    actor: Actor
    kind: str
    summary: str
    data: WireModel
    dedupe_key: str | None = None
    ts: datetime | None = None


PLATFORM = Actor(kind="platform", id="platform", display="Platform")
WORKFLOW = Actor(kind="workflow", id="n8n", display="Workflow engine")
SAFETY_CHECKER = Actor(kind="safety_checker", id="safety_checker", display="Safety checker")
COORDINATOR = Actor(kind="agent", id="coordinator", display="AI troubleshooter")
"""The agent that runs a fix, behind the AI troubleshooter's face (ADR 0055, section 10)."""


def user_actor(user_id: UserId, display: str) -> Actor:
    return Actor(kind="user", id=user_id, display=display)


def person_actor(person: Principal) -> Actor:
    """The person a request works as, with the person really signed in beside them while acting."""
    real = person.real
    return Actor(
        kind="user",
        id=person.user_id,
        display=person.display,
        real=None if real is None else RealActor(id=real.user_id, display=real.display),
    )


def agent_actor(agent_id: str, display: str) -> Actor:
    return Actor(kind="agent", id=agent_id, display=display)


def current_failure(events: Sequence[ActivityEvent]) -> RunFailed | None:
    """The stop a run is at: its last failure, unless it was retried since."""
    for event in reversed(events):
        if isinstance(event, RunFailed):
            return event
        if isinstance(event, RunRetried):
            return None
    return None
