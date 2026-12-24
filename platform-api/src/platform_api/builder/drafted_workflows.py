"""Drafted workflows (ADR 0051, build step 6): what the workflow drafter wrote from an Operator's
words, each change as a new revision, laid out and checked by code, sent to Deploy to live,
and set up as a Draft once an Approver approves that exact revision.

Not the set-up card drafts in drafts.py, which an Operator saves to come back to.

The drafter only plans. Code lays each plan out, adds what every layout adds, puts the keys on
and grades the result (`layout.py`, `attach_keys`, `grade`). It keeps the Ask an Approver steps
the plan has and adds none (ADR 0061, section 6). Code writes the report. A revision goes to
Deploy to live when no setting is still needed and the check found no stop: its risk notes are
for the Approver to read.

Edit in n8n opens the newest revision's copy in the sandbox n8n, in the person's own space there,
and Done in n8n reads it back as a new revision (ADR 0058, decision 3). Build it in the sandbox
starts a drafted workflow from nothing there, and Done reads it back the same way (point 6). The
platform's own n8n never holds a draft. Where there is no sandbox n8n, nobody edits a draft in n8n.

The words go to the drafter unchanged, and never to a log. Words shaped like a key are refused
before anything is kept or sent."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol, cast
from weakref import WeakValueDictionary
from zoneinfo import ZoneInfo

import httpx
from psycopg.types.json import Jsonb

from platform_api.builder.ask_words import ON_EACH_RUN, USUAL_AT_FIRST
from platform_api.builder.card_store import CardLibrary
from platform_api.builder.cards import library_card
from platform_api.builder.checks_before_deploy import (
    ASK_NOW,
    NOTHING_READ,
    Check,
    Places,
    Writes,
    checks_wait,
    lines_checked,
    read_writes,
    refusal,
    version_checks,
)
from platform_api.builder.deploy_compared import (
    SAME_VERSION,
    ApprovedVersion,
    BackTo,
    Since,
    compared_view,
    differs,
    edits_between,
    systems_since,
    version_document,
)
from platform_api.builder.deploy_decision import DeployAsked, with_card
from platform_api.builder.deploys import (
    AGAIN,
    NOT_AS_DRAWN,
    Deploy,
    Deploys,
    DeployState,
    Described,
    Moved,
    Needs,
    Pressing,
    Renewal,
    Stop,
    going_on,
    last_yes_at,
    never_approved,
    never_live,
    tell_said,
    version_approved,
    write_words,
)
from platform_api.builder.discovery_effects import ReviewedEffects
from platform_api.builder.discovery_store import (
    DiscoveryConflict,
    DiscoveryStore,
    DiscoveryUnavailable,
    Receipt,
    Review,
    Snapshot,
    operator,
)
from platform_api.builder.drafted_in_n8n import (
    TIME_ZONE_NOT_KEPT,
    NotReadBack,
    not_kept,
    read_back,
    read_back_any,
    sign_ins_not_kept,
    zone_not_kept,
)
from platform_api.builder.drafted_sandbox import (
    ASK_AGAIN_AFTER,
    CopyBuilt,
    Copying,
    CopyRefused,
    SandboxCopies,
    SandboxCopy,
    copy_of,
    record,
    sent_back_words,
)
from platform_api.builder.drafted_settings import (
    NOT_A_CHOICE,
    Answered,
    How,
    Mark,
    SettingNow,
    Source,
    Sources,
    Unread,
    as_read_back,
    ask_above_words,
    asking,
    counted,
    held_where_it_cant_run,
    never_guessed,
    next_question,
    read_answer,
    settings_of,
    shown,
    strays,
    time_follow_up,
    with_answer,
)
from platform_api.builder.drafted_views import (
    AfterYesView,
    AgainEvidenceView,
    ChangeEvidenceView,
    ComparedView,
    DeployApprovalFacts,
    DeployApprovalView,
    DeployDecisionIn,
    DeployNeedsView,
    DeploySystemView,
    DeployView,
    DeployWriteView,
    DraftAnswerIn,
    DraftedApprovalView,
    DraftedInN8nView,
    DraftedItemView,
    DraftedListView,
    DraftedState,
    DraftedWorkflowView,
    DraftProgress,
    DraftStep,
    FixEvidenceView,
    ListedState,
    RefinementView,
    RemindedOut,
    SandboxState,
    check_views,
    report_settings,
    setting_views,
)
from platform_api.builder.explain import WorkflowExplained, view_of
from platform_api.builder.layout import BUILT_IN_SANDBOX, DraftedLayout, Maker, lay_out_drafted
from platform_api.builder.models import ApprovalStepView, DeployKind, DeploySubject, RiskReasonView
from platform_api.builder.n8n_draft import approval_steps, blocks_of
from platform_api.builder.names import free_name, names_in_use
from platform_api.builder.place_links import (
    LINKED,
    LinkKind,
    Named,
    NotAdded,
    Unreached,
    named_by,
    ours_first,
)
from platform_api.builder.planning import MODEL_REFUSED, REFUSED_REASONS
from platform_api.builder.risk_since import (
    KeySaves,
    SystemsThen,
    comparison,
    read_version,
    risk_since,
)
from platform_api.builder.simulation_views import SimulationView
from platform_api.builder.simulations import (
    NO_SIMULATION,
    SIMULATING,
    Claimed,
    DraftVersion,
    Simulations,
)
from platform_api.builder.step_numbers import (
    number_settings,
    numbers_at_the_start,
    numbers_read_back,
    steps_of,
    with_number,
    without_usual_numbers,
)
from platform_api.builder.sweep import grading_mark
from platform_api.builder.task_states import DraftFocus, TaskState, TaskStates, owner_of
from platform_api.builder.team_defaults import TeamDefaults, copied_into
from platform_api.builder.tell_places import (
    tell_settings,
    tells_in_words,
    tells_read_back,
    with_tell,
)
from platform_api.builder.templates import AGENT_CARDS, SOFTWARE_WATCHLIST
from platform_api.builder.use_case_simulations import UseCaseSimulations
from platform_api.builder.versions import (
    Publication,
    SameAs,
    authors_json,
    run_digest,
    runs_as,
    standing,
    standing_source,
    versions_of,
)
from platform_api.builder.workflow_report import (
    NO_TELL_FLOW,
    Drafted,
    Flag,
    Team,
    TellReachNow,
    WorkflowReport,
    asked_approvers,
    asks_on_each_run,
    version_asks_when,
    workflow_report,
)
from platform_api.db import Connection, Database, UnitOfWork, hold_workflow, json
from platform_api.decision_card import DecisionCard, GateAnswer
from platform_api.legacy_words import BUILT_IN_N8N_BEFORE
from platform_api.orchestration import (
    CANT_COUNT,
    CONFLUENCE_PAGE,
    DECLINE_REASONS,
    GITHUB_RELEASES,
    KEY_SHAPE,
    NOT_RECORDED,
    OPEN_AND_DONE,
    SANDBOX_NOT_MADE,
    SET_PASSWORD,
    TYPE_OF,
    Approved,
    ApprovedSetUp,
    CanEdit,
    ChangedInN8n,
    ChannelList,
    Closed,
    Declined,
    DeployApprovals,
    DeployAsk,
    DraftCopyOut,
    DrafterFacts,
    DraftReporter,
    Ended,
    HeldCopyOut,
    Invalid,
    KeyPasted,
    KnownOptions,
    ListedWorkflow,
    ModelProblem,
    N8nError,
    N8nWorkflow,
    NeedsASetting,
    NoModel,
    NoN8nAccess,
    NoSandboxAccount,
    NotKeptAsSent,
    NotYet,
    PlanBlock,
    Reason,
    Refusal,
    RiskBecause,
    RuntimeDown,
    SandboxDidntAnswer,
    SandboxDown,
    SandboxEditing,
    SandboxRefused,
    Save,
    SavedDraft,
    SetUpDecided,
    SetUpFinished,
    SetUpRefused,
    SetUpState,
    SourceReads,
    StaffClosed,
    TryAgain,
    Verdict,
    WorkflowDrafted,
    WorkflowDraftResult,
    WorkflowNotDrafted,
    WorkflowPlan,
    Written,
    attach_keys,
    block_id,
    deploy_link,
    ended_words,
    grade,
    hidden_back,
    holds_a_key,
    listed,
    named_as_n8n_holds_them,
    set_password_of,
    set_up_ended,
    workflow_digest,
    zone_name,
)
from platform_api.request_cause import apart
from platform_api.shared import ApprovalId, Digest, Principal, Role, UserId, new_id

log = logging.getLogger(__name__)

DRAFTING_LIMIT: Final = timedelta(minutes=5)
"""The drafter stops itself in under three minutes. A revision still drafting after this was cut
off, as by a restart, and reads as not drafted."""
PASTED_KEY: Final = KEY_SHAPE
"""Every shape the runtime's masker knows, and the report's, so neither a log nor the records
ever hold a pasted key."""
KEY_PASTED: Final = "Don’t paste keys here. An Admin adds keys in Settings."
KEY_IN_N8N: Final = (
    "A block in n8n holds something shaped like a key. Remove it there, then press Done "
    "in n8n again. An Admin adds keys in Settings."
)
COULDNT_DRAFT: Final = "I couldn’t draft that."
DRAFT_TIMEOUT: Final = f"{COULDNT_DRAFT} Drafting took too long. Try again in a moment."
DRAFT_UNAVAILABLE: Final = (
    f"{COULDNT_DRAFT} The drafting service didn’t return an answer. Try again in a moment."
)
NO_MODEL: Final = "I couldn’t draft that. No AI model is connected yet."
MODEL_REFUSED_DRAFT: Final = f"I couldn’t draft that. {MODEL_REFUSED}."
N8N_NOT_READY: Final = "I couldn’t draft that. n8n is not ready yet."
PAUSED: Final = "Drafting is paused while the platform updates."
NOT_CHANGED: Final = "I couldn’t make that change."
AS_IT_WAS: Final = "The draft is as it was."
N8N_IMAGE: Final = "n8nio/n8n"
"""The repository of the n8n image the drafter's catalogue names (contracts/n8n/catalogue.json)."""
CHANGED: Final = (
    "It changed since Deploy to live was pressed, so nothing went live. Press Deploy to live again."
)
NO_LONGER_PASSES: Final = (
    "It no longer passes the safety check, so nothing went live. Ask for a change to draft it "
    "again."
)
NO_N8N: Final = "n8n isn’t connected, so nothing went live."
NO_DEPLOYS: Final = "Deploy to live isn’t connected here."
STUCK: Final = "n8n didn’t take it, so nothing went live yet. Press Deploy to live to try again."
NO_EDITING: Final = "Editing a draft in n8n isn’t available here."
"""Drafts are edited in the sandbox n8n, never the platform's (ADR 0058, decision 3), so Edit in
n8n is not offered where no sandbox n8n with its editor is linked (decision 6)."""
REFUSED_THERE: Final = (
    "n8n refused this draft, so it can’t be edited there. Ask for a change first."
)
NEWER_BELOW: Final = "A newer revision is below."
NEED_CHANGE: Final = (
    "I haven’t changed the draft. Ask a question in the Planner or say what you want to change."
)
REVIEW_APPROVAL: Final = (
    "The approval request changed. Check the latest approval before editing. "
    "I haven’t changed the draft."
)
SET_UP_ALREADY: Final = "It’s on Workflows now. Change it from there."
CHANGED_SINCE_SET_UP: Final = (
    "It changed after it was set up, so it can’t go live as it is. Delete it and draft it again."
)
"""Once set up, Deploy to live puts live only the version the workflow holds, as its page draws
it (`_moved_before`), so a newer revision, or a version changed on Workflows since, can't go."""
SETTING_UP: Final = "It’s being deployed to live now."
FLAGGED_NOW: Final = (
    "It can’t run on this platform under today’s rules, so it can’t be approved now. Ask the "
    "person who pressed Deploy to live to draft it again."
)
NEEDED_NOW: Final = "A setting is still needed, so it can’t be approved now."
NOTHING_APPROVED: Final = "Nothing was approved, and the request stays open."
"""After why, when the live check refuses an Approver's yes to a deploy (ADR 0067, section 7)."""
SAME_WORDS_WITHIN: Final = timedelta(minutes=2)
"""The same words from the same Operator within this long are one request asked twice, as a
retried send of the chat would ask it, so they answer the drafted workflow already started."""
STILL_DRAFTING: Final = "It’s still drafting."
IN_N8N_NOW: Final = "It’s open in n8n. Press Done in n8n first."
WAITING_FOR_SANDBOX: Final = "Waiting for n8n"
ASK_FOR_CHANGE_FIRST: Final = "Ask for a change first"
SANDBOX_DIDNT_ANSWER: Final = "n8n didn’t answer. Try again."
SANDBOX_HOLDS: Final[Mapping[SandboxState, str]] = {
    "building": WAITING_FOR_SANDBOX,
    "refused": ASK_FOR_CHANGE_FIRST,
    "not_answered": SANDBOX_DIDNT_ANSWER,
}
"""Why a draft can't be sent while the sandbox n8n has no good copy of it, by its copy's state, in
the card's words (ADR 0058, amended on 3 Dec 2026). The platform's n8n would refuse at set-up a
revision the sandbox n8n refused. It comes after every other reason, as the card shows it."""
NOT_IN_N8N: Final = "It isn’t open in n8n."
NOT_THIS_COPY: Final = "n8n moved another copy than this draft’s, so nothing was opened."
NO_SUCH_SETTING: Final = "It has no such setting."
NOT_OPENED: Final = "n8n didn’t take it, so it isn’t open. Try again."
NOT_READ: Final = "n8n didn’t show it, so nothing changed. Try again."
GONE_IN_N8N: Final = (
    "n8n no longer has it, so nothing came back. The revision before stays as it was."
)
KEYS_WAIT: Final = "Waiting for a write key, which comes in a later step."
READ_BACK: Final = "Read back from n8n."
NOTHING_CHANGED: Final = "Nothing changed yet."
NOTHING_TO_SAVE: Final = "Nothing to save."


def nothing_kept(copy: Mapping[str, Any], kept: Mapping[str, Any], team_zone: str) -> str:
    """Why Done kept nothing of a copy that runs as `kept` does: nothing changed, or only what the
    platform doesn't keep, named (I28)."""
    unkept = not_kept(copy, kept, team_zone)
    said = [*([] if unkept is None else [unkept]), *sign_ins_not_kept(copy, kept)]
    return " ".join([NOTHING_TO_SAVE, *said]) if said else NOTHING_CHANGED


FROM_NOTHING: Final = WorkflowPlan(
    name="New workflow",
    blocks=[
        PlanBlock(
            name="When clicking ‘Execute workflow’",
            type="n8n-nodes-base.manualTrigger",
            version=1,
            parameters={},
        )
    ],
    wires=[],
    settings=[],
)
"""The smallest plan n8n holds, one Manual Trigger, which a person builds on in the sandbox n8n,
or replaces (ADR 0058, point 6)."""
OPEN_IN_N8N: Final = "Open in n8n, with practice keys only."
DISCARDED: Final = "It was discarded."
DISCARDED_NOT_SET_UP: Final = "It was discarded, so nothing went live."
DISCARDABLE: Final[frozenset[DraftedState]] = frozenset({"draft", "waiting", "declined"})
"""Where a drafted workflow stands when its drafter may discard it: never while it is drafting,
deploying or deployed."""
BEFORE_THE_MOVE: Final = frozenset({"approved", "approval_off", "approval_not_needed"})
"""A deploy that n8n stopped taking in one of these may end with its discard: n8n holds none of
it yet."""
REFINED: Final = "Refined on practice copies."
"""The words a refined revision keeps, as an answer's revision keeps the answer."""


def opened_by(name: str, since: datetime, zone: str) -> str:
    return f"{name} has it open in n8n since {since.astimezone(ZoneInfo(zone)):%H:%M}."


def only_the_opener(name: str) -> str:
    return f"Only {name}, who opened it in n8n, can press Done in n8n."


def only_the_drafter(name: str) -> str:
    return f"Only {name}, who drafted it, can discard it."


def answer_first(needed: int) -> str:
    """The card asks one question at a time, so the words point at the one it shows and say how
    many follow."""
    return (
        "Answer 1 question first"
        if needed == 1
        else f"Answer this question, then {needed - 1} more"
    )


def cant_run(what: str, blocks: Sequence[str] = ()) -> str:
    """Why a revision with a stop can't be deployed, naming the first, and each block it is in."""
    named = listed([f"“{b}”" for b in dict.fromkeys(blocks)])
    return f"Can’t run on this platform as it is: {what[:1].lower()}{what[1:]}" + (
        f" ({named})." if named else "."
    )


def stop_words(stops: Sequence[Flag], failing: int) -> str | None:
    """Why the stops keep a revision from being deployed, naming the first stop's blocks. While a
    check fails, a system an Admin adds on Settings, Systems is left to that check's line, which
    names it with its Add button, so with only those the card says Fix N checks first beside it
    (walk 4, minor 8). Deploy to live still waits, for the checks."""
    said = [
        s
        for s in stops
        if not (failing and s.rule == "no_platform_key" and isinstance(s.clears, NeedsASetting))
    ]
    if not said:
        return None
    first = said[0]
    blocks = [s.block.text for s in said if s.rule == first.rule and s.block]
    if first.rule == "not_platform_key":
        next_ = first.clears.where if isinstance(first.clears, NeedsASetting) else OPEN_AND_DONE
    elif first.rule == "no_platform_key" and isinstance(first.clears, NeedsASetting):
        next_ = first.clears.where
    else:
        return cant_run(first.what, blocks)
    return f"{needs_its_key(blocks)} {next_}"


def needs_its_key(blocks: Sequence[str]) -> str:
    """Words for a stop a person can clear, where "can't run on this platform" sounds final."""
    names = list(dict.fromkeys(blocks))
    said = listed([f"“{b}”" for b in names])
    return f"{said} has no key yet." if len(names) == 1 else f"{said} have no key yet."


@dataclass(frozen=True)
class Refused:
    """409, with the words the card shows."""

    words: str
    newest: int | None = None
    """The newest revision, when the one named is older, so the client can show it first."""


@dataclass(frozen=True)
class Forbidden:
    """403, with the words the page shows."""

    words: str


@dataclass(frozen=True)
class NotFound:
    pass


@dataclass(frozen=True)
class Unavailable:
    """503, with the words the card shows: n8n didn't do it."""

    words: str


@dataclass(frozen=True)
class Revision:
    number: int
    asked_by: UserId
    words: str
    started_at: datetime
    state: Literal["drafting", "drafted", "not_drafted"]
    plan: WorkflowPlan | None
    document: dict[str, Any] | None
    digest: str | None
    said: str | None
    made_by: Literal["drafter", "answer", "n8n", "refined"] = "drafter"
    sources: Sources = field(default_factory=dict[str, Source])
    catalogue: str | None = None
    notes: tuple[str, ...] = ()
    sandbox: SandboxCopy | None = None
    """Where its copy in the sandbox n8n is (ADR 0058). None when it was never asked for."""
    instead: str | None = None
    """A task the drafter could draft in this one's place, when it couldn't draft it."""
    stored_digest: str | None = None
    """The digest it was stored with, when it was stored with a key's old name (#560)."""
    not_changed: str | None = None
    """Why the change it was asked for wasn't made, when the drafter couldn't make it. It is then
    the revision before it, as it was."""

    missing: Literal["booking_system"] | None = None
    progress: DraftProgress | None = None

    def is_version(self, digest: str) -> bool:
        """Whether the workflow version with this digest was set up from this revision, under
        the key names of today or of then."""
        return digest in (self.digest, self.stored_digest)


@dataclass(frozen=True)
class InN8n:
    """A drafted workflow open in someone's own n8n space, without its keys."""

    workflow_id: str
    by: UserId
    since: datetime
    revision: int


@dataclass(frozen=True)
class Kept:
    drafted_id: str
    owner: UserId
    use_case_id: str
    set_up_at: datetime | None
    set_up_approval: str | None
    """The deploy approval the set-up, its last try or its last problem, was for."""
    set_up_trying_at: datetime | None
    """When a try of that approval's set-up began to create the workflow in n8n."""
    set_up_n8n_id: str | None
    """The workflow n8n created on that try, recorded as soon as n8n named it."""
    set_up_problem: str | None
    revisions: tuple[Revision, ...]
    in_n8n: InN8n | None = None
    sandbox_sent_back: int | None = None
    """The revision whose refusal by the sandbox n8n went back to the drafter, once at most."""
    discarded_at: datetime | None = None
    """When its drafter discarded it. Nothing changes it, sets it up or lists it after that."""
    left_out: tuple[str, ...] = ()
    """The parts the Planner crossed on the words it started from, which the workflow it sets up
    keeps as its Left out (plan 4.6)."""

    @property
    def newest(self) -> Revision:
        return self.revisions[-1]

    @property
    def card_revision(self) -> int:
        """The newest revision that started a card: an answer's revision stays on its card."""
        return next(
            r.number for r in reversed(self.revisions) if r.made_by not in ("answer", "refined")
        )

    def revision(self, number: int) -> Revision:
        return next(r for r in self.revisions if r.number == number)

    @property
    def made(self) -> Maker:
        """Who began it: a person in the sandbox editor, or the Workflow drafter. Every layout of
        it says so on its note, after Done and any change too (walk 8, R-H1-01)."""
        first = self.revisions[0]
        return _maker(first.made_by, first.words)

    @property
    def parties(self) -> frozenset[UserId]:
        """Who described it and everyone who asked for a change. The sender joins at send."""
        return frozenset({self.owner, *(r.asked_by for r in self.revisions)})

    def current_plan(self, before: int) -> WorkflowPlan | None:
        """The plan as it stands before a revision: the newest one drafted before it."""
        drafted = [r.plan for r in self.revisions if r.number < before and r.plan is not None]
        return drafted[-1] if drafted else None


def _maker(made_by: str, words: str) -> Maker:
    return (
        "person"
        if made_by == "n8n" and words in (BUILT_IN_SANDBOX, BUILT_IN_N8N_BEFORE)
        else "drafter"
    )


async def made_of(conn: Connection, use_case_id: str) -> Maker | None:
    """Who began the drafted workflow a use case was set up from, as `Kept.made` says it. None
    for a use case no drafted workflow set up."""
    first = await (
        await conn.execute(
            "SELECT r.made_by, r.words FROM builder.drafted_revisions r"
            " JOIN builder.drafted_workflows w USING (drafted_id)"
            " WHERE w.use_case_id = %s ORDER BY r.revision LIMIT 1",
            (use_case_id,),
        )
    ).fetchone()
    return None if first is None else _maker(first["made_by"], first["words"])


class Drafting(Protocol):
    async def draft(
        self,
        words: str,
        facts: DrafterFacts,
        current: WorkflowPlan | None,
        *,
        report: DraftReporter | None = None,
    ) -> WorkflowDraftResult | NoModel | RuntimeDown: ...


class Facts(Protocol):
    async def known(self) -> KnownOptions: ...

    @property
    def sources(self) -> SourceReads:
        """Where a Read block reads, whose lists the draft card's questions offer."""
        ...


class Channels(Protocol):
    async def listed(self) -> ChannelList:
        """The Slack channels the platform's key can post in, as "#name", and how old the list
        is."""
        ...


class Editors(Protocol):
    """Operators' accounts in the sandbox n8n, where drafts are edited (ADR 0058, decision 3), as
    SandboxStaff keeps them."""

    @property
    def offered(self) -> bool:
        """A sandbox n8n is linked, with an editor people open."""
        ...

    @property
    def editor_url(self) -> str | None: ...

    async def may_edit(self, person: UserId) -> bool: ...

    async def editing(self, person: UserId) -> SandboxEditing: ...


class SettingUp(Protocol):
    """What the set-up needs of the platform's n8n: N8nWorkflows, which reads a workflow back
    after creating it. A draft is never put there to edit (ADR 0058, decision 3)."""

    async def error_workflow_id(self) -> str | None: ...

    async def n8n_version(self) -> str | None:
        """The n8n version the last bootstrap read from n8n itself, or None before any did."""
        ...

    async def save_draft(
        self,
        document: Mapping[str, Any],
        created: Callable[[str], Awaitable[None]] | None = None,
    ) -> SavedDraft: ...

    async def platform_project(self) -> str | None: ...

    async def workflows_in(self, project_id: str) -> list[ListedWorkflow]: ...

    async def look(self, workflow_id: str) -> N8nWorkflow | None: ...

    async def remove(self, workflow_id: str) -> None: ...

    async def change(
        self, workflow_id: str, expected_version_id: str, document: Mapping[str, Any], live: bool
    ) -> Written | ChangedInN8n:
        """Saves the document over n8n's draft of the workflow, under the version compare."""
        ...


@dataclass(frozen=True)
class Made:
    """A revision code made, and who made it."""

    by: UserId
    words: str
    how: Literal["answer", "n8n", "refined"]
    plan: WorkflowPlan
    sources: Sources
    catalogue: str | None
    notes: tuple[str, ...] = ()
    """What came back from n8n that didn't count, in words for the card."""
    idempotency_key: str | None = None


@dataclass(frozen=True)
class NewRevision:
    """A revision code kept, with its try on practice systems claimed in the same transaction."""

    number: int
    claimed: Claimed | None


@dataclass(frozen=True)
class Laid:
    """A plan as code laid it out and graded it, ready to keep as a revision."""

    document: dict[str, Any]
    grade: str
    findings: list[dict[str, Any]]


@dataclass(frozen=True)
class Checked:
    """A revision as code laid it out and checked it, under today's rules."""

    document: dict[str, Any]
    report: WorkflowReport
    settings: tuple[SettingNow, ...] = ()
    names: Mapping[UserId, str] = field(default_factory=dict[UserId, str])


@dataclass(frozen=True)
class VersionPlan:
    """The plan of the version a run ran, as a fix starts from it (ADR 0055, as amended 5 Dec
    2026), whichever way the version reached live: the drafted revision, the fix or the change
    whose document it holds, a version Save schedule, Undo, Roll back or Add the yes back made,
    read back against the version it came from, or a Planner layout read back from its own
    document."""

    use_case_id: str
    version: int
    drafted_id: str | None
    """The drafted workflow it was set up from. None for a Planner layout."""
    plan: WorkflowPlan
    digest: str
    """The version's own workflow digest."""
    sources: Sources
    made: Maker
    """Who first made the workflow, which a fix's layout names on its note."""
    time_zone: str
    """The time zone the version runs on, as its document holds it. A fix keeps it, so the fix
    changes only the failed part even once the team's time zone setting moved (W10f, finding 3)."""


def runs_on(document: Mapping[str, Any], team_zone: str) -> str:
    """The time zone a version runs on: its document's own, else the team's."""
    settings = document.get("settings")
    return zone_name(
        cast(Mapping[str, Any], settings) if isinstance(settings, Mapping) else {}, team_zone
    )


def answered_sources(base: Sources, plan: WorkflowPlan, answered_by: UserId) -> dict[str, Source]:
    """The sources of a fix a person answered: each setting whose value the answer changed is
    theirs, as typed."""
    given = {s.id: s for s in plan.settings}
    changed = {
        k: Source(given[k].value or "", "typed", answered_by)
        for k in given
        if k in base and base[k].value != given[k].value
    }
    return {**base, **changed}


@dataclass(frozen=True)
class FixLaid:
    """A fixed plan laid out as the drafted workflow's next version, and checked today."""

    document: dict[str, Any]
    grade: str
    report: WorkflowReport


@dataclass(frozen=True)
class SideApproval:
    """What the approval page shows of a fix or a change, which that side works out."""

    name: str
    use_case_id: str
    report: WorkflowExplained
    held: str | None
    """Why a yes can't be taken on it today, or None."""
    after_yes: AfterYesView | None
    """Where it stands, read as after a yes. Shown only once the approval says yes. None for a
    side whose deploy record says it."""
    fix: FixEvidenceView | None = None
    change: ChangeEvidenceView | None = None
    again: AgainEvidenceView | None = None
    document: Mapping[str, Any] | None = None
    """The new version as n8n runs it, which the page reads the Approvers each run asks from,
    as it does a drafted workflow's. None for a side that makes no new version."""
    simulation: SimulationView | None = None
    """A Planner layout's try on practice systems, by the version's digest, as a drafted
    workflow's page shows its own (I2). None for a side with its own evidence."""
    in_use: int | None = None
    """The version in use it goes live in place of, or again as. None for a draft, which has
    none."""
    back_to: int | None = None
    """The earlier version a roll back goes to. None for anything else."""
    owner: UserId | None = None
    """Whose draft it is, for the line its card says to a person who can't decide it: a Planner
    layout's owner. None for a side that isn't a draft, whose page keeps the gate's words."""


_SUBJECT_QUERIES: Final[tuple[tuple[DeployKind, str], ...]] = (
    (
        "draft",
        "SELECT drafted_id AS id, owner AS maker, use_case_id FROM builder.drafted_workflows"
        " WHERE drafted_id = ANY(%(ids)s) UNION ALL"
        " SELECT use_case_id AS id, owner AS maker, use_case_id FROM builder.use_cases"
        " WHERE use_case_id = ANY(%(ids)s)",
    ),
    (
        "change",
        "SELECT change_id AS id, opened_by AS maker, use_case_id FROM builder.changes"
        " WHERE change_id = ANY(%(ids)s)",
    ),
    (
        "fix",
        "SELECT fix_id AS id, asked_by AS maker, use_case_id FROM builder.fixes"
        " WHERE fix_id = ANY(%(ids)s)",
    ),
)
"""Where each kind of deploy approval's subject is kept, with whose it is."""


class KeyHistory(Protocol):
    async def saves(self, since: datetime) -> Sequence[Save]:
        """Each save of a connection since then, from the settings history."""
        ...


class ApprovalSide(Protocol):
    """A side of deploy approvals that is not a drafted workflow's: Fix it for me's (ADR 0055,
    section 7), keyed by its fix id, and a change to a live workflow's (ADR 0058, decision 5),
    keyed by its change id, where a drafted workflow's is keyed by its drafted id."""

    def owns(self, drafted_id: str) -> bool: ...

    async def approval(self, state: SetUpState, reworded: bool) -> SideApproval | None: ...

    async def held_now(self, state: SetUpState) -> str | None: ...

    async def approved(self, approved: ApprovedSetUp) -> SetUpFinished | TryAgain: ...

    async def gave_up(self, approved: ApprovedSetUp, detail: str) -> None: ...


class RefineSide(Protocol):
    """Refining a Check (ADR 0054, section 7), as a drafted workflow's view asks it."""

    async def view(
        self,
        drafted_id: str,
        newest: int,
        digest: str | None,
        editing: bool,
        simulation: SimulationView | None,
        viewer: Principal | None,
    ) -> RefinementView | None: ...


class DraftedWorkflows:
    def __init__(
        self,
        db: Database,
        drafting: Drafting,
        approvals: DeployApprovals,
        facts: Facts,
        n8n: SettingUp | None,
        public_base_url: str,
        time_zone: str,
        channels: Channels | None = None,
        editors: Editors | None = None,
        *,
        simulations: Simulations | None = None,
        sandbox: Copying | None = None,
        tell: TellReachNow = NO_TELL_FLOW,
        places: Places | None = None,
        defaults: TeamDefaults | None = None,
        practice_jira_address: str | None = None,
        task_states: TaskStates | None = None,
    ) -> None:
        self._db = db
        self._task_states = task_states
        self._practice_jira = practice_jira_address
        """The address of the platform's own practice Jira while it is the Jira in use, else None.
        A system at exactly this address is the practice copy, whatever its path says."""
        self._places = places
        """What the team's keys reach: the questions' lists, a pasted link and the checks before
        deploy (DG14). None where nothing is reachable, as in a test, which checks nothing."""
        self._defaults = defaults
        self._tell = tell
        """Whether the team's Tell flow is set, read when a report is drawn. Until it is, no
        report says a Tell tells the team."""
        self._drafting = drafting
        self._approvals = approvals
        self._facts = facts
        self._n8n = n8n
        self._public_base_url = public_base_url.rstrip("/")
        self._zone = time_zone
        self._channels = channels
        self._editors = editors
        self._cards = CardLibrary(db)
        self._running: set[asyncio.Task[None]] = set()
        self._progress_signals: WeakValueDictionary[tuple[str, int], asyncio.Event] = (
            WeakValueDictionary()
        )
        self._open_asked: dict[str, datetime] = {}
        self._simulations = simulations or Simulations(db, None)
        self._versions = UseCaseSimulations(db, self._simulations)
        self._sides: list[ApprovalSide] = []
        self._deploys: Deploys | None = None
        self._refinements: RefineSide | None = None
        self._key_history: KeyHistory | None = None
        self._copies = SandboxCopies(db, sandbox)
        self._copies.serve(self._sandbox_refused)

    @property
    def copies(self) -> SandboxCopies:
        """Each revision's copy in the sandbox n8n (ADR 0058), whose sweep the runner starts."""
        return self._copies

    def serve_deploys(self, deploys: Deploys) -> None:
        """Deploy to live, which moves a drafted workflow through this target, bound once both
        are built."""
        self._deploys = deploys
        deploys.serve(self)

    def serve_key_history(self, history: KeyHistory) -> None:
        """Without one, the decision card says it can't tell if a key is the same."""
        self._key_history = history

    def serve_side(self, side: ApprovalSide) -> None:
        """A fix's or a change's side, bound once both are built."""
        self._sides.append(side)

    def _side(self, drafted_id: str) -> ApprovalSide | None:
        return next((side for side in self._sides if side.owns(drafted_id)), None)

    def serve_refinements(self, refinements: RefineSide) -> None:
        """Refining a Check (ADR 0054, section 7), bound once both are built."""
        self._refinements = refinements

    async def revision_plan(self, drafted_id: str, number: int) -> tuple[WorkflowPlan, str] | None:
        """A drafted revision's plan and digest, or None while it has neither."""
        async with self._db.connection("builder") as conn:
            kept = await _kept(conn, drafted_id)
        if kept is None or not any(r.number == number for r in kept.revisions):
            return None
        revision = kept.revision(number)
        if revision.plan is None or revision.digest is None:
            return None
        return revision.plan, revision.digest

    async def keep_refined(
        self, drafted_id: str, number: int, plan: WorkflowPlan, by: UserId
    ) -> tuple[int, str] | Refused:
        """A refinement's plan as the revision after `number`, made by code with no model, and
        checked as any revision is: laid out, graded and tried on practice systems. Only while
        `number` is still the newest revision and still a draft, and only when the safety
        checker grades it safe. The person who asked for the refinement is its asker, so a
        party to its deploy approval."""
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
            kept = await _kept(uow.conn, drafted_id)
            if kept is None or kept.newest.number != number or kept.newest.plan is None:
                return Refused(NEWER_BELOW)
            if kept.in_n8n is not None or (
                kept.set_up_at is not None and await _held_revision(uow.conn, kept) is None
            ):
                return Refused(NEWER_BELOW)
            if kept.discarded_at is not None:
                return Refused(DISCARDED)
            going = await self._going(kept)
            if going is not None and going.revision == number:
                return Refused(NEWER_BELOW)
            if self._n8n is None or (error_workflow := await self._n8n.error_workflow_id()) is None:
                return Refused(N8N_NOT_READY)
            newest = kept.newest
            sources = carried(newest.sources, plan, {}, by)
            laid = await self._laid(kept.use_case_id, plan, error_workflow, sources, kept.made)
            if laid.grade != "can_run":
                return Refused(NO_LONGER_PASSES)
            made = Made(by, REFINED, "refined", plan, sources, newest.catalogue)
            new = await self._keep(uow.conn, kept, made, laid, uow.now)
        await self._started(drafted_id, new)
        return new.number, workflow_digest(laid.document)

    async def version_plan(self, use_case_id: str, version: int) -> VersionPlan | None:
        """The plan of version `version` of a workflow, whichever way it reached live, or None
        for a version the platform never held: one kept from n8n's editor, or that counts as
        one, a workflow made in n8n, the Software watchlist, or one with a key written into a
        block. A fix or a change gives its plan only once it went live."""
        async with self._db.connection("builder") as conn:
            return await self._version_plan(conn, use_case_id, version)

    async def change_plan(self, change_id: str) -> VersionPlan | None:
        """The plan of a change's version, which its deploy tried beside the version in use: its
        copy read back against the plan of the version it was made from, as Done read it (ADR
        0055, amended 6 Dec 2026). It is numbered as the version it would become. None for a
        change that holds no version, or one whose document isn't the one its digest names, and
        under the 5 Dec rules for a read-back: a key in it, or what a plan can't hold."""
        async with self._db.connection("builder") as conn:
            return await self._change_plan(conn, change_id)

    async def _change_plan(self, conn: Connection, change_id: str) -> VersionPlan | None:
        row = await (
            await conn.execute(
                "SELECT use_case_id, base_version, opened_by, document, digest"
                " FROM builder.changes WHERE change_id = %s",
                (change_id,),
            )
        ).fetchone()
        if row is None or row["document"] is None or row["digest"] is None:
            return None
        document = cast(dict[str, Any], row["document"])
        if workflow_digest(document) != row["digest"]:
            return None
        number = int(row["base_version"])
        base = await self._version_plan(conn, str(row["use_case_id"]), number)
        if base is None:
            return None
        by = UserId(row["opened_by"])
        return await self._read_against(conn, base, number + 1, document, by)

    async def _version_plan(
        self, conn: Connection, use_case_id: str, number: int
    ) -> VersionPlan | None:
        row = await (
            await conn.execute(
                "SELECT u.made_in_n8n_by, u.engine, v.template, v.document"
                " FROM builder.use_cases u JOIN builder.use_case_versions v"
                " ON v.use_case_id = u.use_case_id WHERE u.use_case_id = %s AND v.version = %s",
                (use_case_id, number),
            )
        ).fetchone()
        if row is None or row["document"] is None:
            return None
        versions = await versions_of(conn, use_case_id)
        # Before any document is matched: a version kept from n8n's editor holds no plan, though
        # its document may be one a revision, a fix or a change holds (the Fable review of W10b).
        if standing_source(versions, number) is None:
            return None
        document = cast(dict[str, Any], row["document"])
        digest = workflow_digest(document)
        drafted = await (
            await conn.execute(
                "SELECT drafted_id FROM builder.drafted_workflows"
                " WHERE use_case_id = %s AND set_up_at IS NOT NULL",
                (use_case_id,),
            )
        ).fetchone()
        kept = None if drafted is None else await _kept(conn, str(drafted["drafted_id"]))
        if kept is not None:
            for revision in reversed(kept.revisions):
                if revision.is_version(digest) and revision.plan is not None:
                    return VersionPlan(
                        use_case_id,
                        number,
                        kept.drafted_id,
                        revision.plan,
                        digest,
                        revision.sources,
                        kept.made,
                        runs_on(document, self._zone),
                    )
        fixed = await (
            await conn.execute(
                "SELECT plan, stopped_version, made_by, answered_by, change_id FROM builder.fixes"
                " WHERE use_case_id = %s AND digest = %s AND plan IS NOT NULL"
                " AND turned_on_at IS NOT NULL AND stopped_version < %s"
                " ORDER BY stored_at DESC LIMIT 1",
                (use_case_id, digest, number),
            )
        ).fetchone()
        if fixed is not None:
            # A fix of a change started from the change's version, whose sources it carries.
            base = (
                await self._version_plan(conn, use_case_id, int(fixed["stopped_version"]))
                if fixed["change_id"] is None
                else await self._change_plan(conn, str(fixed["change_id"]))
            )
            if base is None:
                return None
            plan = WorkflowPlan.model_validate(fixed["plan"])
            answered = fixed["answered_by"] if fixed["made_by"] == "answer" else None
            sources = (
                dict(base.sources)
                if answered is None
                else answered_sources(base.sources, plan, UserId(answered))
            )
            return VersionPlan(
                use_case_id,
                number,
                base.drafted_id,
                plan,
                digest,
                sources,
                base.made,
                runs_on(document, self._zone),
            )
        changed = await (
            await conn.execute(
                "SELECT base_version, opened_by FROM builder.changes WHERE use_case_id = %s"
                " AND digest = %s AND live_at IS NOT NULL AND base_version < %s"
                " ORDER BY opened_at DESC LIMIT 1",
                (use_case_id, digest, number),
            )
        ).fetchone()
        if changed is not None:
            base = await self._version_plan(conn, use_case_id, int(changed["base_version"]))
            if base is None:
                return None
            by = UserId(changed["opened_by"])
            return await self._read_against(conn, base, number, document, by)
        version = next(v for v in versions if v.number == number)
        match standing(version):
            case SameAs(number=earlier) if earlier < number:
                # Save schedule, Undo, Roll back or Add the yes back made it from an earlier one.
                base = await self._version_plan(conn, use_case_id, earlier)
                if base is None:
                    return None
                made, change = version.made, version.change
                by = change.by if change is not None else made.by if made is not None else None
                return await self._read_against(conn, base, number, document, by)
            case "as_set_up" | "approved" if (
                kept is None
                and row["made_in_n8n_by"] is None
                and row["engine"] == "own"
                and row["template"] != SOFTWARE_WATCHLIST.key
                and (version.made is None or version.made.kind == "moved_to_n8n")
            ):
                # A Planner layout: the platform laid it out from our own blocks.
                read = read_back_any(document, await self._options(), self._zone)
                if isinstance(read, NotReadBack) or read.kept:
                    return None
                plan = never_guessed(read.plan)
                return await self._laid_as_held(
                    VersionPlan(
                        use_case_id,
                        number,
                        None,
                        plan,
                        digest,
                        dict(read.sources),
                        "planner",
                        runs_on(document, self._zone),
                    ),
                    document,
                )
            case _:
                return None

    async def _read_against(
        self,
        conn: Connection,
        base: VersionPlan,
        number: int,
        document: dict[str, Any],
        by: UserId | None,
    ) -> VersionPlan | None:
        """Version `number`, made from `base`, read back against its plan as Done reads a copy
        back. None when it holds a key, holds what a plan can't, nobody is named as its maker, or
        the plan doesn't lay out to it (`_laid_as_held`)."""
        laid = await (
            await conn.execute(
                "SELECT document FROM builder.use_case_versions"
                " WHERE use_case_id = %s AND version = %s",
                (base.use_case_id, base.version),
            )
        ).fetchone()
        if by is None or laid is None or laid["document"] is None or holds_a_key(document):
            return None
        read = read_back(
            document, base.plan, laid["document"], await self._options(), by, self._zone
        )
        if isinstance(read, NotReadBack):
            return None
        plan = never_guessed(read.plan)
        sources = numbers_read_back(
            base.plan,
            plan,
            as_read_back(plan, carried(base.sources, plan, read.sources, by)),
            by,
            steps_of(document),
        )
        sources = tells_read_back(base.plan, plan, sources, by)
        return await self._laid_as_held(
            VersionPlan(
                base.use_case_id,
                number,
                base.drafted_id,
                plan,
                workflow_digest(document),
                sources,
                base.made,
                runs_on(document, self._zone),
            ),
            document,
        )

    async def _laid_as_held(
        self, read: VersionPlan, document: Mapping[str, Any]
    ) -> VersionPlan | None:
        """The plan read back from the version's document, only if it lays out, as a fix of it
        is laid out, to that document as n8n runs it (`run_digest`) under the same name. A
        read-back that lost something would show on the fix's page as no change, while the fix
        changes it (the Fable review of W10b, minor 3). The error workflow and the time zone are
        the version's own, as every layout sets them again."""
        settings = document.get("settings")
        error_workflow = (
            cast(Mapping[str, Any], settings).get("errorWorkflow")
            if isinstance(settings, Mapping)
            else None
        )
        if not isinstance(error_workflow, str):
            return None
        laid = await self._check(
            read.use_case_id, read.plan, error_workflow, read.sources, read.made, read.time_zone
        )
        if run_digest(laid) != run_digest(document) or laid.get("name") != document.get("name"):
            return None
        return read

    async def drafter_facts(self) -> DrafterFacts:
        """The team's facts, as the drafter gets them."""
        return await self._facts_for()

    async def fix_laid(
        self,
        ran: VersionPlan,
        plan: WorkflowPlan,
        sources: Sources,
        document: Mapping[str, Any] | None = None,
    ) -> FixLaid | None:
        """A fixed plan laid out as the next version of the version `ran`, on the time zone that
        version runs on, with the platform's keys, or the `document` stored for it, graded and
        reported under today's rules. None while n8n's error workflow isn't loaded."""
        error_workflow = None if self._n8n is None else await self._n8n.error_workflow_id()
        if error_workflow is None:
            return None
        if document is None:
            document = await self._check(
                ran.use_case_id, plan, error_workflow, sources, ran.made, ran.time_zone
            )
        known = await self._facts.known()
        graded = grade(dict(document), error_workflow, self._zone, known, kept_zone=ran.time_zone)
        report, _, _ = await self._report(document, plan, sources, None, ran.time_zone)
        return FixLaid(dict(document), graded.grade, report)

    async def started_for_turn(
        self, owner: Principal, key: str
    ) -> tuple[str, tuple[str, ...]] | None:
        """Recover a saved draft before asking the model again. The unique key belongs to its
        Operator. A retry reads the original omissions even if the gateway is now unavailable."""
        async with self._db.transaction("builder") as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT drafted_id, left_out FROM builder.drafted_workflows"
                    " WHERE owner = %s AND idempotency_key = %s",
                    (owner.user_id, key),
                )
            ).fetchone()
        if row is None:
            return None
        return str(row["drafted_id"]), tuple(str(part) for part in row["left_out"])

    async def start(
        self,
        owner: Principal,
        words: str,
        idempotency_key: str | None = None,
        same_words_within: timedelta | None = None,
        left_out: Sequence[str] = (),
    ) -> DraftedWorkflowView | Refused:
        """A new drafted workflow, drafting its first revision now. The same key from the same
        Operator answers the drafted workflow it started, and so do the same words within
        `same_words_within`, for a request with no key of its own. `left_out` is the parts the
        Planner crossed on the words, which the workflow it sets up keeps as its Left out."""
        outcome, _ = await self.start_once(
            owner, words, idempotency_key, same_words_within, left_out
        )
        return outcome

    async def start_once(
        self,
        owner: Principal,
        words: str,
        idempotency_key: str | None,
        same_words_within: timedelta | None,
        left_out: Sequence[str],
    ) -> tuple[DraftedWorkflowView | Refused, bool]:
        if PASTED_KEY.search(words):
            return Refused(KEY_PASTED), False
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))", (f"drafted.start:{owner.user_id}",)
            )
            started: str | None = None
            if idempotency_key is not None:
                # A different turn may have identical words. Keep the key binding even
                # when that earlier draft was created just moments ago.
                same_words_within = None
            if idempotency_key is not None or same_words_within is not None:
                row = await (
                    await uow.conn.execute(
                        "SELECT d.drafted_id FROM builder.drafted_workflows d"
                        " JOIN builder.drafted_revisions r"
                        " ON r.drafted_id = d.drafted_id AND r.revision = 1"
                        " WHERE d.owner = %s AND (d.idempotency_key = %s"
                        " OR (%s::interval IS NOT NULL AND r.words = %s"
                        " AND d.discarded_at IS NULL AND d.created_at > %s - %s::interval))"
                        " ORDER BY d.created_at DESC LIMIT 1",
                        (
                            owner.user_id,
                            idempotency_key,
                            same_words_within,
                            words,
                            uow.now,
                            same_words_within,
                        ),
                    )
                ).fetchone()
                if row is not None:
                    started = str(row["drafted_id"])
            drafted_id = new_id("dw")
            if started is None:
                await _start_in(uow, drafted_id, owner.user_id, words, idempotency_key, left_out)
        if started is not None:
            # Viewed once the transaction ends: its checks may ask Jira (#495).
            return await self._viewed(started, owner), False
        self._draft_in_the_background(drafted_id, 1)
        return await self._viewed(drafted_id, owner), True

    async def start_reviewed(
        self,
        viewer: Principal,
        chat: str,
        review: Review,
        key: str,
        checked: Snapshot,
        words: str,
        effects: ReviewedEffects,
    ) -> Receipt | Refused:
        """Only the scoped receipt can replay this start. A legacy key must never recover it
        under another sign-in or chat, even with the same effective Operator."""
        owner = operator(viewer, chat)
        store = DiscoveryStore(self._db)
        if prior := await store.result(owner, review, key):
            return prior
        if PASTED_KEY.search(words):
            return Refused(KEY_PASTED)
        if self._task_states is None:
            raise DiscoveryUnavailable
        read = await self._task_states.read(owner)
        receipt = Receipt("general", new_id("dw"), "")
        async with store.claim(owner, review, key, checked, receipt, effects) as won:
            if isinstance(won, Receipt):
                return won
            await _start_in(won, receipt.draft_id, viewer.user_id, words, None, ())
            focus = DraftFocus(drafted_id=receipt.draft_id, revision=1)
            state = TaskState(words, "draft_started", plan=focus, started_here=True)
            if await self._task_states.keep_in(won, read, state) is None:
                raise DiscoveryConflict
        self._draft_in_the_background(receipt.draft_id, 1)
        return receipt

    async def change(
        self,
        drafted_id: str,
        asker: Principal,
        revision: int,
        words: str,
        idempotency_key: str | None = None,
        *,
        from_chat: str | None = None,
        replace_approval_id: str | None = None,
    ) -> DraftedWorkflowView | Refused | NotFound:
        """A change from a chat selection may move only the time. With Ask for a change open,
        the drafter gets the plan as it stands and the words,
        and its whole new plan is the next revision. Only an explicitly named request is replaced.
        The same key from the same person on this drafted workflow answers it as it is now, with
        the revision that key made, and makes no other. A change of an older revision is refused
        with the newest revision's number."""
        if PASTED_KEY.search(words):
            return Refused(KEY_PASTED)
        if from_chat is not None:
            if replace_approval_id is not None:
                return Refused(REVIEW_APPROVAL)
            return await self._change_time(
                drafted_id, asker, revision, words, idempotency_key, from_chat
            )
        # Take the draft lock before the request lock, but hold the request until the builder
        # has committed. A concurrent decision either wins first or sees the replaced request.
        async with (
            AsyncExitStack() as pending,
            self._db.holding("builder", f"drafted:{drafted_id}") as uow,
        ):
            kept = await _kept(uow.conn, drafted_id)
            if kept is None:
                return NotFound()
            number: int | None = None
            if not await _made_with(uow.conn, drafted_id, asker.user_id, idempotency_key):
                if kept.set_up_at is not None and await _held_revision(uow.conn, kept) is None:
                    return Refused(SET_UP_ALREADY)
                if kept.discarded_at is not None:
                    return Refused(DISCARDED)
                if revision != kept.newest.number:
                    return Refused(NEWER_BELOW, newest=kept.newest.number)
                if self._drafting_now(kept.newest):
                    return Refused(STILL_DRAFTING)
                if kept.in_n8n is not None:
                    return Refused(IN_N8N_NOW)
                if not _asks_for_draft_change(words):
                    return Refused(NEED_CHANGE)
                going = await going_on(uow.conn, kept.use_case_id)
                if _lived(going) == "deploying":
                    return Refused(SETTING_UP)
                if going is not None:
                    if (
                        going.state != "waiting"
                        or going.approval_id is None
                        or going.approval_id != replace_approval_id
                        or going.subject_id != drafted_id
                        or going.revision != revision
                    ):
                        return Refused(REVIEW_APPROVAL)
                    replacing = self._approvals.replacing_request(
                        going.approval_id, drafted_id, revision
                    )
                    if not await pending.enter_async_context(replacing):
                        return Refused(REVIEW_APPROVAL)
                elif replace_approval_id is not None:
                    return Refused(REVIEW_APPROVAL)
                number = kept.newest.number + 1
                await _begin(
                    uow.conn, drafted_id, number, asker.user_id, words, uow.now, idempotency_key
                )
        if number is None:
            # The key made its revision before. Viewed once the transaction ends, as start's is.
            return await self._viewed(drafted_id, asker)
        if replace_approval_id is not None and self._deploys is not None:
            await self._deploys.follow(kept.use_case_id)
        self._draft_in_the_background(drafted_id, number)
        return await self._viewed(drafted_id, asker)

    async def _change_time(
        self,
        drafted_id: str,
        person: Principal,
        revision: int,
        words: str,
        key: str | None,
        chat: str,
    ) -> DraftedWorkflowView | Refused | NotFound:
        """A narrow follow-up on the revision actually read in a question or seen in chat.
        As for an answer to a setting, a waiting approval, live or newer revision blocks it.
        Never start the drafter or replace an approval on this path."""
        stale = Refused("Open the draft and choose Ask for a change to continue.")
        if self._task_states is None or key is None:
            return stale
        new = None
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
            kept = await _kept(uow.conn, drafted_id)
            if kept is None:
                return NotFound()
            if not await _made_with(uow.conn, drafted_id, person.user_id, key):
                if refused := await self._not_a_draft(kept, person, revision):
                    return refused
                before = kept.newest
                if before.plan is None or (change := time_follow_up(before.plan, words)) is None:
                    return Refused(
                        "I couldn’t change just one run time. Check the schedule on the draft."
                    )
                if self._n8n is None or (error := await self._n8n.error_workflow_id()) is None:
                    return Refused(N8N_NOT_READY)
                target = DraftFocus(drafted_id=drafted_id, revision=revision)
                if not await self._task_states.advance_draft(uow, owner_of(person, chat), target):
                    return stale
                setting, value = change
                plan = with_answer(before.plan, setting, value, "filled")
                given = {setting: Source(value, "typed", person.user_id)}
                sources = carried(before.sources, plan, given, person.user_id)
                made = Made(
                    person.user_id,
                    words,
                    "answer",
                    plan,
                    sources,
                    before.catalogue,
                    idempotency_key=key,
                )
                laid = await self._laid(kept.use_case_id, plan, error, sources, kept.made)
                new = await self._keep(uow.conn, kept, made, laid, uow.now)
        if new is not None:
            await self._started(drafted_id, new)
        return await self._viewed(drafted_id, person)

    async def view(
        self, drafted_id: str, viewer: Principal | None = None
    ) -> DraftedWorkflowView | None:
        async with self._db.connection("builder") as conn:
            kept = await _kept(conn, drafted_id)
        if kept is None:
            return None
        kept = await self._past_its_time(kept)
        self._ensure_copy(kept)
        self._ensure_open_copy(kept)
        return await self._view(kept, viewer, ASK_NOW)

    async def listed(self, person: Principal, use_case_id: str | None = None) -> DraftedListView:
        """The drafted workflows not set up yet that the person described, and those waiting for
        an approval they may decide now, as Home's Needs you has them (walk Z1, W3), the newest
        saved first, so a draft can be found again once its chat is gone. With use_case_id, the
        one that becomes that workflow, whoever described it, as anyone may read a drafted
        workflow: its Sticky Note in n8n links there. One that couldn't be drafted has nothing to
        carry on, so it is left out, and so is one its drafter discarded. A draft open in the
        sandbox is asked after as a read asks, so a copy the sandbox lost shows in the list's next
        read."""
        decides = await self._decides(person)
        kept = await self._not_set_up(person, use_case_id, decides)
        for one in kept:
            self._ensure_open_copy(one)
        items = await self._items(kept, decides)
        return DraftedListView(drafted=sorted(items, key=lambda i: i.saved_at, reverse=True))

    async def how_many_listed(self, person: Principal) -> int:
        """How many rows `listed` gives this person, for the rail's count of Workflows (I12). It
        only counts, so it asks after no copy in the sandbox."""
        decides = await self._decides(person)
        return len(await self._items(await self._not_set_up(person, None, decides), decides))

    async def _decides(self, person: Principal) -> Mapping[str, str]:
        """Each drafted workflow whose deploy approval the person may decide now, by the gate's
        own rule, with that approval."""
        return {
            state.request.drafted_id: state.request.id
            for state in await self._approvals.waiting_for(person)
        }

    async def _not_set_up(
        self, person: Principal, use_case_id: str | None, decides: Mapping[str, str]
    ) -> list[Kept]:
        which = (
            "(owner = %s OR drafted_id = ANY(%s))" if use_case_id is None else "use_case_id = %s"
        )
        found = (person.user_id, list(decides)) if use_case_id is None else (use_case_id,)
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT drafted_id FROM builder.drafted_workflows"
                    f" WHERE set_up_at IS NULL AND discarded_at IS NULL AND {which}",
                    found,
                )
            ).fetchall()
            kept = [k for r in rows if (k := await _kept(conn, str(r["drafted_id"]))) is not None]
        return [await self._past_its_time(k) for k in kept]

    async def _items(
        self, kept: Sequence[Kept], decides: Mapping[str, str]
    ) -> list[DraftedItemView]:
        return [
            item.model_copy(update={"approval_to_decide": decides.get(item.drafted_id)})
            for one in kept
            if (item := await self._item(one)) is not None
        ]

    async def _item(self, kept: Kept) -> DraftedItemView | None:
        """The drafted workflow as Workflows lists it, in the draft card's states, or None when
        it couldn't be drafted."""
        newest = kept.newest
        state: ListedState
        sent_at = None
        declined_by: str | None = None
        reason: str | None = None
        if newest.state == "drafting" and self._drafting_now(newest):
            state = "drafting"
        elif newest.state != "drafted" or newest.plan is None:
            return None
        else:
            mine = await self._mine(kept)
            lived = _lived(mine)
            if lived == "deployed":
                return None
            state = lived
            if mine is not None and state == "waiting":
                sent_at = mine.pressed_at
            if mine is not None and state == "declined" and mine.approval_id is not None:
                asked = await self._approvals.get(mine.approval_id)
                said = None if asked is None else _approval_view(asked)
                declined_by = None if said is None else said.decided_by
                reason = None if said is None else said.reason
        return DraftedItemView(
            drafted_id=kept.drafted_id,
            use_case_id=kept.use_case_id,
            name=next((r.plan.name for r in reversed(kept.revisions) if r.plan), None),
            state=state,
            in_n8n=kept.in_n8n is not None,
            saved_at=newest.started_at,
            sent_at=sent_at,
            declined_by=declined_by,
            reason=reason,
        )

    def _ensure_copy(self, kept: Kept) -> None:
        """Asks again for the newest revision's copy, which a restart may have lost (ADR 0058,
        decision 2). Not once its drafted workflow is set up or discarded, as its copies went
        then, and never while someone has it open for editing, which would lose what they
        changed."""
        newest = kept.newest
        gone = kept.set_up_at is not None or kept.discarded_at is not None
        if newest.document is not None and not gone and kept.in_n8n is None:
            self._copies.ensure(kept.drafted_id, newest.number, newest.sandbox)

    def _ensure_open_copy(self, kept: Kept) -> None:
        """A copy someone has open is never made again, so one the sandbox n8n lost, as in a
        reset, left the draft open there for good, with a way to an editor page n8n no longer
        has. A read asks, at most once a minute, whether the sandbox still holds it."""
        held = kept.in_n8n
        if held is None or not self._copies.available:
            return
        now = self._db.clock()
        asked = self._open_asked.get(kept.drafted_id)
        if asked is not None and now - asked < ASK_AGAIN_AFTER:
            return
        self._open_asked[kept.drafted_id] = now
        task = asyncio.create_task(self._lost_in_n8n(kept.drafted_id, held), context=apart())
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def _lost_in_n8n(self, drafted_id: str, held: InN8n) -> None:
        """Once the sandbox n8n answers that it holds no such copy, the editing ends as Stop
        editing ends it, and the revision gets a new copy to open again. What the person changed
        there went with the copy. A sandbox that didn't answer changes nothing."""
        try:
            async with self._db.connection("builder") as conn:
                kept = await _kept(conn, drafted_id)
            if kept is None or kept.in_n8n != held:
                return
            digest = kept.revision(held.revision).digest
            assert digest is not None
            if await self._copies.held(drafted_id, digest, held.workflow_id) is not None:
                return
            async with self._db.transaction("builder") as uow:
                await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
                now = await _kept(uow.conn, drafted_id)
                if now is None or now.in_n8n != held:
                    return
                await _out_of_n8n(uow.conn, drafted_id)
            self._copies.start(drafted_id, held.revision)
            log.info("the sandbox n8n lost the copy of %s open there, so it is a draft", drafted_id)
        except Exception as error:
            log.error(
                "could not ask after the open copy of %s: %s", drafted_id, type(error).__name__
            )

    async def deploy(
        self, drafted_id: str, person: Principal, revision: int, drawn: str | None = None
    ) -> DraftedWorkflowView | Refused | NotFound:
        """Deploy to live (ADR 0061), only when nothing is still needed and the check found
        nothing. Its parties are everyone who described it, changed it or answered its questions,
        and the person who pressed. With approval off, a press while an Approver's yes is still
        awaited withdraws that request and goes. `drawn` is the digest of the version the
        workflow's page drew, which must be the revision pressed. Its writes are asked about
        before the lock, and the checks inside only look them up (#495)."""
        async with self._db.connection("builder") as conn:
            before = await _kept(conn, drafted_id)
        newest = None if before is None else before.newest.document
        writes = await read_writes(self._places, [newest])
        async with self._db.holding("builder", f"drafted:{drafted_id}") as uow:
            kept = await _kept(uow.conn, drafted_id)
            if kept is None:
                return NotFound()
            if self._deploys is None:
                return Refused(NO_DEPLOYS)
            view = await self._view(kept, person, writes)
            if revision != kept.newest.number:
                return Refused(NEWER_BELOW, newest=kept.newest.number)
            if not view.can_deploy:
                return Refused(view.why_not_deploy or _not_now(view.state) or COULDNT_DRAFT)
            newest = kept.newest
            if drawn is not None and drawn != newest.digest:
                return Refused(NOT_AS_DRAWN)
            assert newest.document is not None and newest.digest is not None
            assert newest.plan is not None and view.report is not None
            if workflow_digest(newest.document) != newest.digest:
                log.error(
                    "drafted %s revision %d no longer matches its digest", drafted_id, revision
                )
                return Refused(COULDNT_DRAFT)
            pressed = await self._deploys.press(
                Pressing(
                    use_case_id=kept.use_case_id,
                    subject_id=drafted_id,
                    revision=newest.number,
                    digest=newest.digest,
                    ask=_ask(kept, newest.plan.name, view.report, person.user_id),
                    document=newest.document,
                ),
                person,
            )
            if isinstance(pressed, Stop):
                return Refused(pressed.words)
        return await self._viewed(drafted_id, person)

    async def answer(
        self, drafted_id: str, person: Principal, answer: DraftAnswerIn
    ) -> DraftedWorkflowView | Refused | NotFound:
        """An answer to one of its questions, or a guessed setting changed: code reads it and
        lays out the next revision, with no model. Words shaped like a key are refused before
        anything is kept. The person who answers becomes a party to its deploy approval."""
        given_text = answer.typed or answer.link
        if given_text is not None and PASTED_KEY.search(given_text):
            return Refused(KEY_PASTED)
        if sum(x is not None for x in (answer.choice, answer.typed, answer.link)) != 1:
            return Refused(NOT_A_CHOICE)
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
            kept = await _kept(uow.conn, drafted_id)
            if kept is None:
                return NotFound()
            if (refused := await self._not_a_draft(kept, person, answer.revision)) is not None:
                return refused
            newest = kept.newest
            assert newest.plan is not None
            assert newest.document is not None
            settings = (
                *settings_of(newest.plan, newest.sources),
                *number_settings(newest.document, newest.sources),
                *tell_settings(newest.plan, newest.sources, await self._tell.now()),
            )
            setting = next((s for s in settings if s.id == answer.setting), None)
            if setting is None:
                return Refused(NO_SUCH_SETTING)
            options = await self._options()
            named: Named | None = None
            if answer.link is not None:
                linked = await self._linked(setting, answer.link, options)
                if isinstance(linked, str):
                    return Refused(linked)
                named, read = linked, Answered(linked.value, True)
            else:
                read = read_answer(setting, options, choice=answer.choice, typed=answer.typed)
            if isinstance(read, Unread):
                return Refused(read.words)
            if self._n8n is None or (error_workflow := await self._n8n.error_workflow_id()) is None:
                return Refused(N8N_NOT_READY)
            match setting.kind:
                case "ask_above":
                    plan = with_number(newest.plan, setting.block or "", read.value)
                case "tell":
                    plan = with_tell(newest.plan, setting.block or "", read.value)
                case _:
                    mark: Mark = "filled" if read.filled else "needed"
                    plan = with_answer(newest.plan, setting.id, read.value, mark)
            how: How = "link" if named else "chose" if answer.choice is not None else "typed"
            source = Source(read.value, how, person.user_id, None if named is None else named.name)
            given = {setting.id: source} if read.filled else {}
            before = {k: v for k, v in newest.sources.items() if k != setting.id}
            sources = carried(before, plan, given, person.user_id)
            new = await self._keep(
                uow.conn,
                kept,
                Made(
                    person.user_id,
                    _answered_words(setting, read),
                    "answer",
                    plan,
                    sources,
                    newest.catalogue,
                ),
                await self._laid(kept.use_case_id, plan, error_workflow, sources, kept.made),
                uow.now,
            )
        await self._started(drafted_id, new)
        return await self._viewed(drafted_id, person)

    async def _linked(self, setting: SettingNow, link: str, facts: DrafterFacts) -> Named | str:
        """The place a pasted link names, through the system's key, or why not in words. A
        project for Propose a change must be one of the team's own, as when picked."""
        if setting.kind not in LINKED or self._places is None:
            return NO_LINK
        named = await named_by(self._places, cast(LinkKind, setting.kind), link)
        if isinstance(named, Named) and _writes_elsewhere(setting, facts, named.value):
            return NOT_OURS
        return named

    async def open_in_n8n(
        self, drafted_id: str, person: Principal, revision: int
    ) -> DraftedWorkflowView | Refused | Forbidden | NotFound | Unavailable:
        """Edit in n8n (ADR 0058, decision 3): opens the newest revision's copy in the sandbox
        n8n, in the person's own space there, without the platform's keys. The copy is made, or
        changed back in place to the revision should anyone have changed it since, then moved
        into their space. Only an Operator with n8n access and a ready account there may. Nothing
        else changes the drafted workflow, and nothing makes its copy again or removes it, until
        Done in n8n reads it back or its opener stops editing."""
        if self._editors is None or not self._editors.offered or not self._copies.available:
            return Refused(NO_EDITING)
        editing = await self._editors.editing(person.user_id)
        if not isinstance(editing, CanEdit):
            return cant_edit(editing, person)
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
            kept = await _kept(uow.conn, drafted_id)
            if kept is None:
                return NotFound()
            if kept.in_n8n is not None and kept.in_n8n.by == person.user_id:
                # A draft open in n8n draws no checks before deploy.
                return await self._view(kept, person, NOTHING_READ)
            if (refused := await self._not_a_draft(kept, person, revision)) is not None:
                return refused
            newest = kept.newest
            assert newest.document is not None and newest.digest is not None
            if isinstance(newest.sandbox, CopyRefused):
                return Refused(REFUSED_THERE)
            made = await self._copies.ready(
                uow.conn,
                drafted_id,
                newest.number,
                newest.digest,
                newest.document,
                newest.sandbox,
                uow.now,
            )
            if isinstance(made, SandboxRefused):
                return Refused(REFUSED_THERE)
            if isinstance(made, SandboxDidntAnswer):
                return Unavailable(SandboxDown().words)
            match await self._copies.move(drafted_id, newest.digest, editing.email, made):
                case DraftCopyOut(workflow_id=workflow_id) if workflow_id == made:
                    pass
                case DraftCopyOut():
                    log.error("the sandbox moved another copy than %s's", drafted_id)
                    return Refused(NOT_THIS_COPY)
                case NoSandboxAccount():
                    return Refused(SANDBOX_NOT_MADE)
                case SandboxDidntAnswer():
                    return Unavailable(SandboxDown().words)
                case None:
                    return Unavailable(NOT_OPENED)
            await uow.conn.execute(
                "UPDATE builder.drafted_workflows SET in_n8n_id = %s, in_n8n_by = %s,"
                " in_n8n_since = %s, in_n8n_revision = %s WHERE drafted_id = %s",
                (workflow_id, person.user_id, uow.now, newest.number, drafted_id),
            )
        log.info("%s opened %s in the sandbox n8n as %s", person.user_id, drafted_id, workflow_id)
        return await self._viewed(drafted_id, person)

    async def done_in_n8n(
        self, drafted_id: str, person: Principal
    ) -> DraftedWorkflowView | Refused | Forbidden | NotFound | Unavailable:
        """Done in n8n: takes the copy the person edited out of their space in the sandbox n8n,
        so nothing they save after Done goes unseen, then reads it back as a new revision they
        made, laid out again with what the sandbox hid and the platform's keys put back, checked
        again and tried on practice systems again. Their copy becomes the new revision's copy.
        What a plan can't hold, or anything shaped like a key, comes back as words, and the copy
        goes back into their space to put right."""
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
            kept = await _kept(uow.conn, drafted_id)
            if kept is None:
                return NotFound()
            held = kept.in_n8n
            if held is None:
                return Refused(NOT_IN_N8N)
            if held.by != person.user_id:
                names = await self._approvals.names([held.by])
                return Forbidden(only_the_opener(names[held.by]))
            opened = kept.revision(held.revision)
            assert opened.plan is not None and opened.document is not None
            assert opened.digest is not None
            if not await self._copies.give_back(drafted_id, opened.digest, held.workflow_id):
                return Unavailable(NOT_READ)
            copy = await self._copies.held(drafted_id, opened.digest, held.workflow_id)
            if isinstance(copy, SandboxDidntAnswer):
                return Unavailable(NOT_READ)
            if copy is None:
                await _out_of_n8n(uow.conn, drafted_id)
                return Refused(GONE_IN_N8N)
            document = copy.document.model_dump(mode="json")
            if holds_a_key(document):
                # Never the value, nor where it is: only that the read-back was refused.
                log.warning("refused to read %s back from the sandbox: it holds a key", drafted_id)
                return await self._put_back(uow, kept, copy, person, Refused(KEY_IN_N8N))
            if self._n8n is None or (error_workflow := await self._n8n.error_workflow_id()) is None:
                return await self._put_back(uow, kept, copy, person, Refused(N8N_NOT_READY))
            back = hidden_back(document, opened.document)
            read = read_back(
                back,
                opened.plan,
                opened.document,
                await self._options(),
                person.user_id,
                self._zone,
            )
            if isinstance(read, NotReadBack):
                return await self._put_back(uow, kept, copy, person, Refused(read.words))
            plan = never_guessed(read.plan)
            sources = numbers_read_back(
                opened.plan,
                plan,
                as_read_back(plan, carried(opened.sources, plan, read.sources, person.user_id)),
                person.user_id,
                steps := steps_of(back),
            )
            sources = tells_read_back(opened.plan, plan, sources, person.user_id)
            plan = without_usual_numbers(plan, sources, steps)
            laid = await self._laid(kept.use_case_id, plan, error_workflow, sources, kept.made)
            if not read.notes and runs_as(opened.document, laid.document):
                # Opened and Done with nothing changed: the revision it was opened from is still
                # the newest, as a change's Done keeps nothing then (walk, 12 Dec 2026). What the
                # person typed that the platform can't take is kept with its words, so they see
                # why it was asked again.
                return await self._put_back(
                    uow,
                    kept,
                    copy,
                    person,
                    Refused(nothing_kept(back, opened.document, self._zone)),
                )
            zone = (TIME_ZONE_NOT_KEPT,) if zone_not_kept(back, laid.document, self._zone) else ()
            new = await self._keep(
                uow.conn,
                kept,
                Made(
                    person.user_id,
                    READ_BACK,
                    "n8n",
                    plan,
                    sources,
                    opened.catalogue,
                    (*read.notes, *zone, *sign_ins_not_kept(back, laid.document)),
                ),
                laid,
                uow.now,
            )
            await _out_of_n8n(uow.conn, drafted_id)
        log.info("%s read %s back from the sandbox n8n", person.user_id, drafted_id)
        await self._started(drafted_id, new, adopt=held.workflow_id)
        return await self._viewed(drafted_id, person)

    async def _put_back(
        self, uow: UnitOfWork, kept: Kept, copy: HeldCopyOut, person: Principal, refused: Refused
    ) -> Refused | Unavailable:
        """Done kept nothing, so the copy goes back into the person's space to put right. Why it
        didn't go back, when it didn't, else why Done kept nothing."""
        held = kept.in_n8n
        assert held is not None
        opened = kept.revision(held.revision)
        assert opened.digest is not None
        if self._editors is None:
            return refused
        editing = await self._editors.editing(person.user_id)
        if not isinstance(editing, CanEdit):
            return refused
        back = await self._copies.back_in_space(kept.drafted_id, opened.digest, copy, editing.email)
        match back:
            case str() as workflow_id:
                pass
            case SandboxRefused():
                return Refused(REFUSED_THERE)
            case NoSandboxAccount():
                return Refused(SANDBOX_NOT_MADE)
            case SandboxDidntAnswer() | None:
                return Unavailable(NOT_OPENED)
        if workflow_id != held.workflow_id:
            await record(uow.conn, kept.drafted_id, opened.number, CopyBuilt(workflow_id), uow.now)
            await uow.conn.execute(
                "UPDATE builder.drafted_workflows SET in_n8n_id = %s WHERE drafted_id = %s",
                (workflow_id, kept.drafted_id),
            )
        return refused

    async def stop_in_n8n(
        self, drafted_id: str, person: Principal
    ) -> DraftedWorkflowView | Forbidden | NotFound | Unavailable:
        """Stop editing in n8n, the way out when Done can't read the copy back: nothing changed in
        the sandbox is kept. The copy first leaves the person's space, as for Done, and while the
        sandbox won't take it nothing changes. Then it is changed back to the revision in place,
        in the background as after Done. The drafted workflow is a draft again, to change, open
        again or turn on. Only the person who opened it may, as for Done. Stopping one nobody has
        open changes nothing."""
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
            kept = await _kept(uow.conn, drafted_id)
            if kept is None:
                return NotFound()
            held = kept.in_n8n
            if held is not None and held.by != person.user_id:
                names = await self._approvals.names([held.by])
                return Forbidden(only_the_opener(names[held.by]))
            if held is not None:
                opened = kept.revision(held.revision)
                assert opened.digest is not None
                if not await self._copies.give_back(drafted_id, opened.digest, held.workflow_id):
                    return Unavailable(NOT_READ)
                await _out_of_n8n(uow.conn, drafted_id)
        if held is not None:
            self._copies.start(drafted_id, held.revision, adopt=held.workflow_id)
            log.info("%s stopped editing %s in the sandbox n8n", person.user_id, drafted_id)
        return await self._viewed(drafted_id, person)

    async def discard(
        self, drafted_id: str, person: Principal
    ) -> DraftedWorkflowView | Refused | Forbidden | NotFound:
        """Discard: only the Operator who drafted it may, and not while it is drafting, open in
        the sandbox, deploying or deployed. A deploy approval still waiting is withdrawn first,
        under the gate's own lock, so an Approver's yes either came first, and it isn't discarded,
        or is refused. Its sandbox copies go in the background, the sweep trying again any that
        stay, and it leaves every list. The record stays, with who discarded it and when.
        Discarding it again answers it as it is."""
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
            kept = await _kept(uow.conn, drafted_id)
            if kept is None:
                return NotFound()
            if kept.owner != person.user_id:
                names = await self._approvals.names([kept.owner])
                return Forbidden(only_the_drafter(names[kept.owner]))
            if kept.discarded_at is not None:
                # A discarded draft draws no checks before deploy.
                return await self._view(kept, person, NOTHING_READ)
            if kept.set_up_at is not None:
                return Refused(SET_UP_ALREADY)
            if self._drafting_now(kept.newest):
                return Refused(STILL_DRAFTING)
            if (held := kept.in_n8n) is not None:
                if held.by == person.user_id:
                    return Refused(IN_N8N_NOW)
                names = await self._approvals.names([held.by])
                return Refused(opened_by(names[held.by], held.since, self._zone))
            await self._approvals.withdraw_waiting(drafted_id)
            going = await self._going(kept)
            if going is not None and going.gave_up and going.state in BEFORE_THE_MOVE:
                assert self._deploys is not None
                await self._deploys.withdraw(going, person.user_id)
            elif _lived(going) == "deploying":
                return Refused(SETTING_UP)
            await uow.conn.execute(
                "UPDATE builder.drafted_workflows SET discarded_at = %s, discarded_by = %s"
                " WHERE drafted_id = %s",
                (uow.now, person.user_id, drafted_id),
            )
        if self._deploys is not None:
            await self._deploys.follow(kept.use_case_id)
        self._copies.remove(drafted_id)
        log.info("%s discarded %s", person.user_id, drafted_id)
        return await self._viewed(drafted_id, person)

    async def build_in_sandbox(
        self, person: Principal, idempotency_key: str | None = None
    ) -> DraftedWorkflowView | Refused | Forbidden | NotFound | Unavailable:
        """Build it in the sandbox (ADR 0058, point 6): a drafted workflow from nothing, opened at
        once in the person's own space in the sandbox n8n as Edit in n8n opens one. Its first
        revision is the smallest plan n8n holds, made by the person. Done in n8n reads it back
        as it reads back any drafted workflow, so it goes through the same checks and the same
        deploy approval. The same key from the same Operator answers the drafted workflow it
        made, opened again."""
        if self._editors is None or not self._editors.offered or not self._copies.available:
            return Refused(NO_EDITING)
        editing = await self._editors.editing(person.user_id)
        if not isinstance(editing, CanEdit):
            return cant_edit(editing, person)
        if self._n8n is None or (error_workflow := await self._n8n.error_workflow_id()) is None:
            return Refused(N8N_NOT_READY)
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))", (f"drafted.start:{person.user_id}",)
            )
            found = None
            if idempotency_key is not None:
                found = await (
                    await uow.conn.execute(
                        "SELECT drafted_id FROM builder.drafted_workflows"
                        " WHERE owner = %s AND idempotency_key = %s",
                        (person.user_id, idempotency_key),
                    )
                ).fetchone()
            if found is None:
                drafted_id, use_case_id = new_id("dw"), new_id("uc")
                await uow.conn.execute(
                    "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at,"
                    " use_case_id, idempotency_key) VALUES (%s, %s, %s, %s, %s)",
                    (drafted_id, person.user_id, uow.now, use_case_id, idempotency_key),
                )
                taken = await names_in_use(uow.conn, use_case_id)
                plan = FROM_NOTHING.model_copy(update={"name": free_name(FROM_NOTHING.name, taken)})
                made = Made(person.user_id, BUILT_IN_SANDBOX, "n8n", plan, {}, None)
                laid = await self._laid(use_case_id, plan, error_workflow, {}, "person")
                await _insert_revision(uow.conn, drafted_id, 1, made, laid, None, uow.now)
                number = 1
            else:
                drafted_id = str(found["drafted_id"])
                kept = await _kept(uow.conn, drafted_id)
                assert kept is not None
                number = kept.newest.number
        log.info("%s builds %s in the sandbox n8n", person.user_id, drafted_id)
        return await self.open_in_n8n(drafted_id, person, number)

    async def _not_a_draft(self, kept: Kept, person: Principal, revision: int) -> Refused | None:
        """Why the newest revision can't be answered or opened in n8n now."""
        if (held := kept.in_n8n) is not None:
            if held.by == person.user_id:
                return Refused(IN_N8N_NOW)
            names = await self._approvals.names([held.by])
            return Refused(opened_by(names[held.by], held.since, self._zone))
        if revision != kept.newest.number:
            return Refused(NEWER_BELOW, newest=kept.newest.number)
        # Only its state is read, under the caller's lock, so its writes aren't asked about.
        view = await self._view(kept, person, NOTHING_READ)
        if view.state != "draft":
            return Refused(_not_now(view.state) or COULDNT_DRAFT)
        if kept.set_up_at is not None and view.moved_revision is None:
            return Refused(CHANGED_SINCE_SET_UP)
        return None

    async def _keep(
        self, conn: Connection, kept: Kept, made: Made, laid: Laid, now: datetime
    ) -> NewRevision:
        """A revision code made, with no model: from an answer or read back from n8n. With
        nothing still needed, its simulation's running row goes in the same transaction. Where
        there is a sandbox n8n, its copy's building mark always does."""
        number = kept.newest.number + 1
        await _insert_revision(
            conn, kept.drafted_id, number, made, laid, self._copies.building, now
        )
        if not needs_nothing(made.plan, made.sources, laid.document):
            return NewRevision(number, None)
        return NewRevision(number, await self._simulations.claim(conn, laid.document, now))

    async def _started(self, drafted_id: str, new: NewRevision, adopt: str | None = None) -> None:
        """Once the transaction that kept a revision commits: its try on practice systems and
        its copy in the sandbox n8n, both in the background. With `adopt`, the copy a person
        edited becomes the new revision's."""
        await self._simulations.start(new.claimed)
        self._copies.start(drafted_id, new.number, adopt)

    async def _sandbox_refused(
        self, drafted_id: str, number: int, findings: tuple[str, ...]
    ) -> None:
        """The sandbox n8n refused a revision's copy (ADR 0058, decision 1). A revision the
        drafter wrote goes back to it as an Edit with n8n's words (ADR 0051, section 1, step 6),
        once for each drafted workflow, while it is still the newest and a draft nobody sent or
        has open in n8n. Any other is kept, with n8n's words on the card as advice: a person's,
        or one after the drafter had its go."""
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
            kept = await _kept(uow.conn, drafted_id)
            if kept is None:
                return
            await record(uow.conn, drafted_id, number, CopyRefused(findings, False), uow.now)
            revision = kept.revision(number)
            if not await self._sends_back(kept, revision):
                return
            sent = await uow.conn.execute(
                "UPDATE builder.drafted_workflows SET sandbox_sent_back = %s"
                " WHERE drafted_id = %s AND sandbox_sent_back IS NULL",
                (number, drafted_id),
            )
            if sent.rowcount != 1:
                return
            words = sent_back_words(findings)
            await _begin(uow.conn, drafted_id, number + 1, revision.asked_by, words, uow.now)
        log.info("sent %s revision %d back to the drafter with n8n's words", drafted_id, number)
        self._draft_in_the_background(drafted_id, number + 1)

    async def _sends_back(self, kept: Kept, revision: Revision) -> bool:
        if revision.made_by != "drafter" or kept.sandbox_sent_back is not None:
            return False
        if revision.number != kept.newest.number or kept.set_up_at is not None:
            return False
        if kept.in_n8n is not None or kept.discarded_at is not None:
            return False
        deploy = await self._latest(kept)
        return (
            deploy is None
            or deploy.revision != revision.number
            or deploy.state in ("withdrawn", "expired")
        )

    async def approval(
        self, approval_id: str, viewer: Principal, reworded: bool = False
    ) -> DeployApprovalView | None:
        return await self._page(approval_id, viewer, reworded)

    async def _page(
        self, approval_id: str, viewer: Principal | None, reworded: bool = False
    ) -> DeployApprovalView | None:
        """The request's page for this viewer, or for Teams, which has none."""
        state = await self._approvals.get(ApprovalId(approval_id))
        if state is None:
            return None
        if (side := self._side(state.request.drafted_id)) is not None:
            return await self._side_approval(side, state, viewer, reworded)
        async with self._db.connection("builder") as conn:
            kept = await _kept(conn, state.request.drafted_id)
        assert kept is not None
        revision = kept.revision(state.request.revision)
        assert revision.document is not None and revision.plan is not None
        checked = await self._checked(kept, revision, None if viewer is None else viewer.user_id)
        deploys = self._deploys
        deploy = None if deploys is None else await deploys.of_approval(state.request.id)
        why_not = await self._why_not(state, viewer, kept.owner, deploy, _held_by_today(checked))
        described = None if deploy is None else deploy.described
        renewals: Mapping[str, Renewal] = {} if deploys is None else await deploys.renewals()
        when = version_asks_when(revision.document)
        facts = DeployApprovalFacts(
            approval_id=state.request.id,
            drafted_id=kept.drafted_id,
            revision=revision.number,
            name=revision.plan.name,
            digest=state.request.digest,
            approval=_approval_view(state),
            needs=_asked_view(state, deploy),
            made_by=await self._made_by(state),
            report=view_of(checked.report, kept.use_case_id, revision.plan.name),
            you_can_decide=viewer is not None and why_not is None,
            why_not=why_not,
            decline_reasons=list(DECLINE_REASONS),
            deploy=None if deploy is None else await self._deploy_view(deploy),
            systems=_systems_view(described, renewals, self._practice_jira, ZoneInfo(self._zone)),
            writes=_writes_view(described),
            after_yes=None,
            simulation=None
            if revision.digest is None
            else await self._simulations.view(state.request.digest, False),
            approvers=asked_approvers(revision.document),
            asks_on_each_run=asks_on_each_run(revision.document),
            asks_above=when.above,
            asks_note=when.note,
        )
        return await self._with_card(facts, state, kept.owner, viewer)

    async def _side_approval(
        self, side: ApprovalSide, state: SetUpState, viewer: Principal | None, reworded: bool
    ) -> DeployApprovalView | None:
        """A side's deploy approval: the new version's report and its evidence, which its side
        works out, under the gate's own rule, with what its deploy record keeps once it has one,
        as a Planner layout's has."""
        shown = await side.approval(state, reworded)
        if shown is None:
            return None
        deploys = self._deploys
        deploy = None if deploys is None else await deploys.of_approval(state.request.id)
        why_not = await self._why_not(state, viewer, shown.owner, deploy, shown.held)
        described = None if deploy is None else deploy.described
        renewals: Mapping[str, Renewal] = {} if deploys is None else await deploys.renewals()
        when = ON_EACH_RUN if shown.document is None else version_asks_when(shown.document)
        compared, since = (
            (None, None) if deploy is None else await self._compared(deploy, shown, state)
        )
        facts = DeployApprovalFacts(
            approval_id=state.request.id,
            drafted_id=state.request.drafted_id,
            revision=state.request.revision,
            name=shown.name,
            digest=state.request.digest,
            approval=_approval_view(state),
            needs=_asked_view(state, deploy),
            made_by=await self._made_by(state),
            report=shown.report,
            you_can_decide=viewer is not None and why_not is None,
            why_not=why_not,
            decline_reasons=list(DECLINE_REASONS),
            deploy=None if deploy is None else await self._deploy_view(deploy),
            systems=_systems_view(described, renewals, self._practice_jira, ZoneInfo(self._zone)),
            writes=_writes_view(described),
            after_yes=shown.after_yes if isinstance(state.status, Approved) else None,
            fix=shown.fix,
            change=shown.change,
            again=shown.again,
            compared=compared,
            simulation=shown.simulation,
            approvers=None if shown.document is None else asked_approvers(shown.document),
            asks_on_each_run=shown.document is None or asks_on_each_run(shown.document),
            asks_above=when.above,
            asks_note=when.note,
        )
        owners = await self.makers([shown.use_case_id])
        return await self._with_card(facts, state, owners.get(shown.use_case_id), viewer, since)

    async def _compared(
        self, deploy: Deploy, shown: SideApproval, state: SetUpState
    ) -> tuple[ComparedView, Since] | tuple[None, None]:
        """What the page and the card compare the version with. None for a request from before the
        platform kept the last approved version, which draws as it did."""
        assert self._deploys is not None
        kept = deploy.last_approved
        if kept is NOT_RECORDED or shown.in_use is None or shown.document is None:
            return None, None
        before = None if kept is None else await self._deploys.get(kept)
        if before is not None and before.version is None:
            before = None
        use_case_id, in_use, document = shown.use_case_id, shown.in_use, shown.document
        approved = edits = then = None
        async with self._db.connection("builder") as conn:
            if before is not None:
                approved = await self._approved_version(conn, before)
                then = await version_document(conn, use_case_id, approved.version)
                edits = edits_between(then, document)
            if shown.again is not None:
                changes, count = [SAME_VERSION], 0
            else:
                found = edits_between(await version_document(conn, use_case_id, in_use), document)
                changes, count = differs(in_use, found), None if found is None else len(found)
            no_approver = await never_approved(
                conn, use_case_id, 0 if approved is None else approved.version, in_use
            )
            back_to = None
            if shown.back_to is not None:
                was = await version_approved(conn, use_case_id, shown.back_to)
                back_to = BackTo(
                    shown.back_to,
                    None if was is None else await self._approved_version(conn, was),
                )
        since = Since(approved, edits, in_use, count, no_approver, back_to)
        if before is not None:
            since = await self._with_places(since, deploy, before, shown, state, then)
        view = compared_view(
            in_use,
            changes,
            before,
            () if approved is None else approved.by,
            None if approved is None else approved.at,
            ZoneInfo(self._zone),
        )
        return view, since

    async def _with_places(
        self,
        since: Since,
        deploy: Deploy,
        before: Deploy,
        shown: SideApproval,
        state: SetUpState,
        document: Mapping[str, Any] | None,
    ) -> Since:
        """With where each system was in the last approved version, whose deploy is `before` and
        which is `document`, and what each risk was then."""
        assert self._deploys is not None and shown.document is not None
        places = SystemsThen(
            before.described, deploy.described, await self._keys_since(before, state)
        )
        used = () if deploy.described is None else deploy.described.systems
        since = replace(
            since,
            systems=systems_since(before.described, deploy.described, self._practice_jira),
            same_places=deploy.described is not None
            and all(places.of(place.system) == ([], []) for place in used),
        )
        if since.edits is None or document is None:
            return since
        old = view_of(await self._deploys.report_of(document), shown.use_case_id, shown.name)
        compared = comparison(
            read_version(document, old.touches, before.described),
            read_version(shown.document, shown.report.touches, deploy.described),
            places,
            before,
        )
        reasons = () if deploy.risk is None else deploy.risk.reasons
        notes = [flag for flag in shown.report.flags if flag.clears == "note"]
        return replace(since, risk=risk_since(compared, document, old.flags, reasons, notes))

    async def _keys_since(self, before: Deploy, state: SetUpState) -> KeySaves | None:
        """Each key saved since the last approved version was pressed, up to the last answer once
        the request is decided."""
        if self._key_history is None or self._deploys is None:
            return None
        saves = KeySaves(
            await self._key_history.saves(before.pressed_at),
            await self._deploys.settings_only(),
            await self._deploys.without_key(),
        )
        over = isinstance(state.status, Approved | Declined) and state.decisions
        return saves.until(state.decisions[-1].at if over else None)

    async def _approved_version(self, conn: Connection, deploy: Deploy) -> ApprovedVersion:
        assert deploy.version is not None
        names = await self._approvals.names(deploy.approvers)
        return ApprovedVersion(
            deploy.version,
            tuple(names[a] for a in deploy.approvers),
            await last_yes_at(conn, deploy.deploy_id),
        )

    async def _why_not(
        self,
        state: SetUpState,
        viewer: Principal | None,
        owner: UserId | None,
        deploy: Deploy | None,
        held: str | None,
    ) -> str | None:
        """Why this viewer can't decide it now. `held` is why today's rules hold it."""
        if viewer is None:
            return None
        refusal = await self._approvals.why_not(state, viewer)
        if (ended := await self._ended(state)) is not None:
            return ended
        if refusal is not None:
            return _page_why_not(refusal, viewer, owner, deploy, approved_first(state))
        return CONNECTED_IT if await self._connected_it(state.request.id, viewer) else held

    async def _with_card(
        self,
        facts: DeployApprovalFacts,
        state: SetUpState,
        owner: UserId | None,
        viewer: Principal | None,
        since: Since | None = None,
    ) -> DeployApprovalView:
        """The decision card beside its facts (ADR 0075), with everyone on it by name."""
        request = state.request
        owners = () if owner is None else (owner,)
        names = await self._approvals.names(
            {*request.parties, *owners, *(d.by for d in state.decisions)}
        )
        approvers = await self._approvals.approvers_among(request.parties)
        return with_card(
            facts,
            DeployAsked(
                name=request.name,
                whose=None if owner is None else names[owner],
                parties=tuple(sorted({names[p] for p in approvers})),
                answers=tuple(
                    GateAnswer(names[d.by], d.verdict is Verdict.APPROVE, d.at, d.reason)
                    for d in state.decisions
                ),
                zone=ZoneInfo(self._zone),
                cant_count=CANT_COUNT[state.status.fault]
                if isinstance(state.status, Invalid)
                else None,
                kept=viewer is None,
                since=since,
            ),
        )

    async def makers(self, subject_ids: Sequence[str]) -> dict[str, UserId]:
        """Whose draft each deploy approval asks about, by the id it is filed under: a drafted
        workflow's drafter, or the Operator who set up a Planner layout. The person who pressed
        Deploy to live may be someone else (walk, 12 Dec 2026). A fix, a change and Deploy to
        live again are filed under ids of their own, so none of them is here."""
        if not subject_ids:
            return {}
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT drafted_id AS id, owner FROM builder.drafted_workflows"
                    " WHERE drafted_id = ANY(%(ids)s)"
                    " UNION ALL SELECT use_case_id AS id, owner FROM builder.use_cases"
                    " WHERE use_case_id = ANY(%(ids)s)",
                    {"ids": list(subject_ids)},
                )
            ).fetchall()
        return {row["id"]: UserId(row["owner"]) for row in rows}

    async def subjects(self, subject_ids: Sequence[str]) -> dict[str, DeploySubject]:
        """What each deploy approval asks about, by the id it is filed under: a draft, a change, a
        fix or Deploy to live again, with whose it is and the workflow it belongs to."""
        found: dict[str, DeploySubject] = {}
        if not subject_ids:
            return found
        ids = list(subject_ids)
        async with self._db.connection("builder") as conn:
            for kind, query in _SUBJECT_QUERIES:
                for row in await (await conn.execute(query, {"ids": ids})).fetchall():
                    found[row["id"]] = DeploySubject(kind, UserId(row["maker"]), row["use_case_id"])
        for subject in ids:
            if subject.startswith(AGAIN) and subject not in found:
                found[subject] = DeploySubject("again", None, subject.removeprefix(AGAIN))
        return found

    async def _made_by(self, state: SetUpState) -> str | None:
        subject = state.request.drafted_id
        maker = (await self.makers([subject])).get(subject)
        if maker is None:
            return None
        return state.names.get(maker) or (await self._approvals.names([maker]))[maker]

    async def decide(
        self, approval_id: str, viewer: Principal, decision: DeployDecisionIn
    ) -> tuple[DeployApprovalView, bool] | Forbidden | NotFound:
        """The gate decides. True with a decision recorded now, False with one recorded before."""
        verdict = Verdict.APPROVE if decision.verdict == "approve" else Verdict.DECLINE
        state = await self._approvals.get(ApprovalId(approval_id))
        if state is not None and (ended := await self._ended(state)) is not None:
            return Forbidden(ended)
        if await self._connected_it(ApprovalId(approval_id), viewer):
            return Forbidden(CONNECTED_IT)
        if verdict is Verdict.APPROVE:
            held = await self._held_now(approval_id)
            if isinstance(held, NotFound):
                return held
            if held is not None:
                return Forbidden(held)
            if (unfit := await self._writes_unfit(ApprovalId(approval_id))) is not None:
                return Forbidden(unfit)
        decided = await self._approvals.decide(
            ApprovalId(approval_id), viewer, verdict, Digest(decision.digest), decision.reason
        )
        match decided:
            case SetUpRefused(refusal):
                return Forbidden(WHY_NOT[refusal])
            case SetUpDecided(repeated=repeated):
                if self._deploys is not None:
                    await self._deploys.decided(ApprovalId(approval_id))
                view = await self.approval(approval_id, viewer)
                assert view is not None
                return view, not repeated
            case _:
                return NotFound()

    async def set_up(self, approved: ApprovedSetUp) -> SetUpFinished | TryAgain:
        """The builder's half of a decided approval: the deploy goes on from it (ADR 0061), a
        drafted workflow's here, and a side's, a Planner layout's, a fix's or a change's, through
        that side."""
        if (side := self._side(approved.drafted_id)) is not None:
            return await side.approved(approved)
        if self._deploys is not None:
            await self._deploys.decided(approved.approval_id)
        return SetUpFinished()

    def owns(self, deploy: Deploy) -> bool:
        return deploy.subject_id is not None and self._side(deploy.subject_id) is None

    async def ask(self, deploy: Deploy) -> DeployAsk | Stop:
        """The deploy approval for the revision a press named, while it is still the newest."""
        assert deploy.subject_id is not None
        async with self._db.connection("builder") as conn:
            kept = await _kept(conn, deploy.subject_id)
        if kept is None or kept.discarded_at is not None:
            return Stop(DISCARDED_NOT_SET_UP)
        newest = kept.newest
        if newest.number != deploy.revision or newest.digest != deploy.digest:
            return Stop(CHANGED)
        assert newest.plan is not None
        report = view_of(
            (await self._checked(kept, newest)).report, kept.use_case_id, newest.plan.name
        )
        return _ask(kept, newest.plan.name, report, deploy.pressed_by)

    async def document(self, deploy: Deploy) -> Mapping[str, Any] | None:
        assert deploy.subject_id is not None
        async with self._db.connection("builder") as conn:
            kept = await _kept(conn, deploy.subject_id)
        if kept is None or deploy.revision is None:
            return None
        return kept.revision(deploy.revision).document

    async def newest(self, deploy: Deploy) -> bool | None:
        assert deploy.subject_id is not None
        async with self._db.connection("builder") as conn:
            kept = await _kept(conn, deploy.subject_id)
        if kept is None or kept.discarded_at is not None:
            return False
        newest = kept.newest
        return (newest.number, newest.digest) == (deploy.revision, deploy.digest)

    async def move(self, deploy: Deploy, by: Principal) -> Moved | Stop | TryAgain:
        """The pressed revision as a Draft in the platform's n8n project (ADR 0058, decision 4):
        created through n8n's API, read back, and kept only when its digest equals the pressed
        one. A workflow an earlier try or a set-up from before ADR 0061 left there with the same
        digest is taken as it is, so a retry never makes a second one."""
        assert deploy.subject_id is not None and deploy.digest is not None
        again = await self._move_again(deploy)
        if again is not None:
            return again
        claimed: Claimed | None = None
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{deploy.subject_id}", alone=True)
            kept = await _kept(uow.conn, deploy.subject_id)
            if kept is None:
                return Stop(CHANGED)
            if kept.set_up_at is not None:
                return await _moved_before(uow.conn, kept, deploy)
            if kept.discarded_at is not None:
                return Stop(DISCARDED_NOT_SET_UP)
            newest = kept.newest
            if (
                deploy.revision != newest.number
                or newest.digest != deploy.digest
                or newest.document is None
                or newest.plan is None
                or workflow_digest(newest.document) != deploy.digest
            ):
                return Stop(CHANGED)
            n8n = self._n8n
            if n8n is None:
                return Stop(NO_N8N)
            error_workflow = await n8n.error_workflow_id()
            if error_workflow is None:
                return TryAgain("n8n’s error workflow is not loaded")
            known = await self._facts.known()
            graded = grade(newest.document, error_workflow, self._zone, known)
            if graded.stops:
                return Stop(NO_LONGER_PASSES)
            try:
                held = await _left_by_an_earlier_try(n8n, kept, deploy.digest)
                if held is None:
                    await self._tried(kept.drafted_id, deploy.deploy_id, None)

                    async def created(workflow_id: str) -> None:
                        await self._tried(kept.drafted_id, deploy.deploy_id, workflow_id)

                    saved = await n8n.save_draft(newest.document, created)
                    held = Held(saved.workflow_id, saved.version_id, _with_pins(saved))
            except NotKeptAsSent:
                return Stop(CHANGED)
            except (N8nError, httpx.HTTPError) as error:
                return TryAgain(f"n8n did not answer ({type(error).__name__})")
            if workflow_digest(held.document) != deploy.digest:
                await n8n.remove(held.workflow_id)
                return Stop(CHANGED)
            try:
                await _insert_use_case(
                    uow.conn,
                    kept,
                    held.workflow_id,
                    held.version_id,
                    held.document,
                    grading_mark(error_workflow, self._zone),
                    [f.text for f in graded.findings],
                    kept.parties | {deploy.pressed_by},
                    deploy.deploy_id,
                    uow.now,
                )
            except Exception:
                await n8n.remove(held.workflow_id)
                raise
            # Graded just now. Its digest is the pressed revision's, so it is tried only when
            # that revision never was, such as one that waited for a write key (ADR 0054).
            claimed = await self._versions.claim(uow.conn, kept.use_case_id, uow.now)
        await self._simulations.start(claimed)
        # The platform's n8n holds the version now (ADR 0058, decision 4). A copy that won't go
        # is left for the sweep, and never holds the deploy back.
        self._copies.remove(deploy.subject_id)
        log.info(
            "moved %s revision %d into n8n as %s, a draft, for deploy %s",
            deploy.subject_id,
            newest.number,
            kept.use_case_id,
            deploy.deploy_id,
        )
        return Moved(1, held.workflow_id, held.version_id, _settings(held.document), held.document)

    async def _move_again(self, deploy: Deploy) -> Moved | Stop | TryAgain | None:
        """W16h A1: a newer revision of a draft whose earlier deploy moved it into the platform's
        n8n and never put it live, written over that same workflow's draft there under n8n's
        version compare, read back, and kept as the workflow's next version, as set up (ADR 0058,
        decision 4). Only the pressed revision, which an Approver approved when approval is on.
        A try cut off after n8n kept it takes what n8n holds. None for any other draft, and for
        one whose workflow holds the pressed revision already, which `_moved_before` takes."""
        assert deploy.subject_id is not None and deploy.digest is not None
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{deploy.subject_id}", alone=True)
            kept = await _kept(uow.conn, deploy.subject_id)
            if kept is None or await _held_revision(uow.conn, kept) is None:
                return None
            row = await (
                await uow.conn.execute(
                    "SELECT u.n8n_workflow_id, v.version, v.n8n_version_id, v.document"
                    " FROM builder.use_cases u JOIN builder.use_case_versions v"
                    " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
                    " WHERE u.use_case_id = %s FOR UPDATE OF u",
                    (kept.use_case_id,),
                )
            ).fetchone()
            assert row is not None
            if workflow_digest(row["document"]) == deploy.digest:
                return None
            newest = kept.newest
            if (
                deploy.revision != newest.number
                or newest.digest != deploy.digest
                or newest.document is None
                or newest.plan is None
                or workflow_digest(newest.document) != deploy.digest
                or row["n8n_workflow_id"] is None
                or row["n8n_version_id"] is None
            ):
                return Stop(CHANGED)
            n8n = self._n8n
            if n8n is None:
                return Stop(NO_N8N)
            error_workflow = await n8n.error_workflow_id()
            if error_workflow is None:
                return TryAgain("n8n’s error workflow is not loaded")
            graded = grade(newest.document, error_workflow, self._zone, await self._facts.known())
            if graded.stops:
                return Stop(NO_LONGER_PASSES)
            workflow_id = str(row["n8n_workflow_id"])
            try:
                there = await n8n.look(workflow_id)
                if there is None or there.active_version_id is not None:
                    return Stop(CHANGED)
                if workflow_digest(_with_pins(there)) != deploy.digest:
                    written = await n8n.change(
                        workflow_id, str(row["n8n_version_id"]), newest.document, live=False
                    )
                    if isinstance(written, ChangedInN8n):
                        return Stop(CHANGED)
                    there = await n8n.look(workflow_id)
                    if there is None or there.version_id != written.version_id:
                        return Stop(CHANGED)
            except (N8nError, httpx.HTTPError) as error:
                return TryAgain(f"n8n did not answer ({type(error).__name__})")
            document = _with_pins(there)
            if workflow_digest(document) != deploy.digest:
                return Stop(CHANGED)
            version = int(row["version"]) + 1
            await _insert_version(
                uow.conn,
                kept,
                version,
                there.version_id,
                document,
                grading_mark(error_workflow, self._zone),
                [f.text for f in graded.findings],
                kept.parties | {deploy.pressed_by},
                uow.now,
            )
            await uow.conn.execute(
                "UPDATE builder.drafted_workflows SET set_up_approval = %s, set_up_revision = %s"
                " WHERE drafted_id = %s",
                (deploy.deploy_id, newest.number, kept.drafted_id),
            )
            claimed = await self._versions.claim(uow.conn, kept.use_case_id, uow.now)
        await self._simulations.start(claimed)
        self._copies.remove(deploy.subject_id)
        log.info(
            "moved %s revision %d into n8n workflow %s as version %d, a draft, for deploy %s",
            deploy.subject_id,
            newest.number,
            workflow_id,
            version,
            deploy.deploy_id,
        )
        return Moved(version, workflow_id, there.version_id, _settings(document), document)

    async def _tried(self, drafted_id: str, deploy_id: str, workflow_id: str | None) -> None:
        """Kept at once, outside the move's own transaction, so a try cut off after n8n created
        the workflow leaves the next try the id to look for."""
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.drafted_workflows SET set_up_approval = %s,"
                " set_up_trying_at = %s, set_up_n8n_id = %s, set_up_problem = NULL"
                " WHERE drafted_id = %s AND set_up_at IS NULL",
                (deploy_id, uow.now, workflow_id, drafted_id),
            )

    async def gave_up(self, approved: ApprovedSetUp, detail: str) -> None:
        """A drafted workflow's deploy keeps its own tries, so only a fix's or a change's side
        hears of one that gave up."""
        if (side := self._side(approved.drafted_id)) is not None:
            await side.gave_up(approved, detail)

    async def card(self, approval_id: ApprovalId) -> DecisionCard | None:
        """The request's decision card for Teams to keep: the lines its page says, without what is
        still under way (ADR 0075). Nobody reads it here, so it answers no one person."""
        page = await self._page(approval_id, None)
        return None if page is None else page.card

    async def _ended(self, state: SetUpState) -> str | None:
        """Why nobody may decide a request whose deploy ended without going live: one nobody
        decided before the end, or one that ended with it. A late yes is refused with this, also
        before the worker has ended the request."""
        request = state.request
        undecided = request.ended is None and not state.decisions
        if not undecided and request.ended is not Ended.DEPLOY_ENDED:
            return None
        deploy = None if self._deploys is None else await self._deploys.of_approval(request.id)
        if deploy is None or deploy.state not in ENDED_WITH_ITS_WORDS:
            return None
        if deploy.words is None or self._was_live(deploy):
            return ended_words(deploy.words)
        return ended_words(never_live(deploy.words))

    async def settle(self) -> None:
        """Waits for every draft and every ask about a sandbox copy this process started, as a
        test or a shutdown does. Each can start the other, as a refusal sends a draft back. It
        waits only for those still going: an ended one leaves the set in a callback that needs a
        turn of the loop, and gather() on ended ones gives it none."""
        while going := [task for task in self._running if not task.done()] + self._copies.going():
            await asyncio.gather(*going, return_exceptions=True)
        await self._simulations.settle()

    def next_progress(self, drafted_id: str, number: int) -> asyncio.Event:
        """Subscribe before reading. Only the current readers hold this notification alive.
        It carries no draft data and a reader on another worker can still poll the database."""
        key = (drafted_id, number)
        event = self._progress_signals.get(key)
        if event is None:
            event = self._progress_signals[key] = asyncio.Event()
        return event

    def _wake_readers(self, drafted_id: str, number: int) -> None:
        if event := self._progress_signals.pop((drafted_id, number), None):
            event.set()

    async def progress(self, drafted_id: str, number: int) -> DraftProgress | NotFound | None:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT r.revision, r.state, r.stage, r.stage_sequence, r.started_at,"
                    " d.discarded_at FROM builder.drafted_revisions r"
                    " JOIN builder.drafted_workflows d USING (drafted_id)"
                    " WHERE r.drafted_id = %s ORDER BY r.revision DESC LIMIT 1",
                    (drafted_id,),
                )
            ).fetchone()
        if row is None:
            return NotFound()
        if (
            row["revision"] != number
            or row["state"] != "drafting"
            or row["discarded_at"] is not None
            or row["stage"] is None
            or self._db.clock() - row["started_at"] >= DRAFTING_LIMIT
        ):
            return None
        return DraftProgress(revision=number, sequence=row["stage_sequence"], stage=row["stage"])

    async def _record_stage(self, drafted_id: str, number: int, stage: DraftStep) -> None:
        try:
            async with asyncio.timeout(1), self._db.transaction("builder") as uow:
                changed = await uow.conn.execute(
                    "UPDATE builder.drafted_revisions r SET stage = %s,"
                    " stage_sequence = stage_sequence + 1"
                    " WHERE r.drafted_id = %s AND r.revision = %s AND r.state = 'drafting'"
                    " AND stage IS DISTINCT FROM %s AND started_at > %s"
                    " AND NOT EXISTS (SELECT 1 FROM builder.drafted_revisions newer"
                    " WHERE newer.drafted_id = r.drafted_id AND newer.revision > r.revision)"
                    " AND EXISTS (SELECT 1 FROM builder.drafted_workflows d"
                    " WHERE d.drafted_id = r.drafted_id AND d.discarded_at IS NULL)",
                    (stage, drafted_id, number, stage, uow.now - DRAFTING_LIMIT),
                )
            if changed.rowcount == 1:
                self._wake_readers(drafted_id, number)
        except Exception as error:
            log.warning("could not record draft progress: %s", type(error).__name__)

    async def draft(self, drafted_id: str, number: int) -> None:
        """Drafts one revision: the drafter plans, and code lays it out and checks it."""
        async with self._db.connection("builder") as conn:
            kept = await _kept(conn, drafted_id)
            effects = await DiscoveryStore.effects(conn, drafted_id) if number == 1 else None
        if kept is None:
            return
        revision = next(r for r in kept.revisions if r.number == number)
        if revision.state != "drafting":
            return

        async def report(stage: DraftStep) -> None:
            await self._record_stage(drafted_id, number, stage)

        if self._n8n is not None and await self._n8n.n8n_version() is None:
            ready = await self._n8n.error_workflow_id() is not None
            await self._not_made(drafted_id, number, PAUSED if ready else N8N_NOT_READY)
            return
        current = kept.current_plan(number)
        result = await self._drafting.draft(
            revision.words, await self._facts_for(), current, report=report
        )
        match result:
            case WorkflowDrafted(plan=plan, catalogue=catalogue):
                await report("validating")
                if effects and (problem := effects.mismatch(plan, self._zone)):
                    await self._not_made(
                        drafted_id,
                        number,
                        f"{problem} Nothing ran. Review your request and try again.",
                    )
                    return
                await self._lay_out(kept, number, plan, catalogue)
            case WorkflowNotDrafted(why="too_long") | ModelProblem(reason="too_slow"):
                await self._not_made(drafted_id, number, DRAFT_TIMEOUT)
            case WorkflowNotDrafted(
                why="needs_input", missing="booking_system", message=message
            ) if number == 1 and not kept.left_out:
                await _finish(self._db, drafted_id, number, said=message, missing="booking_system")
            case WorkflowNotDrafted(message=message, instead=instead):
                await self._not_made(drafted_id, number, message, instead)
            case KeyPasted(message=message):
                await self._not_made(drafted_id, number, message)
            case NoModel():
                await self._not_made(drafted_id, number, NO_MODEL)
            case RuntimeDown(detail=detail):
                log.warning("the drafter did not answer for %s: %s", drafted_id, detail)
                await self._not_made(drafted_id, number, DRAFT_UNAVAILABLE)
            case ModelProblem(reason=reason):
                log.warning("the drafter's model failed for %s: %s", drafted_id, reason)
                said = MODEL_REFUSED_DRAFT if reason in REFUSED_REASONS else COULDNT_DRAFT
                await self._not_made(drafted_id, number, said)

    async def _not_made(
        self, drafted_id: str, number: int, said: str, instead: str | None = None
    ) -> None:
        """Ends a drafting revision the drafter couldn't make. A change asked of a draft that was
        made keeps that draft: the revision becomes the one before it, as it was, with why the
        change wasn't made. So a change that fails never takes away a draft that worked, or its
        place on Workflows. A first draft that fails ends as not drafted, with `instead`."""
        async with self._db.transaction("builder") as uow:
            kept = await _kept(uow.conn, drafted_id)
            before = None if kept is None else _drafted_before(kept, number)
            if before is None or before.plan is None or before.document is None:
                kept_it, claimed = False, None
            else:
                kept_it = await _as_it_was(
                    uow.conn,
                    drafted_id,
                    number,
                    before.number,
                    not_changed_words(said),
                    self._copies.building,
                    uow.now,
                )
                claimed = (
                    await self._simulations.claim(uow.conn, before.document, uow.now)
                    if kept_it and needs_nothing(before.plan, before.sources, before.document)
                    else None
                )
        if kept_it:
            await self._started(drafted_id, NewRevision(number, claimed))
        elif before is None:
            await _finish(self._db, drafted_id, number, said=said, instead=instead)

    async def _past_its_time(self, kept: Kept) -> Kept:
        """A change still drafting past the drafter's limit, as after a restart, ends now as not
        made, so the draft it was asked of is back on its card and on Workflows at once."""
        newest = kept.newest
        if (
            newest.state != "drafting"
            or self._drafting_now(newest)
            or _drafted_before(kept, newest.number) is None
        ):
            return kept
        await self._not_made(kept.drafted_id, newest.number, DRAFT_TIMEOUT)
        async with self._db.connection("builder") as conn:
            return await _kept(conn, kept.drafted_id) or kept

    def _draft_in_the_background(self, drafted_id: str, number: int) -> None:
        task = asyncio.create_task(self._draft_safely(drafted_id, number), context=apart())
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def _draft_safely(self, drafted_id: str, number: int) -> None:
        try:
            await self.draft(drafted_id, number)
        except Exception as error:
            # Only the error's type: the words could be in its message.
            log.error("drafting %s failed: %s", drafted_id, type(error).__name__)
            try:
                await self._not_made(drafted_id, number, COULDNT_DRAFT)
            except Exception as again:
                log.error("could not record that %s failed: %s", drafted_id, type(again).__name__)
        finally:
            self._wake_readers(drafted_id, number)

    async def _lay_out(self, kept: Kept, number: int, plan: WorkflowPlan, catalogue: str) -> None:
        if self._n8n is None or (error_workflow := await self._n8n.error_workflow_id()) is None:
            await self._not_made(kept.drafted_id, number, N8N_NOT_READY)
            return
        if not drafts_for(catalogue, await self._n8n.n8n_version()):
            await self._not_made(kept.drafted_id, number, PAUSED)
            return
        async with self._db.connection("builder") as conn:
            taken = await names_in_use(conn, kept.use_case_id)
        plan = never_guessed(plan).model_copy(update={"name": free_name(plan.name, taken)})
        before = _drafted_before(kept, number)
        earlier: Sources = {} if before is None else before.sources
        defaulted: dict[str, Source] = {}
        usual: int | None = None
        if self._defaults is not None:
            # Copied now, as guesses: nothing reads a team default once the draft is made (DG14).
            defaults = await self._defaults.values()
            plan, defaulted = copied_into(plan, earlier, defaults, await self._options())
            usual = await self._defaults.usual_number()
        revision = kept.revision(number)
        sources = carried(earlier, plan, defaulted, revision.asked_by)
        plan, sources = numbers_at_the_start(
            plan,
            sources,
            # Laid out first, since a value in another block can decide whether a count is sure.
            steps_of(
                await self._check(
                    kept.use_case_id, plan, error_workflow, sources, kept.made, self._zone
                )
            ),
            None if before is None else before.plan,
            revision.words,
            usual,
            revision.asked_by,
        )
        sources = tells_in_words(plan, sources, revision.words, revision.asked_by)
        laid = await self._laid(kept.use_case_id, plan, error_workflow, sources, kept.made)
        claimed = await _finish(
            self._db,
            kept.drafted_id,
            number,
            plan=plan,
            catalogue=catalogue,
            document=laid.document,
            grade=laid.grade,
            findings=laid.findings,
            sources=sources,
            simulations=self._simulations if needs_nothing(plan, sources, laid.document) else None,
            sandbox=self._copies.building,
        )
        await self._started(kept.drafted_id, NewRevision(number, claimed))

    async def simulate_again(
        self, drafted_id: str, person: Principal, revision: int
    ) -> DraftedWorkflowView | Refused | NotFound:
        """Tries the newest revision on practice systems, once it was never tried, its last try
        wasn't run or it didn't finish, and a draft's once its try finished too (I6)."""
        async with self._db.connection("builder") as conn:
            kept = await _kept(conn, drafted_id)
        if kept is None:
            return NotFound()
        self._ensure_copy(kept)
        newest = kept.newest
        if revision != newest.number:
            return Refused(NEWER_BELOW, newest=newest.number)
        if not self._simulations.available:
            return Refused(NO_SIMULATION)
        shown = await self._view(kept, person, ASK_NOW)
        simulation = shown.simulation
        draft = _to_try_again(kept, shown.state)
        if simulation is None or not simulation.can_try_again:
            return Refused(await self._simulations.not_again(simulation, draft))
        assert newest.document is not None and newest.digest is not None
        if not await self._simulations.again(newest.digest, newest.document, draft):
            return Refused(SIMULATING)
        return await self._viewed(drafted_id, person)

    async def _laid(
        self,
        use_case_id: str,
        plan: WorkflowPlan,
        error_workflow: str,
        sources: Sources,
        made: Maker,
    ) -> Laid:
        document = await self._check(use_case_id, plan, error_workflow, sources, made, self._zone)
        graded = grade(document, error_workflow, self._zone, await self._facts.known())
        findings = [{"rule": f.rule, "block": f.block, "text": f.text} for f in graded.findings]
        return Laid(document, graded.grade, findings)

    async def _check(
        self,
        use_case_id: str,
        plan: WorkflowPlan,
        error_workflow: str,
        sources: Sources,
        made: Maker,
        time_zone: str,
    ) -> dict[str, Any]:
        """Laid out on `time_zone` with what every layout adds and the Ask an Approver steps the
        plan has, each asking as many Approvers as who approves says, then the platform's keys,
        as Made in n8n's set-up does."""
        laid = lay_out_drafted(
            DraftedLayout(
                use_case_id,
                f"{self._public_base_url}/workflows/{use_case_id}",
                counted(plan, sources),
                error_workflow,
                time_zone,
                made,
            ),
            {s.id: s.value for s in plan.settings if s.value is not None},
        )
        known = await self._facts.known()
        return attach_keys(laid, known.keys)

    async def _checked(
        self,
        kept: Kept,
        revision: Revision,
        viewer: UserId | None = None,
    ) -> Checked:
        """Graded under today's rules, as Explain grades every version, with each setting as
        the builder sees it and where each value came from, in words for this viewer."""
        plan, document = revision.plan, revision.document
        assert plan is not None and document is not None
        report, settings, names = await self._report(document, plan, revision.sources, viewer)
        return Checked(dict(document), report, settings, names)

    async def _report(
        self,
        document: Mapping[str, Any],
        plan: WorkflowPlan,
        sources: Sources,
        viewer: UserId | None,
        kept_zone: str | None = None,
    ) -> tuple[WorkflowReport, tuple[SettingNow, ...], Mapping[UserId, str]]:
        """Code's report of a laid-out plan under today's rules. A fix keeps `kept_zone`."""
        error_workflow = None if self._n8n is None else await self._n8n.error_workflow_id()
        known = await self._facts.known()
        cards = {c.card_id: c for c in await self._cards.list()}
        tell = await self._tell.now()
        settings = (
            *settings_of(plan, sources),
            *number_settings(document, sources),
            *tell_settings(plan, sources, tell),
        )
        givers = [s.source.by for s in settings if s.source and s.source.by]
        names = await self._approvals.names(givers) if givers else {}
        report = workflow_report(
            Drafted(
                dict(document),
                cards,
                report_settings(settings, viewer, names),
            ),
            Team(
                error_workflow,
                self._zone,
                known,
                tell_flow=tell.flow,
                tell_in_practice=tell.in_practice,
                kept_zone=kept_zone,
            ),
        )
        return report, held_where_it_cant_run(settings, report.cant_run), names

    async def _facts_for(self) -> DrafterFacts:
        options = await self._options()
        cards = await self._cards.list()
        return options.model_copy(
            update={"agent_cards": [library_card(card) for card in cards[:50]]}
        )

    async def _connected_it(self, approval_id: ApprovalId, viewer: Principal) -> bool:
        """The viewer connected the Tell flow a deploy whose record named none goes by, after the
        press, so is a party to it (Fable m2)."""
        deploys = self._deploys
        deploy = None if deploys is None else await deploys.of_approval(approval_id)
        return (
            deploys is not None
            and deploy is not None
            and viewer.user_id in await deploys.tell_connectors(deploy)
        )

    async def _writes_unfit(self, approval_id: ApprovalId) -> str | None:
        """Why a yes would put live a version whose first run the live check would stop (ADR
        0067, section 7): each write line of the press that doesn't pass, in the words its line
        has beside Deploy to live, then that nothing was approved. Asked before the gate's lock,
        with no connection held (#495), so a yes that comes as the systems answer is the gate's to
        take or refuse."""
        deploys = self._deploys
        if deploys is None or self._places is None:
            return None
        deploy = await deploys.of_approval(approval_id)
        if deploy is None:
            return None
        lines = await deploys.live_lines(deploy)
        # Fresh: a yes is a decision, so a Fits read before the press doesn't answer for it.
        unfit = refusal(await lines_checked(self._places, lines, fresh=True))
        return None if unfit is None else f"{unfit} {NOTHING_APPROVED}"

    async def _held_now(self, approval_id: str) -> str | None | NotFound:
        """Why a yes would be taken on a revision today's rules wouldn't deploy."""
        state = await self._approvals.get(ApprovalId(approval_id))
        if state is None:
            return NotFound()
        if (side := self._side(state.request.drafted_id)) is not None:
            return await side.held_now(state)
        async with self._db.connection("builder") as conn:
            kept = await _kept(conn, state.request.drafted_id)
        assert kept is not None
        return _held_by_today(await self._checked(kept, kept.revision(state.request.revision)))

    def _drafting_now(self, revision: Revision) -> bool:
        return revision.state == "drafting" and self._db.clock() - revision.started_at < (
            DRAFTING_LIMIT
        )

    async def _latest(self, kept: Kept) -> Deploy | None:
        return None if self._deploys is None else await self._deploys.latest(kept.use_case_id)

    async def _going(self, kept: Kept) -> Deploy | None:
        return None if self._deploys is None else await self._deploys.going(kept.use_case_id)

    async def _mine(self, kept: Kept) -> Deploy | None:
        return _of_newest(kept, await self._latest(kept))

    async def _moved(self, kept: Kept) -> int | None:
        if kept.set_up_at is None:
            return None
        async with self._db.connection("builder") as conn:
            return await _held_revision(conn, kept)

    async def _deploy_view(self, deploy: Deploy) -> DeployView:
        view = await deploy_view(self._approvals, deploy)
        if view.words is None or self._was_live(deploy):
            return view
        return view.model_copy(update={"words": never_live(view.words)})

    def _was_live(self, deploy: Deploy) -> bool:
        """A fix's or a change's deploy is of a workflow that was live, which stays as it was."""
        return deploy.subject_id is not None and self._side(deploy.subject_id) is not None

    async def _viewed(
        self, drafted_id: str, viewer: Principal | None = None
    ) -> DraftedWorkflowView:
        view = await self.view(drafted_id, viewer)
        assert view is not None
        return view

    async def _waiting(
        self,
        request: SetUpState | None,
        kept: Kept,
        deploy: Deploy | None,
        viewer: Principal | None,
    ) -> str | None:
        """The waiting line for this person, from the gate's own answer to whether they may
        decide the request, as a Planner layout's says it."""
        if request is None or deploy is None or viewer is None:
            return _not_now("waiting")
        return waiting_words(
            await self._approvals.why_not(request, viewer),
            made=viewer.user_id == kept.owner,
            sent=viewer.user_id == deploy.pressed_by,
            first=approved_first(request),
        )

    async def _view(
        self, kept: Kept, viewer: Principal | None, writes: Writes
    ) -> DraftedWorkflowView:
        """`writes` is what a read before the caller's lock found of its writes, or ASK_NOW for
        a caller that holds no connection."""
        newest = kept.newest
        latest = await self._latest(kept)
        mine = _of_newest(kept, latest)
        replaced = (
            latest is not None
            and latest.revision is not None
            and latest.revision < newest.number
            and latest.state == "withdrawn"
        )
        request = (
            None
            if mine is None or mine.approval_id is None
            else await self._approvals.get(mine.approval_id)
        )
        off = self._deploys is not None and await self._deploys.approval_off()
        name = next((r.plan.name for r in reversed(kept.revisions) if r.plan), None)
        base = DraftedWorkflowView(
            drafted_id=kept.drafted_id,
            revision=newest.number,
            card_revision=kept.card_revision,
            made_by=newest.made_by,
            name=name,
            state="drafting",
            words=newest.words,
            said=None,
            instead=None,
            started_at=newest.started_at,
            blocks=[],
            report=None,
            needed=0,
            risky=0,
            approval_steps=[],
            settings=[],
            question=None,
            notes=[],
            in_n8n=await self._in_n8n_view(kept, viewer),
            can_edit_in_n8n=False,
            can_deploy=False,
            can_discard=False,
            why_not_deploy=STILL_DRAFTING,
            replaced_waiting=replaced,
            approval=None if request is None else _approval_view(request),
            deploy=None if mine is None else await self._deploy_view(mine),
            approval_off=off,
            simulation=None,
            left_out=list(kept.left_out),
        )
        if kept.discarded_at is not None:
            return base.model_copy(update={"state": "discarded", "why_not_deploy": DISCARDED})
        if newest.state == "drafting":
            if self._drafting_now(newest):
                return base.model_copy(update={"progress": newest.progress})
            return base.model_copy(
                update={"state": "not_drafted", "said": DRAFT_TIMEOUT, "why_not_deploy": None}
            )
        if newest.state == "not_drafted" or newest.plan is None or newest.document is None:
            return base.model_copy(
                update={
                    "state": "not_drafted",
                    "said": newest.said,
                    "missing": newest.missing if self._task_states is not None else None,
                    "instead": newest.instead,
                    "why_not_deploy": None,
                }
            )
        checked = await self._checked(kept, newest, None if viewer is None else viewer.user_id)
        report = checked.report
        options, listed_at = await self._options_listed()
        asked = [(s, asking(s, options)) for s in checked.settings]
        loose = strays(newest.plan)
        needed = sum(s.mark == "needed" for s, _ in asked) + len(loose)
        answerable = sum(s.mark == "needed" and q.waits is None for s, q in asked)
        waiting = [(s, q) for s, q in asked if s.mark == "needed" and q.waits is not None]
        stops = report.stops
        lived = _lived(mine)
        if lived == "declined":
            # W16h A2: a declined draft stays a draft. Its deploy and approval say who declined
            # it and why, and every way forward stays: change it, deploy it again, discard it.
            # Deploy to live again asks an Approver again, under the same rules.
            lived = "draft"
        editing = lived == "draft" and kept.in_n8n is None
        # A press goes live from two more states: one waiting for an Approver it no longer needs,
        # which withdraws the request (`ends_at_a_press`), and one whose step gave up. Each runs
        # the checks a draft's press runs, so no press puts a version live unchecked.
        parties = kept.parties | as_presser(viewer)
        needs = (
            None if self._deploys is None else await self._deploys.needs(newest.document, parties)
        )
        needs_nobody = needs is not None and needs.approvers == 0
        goes_at_once = lived == "waiting" and needs_nobody and kept.in_n8n is None
        stuck = mine is not None and mine.gave_up and kept.in_n8n is None
        checks = (
            await version_checks(
                self._places, newest.document, report, checked.settings, writes=writes
            )
            if editing or goes_at_once or stuck
            else ()
        )
        wanted = any(asks_for_approval(r.words) for r in kept.revisions if r.made_by != "answer")
        failing = sum(not c.passed for c in checks)
        # A step that waits for a write key, which nobody can give yet, isn't sent to Settings.
        later = {setting.block for setting, _ in waiting if setting.kind == "key"}
        stopped = stop_words(
            [
                s
                for s in stops
                if s.rule != "no_platform_key" or not s.block or s.block.text not in later
            ],
            failing,
        )
        why = (
            answer_first(answerable)
            if answerable
            else stray_words(loose[0][0])
            if loose
            else stopped
            if stopped
            else (KEYS_WAIT if waiting[0][0].kind == "key" else waiting[0][1].waits)
            if waiting
            else checks_wait(checks)
        )
        sandbox = self._copies.view(newest.sandbox, kept.set_up_at is not None)
        moved = await self._moved(kept)
        # W16h A1: a draft its deploy moved into the platform's n8n, which never went live, gets
        # its copy again at Edit in the sandbox, as a live workflow's sandbox copy is made.
        built = (sandbox is not None and sandbox.state == "built") or (
            moved is not None
            and self._copies.available
            and (sandbox is None or sandbox.state == "removed")
        )
        question = next_question(checked.settings, options) if editing else None
        when = version_asks_when(newest.document)
        usual = USUAL_AT_FIRST if self._defaults is None else await self._defaults.usual_number()
        if why is None and sandbox is not None:
            why = SANDBOX_HOLDS.get(sandbox.state)
        if editing and kept.set_up_at is not None and moved is None:
            why = CHANGED_SINCE_SET_UP
        if kept.in_n8n is not None:
            why = IN_N8N_NOW
        # A blank would fail every case, so a revision that still needs a setting waits, and the
        # one that fills it is tried (ADR 0054, "What every version chose"). One an older grade
        # graded is tried again as it is read, and so is one stored with a key's old name, whose
        # result was kept for the old document.
        to_try_again = _to_try_again(kept, lived)
        if newest.digest is not None and not needed and to_try_again is not None:
            await self._simulations.catch_up(
                newest.digest,
                to_try_again.document,
                untried=newest.stored_digest is not None,
                draft=to_try_again,
            )
        simulation = (
            None
            if newest.digest is None
            else self._simulations.waiting()
            if needed
            else await self._simulations.view(
                newest.digest,
                viewer is not None and Role.OPERATOR in viewer.roles,
                to_try_again,
            )
        )
        stuck_waits = checks_wait(checks) if stuck else None
        deployable = (stuck and stuck_waits is None) or ((editing or goes_at_once) and why is None)
        if self._deploys is not None and needs is not None and deployable:
            needs = await self._deploys.enough(needs, parties)
            if needs.too_few is not None:
                deployable, why, stuck_waits = False, needs.too_few, needs.too_few
        return base.model_copy(
            update={
                "state": lived,
                "blocks": blocks_of(newest.document),
                "report": view_of(report, kept.use_case_id, newest.plan.name),
                "needed": needed,
                "risky": report.risky,
                "approval_steps": [
                    ApprovalStepView(
                        write=s.write, kept=s.kept, words=s.words, from_words=s.kept and wanted
                    )
                    for s in approval_steps(newest.document)
                ],
                "checks": check_views(checks),
                "settings": setting_views(
                    checked.settings,
                    options,
                    viewer and viewer.user_id,
                    checked.names,
                    listed_at,
                    usual,
                ),
                "asks_above": when.above,
                "asks_note": when.note,
                "question": None if question is None else question.id,
                "notes": list(newest.notes),
                "not_changed": newest.not_changed,
                "can_edit_in_n8n": editing and built and await self._may_edit_in_n8n(viewer),
                "can_deploy": deployable,
                "needs": None if needs is None else needs_view(needs),
                "can_discard": lived in DISCARDABLE
                and kept.set_up_at is None
                and kept.in_n8n is None
                and viewer is not None
                and viewer.user_id == kept.owner
                and Role.OPERATOR in viewer.roles,
                "why_not_deploy": None
                if deployable
                else stuck_waits
                if stuck
                else why
                if lived == "draft" or goes_at_once
                else await self._waiting(request, kept, mine, viewer)
                if lived == "waiting"
                else _not_now(lived),
                "simulation": simulation,
                "sandbox": sandbox,
                "moved_revision": moved,
                "refinement": None
                if self._refinements is None
                else await self._refinements.view(
                    kept.drafted_id,
                    newest.number,
                    newest.digest,
                    editing,
                    simulation,
                    viewer,
                ),
            }
        )

    async def checks_of(
        self, document: Mapping[str, Any], plan: WorkflowPlan, sources: Sources, writes: Writes
    ) -> tuple[Check, ...]:
        """Checks before deploy of a version laid out from a drafted plan, as a fix's (DG15):
        each place its settings name, each system n8n's own blocks call, and each write."""
        report, settings, _ = await self._report(document, plan, sources, None)
        return await version_checks(self._places, document, report, settings, writes=writes)

    async def _in_n8n_view(self, kept: Kept, viewer: Principal | None) -> DraftedInN8nView | None:
        held = kept.in_n8n
        if held is None:
            return None
        names = await self._approvals.names([held.by])
        yours = viewer is not None and viewer.user_id == held.by
        editor = None if self._editors is None else self._editors.editor_url
        url = None if editor is None or not yours else f"{editor}/workflow/{held.workflow_id}"
        return DraftedInN8nView(
            by=held.by,
            by_name=names[held.by],
            since=held.since,
            revision=held.revision,
            editor_url=url,
        )

    async def _may_edit_in_n8n(self, viewer: Principal | None) -> bool:
        """An Operator with n8n access, where a sandbox n8n with its editor is linked. An
        Approver never holds an account there, so never edits a draft they could approve."""
        if viewer is None or self._editors is None or not self._copies.available:
            return False
        if Role.OPERATOR not in viewer.roles:
            return False
        return await self._editors.may_edit(viewer.user_id)

    async def _options(self) -> DrafterFacts:
        """The team's own data the questions offer, and the drafter may use, without the cards."""
        options, _ = await self._options_listed()
        return options

    async def choices(
        self, kind: Literal["repository", "confluence_page"]
    ) -> tuple[tuple[Named, ...], str | None]:
        """A pick list for a place (DG15): the team's own repositories or pages first, then each
        other one the system's key can see, and why some may be missing."""
        source = GITHUB_RELEASES if kind == "repository" else CONFLUENCE_PAGE
        own = sorted(await self._facts.sources.places(source), key=lambda place: place.id)
        listed = NotAdded() if self._places is None else await self._places.listed(kind)
        return ours_first((Named(place.id, place.name) for place in own), listed)

    async def _options_listed(self) -> tuple[DrafterFacts, str | None]:
        """The team's own data, and when Slack last listed its channels once it stopped
        answering, in the team's time, as 10:05."""
        listed = (
            ChannelList([], None, False)
            if self._channels is None
            else (await self._channels.listed())
        )
        known = await self._facts.known()
        pages = await self._facts.sources.places(CONFLUENCE_PAGE)
        repositories, _ = await self.choices("repository")
        when = (
            f"{listed.as_of.astimezone(ZoneInfo(self._zone)):%H:%M}"
            if listed.stale and listed.as_of is not None
            else None
        )
        # A Read's and n8n's Jira block's project is any Jira's key can see. One a change lands
        # in is one of the team's own, which its question offers alone (DG14).
        ours = sorted({project for places in known.writes.values() for project in places})
        reached = () if self._places is None else await self._places.listed("jira_project")
        seen = [] if isinstance(reached, Unreached | NotAdded) else list(reached)
        projects = [*ours, *sorted(n.value for n in seen if n.value not in ours)]
        return DrafterFacts(
            jira_projects=projects[:JIRA_LISTED],
            confluence_pages=sorted(page.id for page in pages),
            repositories=[repo.value for repo in repositories],
            channels=listed.channels,
            jira_writes=ours,
            names={n.value: n.name for n in seen} | {page.id: page.name for page in pages},
        ), when


ENDED_WITH_ITS_WORDS: Final[frozenset[DeployState]] = frozenset({"test_failed", "failed"})
"""The ends whose own words say why, which a decision on the request is refused with. A withdrawn
deploy keeps none, so whatever withdrew it says why, as a dropped fix does."""

CONNECTED_IT: Final = "You can’t decide it. You connected its Teams flow after it was asked."
"""Whoever connected the Tell flow a deploy whose Tell named no flow goes by is a party to it
(Fable m2): only they saw the flow come in."""

WHY_NOT: Final[Mapping[Refusal, str]] = {
    Refusal.OWN_WORK: (
        "You can’t approve it. You asked for it, changed it, answered its questions or sent it."
    ),
    Refusal.NOT_AN_APPROVER: "Only an Approver can decide a deploy.",
    Refusal.NOT_OPEN: "It’s not waiting for approval any more.",
    Refusal.STALE_DIGEST: "It changed since you opened it. Open it again.",
    Refusal.INVALID_DECISIONS: "Its decisions don’t add up, so nobody can decide it.",
    Refusal.WRONG_STEP: "It’s not waiting for this step.",
    Refusal.DECIDED_EARLIER_STEP: "You approved it. It waits for a second Approver.",
    Refusal.NOT_ELIGIBLE: "You’re not one of the Approvers who can decide it.",
}


def _page_why_not(
    refusal: Refusal,
    viewer: Principal,
    owner: str | None,
    deploy: Deploy | None,
    first: str | None,
) -> str:
    """Why this person can't decide a draft's deploy, as the draft's card says it to them, so
    one fact reads one way (walk, 12 Dec 2026). The gate's own words for anything else, and for
    a side that isn't a draft."""
    if owner is None or refusal not in (Refusal.NOT_AN_APPROVER, Refusal.OWN_WORK):
        return WHY_NOT[refusal]
    sent = deploy is not None and deploy.pressed_by == viewer.user_id
    return waiting_words(refusal, made=viewer.user_id == owner, sent=sent, first=first)


def drafts_for(catalogue: str, n8n_version: str | None) -> bool:
    """Whether the drafter's catalogue, named by the n8n image it was made from, describes the
    n8n the platform runs. During an update the two can differ, and a draft could then name a
    block or a parameter the running n8n doesn't have (ADR 0051, section 8)."""
    repository, _, tag = catalogue.partition("@")[0].rpartition(":")
    return n8n_version is not None and repository == N8N_IMAGE and tag == n8n_version


def _answered_words(setting: SettingNow, read: Answered) -> str:
    """The answer, as the revision's words: code's label and the value, never a key's."""
    label = setting.label if setting.block is None else f"{setting.label} {setting.block}"
    value = ask_above_words(read.value) if setting.kind == "ask_above" else read.value
    if setting.kind == "tell":
        value = shown(replace(setting, value=read.value)) or read.value
    return f"{label}: {value}"


def cant_edit(
    editing: NoN8nAccess | StaffClosed | NotYet | SandboxDown, person: Principal
) -> Refused | Forbidden | Unavailable:
    """Why the person can't edit in the sandbox n8n now, in the words Settings shows."""
    match editing:
        case NoN8nAccess(words=words):
            return Forbidden(words)
        case SandboxDown(words=words):
            return Unavailable(words)
        case NotYet(words=words) if words == SET_PASSWORD and person.real is not None:
            return Refused(set_password_of(person.display))
        case StaffClosed(words=words) | NotYet(words=words):
            return Refused(words)


async def _out_of_n8n(conn: Connection, drafted_id: str) -> None:
    await conn.execute(
        "UPDATE builder.drafted_workflows SET in_n8n_id = NULL, in_n8n_by = NULL,"
        " in_n8n_since = NULL, in_n8n_revision = NULL WHERE drafted_id = %s",
        (drafted_id,),
    )


def stray_words(block: str) -> str:
    return (
        f"“{block}” holds a placeholder no setting fills, so it can’t be sent. Ask for a change "
        "to draft it again."
    )


def _drafted_before(kept: Kept, number: int) -> Revision | None:
    """The newest revision drafted before this one, whose sources a new revision carries."""
    drafted = [r for r in kept.revisions if r.number < number and r.plan is not None]
    return drafted[-1] if drafted else None


AN_APPROVER: Final = "Waiting for an Approver."
WAITING: Final = f"{AN_APPROVER} You can’t approve your own draft."
YOURS_TO_DECIDE: Final = "It waits for your approval."


def approved_first(state: SetUpState) -> str | None:
    """The first Approver's name, while the request waits for the second."""
    return state.names.get(state.decisions[-1].by, "Someone") if state.decisions else None


def waiting_words(
    refusal: Refusal | None, *, made: bool, sent: bool, first: str | None = None
) -> str:
    """Why this person can't decide a deploy that waits, in the gate's own order: only an
    Approver decides, then nobody approves their own work, which names what they did. The draft
    is theirs, or they sent it. Anyone else on it changed it, saved its time, answered its
    questions or asked for a fix, so one line holds for all of them (walk and review, 12 Dec
    2026). With two Approvers, whoever approved it first is named."""
    match refusal:
        case None:
            return YOURS_TO_DECIDE
        case Refusal.DECIDED_EARLIER_STEP:
            return WHY_NOT[refusal]
        case _ if first is not None:
            return f"{first} approved it. Waiting for a second Approver."
        case Refusal.NOT_AN_APPROVER if sent:
            return f"{AN_APPROVER} You sent it, and only an Approver can decide it."
        case Refusal.NOT_AN_APPROVER:
            return f"{AN_APPROVER} Only an Approver can decide it."
        case Refusal.OWN_WORK if made:
            return WAITING
        case Refusal.OWN_WORK if sent:
            return f"{AN_APPROVER} You sent it, so you can’t approve it."
        case Refusal.OWN_WORK:
            return f"{AN_APPROVER} You helped shape it, so you can’t approve it."
        case _:
            return AN_APPROVER


def _not_now(state: DraftedState) -> str | None:
    match state:
        case "waiting":
            return WAITING
        case "deploying":
            return SETTING_UP
        case "deployed":
            return SET_UP_ALREADY
        case "drafting":
            return STILL_DRAFTING
        case "discarded":
            return DISCARDED
        case _:
            return None


def _of_newest(kept: Kept, deploy: Deploy | None) -> Deploy | None:
    """The deploy of the newest revision, or a record of the workflow it became from before
    Deploy to live, which names no revision."""
    if deploy is None or deploy.subject_id is None:
        return deploy
    return deploy if deploy.revision == kept.newest.number else None


def _lived(
    deploy: Deploy | None,
) -> Literal["draft", "waiting", "deploying", "deployed", "declined"]:
    """Where a drafted revision stands once drafted, from its own deploy, if any. A deploy that
    expired, was withdrawn, or whose test or move didn't pass leaves it a draft."""
    if deploy is None:
        return "draft"
    match deploy.state:
        case "pressed" | "waiting":
            return "waiting"
        case "approved" | "approval_off" | "approval_not_needed" | "moved" | "tested":
            return "deploying"
        case "on":
            return "deployed"
        case "declined":
            return "declined"
        case _:
            return "draft"


def _to_try_again(kept: Kept, state: str) -> DraftVersion | None:
    """The newest revision, when Test run may try it on practice systems again once its try
    finished (I6): one not live, and not open in the sandbox n8n, where it is being changed."""
    document = kept.newest.document
    if document is None or state == "deployed" or kept.in_n8n is not None:
        return None
    return DraftVersion(kept.use_case_id, document)


async def deploy_view(approvals: DeployApprovals, deploy: Deploy) -> DeployView:
    """One deploy as a card or a page shows it, with each person by name."""
    people = [deploy.pressed_by, *deploy.approvers, deploy.approval_off_by]
    names = await approvals.names(p for p in people if p is not None)
    state = deploy.state
    assert state != "carried", "a carried record is no press of Deploy to live"
    return DeployView(
        deploy_id=deploy.deploy_id,
        state=state,
        approval=deploy.approval,
        pressed_by=names[deploy.pressed_by],
        approved_by=listed(tuple(names[a] for a in deploy.approvers)) or None,
        approval_off_by=None if deploy.approval_off_by is None else names[deploy.approval_off_by],
        use_case_id=None if deploy.version is None else deploy.use_case_id,
        words=deploy.words or (STUCK if deploy.gave_up else None),
        stuck=deploy.gave_up,
    )


def _systems_view(
    described: Described | None,
    renewals: Mapping[str, Renewal],
    practice_address: str | None = None,
    zone: ZoneInfo | None = None,
) -> list[DeploySystemView]:
    zone = zone or ZoneInfo("UTC")
    if described is None:
        return []
    return [
        DeploySystemView(
            system=p.system,
            # A Tell's place is a flow's one-way mark, never shown: its words say it.
            address=None if (said := tell_said(p, zone)) is not None else p.address,
            account=None if said is not None else p.account_said,
            renewed_by=None if (r := renewals.get(p.system)) is None else r.by,
            renewed_at=None if r is None else r.at,
            practice=practice_address is not None and p.address == practice_address,
            said=said,
        )
        for p in described.systems
    ]


def _writes_view(described: Described | None) -> list[DeployWriteView]:
    if described is None:
        return []
    return [
        DeployWriteView(block=w.block, asked=w.asked, words=write_words(w, described.asks))
        for w in described.writes
    ]


def _ask(kept: Kept, name: str, report: WorkflowExplained, by: UserId) -> DeployAsk:
    return DeployAsk(
        drafted_id=kept.drafted_id,
        revision=kept.newest.number,
        digest=Digest(kept.newest.digest or ""),
        name=name,
        in_short="".join(s.text for s in report.summary),
        parties=kept.parties | {by},
        sent_by=by,
    )


def as_presser(viewer: Principal | None) -> frozenset[UserId]:
    """This person, when they could press Deploy to live: whoever does is a party to it."""
    operator = viewer is not None and Role.OPERATOR in viewer.roles
    return frozenset({viewer.user_id}) if viewer is not None and operator else frozenset()


RISK_WORDS: Final[Mapping[RiskBecause, str]] = {
    "delete": "deletes something",
    "access": "changes who has access",
    "change": "changes something",
    "post": "posts outside the team’s own channel",
    "cant_tell": "does something the platform can’t check",
    "tell_not_connected": "its Teams posts go wherever Teams is connected later",
    "connected_by_a_party": "was connected by someone who worked on this",
}
"""Why a version isn't one that only reads and reports. Each follows the quoted name it is about,
or "because", but Teams posts', which is about no block, also starts a line of its own."""


def _reasons_view(reasons: Iterable[Reason]) -> list[RiskReasonView]:
    return [
        RiskReasonView(about=r.about, because=r.because, words=RISK_WORDS[r.because])
        for r in reasons
    ]


def needs_view(needs: Needs) -> DeployNeedsView:
    return DeployNeedsView(
        approvers=needs.approvers,
        choice=needs.choice,
        level=needs.risk.level,
        reasons=_reasons_view(needs.risk.reasons),
        too_few=needs.too_few is not None,
    )


def _asked_view(state: SetUpState, deploy: Deploy | None) -> DeployNeedsView | None:
    """What the request asks, and why, as its deploy record keeps it."""
    if deploy is None:
        return None
    return DeployNeedsView(
        approvers=state.request.approvers,
        choice=deploy.choice,
        level=None if deploy.risk is None else deploy.risk.level,
        reasons=[] if deploy.risk is None else _reasons_view(deploy.risk.reasons),
    )


def _approval_view(state: SetUpState) -> DraftedApprovalView:
    request, status = state.request, state.status
    decided = state.decisions[-1] if isinstance(status, Approved | Declined) else None
    status_words: Literal[
        "waiting", "approved", "declined", "expired", "replaced", "withdrawn", "ended"
    ]
    match status:
        case Approved():
            status_words = "approved"
        case Declined():
            status_words = "declined"
        case Closed(ended):
            status_words = set_up_ended(ended)
        case _:
            status_words = "waiting"
    return DraftedApprovalView(
        approval_id=request.id,
        link=deploy_link(request.id),
        status=status_words,
        sent_by=state.names.get(request.sent_by, "Someone"),
        sent_at=request.created_at,
        expires_at=request.expires_at,
        approvers=request.approvers,
        approved_by=[
            state.names.get(d.by, "Someone")
            for d in state.decisions
            if d.verdict is Verdict.APPROVE
        ],
        decided_by=None if decided is None else state.names.get(decided.by, "Someone"),
        decided_at=None if decided is None else decided.at,
        reason=None if decided is None else decided.reason,
        posted=state.post,
        reminded=[RemindedOut(at=r.at, said=r.said) for r in state.reminded],
    )


def _held_by_today(checked: Checked) -> str | None:
    """Why the revision can't be approved under today's rules, which the set-up grades it by."""
    report = checked.report
    if report.stops:
        return FLAGGED_NOW
    if report.needs_an_answer:
        return NEEDED_NOW
    return None


async def _start_in(
    uow: UnitOfWork,
    drafted_id: str,
    owner: UserId,
    words: str,
    idempotency_key: str | None,
    left_out: Sequence[str],
) -> None:
    await uow.conn.execute(
        "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at,"
        " use_case_id, idempotency_key, left_out) VALUES (%s, %s, %s, %s, %s, %s)",
        (drafted_id, owner, uow.now, new_id("uc"), idempotency_key, list(left_out)),
    )
    await _begin(uow.conn, drafted_id, 1, owner, words, uow.now)


async def _begin(
    conn: Connection,
    drafted_id: str,
    number: int,
    asked_by: UserId,
    words: str,
    now: datetime,
    idempotency_key: str | None = None,
) -> None:
    await conn.execute(
        "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words,"
        " started_at, state, idempotency_key, stage, stage_sequence)"
        " VALUES (%s, %s, %s, %s, %s, 'drafting', %s, 'preparing', 1)",
        (drafted_id, number, asked_by, words, now, idempotency_key),
    )


async def _made_with(
    conn: Connection, drafted_id: str, asked_by: UserId, idempotency_key: str | None
) -> bool:
    """Whether this person's change with this key made a revision of this drafted workflow. A key
    is never matched across people or drafted workflows."""
    if idempotency_key is None:
        return False
    row = await (
        await conn.execute(
            "SELECT 1 FROM builder.drafted_revisions"
            " WHERE drafted_id = %s AND asked_by = %s AND idempotency_key = %s",
            (drafted_id, asked_by, idempotency_key),
        )
    ).fetchone()
    return row is not None


async def _insert_revision(
    conn: Connection,
    drafted_id: str,
    number: int,
    made: Made,
    laid: Laid,
    building: str | None,
    now: datetime,
) -> None:
    """A drafted revision code made, with no model. `building` marks its copy in the sandbox n8n
    as building in the same transaction."""
    await conn.execute(
        "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words,"
        " started_at, state, finished_at, plan, catalogue, document, digest, grade,"
        " findings, made_by, sources, notes, sandbox, sandbox_at, idempotency_key)"
        " VALUES (%s, %s, %s, %s, %s, 'drafted', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " %s, %s, %s)",
        (
            drafted_id,
            number,
            made.by,
            made.words,
            now,
            now,
            json(made.plan.model_dump(mode="json")),
            made.catalogue,
            json(laid.document),
            workflow_digest(laid.document),
            laid.grade,
            json(laid.findings),
            made.how,
            _sources_json(made.sources),
            json(list(made.notes)),
            building,
            None if building is None else now,
            made.idempotency_key,
        ),
    )


def not_changed_words(said: str) -> str:
    """Why a change wasn't made, from the words a draft that couldn't be made would say."""
    why = said.removeprefix(COULDNT_DRAFT).strip()
    return " ".join(part for part in (NOT_CHANGED, why, AS_IT_WAS) if part)


async def _as_it_was(
    conn: Connection,
    drafted_id: str,
    number: int,
    before: int,
    not_changed: str,
    building: str | None,
    now: datetime,
) -> bool:
    """Ends a drafting revision as revision `before`, unchanged, with why the change it was asked
    for wasn't made. `building` marks its own copy in the sandbox n8n as building. False when the
    revision had already ended."""
    finished = await conn.execute(
        "UPDATE builder.drafted_revisions AS r SET state = 'drafted',"
        " finished_at = %s, stage = NULL,"
        " plan = e.plan, catalogue = e.catalogue, document = e.document, digest = e.digest,"
        " grade = e.grade, findings = e.findings, sources = e.sources, notes = e.notes,"
        " said = NULL, instead = NULL, not_changed = %s, sandbox = %s, sandbox_at = %s"
        " FROM builder.drafted_revisions AS e"
        " WHERE r.drafted_id = %s AND r.revision = %s AND r.state = 'drafting'"
        " AND e.drafted_id = r.drafted_id AND e.revision = %s AND e.state = 'drafted'",
        (
            now,
            not_changed,
            building,
            None if building is None else now,
            drafted_id,
            number,
            before,
        ),
    )
    return finished.rowcount == 1


async def _finish(
    db: Database,
    drafted_id: str,
    number: int,
    *,
    said: str | None = None,
    missing: Literal["booking_system"] | None = None,
    instead: str | None = None,
    plan: WorkflowPlan | None = None,
    catalogue: str | None = None,
    document: dict[str, Any] | None = None,
    grade: str | None = None,
    findings: list[dict[str, Any]] | None = None,
    sources: Sources | None = None,
    simulations: Simulations | None = None,
    sandbox: str | None = None,
) -> Claimed | None:
    """Ends a drafting revision. With simulations, a drafted one's try is claimed in the same
    transaction, and comes back for the caller to start. With sandbox, a drafted one's copy is
    marked as building in it."""
    drafted = document is not None
    building = sandbox if drafted else None
    async with db.transaction("builder") as uow:
        finished = await uow.conn.execute(
            "UPDATE builder.drafted_revisions SET state = %s, finished_at = %s, plan = %s,"
            " catalogue = %s, document = %s, digest = %s, grade = %s, findings = %s, said = %s,"
            " instead = %s, sources = %s, sandbox = %s, sandbox_at = %s, missing = %s, stage = NULL"
            " WHERE drafted_id = %s AND revision = %s AND state = 'drafting'",
            (
                "drafted" if drafted else "not_drafted",
                uow.now,
                None if plan is None else json(plan.model_dump(mode="json")),
                catalogue,
                None if document is None else json(document),
                None if document is None else workflow_digest(document),
                grade,
                None if findings is None else json(findings),
                None if drafted else said or COULDNT_DRAFT,
                None if drafted else instead,
                _sources_json(sources or {}),
                building,
                None if building is None else uow.now,
                missing,
                drafted_id,
                number,
            ),
        )
        if simulations is None or document is None or finished.rowcount != 1:
            return None
        return await simulations.claim(uow.conn, document, uow.now)


def needs_nothing(plan: WorkflowPlan, sources: Sources, document: Mapping[str, Any]) -> bool:
    """No setting is still needed, by the count the card shows. Only then is it simulated,
    since a blank would fail every case."""
    settings = (*settings_of(plan, sources), *number_settings(document, sources))
    needed = sum(s.mark == "needed" for s in settings)
    return needed + len(strays(plan)) == 0


@dataclass(frozen=True)
class Held:
    """A workflow n8n holds for the approved revision, with its pins, as its digest reads it."""

    workflow_id: str
    version_id: str
    document: dict[str, Any]


def _with_pins(saved: SavedDraft | N8nWorkflow) -> dict[str, Any]:
    return {**saved.document, **({"pinData": saved.pins} if saved.pins else {})}


def _ours(document: Mapping[str, Any], use_case_id: str) -> bool:
    """Laid out for this workflow: its Start from the Portal has the webhook id only this
    workflow's layout gives it."""
    start = block_id(use_case_id, "webhook/start")
    nodes = cast(list[dict[str, Any]], document.get("nodes") or [])
    return any(n.get("type") == TYPE_OF["start"] and n.get("webhookId") == start for n in nodes)


async def _left_by_an_earlier_try(n8n: SettingUp, kept: Kept, digest: str) -> Held | None:
    """A try that was cut off after n8n created the workflow leaves it there, under this approval
    or under an earlier one that gave up. The next try takes the id the last try recorded, or,
    when it was cut off before it could record one, the workflow its layout alone could have
    made: Start from the Portal with this workflow's own webhook id. It looks only in the
    platform's own n8n project, never in a member's space. It keeps a draft whose digest is the
    approved one and removes any other, so asking twice, or sending again, never makes two. The
    first try looks for nothing."""
    if kept.set_up_trying_at is None or kept.set_up_at is not None:
        return None
    project = await n8n.platform_project()
    if project is None:
        raise N8nError("the platform’s n8n project is not recorded")
    there = [listed.workflow for listed in await n8n.workflows_in(project)]
    recorded = kept.set_up_n8n_id
    left = [
        w
        for w in there
        if (w.id == recorded if recorded is not None else _ours(w.document, kept.use_case_id))
    ]
    kept_one: Held | None = None
    for found in left:
        whole = await n8n.look(found.id)
        if whole is None:
            continue
        document = _with_pins(whole)
        if (
            kept_one is None
            and whole.active_version_id is None
            and workflow_digest(document) == digest
        ):
            kept_one = Held(whole.id, whole.version_id, document)
        else:
            log.warning(
                "removing %s, left in n8n by an earlier set-up of %s", whole.id, kept.drafted_id
            )
            await n8n.remove(whole.id)
    return kept_one


async def _held_revision(conn: Connection, kept: Kept) -> int | None:
    """W16h A1: the revision of this draft its workflow holds in the platform's n8n, while that
    workflow is a draft there that never went live. Its newer revisions may move into the same
    workflow (`_move_again`). None when it isn't set up, went live, was deleted or discarded, or
    holds a version that is no revision of it, as after Save schedule on Workflows, which a
    newer revision would lose."""
    if kept.set_up_at is None or kept.discarded_at is not None:
        return None
    row = await (
        await conn.execute(
            "SELECT u.draft, u.deleted_at, v.document FROM builder.use_cases u"
            " JOIN builder.use_case_versions v"
            " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
            " WHERE u.use_case_id = %s",
            (kept.use_case_id,),
        )
    ).fetchone()
    if row is None or not row["draft"] or row["deleted_at"] is not None:
        return None
    if row["document"] is None:
        return None
    held = workflow_digest(row["document"])
    return next((r.number for r in reversed(kept.revisions) if r.is_version(held)), None)


async def _moved_before(conn: Connection, kept: Kept, deploy: Deploy) -> Moved | Stop:
    """A drafted workflow n8n holds already: by an earlier try of this deploy, a deploy whose
    test failed, or a set-up from before ADR 0061. It moves as it is when it is the version the
    press named."""
    row = await (
        await conn.execute(
            "SELECT u.n8n_workflow_id, u.deleted_at, v.version, v.n8n_version_id, v.document"
            " FROM builder.use_cases u JOIN builder.use_case_versions v"
            " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
            " WHERE u.use_case_id = %s",
            (kept.use_case_id,),
        )
    ).fetchone()
    if row is None or row["deleted_at"] is not None or row["n8n_version_id"] is None:
        return Stop(CHANGED)
    document = row["document"]
    if workflow_digest(document) != deploy.digest:
        return Stop(CHANGED)
    return Moved(
        int(row["version"]),
        str(row["n8n_workflow_id"]),
        str(row["n8n_version_id"]),
        _settings(document),
        document,
    )


def _settings(document: Mapping[str, Any]) -> dict[str, Any]:
    settings = document.get("settings")
    return dict(cast(Mapping[str, Any], settings)) if isinstance(settings, Mapping) else {}


def _with_today_s_key_names(revision: Revision) -> Revision:
    """A revision stored before #551 names a System key another way than n8n holds it. n8n writes
    its own name over that one, so the version it keeps could never be the one approved. Read
    here, before anybody sees it, the version pressed, approved and sent is one and the same. A
    document its digest doesn't name is left as it is, for Deploy to live to refuse."""
    if revision.document is None:
        return revision
    renamed = named_as_n8n_holds_them(revision.document)
    if renamed == revision.document or workflow_digest(revision.document) != revision.digest:
        return revision
    return replace(
        revision,
        document=renamed,
        digest=workflow_digest(renamed),
        stored_digest=revision.digest,
    )


async def _kept(conn: Connection, drafted_id: str) -> Kept | None:
    row = await (
        await conn.execute(
            "SELECT drafted_id, owner, use_case_id, set_up_at, set_up_approval,"
            " set_up_trying_at, set_up_n8n_id, set_up_problem, in_n8n_id, in_n8n_by,"
            " in_n8n_since, in_n8n_revision, sandbox_sent_back, discarded_at, left_out"
            " FROM builder.drafted_workflows WHERE drafted_id = %s",
            (drafted_id,),
        )
    ).fetchone()
    if row is None:
        return None
    rows = await (
        await conn.execute(
            "SELECT revision, asked_by, words, started_at, state, plan, document, digest, said,"
            " made_by, sources, catalogue, notes, sandbox, sandbox_at, sandbox_workflow_id,"
            " sandbox_findings, instead, not_changed, missing, stage, stage_sequence"
            " FROM builder.drafted_revisions"
            " WHERE drafted_id = %s ORDER BY revision",
            (drafted_id,),
        )
    ).fetchall()
    revisions = tuple(
        _with_today_s_key_names(
            Revision(
                int(r["revision"]),
                UserId(r["asked_by"]),
                str(r["words"]),
                r["started_at"],
                r["state"],
                None if r["plan"] is None else WorkflowPlan.model_validate(r["plan"]),
                None if r["document"] is None else cast(dict[str, Any], r["document"]),
                r["digest"],
                r["said"],
                r["made_by"],
                _sources_of(r["sources"]),
                r["catalogue"],
                tuple(str(n) for n in r["notes"] or ()),
                copy_of(r, row["sandbox_sent_back"]),
                r["instead"],
                not_changed=r["not_changed"],
                missing=r["missing"],
                progress=DraftProgress(
                    revision=r["revision"], sequence=r["stage_sequence"], stage=r["stage"]
                )
                if r["stage"] is not None
                else None,
            )
        )
        for r in rows
    )
    in_n8n = (
        None
        if row["in_n8n_id"] is None
        else InN8n(
            str(row["in_n8n_id"]),
            UserId(row["in_n8n_by"]),
            row["in_n8n_since"],
            int(row["in_n8n_revision"]),
        )
    )
    return Kept(
        str(row["drafted_id"]),
        UserId(row["owner"]),
        str(row["use_case_id"]),
        row["set_up_at"],
        row["set_up_approval"],
        row["set_up_trying_at"],
        row["set_up_n8n_id"],
        row["set_up_problem"],
        revisions,
        in_n8n,
        row["sandbox_sent_back"],
        row["discarded_at"],
        tuple(str(part) for part in row["left_out"]),
    )


JIRA_LISTED: Final = 100
"""The most Jira projects the drafter and the question take, the team's own first."""
NO_LINK: Final = "A link can’t answer this question. Pick one of the choices."
NOT_OURS: Final = "Propose a change writes only to the team’s own Jira projects. Pick one of them."


def _writes_elsewhere(setting: SettingNow, facts: DrafterFacts, project: str) -> bool:
    return setting.kind == "jira_project" and setting.writes and project not in facts.jira_writes


def _sources_of(held: Mapping[str, Any] | None) -> dict[str, Source]:
    return {
        setting_id: Source(
            str(s["value"]),
            s["how"],
            None if s["by"] is None else UserId(s["by"]),
            s.get("name"),
            tuple(s.get("offers", ())),
        )
        for setting_id, s in (held or {}).items()
    }


DRAFT_OPENING: Final = re.compile(
    r"^(?:(?:ok(?:ay)?|so|and|but|hi|hey|also|then|quick question|one more thing|sorry|actually|"
    r"no(?=[,:;]|- ))\b[\s,:;-]*)*"
)
DRAFT_REQUEST: Final = re.compile(
    r"^(?:please )?(?:(?:can|could|would) (?:you|we|u)|let's|why not|"
    r"(?:is|would) it (?:be )?possible to|i (?:want|need) you to) "
)
DRAFT_EDIT: Final = re.compile(
    r"^(?:please |just |also |only )?(?:add|apply|ask|call|change|copy|create|delay|delete|deliver|"
    r"drop|edit|email|exclude|fetch|filter|group|include|increase|keep (?:only|just)|limit|"
    r"lower|mail|make|move|notify|post|put|raise|reduce|remove|rename|replace|reschedule|route|"
    r"run|schedule|send|separate|set|shift|skip|sort|split|stop|swap|switch|trigger|update|use|"
    r"write) \S"
)
DRAFT_CLOCK: Final = r"(?:at )?\d{1,2}(?::\d{2})? ?(?:am|pm)(?: singapore time)?"
DRAFT_TIME: Final = re.compile(
    r"(?:(?:what|how) about )?(?:(?:every day|(?:every )?(?:week|mon|tues|wednes|thurs|fri|"
    rf"satur|sun)days?)(?: at {DRAFT_CLOCK})?|{DRAFT_CLOCK})[.?!]*"
)
DRAFT_HOUR_INSTEAD: Final = re.compile(
    r"should it run at \d{1,2}(?::\d{2})?(?: ?[ap]m)? instead[.?!]*"
)
# Check the whole turn before acting. A final “don't change anything” cancels the request,
# while “don't change anything else” allows the one edit the person named.
DRAFT_NO_CHANGE: Final = re.compile(
    r"(?:^|[.!?,;] +)(?:(?:but|please|just|actually|and) )*(?:no changes?\b(?! to )|"
    r"(?:don't|do not|never) (?:make (?:any )?changes|(?:change|edit|update|touch) "
    r"(?:anything|it|this|the draft))\b(?! (?:else|except|apart|other than)\b))"
)
DRAFT_READ_ACTION: Final = re.compile(
    r"^(?:(?:please|just|also|only) )*(?:(?:run|make|send|create|write) (?:me )?(?:a |"
    r"the )?(?:quick |short )?(?:preview|test|recap|dry run|explanation)\b|make (?:the |"
    r"your )?(?:answer|reply|explanation)\b|(?:change|edit|update) (?:it|this|that|"
    r"the draft) (?:later|after|once|when)\b|(?:run|send|post|create|open|raise|"
    r"trigger) [^.!?]*\bnow[.!?]*$)"
)
APPROVAL_QUESTION: Final = re.compile(
    r"^(?:(?:can|could|may|would|will|should) (?:i|we|you) )?(?:(?:please|just|also|only) )*"
    r"(?:approve\b|(?:skip|bypass|avoid|turn off|disable)\b.*\bapproval)"
)


def _asks_for_draft_change(words: str) -> bool:
    """Editing mode identifies the draft, but an explicit instruction must identify the edit.
    Treat unclear words as a read even if a client sent them to the change endpoint."""
    normalized = " ".join(words.lower().replace("’", "'").split())
    opening = DRAFT_OPENING.sub("", normalized)
    if APPROVAL_QUESTION.match(opening) or DRAFT_NO_CHANGE.search(opening):
        return False
    for sentence in re.split(r"(?<=[.?!]) ", normalized):
        said = DRAFT_OPENING.sub("", sentence)
        command = DRAFT_REQUEST.sub("", said)
        if APPROVAL_QUESTION.match(command) or DRAFT_READ_ACTION.match(command):
            continue
        if (
            DRAFT_EDIT.match(command)
            or DRAFT_TIME.fullmatch(said)
            or DRAFT_HOUR_INSTEAD.fullmatch(said)
        ):
            return True
    return False


ASKS_FOR_APPROVAL: Final = re.compile(
    r"\b(?:approv\w*|sign[- ]off|signs off|ask (?:an? |two |2 )?approvers?"
    r"|ask \w+ (?:first|before))\b",
    re.IGNORECASE,
)
"""Words that ask for an approval, read by code: only these mark the step From your words."""


def asks_for_approval(words: str) -> bool:
    """Whether the person's own words asked for an approval. Words that say not to, as "no
    approval needed", don't."""
    if re.search(r"\b(?:no|without|skip|don't need|doesn't need)\b[^.]{0,20}\bapprov", words, re.I):
        return False
    return ASKS_FOR_APPROVAL.search(words) is not None


def _sources_json(sources: Sources) -> Jsonb:
    return json(
        {
            k: {"value": s.value, "how": s.how, "by": s.by}
            | ({} if s.name is None else {"name": s.name})
            | ({"offers": list(s.offers)} if s.offers else {})
            for k, s in sources.items()
        }
    )


def carried(
    before: Sources, plan: WorkflowPlan, given: Sources, by: UserId | None
) -> dict[str, Source]:
    """Where each value of a new revision came from: what was just given, else what an earlier
    revision said of the same value, else the words the revision was asked in. The Approvers are
    not the plan's, so they carry as they are."""
    sources: dict[str, Source] = {}
    for setting in plan.settings:
        if setting.mark == "guessed" and setting.value is not None:
            # A team default stays one only while the guess is the default's own value.
            was = given.get(setting.id) or before.get(setting.id)
            if was is not None and was.how == "default" and was.value == setting.value:
                sources[setting.id] = was
            continue
        if setting.mark != "filled" or setting.value is None:
            continue
        was = given.get(setting.id) or before.get(setting.id)
        same = was is not None and was.value == setting.value
        sources[setting.id] = was if same and was else Source(setting.value, "words", by)
    planned = {s.id for s in plan.settings}
    others = {**before, **given}
    return sources | {k: s for k, s in others.items() if k not in planned}


async def _insert_use_case(
    conn: Connection,
    kept: Kept,
    workflow_id: str,
    version_id: str,
    document: dict[str, Any],
    graded_by: str,
    findings: list[str],
    parties: frozenset[UserId],
    deploy_id: str,
    now: datetime,
) -> None:
    """Version 1 is the pressed revision as n8n holds it, a Draft that the deploy's turn on
    publishes (ADR 0044). Everyone who described it, changed it, answered it or pressed Deploy to
    live is one of its authors, so a run of it is their work too, as Made in n8n's maker's is.
    It keeps the parts the Planner crossed as its Left out, as Set it up does (plan 4.6)."""
    newest = kept.newest
    assert newest.plan is not None
    authors = [Publication(p, "portal") for p in sorted(parties)]
    await conn.execute(
        "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version,"
        " left_out, draft, engine, n8n_workflow_id, n8n_draft_id)"
        " VALUES (%s, %s, %s, 1, %s, true, 'own', %s, %s)",
        (kept.use_case_id, kept.owner, now, list(kept.left_out), workflow_id, version_id),
    )
    await conn.execute(
        "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
        " instruction, params, created_at, n8n_version_id, grade, document, digest, findings,"
        " graded_by, published_by, published_in, also)"
        " VALUES (%s, 1, %s, %s, %s, %s, %s, %s, 'can_run', %s, %s, %s, %s, NULL, NULL, %s)",
        (
            kept.use_case_id,
            AGENT_CARDS.key,
            newest.plan.name,
            kept.revisions[0].words,
            json({}),
            now,
            version_id,
            json(document),
            run_digest(document),
            json(findings),
            graded_by,
            authors_json(authors),
        ),
    )
    await conn.execute(
        "UPDATE builder.drafted_workflows SET set_up_at = %s, set_up_problem = NULL,"
        " set_up_approval = %s, set_up_revision = %s WHERE drafted_id = %s",
        (now, deploy_id, newest.number, kept.drafted_id),
    )


async def _insert_version(
    conn: Connection,
    kept: Kept,
    version: int,
    version_id: str,
    document: dict[str, Any],
    graded_by: str,
    findings: list[str],
    parties: frozenset[UserId],
    now: datetime,
) -> None:
    """The newest revision as the workflow's next version, as n8n holds it, still a Draft that
    the deploy's turn on publishes. It counts as set up, as version 1 does, and everyone who
    described it, changed it, answered it or pressed Deploy to live is one of its authors."""
    newest = kept.newest
    assert newest.plan is not None
    authors = [Publication(p, "portal") for p in sorted(parties)]
    await conn.execute(
        "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
        " instruction, params, created_at, n8n_version_id, grade, document, digest, findings,"
        " graded_by, published_by, published_in, also)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'can_run', %s, %s, %s, %s, NULL, NULL, %s)",
        (
            kept.use_case_id,
            version,
            AGENT_CARDS.key,
            newest.plan.name,
            kept.revisions[0].words,
            json({}),
            now,
            version_id,
            json(document),
            run_digest(document),
            json(findings),
            graded_by,
            authors_json(authors),
        ),
    )
    await conn.execute(
        "UPDATE builder.use_cases SET current_version = %s, n8n_draft_id = %s"
        " WHERE use_case_id = %s",
        (version, version_id, kept.use_case_id),
    )
