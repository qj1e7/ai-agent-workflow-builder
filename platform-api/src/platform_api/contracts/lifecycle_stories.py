"""A workflow paused, held, deleted, changed, changed outside the platform, set up as a draft and
turned on, the watchlist paused, and a set-up card draft, as the API answers them."""

from datetime import UTC, datetime, timedelta

from platform_api.builder.cards import VERSION_CHECKER_ID
from platform_api.builder.checks_before_deploy import fix_first
from platform_api.builder.deploys import TEST_FAILED, never_live
from platform_api.builder.drafted_views import CheckView, DeployView, MovedSystemView
from platform_api.builder.drafted_workflows import WAITING as WAITS_FOR_AN_APPROVER
from platform_api.builder.layout import LayoutPlan, PlannedAgent, lay_out
from platform_api.builder.lifecycle import RESTORE_WINDOW
from platform_api.builder.models import (
    AgentChoice,
    ApprovalStepView,
    BuildLineView,
    CreateAgentUseCase,
    DraftIn,
    DraftList,
    DraftView,
    LastRunView,
    RunStopView,
    ScheduleChangeView,
    ScheduleIn,
    UndoIn,
    UseCaseCreated,
    UseCaseDeleted,
    UseCaseScheduleIn,
    VersionChange,
    VersionList,
    VersionSchedule,
    VersionView,
    WentLiveView,
)
from platform_api.builder.n8n_draft import (
    ADDING,
    READY,
    Checked,
    approval_steps,
    blocks_of,
    check_draft,
)
from platform_api.builder.planner_deploys import DEPLOYING, PlannerDeployView
from platform_api.builder.redeploys import CHANGED_IN_N8N, NOTHING_MOVED, DeployAgainView
from platform_api.builder.redeploys import DEPLOYING as DEPLOYING_AGAIN
from platform_api.builder.redeploys import WAITING as WAITS_FOR_AN_APPROVER_AGAIN
from platform_api.builder.workflow_report import block_steps
from platform_api.contracts.cards_stories import INSTRUCTION, USE_CASE_NAME, VALUES
from platform_api.contracts.cards_stories import USE_CASE as AGENT_USE_CASE
from platform_api.contracts.drafted_stories import (
    NEEDS_ONE,
    NEEDS_TWO,
    NORMAL_OFF,
    READS_ONLY,
    laid,
    resolve_old_incidents,
)
from platform_api.contracts.stories import (
    ALICE,
    BOB,
    DECLINE_REASON,
    REJECTED,
    USE_CASE,
    USE_CASE_SCHEDULE,
)
from platform_api.contracts.watchlist_stories import SCHEDULE, STATUSES
from platform_api.monitoring.troubleshooter import explain
from platform_api.orchestration import Schedule, held_words
from platform_api.shared import TEAM_TIME_ZONE, UserId
from platform_api.wire import WireModel

PAUSED = USE_CASE.model_copy(update={"state": "paused", "next_run_at": None})
CHANGED_OUTSIDE = USE_CASE.model_copy(
    update={
        "state": "changed_outside",
        "next_run_at": None,
        "changed_outside": ["Now runs every day at 7:30.", "Deleted “Ask an Approver”."],
        "turned_off": "changed_in_n8n",
        "needs_you": "fix",
    }
)
"""Changed in the platform's n8n outside the platform, so the versions sweep turned it off. An
Operator reads it, so it needs them."""
PUT_BACK = USE_CASE
"""The same workflow once an Operator put back the approved version: on again, version 1 still."""
LAST_RUN = LastRunView(
    run_id=REJECTED.run_id,
    state="rejected",
    at=REJECTED.t0,
    test=False,
    declined_by=BOB,
    decline_reason=DECLINE_REASON,
    approved_by=[],
    proposed=1,
    written=0,
    tickets=True,
    you_can_decide=False,
    you_can_open=False,
    retryable=False,
    reason=None,
    stop=None,
)
# Bob declined the last check, giving a reason. Nothing was written.
DECLINED = USE_CASE.model_copy(update={"last_run": LAST_RUN})
# The last check waits for a yes that Bob may give.
WAITING = USE_CASE.model_copy(
    update={
        "last_run": LAST_RUN.model_copy(
            update={
                "state": "awaiting_approval",
                "declined_by": None,
                "decline_reason": None,
                "you_can_decide": True,
            }
        )
    }
)
# The last run of a workflow a person started by hand stopped, and a retry may start it again.
STOPPED = AGENT_USE_CASE.model_copy(
    update={
        "last_run": LAST_RUN.model_copy(
            update={
                "state": "failed",
                "test": True,
                "declined_by": None,
                "decline_reason": None,
                "proposed": 0,
                "tickets": False,
                "you_can_open": True,
                "retryable": True,
                "reason": "AgentError",
                "stop": RunStopView(
                    at=REJECTED.t0 + timedelta(minutes=1),
                    what_happened=explain("AgentError").explanation,
                ),
            }
        )
    }
)
# Alice has left the People list, so the watchlist's schedule starts no run until an Operator
# saves it.
HELD = USE_CASE.model_copy(
    update={
        "next_run_at": None,
        "schedule": USE_CASE_SCHEDULE.model_copy(
            update={
                "held": "owner_removed",
                "held_words": held_words("owner_removed", "Alice"),
            }
        ),
    }
)
PAUSED_WATCHLIST = STATUSES.model_copy(
    update={"state": "paused", "schedule": SCHEDULE.model_copy(update={"next_at": None})}
)

DELETED_AT = datetime(2026, 11, 5, 3, 0, tzinfo=UTC)
DELETED = UseCaseDeleted(
    use_case_id=AGENT_USE_CASE.use_case_id,
    deleted_at=DELETED_AT,
    restore_until=DELETED_AT + RESTORE_WINDOW,
)

DRAFT_IN = DraftIn(
    step=2,
    content={
        "intent": "Every Wednesday, find tickets in MOCK with no update for 14 days and send "
        "each owner a short message in Teams.",
        "name": "Nudge stale tickets",
        "schedule": {"day": "wednesday", "at": "10:00"},
    },
)
STARTED_AT = datetime(2026, 11, 4, 6, 20, tzinfo=UTC)
DRAFTS = DraftList(
    drafts=[
        DraftView(
            draft_id="drf-7f3a2c",
            step=DRAFT_IN.step,
            content=DRAFT_IN.content,
            created_at=STARTED_AT,
            saved_at=STARTED_AT + timedelta(minutes=4),
        )
    ]
)


# Alice changed the agent workflow from every weekday at 8:00 to every Monday at 8:00 from the
# chat, then undid it on its page, as in the prototype's scenario ANS-edit-save.
WEEKDAYS = VersionSchedule(day="weekdays", at="08:00", time_zone="Asia/Singapore")
MONDAYS = VersionSchedule(day="monday", at="08:00", time_zone="Asia/Singapore")
CHANGED_AT = datetime(2026, 11, 4, 1, 10, tzinfo=UTC)
FIRST = VersionView(
    version=1,
    at=AGENT_USE_CASE.created_at,
    by=None,
    via=None,
    change=None,
    undid=None,
    running=False,
)
CHANGED = VersionView(
    version=2,
    at=CHANGED_AT,
    by=ALICE,
    via="chat",
    change=VersionChange(schedule=ScheduleChangeView(before=WEEKDAYS, after=MONDAYS)),
    undid=None,
    running=True,
)
UNDONE = VersionView(
    version=3,
    at=CHANGED_AT + timedelta(minutes=2),
    by=ALICE,
    via="page",
    change=VersionChange(schedule=ScheduleChangeView(before=MONDAYS, after=WEEKDAYS)),
    undid=2,
    running=True,
)
VERSIONS = VersionList(versions=[CHANGED, FIRST])
VERSIONS_UNDONE = VersionList(
    versions=[UNDONE, CHANGED.model_copy(update={"running": False}), FIRST]
)
VERSIONS_NEED_TWO = VersionList(
    versions=[
        CHANGED.model_copy(update={"grade": "can_run"}),
        FIRST.model_copy(update={"grade": "can_run", "needs": NEEDS_TWO}),
    ]
)
"""Version 1 deletes something and two people never approved it, so Roll back to it goes through
Deploy to live (ADR 0070)."""
SCHEDULED_BY_ALICE = USE_CASE_SCHEDULE.model_copy(
    update={"day": "monday", "at": "08:00", "owner_name": "Alice", "held": None}
)
VERSIONED = AGENT_USE_CASE.model_copy(
    update={
        "version": 2,
        "schedule": SCHEDULED_BY_ALICE,
        "next_run_at": datetime(2026, 11, 9, 0, 0, tzinfo=UTC),
    }
)
UNDONE_USE_CASE = AGENT_USE_CASE.model_copy(
    update={
        "version": 3,
        "schedule": SCHEDULED_BY_ALICE.model_copy(update={"day": "weekdays"}),
        "next_run_at": datetime(2026, 11, 5, 0, 0, tzinfo=UTC),
    }
)

# Alice set the agent workflow up as a draft that runs every Monday at 8:00 once it is on, and
# deployed it to live (ADR 0061).
SET_UP_OFF = CreateAgentUseCase(
    name=USE_CASE_NAME,
    instruction=INSTRUCTION,
    agents=[AgentChoice(card_id=AGENT_USE_CASE.agents[0].card_id, values=VALUES)],
    schedule=ScheduleIn(day="monday", at="08:00"),
)
# The Planner laid it out as an n8n workflow of its own, with an Ask an Approver step before the
# ticket, and the safety checker graded it (ENGINE-PLAN 2.5). The platform's n8n holds nothing of
# it until Deploy to live. The words are the set-up card's.
SET_UP_AT = datetime(2026, 11, 2, 1, 0, tzinfo=UTC)
LAID_OUT = check_draft(
    lay_out(
        LayoutPlan(
            AGENT_USE_CASE.use_case_id,
            USE_CASE_NAME,
            f"https://portal.example/workflows/{AGENT_USE_CASE.use_case_id}",
            Schedule("monday", "08:00", TEAM_TIME_ZONE.key),
            (PlannedAgent(VERSION_CHECKER_ID, "Version checker", tuple(VALUES.items()), True),),
            "wfErrorReporter01",
            TEAM_TIME_ZONE.key,
        )
    ),
    "wfErrorReporter01",
    TEAM_TIME_ZONE.key,
)
assert isinstance(LAID_OUT, Checked)
STEPS = [
    ApprovalStepView(write=step.write, kept=step.kept, words=step.words)
    for step in approval_steps(LAID_OUT.document)
]
SET_UP_IN_N8N = UseCaseCreated(
    use_case_id=AGENT_USE_CASE.use_case_id,
    version=1,
    grade="can_run",
    build_log=[
        BuildLineView(at=SET_UP_AT, kind="status", text=ADDING),
        *(
            BuildLineView(at=SET_UP_AT + timedelta(milliseconds=40), kind=kind, text=text)
            for kind, text in LAID_OUT.lines
        ),
        BuildLineView(at=SET_UP_AT + timedelta(milliseconds=60), kind="status", text=READY),
    ],
    blocks=blocks_of(LAID_OUT.document),
    approval_steps=STEPS,
)
DEPLOY_ID = "dep_01JPLANNERRELEASE"
APPROVAL_LINK = "/deploy-approvals/apr_01JPLANNERRELEASE"


def _deploy(state: str, approval: str = "asked", words: str | None = None) -> DeployView:
    approved = state in ("approved", "moved", "tested", "on") and approval == "asked"
    return DeployView.model_validate(
        {
            "deploy_id": DEPLOY_ID,
            "state": state,
            "approval": approval,
            "pressed_by": "Alice",
            "approved_by": "Bob" if approved else None,
            "approval_off_by": "Bob" if approval == "off" else None,
            "use_case_id": AGENT_USE_CASE.use_case_id
            if state in ("moved", "tested", "on", "test_failed")
            else None,
            "words": words,
            "stuck": False,
        }
    )


# Alice's layout on its way to live: ready to deploy, approval off, waiting for an Approver, being
# deployed, on, or back to her with the reason.
READY_TO_DEPLOY = PlannerDeployView(
    use_case_id=AGENT_USE_CASE.use_case_id,
    can_deploy=True,
    why_not_deploy=None,
    approval_off=False,
    needs=NEEDS_ONE,
    deploy=None,
    approval_link=None,
    approval_steps=STEPS,
)
PLANNER_DEPLOYS: dict[str, PlannerDeployView] = {
    "ready": READY_TO_DEPLOY,
    "approval-off": READY_TO_DEPLOY.model_copy(update={"approval_off": True, "needs": NORMAL_OFF}),
    "reads-only": READY_TO_DEPLOY.model_copy(update={"needs": READS_ONLY, "approval_steps": []}),
    "waiting": READY_TO_DEPLOY.model_copy(
        update={
            "can_deploy": False,
            "why_not_deploy": WAITS_FOR_AN_APPROVER,
            "deploy": _deploy("waiting"),
            "approval_link": APPROVAL_LINK,
        }
    ),
    "deploying": READY_TO_DEPLOY.model_copy(
        update={"can_deploy": False, "why_not_deploy": DEPLOYING, "deploy": _deploy("moved")}
    ),
    "on": READY_TO_DEPLOY.model_copy(update={"can_deploy": False, "deploy": _deploy("on")}),
    "on-approval-off": READY_TO_DEPLOY.model_copy(
        update={
            "can_deploy": False,
            "approval_off": True,
            "needs": NORMAL_OFF,
            "deploy": _deploy("on", "off"),
        }
    ),
    "test-failed": READY_TO_DEPLOY.model_copy(
        update={"deploy": _deploy("test_failed", words=never_live(TEST_FAILED))}
    ),
    "declined": READY_TO_DEPLOY.model_copy(
        update={"deploy": _deploy("declined", words="Too risky as it is")}
    ),
    "checks": READY_TO_DEPLOY.model_copy(
        update={
            "can_deploy": False,
            "why_not_deploy": fix_first(1),
            "checks": [
                CheckView(
                    state="not_found",
                    words="GitHub repository langchain-ai/langgraph not found.",
                    system="GitHub",
                    system_id=None,
                    setting=None,
                ),
                CheckView(
                    state="passed",
                    words="Jira project MOCK found",
                    system="Jira",
                    system_id=None,
                    setting=None,
                ),
            ],
        }
    ),
}
# Alice's workflow, off since Jira's address changed, on its way back: ready, waiting for an
# Approver, being deployed, on, back to her with the reason, or off for a change made in n8n.
JIRA_MOVED = MovedSystemView(
    system="Jira",
    was_address="https://acme.atlassian.net",
    was_account="ops@acme.test",
    address="https://acme-new.atlassian.net",
    account="ops@acme.test",
    less_access=False,
    key_removed=False,
)
READY_AGAIN = DeployAgainView(
    use_case_id=AGENT_USE_CASE.use_case_id,
    can_deploy=True,
    why_not_deploy=None,
    approval_off=False,
    needs=NEEDS_ONE,
    changed_in_n8n=False,
    through_sandbox=False,
    moved=[JIRA_MOVED],
    deploy=None,
    approval_link=None,
)
DEPLOY_AGAIN: dict[str, DeployAgainView] = {
    "ready": READY_AGAIN,
    "approval-off": READY_AGAIN.model_copy(update={"approval_off": True, "needs": NORMAL_OFF}),
    "waiting": READY_AGAIN.model_copy(
        update={
            "can_deploy": False,
            "why_not_deploy": WAITS_FOR_AN_APPROVER_AGAIN,
            "deploy": _deploy("waiting"),
            "approval_link": APPROVAL_LINK,
        }
    ),
    "deploying": READY_AGAIN.model_copy(
        update={
            "can_deploy": False,
            "why_not_deploy": DEPLOYING_AGAIN,
            "deploy": _deploy("moved"),
        }
    ),
    "on": READY_AGAIN.model_copy(
        update={"can_deploy": False, "moved": [], "deploy": _deploy("on")}
    ),
    "test-failed": READY_AGAIN.model_copy(
        update={"deploy": _deploy("test_failed", words=TEST_FAILED)}
    ),
    "nothing-moved": READY_AGAIN.model_copy(
        update={"can_deploy": False, "why_not_deploy": NOTHING_MOVED, "moved": []}
    ),
    "changed-in-n8n": READY_AGAIN.model_copy(
        update={
            "can_deploy": False,
            "why_not_deploy": CHANGED_IN_N8N,
            "changed_in_n8n": True,
            "through_sandbox": True,
        }
    ),
}
DRAFT_USE_CASE = AGENT_USE_CASE.model_copy(
    update={
        "state": "draft",
        "schedule": SCHEDULED_BY_ALICE,
        "next_run_at": None,
        "blocks": SET_UP_IN_N8N.blocks,
    }
)
TURNED_ON = DRAFT_USE_CASE.model_copy(
    update={
        "state": "on",
        "next_run_at": datetime(2026, 11, 9, 0, 0, tzinfo=UTC),
        "went_live": WentLiveView(approval="approved", by=UserId("bob"), off_since=None),
    }
)
LIVE_WITH_APPROVAL_OFF = TURNED_ON.model_copy(
    update={
        "went_live": WentLiveView(
            approval="off", by=UserId("bob"), off_since=datetime(2026, 11, 4, 2, 30, tzinfo=UTC)
        )
    }
)
"""Deployed to live while Bob had turned approval off (walk 4 of 4 Dec 2026, minor 12)."""
LIVE_READS_ONLY = TURNED_ON.model_copy(
    update={"went_live": WentLiveView(approval="not_needed", by=UserId("alice"), off_since=None)}
)
"""Deployed to live by Alice under Ask by risk: it only reads and reports (ADR 0070)."""
_STEPS = laid(resolve_old_incidents(20))
LIVE_ASKS_ABOVE = TURNED_ON.model_copy(
    update={
        "name": "Resolve old incidents",
        "instruction": "Every Monday at 9:00, resolve the PagerDuty incidents nobody touched for "
        "90 days",
        "plan": block_steps(_STEPS),
        "blocks": blocks_of(_STEPS),
        "agents": [],
    }
)
"""A live workflow whose Ask an Approver step asks only above 20 records (ADR 0070, section 5)."""


def lifecycle_fixtures() -> dict[str, WireModel | list[WireModel]]:
    return {
        "builder/use-case.paused.json": PAUSED,
        "builder/use-case.changed-outside.json": CHANGED_OUTSIDE,
        "builder/use-case.changed-outside.approval-off.json": CHANGED_OUTSIDE.model_copy(
            update={"deployed_without_approver": True}
        ),
        "builder/use-case.put-back.json": PUT_BACK,
        "builder/use-case.held.json": HELD,
        "builder/use-case.declined.json": DECLINED,
        "builder/use-case.waiting.json": WAITING,
        "builder/use-case.stopped.json": STOPPED,
        "watchlist/paused.json": PAUSED_WATCHLIST,
        "builder/use-case.deleted.json": DELETED,
        "builder/draft.in.json": DRAFT_IN,
        "builder/drafts.json": DRAFTS,
        "builder/schedule.in.json": UseCaseScheduleIn(
            day="monday",
            at="08:00",
            via="chat",
            expected_version=1,
            expected_schedule=ScheduleIn(day="weekdays", at="08:00"),
        ),
        "builder/undo.in.json": UndoIn(via="page"),
        "builder/use-case.versioned.json": VERSIONED,
        "builder/use-case.undone.json": UNDONE_USE_CASE,
        "builder/versions.json": VERSIONS,
        "builder/versions.undone.json": VERSIONS_UNDONE,
        "builder/versions.needs-two.json": VERSIONS_NEED_TWO,
        "builder/agent-use-case.off.in.json": SET_UP_OFF,
        "builder/agent-use-case.off.created.json": SET_UP_IN_N8N,
        "builder/use-case.draft.json": DRAFT_USE_CASE,
        "builder/use-case.turned-on.json": TURNED_ON,
        "builder/use-case.live-approval-off.json": LIVE_WITH_APPROVAL_OFF,
        "builder/use-case.live-reads-only.json": LIVE_READS_ONLY,
        "builder/use-case.ask-above.json": LIVE_ASKS_ABOVE,
        **{f"builder/planner-deploy.{name}.json": view for name, view in PLANNER_DEPLOYS.items()},
        **{f"builder/deploy-again.{name}.json": view for name, view in DEPLOY_AGAIN.items()},
    }
