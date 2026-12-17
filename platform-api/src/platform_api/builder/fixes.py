"""Fix it for me (ADR 0055, PR 6): the start of a fix, the fixed version it stores, and Deploy to
live for it (ADR 0061, DEPLOY-GATE-PLAN DG6).

The start. An Operator asks for a fix on a stopped run of a drafted workflow, set up from the
revision an Approver approved and still the version in use. platform-api writes the fix's start in
the run's log itself, as the coordinator, with who asked from the session, never from a caller.
Only once the log took it does it mint the fix's token, for the same deadline, and ask the agent
runtime to run the coordinator. Only one fix runs for a workflow at a time.

The store. The coordinator hands in a fixed version, which is stored under the fix's id, once:
asking again with the same version answers the same. It is stored only while the fix runs, with
no setting changed, the change inside the blocks where the run stopped, the checker's pass, and a
simulation platform-api ran itself that every scenario passed. A stored version waits for a yes
only once the fix's proposal names it, so a store that came back late, after the coordinator
gave up on it, never waits for a yes. The next start for the workflow drops it.

Deploy to live. A proposal the log took makes the fix ready, and an Operator presses Deploy to
live, filed under the fix's id. While approval is on, one Approver who isn't a party
decides: the person who asked, the person who answered its question, every author of the stopped
version and the person who pressed are its parties. The approval page shows code's evidence: the
change, the cause, each scenario's grade and code's checks. The AI's rewording of the report is
help for the reader, never the check. With the switch off, it goes at once. Then the fixed
version goes into n8n as the workflow's draft, beside the version in use, the one real test run
tries it, which writes nothing (ADR 0044), and only once it passed does it go live
(`BesideDeploys`). A no leaves the fix off. A new version of the workflow drops a fix that isn't
past its approval, and withdraws its request.

A hand-back. A fix never changes a setting. When the fix was handed back and the blocks where the
run stopped hold a place only a person fills, such as a repository or a Jira project, the fix
asks for it, one question at a time, as a drafted workflow does. The answer makes the fixed
version, which needs the same yes and the same test run."""

import asyncio
import hashlib
import json as plain_json
import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, LiteralString, Protocol, cast

import httpx
from pydantic import Field, JsonValue, ValidationError

from platform_api.builder.beside_deploys import NEWER_CAME_FIRST, NOT_TRIED, Beside, WentLive
from platform_api.builder.changes import CHANGE_PREFIX, in_short_of
from platform_api.builder.checks_before_deploy import ASK_NOW, Check, checks_wait
from platform_api.builder.deploy_decision import FOR_A_STOPPED_RUN
from platform_api.builder.deploys import AFTER_THE_MOVE, NEXT, Deploy, Deploys, Pressing, Stop
from platform_api.builder.drafted_settings import (
    PLACEHOLDER,
    Asking,
    SettingNow,
    Source,
    Sources,
    Unread,
    asking,
    counted,
    place_at,
    read_answer,
    settings_of,
    with_answer,
)
from platform_api.builder.drafted_views import (
    AfterYes,
    AfterYesView,
    CheckView,
    DeployNeedsView,
    FixApproversView,
    FixCheckView,
    FixEvidenceView,
    FixOfAChangeView,
    FixScenarioView,
    check_views,
)
from platform_api.builder.drafted_workflows import (
    BEFORE_THE_MOVE,
    DraftedWorkflows,
    FixLaid,
    NotFound,
    Refused,
    SideApproval,
    VersionPlan,
    answered_sources,
    as_presser,
    needs_view,
)
from platform_api.builder.explain import TooLongToSmooth, Wordings, to_smooth, view_of
from platform_api.builder.fix_parts import MOST_CALLS, FixRevisionOut, ModelCall, fix_token
from platform_api.builder.kept_keys import keys_kept_out
from platform_api.builder.lifecycle import is_paused, lifecycle_of
from platform_api.builder.stopped_reads import REPLAY_THE_STOP, StoppedReads
from platform_api.builder.versions import authors_from, changed_words
from platform_api.builder.versions import changes_between as differs_by
from platform_api.builder.workflow_report import WorkflowReport
from platform_api.db import Connection, Database, hold_workflow, json
from platform_api.monitoring import (
    ActivityEvent,
    FixData,
    FixDecidedData,
    FixHandBack,
    FixHandedBackData,
    FixHandoffData,
    FixOutcomeData,
    FixProposedData,
    FixRefused,
    FixStartedData,
    FixTriedData,
    FixWidening,
    RunCreatedData,
    a_field_is_missing,
    cause_words,
    current_failure,
    explain_failure,
    handed_back_words,
    inside_the_workflow,
    stop_kind,
)
from platform_api.monitoring import RunFailedData as StopData
from platform_api.orchestration import (
    EVENT_SUMMARY_LIMIT,
    GITHUB_RELEASES,
    MOST_EVENTS,
    STEP_APPROVERS,
    STOP_MESSAGE_LIMIT,
    TYPE_OF,
    Above,
    AgentRejected,
    AgentUnavailable,
    Approved,
    ApprovedSetUp,
    Block,
    CauseFound,
    Declined,
    DeployApprovals,
    DeployAsk,
    DrafterFacts,
    ExplainReworded,
    FixAccepted,
    FixAsked,
    FixStartRequest,
    ModelAccess,
    N8nError,
    PlanSetting,
    RunInN8n,
    SettingPlace,
    SetUpFinished,
    SetUpState,
    StoppedRun,
    Unreadable,
    WorkflowPlan,
    approvers_of,
    guarded_by_asks,
    number_of,
    workflow_digest,
)
from platform_api.shared import (
    OLD_VERSION_NOT_DEPLOYED,
    VERSION_FAILED_CHECK,
    VERSION_NOT_DEPLOYED,
    ApprovalId,
    Digest,
    Principal,
    RunId,
    UserId,
    as_said_now,
    new_id,
)
from platform_api.wire import FixOffer, WireIn, WireModel

log = logging.getLogger(__name__)

FIX_TIME_LIMIT: Final = timedelta(minutes=20)
WORK_EVERY: Final = timedelta(seconds=5)
ASKED_KINDS: Final = frozenset({"repository", "jira_project"})
"""The places a hand-back asks a person for: a fix never changes them (ADR 0055, PR 4)."""
CALL_COLUMNS: Final[Mapping[ModelCall, LiteralString]] = {
    "writer": "writer_calls",
    "explainer": "explainer_calls",
}

# The words people see. Each is listed under "Words to confirm" in the pull request.
OFF: Final = "Fix it for me isn’t turned on here."
NO_MODEL: Final = "Fix it for me needs an AI model, and none is connected yet."
NOT_STOPPED: Final = "This run isn’t stopped, so there’s nothing to fix."
NOT_IN_THE_WORKFLOW: Final = (
    "The cause isn’t in the workflow’s own settings or wiring, so a fix can’t help."
)
FAILED_THE_CHECK: Final = (
    "This version didn’t pass the safety check, so no run started. "
    "A fix can’t help. Change the version with Open in n8n instead."
)
CODE_IS_ITS_OWN: Final = "A fix can’t change a block’s code. Change it with Open in n8n instead."
NOT_ITS_KIND: Final = "A fix can’t change this kind of block. Change it with Open in n8n instead."
STOPPED_BEFORE_ANY_STEP: Final = (
    "The live check stopped this try before any step ran, so a fix can’t help. The stop says "
    "who can fix it."
)
"""ADR 0067, section 8: a fix needs a block that failed, and no block ran."""
NOT_LIVE_YET: Final = (
    "This version isn’t live yet, so a fix can’t help. Change it with Open in n8n."
)
NOT_DEPLOYED: Final = f"{VERSION_NOT_DEPLOYED.removesuffix('.')}, so a fix can’t help."
"""A run stopped at its first call because the version that ran isn't live (W16d, follow-up 8),
in the run page's words for that stop. The run's own next step says what to do."""
NOT_DEPLOYED_STOPS: Final = frozenset({VERSION_NOT_DEPLOYED, OLD_VERSION_NOT_DEPLOYED})
DRAFT_NOT_LIVE: Final = "This draft isn’t live yet, so a fix can’t help. Edit it, then deploy it."
"""A run of a new workflow's draft, which never went live: its own Edit changes it, and a fix goes
live beside a version in use, which a draft doesn't have (ADR 0055, amended 6 Dec 2026)."""
DRAFT_RAN_LIVE_NOW: Final = (
    "This test ran a draft. The workflow is live now, so change it with Open in n8n."
)
"""A draft's test run, after the workflow went live (the Fable review of D4, m2). It stays
refused, since it ran no version that was ever in use, and the live workflow changes through a
sandbox copy."""
VERSION_UNKNOWN: Final = (
    "The platform can’t tell which version this run used, so a fix can’t start. Change it through "
    "a copy in n8n instead."
)
CHANGE_INSTEAD: Final = frozenset(
    {
        CODE_IS_ITS_OWN,
        NOT_ITS_KIND,
        FAILED_THE_CHECK,
        NOT_LIVE_YET,
        VERSION_UNKNOWN,
        DRAFT_RAN_LIVE_NOW,
    }
)
"""The refusals whose cause a person can change through a sandbox copy, though a fix can't."""
FIXABLE_KINDS: Final = frozenset(
    {
        "CUSTOM.wabAgent",
        "CUSTOM.wabProposeChange",
        "CUSTOM.wabRead",
        "CUSTOM.wabTell",
        "n8n-nodes-base.filter",
        "n8n-nodes-base.github",
        "n8n-nodes-base.httpRequest",
        "n8n-nodes-base.if",
        "n8n-nodes-base.set",
        "n8n-nodes-base.slack",
    }
)
"""The block types whose settings the runtime's scope check lets a fix change (its
fixing/scope.py MAY_CHANGE, through contracts/fixtures/agent/fix-scope.json). A test holds the
two together. A fix never changes code, a query or a command."""
CANT_TELL_OFFER: Final = "The platform couldn’t tell whether a fix can start. Try again soon."
STILL_ENDING: Final = "Its check is still ending. Try again in a moment."
"""A change's test run failed, but its deploy hasn't settled it as "The test run didn't pass"
yet (the Fable review of D4, m4). It asks to wait, never to change it through a sandbox copy."""
MODEL_CHECK_FOR: Final = timedelta(seconds=30)
"""A read of the run asks whether a model is set at most this often, and never opens its key."""
NOT_HELD: Final = (
    "Fix it for me works only on a version the platform made or approved, and this run’s "
    "version wasn’t."
)
CANT_TELL: Final = "The platform can’t tell where the run stopped, so it can’t be fixed."
NEWER: Final = (
    "The workflow has a newer version since this run, so there’s nothing to fix in this run."
)
BUSY: Final = "A fix for this workflow is already under way."
DRAFTING: Final = "Drafting a fix. Nothing changes until it is deployed to live."
READY: Final = "The fix is ready. Deploy it to live to try it with a check, which writes nothing."
WAITING: Final = "Waiting for approval. Nothing changes until an Approver approves it."
APPROVED: Final = (
    "An Approver approved it. Deploy it to live to try the fix with a check, which writes nothing."
)
TESTING: Final = "Trying the fix with a check, which writes nothing."
ON: Final = "The fix passed its check, so the workflow is back on with it."
ON_PAUSED: Final = (
    "The fix passed its check and is saved. The workflow stays paused, so the fix runs once "
    "someone resumes it."
)
READ_LIST: Final = (
    "Once it is deployed to live, {places} joins the team’s list of repositories any workflow may "
    "read."
)
READ_BLOCK: Final = TYPE_OF["read"]
TEST_FAILED: Final = "The check stopped, so the fix wasn’t turned on. The workflow stays as it was."
HANDED_BACK: Final = "I couldn’t fix this. Here’s the cause and what I tried."
"""The team lead's own words (ADR 0055, section 5)."""
DECLINED: Final = "An Approver said no, so the fix never went live. The workflow stays as it was."
EXPIRED: Final = (
    "Nobody approved it in time, so the fix never went live. The workflow stays as it was."
)
STALE: Final = "The workflow changed since, so this fix was dropped. Ask for a fix again."
NEVER_PROPOSED: Final = "This fix ended before it was handed in, so it was dropped."
DISCARDED: Final = "This fix was discarded and never went live. The workflow stays as it was."
DISCARD_WHILE_DRAFTING: Final = (
    "The fix is still being drafted. You can discard it once it’s ready, or it ends by itself."
)
DISCARD_DECIDED: Final = "An Approver already decided on this fix, so it can’t be discarded now."
YES_FIRST: Final = "The fix isn’t ready to deploy yet."
ANOTHER_GOING: Final = "Another version of it is being deployed to live now."
FLAGGED: Final = (
    "It can’t run on this platform under today’s rules, so it can’t be approved now. Ask for a "
    "fix again."
)
ENDED: Final = "The fix ended, so nothing was stored."
UNPROVEN: Final = "No check here passed every case on this version, so it wasn’t stored."
SETTING: Final = "A fix can’t change a setting."
OUTSIDE: Final = "The change reaches past the blocks where the run stopped, so it wasn’t stored."
UNSAFE: Final = "It doesn’t pass the safety check, so it wasn’t stored."
NOT_READY: Final = "n8n isn’t ready, so nothing was stored. Try again."
NOT_THE_STORED: Final = "The proposal isn’t the version stored for this fix."
NO_QUESTION: Final = "There’s no question to answer for this fix."
IN_SHORT: Final = FOR_A_STOPPED_RUN
"""The Teams card's In short, shown whether or not the card still asks, so it asks nothing. The
card's own asking line says nothing goes live until an Approver approves it."""
IN_SHORT_OF_A_CHANGE: Final = "A fix for a change that didn’t pass its check."
"""The In short of a fix of a change, which the change's own In short follows."""
OF_A_CHANGE: Final = "Fixes a change that didn’t pass its check."
"""What the approval page says of a fix of a change, which leads with the change's edits."""
FIX_NAME: Final = "a fix for {name}"
"""How the Teams card names it: "Alice asks to set up a fix for Release check."."""
CHECK_WORDS: Final[Mapping[str, str]] = {
    "inside_the_failed_part": "The change stays inside the blocks where the run stopped.",
    "every_scenario_passed": "All cases passed.",
    "safety_check": "It passes the safety check.",
    "settings_unchanged": "No setting a person filled changed.",
    "approvers_kept": "No Ask an Approver step was removed or asks fewer Approvers.",
}
FAILED_CHECK_WORDS: Final[Mapping[str, str]] = {
    "inside_the_failed_part": "The change reaches past the blocks where the run stopped.",
    "every_scenario_passed": (
        "Practice didn’t show that every case passed and that a case ran the blocks where the "
        "run stopped."
    ),
    "safety_check": "It fails the safety check.",
    "settings_unchanged": "A setting a person filled changed.",
    "approvers_kept": "An Ask an Approver step was removed or asks fewer Approvers.",
}


OF_A_CHANGE_CHECK_WORDS: Final[Mapping[bool, str]] = {
    True: "The fix stays inside the blocks where the change’s check stopped.",
    False: "The fix reaches past the blocks where the change’s check stopped.",
}
"""The scope line of a fix of a change, which is about the fix against the change: the other lines
are measured against the version in use, the change's edits included."""


def fix_check_words(check: str, passed: bool, of_a_change: bool = False) -> str:
    """The words for a fix's check say what happened, so they never disagree with its badge."""
    if of_a_change and check == "inside_the_failed_part":
        return OF_A_CHANGE_CHECK_WORDS[passed]
    return (CHECK_WORDS if passed else FAILED_CHECK_WORDS)[check]


DROPPED_WORDS: Final[Mapping[str, str]] = {
    "declined": DECLINED,
    "expired": EXPIRED,
    "stale": STALE,
    "never_proposed": NEVER_PROPOSED,
    "discarded": DISCARDED,
}

type FixState = Literal[
    "drafting",
    "ready",
    "waiting",
    "approved",
    "testing",
    "on",
    "test_failed",
    "handed_back",
    "declined",
    "dropped",
]
type TriedResult = Literal["turned_on", "kept_paused", "test_failed", "not_put_live"]
DEPLOYS: Final[frozenset[FixState]] = frozenset({"ready", "waiting", "approved", "testing"})
"""The states whose view says why Deploy to live can't be pressed, when it can't."""
DISCARDS: Final[frozenset[FixState]] = frozenset({"ready", "waiting", "handed_back"})
"""The states a fix may be discarded in: nobody has decided on it, and nothing is moving."""
OVER: Final[frozenset[FixState]] = frozenset({"on", "test_failed", "declined", "dropped"})
BUSY_STATES: Final[frozenset[FixState]] = frozenset(
    {"drafting", "ready", "waiting", "approved", "testing"}
)
STATE_WORDS: Final[Mapping[FixState, str]] = {
    "drafting": DRAFTING,
    "ready": READY,
    "waiting": WAITING,
    "approved": APPROVED,
    "testing": TESTING,
    "on": ON,
    "test_failed": TEST_FAILED,
    "handed_back": HANDED_BACK,
    "declined": DECLINED,
}


# What the routes answer


class FixChoiceView(WireModel):
    value: str
    label: str


class FixQuestionView(WireModel):
    """The one setting a handed-back fix asks a person for, in code's fixed words."""

    setting: str
    key: str = Field(description="The short words before the question, as GitHub or Jira.")
    words: str
    choices: list[FixChoiceView]
    typed: str | None = Field(description="The words on the button that opens a box to type in.")
    waits: str | None = Field(description="Why it can't be answered now.")


class FixView(WireModel):
    fix_id: str
    run_id: str
    use_case_id: str
    name: str = Field(description="The workflow's name.")
    state: FixState
    said: str = Field(description="The state in code's own words.")
    asked_by: str
    asked_by_name: str
    ends_by: datetime = Field(description="When the coordinator stops, at most 20 minutes in.")
    approval_id: str | None = Field(description="Its deploy approval, once it waits for approval.")
    question: FixQuestionView | None = Field(
        description="The setting a handed-back fix asks for, which a fix never changes itself."
    )
    can_deploy: bool = Field(description="Whether you can press Deploy to live now.")
    why_not_deploy: str | None = Field(
        description="Why Deploy to live can't be pressed now, in words to show. Null while the "
        "fix is drafting, or once it is over."
    )
    approval_off: bool = Field(
        description="Approval is off, so Deploy to live puts it live with no Approver."
    )
    needs: DeployNeedsView | None = Field(
        default=None,
        description="How many Approvers a press asks now, and why when it is two. Null when there "
        "is no version to deploy.",
    )
    can_discard: bool = Field(
        description="Whether an Operator can discard it now: nobody has decided on it, and it "
        "isn't being drafted or deployed."
    )
    checks: list[CheckView] = Field(
        default_factory=list[CheckView],
        description="Checks before deploy, as the draft card shows them (DG15): one line per "
        "place its settings name and per system n8n's own blocks call. Only while it is ready or "
        "approved and waits for a press.",
    )
    why_handed_back: str | None = Field(
        default=None,
        description="Why it was handed back, in the words its hand-back says in the run's "
        "history. Null while it isn't handed back, and for one whose reason wasn't kept, as one "
        "that only ran out of time, whose run's history says why.",
    )


class FixAnswerIn(WireIn):
    setting: str = Field(min_length=1, max_length=120)
    choice: str | None = Field(default=None, max_length=200)
    typed: str | None = Field(default=None, min_length=1, max_length=200)


class NotStored(Exception):
    """Why a fixed version or a proposal of it was refused, with the status the route answers."""

    def __init__(self, words: str, status: int = 422) -> None:
        super().__init__(words)
        self.words = words
        self.status = status


@dataclass(frozen=True)
class FixSettings:
    on: bool
    """FIX_MODEL: off, nobody can start a fix."""
    signing_key: str = field(repr=False)
    platform_url: str
    """platform-api's own address, where the coordinator's calls go."""


# What the fixes reach


class FixActivity(Protocol):
    async def note_fix(self, run_id: RunId, data: FixData) -> FixRefused | None: ...

    async def note_fix_outcome(self, run_id: RunId, data: FixOutcomeData) -> FixRefused | None: ...

    async def read_after(self, run_id: RunId, after: int) -> list[ActivityEvent]: ...


class RunRecords(Protocol):
    async def read(self, run_id: RunId) -> RunInN8n | None: ...


class FixModels(Protocol):
    async def access(self) -> ModelAccess | None: ...


class FixRuntime(Protocol):
    async def start_fix(
        self, request: FixStartRequest
    ) -> FixAccepted | AgentUnavailable | AgentRejected: ...


# One fix, as it is kept


@dataclass(frozen=True)
class _TriedChange:
    """The change whose Deploy to live tried, as its own test run, the version a stopped run ran
    (ADR 0055, amended 6 Dec 2026)."""

    change_id: str
    base_version: int
    """The version in use it was made from, which a fix of it goes live beside."""
    base_digest: str
    digest: str
    """The digest of the change's version, which its deploy named and its test run ran."""


@dataclass(frozen=True)
class _ChangeDocument:
    by: UserId
    document: dict[str, Any]


@dataclass(frozen=True)
class _Ready:
    """What a start has read and checked before it writes anything."""

    events: Sequence[Any]
    created: RunCreatedData
    failure: Any
    model: ModelAccess | None
    ran: VersionPlan
    stopped_at: list[str]
    change: _TriedChange | None = None


@dataclass(frozen=True)
class FixRow:
    fix_id: str
    run_id: RunId
    use_case_id: str
    drafted_id: str | None
    """The drafted workflow its stopped version came from. None for a Planner layout."""
    name: str
    stopped_version: int
    stopped_at: tuple[str, ...]
    stop: StoppedRun
    asked_by: UserId
    asked_by_name: str
    started_at: datetime
    ends_by: datetime
    plan: WorkflowPlan | None
    document: dict[str, Any] | None
    digest: str | None
    version: int | None
    cause: CauseFound | None
    made_by: Literal["fix_drafter", "answer"] | None
    answered_by: UserId | None
    stored_at: datetime | None
    proposed_at: datetime | None
    approval_id: str | None
    handed_back_at: datetime | None
    handed_back_why: FixHandBack | None
    refused_by: FixWidening | None
    """How the scope check found the draft it refused widened the change."""
    approved_at: datetime | None
    dropped_at: datetime | None
    dropped_why: str | None
    simulated: dict[str, dict[str, dict[str, Any]]]
    test_run_id: str | None
    test_draft: str | None
    testing_by: UserId | None
    testing_at: datetime | None
    turned_on_at: datetime | None
    test_failed_at: datetime | None
    turn_on_problem: str | None
    stays_paused: bool
    change_id: str | None = None
    """The change whose deploy's test run it fixes (ADR 0055, amended 6 Dec 2026). Its stopped
    version is then the version in use the change was made from, and it starts from the
    change's version. None for a fix of a version that ran live."""
    deploy: Deploy | None = None
    """Its newest deploy, which holds where it stands from Deploy to live on."""


ON_ITS_WAY: Final[Mapping[str, FixState]] = {
    "pressed": "waiting",
    "waiting": "waiting",
    "approved": "testing",
    "approval_off": "testing",
    "approval_not_needed": "testing",
    "moved": "testing",
    "tested": "testing",
    "on": "on",
    "test_failed": "test_failed",
    "failed": "test_failed",
    "declined": "declined",
    "withdrawn": "dropped",
    "expired": "dropped",
}
"""A fix's state while its deploy says where it stands, until the fix keeps the outcome."""


def fix_state(row: FixRow, now: datetime) -> FixState:
    """One state for each fix, from what was kept and its deploy: the same words everywhere. A
    fix approved before Deploy to live waits as approved for someone to press it."""
    if row.dropped_why == "declined":
        return "declined"
    if row.dropped_at is not None:
        return "dropped"
    if row.turned_on_at is not None:
        return "on"
    if row.test_failed_at is not None:
        return "test_failed"
    if row.deploy is not None and row.deploy.held_for_a_press:
        return "approved"
    if row.deploy is not None:
        return ON_ITS_WAY[row.deploy.state]
    if row.proposed_at is not None:
        return "ready"
    if row.handed_back_at is not None or now >= row.ends_by:
        return "handed_back"
    return "drafting"


def _tried_to_move(setting: PlanSetting, stopped: WorkflowPlan, refused: WorkflowPlan) -> bool:
    """Whether the refused draft names another place than the stopped version, where the setting
    stands."""
    for fill in setting.fills:
        there = _stands_at(refused, fill)
        if there is not None and there != _stands_at(stopped, fill):
            return True
    return False


def _stands_at(plan: WorkflowPlan, fill: SettingPlace) -> object:
    """The value at the place, the setting's own when its placeholder stands there."""
    block = next((b for b in plan.blocks if b.name == fill.block), None)
    value = None if block is None else place_at(block.parameters, fill.parameter)
    held = PLACEHOLDER.fullmatch(value) if isinstance(value, str) else None
    if held is None:
        return value
    return next((s.value for s in plan.settings if s.id == held.group(1)), None)


def _offers_only_its_own(shown: Asking, value: str | None) -> bool:
    return (
        bool(shown.choices)
        and shown.typed is None
        and all(choice.value == value for choice in shown.choices)
    )


def said(row: FixRow, state: FixState) -> str:
    if state == "testing" and row.deploy is not None and row.deploy.gave_up:
        return NOT_TRIED
    if state == "dropped":
        return DROPPED_WORDS.get(row.dropped_why or "", STALE)
    if state == "test_failed" and row.turn_on_problem:
        return row.turn_on_problem
    if state == "on" and row.stays_paused:
        return ON_PAUSED
    return STATE_WORDS[state]


AFTER_YES: Final[Mapping[FixState, AfterYes]] = {
    "approved": "approved",
    "testing": "testing",
    "on": "live",
    "test_failed": "test_failed",
    "declined": "ended",
    "dropped": "ended",
}


def after_yes(row: FixRow, now: datetime) -> AfterYesView:
    """Where the fix stands after its yes, in the words its run's page says. A yes the set-up job
    hasn't brought to the fix yet reads as approved."""
    state = fix_state(row, now)
    if state not in AFTER_YES:
        state = "approved"
    return AfterYesView(state=AFTER_YES[state], words=said(row, state))


def plan_key(plan: WorkflowPlan) -> str:
    """The key a simulation of this plan is kept under, the same for the same plan."""
    return hashlib.sha256(plan.model_dump_json().encode()).hexdigest()


def unreached(
    results: Mapping[str, Mapping[str, Any]] | None, changed: Iterable[str], part: Iterable[str]
) -> set[str]:
    """The blocks a fix must reach that no case reached on a plan. A block it `changed` counts
    as reached only once a case kept now ran it. A block of the failed `part` counts as
    unreached when a simulation of the plan listed it as one no case reached and no case kept
    now ran it: practice never lists a pinned block, or one after a write, as it never runs
    them. A case that doesn't say what it ran and missed leaves every block unreached."""
    found = list((results or {}).values())
    if any("not_reached" not in r for r in found):
        return {*changed, *part}
    missed = {str(name) for r in found for name in r["not_reached"]}
    ran = {str(name) for r in found for name in r.get("ran", ())}
    return (set(changed) - ran) | ((missed - ran) & set(part))


def all_clear(
    results: Mapping[str, Mapping[str, Any]] | None, changed: Iterable[str], part: Iterable[str]
) -> bool:
    """The one rule a fix or a refinement is proven by, as the team lead chose on 12 Dec 2026:
    every case was tried and passed, a case ran each block it `changed`, and a case reached each
    block of the failed `part` (`unreached`). Any other step no case reached doesn't count."""
    found = list((results or {}).values())
    passed = bool(found) and all(r.get("verdict") == "passed" for r in found)
    return passed and not unreached(results, changed, part)


def proven(
    results: Mapping[str, Mapping[str, Any]] | None, changed: Iterable[str], part: Iterable[str]
) -> bool:
    """All clear, the coordinator's replay of the stop among the cases that passed."""
    replayed = (results or {}).get(REPLAY_THE_STOP, {}).get("verdict") == "passed"
    return replayed and all_clear(results, changed, part)


def _reads(plan: WorkflowPlan) -> set[str]:
    """The repositories the plan's Read blocks read, with each setting's value put in."""
    resolved = _resolved(plan)
    return {
        str(resolved[block.name].get("place"))
        for block in plan.blocks
        if block.type == READ_BLOCK
        and resolved[block.name].get("source") == GITHUB_RELEASES
        and isinstance(resolved[block.name].get("place"), str)
    }


def _read_list(stopped: WorkflowPlan, fixed: WorkflowPlan) -> str | None:
    """What the fixed version adds to the team's read list once it is tried, in code's words."""
    added = sorted(_reads(fixed) - _reads(stopped))
    if not added:
        return None
    return READ_LIST.format(places=" and ".join(f"“{place}”" for place in added))


def settings_kept(stopped: WorkflowPlan, fixed: WorkflowPlan) -> bool:
    """Every setting as it was: its id, kind, value and mark, where it says it fills, and each
    placeholder at the same block and parameter path. A fix that moves a placeholder elsewhere,
    and writes a value where it stood, changes a setting a person filled."""

    def kept(plan: WorkflowPlan) -> object:
        settings = sorted(
            (s.id, s.kind, s.value, s.mark, sorted((f.block, f.parameter) for f in s.fills))
            for s in plan.settings
        )
        placed = sorted(
            (block.name, path, found)
            for block in plan.blocks
            for path, value in _leaves(block.parameters).items()
            if isinstance(value, str)
            for found in PLACEHOLDER.findall(value)
        )
        return settings, placed

    return kept(stopped) == kept(fixed)


def _leaves(value: object, path: str = "") -> dict[str, object]:
    """Each value by its path. A block with no parameters has no values, and an empty object
    inside one is a value."""
    if isinstance(value, dict) and (value or not path):
        found: dict[str, object] = {}
        for key, inner in cast(dict[str, object], value).items():
            found |= _leaves(inner, f"{path}.{key}" if path else key)
        return found
    return {path: value}


def _filled(plan: WorkflowPlan) -> dict[str, dict[str, JsonValue]]:
    """Each block's parameters, with each setting's value where its placeholder stands."""
    values = {s.id: s.value for s in plan.settings if s.value is not None}

    def filled(value: JsonValue) -> JsonValue:
        match value:
            case str():
                return PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), value)
            case dict():
                return {k: filled(v) for k, v in value.items()}
            case list():
                return [filled(v) for v in value]
            case _:
                return value

    return {b.name: {k: filled(v) for k, v in b.parameters.items()} for b in plan.blocks}


def _resolved(plan: WorkflowPlan) -> dict[str, dict[str, object]]:
    """Each block's parameters by path, as the run reads them."""
    return {name: _leaves(parameters) for name, parameters in _filled(plan).items()}


def changes_between(stopped: WorkflowPlan, fixed: WorkflowPlan) -> list[str]:
    """What the fix changed, block by block, as the run reads it, in the words a change approval
    uses (`changed_words`): a value only where its allow-list shows it. A step's Approver count
    has a row of its own (`approvers_between`)."""
    before, after = _filled(stopped), _filled(fixed)
    kinds = {b.name: b.type for b in stopped.blocks}
    lines: list[str] = []
    for block in fixed.blocks:
        was, now = before.get(block.name, {}), after[block.name]
        if block.type == TYPE_OF["ask"]:
            was, now = _without(was, STEP_APPROVERS), _without(now, STEP_APPROVERS)
        if was != now:
            kind = kinds.get(block.name, block.type)
            old, new = Block(block.name, kind, was), Block(block.name, block.type, now)
            lines.append(changed_words(block.name, old, new))
    return lines


def _without(parameters: Mapping[str, JsonValue], key: str) -> dict[str, JsonValue]:
    return {k: v for k, v in parameters.items() if k != key}


@dataclass(frozen=True)
class AskNow:
    """An Ask an Approver step as a plan lays it out."""

    approvers: int
    number: int | None
    """The number of records written in it, used or not (ADR 0070, section 5)."""
    above: int | None
    """The number in use. None when the step asks on each run."""

    def asks_less_often_than(self, was: AskNow) -> bool:
        """Its number is higher, or it has one where the step asked on each run."""
        return any(
            now is not None and (before is None or now > before)
            for before, now in ((was.number, self.number), (was.above, self.above))
        )


def asks_of(plan: WorkflowPlan, sources: Sources) -> dict[str, AskNow]:
    """Each Ask an Approver step as it is laid out. Whether its number is in use is read from the
    whole plan, since a value in another block can decide it."""
    laid = counted(plan, sources)
    filled = _filled(laid)
    try:
        when = {g.ask: g.when for g in guarded_by_asks(_drawn(laid, filled))}
    except Unreadable:
        when = {}
    steps: dict[str, AskNow] = {}
    for name in (b.name for b in plan.blocks if b.type == TYPE_OF["ask"]):
        number, above = number_of(filled[name]), when.get(name)
        steps[name] = AskNow(
            approvers_of(filled[name]),
            number if isinstance(number, int) else None,
            above.records if isinstance(above, Above) else None,
        )
    return steps


def _drawn(plan: WorkflowPlan, filled: Mapping[str, Mapping[str, JsonValue]]) -> dict[str, object]:
    """The plan's blocks and wires as an n8n workflow holds them."""
    exits: dict[str, list[list[Mapping[str, object]]]] = {}
    for wire in plan.wires:
        outputs = exits.setdefault(wire.from_block, [])
        outputs.extend([] for _ in range(wire.exit_index + 1 - len(outputs)))
        target = {"node": wire.to_block, "type": "main", "index": wire.input_index}
        outputs[wire.exit_index].append(target)
    return {
        "nodes": [
            {"name": b.name, "type": b.type, "typeVersion": b.version, "parameters": filled[b.name]}
            for b in plan.blocks
        ],
        "connections": {name: {"main": outputs} for name, outputs in exits.items()},
    }


def approvers_kept(
    stopped: WorkflowPlan, fixed: WorkflowPlan, was: Sources, now: Sources | None = None
) -> bool:
    """Every Ask an Approver step of the stopped version is still there, asks at least as many
    Approvers, and asks as often: a step a person chose stays binding (ADR 0061), so no model
    lowers it. A plan has no way to turn a block off, so a step turned off is a step gone."""
    after = asks_of(fixed, was if now is None else now)
    return all(
        step in after
        and after[step].approvers >= before.approvers
        and not after[step].asks_less_often_than(before)
        for step, before in asks_of(stopped, was).items()
    )


def approvers_between(
    stopped: WorkflowPlan, fixed: WorkflowPlan, was: Sources, now: Sources
) -> list[FixApproversView]:
    before = asks_of(stopped, was)
    return [
        FixApproversView(
            step=step,
            before=before[step].approvers,
            after=after.approvers,
            above_before=before[step].above,
            above_after=after.above,
        )
        for step, after in asks_of(fixed, now).items()
        if step in before
        and (after.approvers != before[step].approvers or after.asks_less_often_than(before[step]))
    ]


def changed_blocks(stopped: WorkflowPlan, fixed: WorkflowPlan) -> set[str]:
    """The blocks whose values differ, and any block one plan has that the other lacks."""
    before, after = _resolved(stopped), _resolved(fixed)
    return {name for name in set(before) | set(after) if before.get(name) != after.get(name)}


def same_shape(stopped: WorkflowPlan, fixed: WorkflowPlan) -> bool:
    """The same name, the same blocks of the same types and versions, and the same wires: a fix
    changes only values inside blocks, as the runtime's scope check holds it to."""

    def shape(plan: WorkflowPlan) -> object:
        blocks = sorted((b.name, b.type, str(b.version)) for b in plan.blocks)
        wires = sorted(
            plain_json.dumps(w.model_dump(mode="json"), sort_keys=True) for w in plan.wires
        )
        return plan.name, blocks, wires

    return shape(stopped) == shape(fixed)


# The service


class Fixes:
    def __init__(
        self,
        db: Database,
        activity: FixActivity,
        records: RunRecords,
        drafted: DraftedWorkflows,
        approvals: DeployApprovals,
        runtime: FixRuntime,
        models: FixModels,
        deploys: Deploys,
        settings: FixSettings,
        wordings: Wordings | None = None,
        stopped: StoppedReads | None = None,
    ) -> None:
        """`stopped` is what a stopped run read. Without it, practice plays made-up data, and a
        stop for a missing field gets no fix."""
        self._stopped = stopped
        self._db = db
        self._log = activity
        self._records = records
        self._drafted = drafted
        self._approvals = approvals
        self._runtime = runtime
        self._models = models
        self._deploys = deploys
        self.settings = settings
        self._wordings = wordings
        self._wake = asyncio.Event()
        self._model_seen: tuple[datetime, bool] | None = None

    # The start

    async def start(self, run_id: RunId, asker: Principal) -> FixView | Refused | NotFound:
        """Starts a fix on a stopped run for an Operator, whom the route checked."""
        ready = await self._preflight(run_id, for_offer=False)
        if not isinstance(ready, _Ready):
            return ready
        model = ready.model
        assert model is not None
        events, created, failure, ran, stopped_at = (
            ready.events,
            ready.created,
            ready.failure,
            ready.ran,
            ready.stopped_at,
        )
        facts = await self._drafted.drafter_facts()
        await self.reconcile(created.use_case_id)
        stop = StoppedRun(
            stage=failure.data.stage,
            reason=failure.data.reason,
            retryable=failure.data.retryable,
            message=failure.data.message[:STOP_MESSAGE_LIMIT],
            block=failure.data.block,
            own_error=failure.data.own_error,
        )
        begun = await self._begin(run_id, created, ran, stopped_at, stop, asker, ready.change)
        if not isinstance(begun, FixRow):
            return begun
        # The log took the start, so the token may be minted, for the same deadline.
        token = fix_token(self.settings.signing_key, run_id, begun.fix_id, begun.ends_by)
        asked = FixStartRequest(
            run_id=run_id,
            request=FixAsked(
                fix_id=begun.fix_id,
                asked_by=asker.user_id,
                asked_by_name=begun.asked_by_name,
                ends_by=begun.ends_by,
                stop=stop,
                version=ran.plan,
                stopped_at=stopped_at,
                fields=await self._fields(begun.fix_id),
            ),
            events=[e.summary[:EVENT_SUMMARY_LIMIT] for e in events][-MOST_EVENTS:],
            facts=facts,
            model=model,
            platform_url=self.settings.platform_url,
            token=token,
        )
        answer = await self._runtime.start_fix(asked)
        if not isinstance(answer, FixAccepted):
            log.warning("fix %s: the runtime didn't take it: %s", begun.fix_id, answer.detail)
            await self.note_fix(run_id, FixHandedBackData(fix_id=begun.fix_id, why="gave_up"))
        log.info("%s asked for fix %s on %s", asker.user_id, begun.fix_id, run_id)
        return await self._viewed(begun.fix_id, asker)

    async def _fields(self, fix_id: str) -> dict[str, list[str]]:
        """The names of the fields each read passed on, for the Fix drafter. A fix goes on without
        them when n8n doesn't say."""
        try:
            reads = () if self._stopped is None else await self._stopped.of_fix(fix_id)
        except (N8nError, httpx.HTTPError, ValueError) as error:
            log.warning("fix %s: couldn't read the stopped run: %s", fix_id, type(error).__name__)
            return {}
        return {read.block: list(read.fields) for read in reads if read.block is not None}

    async def offer(self, run_id: RunId) -> FixOffer:
        """Whether a fix could start on this stopped run now, in the words start would refuse
        with. It reads only, so it writes no event and keeps no row."""
        try:
            return await self._offer(run_id)
        except Exception:
            log.warning("fix offer for %s: couldn't be worked out", run_id, exc_info=True)
            return FixOffer(can=False, why_not=CANT_TELL_OFFER)

    async def _offer(self, run_id: RunId) -> FixOffer:
        ready = await self._preflight(run_id, for_offer=True)
        if isinstance(ready, NotFound):
            return FixOffer(can=False, why_not=NOT_STOPPED)
        if isinstance(ready, Refused):
            instead = "change" if ready.words in CHANGE_INSTEAD else None
            return FixOffer(can=False, why_not=ready.words, instead=instead)
        async with self._db.connection("builder") as conn:
            refused = await self._workflow_refusal(
                conn, ready.created, ready.ran, self._db.clock(), ready.change
            )
        if refused is None:
            return FixOffer(can=True, why_not=None)
        return FixOffer(
            can=False, why_not=NOT_STOPPED if isinstance(refused, NotFound) else refused.words
        )

    async def _model_is_set(self) -> bool:
        """Whether a model is connected, asked afresh at most every half minute. The run is read
        every few seconds, and opening the saved key each time is more than a read needs."""
        now = self._db.clock()
        if self._model_seen is not None and now - self._model_seen[0] < MODEL_CHECK_FOR:
            return self._model_seen[1]
        is_set = await self._models.access() is not None
        # Only a yes is kept, so connecting a model shows at once.
        self._model_seen = (now, True) if is_set else None
        return is_set

    async def _preflight(self, run_id: RunId, *, for_offer: bool) -> _Ready | Refused | NotFound:
        """The checks a start makes before it writes anything. A read of the offer makes the
        same ones, and never opens the model's key."""
        events = await self._log.read_after(run_id, 0)
        created = next((e.data for e in events if isinstance(e.data, RunCreatedData)), None)
        if created is None:
            return NotFound()
        failure = current_failure(events)
        if failure is None:
            return Refused(NOT_STOPPED)
        if (draft := await self._a_draft_s_run(run_id, created)) is not None:
            return Refused(draft)
        if failure.data.reason == "SafetyDenied" and failure.data.message == VERSION_FAILED_CHECK:
            return Refused(FAILED_THE_CHECK)
        if failure.data.reason == "SafetyDenied" and (
            as_said_now(failure.data.message) in NOT_DEPLOYED_STOPS
        ):
            return Refused(NOT_DEPLOYED)
        if failure.data.reason == "LiveCheck":
            return Refused(STOPPED_BEFORE_ANY_STEP)
        # Practice shows a missing field only on what the run read (ADR 0064, ADR 0072).
        missing = self._stopped is not None and a_field_is_missing(
            failure.data.message, failure.data.block
        )
        if not missing and not inside_the_workflow(failure.data):
            return Refused(NOT_IN_THE_WORKFLOW)
        if failure.data.own_error == "code":
            return Refused(CODE_IS_ITS_OWN)
        record = await self._records.read(run_id)
        # A fix starts from the version the run names, so only when n8n ran that version. A test
        # run runs n8n's draft, which a change or a failed fix test may have left there.
        named = await self._n8n_version_of(created)
        if record is None or record.version_id is None or named is None:
            return Refused(VERSION_UNKNOWN)
        change: _TriedChange | None = None
        if record.version_id == named:
            ran = await self._drafted.version_plan(created.use_case_id, created.use_case_version)
        else:
            # A version beside the one in use: only a change's, as its deploy's own test run.
            tried = await self._change_tried(run_id, created, record.version_id)
            if isinstance(tried, Refused):
                return tried
            change = tried
            ran = await self._drafted.change_plan(change.change_id)
        if ran is None or (change is not None and ran.digest != change.digest):
            return Refused(NOT_HELD)
        stopped_at = [name for name, state in record.nodes.items() if state == "failed"]
        if missing and failure.data.block is not None:
            # The step that names the field, which n8n ran with nothing in its place.
            stopped_at = [failure.data.block]
        kinds = {b.name: b.type for b in ran.plan.blocks}
        if not stopped_at or not set(stopped_at) <= kinds.keys():
            return Refused(CANT_TELL)
        failed = stopped_at if failure.data.block is None else [failure.data.block]
        if any(kinds.get(name) not in FIXABLE_KINDS for name in failed):
            return Refused(NOT_ITS_KIND)
        # Last, so "isn't turned on" and "needs an AI model" say only what turning it on or
        # connecting one would change. A stop it couldn't fix anyway is told why instead.
        if not self.settings.on:
            return Refused(OFF)
        if for_offer:
            if not await self._model_is_set():
                return Refused(NO_MODEL)
            model = None
        else:
            model = await self._models.access()
            if model is None:
                return Refused(NO_MODEL)
        return _Ready(events, created, failure, model, ran, stopped_at, change)

    async def _a_draft_s_run(self, run_id: RunId, created: RunCreatedData) -> str | None:
        """The refusal of a run that ran a new workflow's draft: the workflow never went live, or
        the run is a draft test run (ADR 0061, amended 6 Dec 2026). Its words say whether the
        workflow is still a draft or went live since."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT u.draft, EXISTS (SELECT 1 FROM builder.draft_tests t"
                    " WHERE t.run_id = %s) AS tested FROM builder.use_cases u"
                    " WHERE u.use_case_id = %s",
                    (run_id, created.use_case_id),
                )
            ).fetchone()
        if row is not None and row["draft"]:
            return DRAFT_NOT_LIVE
        if row is not None and row["tested"]:
            return DRAFT_RAN_LIVE_NOW
        return None

    async def _change_tried(
        self, run_id: RunId, created: RunCreatedData, ran: str
    ) -> _TriedChange | Refused:
        """The change whose Deploy to live this run is the test run of, by the run's id, when its
        execution ran the version that deploy wrote beside the version in use, with the digest
        the change holds and its deploy named, the test run didn't pass, and the version in use
        is still the one the change was made from (ADR 0055, amended 6 Dec 2026). Anything else
        that ran a version not live stays refused: a plain test run of a version left as n8n's
        draft (W13d), a fix's test run, a change that ended any other way, and one whose test run
        never started."""
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT d.subject_id, d.state, d.n8n_version_id, d.digest,"
                    " t.digest AS tried, c.change_id, c.base_version, c.base_digest,"
                    " c.digest AS holds, c.live_at, c.ended_at, c.problem, u.current_version"
                    " FROM builder.deploys d"
                    " JOIN builder.use_cases u ON u.use_case_id = d.use_case_id"
                    " LEFT JOIN builder.changes c"
                    " ON c.change_id = d.subject_id AND c.use_case_id = d.use_case_id"
                    " LEFT JOIN builder.tried_versions t"
                    " ON t.n8n_version_id = d.n8n_version_id AND t.use_case_id = d.use_case_id"
                    " WHERE d.test_run_id = %s AND d.use_case_id = %s",
                    (run_id, created.use_case_id),
                )
            ).fetchall()
        if len(rows) != 1 or rows[0]["change_id"] is None:
            return Refused(NOT_LIVE_YET)
        [row] = rows
        if not str(row["subject_id"]).startswith(CHANGE_PREFIX):
            return Refused(NOT_LIVE_YET)
        if row["current_version"] != row["base_version"]:
            return Refused(NEWER)
        if (
            row["live_at"] is not None
            or row["ended_at"] is not None
            or row["problem"] is not None
            or created.use_case_version != row["base_version"]
            or row["n8n_version_id"] != ran
        ):
            return Refused(NOT_LIVE_YET)
        if row["state"] in AFTER_THE_MOVE:
            # Its deploy hasn't settled the test run yet, so the answer is to wait a moment.
            return Refused(STILL_ENDING)
        if row["state"] != "test_failed":
            return Refused(NOT_LIVE_YET)
        if row["holds"] is None or not row["holds"] == row["digest"] == row["tried"]:
            return Refused(NOT_HELD)
        return _TriedChange(
            str(row["change_id"]),
            int(row["base_version"]),
            str(row["base_digest"]),
            str(row["holds"]),
        )

    async def _n8n_version_of(self, created: RunCreatedData) -> str | None:
        """The n8n version that holds the version the run names, or None when none does."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT n8n_version_id FROM builder.use_case_versions"
                    " WHERE use_case_id = %s AND version = %s",
                    (created.use_case_id, created.use_case_version),
                )
            ).fetchone()
        return None if row is None else row["n8n_version_id"]

    async def _workflow_refusal(
        self,
        conn: Any,
        created: RunCreatedData,
        ran: VersionPlan,
        now: datetime,
        change: _TriedChange | None = None,
    ) -> Refused | NotFound | None:
        """Why the workflow itself can't take a fix now: gone, changed since the run, not the
        version whose plan the fix starts from, or already has one under way. For a fix of a
        change, the version in use must still be the one the change was made from, and the
        change must still hold the version the fix starts from, as it ended."""
        use_case_id = created.use_case_id
        workflow = await (
            await conn.execute(
                "SELECT current_version, deleted_at FROM builder.use_cases WHERE use_case_id = %s",
                (use_case_id,),
            )
        ).fetchone()
        if workflow is None or workflow["deleted_at"] is not None:
            return NotFound()
        if workflow["current_version"] != created.use_case_version:
            return Refused(NEWER)
        held = await (
            await conn.execute(
                "SELECT document FROM builder.use_case_versions"
                " WHERE use_case_id = %s AND version = %s",
                (use_case_id, created.use_case_version),
            )
        ).fetchone()
        if held is None or held["document"] is None:
            return Refused(NOT_HELD)
        # The plan was read before this, and a version's document is rewritten in place when n8n
        # takes a deleted workflow back (moves._keep_restored, service._bring_back).
        if change is None and workflow_digest(held["document"]) != ran.digest:
            return Refused(NOT_HELD)
        if change is not None:
            refused = await _change_refusal(conn, change, held["document"], ran)
            if refused is not None:
                return refused
        for row in await _rows_of(conn, use_case_id):
            if fix_state(row, now) in BUSY_STATES:
                return Refused(BUSY)
        return None

    async def _begin(
        self,
        run_id: RunId,
        created: RunCreatedData,
        ran: VersionPlan,
        stopped_at: Sequence[str],
        stop: StoppedRun,
        asker: Principal,
        change: _TriedChange | None,
    ) -> FixRow | Refused | NotFound:
        """Writes the fix's start in the log and keeps the fix, one workflow at a time: under
        the workflow's fix lock, so two asks can't both start one. A start the platform then
        couldn't keep is ended in the log at once, so it never holds the run for 20 minutes."""
        started: list[str] = []
        try:
            return await self._begin_once(
                run_id, created, ran, stopped_at, stop, asker, change, started
            )
        except Exception:
            for fix_id in started:
                log.warning("fix %s: kept no row for its start, so it ends now", fix_id)
                await self._log.note_fix(run_id, FixHandedBackData(fix_id=fix_id, why="gave_up"))
            raise

    async def _begin_once(
        self,
        run_id: RunId,
        created: RunCreatedData,
        ran: VersionPlan,
        stopped_at: Sequence[str],
        stop: StoppedRun,
        asker: Principal,
        change: _TriedChange | None,
        started: list[str],
    ) -> FixRow | Refused | NotFound:
        use_case_id = created.use_case_id
        change_id = None if change is None else change.change_id
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"fix:{use_case_id}", alone=True)
            refused_now = await self._workflow_refusal(uow.conn, created, ran, uow.now, change)
            if refused_now is not None:
                return refused_now
            fix_id = new_id("fix")
            ends_by = uow.now + FIX_TIME_LIMIT
            name = _shown_name(asker)
            refused = await self._log.note_fix(
                run_id,
                FixStartedData(
                    fix_id=fix_id,
                    asked_by=asker.user_id,
                    asked_by_name=name,
                    ends_by=ends_by,
                    change_id=change_id,
                ),
            )
            if refused is not None:
                return Refused(NOT_STOPPED if refused.why == "not_stopped" else BUSY)
            started.append(fix_id)
            await uow.conn.execute(
                "INSERT INTO builder.fixes (fix_id, run_id, use_case_id, drafted_id, name,"
                " stopped_version, stopped_at, stop, asked_by, asked_by_name, started_at, ends_by,"
                " change_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    fix_id,
                    run_id,
                    use_case_id,
                    ran.drafted_id,
                    ran.plan.name,
                    created.use_case_version,
                    list(stopped_at),
                    json(stop.model_dump(mode="json")),
                    asker.user_id,
                    name,
                    uow.now,
                    ends_by,
                    change_id,
                ),
            )
            row = await _row(uow.conn, fix_id)
        assert row is not None
        return row

    # What the coordinator's routes reach

    async def note_fix(self, run_id: RunId, data: FixData) -> FixRefused | None:
        """One event of the fix on the stopped run, under the log's rules, never its start. A
        proposal must name the version stored for the fix. Once the log took it, the version
        waits for a deploy approval. A hand-back the log took is kept, so the fix's state agrees
        with the log."""
        if isinstance(data, FixStartedData):
            raise NotStored("The platform writes a fix’s start.")
        if isinstance(data, FixProposedData):
            stored = await self._row(data.fix_id)
            if (
                stored is None
                or stored.run_id != run_id
                or stored.made_by != "fix_drafter"
                or stored.digest is None
                or (stored.version, named_digest(stored.digest)) != (data.version, data.digest)
            ):
                raise NotStored(NOT_THE_STORED)
        refused = await self._log.note_fix(run_id, data)
        if refused is not None:
            return refused
        if isinstance(data, FixProposedData):
            await self._mark(data.fix_id, "proposed_at = coalesce(proposed_at, %(now)s)")
        elif isinstance(data, FixHandedBackData):
            async with self._db.transaction("builder") as uow:
                await uow.conn.execute(
                    "UPDATE builder.fixes SET handed_back_at = coalesce(handed_back_at, %s),"
                    " handed_back_why = coalesce(handed_back_why, %s),"
                    " refused_by = coalesce(refused_by, %s) WHERE fix_id = %s",
                    (uow.now, data.why, data.widened_by, data.fix_id),
                )
        return None

    async def keep_refused(
        self,
        run_id: RunId,
        fix_id: str,
        refused: WorkflowPlan,
        cause: CauseFound | None,
        widened_by: FixWidening,
    ) -> None:
        """Keeps the draft the runtime's scope check refused, the cause the Fix drafter was asked
        to fix, and how the draft widened the change, so the refusal can be checked later (P3).
        It is never a version, and its cause is never the fix's `cause`, which only `store`
        fills once it checked it. Only the first is kept, and only while the fix drafts: once it
        stored a version, was handed back or was dropped, NotStored says so. The draft is kept
        with each key kept out, and a reader treats it as untrusted data."""
        async with self._db.transaction("builder") as uow:
            kept = await (
                await uow.conn.execute(
                    "UPDATE builder.fixes SET refused_plan = coalesce(refused_plan, %(plan)s),"
                    " refused_by = CASE WHEN refused_plan IS NULL THEN %(by)s"
                    " ELSE refused_by END,"
                    " refused_cause = CASE WHEN refused_plan IS NULL THEN %(cause)s"
                    " ELSE refused_cause END"
                    " WHERE fix_id = %(fix_id)s AND run_id = %(run_id)s AND stored_at IS NULL"
                    " AND handed_back_at IS NULL AND dropped_at IS NULL RETURNING fix_id",
                    {
                        "plan": json(keys_kept_out(refused).plan.model_dump(mode="json")),
                        "by": widened_by,
                        "cause": None if cause is None else json(cause.model_dump(mode="json")),
                        "fix_id": fix_id,
                        "run_id": run_id,
                    },
                )
            ).fetchone()
        if kept is None:
            raise NotStored(ENDED, 409)
        log.info("fix %s: kept the draft the scope check refused (%s)", fix_id, widened_by)

    async def store(
        self, run_id: RunId, fix_id: str, plan: WorkflowPlan, cause: CauseFound
    ) -> FixRevisionOut:
        """The fixed version, stored under the fix's id once, or NotStored with why."""
        row = await self._row(fix_id)
        if row is None or row.run_id != run_id:
            raise NotStored(ENDED, 409)
        ran = await self._ran(row)
        if ran is None:
            raise NotStored(ENDED, 409)
        if not settings_kept(ran.plan, plan) or not approvers_kept(ran.plan, plan, ran.sources):
            raise NotStored(SETTING)
        part = set(cause.failed_part)
        if (
            not part <= set(row.stopped_at)
            or not same_shape(ran.plan, plan)
            or not changed_blocks(ran.plan, plan) <= part
        ):
            raise NotStored(OUTSIDE)
        laid = await self._drafted.fix_laid(ran, plan, ran.sources)
        if laid is None:
            raise NotStored(NOT_READY, 503)
        if laid.grade != "can_run":
            raise NotStored(UNSAFE)
        digest = workflow_digest(laid.document)
        async with self._db.transaction("builder") as uow:
            locked = await _row(uow.conn, fix_id, lock=True)
            assert locked is not None
            if locked.stored_at is not None and locked.digest == digest:
                assert locked.version is not None
                return FixRevisionOut(version=locked.version, digest=named_digest(digest))
            if locked.proposed_at is not None or fix_state(locked, uow.now) != "drafting":
                raise NotStored(ENDED, 409)
            changed = changed_blocks(ran.plan, plan)
            if not proven(locked.simulated.get(plan_key(plan)), changed, part):
                raise NotStored(UNPROVEN, 409)
            version = locked.stopped_version + 1
            await uow.conn.execute(
                "UPDATE builder.fixes SET plan = %s, document = %s, digest = %s, version = %s,"
                " cause = %s, made_by = 'fix_drafter', stored_at = %s WHERE fix_id = %s",
                (
                    json(plan.model_dump(mode="json")),
                    json(laid.document),
                    digest,
                    version,
                    json(cause.model_dump(mode="json")),
                    uow.now,
                    fix_id,
                ),
            )
        log.info("fix %s: stored version %d", fix_id, version)
        return FixRevisionOut(version=version, digest=named_digest(digest))

    async def time_zone(self, fix_id: str) -> str | None:
        row = await self._row(fix_id)
        ran = None if row is None else await self._ran(row)
        return None if ran is None else ran.time_zone

    async def take_call(self, fix_id: str, kind: ModelCall) -> bool:
        column = CALL_COLUMNS[kind]
        async with self._db.transaction("builder") as uow:
            taken = await (
                await uow.conn.execute(
                    f"UPDATE builder.fixes SET {column} = {column} + 1"
                    f" WHERE fix_id = %s AND {column} < %s RETURNING fix_id",
                    (fix_id, MOST_CALLS[kind]),
                )
            ).fetchone()
        return taken is not None

    async def simulated_on(
        self, fix_id: str, plan: WorkflowPlan, results: Mapping[str, Any]
    ) -> None:
        """Keeps a simulation platform-api ran, each scenario's latest grade on the plan."""
        key = plan_key(plan)
        async with self._db.transaction("builder") as uow:
            row = await _row(uow.conn, fix_id, lock=True)
            if row is None:
                return
            kept = {**row.simulated.get(key, {}), **results}
            await uow.conn.execute(
                "UPDATE builder.fixes SET simulated = simulated || %s WHERE fix_id = %s",
                (json({key: kept}), fix_id),
            )

    # What people see and do

    async def view(self, fix_id: str, viewer: Principal) -> FixView | NotFound:
        row = await self._settled(fix_id)
        return NotFound() if row is None else await self._view_of(row, viewer)

    async def deploy(self, fix_id: str, person: Principal) -> FixView | Refused | NotFound:
        """Deploy to live, once the fix is ready, or approved before Deploy to live, which needs
        no new approval. Its parties are the fix's and the person who pressed. Pressing again
        while it is on its way is refused with where it stands, unless it needs no Approver
        since, when it goes at once, or a step gave up, when it is tried again (`Deploys.press`).
        The press holds the fix's lock, as a discard does, and reads the fix again under it, so a
        discard either came first, and nothing is pressed, or waits for the press."""
        row = await self._settled(fix_id)
        if row is None:
            return NotFound()
        at_once = await self._needs_nobody_now(row, person)
        checks = await self._checks(row, at_once)
        if (why := await self._why_not_deploy(row, checks, at_once)) is not None:
            return Refused(why)
        assert row.document is not None and row.digest is not None and row.version is not None
        async with self._db.holding("builder", f"fix:{row.use_case_id}") as uow:
            again = await self._reread(row)
            if fix_state(again, uow.now) == "dropped":
                return Refused(said(again, "dropped"))
            pressed = await self._deploys.press(
                Pressing(
                    use_case_id=row.use_case_id,
                    subject_id=fix_id,
                    revision=row.version,
                    digest=row.digest,
                    ask=await self._ask(row, person.user_id),
                    document=row.document,
                ),
                person,
            )
            if isinstance(pressed, Stop):
                return Refused(pressed.words)
        log.info("%s pressed Deploy to live on fix %s", person.user_id, fix_id)
        return await self._viewed(fix_id, person)

    async def discard(self, fix_id: str, person: Principal) -> FixView | Refused | NotFound:
        """Discard (principle 9): drops a fix nobody has decided on, as a change's discard does.
        A request still waiting is withdrawn first, under the gate's own lock, so an Approver's
        decision either came first, and it isn't discarded, or is refused. Its deploy, waiting or
        stuck before the move, is withdrawn in the person's name, and the fix keeps who discarded
        it. It holds the fix's lock, as a press does, so a press either came first, and its
        request is withdrawn with it, or waits and finds the fix dropped. Discarding one that is
        over answers it as it is."""
        row = await self._settled(fix_id)
        if row is None:
            return NotFound()
        if fix_state(row, self._db.clock()) in OVER:
            return await self._view_of(row, person)
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"fix:{row.use_case_id}", alone=True)
            if (why := await self._why_not_discard(await self._reread(row))) is not None:
                return Refused(why)
            await self._approvals.withdraw_waiting(fix_id)
            row = await self._reread(row)
            if (why := await self._why_not_discard(row)) is not None:
                return Refused(why)
            await uow.conn.execute(
                "UPDATE builder.fixes SET dropped_at = %s, dropped_why = 'discarded',"
                " dropped_by = %s WHERE fix_id = %s AND dropped_at IS NULL",
                (uow.now, person.user_id, fix_id),
            )
        if row.deploy is not None and "withdrawn" in NEXT.get(row.deploy.state, frozenset()):
            await self._deploys.withdraw(row.deploy, person.user_id)
        self._wake.set()
        log.info("%s discarded fix %s", person.user_id, fix_id)
        return await self._viewed(fix_id, person)

    async def _why_not_discard(self, row: FixRow) -> str | None:
        """Why the fix can't be discarded now, or None. One being drafted ends by itself, and one
        an Approver decided on, or that is moving, is past its discard."""
        state = fix_state(row, self._db.clock())
        deploy = row.deploy
        stuck = deploy is not None and deploy.gave_up and deploy.state in BEFORE_THE_MOVE
        if state == "drafting":
            return DISCARD_WHILE_DRAFTING
        if state not in DISCARDS and not stuck:
            return DISCARD_DECIDED if state in ("approved", "testing") else said(row, state)
        if deploy is not None and deploy.approval_id is not None and not stuck:
            waiting = await self._approvals.get(ApprovalId(deploy.approval_id))
            if waiting is not None and waiting.decisions:
                return DISCARD_DECIDED
        return None

    async def _checks(self, row: FixRow, at_once: bool) -> tuple[Check, ...]:
        """Checks before deploy (DG15), while a press would put it on its way live: each place
        the fixed version's settings name, each system n8n's own blocks call, and each write."""
        if not _a_press_goes(row, fix_state(row, self._db.clock()), at_once):
            return ()
        ran = await self._ran(row)
        if ran is None or row.plan is None or row.document is None:
            return ()
        sources = self._sources(row, ran)
        # Every caller reads them before it takes a connection or the fix's lock.
        return await self._drafted.checks_of(row.document, row.plan, sources, ASK_NOW)

    async def _needs_nobody_now(self, row: FixRow, by: Principal) -> bool:
        """Whether a fix waiting for an Approver would need none if `by` pressed now: approval was
        turned off since, or the choice moved to Ask by risk and it only reads and reports."""
        if fix_state(row, self._db.clock()) != "waiting" or row.document is None:
            return False
        parties = await self._parties(row) | {by.user_id}
        return (await self._deploys.needs(row.document, parties)).approvers == 0

    async def _why_not_deploy(
        self, row: FixRow, checks: Sequence[Check], at_once: bool
    ) -> str | None:
        state = fix_state(row, self._db.clock())
        deploy = row.deploy
        going = await self._deploys.going(row.use_case_id)
        if going is not None and going.subject_id != row.fix_id:
            return ANOTHER_GOING
        match state:
            case "ready" | "approved":
                return checks_wait(checks)
            case "waiting" if at_once:
                return checks_wait(checks)
            case "testing" if deploy is not None and deploy.gave_up:
                return checks_wait(checks)
            case "drafting" | "handed_back":
                return YES_FIRST
            case _:
                return said(row, state)

    async def _ask(self, row: FixRow, by: UserId) -> DeployAsk:
        assert row.version is not None and row.digest is not None
        in_short = IN_SHORT
        if row.change_id is not None:
            # The change's own In short, as its approval had it, after what the fix is for.
            change, in_use = await self._change_documents(row)
            lines = [] if change is None else differs_by(in_use, change.document)
            in_short = in_short_of(lines, IN_SHORT_OF_A_CHANGE)
        return DeployAsk(
            drafted_id=row.fix_id,
            revision=row.version,
            digest=Digest(row.digest),
            name=FIX_NAME.format(name=row.name),
            in_short=in_short,
            parties=await self._parties(row) | {by},
            sent_by=by,
        )

    async def answer(
        self, fix_id: str, person: Principal, answer: FixAnswerIn
    ) -> FixView | Refused | NotFound:
        """The setting a handed-back fix asked for, which code puts in the stopped version with
        no model. The fixed version it makes needs the same yes and the same test run, and the
        person who answered is a party to it."""
        row = await self._settled(fix_id)
        if row is None:
            return NotFound()
        if (answer.choice is None) == (answer.typed is None):
            return Refused(NO_QUESTION)
        ran = await self._ran(row)
        facts = await self._drafted.drafter_facts()
        asked = None if ran is None else await self._question(row, ran, facts)
        if ran is None or asked is None or asked.id != answer.setting:
            return Refused(NO_QUESTION)
        if await self._stale(row):
            await self._drop(fix_id, "stale")
            return Refused(STALE)
        read = read_answer(asked, facts, choice=answer.choice, typed=answer.typed)
        if isinstance(read, Unread):
            return Refused(read.words)
        plan = with_answer(ran.plan, asked.id, read.value, "filled")
        sources = {
            **ran.sources,
            asked.id: Source(
                read.value, "chose" if answer.choice is not None else "typed", person.user_id
            ),
        }
        if not approvers_kept(ran.plan, plan, ran.sources, sources):
            return Refused(SETTING)
        laid = await self._drafted.fix_laid(ran, plan, sources)
        if laid is None:
            return Refused(NOT_READY)
        if laid.grade != "can_run":
            return Refused(UNSAFE)
        async with self._db.transaction("builder") as uow:
            locked = await _row(uow.conn, fix_id, lock=True)
            assert locked is not None
            if fix_state(locked, uow.now) != "handed_back" or locked.stored_at is not None:
                return Refused(NO_QUESTION)
            await uow.conn.execute(
                "UPDATE builder.fixes SET plan = %s, document = %s, digest = %s, version = %s,"
                " made_by = 'answer', answered_by = %s, stored_at = %s, proposed_at = %s"
                " WHERE fix_id = %s",
                (
                    json(plan.model_dump(mode="json")),
                    json(laid.document),
                    workflow_digest(laid.document),
                    locked.stopped_version + 1,
                    person.user_id,
                    uow.now,
                    uow.now,
                    fix_id,
                ),
            )
        log.info("%s answered %s for fix %s", person.user_id, asked.id, fix_id)
        return await self._viewed(fix_id, person)

    # The deploy approval's fix side

    def owns(self, drafted_id: str) -> bool:
        return drafted_id.startswith("fix_")

    async def approval(self, state: SetUpState, reworded: bool) -> SideApproval | None:
        row = await self._settled(state.request.drafted_id)
        ran = None if row is None else await self._ran(row)
        if row is None or ran is None or row.plan is None or row.document is None:
            return None
        laid = await self._laid(row, ran)
        if laid is None:
            return None
        smoothed = await self._reworded(laid.report) if reworded else None
        return SideApproval(
            name=row.name,
            use_case_id=row.use_case_id,
            report=view_of(laid.report, row.use_case_id, row.name, smoothed),
            held=await self._held(row, laid),
            after_yes=after_yes(row, self._db.clock()),
            fix=await self._evidence(row, ran, laid),
            document=row.document,
            in_use=row.stopped_version,
        )

    async def held_now(self, state: SetUpState) -> str | None:
        """Why a yes can't be taken on the fix today: it ended or went stale, or today's rules
        find a flag in it or a change to someone's access."""
        row = await self._settled(state.request.drafted_id)
        ran = None if row is None else await self._ran(row)
        if row is None or ran is None:
            return STALE
        laid = await self._laid(row, ran)
        return NOT_READY if laid is None else await self._held(row, laid)

    async def approved(self, approved: ApprovedSetUp) -> SetUpFinished:
        """The yes came: its deploy takes it on from the approval, the fix's record keeps the
        approval and when its yes came, and the run's log gets the yes with the Approver."""
        await self._deploys.decided(approved.approval_id)
        await self._keep_the_yes(approved)
        row = await self._row(approved.drafted_id)
        if row is not None:
            await self._note_decision(row, approved.approval_id)
        return SetUpFinished()

    async def _keep_the_yes(self, approved: ApprovedSetUp) -> None:
        """The approval and its last yes on the fix's own record, once."""
        state = await self._approvals.get(approved.approval_id)
        if state is None or not isinstance(state.status, Approved) or not state.decisions:
            return
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.fixes SET approval_id = %s, approved_at = %s"
                " WHERE fix_id = %s AND approved_at IS NULL",
                (approved.approval_id, state.decisions[-1].at, approved.drafted_id),
            )

    async def gave_up(self, approved: ApprovedSetUp, detail: str) -> None:
        """A deploy keeps its own tries, so nothing gives up here."""

    # Deploys' subject, through BesideDeploys

    async def beside(self, deploy: Deploy) -> Beside | None:
        assert deploy.subject_id is not None
        row = await self._row(deploy.subject_id)
        if row is None or row.document is None or row.digest is None:
            return None
        if row.dropped_at is not None or row.turned_on_at is not None:
            return None
        if row.test_failed_at is not None:
            return None
        return Beside(
            use_case_id=row.use_case_id,
            document=row.document,
            digest=row.digest,
            stopped_version=row.stopped_version,
            authors=await self._parties(row) | {deploy.pressed_by},
            made="fixed",
        )

    async def ask(self, deploy: Deploy) -> DeployAsk | Stop:
        """The deploy approval for the fixed version the press named, while the fix holds it."""
        assert deploy.subject_id is not None
        row = await self._row(deploy.subject_id)
        if row is None or row.digest != deploy.digest or row.dropped_at is not None:
            return Stop(NEWER_CAME_FIRST)
        return await self._ask(row, deploy.pressed_by)

    async def went_live(self, subject_id: str, went: WentLive) -> None:
        await self._on(subject_id, went.paused)

    async def _on(self, fix_id: str, paused: bool) -> None:
        async with self._db.transaction("builder") as uow:
            done = await uow.conn.execute(
                "UPDATE builder.fixes SET turned_on_at = %s, stays_paused = %s"
                " WHERE fix_id = %s AND turned_on_at IS NULL",
                (uow.now, paused, fix_id),
            )
        if done.rowcount == 1:
            row = await self._with_deploy(await self._reread_id(fix_id))
            await self._note_tried(row, "kept_paused" if paused else "turned_on")
            log.info("fix %s: its test run passed, and it is the version in use", fix_id)

    async def _note_decision(self, row: FixRow, approval_id: str | None = None) -> None:
        """The Approver's yes or no on the run's log, once (ADR 0055, section 8). Its deploy
        holds the request from Deploy to live on."""
        approval_id = approval_id or (
            row.approval_id if row.deploy is None else row.deploy.approval_id
        )
        state = None if approval_id is None else await self._approvals.get(ApprovalId(approval_id))
        if state is None or not state.decisions:
            return
        if not isinstance(state.status, Approved | Declined):
            return
        decision = state.decisions[-1]
        verdict: Literal["approved", "declined"] = (
            "approved" if isinstance(state.status, Approved) else "declined"
        )
        data = FixDecidedData(
            fix_id=row.fix_id,
            approval_id=state.request.id,
            verdict=verdict,
            by=decision.by,
            by_name=await self._last_word(state),
            reason=decision.reason if verdict == "declined" else None,
        )
        refused = await self._log.note_fix_outcome(row.run_id, data)
        if refused is not None:
            log.warning("fix %s: the log took no decision (%s)", row.fix_id, refused.why)

    async def _last_word(self, state: SetUpState) -> str:
        """Who approved it, both of them when it needed two, or who said no, as the log shows
        a name."""
        approvers = state.status.approvers if isinstance(state.status, Approved) else ()
        people = approvers or (state.decisions[-1].by,)
        names = await self._approvals.names(people)
        shown = [names.get(p) for p in people]
        if len(shown) > 1 and all(shown):
            return _name_shown(" and ".join(n for n in shown if n), people[-1])
        return _name_shown(shown[-1], people[-1])

    async def _note_tried(self, row: FixRow, result: TriedResult) -> None:
        """How the test run went, with the approval and its Approver, on the run's log, once.
        A deploy with approval off has no Approver to name, so its own log keeps it."""
        deploy = row.deploy
        approval_id = row.approval_id if deploy is None else deploy.approval_id
        state = None if approval_id is None else await self._approvals.get(ApprovalId(approval_id))
        if state is None or not state.decisions:
            return
        data = FixTriedData(
            fix_id=row.fix_id,
            approval_id=state.request.id,
            approved_by=state.decisions[-1].by,
            approved_by_name=await self._last_word(state),
            pressed_by=row.asked_by if deploy is None else deploy.pressed_by,
            result=result,
            test_run_id=row.test_run_id if deploy is None else deploy.test_run_id,
        )
        refused = await self._log.note_fix_outcome(row.run_id, data)
        if refused is not None:
            log.warning("fix %s: the log took no test run (%s)", row.fix_id, refused.why)

    # The worker

    async def reconcile(self, use_case_id: str) -> None:
        """Settles every fix of the workflow that hasn't ended: drops a stored version nobody
        proposed once its fix ended, keeps its deploy's end as the fix's own, and drops a fix
        not past its approval that went stale."""
        async with self._db.connection("builder") as conn:
            rows = await _rows_of(conn, use_case_id)
        for row in rows:
            await self._settle(row)

    async def work_once(self) -> None:
        """Settles each fix still open, from its deploy."""
        async with self._db.connection("builder") as conn:
            ids = [
                str(r["fix_id"])
                for r in await (
                    await conn.execute(
                        "SELECT fix_id FROM builder.fixes WHERE dropped_at IS NULL"
                        " AND turned_on_at IS NULL AND test_failed_at IS NULL"
                        " AND (stored_at IS NOT NULL OR proposed_at IS NOT NULL)"
                        " ORDER BY started_at"
                    )
                ).fetchall()
            ]
        for fix_id in ids:
            try:
                await self._work_on(fix_id)
            except Exception:
                log.exception("fix %s: the worker failed", fix_id)

    async def work_forever(self, stop: asyncio.Event, every: timedelta = WORK_EVERY) -> None:
        while not stop.is_set():
            await self.work_once()
            self._wake.clear()
            waits = [asyncio.ensure_future(stop.wait()), asyncio.ensure_future(self._wake.wait())]
            await asyncio.wait(
                waits, timeout=every.total_seconds(), return_when=asyncio.FIRST_COMPLETED
            )
            for waiting in waits:
                waiting.cancel()

    async def _work_on(self, fix_id: str) -> None:
        await self._settled(fix_id)

    # Inside

    async def _row(self, fix_id: str) -> FixRow | None:
        async with self._db.connection("builder") as conn:
            return await _row(conn, fix_id)

    async def _mark(self, fix_id: str, assignments: LiteralString) -> None:
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                f"UPDATE builder.fixes SET {assignments} WHERE fix_id = %(fix_id)s",
                {"now": uow.now, "fix_id": fix_id},
            )

    async def _drop(self, fix_id: str, why: str) -> None:
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.fixes SET dropped_at = %s, dropped_why = %s"
                " WHERE fix_id = %s AND dropped_at IS NULL",
                (uow.now, why, fix_id),
            )
        log.info("fix %s: dropped (%s)", fix_id, why)

    async def _settled(self, fix_id: str) -> FixRow | None:
        row = await self._row(fix_id)
        return None if row is None else await self._settle(row)

    async def _settle(self, row: FixRow) -> FixRow:
        """The fix as it stands now. Its deploy's end becomes the fix's own: declined, expired,
        withdrawn, a test run that didn't pass, or on. One not yet deployed, or still waiting for
        an Approver, is dropped once a new version of the workflow came first, and its request is
        withdrawn. A deploy past the approval is left to its steps, which check the version in
        use under the workflow's lock."""
        now = self._db.clock()
        row = await self._with_deploy(row)
        if row.dropped_at is not None or row.turned_on_at is not None:
            return row
        if row.test_failed_at is not None:
            return row
        if row.stored_at is not None and row.proposed_at is None:
            if fix_state(row, now) == "handed_back":
                await self._drop(row.fix_id, "never_proposed")
            return await self._reread(row)
        deploy = row.deploy
        match None if deploy is None else deploy.state:
            case "declined":
                await self._drop(row.fix_id, "declined")
                await self._note_decision(row)
            case "expired":
                await self._drop(row.fix_id, "expired")
            case "withdrawn":
                await self._drop(row.fix_id, "stale")
            case "failed" if (
                deploy is not None and as_said_now(deploy.words or "") == NEWER_CAME_FIRST
            ):
                await self._drop(row.fix_id, "stale")
                await self._note_tried(row, "not_put_live")
            case "test_failed" | "failed":
                assert deploy is not None
                problem = None if deploy.state == "test_failed" else deploy.words
                await self._failed(row.fix_id, problem)
                failed = "test_failed" if deploy.state == "test_failed" else "not_put_live"
                await self._note_tried(row, failed)
            case "on":
                paused = await self._paused(row.use_case_id)
                await self._on(row.fix_id, paused)
            case None | "pressed" | "waiting" if row.proposed_at is not None and await self._stale(
                row
            ):
                await self._approvals.withdraw_waiting(row.fix_id)
                await self._drop(row.fix_id, "stale")
                await self._deploys.follow(row.use_case_id)
            case _:
                return row
        return await self._reread(row)

    async def _reread(self, row: FixRow) -> FixRow:
        return await self._with_deploy(await self._reread_id(row.fix_id))

    async def _reread_id(self, fix_id: str) -> FixRow:
        again = await self._row(fix_id)
        assert again is not None
        return again

    async def _with_deploy(self, row: FixRow) -> FixRow:
        return replace(row, deploy=await self._deploys.of_subject(row.fix_id))

    async def _failed(self, fix_id: str, problem: str | None) -> None:
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.fixes SET test_failed_at = %s, turn_on_problem = %s"
                " WHERE fix_id = %s AND test_failed_at IS NULL",
                (uow.now, problem, fix_id),
            )
        log.info("fix %s: it didn't go live", fix_id)

    async def _paused(self, use_case_id: str) -> bool:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT paused_at, paused_by, deleted_at, deleted_by, draft,"
                    " changed_outside_at, changed_outside"
                    " FROM builder.use_cases WHERE use_case_id = %s",
                    (use_case_id,),
                )
            ).fetchone()
        return row is not None and is_paused(lifecycle_of(row))

    async def _stale(self, row: FixRow) -> bool:
        """A new version of the workflow came since the fix was asked for, or it's gone."""
        async with self._db.connection("builder") as conn:
            workflow = await (
                await conn.execute(
                    "SELECT current_version, deleted_at FROM builder.use_cases"
                    " WHERE use_case_id = %s",
                    (row.use_case_id,),
                )
            ).fetchone()
        return (
            workflow is None
            or workflow["deleted_at"] is not None
            or workflow["current_version"] != row.stopped_version
        )

    async def _parties(self, row: FixRow) -> frozenset[UserId]:
        """The person who asked, the person who answered, the workflow's owner, and every
        author and the publisher of the stopped version: none of them may approve the fix. A
        Planner layout's version names no author, so its owner, who described it, is a party
        only as the owner (the Fable review of W10b, minor 4). For a fix of a change, the
        stopped version is the one the change was made from, and the change's maker, everyone
        who asked a fix of its practice cases that it kept, and each person who pressed its
        Deploy to live or sent it for approval are parties too (ADR 0055, amended 6 and 9 Dec
        2026, and 13 Dec 2026 for every asker)."""
        async with self._db.connection("builder") as conn:
            version = await (
                await conn.execute(
                    "SELECT v.also, v.published_by, u.owner FROM builder.use_case_versions v"
                    " JOIN builder.use_cases u ON u.use_case_id = v.use_case_id"
                    " WHERE v.use_case_id = %s AND v.version = %s",
                    (row.use_case_id, row.stopped_version),
                )
            ).fetchone()
            change = (
                []
                if row.change_id is None
                else await (
                    await conn.execute(
                        "SELECT opened_by AS by FROM builder.changes WHERE change_id = %(id)s"
                        " UNION SELECT sent_by FROM builder.changes WHERE change_id = %(id)s"
                        " UNION SELECT asked_by FROM builder.change_refinements"
                        " WHERE change_id = %(id)s AND refined_digest IS NOT NULL"
                        " UNION SELECT pressed_by FROM builder.deploys WHERE subject_id = %(id)s"
                        " UNION SELECT s.by FROM builder.deploy_steps s"
                        " JOIN builder.deploys d ON d.deploy_id = s.deploy_id"
                        " WHERE d.subject_id = %(id)s AND s.state = 'pressed'",
                        {"id": row.change_id},
                    )
                ).fetchall()
            )
        authors: set[UserId] = {row.asked_by}
        if row.answered_by is not None:
            authors.add(row.answered_by)
        if version is not None:
            authors.add(UserId(version["owner"]))
            authors |= {a.by for a in authors_from(version["also"]) if a.by is not None}
            if version["published_by"] is not None:
                authors.add(UserId(version["published_by"]))
        # A fix of a change: who made the change, who fixed it on practice systems, and who
        # pressed its Deploy to live.
        authors |= {UserId(c["by"]) for c in change if c["by"] is not None}
        return frozenset(authors)

    async def _ran(self, row: FixRow) -> VersionPlan | None:
        """The plan of the version the fix's run ran, which the fix starts from: the change's
        version for a fix of a change, else the stopped version."""
        if row.change_id is not None:
            return await self._drafted.change_plan(row.change_id)
        return await self._drafted.version_plan(row.use_case_id, row.stopped_version)

    async def _in_use(self, row: FixRow, ran: VersionPlan) -> VersionPlan | None:
        """The plan of the version in use the fix goes live beside, which the page's lines about
        settings and Ask an Approver steps measure against: the stopped version, or for a fix of
        a change the version the change was made from."""
        if row.change_id is None:
            return ran
        return await self._drafted.version_plan(row.use_case_id, row.stopped_version)

    async def _laid(self, row: FixRow, ran: VersionPlan) -> FixLaid | None:
        assert row.plan is not None and row.document is not None
        return await self._drafted.fix_laid(ran, row.plan, self._sources(row, ran), row.document)

    @staticmethod
    def _sources(row: FixRow, ran: VersionPlan) -> dict[str, Source]:
        if row.made_by != "answer" or row.plan is None or row.answered_by is None:
            return dict(ran.sources)
        return answered_sources(ran.sources, row.plan, row.answered_by)

    async def _held(self, row: FixRow, laid: FixLaid) -> str | None:
        state = fix_state(row, self._db.clock())
        if state in ("declined", "dropped"):
            return said(row, state)
        if laid.report.stops:
            return FLAGGED
        return None

    async def _evidence(self, row: FixRow, ran: VersionPlan, laid: FixLaid) -> FixEvidenceView:
        """The scope line measures the fix against the version it started from. The lines about
        settings and Ask an Approver steps, and the read list, measure it against the version in
        use, so for a fix of a change they count the change's edits too (ADR 0055, amended 6 Dec
        2026). An in-use plan that can't be read fails the lines and shows no read list, never
        one measured against the change's own version, which would hide the change's reads."""
        assert row.plan is not None
        drafter = row.made_by == "fix_drafter"
        cause = row.cause
        part = list(cause.failed_part) if cause is not None else list(row.stopped_at)
        changed = changed_blocks(ran.plan, row.plan)
        results = row.simulated.get(plan_key(row.plan), {}) if drafter else {}
        in_use = await self._in_use(row, ran)
        checks = [("inside_the_failed_part", changed <= set(part))]
        if drafter:
            checks.append(("every_scenario_passed", proven(results, changed, part)))
        checks.append(("safety_check", laid.grade == "can_run"))
        if drafter:
            kept = in_use is not None and settings_kept(in_use.plan, row.plan)
            checks.append(("settings_unchanged", kept))
        sources = self._sources(row, ran)
        checks.append(
            (
                "approvers_kept",
                in_use is not None
                and approvers_kept(in_use.plan, row.plan, in_use.sources, sources),
            )
        )
        names = await self._approvals.names(
            [row.asked_by, *([row.answered_by] if row.answered_by else [])]
        )
        return FixEvidenceView(
            fix_id=row.fix_id,
            run_id=row.run_id,
            use_case_id=row.use_case_id,
            asked_by=names.get(row.asked_by, row.asked_by_name),
            made_by="fix_drafter" if drafter else "person",
            answered_by=None if row.answered_by is None else names.get(row.answered_by),
            cause=self._cause_words(row),
            failure_text=row.stop.message,
            failed_part=part,
            changes=changes_between(ran.plan, row.plan),
            approvers=approvers_between(ran.plan, row.plan, ran.sources, sources),
            read_list=None if in_use is None else _read_list(in_use.plan, row.plan),
            scenarios=[
                FixScenarioView(
                    name=name,
                    kind=r.get("kind"),
                    verdict=r.get("verdict", "not_tried"),
                    step=r.get("step"),
                    why=r.get("why"),
                )
                for name, r in results.items()
            ],
            checks=[
                FixCheckView.model_validate(
                    {
                        "check": check,
                        "passed": passed,
                        "words": fix_check_words(check, passed, row.change_id is not None),
                    }
                )
                for check, passed in checks
            ],
            of_a_change=await self._of_a_change(row),
        )

    async def _of_a_change(self, row: FixRow) -> FixOfAChangeView | None:
        """The change a fix of a change starts from, with what it changed from the version in
        use in its own approval's words."""
        if row.change_id is None:
            return None
        change, in_use = await self._change_documents(row)
        if change is None:
            return None
        names = await self._approvals.names([change.by])
        return FixOfAChangeView(
            change_id=row.change_id,
            words=OF_A_CHANGE,
            made_by=names.get(change.by, change.by),
            changes=differs_by(in_use, change.document),
        )

    async def _change_documents(
        self, row: FixRow
    ) -> tuple[_ChangeDocument | None, dict[str, Any] | None]:
        """The change's version, who made it, and the version in use's document it was made
        from."""
        async with self._db.connection("builder") as conn:
            change = await (
                await conn.execute(
                    "SELECT opened_by, document FROM builder.changes WHERE change_id = %s",
                    (row.change_id,),
                )
            ).fetchone()
            in_use = await (
                await conn.execute(
                    "SELECT document FROM builder.use_case_versions"
                    " WHERE use_case_id = %s AND version = %s",
                    (row.use_case_id, row.stopped_version),
                )
            ).fetchone()
        if change is None or change["document"] is None:
            return None, None
        return (
            _ChangeDocument(UserId(change["opened_by"]), change["document"]),
            None if in_use is None else in_use["document"],
        )

    def _cause_words(self, row: FixRow) -> str | None:
        """The cause in code's words: the confirmed cause, else the rule table's."""
        cause = row.cause
        if cause is not None:
            kind = stop_kind(cause.failure_kind, row.stop.message)
            return cause_words(cause.failed_part, cause.system, kind, cause.detail)
        stopped = StopData.model_validate(row.stop.model_dump())
        return explain_failure(stopped).likely_cause

    async def _reworded(self, report: WorkflowReport) -> str | None:
        """The AI's rewording of code's in-short, which passed every check: help, never the
        check. None without the model, or when anything goes wrong."""
        asked = to_smooth(report)
        if self._wordings is None or isinstance(asked, TooLongToSmooth):
            return None
        answer = await self._wordings.reword(asked)
        return answer.text if isinstance(answer, ExplainReworded) else None

    async def _question(
        self, row: FixRow, ran: VersionPlan, facts: DrafterFacts
    ) -> SettingNow | None:
        """The one place a handed-back fix asks for: one only a person may change, which the
        refused draft tried to change, in the blocks the cause named, else where the run stopped.
        None when there is none, or its only choice is the place it already names (#554)."""
        if fix_state(row, self._db.clock()) != "handed_back" or row.stored_at is not None:
            return None
        refused = await self._refused_draft(row.fix_id)
        if refused is None:
            return None
        part = await self._failed_part(row)
        settings = {s.id: s for s in settings_of(ran.plan, ran.sources)}
        for planned in ran.plan.settings:
            if (
                planned.kind in ASKED_KINDS
                and any(p.block in part for p in planned.fills)
                and _tried_to_move(planned, ran.plan, refused)
                and not _offers_only_its_own(asking(settings[planned.id], facts), planned.value)
            ):
                return settings[planned.id]
        return None

    async def _refused_draft(self, fix_id: str) -> WorkflowPlan | None:
        """The draft the runtime's scope check refused, when the fix kept one."""
        async with self._db.connection("builder") as conn:
            kept = await (
                await conn.execute(
                    "SELECT refused_plan FROM builder.fixes WHERE fix_id = %s", (fix_id,)
                )
            ).fetchone()
        plan = None if kept is None else kept["refused_plan"]
        return None if plan is None else WorkflowPlan.model_validate(plan)

    async def _failed_part(self, row: FixRow) -> set[str]:
        confirmed = [
            e.data.blocks
            for e in await self._log.read_after(row.run_id, 0)
            if isinstance(e.data, FixHandoffData)
            and e.data.fix_id == row.fix_id
            and e.data.to == "troubleshooter"
            and e.data.found == "confirmed"
        ]
        return set(confirmed[-1]) if confirmed else set(row.stopped_at)

    async def _viewed(self, fix_id: str, viewer: Principal) -> FixView:
        row = await self._settled(fix_id)
        assert row is not None
        return await self._view_of(row, viewer)

    async def _view_of(self, row: FixRow, viewer: Principal) -> FixView:
        state = fix_state(row, self._db.clock())
        needs = None
        parties = await self._parties(row) | as_presser(viewer)
        if state in DEPLOYS and row.document is not None:
            needs = await self._deploys.needs(row.document, parties)
        at_once = state == "waiting" and needs is not None and needs.approvers == 0
        checks = await self._checks(row, at_once)
        why_not = await self._why_not_deploy(row, checks, at_once)
        if needs is not None and why_not is None:
            needs = await self._deploys.enough(needs, parties)
            why_not = needs.too_few
        question = None
        if state == "handed_back":
            ran = await self._ran(row)
            facts = await self._drafted.drafter_facts()
            asked = None if ran is None else await self._question(row, ran, facts)
            if asked is not None:
                shown = asking(asked, facts)
                question = FixQuestionView(
                    setting=asked.id,
                    key=shown.key,
                    words=shown.words,
                    choices=[FixChoiceView(value=c.value, label=c.label) for c in shown.choices],
                    typed=shown.typed,
                    waits=shown.waits,
                )
        return FixView(
            fix_id=row.fix_id,
            run_id=row.run_id,
            use_case_id=row.use_case_id,
            name=row.name,
            state=state,
            said=said(row, state),
            asked_by=row.asked_by,
            asked_by_name=row.asked_by_name,
            ends_by=row.ends_by,
            approval_id=row.approval_id
            if row.deploy is None or row.deploy.approval_id is None
            else row.deploy.approval_id,
            question=question,
            can_deploy=why_not is None,
            why_not_deploy=why_not if state in DEPLOYS else None,
            approval_off=await self._deploys.approval_off(),
            needs=None if needs is None else needs_view(needs),
            can_discard=await self._why_not_discard(row) is None,
            checks=check_views(checks),
            why_handed_back=None
            if state != "handed_back" or row.handed_back_why is None
            else handed_back_words(row.handed_back_why, row.refused_by),
        )


def _a_press_goes(row: FixRow, state: FixState, at_once: bool) -> bool:
    """Whether a press now would put the fix on its way live: once it is ready or approved, while
    its deploy waits for an Approver it no longer needs (`at_once`), which the press withdraws
    (`ends_at_a_press`), and once a step gave up, which the press tries again."""
    match state:
        case "ready" | "approved":
            return True
        case "waiting":
            return at_once
        case "testing":
            return row.deploy is not None and row.deploy.gave_up
        case _:
            return False


def named_digest(digest: str) -> str:
    """A digest as the fix's events name it: the activity log's contract prefixes sha256."""
    return f"sha256:{digest}"


def _shown_name(person: Principal) -> str:
    """The name the log shows for who asked, or their id when the name can't be shown."""
    return _name_shown(person.display, person.user_id)


def _name_shown(name: str | None, person: UserId) -> str:
    """A person's name as the log shows it, or their id when the name can't be shown."""
    shown = (name or person).strip()[:80]
    try:
        FixStartedData(fix_id="fix_0", asked_by=person, asked_by_name=shown, ends_by=_SOME_TIME)
    except ValidationError:
        return person[:80]
    return shown


_SOME_TIME: Final = datetime.fromisoformat("2026-01-01T00:00:00+00:00")

_COLUMNS: Final = (
    "fix_id, run_id, use_case_id, drafted_id, name, stopped_version, stopped_at, stop,"
    " asked_by, asked_by_name, started_at, ends_by, plan, document, digest, version, cause,"
    " made_by, answered_by, stored_at, proposed_at, approval_id, handed_back_at, handed_back_why,"
    " refused_by, approved_at,"
    " dropped_at, dropped_why, simulated, test_run_id, test_draft, testing_by, testing_at,"
    " turned_on_at, test_failed_at, turn_on_problem, stays_paused, change_id"
)


async def _row(conn: Connection, fix_id: str, lock: bool = False) -> FixRow | None:
    query = f"SELECT {_COLUMNS} FROM builder.fixes WHERE fix_id = %s"
    query += " FOR UPDATE" if lock else ""
    found = await (await conn.execute(query, (fix_id,))).fetchone()
    return None if found is None else _from(found)


async def _change_refusal(
    conn: Connection, change: _TriedChange, in_use: Mapping[str, Any], ran: VersionPlan
) -> Refused | None:
    """A fix of a change starts only while the version in use is the one the change was made
    from, by its digest, and the change still holds the version the fix starts from, by the
    change's digest, as it ended: its test run didn't pass, and nothing ended it since."""
    if workflow_digest(in_use) != change.base_digest:
        return Refused(NOT_HELD)
    row = await (
        await conn.execute(
            "SELECT digest, live_at, ended_at, problem FROM builder.changes WHERE change_id = %s",
            (change.change_id,),
        )
    ).fetchone()
    if row is None or not row["digest"] == change.digest == ran.digest:
        return Refused(NOT_HELD)
    if row["live_at"] is not None or row["ended_at"] is not None or row["problem"] is not None:
        return Refused(NOT_LIVE_YET)
    return None


async def _rows_of(conn: Connection, use_case_id: str) -> list[FixRow]:
    query = f"SELECT {_COLUMNS} FROM builder.fixes WHERE use_case_id = %s ORDER BY started_at"
    return [_from(r) for r in await (await conn.execute(query, (use_case_id,))).fetchall()]


def _user(value: object) -> UserId | None:
    return None if value is None else UserId(str(value))


def _from(r: Mapping[str, Any]) -> FixRow:
    return FixRow(
        fix_id=str(r["fix_id"]),
        run_id=RunId(r["run_id"]),
        use_case_id=str(r["use_case_id"]),
        drafted_id=None if r["drafted_id"] is None else str(r["drafted_id"]),
        name=str(r["name"]),
        stopped_version=int(r["stopped_version"]),
        stopped_at=tuple(str(b) for b in r["stopped_at"]),
        stop=StoppedRun.model_validate(r["stop"]),
        asked_by=UserId(r["asked_by"]),
        asked_by_name=str(r["asked_by_name"]),
        started_at=r["started_at"],
        ends_by=r["ends_by"],
        plan=None if r["plan"] is None else WorkflowPlan.model_validate(r["plan"]),
        document=None if r["document"] is None else cast(dict[str, Any], r["document"]),
        digest=r["digest"],
        version=r["version"],
        cause=None if r["cause"] is None else CauseFound.model_validate(r["cause"]),
        made_by=r["made_by"],
        answered_by=_user(r["answered_by"]),
        stored_at=r["stored_at"],
        proposed_at=r["proposed_at"],
        approval_id=r["approval_id"],
        handed_back_at=r["handed_back_at"],
        handed_back_why=r["handed_back_why"],
        refused_by=r["refused_by"],
        approved_at=r["approved_at"],
        dropped_at=r["dropped_at"],
        dropped_why=r["dropped_why"],
        simulated=cast(dict[str, dict[str, dict[str, Any]]], r["simulated"] or {}),
        test_run_id=r["test_run_id"],
        test_draft=r["test_draft"],
        testing_by=_user(r["testing_by"]),
        testing_at=r["testing_at"],
        turned_on_at=r["turned_on_at"],
        test_failed_at=r["test_failed_at"],
        turn_on_problem=r["turn_on_problem"],
        stays_paused=bool(r["stays_paused"]),
        change_id=r["change_id"],
    )
