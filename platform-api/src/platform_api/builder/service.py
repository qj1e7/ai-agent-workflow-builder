import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Literal, Protocol, cast
from zoneinfo import ZoneInfo

import httpx

from platform_api.builder.ask_words import ON_EACH_RUN
from platform_api.builder.beside_deploys import Trying, WentLive
from platform_api.builder.card_store import CardLibrary, NoSuchCard, PinnedAgent, StarterCard
from platform_api.builder.cards import (
    LIBRARY_LIMIT,
    approval_block,
    card_spec,
    check_card,
    check_values,
    plan_for_cards,
    tool_list,
)
from platform_api.builder.checks_before_deploy import (
    NOTHING_READ,
    Places,
    WritesRead,
    read_writes,
    why_not_live,
)
from platform_api.builder.deploys import (
    AFTER_THE_MOVE,
    GOING,
    TWO,
    Carrying,
    Deploy,
    HowLive,
    Needs,
    NotCarried,
    Systems,
    carry,
    carry_from,
    counted,
    how_live,
    keys_renewed,
    live_check_rows,
    never_deployed,
    repositories_moved,
    waiting_for_an_approver,
)
from platform_api.builder.discovery_store import (
    DiscoveryConflict,
    DiscoveryStore,
    DiscoveryUnavailable,
    Receipt,
    Review,
    Snapshot,
    operator,
)
from platform_api.builder.draft_tests import NOT_STARTED, TEST_GOING, TESTS_IT_FIRST, DraftTests
from platform_api.builder.draft_tests import Refused as DraftTestRefused
from platform_api.builder.drafted_workflows import needs_view
from platform_api.builder.drafts import Drafts, TooManyDrafts
from platform_api.builder.explain import segments
from platform_api.builder.fixes import STALE
from platform_api.builder.held_before import HeldBefore, held_before
from platform_api.builder.in_n8n import put_back, write_in_n8n
from platform_api.builder.last_run import RunHistory, last_run_view
from platform_api.builder.layout import PROJECT_INPUT, LayoutPlan, PlannedAgent, lay_out, made_words
from platform_api.builder.lifecycle import (
    AlreadyDeleted,
    ChangedOutside,
    Deleted,
    Draft,
    Lifecycle,
    On,
    Paused,
    TooLate,
    delete,
    deployed_again,
    is_on,
    lifecycle_of,
    only_stops,
    pause,
    restore,
    resume,
    to_columns,
    turn_on,
    went_live,
)
from platform_api.builder.models import (
    ApprovalStepView,
    BlockView,
    BuildLineView,
    CardChecked,
    CardDefinition,
    CardList,
    CardRefused,
    CardView,
    CreateAgentUseCase,
    DraftIn,
    DraftList,
    DraftView,
    KeyRenewedView,
    LastRunView,
    LiveCheckView,
    MissedRunsView,
    OffBecause,
    PlanOut,
    RenamingView,
    RepositoryMoveView,
    RepublishIn,
    ScheduleIn,
    Segment,
    SuggestOut,
    SweepOut,
    ToolList,
    UndoIn,
    UseCaseAgentView,
    UseCaseCreated,
    UseCaseDeleted,
    UseCaseList,
    UseCaseSchedule,
    UseCaseScheduleIn,
    UseCaseState,
    UseCaseView,
    VersionList,
    Via,
    WentLiveView,
    fix_of,
    stops_wait_in,
)
from platform_api.builder.moves import NOT_MOVED_YET, Moves
from platform_api.builder.n8n_draft import (
    ADDING,
    NO_ERROR_WORKFLOW,
    READY,
    Checked,
    DraftRefused,
    N8nNotReady,
    NotSafe,
    approval_steps,
    blocks_of,
    check_draft,
)
from platform_api.builder.n8n_facts import BuilderWorkflowFacts, GitHubReads, MadeKeys
from platform_api.builder.names import free_name, names_in_use
from platform_api.builder.planning import (
    CardPlanner,
    NoModelConnected,
    NoPlanner,
    RuntimeNotAnswering,
    plan,
)
from platform_api.builder.repository_renames import Rename, renames_of
from platform_api.builder.simulations import Claimed, Simulations
from platform_api.builder.sweep import (
    OpenRequests,
    VersionsSweep,
    grading_mark,
    moved_systems,
    moved_words,
    said_now,
)
from platform_api.builder.templates import (
    AGENT_CARDS,
    SOFTWARE_WATCHLIST,
    TEMPLATES,
    Template,
    suggest_template,
)
from platform_api.builder.use_case_simulations import UseCaseSimulations
from platform_api.builder.versions import (
    AlreadyUndone,
    ChangedSince,
    DeletedInN8n,
    Held,
    InUseChanged,
    Made,
    NoSuchVersion,
    NotApproved,
    NotAScheduleChange,
    NotSafeToPublish,
    Publication,
    Publish,
    ScheduleChange,
    Undo,
    Version,
    add_version,
    approved,
    authors_from,
    authors_json,
    authors_of,
    digest_again,
    publish,
    run_digest,
    schedule_of,
    standing_source,
    undo,
    version_view,
    versions_of,
    with_author,
    with_schedule,
)
from platform_api.builder.views import template_view
from platform_api.builder.watchlist import Watchlist
from platform_api.builder.work import join_first, join_when, kept_version, settle
from platform_api.builder.workflow_report import (
    NO_TELL_FLOW,
    SetUp,
    Team,
    TellReachNow,
    block_steps,
    each_run_approvers,
    workflow_report,
    writes_asked_when,
)
from platform_api.db import Connection, Database, UnitOfWork, hold_workflow, json
from platform_api.orchestration import (
    REPO_INPUT,
    STARTS_LOOK_BACK,
    TYPE_OF,
    VERSION_CHECKER_ID,
    CardRun,
    CardsTask,
    ChangedInN8n,
    Expected,
    Grade,
    LiveCheckRow,
    N8nDrafts,
    N8nError,
    N8nTarget,
    OpenRuns,
    PlatformAddresses,
    PutBack,
    Risk,
    RunSpec,
    RunStarted,
    RunStarter,
    SavedSchedule,
    Schedule,
    ScheduleBook,
    SourceReads,
    Task,
    Unreadable,
    WriteEntry,
    Written,
    card_bindings,
    cards_policy,
    grade,
    high_risk,
    missed_runs,
    moved,
    next_run,
    pins_digest,
    platform_stops,
    read_flow,
    tools_used,
    workflow_digest,
    write_tools_used,
)
from platform_api.request_cause import not_set_up
from platform_api.shared import TEAM_TIME_ZONE, Principal, Role, RunId, UseCaseId, UserId, new_id

log = logging.getLogger(__name__)

_CURRENT_VERSION = """
    SELECT u.use_case_id, u.owner, u.paused_at, u.paused_by, u.deleted_at, u.deleted_by,
           u.draft, u.changed_outside_at, u.changed_outside, u.left_out, u.engine,
           u.n8n_workflow_id, u.deleted_in_n8n_at,
           u.move_refused, u.made_in_n8n_by, u.n8n_key_finding,
           v.version,
           v.template, v.name, v.instruction, v.params, v.created_at, v.document,
           v.n8n_version_id, v.grade, v.findings, v.published_by, v.published_in
    FROM builder.use_cases u
    JOIN builder.use_case_versions v
      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
"""

_ON_SINCE: Final = """
    SELECT u.use_case_id, GREATEST(
        v.created_at,
        (SELECT max(m.moved_at) FROM builder.use_case_moves m
         WHERE m.use_case_id = u.use_case_id AND m.move IN ('resume', 'put_back')),
        (SELECT max(s.at) FROM builder.deploy_steps s JOIN builder.deploys d USING (deploy_id)
         WHERE d.use_case_id = u.use_case_id AND s.state = 'on')
    ) AS on_since
    FROM builder.use_cases u
    JOIN builder.use_case_versions v
      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
    WHERE u.use_case_id = ANY(%s)
"""
"""When each workflow was last turned on with its version in use: the version made, a resume or
put back, or a deploy that turned it on, whichever came last. Its schedule missed nothing before
then."""

_USE_CASE_ROW = (
    "SELECT current_version, paused_at, paused_by, deleted_at, deleted_by, draft,"
    " changed_outside_at, changed_outside, engine, n8n_workflow_id, n8n_draft_id,"
    " deleted_in_n8n_at, made_in_n8n_by FROM builder.use_cases"
    " WHERE use_case_id = %s AND current_version > 0"
)
_IN_N8N = (
    "SELECT name, document, n8n_version_id, also FROM builder.use_case_versions"
    " WHERE use_case_id = %s AND version = %s"
)
"""Read once the use case's row is locked. Locking it joined to its version would drop the row
when a save waited on the lock had moved the current version on."""
_MAY_GO_LIVE: Final = """
    SELECT v.document FROM builder.use_case_versions v
    JOIN builder.use_cases u ON u.use_case_id = v.use_case_id
    WHERE v.use_case_id = %s AND NOT u.draft AND u.engine = 'own' AND v.document IS NOT NULL
    AND (v.version = u.current_version OR v.version = ANY(%s))
"""
"""The versions a way to live other than Deploy to live may put live: the version in use, which
Save schedule, Undo, Put back, Resume and Restore put live with at most its schedule changed, and
any version a roll back names."""


@dataclass(frozen=True)
class SeenSchedule:
    """The day and time a workflow's page shows, or None in both for no schedule."""

    day: str | None
    at: str | None

    @classmethod
    def of(cls, schedule: ScheduleIn | UseCaseSchedule | None) -> SeenSchedule:
        return cls(None, None) if schedule is None else cls(schedule.day, schedule.at)


def _schedule_view(
    row: Mapping[str, Any], saved: SavedSchedule | None, team_zone: str
) -> UseCaseSchedule | None:
    """An own workflow runs when the Schedule Trigger of the version in use says, whatever was
    saved in the Portal: a version published in n8n may have added, changed or taken out its
    schedule. So its day, time and zone are read from that version alone, as its next run is. A
    draft Deploy to live hasn't moved into n8n yet is read the same way, as that version is what
    Deploy to live sends (I8), sandbox edits included (ADR 0058, amended 9 Dec 2026). A schedule
    saved in the Portal names its owner. A scheduled run starts as whoever put the version in use
    live (D5), and one on the shared run workflow as the schedule's owner (ADR 0020)."""
    own = row["engine"] == "own"
    if own and row["document"] is not None:
        schedule = schedule_of(row["document"], team_zone)
    else:
        schedule = None if saved is None else saved.schedule
    if schedule is None:
        return None
    if row["draft"]:
        starts_as = None
    elif own:
        published = row.get("published_in") is not None
        starts_as = row.get("published_by") if published else None
    else:
        starts_as = None if saved is None else saved.owner
    return UseCaseSchedule(
        day=schedule.day,
        at=schedule.at,
        time_zone=schedule.time_zone,
        owner_name=None if saved is None else saved.owner_name,
        starts_as=None if starts_as is None else UserId(starts_as),
        held=None if saved is None else saved.held,
        held_words=None if saved is None else saved.held_words,
    )


def _set_up_approved(row: Mapping[str, Any]) -> bool:
    """Version 1 went live through Deploy to live, approved or with approval off, or through a
    set-up approval before it, never from n8n's editor as a workflow made in n8n was (ADR 0058,
    point 4, and ADR 0061)."""
    return row["made_in_n8n_by"] is None


async def _an_own_draft(conn: Connection, use_case_id: str) -> bool:
    """A Draft the platform carries in n8n: a Planner layout or a drafted workflow that Deploy to
    live hasn't turned on. One on the shared run workflow, where the platform has no n8n, has
    nothing to deploy."""
    row = await (
        await conn.execute(
            "SELECT 1 FROM builder.use_cases WHERE use_case_id = %s AND draft"
            " AND current_version > 0 AND deleted_at IS NULL AND engine = 'own'",
            (use_case_id,),
        )
    ).fetchone()
    return row is not None


def _own(row: Mapping[str, Any]) -> bool:
    """Carried by an n8n workflow of its own, not the shared run workflow (ENGINE-PLAN 2.6)."""
    return row["engine"] == "own" and row["n8n_workflow_id"] is not None


async def _held_in_n8n(conn: Connection, use_case_id: str, version: int) -> bool:
    """Whether n8n was given this version. A draft edited in the sandbox after its deploy's test
    run failed has an n8n workflow, which still holds the version before."""
    row = await (await conn.execute(_IN_N8N, (use_case_id, version))).fetchone()
    return row is not None and row["n8n_version_id"] is not None


def _start_webhook(document: Mapping[str, Any] | None) -> str | None:
    """Where Run now is sent: Start from the Portal's webhookId, in a document the checker
    graded before it was stored."""
    for node in cast(list[dict[str, Any]], (document or {}).get("nodes", [])):
        if node.get("type") == TYPE_OF["start"] and not node.get("disabled"):
            hook = node.get("webhookId")
            return hook if isinstance(hook, str) else None
    return None


def _no_start(row: Mapping[str, Any]) -> bool:
    """An own workflow whose version in use has no Start from the Portal, which Run now and a
    test run start. One made in n8n before Set up added it, or one it was taken out of there."""
    return _own(row) and row["document"] is not None and _start_webhook(row["document"]) is None


def _target(row: Mapping[str, Any]) -> N8nTarget | None:
    if not _own(row):
        return None
    return N8nTarget(row["n8n_workflow_id"], _start_webhook(row["document"]))


def _next_run_at(row: Mapping[str, Any], now: datetime, team_zone: str) -> datetime | None:
    """An own workflow runs when n8n's Schedule Trigger fires, to the second n8n adds to it
    (ENGINE-PLAN 2.4). One still on the shared run workflow starts no scheduled run until it
    moves (E10)."""
    if not _own(row):
        return None
    document = row["document"]
    if document is None or row["deleted_in_n8n_at"] is not None:
        return None
    return next_run(document, row["n8n_workflow_id"], now, team_zone)


def _grade(row: Mapping[str, Any]) -> Grade | None:
    """A workflow the credential sweep took off in n8n needs a fix too (ENGINE-PLAN E17)."""
    if not _own(row):
        return None
    return "cant_run" if row["n8n_key_finding"] else row["grade"]


def _state(state: Lifecycle) -> UseCaseState:
    """A deleted workflow is never shown, so it has no word of its own."""
    match state:
        case Draft():
            return "draft"
        case On():
            return "on"
        case ChangedOutside():
            return "changed_outside"
        case Paused() | Deleted():
            return "paused"


def use_case_plan(
    template: Template, cards: Sequence[CardView], document: Mapping[str, Any] | None
) -> list[BlockView]:
    """The line a run of the version in use draws, which its page, run line and sentence read. Its
    Ask an Approver step is drawn only where the version's own n8n workflow has one before each of
    its writes, with the count it asks (`each_run_approvers`). One on the shared run workflow has
    no document, and its run always asks, as its cards say."""
    approvers = (
        max((a.approvers for card in cards for a in card.approvals), default=1)
        if document is None
        else each_run_approvers(document)
    )
    when = ON_EACH_RUN if document is None else writes_asked_when(document)
    if template.key == AGENT_CARDS.key:
        return plan_for_cards(cards, approvers, when) or block_steps(document)
    return [
        approval_block(block, approvers, when) if block.kind == "approval" else block
        for block in template_view(template).blocks
        if block.kind != "approval" or approvers is not None
    ]


STAGES: Final[Mapping[str, Literal["waiting", "deploying"]]] = {
    "pressed": "waiting",
    "waiting": "waiting",
    "approved": "deploying",
    "approval_off": "deploying",
    "approval_not_needed": "deploying",
    "moved": "deploying",
    "tested": "deploying",
    "on": "deploying",
}
"""Where a rename change stands, by its newest deploy. Any other state needs a new press."""


async def _renaming(
    conn: Connection, use_case_ids: Sequence[str]
) -> dict[str, tuple[str, tuple[Rename, ...], str | None]]:
    """Each workflow's open change that reads its moved repositories by their new names, with
    its names and its newest deploy's state."""
    rows = await (
        await conn.execute(
            "SELECT c.use_case_id, c.change_id, c.renames, d.state FROM builder.changes c"
            " LEFT JOIN LATERAL (SELECT state FROM builder.deploys WHERE subject_id = c.change_id"
            " ORDER BY pressed_at DESC LIMIT 1) d ON true WHERE c.use_case_id = ANY(%s)"
            " AND c.renames IS NOT NULL AND c.ended_at IS NULL AND c.live_at IS NULL"
            " AND c.test_failed_at IS NULL",
            (list(use_case_ids),),
        )
    ).fetchall()
    return {
        row["use_case_id"]: (row["change_id"], renames_of(row["renames"]), row["state"])
        for row in rows
    }


def _renaming_view(
    found: tuple[str, tuple[Rename, ...], str | None], moves: Sequence[tuple[str, str]]
) -> RenamingView:
    change_id, renames, state = found
    return RenamingView(
        change_id=change_id,
        renames=[RepositoryMoveView(repository=r.repository, moved_to=r.moved_to) for r in renames],
        stage=STAGES.get(state or "", "to_deploy"),
        moved_again={(r.repository, r.moved_to) for r in renames} != set(moves),
    )


def _view(
    row: Mapping[str, Any],
    agents: Sequence[PinnedAgent],
    schedule: SavedSchedule | None,
    last_run: LastRunView | None,
    now: datetime,
    team_zone: str,
    moving: bool = False,
    keys_renewed: Sequence[KeyRenewedView] = (),
    not_deployed: bool = False,
    live: HowLive | None = None,
    turned_off: OffBecause | None = None,
    drafted_id: str | None = None,
    deploy_waiting: bool = False,
    repos_moved: Sequence[tuple[str, str]] = (),
    live_check: LiveCheckRow | None = None,
    renaming: tuple[str, tuple[Rename, ...], str | None] | None = None,
) -> UseCaseView:
    template = TEMPLATES[row["template"]]
    lifecycle = lifecycle_of(row)
    state = _state(lifecycle)
    held = schedule is not None and schedule.held is not None
    plan = use_case_plan(template, [a.card for a in agents], row["document"])
    return UseCaseView(
        use_case_id=row["use_case_id"],
        version=row["version"],
        template=row["template"],
        name=row["name"],
        instruction=row["instruction"],
        params=row["params"],
        owner=UserId(row["owner"]),
        created_at=row["created_at"],
        state=state,
        next_run_at=_next_run_at(row, now, team_zone) if state == "on" and not held else None,
        schedule=_schedule_view(row, schedule, team_zone),
        plan=plan,
        agents=[
            UseCaseAgentView(
                card_id=a.card.card_id,
                card_version=a.card.version,
                name=a.card.name,
                values=dict(a.values),
            )
            for a in agents
        ],
        last_run=last_run,
        left_out=list(row["left_out"]),
        blocks=[] if row["document"] is None else blocks_of(row["document"]),
        grade=_grade(row),
        findings=[
            *(row["findings"] or []),
            *([row["n8n_key_finding"]] if _own(row) and row["n8n_key_finding"] else []),
        ],
        deleted_in_n8n_at=row["deleted_in_n8n_at"],
        moving_to_n8n=moving,
        move_refused=None if _own(row) else row["move_refused"],
        start_refused=NO_START if _no_start(row) else None,
        made_in_n8n_by=row["made_in_n8n_by"],
        made_words=made_words(row["instruction"]),
        changed_outside=said_now(lifecycle.changes)
        if isinstance(lifecycle, ChangedOutside)
        else [],
        went_live=None
        if live is None or state in ("draft", "changed_outside")
        else WentLiveView(
            approval=live.approval,
            by=live.by,
            approvers=list(live.approvers),
            off_since=live.off_since,
        ),
        keys_renewed=list(keys_renewed),
        not_deployed=NOT_DEPLOYED if not_deployed else None,
        turned_off=turned_off if state == "changed_outside" else None,
        drafted_id=drafted_id if state == "draft" else None,
        digest=None if row["document"] is None else workflow_digest(row["document"]),
        deploy_waiting=deploy_waiting and state == "draft",
        repositories_moved=[moved(n, now) for n, now in repos_moved] if state == "on" else [],
        repository_moves=[RepositoryMoveView(repository=n, moved_to=now) for n, now in repos_moved]
        if state == "on"
        else [],
        renaming=None
        if renaming is None or state != "on"
        else _renaming_view(renaming, repos_moved),
        live_check=_live_check(live_check) if state == "on" else None,
    )


def _live_check(row: LiveCheckRow | None) -> LiveCheckView | None:
    if row is None:
        return None
    problem = row.problem
    return LiveCheckView(
        words=problem.words,
        fields=list(problem.fields),
        fix_by=problem.fix_by,
        first_seen_at=row.first_seen_at,
        confirmed_at=row.confirmed_at,
        checked_at=row.checked_at,
        stopped_run_id=None if row.stopped_run is None else RunId(row.stopped_run),
    )


@dataclass(frozen=True)
class NothingToCheck:
    """The watchlist has no software, so a check would have nothing to do."""


@dataclass(frozen=True)
class NoModelToRun:
    """An agent use case needs an AI model, and none is connected."""


@dataclass(frozen=True)
class AgentUseCaseRefused:
    """What is wrong with a new agent use case, as (place in the body, message)."""

    errors: tuple[tuple[tuple[str | int, ...], str], ...]


@dataclass(frozen=True)
class LaidOut:
    """The layout the checker graded, and what happened while it was laid out."""

    checked: Checked
    log: tuple[BuildLineView, ...]


@dataclass(frozen=True)
class _AgentDraft:
    use_case_id: str
    body: CreateAgentUseCase
    chosen: Sequence[tuple[CardView, Mapping[str, str]]]
    laid: LaidOut | None


PUT_BACK_TRIES: Final = 3
"""Rounds a put back that can't happen is tried before the platform gives it up: the workflow
is no longer on or paused, or n8n's draft changed since (the Fable review of D5, m7)."""
NOT_DEPLOYED_YET = "It isn’t in n8n yet. Deploy to live runs its check, which writes nothing."


@dataclass(frozen=True)
class Relaid:
    """A version as n8n holds it after the platform laid it out again."""

    version_id: str
    document: dict[str, Any]
    grade: Grade


class WayBack(Protocol):
    """Deploy to live again's answer (`redeploys.Redeploys`), as Put back names the way back."""

    async def way_back(self, use_case_id: str, writes: WritesRead) -> str | None:
        """The one next step for a workflow off for a system that moved, or None while there is
        no answer. `writes` is what the caller read of the version's writes before its lock."""
        ...


class GoingBack(Protocol):
    """What Deploy to live says of an earlier version (`deploys.Deploys`), as Roll back asks."""

    async def to_go_back(self, document: Mapping[str, Any], record: Deploy | None) -> Needs | None:
        """Set when going back to it goes through Deploy to live."""
        ...


type DeploysNeeding = Callable[
    [Principal], Awaitable[Mapping[str, Literal["approval", "unanswered"]]]
]

type NotWritten = N8nNotReady | DraftRefused | ChangedInN8n | HeldBefore
type InN8nRefused = NotWritten | NotCarried
"""Why a change to an own workflow was not made: n8n did not take it, the checker refused the
layout, someone changed the workflow in n8n since the platform stored it, it is still in
someone's n8n space from before (builder/held_before.py), or the version in use was never
deployed, so no new version can be carried from it (builder/deploys.py, DG7)."""


@dataclass(frozen=True)
class NotChangedOutside:
    """Put back is only for a workflow the drift check turned off."""


@dataclass(frozen=True)
class NoApprovedRecord:
    """The version in use has no workflow the platform kept that it could write to n8n."""


type PutBackRefused = (
    NotChangedOutside
    | NoApprovedRecord
    | NotApproved
    | DeletedInN8n
    | NotSafeToPublish
    | InN8nRefused
)
"""Why Put back the approved version changed nothing."""

NOT_CONNECTED = "This platform is not connected to n8n."
NOT_CHANGED_OUTSIDE = "It wasn’t changed outside the platform, so there is nothing to put back."
NO_APPROVED_RECORD = (
    "The platform has no copy of the deployed version it can write, so it can’t put it back."
)
NOT_PUT_BACK = "n8n didn’t take the deployed version, so it stays off. Try again."
NOT_AS_APPROVED = "n8n didn’t keep the deployed version as written, so it stays off. Try again."


@dataclass(frozen=True)
class NeedsDeployToLive:
    """Going back to this version needs two Approvers, so it goes through Deploy to live as a
    change that holds it (`Changes.go_back`), never at once (ADR 0070, section 4)."""


type Republished = (
    UseCaseView
    | NeedsDeployToLive
    | NoSuchVersion
    | NotApproved
    | InUseChanged
    | NotSafeToPublish
    | DeletedInN8n
    | InN8nRefused
)
"""What a roll back or the yes put back did: the workflow as it is now, or why nothing changed."""


@dataclass(frozen=True)
class CardsRefused:
    refused: CardRefused


@dataclass(frozen=True)
class UseCasePaused:
    pass


@dataclass(frozen=True)
class TurnedOff:
    """Changed outside the platform, so it is off until a change through a sandbox copy goes live
    (ADR 0058, decision 5)."""


@dataclass(frozen=True)
class NotOnYet:
    """A draft runs by hand only as a test run."""


@dataclass(frozen=True)
class NoTestRun:
    """Why a run doesn't start, in words. A test run runs the draft in the platform's n8n project,
    where n8n lets it use every key there is, so none starts while the draft has a block n8n would
    run unchecked. No run starts on a workflow still in someone's n8n space from before."""

    words: str


NO_START = (
    "It has no Start from the Portal block, so the Portal can’t start it. Add the block in n8n."
)
NOT_DEPLOYED = (
    "Its version in use was never deployed to live, so every run is refused. An Operator can "
    "change it with Open in n8n and deploy the change to live."
)
STOPPED_TEST = "The draft in n8n can’t run on this platform: {found} Fix it in n8n, then test it."
UNREAD_TEST = "n8n did not show the draft, so no check started. Try again in a minute."
NOT_SHOWN = "n8n did not show this version, so it stayed off. Try again in a minute."


@dataclass(frozen=True)
class NoStart:
    """Neither Run now nor a test run can start it: it has no Start from the Portal block."""


@dataclass(frozen=True)
class NotMovedYet:
    """It is still on the shared run workflow, whose blocks are off (E11), so a run could only
    fail. The words are what its page says."""

    words: str


@dataclass(frozen=True)
class WatchlistStays:
    pass


@dataclass(frozen=True)
class ScheduleOnSoftwarePage:
    pass


@dataclass(frozen=True)
class ScheduleInN8n:
    """A workflow made in n8n has no plan the Planner could lay it out from again, so when it
    runs is changed in n8n."""


@dataclass(frozen=True)
class NotDeployed:
    """A Draft the platform carries in n8n, a drafted workflow's or a Planner layout's, goes on
    only as the last step of its Deploy to live (ADR 0061)."""


@dataclass(frozen=True)
class DeployedVersion:
    """The version a deploy moved into the platform's n8n, and tested."""

    version: int
    n8n_version_id: str


@dataclass(frozen=True)
class NotThatVersion:
    """The version in use is not the one the deploy moved, as when a schedule saved on the Draft
    gave it a new n8n version since."""


type Moved = Lifecycle | AlreadyDeleted | TooLate | WatchlistStays | NotThatVersion


@dataclass(frozen=True)
class Recorded:
    """A pause, a resume or a put back, kept with who made it and from where, so the record
    outlives the state it changed (AGENTS.md: every agent action is logged with who asked for
    it)."""

    move: Literal["pause", "resume", "put_back"]
    by: UserId
    via: Via


async def _record(uow: UnitOfWork, use_case_id: str, recorded: Recorded) -> None:
    await uow.conn.execute(
        "INSERT INTO builder.use_case_moves (use_case_id, move, moved_by, via, moved_at)"
        " VALUES (%s, %s, %s, %s, %s)",
        (use_case_id, recorded.move, recorded.by, recorded.via, uow.now),
    )
    done = {"pause": "paused", "resume": "resumed", "put_back": "put back"}[recorded.move]
    log.info("%s %s %s via %s", recorded.by, done, use_case_id, recorded.via)


type Move = Callable[[Lifecycle, str, datetime], Moved]


def _planned(card: CardView, values: Mapping[str, str]) -> PlannedAgent:
    spec = card_spec(card)
    return PlannedAgent(
        card.card_id,
        card.name,
        tuple((item.name, values[item.name]) for item in spec.inputs if item.name in values),
        bool(write_tools_used(tools_used(spec))),
    )


NOT_TAKEN = "n8n did not take the change. Nothing changed. Try again."
NOT_SAFE_TO_TRY = "It no longer passes the safety check, so it was not tried."
CHANGED_IN_N8N = "Changed again since, in n8n, so nothing changed."
NOT_KEPT_BEFORE = "The version before isn’t kept in n8n’s form, so Undo can’t put it back."
NOT_ONE_SCHEDULE = (
    "This workflow doesn’t run on one schedule the Portal can change. Change it through a"
    " copy in n8n."
)
TURNED_OFF = (
    "It was changed outside the platform, so it was turned off. Change it with Open in n8n"
    " to run it again."
)
DELETED_IN_N8N = (
    "This workflow was deleted in n8n, so it can’t run again. Its runs and versions are kept."
)


@dataclass(frozen=True)
class InUse:
    held: Held
    draft: str
    """n8n's draft after it."""


async def _put_back_failed(uow: UnitOfWork, use_case_id: str, deploy_id: str, why: str) -> None:
    """One more round in which the version in use couldn't go back over n8n's draft. After
    `PUT_BACK_TRIES` the deploy is left for good, said once in the log (the Fable review of D5,
    m7)."""
    row = await (
        await uow.conn.execute(
            "INSERT INTO builder.put_back_tries (deploy_id, tries, last_why)"
            " VALUES (%(deploy)s, 1, %(why)s) ON CONFLICT (deploy_id) DO UPDATE SET"
            " tries = builder.put_back_tries.tries + 1, last_why = EXCLUDED.last_why"
            " RETURNING tries",
            {"deploy": deploy_id, "why": why},
        )
    ).fetchone()
    if row is not None and row["tries"] >= PUT_BACK_TRIES:
        await uow.conn.execute(
            "UPDATE builder.put_back_tries SET left_at = %s WHERE deploy_id = %s",
            (uow.now, deploy_id),
        )
        log.warning(
            "gave up putting the version in use of %s back as n8n's draft after deploy %s,"
            " tried %s times: %s",
            use_case_id,
            deploy_id,
            row["tries"],
            why,
        )


class Builder:
    def __init__(
        self,
        db: Database,
        runs: RunStarter,
        watchlist: Watchlist,
        public_base_url: str,
        planner: CardPlanner | None = None,
        schedules: ScheduleBook | None = None,
        history: RunHistory | None = None,
        n8n: N8nDrafts | None = None,
        github: GitHubReads | None = None,
        writes: Sequence[WriteEntry] = (),
        requests: OpenRequests | None = None,
        open_runs: OpenRuns | None = None,
        time_zone: ZoneInfo = TEAM_TIME_ZONE,
        keys: MadeKeys | None = None,
        simulations: UseCaseSimulations | None = None,
        tell: TellReachNow = NO_TELL_FLOW,
        reads: Mapping[str, SourceReads] | None = None,
        systems: Systems | None = None,
        addresses: PlatformAddresses | None = None,
        places: Places | None = None,
    ) -> None:
        self._db = db
        self._places = places
        """What the team's keys reach, for the checks before a version goes live. None runs none."""
        self._tell = tell
        """Whether the team's Tell flow is set, read when a report is drawn. Until it is, no
        report says a Tell tells the team."""
        self.simulations = simulations or UseCaseSimulations(db, Simulations(db, None))
        """Each version the safety checker grades is tried on practice systems (ADR 0054)."""
        self._zone = time_zone.key
        """The team time zone: a new schedule's, and the one every workflow runs on."""
        self._runs = runs
        self._watchlist = watchlist
        self._cards = CardLibrary(db)
        self._schedules = schedules or ScheduleBook(db)
        self._drafts = Drafts(db)
        self._planner = planner or NoPlanner()
        self._history = history
        self._deploys_needing: DeploysNeeding | None = None
        self._n8n = n8n
        self.public_base_url = public_base_url
        self.facts = BuilderWorkflowFacts(db, self, github, writes, keys, reads, systems, addresses)
        self._systems = systems
        """What node calls ask of the builder, and what a draft is graded against."""
        self._jira_projects = frozenset(
            place.id for entry in writes if entry.connector == "jira" for place in entry.places
        )
        """The Jira projects the team's writes may land in, which the Planner reads in any case."""
        self._requests = requests
        self._when_deleted: list[Callable[[str, UserId], Awaitable[None]]] = []
        self._when_draft_changed: list[Callable[[str], Awaitable[None]]] = []
        self._way_back: WayBack | None = None
        self._going_back: GoingBack | None = None
        self._draft_tests: DraftTests | None = None
        self.sweep = (
            None
            if n8n is None
            else VersionsSweep(
                db,
                n8n,
                self.facts,
                requests,
                self._zone,
                simulations=self.simulations,
                systems=systems,
            )
        )
        """The versions sweep, for a platform that lays workflows out in n8n."""
        self._open_runs = open_runs
        self.moves = (
            None
            if n8n is None or open_runs is None
            else Moves(
                db,
                n8n,
                open_runs,
                self._schedules,
                self._laid_out_again,
                self.facts.known,
                self._zone,
                watchlist,
                simulations=self.simulations,
                why_not_live=self.why_not_live,
                writes_of=self.writes_of,
            )
        )
        """The moves off the shared run workflow, and Restore to n8n (ENGINE-PLAN 2.6, E10)."""

    async def list_use_cases(self, viewer: Principal | None = None) -> UseCaseList:
        """Team-wide by design: one team, two roles, and Approvers need the context.
        Per-team scoping comes with Entra ID, if more teams join."""
        async with self._db.connection("builder") as conn:
            cursor = await conn.execute(
                _CURRENT_VERSION
                + " WHERE u.deleted_at IS NULL ORDER BY u.created_at DESC, u.use_case_id DESC"
            )
            rows = await cursor.fetchall()
        schedules = {saved.use_case_id: saved for saved in await self._schedules.all()}
        return UseCaseList(use_cases=await self._views(rows, schedules, viewer))

    async def release_check_for(self, repository: str, project: str) -> tuple[str, str] | None:
        """Find a related current Version checker without loading runs or matching by name."""
        async with self._db.connection("builder") as conn:
            match = await (
                await conn.execute(
                    """
                    SELECT u.use_case_id, v.name
                    FROM builder.use_cases u
                    JOIN builder.use_case_versions v
                      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
                    JOIN builder.use_case_cards c
                      ON c.use_case_id = u.use_case_id AND c.version = u.current_version
                    WHERE u.deleted_at IS NULL AND c.card_id = %s
                      AND lower(c.values ->> %s::text) = lower(%s)
                      AND c.values ->> %s::text = %s
                    ORDER BY u.draft, u.created_at DESC, u.use_case_id
                    LIMIT 1
                    """,
                    (VERSION_CHECKER_ID, REPO_INPUT, repository, PROJECT_INPUT, project),
                )
            ).fetchone()
        return (match["use_case_id"], match["name"]) if match else None

    async def names_in_use(self) -> list[str]:
        """Every name a new workflow's set-up keeps clear of."""
        async with self._db.connection("builder") as conn:
            return await names_in_use(conn, "")

    async def get_use_case(
        self, use_case_id: str, viewer: Principal | None = None, *, runs: bool = True
    ) -> UseCaseView | None:
        """None for a deleted use case too: it has left the list until it is restored. With
        `runs` False the view holds no last run and nothing that needs you, and reads no run: a
        read made to work something else out, such as a run spec, which a retry check makes for
        a stopped run, must not read the runs again, or each read checks the runs that asked."""
        async with self._db.connection("builder") as conn:
            cursor = await conn.execute(
                _CURRENT_VERSION + " WHERE u.use_case_id = %s AND u.deleted_at IS NULL",
                (use_case_id,),
            )
            row = await cursor.fetchone()
        if row is None:
            return None
        saved = await self._schedules.get(UseCaseId(use_case_id))
        schedules = {} if saved is None else {saved.use_case_id: saved}
        view = (await self._views([row], schedules, viewer, runs=runs, said=runs))[0]
        if view.state == "draft" and runs:
            refused = await self.test_run_refused(use_case_id)
            passed = (
                None if self._draft_tests is None else await self._draft_tests.passed(use_case_id)
            )
            return view.model_copy(update={"test_run_refused": refused, "test_run_passed": passed})
        if view.state != "changed_outside":
            return view
        off = await self._deployed_without_approver(use_case_id, view.version)
        return view.model_copy(update={"deployed_without_approver": off})

    async def _deployed_without_approver(self, use_case_id: str, version: int) -> bool:
        """Whether the version Put back writes went live with nobody asked: approval was off, or it
        only reads and reports (ADR 0070)."""
        async with self._db.connection("builder") as conn:
            source = standing_source(await versions_of(conn, use_case_id), version)
            if source is None:
                return False
            row = await (
                await conn.execute(
                    "SELECT approval FROM builder.deploys"
                    " WHERE use_case_id = %s AND version = %s AND state = 'on'",
                    (use_case_id, source),
                )
            ).fetchone()
        return row is not None and row["approval"] in ("off", "not_needed")

    def reads_deploys_needing(self, needing: DeploysNeeding) -> None:
        """Why a workflow's Deploy to live is in a person's Needs you, bound once Home is built."""
        self._deploys_needing = needing

    async def _views(
        self,
        rows: Sequence[Mapping[str, Any]],
        schedules: Mapping[UseCaseId, SavedSchedule],
        viewer: Principal | None,
        *,
        runs: bool = True,
        said: bool = False,
    ) -> list[UseCaseView]:
        """With `said`, each view says what it does (`in_short`), which only a workflow's own read
        shows, as each costs a report."""
        agent_cases = [
            (row["use_case_id"], row["version"])
            for row in rows
            if row["template"] == AGENT_CARDS.key
        ]
        agents = await self._cards.agents_of(agent_cases)
        newest = (
            {}
            if self._history is None or not runs
            else await self._history.newest_runs(
                [UseCaseId(row["use_case_id"]) for row in rows], viewer
            )
        )
        now = self._db.clock()
        moving = await self._moving(rows)
        renewed = await self._keys_renewed(rows)
        unrecorded = await self._never_deployed(rows)
        turned_off = await self._turned_off(rows)
        async with self._db.connection("builder") as conn:
            live = await how_live(conn, [row["use_case_id"] for row in rows])
            repos_moved = await repositories_moved(conn, [row["use_case_id"] for row in rows])
            checked = await live_check_rows(conn, [row["use_case_id"] for row in rows])
            drafts = [row["use_case_id"] for row in rows if row["draft"]]
            drafted = await _set_up_from(conn, drafts)
            waiting = await waiting_for_an_approver(conn, drafts)
            renaming = await _renaming(conn, [row["use_case_id"] for row in rows])
            told = await self._in_short(conn, rows) if said else {}
        views = [
            _view(
                row,
                agents.get((row["use_case_id"], row["version"]), []),
                schedules.get(row["use_case_id"]),
                last_run_view(gist) if (gist := newest.get(row["use_case_id"])) else None,
                now,
                self._zone,
                row["use_case_id"] in moving,
                renewed.get(row["use_case_id"], []),
                row["use_case_id"] in unrecorded,
                live.get(row["use_case_id"]),
                turned_off.get(row["use_case_id"]),
                drafted.get(row["use_case_id"]),
                row["use_case_id"] in waiting,
                repos_moved.get(row["use_case_id"], []),
                checked.get(row["use_case_id"]),
                renaming.get(row["use_case_id"]),
            )
            for row in rows
        ]
        views = [
            view.model_copy(update={"in_short": told.get(view.use_case_id, [])}) for view in views
        ]
        if runs:
            views = await self._with_missed_runs(rows, views, schedules, now)
        needing: Mapping[UseCaseId, str] = (
            {}
            if self._history is None or viewer is None or not runs
            else await self._history.needing_you(viewer, stops_wait_in(views))
        )
        operator = viewer is not None and Role.OPERATOR in viewer.roles
        deploys_needing: Mapping[str, Literal["approval", "unanswered"]] = (
            await self._deploys_needing(viewer)
            if self._deploys_needing is not None and viewer is not None
            else {}
        )
        return [
            view.model_copy(
                update={
                    "needs_you": needing.get(UseCaseId(view.use_case_id))
                    or deploys_needing.get(view.use_case_id)
                    or ("fix" if fix_of(view, operator) else None)
                }
            )
            for view in views
        ]

    async def _in_short(
        self, conn: Connection, rows: Sequence[Mapping[str, Any]]
    ) -> dict[str, list[Segment]]:
        """Each workflow's version in use in short, from the report a drafted workflow's card
        says it with, so the two never differ. Left out for one whose blocks code can’t read."""
        own = [row for row in rows if _own(row) and row["document"] is not None]
        if not own:
            return {}
        library = {c.card_id: c for c in await self._cards.list(conn)}
        team = await self.todays_rules(conn)
        reports = {
            row["use_case_id"]: workflow_report(SetUp("n8n", row["document"], library), team)
            for row in own
        }
        return {uid: segments(r.in_short) for uid, r in reports.items() if r.when}

    async def _with_missed_runs(
        self,
        rows: Sequence[Mapping[str, Any]],
        views: list[UseCaseView],
        schedules: Mapping[UseCaseId, SavedSchedule],
        now: datetime,
    ) -> list[UseCaseView]:
        """Each workflow with a next run, with the runs its schedule missed (`missed_runs`). A
        held schedule starts no run, and a save that takes it over, or its owner becoming an
        Operator again, may make no new version, so its count starts again then too."""
        scheduled = {view.use_case_id for view in views if view.next_run_at is not None}
        if self._history is None or not scheduled:
            return views
        async with self._db.connection("builder") as conn:
            since = {
                row["use_case_id"]: row["on_since"]
                for row in await (await conn.execute(_ON_SINCE, (list(scheduled),))).fetchall()
            }
        starts = await self._history.scheduled_starts(
            [UseCaseId(u) for u in scheduled], now - STARTS_LOOK_BACK
        )
        found: dict[str, MissedRunsView] = {}
        for row in rows:
            use_case_id = row["use_case_id"]
            if use_case_id not in scheduled:
                continue
            saved = schedules.get(UseCaseId(use_case_id))
            on_since = since[use_case_id]
            times = missed_runs(
                row["document"],
                row["n8n_workflow_id"],
                self._zone,
                on_since if saved is None else max(on_since, saved.runs_since),
                now,
                starts.get(UseCaseId(use_case_id), []),
            )
            if times:
                found[use_case_id] = MissedRunsView(
                    count=len(times), first_at=times[0], last_at=times[-1]
                )
        return [
            view.model_copy(update={"missed_runs": found.get(view.use_case_id)}) for view in views
        ]

    async def _turned_off(self, rows: Sequence[Mapping[str, Any]]) -> Mapping[str, OffBecause]:
        """Why each workflow the platform turned off is off, as Put back and Deploy to live
        again tell it: a system the record that counts for its version in use names has another
        address or account now, or else it was changed in n8n."""
        off = [row for row in rows if _state(lifecycle_of(row)) == "changed_outside"]
        if not off:
            return {}
        held = None if self._systems is None else await self._systems.held()
        found: dict[str, OffBecause] = {}
        async with self._db.connection("builder") as conn:
            for row in off:
                digest = await _digest_of(conn, row["use_case_id"], row["version"])
                record = None if digest is None else await counted(conn, row["use_case_id"], digest)
                moved = held is not None and moved_systems(record and record.described, held)
                found[row["use_case_id"]] = "system_moved" if moved else "changed_in_n8n"
        return found

    async def _never_deployed(self, rows: Sequence[Mapping[str, Any]]) -> set[str]:
        """The workflows on or paused in an n8n workflow of their own whose version in use no
        deploy record counts for (`deploys.never_deployed`)."""
        live = [
            row["use_case_id"]
            for row in rows
            if _own(row) and _state(lifecycle_of(row)) in ("on", "paused")
        ]
        if not live:
            return set()
        async with self._db.connection("builder") as conn:
            return await never_deployed(conn, live)

    async def _keys_renewed(
        self, rows: Sequence[Mapping[str, Any]]
    ) -> Mapping[str, list[KeyRenewedView]]:
        if self._systems is None:
            return {}
        renewals = await self._systems.renewals()
        async with self._db.connection("builder") as conn:
            renewed = await keys_renewed(conn, [row["use_case_id"] for row in rows], renewals)
        return {
            use_case_id: [KeyRenewedView(system=s, by=r.by, at=r.at) for s, r in found]
            for use_case_id, found in renewed.items()
        }

    async def _moving(self, rows: Sequence[Mapping[str, Any]]) -> set[str]:
        """The workflows still on the shared run workflow only because a run has not ended."""
        if self.moves is None or self._open_runs is None:
            return set()
        shared = [row["use_case_id"] for row in rows if row["engine"] == "shared_run"]
        return {
            use_case_id
            for use_case_id in shared
            if await self._open_runs.open_run(UseCaseId(use_case_id)) is not None
        }

    async def pause_use_case(
        self, use_case_id: str, principal: Principal, via: Via = "page"
    ) -> UseCaseView | N8nNotReady | NotSafe | HeldBefore | None:
        moved = await self._move(
            use_case_id,
            lambda state, _, now: pause(state, now, principal.user_id),
            principal.user_id,
            Recorded("pause", principal.user_id, via),
        )
        return await self._after(use_case_id, principal, moved)

    async def resume_use_case(
        self, use_case_id: str, principal: Principal, via: Via = "page"
    ) -> UseCaseView | N8nNotReady | NotSafe | HeldBefore | None:
        moved = await self._move(
            use_case_id,
            lambda state, _template, _now: resume(state),
            principal.user_id,
            Recorded("resume", principal.user_id, via),
            puts_live=True,
        )
        return await self._after(use_case_id, principal, moved)

    async def turn_on_use_case(
        self, use_case_id: str, principal: Principal
    ) -> UseCaseView | N8nNotReady | NotSafe | HeldBefore | NotDeployed | None:
        """Publishes a draft's version 1 and turns it on. An own workflow reads On only once n8n
        has every trigger live (ENGINE-PLAN 2.5). Asking again changes nothing. A Draft n8n would
        carry is refused: only Deploy to live turns it on (`turn_on_deployed`, ADR 0061)."""
        async with self._db.connection("builder") as conn:
            if await _an_own_draft(conn, use_case_id):
                return NotDeployed()
        moved = await self._move(
            use_case_id,
            lambda state, _template, _now: turn_on(state),
            principal.user_id,
            puts_live=True,
        )
        return await self._after(use_case_id, principal, moved)

    async def turn_on_deployed(
        self, use_case_id: str, principal: Principal, deployed: DeployedVersion
    ) -> UseCaseView | N8nNotReady | NotSafe | HeldBefore | NotThatVersion | None:
        """Deploy to live's last step, in the name of the person who pressed: publishes the
        version the deploy moved and tested, and turns it on. When the version in use is another,
        nothing goes live. Asking again changes nothing."""
        moved = await self._move(
            use_case_id,
            lambda state, _template, _now: turn_on(state),
            principal.user_id,
            deployed=deployed,
        )
        if isinstance(moved, NotThatVersion):
            return moved
        return await self._after(use_case_id, principal, moved)

    async def turn_on_again(
        self, use_case_id: str, principal: Principal, deployed: DeployedVersion
    ) -> UseCaseView | N8nNotReady | NotSafe | HeldBefore | NotThatVersion | None:
        """Deploy to live again's last step, in the name of the person who pressed: the version
        in use, which a changed system took off, goes live again and its mark is cleared, as a
        new version clears it (`went_live`). One an Operator paused stays paused. When the
        version in use is another, nothing goes live."""
        moved = await self._move(
            use_case_id,
            lambda state, _template, _now: deployed_again(state),
            principal.user_id,
            deployed=deployed,
        )
        if isinstance(moved, NotThatVersion):
            return moved
        return await self._after(use_case_id, principal, moved)

    async def _after(
        self,
        use_case_id: str,
        principal: Principal,
        moved: Moved | N8nNotReady | NotSafe | HeldBefore | None,
    ) -> UseCaseView | N8nNotReady | NotSafe | HeldBefore | None:
        match moved:
            case None | AlreadyDeleted():
                return None
            case N8nNotReady() | NotSafe() | HeldBefore():
                return moved
            case _:
                return await self.get_use_case(use_case_id, principal)

    async def delete_use_case(
        self, use_case_id: str, principal: Principal
    ) -> UseCaseDeleted | WatchlistStays | N8nNotReady | HeldBefore | None:
        def move(state: Lifecycle, template: str, now: datetime) -> Lifecycle | WatchlistStays:
            if template == SOFTWARE_WATCHLIST.key:
                return WatchlistStays()
            return delete(state, now, principal.user_id)

        match await self._move(use_case_id, move, principal.user_id):
            case Deleted() as deleted:
                await self._removed(use_case_id)
                for hook in self._when_deleted:
                    await hook(use_case_id, principal.user_id)
                return UseCaseDeleted(
                    use_case_id=use_case_id,
                    deleted_at=deleted.at,
                    restore_until=deleted.restore_until,
                )
            case WatchlistStays() | N8nNotReady() | HeldBefore() as refused:
                return refused
            case _:
                return None

    def when_deleted(self, hook: Callable[[str, UserId], Awaitable[None]]) -> None:
        """Called after each delete, with who deleted it, as Deploy to live withdraws a Planner
        layout's waiting request."""
        self._when_deleted.append(hook)

    def when_draft_changed(self, hook: Callable[[str], Awaitable[None]]) -> None:
        """Called after a schedule is saved on a draft, as Deploy to live ends a Planner layout's
        request that waits for a version the save changed (I8)."""
        self._when_draft_changed.append(hook)

    def serve_draft_tests(self, draft_tests: DraftTests) -> None:
        """A new workflow's draft test-run again by an Operator after its deploy's test run
        failed (ADR 0061, amended 6 Dec 2026), made after the builder with Deploy to live. With
        none, an Operator's test run of a draft is refused."""
        self._draft_tests = draft_tests
        self.facts.draft_tests = draft_tests

    def serve_way_back(self, way_back: WayBack) -> None:
        """Deploy to live again, made after the builder, whose answer Put back's refusal names
        for a workflow off for a system that moved."""
        self._way_back = way_back

    def serve_going_back(self, going_back: GoingBack) -> None:
        """Deploy to live, made after the builder, which says when going back to an earlier
        version needs it (ADR 0070, section 4)."""
        self._going_back = going_back

    async def _needs_to_go_back(
        self, conn: Connection, use_case_id: str, document: Mapping[str, Any]
    ) -> Needs | None:
        """Set when Roll back can't put this version back at once. Never at once for a high-risk
        one while nothing says whether approval is on."""
        risky = high_risk(document)
        if not risky:
            return None
        if self._going_back is None:
            return Needs(TWO, "always_ask", Risk("high", risky))
        record = await counted(conn, use_case_id, run_digest(document))
        return await self._going_back.to_go_back(document, record)

    async def restore_use_case(
        self, use_case_id: str, principal: Principal
    ) -> UseCaseView | TooLate | N8nNotReady | NotSafe | HeldBefore | None:
        moved = await self._move(
            use_case_id,
            lambda state, _, now: restore(state, now),
            principal.user_id,
            puts_live=True,
        )
        match moved:
            case TooLate() | N8nNotReady() | NotSafe() | HeldBefore():
                return moved
            case None:
                return None
            case _:
                return await self.get_use_case(use_case_id, principal)

    async def save_schedule(
        self, use_case_id: str, principal: Principal, body: UseCaseScheduleIn
    ) -> UseCaseView | ScheduleOnSoftwarePage | ScheduleInN8n | ChangedSince | InN8nRefused | None:
        """The same save as the watchlist's: the caller becomes the owner, which lifts a hold.
        A new schedule publishes a new version. Saving the same one again publishes none.
        Saving is not a write to Jira or Confluence, so it needs no approval. An own workflow's
        new schedule is saved in n8n first (ENGINE-PLAN 2.5). A save made from a version that
        is no longer in use changes nothing, and neither does one made from another schedule than
        the one it has now, which a draft's version doesn't say."""
        # Read the workflow before the lock, so the lock holds one connection and no more.
        view = await self.get_use_case(use_case_id, principal)
        if view is None:
            return None
        if view.template == SOFTWARE_WATCHLIST.key:
            return ScheduleOnSoftwarePage()
        if view.made_in_n8n_by is not None:
            return ScheduleInN8n()
        after = Schedule(body.day, body.at, self._zone)
        named = "expected_schedule" in body.model_fields_set
        seen = SeenSchedule.of(body.expected_schedule) if named else None
        match await self._publish(
            use_case_id,
            principal,
            body.via,
            lambda _, __: Publish(after),
            body.expected_version,
            seen,
        ):
            case None:
                return None
            case (
                N8nNotReady()
                | DraftRefused()
                | ChangedInN8n()
                | ChangedSince()
                | HeldBefore()
                | NotCarried() as refused
            ):
                return refused
            case _:
                if view.state == "draft":
                    for hook in self._when_draft_changed:
                        try:
                            await hook(use_case_id)
                        except Exception:
                            # The save committed. A request left waiting is still refused at
                            # the yes, since its digest is no longer the version's.
                            log.exception("after a schedule saved on draft %s", use_case_id)
                return await self.get_use_case(use_case_id, principal)

    async def todays_rules(self, conn: Connection | None = None) -> Team:
        error_workflow = None if self._n8n is None else await self._n8n.error_workflow_id()
        tell = await self._tell.now()
        return Team(
            error_workflow,
            self._zone,
            await self.facts.known(conn),
            tell_flow=tell.flow,
            tell_in_practice=tell.in_practice,
        )

    async def why_not_live(
        self, document: Mapping[str, Any], conn: Connection | None = None, *, writes: WritesRead
    ) -> str | None:
        """Why a version can't go live as it is: the checks Deploy to live runs, for each other
        way a version goes live here (walk 6, M1). Read on `conn` when the caller holds one.
        Each way holds the workflow's lock here, so its writes are only looked up in `writes`,
        which it read before the lock (`writes_before`, #495)."""
        if self._places is None:
            return None
        library = {c.card_id: c for c in await self._cards.list(conn)}
        report = workflow_report(SetUp("n8n", document, library), await self.todays_rules(conn))
        return await why_not_live(self._places, document, report, writes=writes)

    async def writes_before(self, use_case_id: str, *versions: int) -> WritesRead:
        """The writes of each version a way to live may put live, the version in use and any it
        names, asked about before the way takes a connection or the workflow's lock (ADR 0067,
        section 7, and #495). A draft, or a workflow not on its own n8n workflow, goes live only
        through Deploy to live, so nothing is asked."""
        if self._places is None:
            return NOTHING_READ
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(_MAY_GO_LIVE, (use_case_id, list(versions)))
            ).fetchall()
        return await self.writes_of([row["document"] for row in rows])

    async def writes_of(self, documents: Sequence[Mapping[str, Any]]) -> WritesRead:
        """The writes of these versions, asked about now: only where no connection is held."""
        return await read_writes(self._places, documents)

    async def list_versions(self, use_case_id: str) -> VersionList | None:
        async with self._db.connection("builder") as conn:
            row = await (await conn.execute(_USE_CASE_ROW, (use_case_id,))).fetchone()
            if row is None:
                return None
            state = lifecycle_of(row)
            if not isinstance(state, Draft | On | Paused | ChangedOutside):
                return None
            versions = await versions_of(conn, use_case_id)
            needs: dict[int, Needs] = {}
            for version in versions[1:] if not isinstance(state, Draft) else ():
                if version.held is None:
                    continue
                found = await self._needs_to_go_back(conn, use_case_id, version.held.document)
                if found is not None:
                    needs[version.number] = found
        # A draft runs nothing until Deploy to live puts it live, so none of its versions is in
        # use. Its versions are listed all the same, so an edit kept as one shows (walk, I1).
        running = None if isinstance(state, Draft) else row["current_version"]
        befores = [*versions[1:], None]
        return VersionList(
            versions=[
                version_view(version, running, before).model_copy(
                    update={"needs": needs_view(needs[version.number])}
                    if version.number in needs
                    else {}
                )
                for version, before in zip(versions, befores, strict=True)
            ]
        )

    async def undo_version(
        self, use_case_id: str, version: int, principal: Principal, body: UndoIn
    ) -> (
        UseCaseView
        | NoSuchVersion
        | NotAScheduleChange
        | ChangedSince
        | NotApproved
        | InN8nRefused
        | None
    ):
        """Publishes the schedule of the version before `version` again, as a new version.
        Asking again once it is undone answers the same."""
        match await self._publish(
            use_case_id, principal, body.via, lambda vs, set_up: undo(vs, version, set_up)
        ):
            case None:
                return None
            case Publish() | AlreadyUndone():
                return await self.get_use_case(use_case_id, principal)
            case refused:
                return refused

    async def _publish(
        self,
        use_case_id: str,
        principal: Principal,
        via: Via,
        decide: Callable[[Sequence[Version], bool], Undo],
        expected: int | None = None,
        seen: SeenSchedule | None = None,
    ) -> Undo | InN8nRefused | None:
        """Publishes what `decide` makes of the versions, and saves its schedule. The builder
        cannot write orchestration's schedules, so the schedule is saved in its own transaction,
        before the version's commits. A save that fails leaves no version naming it. A new
        version keeps whose work each of its parts is (`settle`): a new time is its saver's
        alone. Saving the time that runs now takes it over, so its saver and whoever owned it
        join its authors in the version in use (`join_when`), once nothing refuses the save, in a
        transaction of their own that commits before the schedule saves (ADR 0061, amended for
        I28). A join whose save is then lost only refuses more.

        If the version's commit is lost after the schedule saved, the schedule runs on with no
        version naming it until the change is made again. Whether anything changed is judged
        against the schedule the newest version recorded, so that retry publishes the missing
        version. Version 1 and the watchlist's versions record no schedule, so against them it
        is judged on the live schedule, and the first change after version 1 stays without a
        version if its commit is lost. An own workflow's is judged on the Schedule Trigger of
        the version in use, and whatever it writes to n8n is published, so no schedule left
        from its draft hides a change (I9). A draft has published no version, so a change to
        it saves its schedule and publishes none.

        An own workflow's new schedule changes only its Schedule Trigger's rule in the version
        in use, and Undo puts back the version before as it was, so neither drops a step an
        Approver approved (ADR 0058, point 4). The result is graded and written to n8n under the
        version compare before anything here: live when it is on, as a draft else. Each version
        keeps what n8n holds of it, so what runs is what was checked. Its writes are asked about
        before the lock (#495)."""
        writes = await self.writes_before(use_case_id)
        async with self._db.transaction("builder") as uow:
            # A delete holds this lock alone, so it waits until the schedule is stored, and a
            # delete that came first is seen here. The row lock puts changes in turn.
            await hold_workflow(uow.conn, use_case_id, alone=False)
            row = await (
                await uow.conn.execute(_USE_CASE_ROW + " FOR UPDATE", (use_case_id,))
            ).fetchone()
            if row is None:
                return None
            state = lifecycle_of(row)
            if not isinstance(state, Draft | On | Paused | ChangedOutside):
                return None
            if expected is not None and row["current_version"] != expected:
                return ChangedSince()
            if seen is not None and seen != await self._schedule_now(uow.conn, use_case_id, row):
                return ChangedSince()
            draft = isinstance(state, Draft)
            versions = [] if draft else await versions_of(uow.conn, use_case_id)
            decided = decide(versions, _set_up_approved(row))
            source: Deploy | None = None
            error_workflow: str | None = None
            if not isinstance(decided, Publish):
                return decided
            owned = await self._schedules.get(UseCaseId(use_case_id))
            in_use_after = row["current_version"]
            relaid_draft = False
            in_n8n_now = _own(row) and (
                not draft or await _held_in_n8n(uow.conn, use_case_id, row["current_version"])
            )
            if draft and row["engine"] == "own" and not in_n8n_now and decided.after is not None:
                relaid_draft = await self._scheduled_draft(
                    uow, use_case_id, row, decided.after, principal.user_id
                )
                if isinstance(relaid_draft, N8nNotReady):
                    return relaid_draft
            in_n8n = None
            if in_n8n_now and (held := await held_before(uow.conn, use_case_id)) is not None:
                return held
            if in_n8n_now:
                version = row["current_version"]
                current = await (await uow.conn.execute(_IN_N8N, (use_case_id, version))).fetchone()
                assert current is not None
                row = {**row, **current}
                target = await self._rescheduled(use_case_id, row, versions, decided)
                if isinstance(target, N8nNotReady):
                    return target
                if draft:
                    pass
                elif decided.undid is not None:
                    if await counted(uow.conn, use_case_id, run_digest(target)) is None:
                        return NotApproved()
                    if (refused := await self.why_not_live(target, writes=writes)) is not None:
                        return HeldBefore(refused)
                elif target != row["document"]:
                    if (refused := await self.why_not_live(target, writes=writes)) is not None:
                        return HeldBefore(refused)
                    assert self._n8n is not None
                    if (error_workflow := await self._n8n.error_workflow_id()) is None:
                        return N8nNotReady(NO_ERROR_WORKFLOW)
                    carried = await carry_from(
                        uow.conn,
                        "save_schedule",
                        use_case_id,
                        row["document"],
                        target,
                        error_workflow,
                    )
                    if isinstance(carried, NotCarried):
                        return carried
                    source = carried
                in_n8n = await self._schedule_in_n8n(row, target, is_on(state))
                if isinstance(in_n8n, N8nNotReady | DraftRefused | ChangedInN8n | HeldBefore):
                    return in_n8n
            takeover = (
                None
                if owned is None or decided.after is None or owned.schedule != decided.after
                else (owned.owner, principal.user_id)
            )
            if takeover is not None:
                if relaid_draft:
                    # This step changed the version's row and holds it.
                    await join_when(uow.conn, use_case_id, row["current_version"], takeover)
                else:
                    await join_first(self._db, use_case_id, row["current_version"], takeover)
            if draft and in_n8n is not None:
                authors = with_author(authors_from(row["also"]), principal.user_id)
                was = await kept_version(uow.conn, use_case_id, row["current_version"])
                await _store_in_n8n(uow, use_case_id, row["current_version"], in_n8n, authors)
                if was is not None:
                    await settle(
                        uow.conn,
                        use_case_id,
                        row["current_version"],
                        was,
                        [principal.user_id],
                        draft=True,
                    )
            if not draft:
                recorded = versions[0].change
                if _own(row):
                    # An own workflow runs on the Schedule Trigger of the version in use, so a
                    # save is judged against that, never a schedule left from its draft (I9).
                    before = schedule_of(row["document"], self._zone)
                elif recorded is None:
                    saved = await self._schedules.get(UseCaseId(use_case_id))
                    before = None if saved is None else saved.schedule
                else:
                    before = recorded.after
                # What was just written to n8n is always a version, so the sweep never takes
                # the platform's own write for a change made outside it.
                if decided.after != before or decided.undid is not None or in_n8n is not None:
                    change = ScheduleChange(
                        principal.user_id, via, before, decided.after, decided.undid
                    )
                    newest = row["current_version"]
                    await publish(uow, use_case_id, newest, change)
                    if _own(row):
                        await _carry_n8n(uow, use_case_id, newest)
                    in_use_after = newest + 1
                    if in_n8n is not None:
                        authors = authors_of(versions[0])
                        if not is_on(state):
                            # Nobody puts it live now, so no publisher names whoever saved it.
                            authors = with_author(authors, principal.user_id)
                        await _store_in_n8n(uow, use_case_id, newest + 1, in_n8n, authors)
                        await settle(uow.conn, use_case_id, newest + 1, newest, [principal.user_id])
                        if source is not None and error_workflow is not None:
                            carrying = Carrying(
                                "save_schedule",
                                use_case_id,
                                newest + 1,
                                row["n8n_workflow_id"],
                                in_n8n.version_id,
                                in_n8n.document,
                                principal.user_id,
                                error_workflow,
                            )
                            await carry(uow, carrying, source, row["document"])
                        if is_on(state):
                            await _mark_published(uow, use_case_id, newest + 1, principal.user_id)
            if decided.after is None:
                await self._schedules.delete(UseCaseId(use_case_id))
            else:
                if takeover is not None and in_use_after != row["current_version"]:
                    await join_when(uow.conn, use_case_id, in_use_after, takeover)
                await self._schedules.save(UseCaseId(use_case_id), decided.after, principal)
            # Laid out again and graded, so its new version is tried (ADR 0054).
            claimed = (
                None
                if in_n8n is None and not relaid_draft
                else await self.simulations.claim(uow.conn, use_case_id, uow.now)
            )
        await self.simulations.start(claimed)
        return decided

    async def rollback_version(
        self, use_case_id: str, version: int, principal: Principal, body: RepublishIn
    ) -> Republished | None:
        """Puts version `version` back in use as a new version, under the version compare
        (ENGINE-PLAN 2.5). Only a version an Approver approved, and that passes the safety check
        now, is put back (ADR 0058, point 4)."""

        def back_to(
            versions: Sequence[Version], set_up_approved: bool
        ) -> tuple[Version, Held] | NoSuchVersion | NotApproved:
            target = next((v for v in versions if v.number == version), None)
            if target is None or target.held is None:
                return NoSuchVersion()
            if not approved(versions, version, set_up_approved):
                return NotApproved()
            return target, target.held

        return await self._republish(
            use_case_id,
            principal,
            body,
            version,
            back_to,
            lambda v: v.made is not None and v.made.back_to == version,
            lambda by: Made("rolled_back", by, body.via, version),
        )

    async def _republish(
        self,
        use_case_id: str,
        principal: Principal,
        body: RepublishIn,
        named: int,
        pick: Callable[
            [Sequence[Version], bool], tuple[Version, Held] | NoSuchVersion | NotApproved
        ],
        done_already: Callable[[Version], bool],
        made: Callable[[UserId], Made],
    ) -> Republished | None:
        """Puts a workflow in use as a new version: one n8n still holds, published as it is, or
        the one the platform kept, written over the draft. Both under the version compare, and
        only when it grades safe against what the editor's lists hold now. Its source's
        publisher is kept with it, because its runs are their work too (ADR 0026). Asked again
        once done, it answers the same.

        A roll back puts back only a version that is deployed, whose record then makes it
        deployed again. The writes of the version it names are asked about before the lock
        (#495)."""
        claimed: Claimed | None = None
        writes = await self.writes_before(use_case_id, named)
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, use_case_id, alone=True)
            row = await (
                await uow.conn.execute(_USE_CASE_ROW + " FOR UPDATE", (use_case_id,))
            ).fetchone()
            if row is None or not _own(row):
                return None
            state = lifecycle_of(row)
            if not isinstance(state, On | Paused | ChangedOutside):
                return None
            if row["deleted_in_n8n_at"] is not None:
                return DeletedInN8n()
            if (held := await held_before(uow.conn, use_case_id)) is not None:
                return held
            versions = await versions_of(uow.conn, use_case_id)
            current = versions[0]
            picked = pick(versions, _set_up_approved(row))
            if isinstance(picked, NoSuchVersion | NotApproved):
                return picked
            source, held = picked
            stale = body.in_use is not None and body.in_use != current.number
            if stale and not done_already(current):
                return InUseChanged()
            if not stale and held != current.held:
                if await counted(uow.conn, use_case_id, run_digest(held.document)) is None:
                    return NotApproved()
                if await self._needs_to_go_back(uow.conn, use_case_id, held.document) is not None:
                    return NeedsDeployToLive()
                if (refused := await self.why_not_live(held.document, writes=writes)) is not None:
                    return HeldBefore(refused)
                live = is_on(state)
                put = await self._put_in_use(use_case_id, row, current, source, held, live)
                if not isinstance(put, InUse):
                    return put
                added = await add_version(
                    uow,
                    use_case_id,
                    current.number,
                    source.number,
                    put.held,
                    made(principal.user_id),
                    Publication(principal.user_id, "portal") if live else None,
                    authors_of(source),
                    put.draft,
                )
                # Its authors are the older version's, and whoever owned a part of the same
                # value since, so nobody whose work it is drops out (I28).
                await settle(uow.conn, use_case_id, added, source.number, ())
                claimed = await self.simulations.claim(uow.conn, use_case_id, uow.now)
        await self.simulations.start(claimed)
        return await self.get_use_case(use_case_id, principal)

    async def put_back_approved(
        self, use_case_id: str, principal: Principal, via: Via = "page"
    ) -> UseCaseView | PutBackRefused | None:
        """Put back the approved version (ADR 0058, as amended 3 Dec 2026), point 4's roll back
        to the version that went live. On a workflow the drift check turned off because it was
        changed outside the platform, n8n runs the version in use again, the one deployed to
        live, whether an Approver approved it or approval was off (ADR 0061), as the platform
        kept it, written over whatever n8n holds now, since nobody may change it there, and read
        back by its run digest. The mark clears, and the workflow is as it was before it was
        changed outside: on, or paused if an Operator had paused it. It makes no new version and
        needs no sandbox n8n. A version in use that never went live through the platform, such
        as one kept from n8n's editor before the drift check, is never put back. Asked again once
        done, it answers the same."""
        if self._n8n is None:
            return N8nNotReady(not_set_up(NOT_CONNECTED))
        writes = await self.writes_before(use_case_id)
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, use_case_id, alone=True)
            row = await (
                await uow.conn.execute(_USE_CASE_ROW + " FOR UPDATE", (use_case_id,))
            ).fetchone()
            if row is None or not _own(row):
                return None
            state = lifecycle_of(row)
            if isinstance(state, Deleted):
                return None
            if isinstance(state, ChangedOutside):
                refused = await self._put_back(
                    uow, use_case_id, row, state, principal.user_id, via, writes
                )
                if refused is not None:
                    return refused
            elif not await _put_back_last(uow, use_case_id):
                return NotChangedOutside()
        return await self.get_use_case(use_case_id, principal)

    async def _put_back(
        self,
        uow: UnitOfWork,
        use_case_id: str,
        row: Mapping[str, Any],
        state: ChangedOutside,
        by: UserId,
        via: Via,
        writes: WritesRead,
    ) -> PutBackRefused | None:
        if row["deleted_in_n8n_at"] is not None:
            return DeletedInN8n()
        if (held := await held_before(uow.conn, use_case_id)) is not None:
            return held
        versions = await versions_of(uow.conn, use_case_id)
        current = versions[0]
        if not approved(versions, current.number, _set_up_approved(row)):
            return NotApproved()
        kept = current.held
        if kept is None or not isinstance(kept.document.get("nodes"), list):
            return NoApprovedRecord()
        rules = await self.todays_rules()
        graded = grade(kept.document, rules.error_workflow, rules.time_zone, rules.known)
        if graded.grade != "can_run":
            return NotSafeToPublish(tuple(f.text for f in graded.stops))
        recorded = await _digest_of(uow.conn, use_case_id, current.number)
        digest = recorded or run_digest(kept.document)
        record = await counted(uow.conn, use_case_id, digest)
        if record is None:
            return NotApproved()
        if self._systems is not None and (
            moved := moved_words(record.described, await self._systems.held())
        ):
            # Put back writes the same version, whose record names the old address or account,
            # so its runs would stop at their first call. Only Deploy to live records the new.
            return HeldBefore(await self._after_moved(use_case_id, moved, writes))
        if (refused := await self.why_not_live(kept.document, writes=writes)) is not None:
            return HeldBefore(refused)
        after = went_live(state)
        live = is_on(after)
        workflow_id = row["n8n_workflow_id"]
        try:
            put = await self._write_approved(workflow_id, kept, live)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("n8n did not take the approved version of %s: %s", use_case_id, error)
            await self._take_off(workflow_id)
            return N8nNotReady(NOT_PUT_BACK)
        if put is None:
            return DeletedInN8n()
        if isinstance(put, ChangedInN8n):
            return put
        if run_digest(put.document) != digest:
            log.error("n8n did not keep the approved version of %s as written", use_case_id)
            await self._take_off(workflow_id)
            return N8nNotReady(NOT_AS_APPROVED)
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET n8n_version_id = %s, digest = %s"
            " WHERE use_case_id = %s AND version = %s",
            (put.version_id, digest, use_case_id, current.number),
        )
        columns = to_columns(after)
        await uow.conn.execute(
            "UPDATE builder.use_cases SET paused_at = %s, paused_by = %s,"
            " changed_outside_at = NULL, changed_outside = NULL, n8n_draft_id = %s"
            " WHERE use_case_id = %s",
            (columns.paused_at, columns.paused_by, put.draft, use_case_id),
        )
        if live:
            await _mark_published(uow, use_case_id, current.number, by)
        await _record(uow, use_case_id, Recorded("put_back", by, via))
        return None

    async def _after_moved(self, use_case_id: str, moved: str, writes: WritesRead) -> str:
        """Why Put back can't, for a workflow off for a system that moved: what moved, then the
        step Deploy to live again's answer leaves (`WayBack`), so Put back never names a step
        that answer refuses, as Deploy to live again itself while a check refuses it."""
        way_back = self._way_back
        step = None if way_back is None else await way_back.way_back(use_case_id, writes)
        return moved if step is None else f"{moved} {step}"

    async def _write_approved(
        self, workflow_id: str, kept: Held, live: bool
    ) -> PutBack | ChangedInN8n | None:
        """Over whatever n8n holds now, live when `live`. A workflow that stays paused is taken off
        first, so nothing someone published since runs. None when n8n no longer has it."""
        assert self._n8n is not None
        now = await self._n8n.look(workflow_id)
        if now is not None and not live and now.active_version_id is not None:
            await self._n8n.go_off(workflow_id)
            now = await self._n8n.look(workflow_id)
        if now is None:
            return None
        expected = Expected(now.version_id, now.active_version_id)
        return await self._n8n.put_back(
            workflow_id, expected, kept.document, live, held=kept.version_id
        )

    async def _put_in_use(
        self,
        use_case_id: str,
        row: Mapping[str, Any],
        current: Version,
        source: Version,
        held: Held,
        live: bool,
    ) -> InUse | NotSafeToPublish | InN8nRefused:
        """In n8n, under the version compare: live when the workflow is on, else ready to publish
        when it is resumed. n8n's live version and draft must be the ones the platform saw."""
        assert self._n8n is not None and current.held is not None
        rules = await self.todays_rules()
        graded = grade(held.document, rules.error_workflow, rules.time_zone, rules.known)
        if graded.grade != "can_run":
            return NotSafeToPublish(tuple(f.text for f in graded.stops))
        workflow_id = row["n8n_workflow_id"]
        in_use = current.held.version_id
        expected = Expected(row["n8n_draft_id"] or in_use, in_use if live else None)
        kept = held.version_id if held == source.held else None
        try:
            put = await self._n8n.put_back(workflow_id, expected, held.document, live, held=kept)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("n8n did not put %s in use: %s", use_case_id, error)
            if live:
                await put_back(self._n8n, workflow_id, in_use)
            return N8nNotReady(NOT_TAKEN)
        if isinstance(put, ChangedInN8n):
            return put
        return InUse(Held(put.version_id, put.document, "can_run"), put.draft)

    async def _bring_back(
        self, uow: UnitOfWork, use_case_id: str, row: Mapping[str, Any]
    ) -> Mapping[str, Any] | N8nNotReady:
        """A deleted workflow was removed from n8n (D7), or deleted there, so restoring it saves
        the version in use again as a new n8n workflow, from the workflow the platform kept for
        it. n8n has it again, so it is no longer marked deleted in n8n. The sweep never looked at
        it while it was deleted, so its digests are worked out again here."""
        assert self._n8n is not None
        try:
            if await self._n8n.look(row["n8n_workflow_id"]) is not None:
                return row
            saved = await self._n8n.save_draft(row["document"])
        except (N8nError, httpx.HTTPError) as error:
            log.warning("n8n did not take %s back: %s", use_case_id, error)
            return N8nNotReady(NOT_TAKEN)
        await digest_again(uow.conn, use_case_id)
        await uow.conn.execute(
            "UPDATE builder.use_cases SET n8n_workflow_id = %s, n8n_draft_id = %s,"
            " deleted_in_n8n_at = NULL WHERE use_case_id = %s",
            (saved.workflow_id, saved.version_id, use_case_id),
        )
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET n8n_version_id = %s, document = %s, digest = %s,"
            " digests_before = '{}' WHERE use_case_id = %s AND version = %s",
            (
                saved.version_id,
                json(saved.document),
                run_digest(saved.document),
                use_case_id,
                row["current_version"],
            ),
        )
        return {
            **row,
            "n8n_workflow_id": saved.workflow_id,
            "n8n_version_id": saved.version_id,
            "document": saved.document,
            "deleted_in_n8n_at": None,
        }

    async def _removed(self, use_case_id: str) -> None:
        """After a delete (D7): the open request ends cancelled and its Approvers are told, then
        n8n archives the workflow and deletes it with its executions. Deleting again tries each
        step again. A run of a deleted workflow never asks or writes, whatever n8n does."""
        async with self._db.connection("builder") as conn:
            row = await (await conn.execute(_USE_CASE_ROW, (use_case_id,))).fetchone()
        if row is None or not _own(row):
            return
        if self._requests is not None:
            try:
                await self._requests.cancel_for_deleted(UseCaseId(use_case_id))
            except Exception:
                log.exception("could not cancel the open request of deleted %s", use_case_id)
        if self._n8n is None or row["deleted_in_n8n_at"] is not None:
            return
        try:
            await self._n8n.remove_for_good(row["n8n_workflow_id"])
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not remove deleted %s from n8n: %s", use_case_id, error)

    async def sweep_now(self, use_case_id: str | None) -> SweepOut:
        if self.sweep is None:
            return SweepOut(found=0)
        found = await self.sweep.asked(use_case_id)
        return SweepOut(found=len(found))

    async def _move(
        self,
        use_case_id: str,
        move: Move,
        by: UserId,
        recorded: Recorded | None = None,
        deployed: DeployedVersion | None = None,
        *,
        puts_live: bool = False,
    ) -> Moved | N8nNotReady | NotSafe | HeldBefore | None:
        """An own workflow's n8n state follows the move before it is recorded: on is published
        with every trigger live, anything else is off. The lock is held across n8n's answer, so
        moves of one workflow never cross there either. With `deployed`, the version in use must
        be that one, read under the same lock.

        A move that `puts_live` the version in use without a deploy, as Resume and Restore do,
        asks about its writes before it takes the lock (#495). Any other move takes it off, or
        puts live what Deploy to live checked, so it asks nothing and stays instant. A move then
        waits its turn before it takes a connection, and reads only on that one while it holds
        the lock. Under the DAST scan, moves waiting for the lock held every connection, while
        the move that held it waited for one more, and the pool ran out (#495)."""
        writes = await self.writes_before(use_case_id) if puts_live else NOTHING_READ
        async with self._db.holding("builder", use_case_id) as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT u.paused_at, u.paused_by, u.deleted_at, u.deleted_by, u.draft,"
                    " u.changed_outside_at, u.changed_outside, u.engine, u.n8n_workflow_id,"
                    " u.current_version, u.deleted_in_n8n_at, v.template, v.n8n_version_id,"
                    " v.grade, v.document"
                    " FROM builder.use_cases u JOIN builder.use_case_versions v"
                    " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
                    " WHERE u.use_case_id = %s FOR UPDATE OF u",
                    (use_case_id,),
                )
            ).fetchone()
            if row is None:
                return None
            if deployed is not None and (row["current_version"], row["n8n_version_id"]) != (
                deployed.version,
                deployed.n8n_version_id,
            ):
                return NotThatVersion()
            before = lifecycle_of(row)
            after = move(before, row["template"], uow.now)
            if (
                isinstance(after, Draft | On | Paused | ChangedOutside | Deleted)
                and after != before
            ):
                if (
                    not only_stops(before, after)
                    and (held := await held_before(uow.conn, use_case_id)) is not None
                ):
                    return held
                if (
                    _own(row)
                    and deployed is None
                    and is_on(after)
                    and not is_on(before)
                    and (
                        refused := await self.why_not_live(row["document"], uow.conn, writes=writes)
                    )
                    is not None
                ):
                    # Deploy to live's own turn on ran them at its press.
                    return HeldBefore(refused)
                # A draft edited in the sandbox since n8n held it goes back only by its own
                # Deploy to live (ADR 0058, amended 9 Dec 2026).
                held_there = row["n8n_version_id"] is not None or not isinstance(after, Draft)
                if (
                    _own(row)
                    and held_there
                    and isinstance(before, Deleted)
                    and not isinstance(after, Deleted)
                ):
                    back = await self._bring_back(uow, use_case_id, row)
                    if isinstance(back, N8nNotReady):
                        return back
                    row = back
                if _own(row) and is_on(after) != is_on(before):
                    if (refused := await self._follow_in_n8n(row, after, uow.conn)) is not None:
                        return refused
                    if is_on(after):
                        await _mark_published(uow, use_case_id, row["current_version"], by)
                columns = to_columns(after)
                await uow.conn.execute(
                    "UPDATE builder.use_cases SET paused_at = %s, paused_by = %s,"
                    " deleted_at = %s, deleted_by = %s, draft = %s, changed_outside_at = %s,"
                    " changed_outside = %s WHERE use_case_id = %s",
                    (
                        columns.paused_at,
                        columns.paused_by,
                        columns.deleted_at,
                        columns.deleted_by,
                        columns.draft,
                        columns.changed_outside_at,
                        None if columns.changed_outside is None else json(columns.changed_outside),
                        use_case_id,
                    ),
                )
                if recorded is not None:
                    await _record(uow, use_case_id, recorded)
        return after

    async def _rescheduled(
        self,
        use_case_id: str,
        row: Mapping[str, Any],
        versions: Sequence[Version],
        decided: Publish,
    ) -> dict[str, Any] | N8nNotReady:
        """What n8n is to hold: for Undo, the version before as it was, and for a save, the
        version in use with only its schedule changed."""
        if decided.undid is not None:
            before = next((v for v in versions if v.number == decided.undid - 1), None)
            if before is None or before.held is None:
                return N8nNotReady(NOT_KEPT_BEFORE)
            return deepcopy(before.held.document)
        assert self._n8n is not None and decided.after is not None
        error_workflow = await self._n8n.error_workflow_id()
        if error_workflow is None:
            return N8nNotReady(NO_ERROR_WORKFLOW)
        changed = with_schedule(row["document"], decided.after, use_case_id, error_workflow)
        return N8nNotReady(NOT_ONE_SCHEDULE) if changed is None else changed

    async def _schedule_now(
        self, conn: Connection, use_case_id: str, row: Mapping[str, Any]
    ) -> SeenSchedule:
        """The schedule the workflow's page shows now, for a save that names the one it read."""
        version = (use_case_id, row["current_version"])
        in_use = await (await conn.execute(_IN_N8N, version)).fetchone()
        assert in_use is not None
        saved = await self._schedules.get(UseCaseId(use_case_id))
        return SeenSchedule.of(_schedule_view({**row, **in_use}, saved, self._zone))

    async def _scheduled_draft(
        self,
        uow: UnitOfWork,
        use_case_id: str,
        row: Mapping[str, Any],
        after: Schedule,
        by: UserId,
    ) -> N8nNotReady | bool:
        """A draft's version that n8n doesn't hold yet, one never moved there or one edited in the
        sandbox since its deploy's test run failed, keeps its schedule in that version, so Deploy
        to live sends what the draft's page shows and the Approver is asked about that (I8). Only
        its Schedule Trigger's rule changes, as on a live workflow, and the new run digest means a
        deploy pressed before stops as changed rather than send the old one. Whoever saved it
        joins the version's authors, so they are a party to its Deploy to live and can't approve
        it. True when the version changed."""
        version = row["current_version"]
        current = await (await uow.conn.execute(_IN_N8N, (use_case_id, version))).fetchone()
        if current is None or current["document"] is None or self._n8n is None:
            return False
        error_workflow = await self._n8n.error_workflow_id()
        if error_workflow is None:
            return N8nNotReady(NO_ERROR_WORKFLOW)
        changed = with_schedule(current["document"], after, use_case_id, error_workflow)
        if changed is None:
            return N8nNotReady(NOT_ONE_SCHEDULE)
        if changed == current["document"]:
            return False
        rules = await self.todays_rules()
        graded = grade(changed, rules.error_workflow, rules.time_zone, rules.known)
        authors = with_author(authors_from(current["also"]), by)
        was = await kept_version(uow.conn, use_case_id, version)
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = %s, digest = %s,"
            " digests_before = '{}', grade = %s, findings = %s, graded_by = %s, also = %s"
            " WHERE use_case_id = %s AND version = %s",
            (
                json(changed),
                run_digest(changed),
                graded.grade,
                json([f.text for f in graded.findings]),
                grading_mark(rules.error_workflow, rules.time_zone),
                authors_json(authors),
                use_case_id,
                version,
            ),
        )
        if was is not None:
            await settle(uow.conn, use_case_id, version, was, [by], draft=True)
        return True

    async def _schedule_in_n8n(
        self, row: Mapping[str, Any], target: dict[str, Any], live: bool
    ) -> Relaid | NotWritten | None:
        """`target` saved in n8n over the version the platform stored, once it passes the safety
        check now. None when n8n already holds it."""
        if target == row["document"]:
            return None
        assert self._n8n is not None
        if row["deleted_in_n8n_at"] is not None:
            return N8nNotReady(DELETED_IN_N8N)
        if row["n8n_version_id"] is None:
            return N8nNotReady("This version is not saved in n8n, so it cannot be changed there.")
        rules = await self.todays_rules()
        graded = grade(target, rules.error_workflow, rules.time_zone, rules.known)
        if graded.grade != "can_run":
            return DraftRefused(graded.stops)
        expected = row["n8n_draft_id"] or row["n8n_version_id"]
        written = await write_in_n8n(
            self._n8n, row["n8n_workflow_id"], expected, row["n8n_version_id"], target, live
        )
        if not isinstance(written, Written):
            return written
        return Relaid(written.version_id, written.document, graded.grade)

    async def _laid_out_again(
        self, use_case_id: str, row: Mapping[str, Any], schedule: Schedule | None
    ) -> Checked | DraftRefused | N8nNotReady:
        version = row["current_version"]
        pinned = (await self._cards.agents_of([(use_case_id, version)])).get(
            (use_case_id, version), []
        )
        chosen = [(agent.card, agent.values) for agent in pinned]
        return await self._laid_out(use_case_id, row["name"], schedule, chosen)

    async def _tested_by_its_deploy(self, use_case_id: str) -> bool:
        """Whether a deploy moved the draft into the platform's n8n and is testing it now."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT 1 FROM builder.deploys WHERE use_case_id = %s AND state = ANY(%s)",
                    (use_case_id, sorted(AFTER_THE_MOVE)),
                )
            ).fetchone()
        return row is not None

    async def _draft_test_refused(self, use_case_id: str, by_deploy: bool) -> str | None:
        """Why a test run of a draft in the platform's n8n would not start, in words to show. Its
        deploy's own starts only while that deploy tests it. An Operator's starts only while the
        draft may still be test-run (`DraftTests.refused`), and while no run of it is open."""
        if by_deploy:
            return None if await self._tested_by_its_deploy(use_case_id) else TESTS_IT_FIRST
        if self._draft_tests is None:
            return TESTS_IT_FIRST
        refused = await self._draft_tests.refused(use_case_id)
        if refused is not None or self._open_runs is None:
            return refused
        going = await self._open_runs.open_run(UseCaseId(use_case_id))
        return None if going is None else TEST_GOING

    async def test_run_refused(self, use_case_id: str) -> str | None:
        """Why Test run on a draft would make no run, as the press would answer, or None when it
        would start: a draft Deploy to live hasn't moved into n8n yet, or one in the platform's
        n8n that may not be test-run now. The Portal shows Test run only when it would start,
        and Deploy to live with these words otherwise (principle 9)."""
        if await self._not_moved(use_case_id):
            return NOT_DEPLOYED_YET
        if await self._target(use_case_id) is None:
            # Not in the platform's n8n: the press answers as it did before (ADR 0044).
            return None
        return await self._draft_test_refused(use_case_id, by_deploy=False)

    async def _draft_test(
        self, use_case_id: str, spec: RunSpec, principal: Principal, idempotency_key: str
    ) -> RunStarted | NoTestRun | None:
        """An Operator's test run of a draft after its deploy's test run failed: one record,
        made under the workflow's deploy lock, then one run, bound to the record by its id. A
        press that makes no run ends its record."""
        assert self._draft_tests is not None and spec.n8n is not None
        pressed = await self._draft_tests.press(
            use_case_id, principal.user_id, spec.n8n.draft_version, spec.n8n.draft_pins
        )
        if isinstance(pressed, DraftTestRefused):
            return NoTestRun(pressed.words)
        started: RunStarted | None = None
        try:
            async with self._db.transaction("builder") as uow:
                await hold_workflow(uow.conn, use_case_id, alone=False)
                if (held := await held_before(uow.conn, use_case_id)) is not None:
                    return NoTestRun(held.words)
                match await _lifecycle_now(uow.conn, use_case_id):
                    case None | Deleted():
                        return None
                    case Draft():
                        pass
                    case _:
                        return NoTestRun(TESTS_IT_FIRST)
                trial = replace(spec, stops_at_gate=True)
                started = await self._runs.start_run(trial, principal, idempotency_key)
        finally:
            if started is not None and started.created:
                await self._draft_tests.bind(pressed, started.run_id)
            else:
                await self._draft_tests.end(pressed.test_id, NOT_STARTED)
        return started

    async def _not_moved(self, use_case_id: str) -> bool:
        """A layout n8n would carry that Deploy to live hasn't moved into n8n yet."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT 1 FROM builder.use_cases WHERE use_case_id = %s AND engine = 'own'"
                    " AND n8n_workflow_id IS NULL",
                    (use_case_id,),
                )
            ).fetchone()
        return row is not None

    async def _stopped_in_n8n(
        self, workflow_id: str, version_id: str, conn: Connection
    ) -> NotSafe | N8nNotReady | None:
        """The version as n8n holds it, checked again now, just before it goes live: the keys the
        platform holds may have changed since it was graded, so a stop n8n would run past or
        before our first call keeps it off (`platform_stops`). One n8n can't show stays off."""
        assert self._n8n is not None
        try:
            version = await self._n8n.kept(workflow_id, version_id)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not read %s before it goes live: %s", workflow_id, error)
            version = None
        if version is None:
            return N8nNotReady(NOT_SHOWN)
        known = await self.facts.known(conn)
        return NotSafe() if platform_stops(version, known.keys, known.addresses) else None

    async def _follow_in_n8n(
        self, row: Mapping[str, Any], after: Lifecycle, conn: Connection
    ) -> N8nNotReady | NotSafe | None:
        """Puts the version on live in n8n, or takes the workflow off. A delete takes it off as
        best it can: a deleted use case's runs are refused at their first call whatever n8n
        does. A publish that did not finish is taken off again, so n8n never runs what the
        records say is off."""
        workflow_id = row["n8n_workflow_id"]
        version_id = row["n8n_version_id"]
        if self._n8n is None:
            return N8nNotReady(not_set_up(NOT_CONNECTED))
        if is_on(after) and row["deleted_in_n8n_at"] is not None:
            return N8nNotReady(DELETED_IN_N8N)
        if is_on(after) and version_id is None:
            return N8nNotReady("This version is not saved in n8n. Change when it runs to save it.")
        if is_on(after) and row["grade"] != "can_run":
            return NotSafe()
        if is_on(after) and (refused := await self._stopped_in_n8n(workflow_id, version_id, conn)):
            return refused
        try:
            if is_on(after):
                await self._n8n.go_live(workflow_id, version_id)
            else:
                await self._n8n.go_off(workflow_id)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("n8n did not follow the move of %s: %s", workflow_id, error)
            if isinstance(after, Deleted):
                return None
            if is_on(after):
                await self._take_off(workflow_id)
                return N8nNotReady("n8n did not turn it on in time. Nothing changed. Try again.")
            return N8nNotReady("n8n did not take it off. Nothing changed. Try again.")
        return None

    async def _take_off(self, workflow_id: str) -> None:
        assert self._n8n is not None
        try:
            await self._n8n.go_off(workflow_id)
        except (N8nError, httpx.HTTPError) as error:
            log.error("could not take %s off again in n8n: %s", workflow_id, error)

    async def save_draft(
        self, principal: Principal, draft_id: str, draft: DraftIn
    ) -> DraftView | TooManyDrafts:
        return await self._drafts.save(principal.user_id, draft_id, draft)

    async def list_drafts(self, principal: Principal) -> DraftList:
        return DraftList(drafts=await self._drafts.list(principal.user_id))

    async def delete_draft(self, principal: Principal, draft_id: str) -> bool:
        return await self._drafts.delete(principal.user_id, draft_id)

    def tools(self) -> ToolList:
        return tool_list(self._jira_projects)

    @staticmethod
    def check_card(card: CardDefinition) -> CardChecked:
        return check_card(card)

    async def list_cards(self) -> CardList:
        return CardList(cards=await self._cards.list())

    async def get_card(self, card_id: str) -> CardView | None:
        return await self._cards.get(card_id)

    async def create_card(
        self, principal: Principal, card: CardDefinition
    ) -> CardView | CardsRefused:
        checked = check_card(card)
        if checked.problems:
            return CardsRefused(CardRefused(problems=checked.problems))
        return await self._cards.create(principal, checked.card)

    async def update_card(
        self, principal: Principal, card_id: str, card: CardDefinition
    ) -> CardView | CardsRefused | NoSuchCard | StarterCard:
        checked = check_card(card)
        if checked.problems:
            return CardsRefused(CardRefused(problems=checked.problems))
        return await self._cards.update(principal, card_id, checked.card)

    async def plan(self, task: str) -> PlanOut | NoModelConnected | RuntimeNotAnswering:
        """The Planner's plan for a task. Nothing is saved."""
        library = (await self._cards.list())[:LIBRARY_LIMIT]
        return await plan(self._planner, library, task, self._jira_projects)

    async def _agent_draft(
        self, body: CreateAgentUseCase
    ) -> _AgentDraft | AgentUseCaseRefused | DraftRefused | N8nNotReady:
        errors: list[tuple[tuple[str | int, ...], str]] = []
        chosen: list[tuple[CardView, dict[str, str]]] = []
        for index, agent in enumerate(body.agents):
            where = ("body", "agents", index)
            card = await self._cards.get(agent.card_id)
            if card is None:
                errors.append(((*where, "card_id"), "No such agent."))
                continue
            if any(card.card_id == other.card_id for other, _ in chosen):
                errors.append(((*where, "card_id"), "This agent is already in the list."))
                continue
            clean, problems = check_values(card, agent.values)
            errors.extend(((*where, "values", name), message) for name, message in problems)
            chosen.append((card, clean))
        if errors:
            return AgentUseCaseRefused(tuple(errors))
        use_case_id = new_id("uc")
        async with self._db.connection("builder") as conn:
            taken = await names_in_use(conn, use_case_id)
        body = body.model_copy(update={"name": free_name(body.name, taken)})
        laid = None
        if self._n8n is not None:
            laid = await self._laid_out_new(use_case_id, body, chosen)
            if isinstance(laid, DraftRefused | N8nNotReady):
                return laid
        return _AgentDraft(use_case_id, body, chosen, laid)

    async def create_agent_use_case(
        self, principal: Principal, body: CreateAgentUseCase
    ) -> UseCaseCreated | AgentUseCaseRefused | DraftRefused | N8nNotReady:
        """A new use case is born a Draft. Where this platform lays workflows out in n8n, it is
        laid out as a workflow of its own (ENGINE-PLAN 2.5) and kept here: only Deploy to live
        moves it into the platform's n8n (ADR 0061)."""
        draft = await self._agent_draft(body)
        if not isinstance(draft, _AgentDraft):
            return draft
        use_case_id, body, laid = draft.use_case_id, draft.body, draft.laid
        async with self._db.transaction("builder") as uow:
            claimed = await self._insert_agent_use_case(uow, principal, draft)
        await self.simulations.start(claimed)
        if body.schedule is not None:
            try:
                await self._schedules.save(
                    UseCaseId(use_case_id),
                    Schedule(body.schedule.day, body.schedule.at, self._zone),
                    principal,
                )
            except Exception:
                await self.delete_use_case(use_case_id, principal)
                raise
        if laid is None:
            return UseCaseCreated(use_case_id=use_case_id, version=1)
        document = laid.checked.document
        return UseCaseCreated(
            use_case_id=use_case_id,
            version=1,
            grade=laid.checked.graded.grade,
            build_log=list(laid.log),
            blocks=blocks_of(document),
            approval_steps=[
                ApprovalStepView(write=step.write, kept=step.kept, words=step.words)
                for step in approval_steps(document)
            ],
        )

    async def reviewed_result(
        self, viewer: Principal, chat: str, review: Review, key: str
    ) -> Receipt | None:
        """Recover the same draft after a lost reply, even after its chat has expired."""
        saved = await DiscoveryStore(self._db).result(operator(viewer, chat), review, key)
        return await self._finish_reviewed(viewer, saved) if saved else None

    async def create_reviewed(
        self,
        viewer: Principal,
        chat: str,
        review: Review,
        key: str,
        checked: Snapshot,
        body: CreateAgentUseCase,
        versions: Mapping[str, int],
    ) -> Receipt | AgentUseCaseRefused | DraftRefused | N8nNotReady:
        """Only the server's rechecked plan can reach the layout and safety checks here."""
        owner = operator(viewer, chat)
        store = DiscoveryStore(self._db)
        prior = await store.result(owner, review, key)
        if prior:
            return await self._finish_reviewed(viewer, prior)
        if self._n8n is None:
            return N8nNotReady(NO_ERROR_WORKFLOW)
        draft = await self._agent_draft(body)
        if not isinstance(draft, _AgentDraft):
            return draft
        if versions != {card.card_id: card.version for card, _ in draft.chosen}:
            raise DiscoveryConflict
        schedule = (
            Schedule(body.schedule.day, body.schedule.at, self._zone) if body.schedule else None
        )
        receipt = Receipt("structured", draft.use_case_id, draft.body.name, schedule)
        claimed = None
        async with store.claim(owner, review, key, checked, receipt) as won:
            if isinstance(won, Receipt):
                receipt = won
            else:
                pinned = {c.card_id: c.version for c, _ in draft.chosen if not c.starter}
                if pinned:
                    rows = await (
                        await won.conn.execute(
                            "SELECT card_id, current_version FROM builder.cards"
                            " WHERE card_id = ANY(%s) FOR SHARE",
                            (list(pinned),),
                        )
                    ).fetchall()
                    if pinned != {r["card_id"]: r["current_version"] for r in rows}:
                        raise DiscoveryConflict
                claimed = await self._insert_agent_use_case(
                    won, viewer, draft, pending_schedule=schedule is not None
                )
        if claimed:
            await self.simulations.start(claimed)
        return await self._finish_reviewed(viewer, receipt)

    async def _finish_reviewed(self, viewer: Principal, receipt: Receipt) -> Receipt:
        """A schedule uses the orchestration connection. If its save committed before a crash,
        the next attempt finds it by workflow ID and finishes only the builder transaction."""
        schedule = receipt.pending_schedule
        if schedule is None:
            return receipt
        workflow = UseCaseId(receipt.draft_id)
        done = replace(receipt, pending_schedule=None)
        async with self._db.holding("builder", workflow) as uow:
            pending = await uow.conn.execute(
                "UPDATE builder.planner_receipts SET pending_schedule = NULL"
                " WHERE draft_id = %s AND pending_schedule IS NOT NULL",
                (workflow,),
            )
            if not pending.rowcount:
                return done
            updated = await uow.conn.execute(
                "UPDATE builder.use_cases SET current_version = 1 WHERE use_case_id = %s"
                " AND owner = %s AND draft AND current_version = 0 AND deleted_at IS NULL",
                (workflow, viewer.user_id),
            )
            if not updated.rowcount:
                raise DiscoveryUnavailable
            try:
                saved = await self._schedules.get(workflow)
                if saved is None:
                    saved = await self._schedules.save(workflow, schedule, viewer)
            except Exception:
                raise DiscoveryUnavailable from None
            if saved.schedule != schedule or saved.owner != viewer.user_id:
                raise DiscoveryUnavailable
            claimed = await self.simulations.claim(uow.conn, workflow, uow.now)
        await self.simulations.start(claimed)
        return done

    async def _laid_out_new(
        self,
        use_case_id: str,
        body: CreateAgentUseCase,
        chosen: Sequence[tuple[CardView, Mapping[str, str]]],
    ) -> LaidOut | DraftRefused | N8nNotReady:
        clock = self._db.clock
        started = BuildLineView(at=clock(), kind="status", text=ADDING)
        schedule = (
            None
            if body.schedule is None
            else Schedule(body.schedule.day, body.schedule.at, self._zone)
        )
        checked = await self._laid_out(
            use_case_id, body.name, schedule, chosen, body.ask_before_writes
        )
        if not isinstance(checked, Checked):
            return checked
        at = clock()
        lines = [BuildLineView(at=at, kind=kind, text=text) for kind, text in checked.lines]
        ready = BuildLineView(at=clock(), kind="status", text=READY)
        return LaidOut(checked, (started, *lines, ready))

    async def _laid_out(
        self,
        use_case_id: str,
        name: str,
        schedule: Schedule | None,
        chosen: Sequence[tuple[CardView, Mapping[str, str]]],
        ask_before_writes: bool = True,
    ) -> Checked | DraftRefused | N8nNotReady:
        """The use case laid out as its own n8n workflow, with an Ask an Approver step before
        each write unless the Operator removed it, and graded."""
        assert self._n8n is not None
        error_workflow = await self._n8n.error_workflow_id()
        if error_workflow is None:
            return N8nNotReady(NO_ERROR_WORKFLOW)
        plan = LayoutPlan(
            use_case_id,
            name,
            f"{self.public_base_url}/workflows/{use_case_id}",
            schedule,
            tuple(_planned(card, values) for card, values in chosen),
            error_workflow,
            self._zone,
            ask_before_writes,
        )
        known = await self.facts.known()
        checked = check_draft(lay_out(plan), error_workflow, self._zone, known)
        if isinstance(checked, DraftRefused):
            log.error("the safety checker refused the layout of %s: %s", use_case_id, checked)
        return checked

    async def _insert_agent_use_case(
        self,
        uow: UnitOfWork,
        principal: Principal,
        draft: _AgentDraft,
        *,
        pending_schedule: bool = False,
    ) -> Claimed | None:
        """Version 1 becomes current only once its schedule is stored. Until then no version
        joins the use case, including for edits, deployment and practice runs."""
        use_case_id, body, laid = draft.use_case_id, draft.body, draft.laid
        await uow.conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version,"
            " left_out, draft, engine) VALUES (%s, %s, %s, %s, %s, true, %s)",
            (
                use_case_id,
                principal.user_id,
                uow.now,
                0 if pending_schedule else 1,
                body.left_out,
                "shared_run" if laid is None else "own",
            ),
        )
        await uow.conn.execute(
            "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
            " instruction, params, created_at, n8n_version_id, grade, document, digest)"
            " VALUES (%s, 1, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                use_case_id,
                AGENT_CARDS.key,
                body.name,
                body.instruction,
                json({}),
                uow.now,
                None,
                None if laid is None else laid.checked.graded.grade,
                None if laid is None else json(laid.checked.document),
                None if laid is None else run_digest(laid.checked.document),
            ),
        )
        for position, (card, values) in enumerate(draft.chosen):
            await uow.conn.execute(
                "INSERT INTO builder.use_case_cards (use_case_id, version, position,"
                ' card_id, card_version, "values") VALUES (%s, 1, %s, %s, %s, %s)',
                (use_case_id, position, card.card_id, card.version, json(dict(values))),
            )
        if pending_schedule:
            return None
        return await self.simulations.claim(uow.conn, use_case_id, uow.now)

    @staticmethod
    def suggest(text: str) -> SuggestOut:
        template, terms = suggest_template(text)
        return SuggestOut(
            template=None if template is None else template_view(template), matched_terms=terms
        )

    async def run_spec_for(self, use_case_id: UseCaseId) -> RunSpec | None | NothingToCheck:
        view = await self.get_use_case(use_case_id, runs=False)
        return None if view is None else await self._spec_of(view)

    async def _target(self, use_case_id: str) -> N8nTarget | None:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(_CURRENT_VERSION + " WHERE u.use_case_id = %s", (use_case_id,))
            ).fetchone()
        return None if row is None else _target(row)

    async def _spec_of(self, view: UseCaseView) -> RunSpec | NothingToCheck:
        use_case_id = UseCaseId(view.use_case_id)
        template = TEMPLATES[view.template]
        params = view.params
        task: Task
        policy = template.approval_policy
        if template.key == AGENT_CARDS.key:
            pinned = (await self._cards.agents_of([(use_case_id, view.version)])).get(
                (use_case_id, view.version), []
            )
            named = await self._named_in_n8n(use_case_id, {a.card.card_id for a in pinned})
            chosen = [*((a.card, dict(a.values)) for a in pinned), *named]
            task = CardsTask(tuple(_bound(card, values) for card, values in chosen))
            asked = max((x.approvers for card, _ in chosen for x in card.approvals), default=1)
            policy = cards_policy([card_spec(card) for card, _ in chosen], asked)
        else:
            listed = await self._watchlist.task_for(use_case_id, view.version)
            if listed is None:
                return NothingToCheck()
            task = listed
        return RunSpec(
            use_case_id=use_case_id,
            use_case_version=view.version,
            use_case_name=view.name,
            owner=view.owner,
            workflow=template.workflow,
            instruction=view.instruction,
            task=task,
            bindings=template.bindings_for(params),
            approval_policy=policy,
            n8n=await self._target(use_case_id),
        )

    async def _named_in_n8n(
        self, use_case_id: str, pinned: set[str]
    ) -> list[tuple[CardView, dict[str, str]]]:
        """The cards the Agent blocks of its own n8n workflow name beyond the pinned ones, with
        each block's values, as a workflow made or changed in n8n may hold. Each runs its newest
        version with those values, so what it may read and the Approvers it asks for count too.
        The checker graded the values against the places the platform allows."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(_CURRENT_VERSION + " WHERE u.use_case_id = %s", (use_case_id,))
            ).fetchone()
        if row is None or row["document"] is None:
            return []
        try:
            flow = read_flow(row["document"])
        except Unreadable:
            return []
        found: list[tuple[CardView, dict[str, str]]] = []
        for block in flow.of_kind("agent"):
            card_id = str(block.parameters.get("agent"))
            card = None if card_id in pinned else await self._cards.get(card_id)
            if card is not None:
                found.append((card, _agent_values(block.parameters)))
        return found

    async def start_run(
        self,
        use_case_id: UseCaseId,
        principal: Principal,
        idempotency_key: str,
        test: bool = False,
        marked: bool = False,
        by_deploy: bool = False,
    ) -> (
        RunStarted
        | None
        | NothingToCheck
        | NoModelToRun
        | UseCasePaused
        | TurnedOff
        | NotOnYet
        | NotMovedYet
        | NoTestRun
        | NoStart
    ):
        """A test run of a draft stops at the approval gate (ADR 0044). Whether it is a draft
        is read under the lock, so a draft turned on since runs as any test run does. A draft in
        the platform's n8n is test-run by its deploy (`by_deploy`), while that deploy tests it,
        or by an Operator after that deploy's test run failed, for as long as the draft may
        still be test-run (ADR 0061, amended 6 Dec 2026): each such press keeps a record, bound
        to the run it starts, and the version check counts the draft's version for that run
        only. A test run runs the n8n draft, so it starts only when it has no stop n8n would
        run past our first call (`platform_stops`). `marked`, for Deploy to live again's test
        run only, lets a test run start on a workflow the sweep marked changed outside, since
        its version is the one n8n holds and only the places its record names moved."""
        view = await self.get_use_case(use_case_id)
        # Its first run after a run that held it back runs on its own n8n workflow. Read it again
        # whatever the move answers, since a move may also have landed meanwhile.
        if view is not None and view.template == SOFTWARE_WATCHLIST.key:
            await self._watchlist.move_to_n8n()
            view = await self.get_use_case(use_case_id)
        elif (
            view is not None and self.moves is not None and await self._target(use_case_id) is None
        ):
            await self.moves.move(use_case_id)
            view = await self.get_use_case(use_case_id)
        if view is None:
            return None
        if view.state == "paused":
            return UseCasePaused()
        if view.state == "changed_outside" and not (test and marked):
            return TurnedOff()
        if view.state == "draft" and not test:
            return NotOnYet()
        spec = await self._spec_of(view)
        if isinstance(spec, NothingToCheck):
            return spec
        if spec.n8n is None and await self._not_moved(use_case_id):
            # A Planner layout runs its test run as Deploy to live's test step (ADR 0061).
            return NotMovedYet(NOT_DEPLOYED_YET)
        if spec.n8n is None and self.moves is not None:
            # The shared run workflow is made of blocks the class file doesn't let run (E11).
            return NotMovedYet(view.move_refused or NOT_MOVED_YET)
        if view.start_refused is not None:
            return NoStart()
        by_hand = test and view.state == "draft" and spec.n8n is not None and not by_deploy
        if test and view.state == "draft" and spec.n8n is not None:
            refused = await self._draft_test_refused(use_case_id, by_deploy)
            if refused is not None:
                return NoTestRun(refused)
        spec = replace(spec, test=test)
        if test and spec.n8n is not None:
            checked = await self._checked_draft(use_case_id, spec.n8n)
            if isinstance(checked, NoTestRun):
                return checked
            spec = replace(spec, n8n=checked)
        if isinstance(spec.task, CardsTask) and not await self._planner.has_model():
            return NoModelToRun()
        if by_hand:
            return await self._draft_test(use_case_id, spec, principal, idempotency_key)
        async with self._db.transaction("builder") as uow:
            # Read the state again under the lock, on this one connection, and hold the lock
            # until the run is inserted, so a pause or delete can't land in between (#56).
            await hold_workflow(uow.conn, use_case_id, alone=False)
            if (held := await held_before(uow.conn, use_case_id)) is not None:
                return NoTestRun(held.words)
            match await _lifecycle_now(uow.conn, use_case_id):
                case None | Deleted():
                    return None
                case Paused():
                    return UseCasePaused()
                case ChangedOutside() if not (test and marked):
                    return TurnedOff()
                case Draft() if not test:
                    return NotOnYet()
                case Draft():
                    trial = replace(spec, stops_at_gate=True)
                    return await self._runs.start_run(trial, principal, idempotency_key)
                case On() | ChangedOutside():
                    return await self._runs.start_run(spec, principal, idempotency_key)

    async def try_beside(
        self,
        use_case_id: str,
        document: dict[str, Any],
        by: Principal,
        stopped_version: int,
        key: str | None = None,
    ) -> Trying | str:
        """A new version deployed to live, a fix's (ADR 0055, section 7) or a change's (ADR 0058,
        decision 5), tried with the one real test run: written over n8n's draft under
        the version compare, beside the version in use, which stays live, then run by hand once
        as a test run that stops at the yes and writes nothing (ADR 0044), whether the workflow
        is on or paused. The draft n8n holds for it is kept as tried, with the document and digest
        the yes was for, before the test run starts, so the version check knows what that run
        runs. Only while the version it was made from is still in use, checked under the
        workflow's lock: else STALE. Answers why not in words."""
        if self._n8n is None:
            return NOT_TAKEN
        rules = await self.todays_rules()
        if grade(document, rules.error_workflow, rules.time_zone, rules.known).grade != "can_run":
            return NOT_SAFE_TO_TRY
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, use_case_id, alone=True)
            row = await (
                await uow.conn.execute(_USE_CASE_ROW + " FOR UPDATE", (use_case_id,))
            ).fetchone()
            off_or_on = On | Paused | ChangedOutside
            if row is None or not _own(row) or not isinstance(lifecycle_of(row), off_or_on):
                return NOT_TAKEN
            if row["current_version"] != stopped_version:
                return STALE
            if (held := await held_before(uow.conn, use_case_id)) is not None:
                return held.words
            current = (await versions_of(uow.conn, use_case_id))[0].held
            if current is None:
                return NOT_TAKEN
            live = current.version_id if is_on(lifecycle_of(row)) else None
            expected = Expected(row["n8n_draft_id"] or current.version_id, live)
            try:
                put = await self._n8n.put_back(row["n8n_workflow_id"], expected, document, False)
            except (N8nError, httpx.HTTPError) as error:
                log.warning(
                    "n8n did not take the new version of %s: %s", use_case_id, type(error).__name__
                )
                return NOT_TAKEN
            if isinstance(put, ChangedInN8n):
                return CHANGED_IN_N8N
            await uow.conn.execute(
                "UPDATE builder.use_cases SET n8n_draft_id = %s WHERE use_case_id = %s",
                (put.draft, use_case_id),
            )
            digest = workflow_digest(document)
            await uow.conn.execute(
                "INSERT INTO builder.tried_versions (n8n_version_id, use_case_id, document,"
                " digest, tried_by, tried_at) VALUES (%s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (n8n_version_id) DO NOTHING",
                (put.draft, use_case_id, json(document), digest, by.user_id, uow.now),
            )
            # n8n keeps a draft's version id when a save changes no block or wire, so a second
            # try of the same document meets the first try's record.
            kept = await (
                await uow.conn.execute(
                    "SELECT use_case_id, digest FROM builder.tried_versions"
                    " WHERE n8n_version_id = %s",
                    (put.draft,),
                )
            ).fetchone()
            if kept != {"use_case_id": use_case_id, "digest": digest}:
                log.warning("n8n draft %s was tried for another document", put.draft)
                return NOT_TAKEN
        view = await self.get_use_case(use_case_id)
        if view is None:
            return NOT_TAKEN
        spec = await self._spec_of(view)
        if isinstance(spec, NothingToCheck) or spec.n8n is None:
            return NOT_TAKEN
        held = await self._checked_draft(use_case_id, spec.n8n)
        if isinstance(held, NoTestRun):
            return held.words
        tried = held.draft_version
        assert tried is not None
        trial = replace(spec, test=True, stops_at_gate=True, beside=True, n8n=held)
        started = await self._runs.start_run(trial, by, key or f"fix-test:{tried}")
        return Trying(started.run_id, tried)

    async def put_in_use_back(self, use_case_id: str, tried: str, deploy_id: str) -> None:
        """A change's or a fix's version doesn't stay in n8n's draft (ADR 0061, amended 6 Dec
        2026, m6). Once the deploy that moved `tried` there ended without going live, the
        version in use is written back over n8n's draft under the version compare, while the
        draft is still `tried` and the workflow on or paused, under the workflow's lock. n8n
        gives the draft an id of its own, which is kept with the version in use's run digest,
        so the version check counts it as the version in use (`deploys.counted_for`) and Test
        run on the live workflow runs the version in use again. n8n not answering leaves the
        draft for the next round. A put back that can't happen, as the workflow isn't on or
        paused or n8n's draft changed since, is given up after `PUT_BACK_TRIES` rounds (the
        Fable review of D5, m7)."""
        if self._n8n is None:
            return
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, use_case_id, alone=True)
            row = await (
                await uow.conn.execute(_USE_CASE_ROW + " FOR UPDATE", (use_case_id,))
            ).fetchone()
            if row is None or row["n8n_draft_id"] != tried:
                return
            if not _own(row):
                await _put_back_failed(uow, use_case_id, deploy_id, "not in the platform’s n8n")
                return
            going = await (
                await uow.conn.execute(
                    "SELECT deploy_id FROM builder.deploys WHERE use_case_id = %s"
                    " AND state = ANY(%s)",
                    (use_case_id, sorted(GOING)),
                )
            ).fetchone()
            if going is not None:
                # n8n keeps a draft's id when a save changes no block, so that deploy may be
                # testing this draft (the Fable review of D5, m6).
                log.info(
                    "left n8n's draft of %s as it is after deploy %s: deploy %s is on its way",
                    use_case_id,
                    deploy_id,
                    going["deploy_id"],
                )
                return
            lifecycle = lifecycle_of(row)
            if not isinstance(lifecycle, On | Paused):
                await _put_back_failed(uow, use_case_id, deploy_id, "neither on nor paused")
                return
            current = (await versions_of(uow.conn, use_case_id))[0]
            stored = await (
                await uow.conn.execute(
                    "SELECT digest FROM builder.use_case_versions"
                    " WHERE use_case_id = %s AND version = %s",
                    (use_case_id, row["current_version"]),
                )
            ).fetchone()
            if current.held is None or stored is None or stored["digest"] is None:
                await _put_back_failed(uow, use_case_id, deploy_id, "no version in use kept")
                return
            live = current.held.version_id if is_on(lifecycle) else None
            try:
                put = await self._n8n.put_back(
                    row["n8n_workflow_id"], Expected(tried, live), current.held.document, False
                )
            except (N8nError, httpx.HTTPError) as error:
                log.warning(
                    "n8n did not take the version in use of %s back as its draft: %s",
                    use_case_id,
                    type(error).__name__,
                )
                return
            if isinstance(put, ChangedInN8n):
                log.warning("n8n's draft of %s changed since, so it was left", use_case_id)
                await _put_back_failed(uow, use_case_id, deploy_id, "n8n’s draft changed since")
                return
            # The run digest of what n8n holds after it, as read back after the save, never the
            # one hoped for. A draft id n8n kept from before is updated, so it never stays under
            # an older digest (the Fable review of D5, m8).
            in_n8n = run_digest(put.document)
            if in_n8n != stored["digest"]:
                log.warning(
                    "n8n's draft %s of %s isn't the version in use as n8n holds it,"
                    " so it counts for nothing",
                    put.draft,
                    use_case_id,
                )
            await uow.conn.execute(
                "INSERT INTO builder.drafts_put_back"
                " (n8n_version_id, use_case_id, version, digest, deploy_id, put_at)"
                " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (n8n_version_id) DO UPDATE SET"
                " use_case_id = EXCLUDED.use_case_id, version = EXCLUDED.version,"
                " digest = EXCLUDED.digest, deploy_id = EXCLUDED.deploy_id,"
                " put_at = EXCLUDED.put_at",
                (put.draft, use_case_id, row["current_version"], in_n8n, deploy_id, uow.now),
            )
            await uow.conn.execute(
                "UPDATE builder.use_cases SET n8n_draft_id = %s WHERE use_case_id = %s",
                (put.draft, use_case_id),
            )
            log.info(
                "put the version in use of %s back as n8n's draft %s after deploy %s",
                use_case_id,
                put.draft,
                deploy_id,
            )

    async def put_tried_live(
        self,
        use_case_id: str,
        trying: Trying,
        document: dict[str, Any],
        by: UserId,
        authors: frozenset[UserId],
        stopped_version: int,
        made: Literal["fixed", "changed", "repository_renamed"] = "fixed",
        back_to: int | None = None,
    ) -> WentLive | str:
        """Once its test run passed, the new version becomes the version in use: n8n publishes
        the draft the test run tried, under the version compare. Its authors are its parties and
        whose work it keeps from the version it replaces (`settle`), so none of them approves its
        runs. A workflow an
        Operator paused stays paused, with the new version ready for when someone resumes it. One
        the versions sweep turned off because it was changed outside the platform goes back to
        how it was before, on, or paused if an Operator had paused it: an Approver's yes to a
        version made from the approved one is the way back (ADR 0058, decision 5). With `back_to`
        it is that earlier version again, kept as a roll back to it with its authors. Only while the
        version it was made from is still in use, checked under the workflow's lock in the
        transaction that adds the version: else STALE, and nothing changes. Answers why not in
        words."""
        assert self._n8n is not None
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, use_case_id, alone=True)
            row = await (
                await uow.conn.execute(_USE_CASE_ROW + " FOR UPDATE", (use_case_id,))
            ).fetchone()
            state = None if row is None else lifecycle_of(row)
            if row is None or not isinstance(state, On | Paused | ChangedOutside):
                return NOT_TAKEN
            if row["current_version"] != stopped_version:
                return STALE
            if (held := await held_before(uow.conn, use_case_id)) is not None:
                return held.words
            versions = await versions_of(uow.conn, use_case_id)
            current = versions[0]
            assert current.held is not None
            source = next((v for v in versions if v.number == back_to), current)
            after = went_live(state)
            live = is_on(after)
            expected = Expected(trying.draft, current.held.version_id if is_on(state) else None)
            try:
                put = await self._n8n.put_back(
                    row["n8n_workflow_id"], expected, document, live, held=trying.draft
                )
            except (N8nError, httpx.HTTPError) as error:
                log.warning("n8n did not publish the new version of %s: %s", use_case_id, error)
                return NOT_TAKEN
            if isinstance(put, ChangedInN8n):
                return CHANGED_IN_N8N
            fixed = Held(put.version_id, put.document, "can_run")
            also = [*(Publication(a, "portal") for a in sorted(authors)), *authors_of(source)]
            version = await add_version(
                uow,
                use_case_id,
                current.number,
                source.number,
                fixed,
                Made(made, by, "page")
                if back_to is None
                else Made("rolled_back", by, "page", back_to),
                Publication(by, "portal") if live else None,
                list(dict.fromkeys(also)),
                put.draft,
            )
            await settle(uow.conn, use_case_id, version, source.number, sorted(authors))
            if after != state:
                columns = to_columns(after)
                await uow.conn.execute(
                    "UPDATE builder.use_cases SET paused_at = %s, paused_by = %s,"
                    " changed_outside_at = NULL, changed_outside = NULL WHERE use_case_id = %s",
                    (columns.paused_at, columns.paused_by, use_case_id),
                )
        log.info(
            "put the %s version of %s in use, by %s, paused: %s", made, use_case_id, by, not live
        )
        return WentLive(paused=not live, version=version, n8n_version_id=put.version_id)

    async def _checked_draft(self, use_case_id: str, target: N8nTarget) -> NoTestRun | N8nTarget:
        """The target held to the draft a test run would run, its version id and its pinned
        output, once it has no stop n8n would run past our first call. Its pins keep every block
        that could write from running (`unpinned_for_tests`, checked again at the start), and the
        start refuses a draft whose blocks or pins changed since (DG-PIN's review, ADR 0061)."""
        if self._n8n is None:
            return NoTestRun(UNREAD_TEST)
        try:
            draft = await self._n8n.look(target.workflow_id)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not read the draft of %s before a test run: %s", use_case_id, error)
            return NoTestRun(UNREAD_TEST)
        if draft is None:
            return NoTestRun(UNREAD_TEST)
        known = await self.facts.known()
        found = platform_stops(draft.document, known.keys, known.addresses)
        if found:
            return NoTestRun(STOPPED_TEST.format(found=found[0].text))
        return replace(target, draft_version=draft.version_id, draft_pins=pins_digest(draft.pins))


def _bound(card: CardView, values: Mapping[str, str]) -> CardRun:
    """A block that names no place for a write the card makes binds none, so its run is refused
    at the write, never sent to a default place."""
    spec = card_spec(card)
    try:
        return CardRun(spec, dict(values), card_bindings(spec, values))
    except ValueError:
        return CardRun(spec, dict(values), {})


def _agent_values(parameters: Mapping[str, Any]) -> dict[str, str]:
    """An Agent block's values, as its fixed collection of inputs holds them."""
    inputs = parameters.get("inputs")
    rows = cast(dict[str, Any], inputs).get("input") if isinstance(inputs, dict) else None
    listed = cast(list[object], rows) if isinstance(rows, list) else []
    return {
        str(row["name"]): str(row["value"])
        for row in (cast(dict[str, Any], r) for r in listed if isinstance(r, dict))
        if "name" in row and isinstance(row.get("value"), str)
    }


async def _store_in_n8n(
    uow: UnitOfWork,
    use_case_id: str,
    version: int,
    relaid: Relaid,
    authors: Sequence[Publication] = (),
) -> None:
    """The version n8n holds now with a new schedule: the same workflow, so every author of the
    version it was made from stays one of its authors (ADR 0026), a Draft's too, as a drafted
    workflow's parties are, and whoever puts it live joins them (`_mark_published`). The sweep
    grades it, findings included."""
    await uow.conn.execute(
        "UPDATE builder.use_case_versions SET n8n_version_id = %s, document = %s, digest = %s,"
        " digests_before = '{}', grade = %s, published_by = NULL, published_in = NULL, also = %s,"
        " findings = NULL WHERE use_case_id = %s AND version = %s",
        (
            relaid.version_id,
            json(relaid.document),
            run_digest(relaid.document),
            relaid.grade,
            authors_json(authors),
            use_case_id,
            version,
        ),
    )
    await uow.conn.execute(
        "UPDATE builder.use_cases SET n8n_draft_id = %s WHERE use_case_id = %s",
        (relaid.version_id, use_case_id),
    )


async def _carry_n8n(uow: UnitOfWork, use_case_id: str, newest: int) -> None:
    """The version after `newest` holds what n8n holds until a new layout replaces it, with
    every author of that workflow and the checker's words for it."""
    await uow.conn.execute(
        "UPDATE builder.use_case_versions n SET n8n_version_id = o.n8n_version_id,"
        " document = o.document, digest = o.digest, digests_before = '{}', grade = o.grade,"
        " published_by = o.published_by,"
        " published_in = o.published_in, also = o.also, findings = o.findings"
        " FROM builder.use_case_versions o"
        " WHERE n.use_case_id = %s AND n.version = %s AND o.use_case_id = n.use_case_id"
        " AND o.version = %s",
        (use_case_id, newest + 1, newest),
    )


async def _mark_published(uow: UnitOfWork, use_case_id: str, version: int, by: UserId) -> None:
    """The person who put a version live from the Portal is its publisher, whose scheduled runs
    are their work and who can never approve them (D5). A version keeps its first publisher."""
    await uow.conn.execute(
        "UPDATE builder.use_case_versions SET published_by = %s, published_in = 'portal'"
        " WHERE use_case_id = %s AND version = %s AND published_in IS NULL",
        (by, use_case_id, version),
    )


async def _put_back_last(uow: UnitOfWork, use_case_id: str) -> bool:
    """The newest move on the workflow is a put back, so asking again answers the same."""
    row = await (
        await uow.conn.execute(
            "SELECT move FROM builder.use_case_moves WHERE use_case_id = %s"
            " ORDER BY seq DESC LIMIT 1",
            (use_case_id,),
        )
    ).fetchone()
    return row is not None and row["move"] == "put_back"


async def _set_up_from(conn: Connection, use_case_ids: Sequence[str]) -> Mapping[str, str]:
    """The drafted workflow each of these workflows was set up from, if any."""
    if not use_case_ids:
        return {}
    rows = await (
        await conn.execute(
            "SELECT use_case_id, drafted_id FROM builder.drafted_workflows"
            " WHERE use_case_id = ANY(%s) AND set_up_at IS NOT NULL",
            (list(use_case_ids),),
        )
    ).fetchall()
    return {row["use_case_id"]: row["drafted_id"] for row in rows}


async def _digest_of(conn: Connection, use_case_id: str, version: int) -> str | None:
    row = await (
        await conn.execute(
            "SELECT digest FROM builder.use_case_versions WHERE use_case_id = %s AND version = %s",
            (use_case_id, version),
        )
    ).fetchone()
    return None if row is None else row["digest"]


async def _lifecycle_now(conn: Connection, use_case_id: str) -> Lifecycle | None:
    row = await (
        await conn.execute(
            "SELECT paused_at, paused_by, deleted_at, deleted_by, draft, changed_outside_at,"
            " changed_outside FROM builder.use_cases"
            " WHERE use_case_id = %s AND current_version > 0",
            (use_case_id,),
        )
    ).fetchone()
    return None if row is None else lifecycle_of(row)
