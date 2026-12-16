from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TypedDict

from platform_api.auth import DEV_USERS
from platform_api.builder import TEMPLATES as TEMPLATES_BY_KEY
from platform_api.builder import Builder
from platform_api.builder.models import TemplateList, UseCaseSchedule, UseCaseView
from platform_api.builder.service import use_case_plan
from platform_api.builder.templates import SOFTWARE_WATCHLIST, WATCHLIST_INSTRUCTION
from platform_api.builder.views import template_view
from platform_api.decision_card import GateAnswer
from platform_api.monitoring.agent_events import (
    AgentAddressee,
    AgentFailedData,
    AgentJoinedData,
    AgentMessageData,
    AgentRef,
    AgentStepFinishedData,
    AgentStepStartedData,
    RoomAddressee,
)
from platform_api.monitoring.events import (
    ActionLine,
    ActivityEvent,
    Actor,
    AgentFailed,
    AgentJoined,
    AgentMessage,
    AgentStepFinished,
    AgentStepStarted,
    ApprovalAnnounced,
    ApprovalAnnouncedData,
    ApprovalDecided,
    ApprovalDecidedData,
    ApprovalRequested,
    ApprovalRequestedData,
    LegDispatched,
    LegDispatchedData,
    RunCreated,
    RunCreatedData,
    RunFailed,
    RunFailedData,
    RunRejected,
    RunRejectedData,
    RunSucceeded,
    RunSucceededData,
    StepFinished,
    StepFinishedData,
    StepStarted,
    StepStartedData,
    WriteActionDone,
    WriteActionDoneData,
    WriteActionProposed,
    WriteActionProposedData,
    activity_event_adapter,
)
from platform_api.monitoring.http import TroubleshootingOut
from platform_api.monitoring.source_stops import not_found_words
from platform_api.monitoring.troubleshooter import answers, explain, explain_failure, what_happened
from platform_api.orchestration.approvals import Open, Refusal, Verdict
from platform_api.orchestration.dispatch import ApprovalNotice, ApprovalOutcome, AskedStep
from platform_api.orchestration.http import (
    AnswerView,
    ApprovalActionView,
    ApprovalRef,
    ApprovalView,
    AwaitingApprovalView,
    DecisionOut,
    DecisionView,
    FailedView,
    GuardedStepView,
    ProposalView,
    QuestionView,
    ReadItemView,
    RefusalOut,
    RejectedView,
    RunView,
    StepResponseOut,
    SucceededView,
    TeamsStubMessage,
    TeamsStubMessages,
    WorkingView,
    WriteActionView,
    WriteDoneView,
    read_field_view,
)
from platform_api.orchestration.jira import PRACTICE_SITE
from platform_api.orchestration.n8n_calls import (
    Asked,
    ExecutionFacts,
    FailedExecution,
    GuardedStep,
    block_failure,
    shown_fields,
)
from platform_api.orchestration.questions import QuestionId
from platform_api.orchestration.run_decision import RunAsked, run_card
from platform_api.orchestration.runs import Pending, Stage, failed_data
from platform_api.orchestration.teams import approval_card, practice_text, with_outcome
from platform_api.orchestration.write_actions import Json, WriteAction, describe_at, digest
from platform_api.practice_jira.http import MockJiraTicket, MockJiraTickets
from platform_api.shared import (
    TEAM_TIME_ZONE,
    ApprovalId,
    N8nExecutionId,
    ProposalId,
    RunId,
    UserId,
)
from platform_api.wire import ApprovalStepView, ApproverRef, Trigger, WireModel

ALICE = UserId("alice")
BOB = UserId("bob")
ERIN = UserId("erin")
"""An Approver who is no party to any story, for a second step."""

USER_ALICE = Actor(kind="user", id="alice", display="Alice")
USER_BOB = Actor(kind="user", id="bob", display="Bob")
PLATFORM = Actor(kind="platform", id="platform", display="Platform")
WORKFLOW = Actor(kind="workflow", id="n8n", display="Workflow engine")
PLANNER = AgentRef(id="planner", display="Planner")
CHECKER = AgentRef(id="version_checker", display="Version checker")
AGENT_PLANNER = Actor(kind="agent", id=PLANNER.id, display=PLANNER.display)
AGENT_CHECKER = Actor(kind="agent", id=CHECKER.id, display=CHECKER.display)
TO_CHECKER = AgentAddressee(id=CHECKER.id, display=CHECKER.display)
TO_ROOM = RoomAddressee()

USE_CASE_ID = "uc_01JB7"
USE_CASE_NAME = "Software watchlist"
REPO = "langchain-ai/langgraph"
LANGGRAPH_ID = "sw_01JC2A3B4C5D6E7F8G9H0J1K2M"
OUR_VERSION = "1.2.14"
NEWEST = "1.2.16"
NEW_TAGS = ["1.2.16", "1.2.15"]
TICKET_TITLE = "Upgrade LangGraph from 1.2.14 to 1.2.16"
TICKET_BODY = (
    "LangGraph has 2 new releases on GitHub (langchain-ai/langgraph) newer than our version "
    "1.2.14:\n- 1.2.16\n- 1.2.15\n\nProposed by the AI workflow builder."
)
SUMMARY = "LangGraph has a new release: 1.2.16."
INSTRUCTION = WATCHLIST_INSTRUCTION
CHANNEL = "CODESparks Ops"
TICKET_KEY = "MOCK-142"

JIRA_ACTION = WriteAction(
    connector="jira",
    operation="create_ticket",
    target={"project": "MOCK", "site": PRACTICE_SITE.identity},
    fields={"title": TICKET_TITLE, "body": TICKET_BODY},
)
DIGEST = digest([JIRA_ACTION])
ACTION_VIEW = WriteActionView(
    connector=JIRA_ACTION.connector,
    operation=JIRA_ACTION.operation,
    target=dict(JIRA_ACTION.target),
    fields=dict(JIRA_ACTION.fields),
)
ACTION_LINE = ActionLine(
    connector="jira", operation="create_ticket", line=f"Create Jira ticket in MOCK: {TICKET_TITLE}"
)


@dataclass(frozen=True)
class Story:
    name: str
    run_id: RunId
    t0: datetime
    work_execution: str
    act_execution: str = ""

    @property
    def task_id(self) -> str:
        return f"{self.run_id}/work/1/1"

    @property
    def approval_id(self) -> ApprovalId:
        return ApprovalId("apr_" + self.run_id.removeprefix("run_"))

    @property
    def proposal_id(self) -> ProposalId:
        return ProposalId("prp_" + self.run_id.removeprefix("run_"))

    @property
    def approval_link(self) -> str:
        return f"/approvals/{self.approval_id}"

    @property
    def events_url(self) -> str:
        return f"/api/v1/runs/{self.run_id}/events"


SUCCESS = Story("success", RunId("run_01JB8"), datetime(2026, 11, 3, 2, 14, tzinfo=UTC), "41", "42")
FAILURE = Story("failure", RunId("run_01JB9"), datetime(2026, 11, 4, 2, 14, tzinfo=UTC), "43")
DECLINE_REASON = "Wrong version"
REJECTED = Story("rejected", RunId("run_01JBA"), datetime(2026, 11, 5, 2, 14, tzinfo=UTC), "44")


@dataclass
class Timeline:
    story: Story
    events: list[ActivityEvent] = field(default_factory=list[ActivityEvent])

    def at(self, seconds: float) -> datetime:
        return self.story.t0 + timedelta(seconds=seconds)

    def add[E: WireModel](
        self, cls: type[E], seconds: float, actor: Actor, summary: str, data: WireModel
    ) -> E:
        event = cls.model_validate(
            {
                "run_id": self.story.run_id,
                "seq": len(self.events) + 1,
                "ts": self.at(seconds),
                "actor": actor,
                "summary": summary,
                "data": data,
            }
        )
        self.events.append(activity_event_adapter.validate_python(event))
        return event

    @property
    def last(self) -> ActivityEvent:
        return self.events[-1]


SENT_TO = [ApproverRef(id=BOB, display="Bob")]
"""Who may decide: the Approvers on the People list, Alice and Bob, minus Alice, whose run it is."""
ANNOUNCED_AT = 10.612
"""Seconds into the run when its request is posted to Teams."""


def open_step(sent_at: datetime | None = None) -> ApprovalStepView:
    """The one step, open. Once the request is in Teams it names who it went to."""
    return ApprovalStepView(
        index=0,
        label="Team approver",
        status="open",
        post="sent" if sent_at else "waiting",
        sent_to=SENT_TO if sent_at else [],
        sent_at=sent_at,
    )


def decided_step(
    verdict: Verdict, at: datetime, reason: str | None = None, sent_at: datetime | None = None
) -> ApprovalStepView:
    status = "approved" if verdict is Verdict.APPROVE else "declined"
    return ApprovalStepView(
        index=0,
        label="Team approver",
        status=status,
        decided_by=BOB,
        decided_at=at,
        reason=reason,
        post="sent" if sent_at else "waiting",
        sent_to=SENT_TO if sent_at else [],
        sent_at=sent_at,
    )


def announced_at(tl: Timeline) -> datetime:
    return next(e.ts for e in tl.events if e.kind == "approval_announced")


def announced(tl: Timeline, seconds: float) -> ApprovalAnnouncedData:
    """The request posted to Teams at seconds into the run, naming who may decide."""
    return ApprovalAnnouncedData(
        approval_id=tl.story.approval_id,
        channel=CHANNEL,
        link=tl.story.approval_link,
        sent_to=[SENT_TO],
        sent_at=tl.at(seconds),
    )


def run_created(tl: Timeline) -> None:
    tl.add(
        RunCreated,
        0.0,
        USER_ALICE,
        f"Alice started a run of the {USE_CASE_NAME}.",
        RunCreatedData(use_case_id=USE_CASE_ID, use_case_version=1, started_by=ALICE),
    )
    tl.add(
        LegDispatched,
        0.18,
        PLATFORM,
        "The work leg was queued for the workflow engine (attempt 1).",
        LegDispatchedData(leg="work", attempt=1),
    )
    tl.add(
        StepStarted,
        2.1,
        WORKFLOW,
        f"Workflow step run_agents started (n8n execution {tl.story.work_execution}).",
        StepStartedData(step="run_agents", n8n_execution_id=tl.story.work_execution, try_number=1),
    )


def planner_opens(tl: Timeline, base: float) -> None:
    tl.add(
        AgentJoined,
        base + 0.29,
        AGENT_PLANNER,
        "Planner brought in Version checker to read the source of LangGraph.",
        AgentJoinedData(agent=CHECKER, reason="The task asks about new releases of LangGraph."),
    )
    tl.add(
        AgentMessage,
        base + 0.41,
        AGENT_PLANNER,
        "Planner asked Version checker to check LangGraph for new releases.",
        AgentMessageData(
            speaker=PLANNER, addressee=TO_CHECKER, text="Please check LangGraph for new releases."
        ),
    )
    tl.add(
        AgentStepStarted,
        base + 0.54,
        AGENT_CHECKER,
        "Version checker is reading the releases of LangGraph.",
        AgentStepStartedData(step="read_source"),
    )


def work_leg_to_announcement(tl: Timeline) -> None:
    run_created(tl)
    planner_opens(tl, 2.1)
    tl.add(
        AgentStepFinished,
        4.873,
        AGENT_CHECKER,
        "Version checker read LangGraph. 2 releases newer than 1.2.14.",
        AgentStepFinishedData(
            step="read_source",
            result={
                "software_id": LANGGRAPH_ID,
                "state": "behind",
                "newest": NEWEST,
                "software": "LangGraph",
                "source": "GitHub",
            },
        ),
    )
    tl.add(
        AgentMessage,
        5.12,
        AGENT_CHECKER,
        "Version checker reported that LangGraph is behind and suggested one ticket.",
        AgentMessageData(
            speaker=CHECKER,
            addressee=TO_ROOM,
            text="LangGraph has a new release: 1.2.16. I suggest one ticket.",
        ),
    )
    tl.add(
        AgentMessage,
        5.301,
        AGENT_PLANNER,
        "Planner agreed and will propose the ticket for approval.",
        AgentMessageData(
            speaker=PLANNER,
            addressee=TO_CHECKER,
            text="Agreed. I’ll draft one ticket for an Approver to check.",
        ),
    )
    tl.add(
        WriteActionProposed,
        5.844,
        AGENT_PLANNER,
        "The agents proposed 1 write action: create a Jira ticket in MOCK.",
        WriteActionProposedData(
            proposal_id=tl.story.proposal_id, digest=DIGEST, actions=[ACTION_LINE]
        ),
    )
    tl.add(
        StepFinished,
        5.902,
        WORKFLOW,
        f"Workflow step run_agents finished: {SUMMARY}",
        StepFinishedData(
            step="run_agents",
            n8n_execution_id=tl.story.work_execution,
            try_number=1,
            outcome="proposed",
            detail=SUMMARY,
        ),
    )
    tl.add(
        StepStarted,
        8.217,
        WORKFLOW,
        f"Workflow step ask_approval started (n8n execution {tl.story.work_execution}).",
        StepStartedData(
            step="ask_approval", n8n_execution_id=tl.story.work_execution, try_number=1
        ),
    )
    tl.add(
        ApprovalRequested,
        8.244,
        PLATFORM,
        "Approval requested. Waiting for the Team approver.",
        ApprovalRequestedData(
            approval_id=tl.story.approval_id, steps=[open_step()], link=tl.story.approval_link
        ),
    )
    tl.add(
        StepFinished,
        8.26,
        WORKFLOW,
        "Workflow step ask_approval finished. The work leg ends here.",
        StepFinishedData(
            step="ask_approval",
            n8n_execution_id=tl.story.work_execution,
            try_number=1,
            outcome="approval_opened",
            detail=f"Approval {tl.story.approval_id} opened",
        ),
    )
    tl.add(
        ApprovalAnnounced,
        ANNOUNCED_AT,
        PLATFORM,
        f"The approval request was posted to the Teams channel {CHANNEL}.",
        announced(tl, ANNOUNCED_AT),
    )


def success_events() -> Timeline:
    tl = Timeline(SUCCESS)
    work_leg_to_announcement(tl)
    decided = tl.add(
        ApprovalDecided,
        383.447,
        USER_BOB,
        "Bob approved the request (Team approver).",
        ApprovalDecidedData(
            approval_id=SUCCESS.approval_id, step=0, verdict="approve", by=BOB, digest=DIGEST
        ),
    )
    tl.add(
        LegDispatched,
        383.61,
        PLATFORM,
        "The act leg was queued for the workflow engine (attempt 1).",
        LegDispatchedData(leg="act", attempt=1),
    )
    tl.add(
        StepStarted,
        385.902,
        WORKFLOW,
        f"Workflow step write_action started (n8n execution {SUCCESS.act_execution}).",
        StepStartedData(step="write_action", n8n_execution_id=SUCCESS.act_execution, try_number=1),
    )
    tl.add(
        WriteActionDone,
        386.344,
        PLATFORM,
        f"Jira ticket {TICKET_KEY} was created, approved by Bob.",
        WriteActionDoneData(
            connector="jira",
            operation="create_ticket",
            external_reference=TICKET_KEY,
            url=f"/jira/{TICKET_KEY}",
            approved_by=[decided.data.by],
        ),
    )
    tl.add(
        StepFinished,
        386.371,
        WORKFLOW,
        f"Workflow step write_action finished: created {TICKET_KEY}.",
        StepFinishedData(
            step="write_action",
            n8n_execution_id=SUCCESS.act_execution,
            try_number=1,
            outcome="written",
            detail=f"Created {TICKET_KEY}",
        ),
    )
    tl.add(
        RunSucceeded,
        386.38,
        PLATFORM,
        "The run succeeded. 1 write action was done.",
        RunSucceededData(outcome="written"),
    )
    return tl


GITHUB_503 = "GitHub had a problem three times in a row"
NOTHING_READABLE = f"Could not check LangGraph: {GITHUB_503}"


def failure_events() -> Timeline:
    tl = Timeline(FAILURE)
    run_created(tl)
    planner_opens(tl, 2.08)
    for try_number, seconds in enumerate((4.702, 8.811, 12.934), start=1):
        last = try_number == 3
        tl.add(
            AgentMessage,
            seconds,
            AGENT_CHECKER,
            f"Version checker reported that GitHub had a problem (try {try_number} of 3).",
            AgentMessageData(
                speaker=CHECKER,
                addressee=TO_ROOM,
                text=f"GitHub had a problem (try {try_number} of 3). "
                + ("I am giving up." if last else "Waiting 2 s before trying again."),
            ),
        )
    tl.add(
        AgentStepFinished,
        12.95,
        AGENT_CHECKER,
        "Version checker could not read LangGraph.",
        AgentStepFinishedData(
            step="read_source",
            result={
                "software_id": LANGGRAPH_ID,
                "state": "cant_check",
                "newest": None,
                "software": "LangGraph",
                "source": "GitHub",
                "problem": "GitHub had a problem three times in a row.",
            },
        ),
    )
    tl.add(
        AgentMessage,
        12.955,
        AGENT_CHECKER,
        "Version checker could not check LangGraph.",
        AgentMessageData(
            speaker=CHECKER,
            addressee=TO_ROOM,
            text=f"I could not read LangGraph’s releases: {GITHUB_503}.",
        ),
    )
    tl.add(
        AgentFailed,
        12.961,
        AGENT_CHECKER,
        "Version checker failed: LangGraph could not be checked.",
        AgentFailedData(
            step=None, error_type="UpstreamUnavailable", message=NOTHING_READABLE, retryable=True
        ),
    )
    tl.add(
        StepFinished,
        13.02,
        WORKFLOW,
        "Workflow step run_agents finished with a failure.",
        StepFinishedData(
            step="run_agents",
            n8n_execution_id=FAILURE.work_execution,
            try_number=1,
            outcome="failed",
            detail=f"UpstreamUnavailable: {NOTHING_READABLE}",
        ),
    )
    tl.add(
        RunFailed,
        13.031,
        PLATFORM,
        "The run failed while the agents were working. GitHub was unavailable. You can retry.",
        RunFailedData(
            stage="working",
            reason="AgentError",
            retryable=True,
            message=f"UpstreamUnavailable: {NOTHING_READABLE}",
        ),
    )
    return tl


def rejected_events() -> Timeline:
    tl = Timeline(REJECTED)
    work_leg_to_announcement(tl)
    tl.add(
        ApprovalDecided,
        251.903,
        USER_BOB,
        "Bob declined the request (Team approver).",
        ApprovalDecidedData(
            approval_id=REJECTED.approval_id, step=0, verdict="decline", by=BOB, digest=DIGEST
        ),
    )
    tl.add(
        RunRejected,
        251.92,
        PLATFORM,
        f"Bob declined the request. Nothing was written. Reason: {DECLINE_REASON}.",
        RunRejectedData(by=BOB, step=0, reason=DECLINE_REASON),
    )
    return tl


def proposal_view(story: Story) -> ProposalView:
    return ProposalView(proposal_id=story.proposal_id, digest=DIGEST, actions=[ACTION_VIEW])


def approval_ref(story: Story, steps: list[ApprovalStepView]) -> ApprovalRef:
    return ApprovalRef(approval_id=story.approval_id, link=story.approval_link, steps=steps)


class RunBaseFields(TypedDict):
    run_id: RunId
    use_case_id: str
    use_case_name: str
    use_case_version: int
    started_by: UserId
    trigger: Trigger
    test: bool
    started_at: datetime
    updated_at: datetime
    last_seq: int
    events_url: str


def _base(story: Story, tl: Timeline, seq: int) -> RunBaseFields:
    return RunBaseFields(
        run_id=story.run_id,
        use_case_id=USE_CASE_ID,
        use_case_name=USE_CASE_NAME,
        use_case_version=1,
        started_by=ALICE,
        trigger="person",
        test=False,
        started_at=story.t0,
        updated_at=tl.events[seq - 1].ts,
        last_seq=seq,
        events_url=story.events_url,
    )


def awaiting_approval_view(story: Story, tl: Timeline) -> RunView:
    seq = next(e.seq for e in tl.events if e.kind == "approval_announced")
    return AwaitingApprovalView(
        **_base(story, tl, seq),
        proposal=proposal_view(story),
        approval=approval_ref(story, [open_step(announced_at(tl))]),
        you_can_decide=True,  # As Bob, who decides it, sees the run.
    )


def success_final_view(tl: Timeline) -> RunView:
    return SucceededView(
        **_base(SUCCESS, tl, len(tl.events)),
        outcome="written",
        written=[
            WriteDoneView(
                connector="jira",
                operation="create_ticket",
                external_reference=TICKET_KEY,
                url=f"/jira/{TICKET_KEY}",
                approved_by=[BOB],
            )
        ],
    )


def failure_working_view(tl: Timeline) -> RunView:
    seq = next(e.seq for e in tl.events if e.kind == "agent_step_started")
    return WorkingView(
        **_base(FAILURE, tl, seq), n8n_execution_id=FAILURE.work_execution, attempt=1
    )


def failure_final_view(tl: Timeline) -> RunView:
    failed = tl.last
    assert failed.kind == "run_failed"
    return FailedView(
        **_base(FAILURE, tl, failed.seq),
        stage=failed.data.stage,
        reason=failed.data.reason,
        retryable=failed.data.retryable,
        message=failed.data.message,
        what_happened=what_happened(failed.data),
    )


def rejected_final_view(tl: Timeline) -> RunView:
    decided = next(e for e in tl.events if e.kind == "approval_decided")
    return RejectedView(
        **_base(REJECTED, tl, len(tl.events)),
        proposal=proposal_view(REJECTED),
        approval=approval_ref(
            REJECTED,
            [decided_step(Verdict.DECLINE, decided.ts, DECLINE_REASON, announced_at(tl))],
        ),
        rejected_by=BOB,
        step=0,
    )


# Bob asks Alice, who started the run, before he decides, and she answers. Neither decides.
QUESTION = QuestionView(
    question_id=QuestionId("q_01JB8QA5K0000000000000000"),
    asked_by=BOB,
    asked_at=datetime(2026, 11, 3, 2, 16, 5, tzinfo=UTC),
    text="Has 1.2.16 been tested with our login service?",
    answer=None,
)
ANSWERED = QUESTION.model_copy(
    update={
        "answer": AnswerView(
            text="Yes. We tested it with the team on Friday.",
            by=ALICE,
            at=datetime(2026, 11, 3, 2, 18, 40, tzinfo=UTC),
        )
    }
)


def watchlist_asked(story: Story) -> RunAsked:
    """Alice's watchlist run as its decision card says it, while it waits for one Approver."""
    return RunAsked(
        name=USE_CASE_NAME,
        whose="Alice",
        started_by="Alice",
        started_at=story.t0,
        parties=("Alice",),
        changes=(describe_at(JIRA_ACTION, {"jira": PRACTICE_SITE}).line,),
        asked=Asked(),
        not_checked=(),
        found=SUMMARY,
        steps=(AskedStep("Team approver"),),
        answers=(),
        expires_at=story.t0 + timedelta(days=2),
        status=Open(0),
        run=Pending(story.run_id, 1, None, story.t0),
        zone=TEAM_TIME_ZONE,
    )


def approval_view_for(
    story: Story, viewer: UserId, questions: Sequence[QuestionView] = ()
) -> ApprovalView:
    own_work = viewer == ALICE
    return ApprovalView(
        approval_id=story.approval_id,
        run_id=story.run_id,
        digest=DIGEST,
        actions=[ApprovalActionView(**ACTION_VIEW.model_dump(), site_name=PRACTICE_SITE.name)],
        steps=[open_step(story.t0 + timedelta(seconds=ANNOUNCED_AT))],
        you_can_decide=not own_work,
        why_not=Refusal.OWN_WORK if own_work else None,
        use_case_id=USE_CASE_ID,
        use_case_name=USE_CASE_NAME,
        owner=ALICE,
        started_by=ALICE,
        trigger="person",
        retried_by=[],
        found=SUMMARY,
        not_checked=[],
        requester=ALICE,
        questions=list(questions),
        guards=[],
        read=[],
        card=run_card(watchlist_asked(story)),
        expires_at=story.t0 + timedelta(days=2),
    )


ACCESS_REVIEW_GUARDS = (
    GuardedStep(
        block="Remove from group",
        words="Could change data in Microsoft Entra",
        system="Microsoft Entra",
        changes=True,
    ),
    GuardedStep(block="Tell the team", words="Tells the team", system="Teams", changes=False),
)
"""What the access review's Ask 2 Approvers step guards (tests/golden/n8n/access_review.json)."""


ACCESS_REVIEW_READ: tuple[Mapping[str, Json], ...] = (
    {
        "id": "u-7f3a",
        "userPrincipalName": "alee@codesparks.example",
        "displayName": "Ann Lee",
        "daysSinceSignIn": 112,
        "memberOf": [
            {"groupId": "grp-entra-admins", "displayName": "Entra admins", "roles": ["Owner"]},
            {"groupId": "grp-gitlab-owners", "displayName": "GitLab owners", "roles": []},
        ],
    },
    {
        "id": "u-91c2",
        "userPrincipalName": "bko@codesparks.example",
        "displayName": "Ben Ko",
        "daysSinceSignIn": 112,
        "memberOf": [],
    },
)


def access_review_asked(story: Story) -> RunAsked:
    """Alice's access review once Bob approved it, waiting for a second Approver."""
    return replace(
        watchlist_asked(story),
        name="Quarterly access review",
        changes=(),
        asked=Asked(ACCESS_REVIEW_GUARDS, ACCESS_REVIEW_READ),
        found="",
        steps=(AskedStep("Team approver"), AskedStep("Second approver")),
        answers=(GateAnswer("Bob", True, story.t0 + timedelta(seconds=40)),),
        status=Open(1),
    )


def access_review_view_for(story: Story, viewer: UserId) -> ApprovalView:
    """An Ask an Approver step with nothing proposed, before n8n's own Entra block (DG-ASK): the
    page shows what the step guards and every item the run read, and two Approvers decide one
    after the other. Bob decided the first step, so Erin may decide the second."""
    first = decided_step(Verdict.APPROVE, story.t0 + timedelta(seconds=40))
    second = open_step(story.t0 + timedelta(seconds=ANNOUNCED_AT)).model_copy(
        update={"index": 1, "label": "Second approver"}
    )
    view = approval_view_for(story, viewer)
    own_work = viewer in (ALICE, BOB)
    return view.model_copy(
        update={
            "use_case_name": "Quarterly access review",
            "actions": [],
            "steps": [first, second],
            "you_can_decide": not own_work,
            "why_not": (
                Refusal.OWN_WORK
                if viewer == ALICE
                else Refusal.DECIDED_EARLIER_STEP
                if viewer == BOB
                else None
            ),
            "found": "",
            "guards": [GuardedStepView(**asdict(step)) for step in ACCESS_REVIEW_GUARDS],
            "read": [
                ReadItemView(fields=[read_field_view(field) for field in shown_fields(item)])
                for item in ACCESS_REVIEW_READ
            ],
            "card": run_card(access_review_asked(story)),
        }
    )


def decision_out(tl: Timeline) -> DecisionOut:
    decided = next(e for e in tl.events if e.kind == "approval_decided")
    return DecisionOut(
        status="approved",
        decision=DecisionView(step=0, by=BOB, verdict=Verdict.APPROVE, at=decided.ts, reason=None),
    )


OWN_WORK_REFUSAL = RefusalOut(
    refusal=Refusal.OWN_WORK, message="This run is your own work, so another Approver must decide."
)

TEMPLATES = TemplateList(templates=[template_view(t) for t in TEMPLATES_BY_KEY.values()])

USE_CASE_SCHEDULE = UseCaseSchedule(
    day="monday", at="09:00", time_zone="Asia/Singapore", owner_name="Alice"
)
USE_CASE = UseCaseView(
    use_case_id=USE_CASE_ID,
    version=1,
    template=SOFTWARE_WATCHLIST.key,
    name=USE_CASE_NAME,
    instruction=INSTRUCTION,
    params={"ticket_project": "MOCK"},
    owner=ALICE,
    created_at=datetime(2026, 11, 2, 9, 30, tzinfo=UTC),
    state="on",
    next_run_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
    schedule=USE_CASE_SCHEDULE,
    plan=use_case_plan(SOFTWARE_WATCHLIST, [], None),
    agents=[],
    last_run=None,
    left_out=[],
)

SUGGESTION = Builder.suggest(INSTRUCTION)

STEP_RESPONSES = [
    StepResponseOut(proceed=True, outcome="proposed", detail=SUMMARY),
    StepResponseOut(proceed=False, outcome="nothing_to_write", detail="LangGraph is up to date."),
    StepResponseOut(proceed=False, outcome="superseded", detail="Execution 40 holds this leg"),
    StepResponseOut(
        proceed=False,
        outcome="refused",
        detail="write_action is not allowed while the run is proposed",
    ),
    StepResponseOut(proceed=True, outcome="written", detail=f"Created {TICKET_KEY}"),
]

PORTAL_URL = "http://localhost:8080"
"""The Portal's address in the local stack, which PUBLIC_BASE_URL names."""

APPROVAL_NOTICE = ApprovalNotice(
    run_id=SUCCESS.run_id,
    approval_id=SUCCESS.approval_id,
    use_case_name=USE_CASE_NAME,
    actions=(f'create a Jira ticket in MOCK titled "{TICKET_TITLE}"',),
    link=SUCCESS.approval_link,
    open_url=f"{PORTAL_URL}{SUCCESS.approval_link}",
    summary=SUMMARY,
    lines=(describe_at(JIRA_ACTION, {"jira": PRACTICE_SITE}).line,),
    digest=DIGEST,
    steps=(AskedStep("Team approver"),),
    not_deciding=("Alice",),
    owner_name="Alice",
)


def teams_messages(tl: Timeline, outcome: ApprovalOutcome | None = None) -> TeamsStubMessages:
    """The practice Teams copy as the run asks for a yes, and with the outcome once decided."""
    announced = next(e for e in tl.events if e.kind == "approval_announced")
    card = approval_card(APPROVAL_NOTICE)
    if outcome is not None:
        card = with_outcome(card, outcome)
    return TeamsStubMessages(
        messages=[
            TeamsStubMessage(
                id="tm_01JB8",
                ts=announced.ts,
                channel=CHANNEL,
                text=practice_text(APPROVAL_NOTICE),
                link=SUCCESS.approval_link,
                run_id=SUCCESS.run_id,
                approval_id=SUCCESS.approval_id,
                card=card,
            )
        ]
    )


def mock_jira_tickets(tl: Timeline) -> MockJiraTickets:
    done = next(e for e in tl.events if e.kind == "write_action_done")
    return MockJiraTickets(
        tickets=[
            MockJiraTicket(
                key=TICKET_KEY,
                project="MOCK",
                title=TICKET_TITLE,
                body=TICKET_BODY,
                created_at=done.ts,
                run_id=SUCCESS.run_id,
                proposal_id=SUCCESS.proposal_id,
                status="To Do",
                done_at=None,
            )
        ]
    )


def troubleshooting(tl: Timeline) -> TroubleshootingOut:
    failed = tl.last
    assert failed.kind == "run_failed"
    return TroubleshootingOut(
        run_id=FAILURE.run_id,
        failure=failed.data,
        advice=explain(failed.data.reason),
        answers=answers(failed.data, failed.ts.astimezone(TEAM_TIME_ZONE)),
    )


def nobody_asked_troubleshooting(tl: Timeline) -> TroubleshootingOut:
    """A write Jira didn't take, in a run at or under its Ask an Approver step's number (ADR
    0070, section 5). Nobody was asked, so no words name an approval."""
    failure = RunFailedData(
        stage="acting",
        reason="WriteFailed",
        retryable=True,
        message="Jira did not answer",
        block="Make the approved changes",
        nobody_asked=True,
    )
    return TroubleshootingOut(
        run_id=FAILURE.run_id,
        failure=failure,
        advice=explain_failure(failure),
        answers=answers(failure, tl.last.ts.astimezone(TEAM_TIME_ZONE)),
    )


MISSING_REPO = "zzfake-owner/no-such-repo-xyz"
"""A repository GitHub doesn't have, as in the 25 Nov walk-through."""


def missing_repo_troubleshooting(tl: Timeline) -> TroubleshootingOut:
    """A release check whose Read block reads a repository GitHub doesn't have: the run as the
    platform fails it (`block_failure`), and the troubleshooter's answer to it, as its route
    gives them. The Portal's run page and Home read whether it can be retried from this run."""
    failed = tl.last
    read = {"name": "Read release", "type": "CUSTOM.wabRead", "parameters": {"place": MISSING_REPO}}
    facts = ExecutionFacts("wf_release_check", "trigger", None, None, "v1")
    said = not_found_words("GitHub", MISSING_REPO)
    stopped = FailedExecution(N8nExecutionId("41"), facts, "Read release", said, read)
    failure = failed_data(
        Stage.WORKING, block_failure(stopped, read_anything=False, refused_read=True)
    )
    return TroubleshootingOut(
        run_id=FAILURE.run_id,
        failure=failure,
        advice=explain_failure(failure),
        answers=answers(failure, failed.ts.astimezone(TEAM_TIME_ZONE)),
    )


def fixtures() -> dict[str, WireModel | list[WireModel]]:
    success = success_events()
    failure = failure_events()
    rejected = rejected_events()
    return {
        "runs/success.json": list(success.events),
        "runs/failure.json": list(failure.events),
        "runs/rejected.json": list(rejected.events),
        "views/success.awaiting_approval.json": awaiting_approval_view(SUCCESS, success),
        "views/success.final.json": success_final_view(success),
        "views/failure.working.json": failure_working_view(failure),
        "views/failure.final.json": failure_final_view(failure),
        "views/rejected.awaiting_approval.json": awaiting_approval_view(REJECTED, rejected),
        "views/rejected.final.json": rejected_final_view(rejected),
        "approvals/apr_01JB8.alice.json": approval_view_for(SUCCESS, ALICE),
        "approvals/apr_01JB8.bob.json": approval_view_for(SUCCESS, BOB),
        "approvals/apr_01JB8.alice.asked.json": approval_view_for(SUCCESS, ALICE, [QUESTION]),
        "approvals/apr_01JB8.bob.answered.json": approval_view_for(SUCCESS, BOB, [ANSWERED]),
        "approvals/access_review.bob.json": access_review_view_for(SUCCESS, BOB),
        "approvals/access_review.erin.json": access_review_view_for(SUCCESS, ERIN),
        "approvals/question.asked.json": QUESTION,
        "approvals/question.answered.json": ANSWERED,
        "approvals/decision.approved.json": decision_out(success),
        "approvals/refusal.own_work.json": OWN_WORK_REFUSAL,
        "builder/templates.json": TEMPLATES,
        "builder/use-case.json": USE_CASE,
        "builder/suggest.json": SUGGESTION,
        "internal/step-responses.json": list(STEP_RESPONSES),
        "stubs/dev-users.json": DEV_USERS,
        "stubs/teams-messages.json": teams_messages(success),
        "stubs/teams-messages.decided.json": teams_messages(
            success, ApprovalOutcome("approved", ("Bob",), USE_CASE_NAME, APPROVAL_NOTICE.open_url)
        ),
        "stubs/teams-messages.declined.json": teams_messages(
            success,
            ApprovalOutcome(
                "declined",
                ("Bob",),
                USE_CASE_NAME,
                APPROVAL_NOTICE.open_url,
                reason=DECLINE_REASON,
            ),
        ),
        "stubs/mock-jira-tickets.json": mock_jira_tickets(success),
        "troubleshooting/failure.json": troubleshooting(failure),
        "troubleshooting/missing-repo.json": missing_repo_troubleshooting(failure),
        "troubleshooting/nobody-asked.json": nobody_asked_troubleshooting(failure),
    }
