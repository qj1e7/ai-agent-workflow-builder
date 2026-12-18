"""A change to a live workflow, made in the sandbox n8n (ADR 0058, decision 5 and point 5). Nobody
changes a workflow in the platform's n8n by hand. A person changes a copy of its live version in
the sandbox n8n, and only Deploy to live puts the result live, the way a fix goes (ADR 0061).

Open. "Make a sandbox copy to change" copies the version in use into the sandbox n8n, without its
keys, and moves the copy into the person's own space there. The live version keeps running. Each
workflow has one open change at a time, and only an Operator with n8n access opens one.

Done. The copy first goes back to the gateway's own space, so the person can't change it once it
is read, and nothing they save after Done is left out unseen. Then it is read back. The
platform's settings and pinned output come back from the live version, and its keys go back on
with attach_keys, as layout does (point 2). The safety checker grades the result, the candidate,
and it is tried on practice systems. To change it more, the person opens their change again,
which puts the copy back in their space as Done left it.

Deploy to live. Once its scenarios ran, the candidate goes through Deploy to live, filed under the
change's own id, never n8n's (DEPLOY-GATE-PLAN DG6). While approval is on, one Approver who
isn't a party decides: the person who changed the copy and the person who pressed are its
parties. The approval page leads with what differs from the live version. With the switch off,
it goes at once. Then the candidate goes into n8n as the workflow's draft, beside the live
version, the one real test run tries it, which writes nothing (ADR 0044), and only once that
passed does it go live, as a new version (`BesideDeploys`). A failed test run leaves the live
version as it was and marks the change. A no keeps the live version, with the Approver's reason.
The deploy holds where the change stands from the press on, and the change keeps its outcome.

Pause and Turn off never wait for any of this. The change keeps its own lock, never the
workflow's, so nothing here holds a pause back, and a pause leaves the change as it is. A new
version of the workflow drops an open change, since it was made from an older one.

Where there is no sandbox n8n, as on Azure today, nothing is offered and the words say so
(decision 6)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AsyncExitStack
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, LiteralString, Protocol, cast
from zoneinfo import ZoneInfo

from pydantic import Field

from platform_api.builder.beside_deploys import NEWER_CAME_FIRST, NOT_TRIED, Beside, WentLive
from platform_api.builder.card_store import CardLibrary
from platform_api.builder.checks_before_deploy import (
    ASK_NOW,
    Check,
    Places,
    Writes,
    checks_wait,
    places_named,
    read_writes,
    version_checks,
)
from platform_api.builder.deploy_compared import GOES_BACK
from platform_api.builder.deploys import (
    TWO,
    Deploy,
    Deploys,
    Pressing,
    Stop,
    counted,
    moves_of,
)
from platform_api.builder.drafted_in_n8n import unheld_on_ours
from platform_api.builder.drafted_sandbox import BackInSpace, Copying, back_in_space, findings_of
from platform_api.builder.drafted_views import (
    AfterYes,
    AfterYesView,
    ChangeCheckView,
    ChangeEvidenceView,
    CheckView,
    DeployNeedsView,
    RefinementView,
    check_views,
)
from platform_api.builder.drafted_workflows import (
    BEFORE_THE_MOVE,
    KEY_IN_N8N,
    NOT_OPENED,
    NOT_READ,
    Editors,
    Forbidden,
    NotFound,
    Refused,
    SideApproval,
    Unavailable,
    cant_edit,
    holds_a_key,
    made_of,
    needs_view,
    nothing_kept,
)
from platform_api.builder.explain import view_of, wording_of
from platform_api.builder.layout import (
    NoteLine,
    record_runs,
    with_approval_line,
    with_note_line,
)
from platform_api.builder.lifecycle import (
    ChangedOutside,
    Deleted,
    Draft,
    Lifecycle,
    On,
    Paused,
    lifecycle_of,
)
from platform_api.builder.models import RepositoryMoveView
from platform_api.builder.repository_renames import (
    CHANGE_OPEN_FIRST,
    NOT_RENAMED,
    NOTHING_MOVED,
    RENAMED_SAID,
    RENAMES,
    Rename,
    moved_again,
    renamed,
    renames_of,
    stale,
)
from platform_api.builder.simulation_views import SimulationView
from platform_api.builder.simulations import NOT_FINISHED, SIMULATING, Simulations
from platform_api.builder.sweep import grading_mark
from platform_api.builder.templates import SOFTWARE_WATCHLIST
from platform_api.builder.versions import (
    approved,
    authors_from,
    authors_json,
    changes_between,
    run_digest,
    runs_as,
    schedule_of,
    versions_of,
    with_author,
)
from platform_api.builder.work import authors_after, kept_version, settle
from platform_api.builder.workflow_report import (
    SetUp,
    Team,
    WorkflowReport,
    workflow_report,
)
from platform_api.db import Connection, Database, UnitOfWork, hold_workflow, json
from platform_api.orchestration import (
    CARD_SUMMARY_LIMIT,
    NO_SANDBOX,
    SANDBOX_NOT_MADE,
    ApprovedSetUp,
    CanEdit,
    DeployApprovals,
    DeployAsk,
    DraftCopyOut,
    Grade,
    Graded,
    HeldCopyOut,
    MadeKey,
    NoSandboxAccount,
    SandboxDidntAnswer,
    SandboxDown,
    SandboxRefused,
    ScheduleBook,
    SetUpFinished,
    SetUpState,
    TryAgain,
    attach_keys,
    copy_owner,
    grade,
    hidden_back,
    pin_for_tests,
    sandbox_digest,
    sandbox_form,
    sites_we_set,
    workflow_digest,
)
from platform_api.shared import (
    Digest,
    Principal,
    Role,
    UseCaseId,
    UserId,
    as_said_now,
    new_id,
    real_of,
)
from platform_api.wire import WireModel

log = logging.getLogger(__name__)

WORK_EVERY: Final = timedelta(seconds=5)
CHANGE_PREFIX: Final = "chg_"

# The words people see. Each is listed under "Words to confirm" in the pull request.
OPEN: Final = "It’s open in n8n."
READ_BACK: Final = "Read back from n8n."
CHECKED_ONLY: Final = "Checked on practice copies."
CHECKED: Final = f"{CHECKED_ONLY} Deploy it to live when it’s ready."
"""Said only to someone who can press Deploy to live now, of a change no scenario failed. Else
the reason beside it says why not (`checked_said`)."""
SENT: Final = "Waiting for an Approver."
CANT_READ_DETAILS: Final = (
    "The platform can’t read this workflow’s details right now, so Deploy to live waits. It tries "
    "again by itself."
)
APPROVED: Final = "Approved. Trying it with a check, which writes nothing."
APPROVAL_OFF: Final = (
    "Deploying to live with approval off. Trying it with a check, which writes nothing."
)
NOT_NEEDED: Final = "Deploying to live. Trying it with a check, which writes nothing."
"""On its way with nobody asked, as it only reads and reports (ADR 0070)."""
LIVE: Final = "Version {live} is live."
LIVE_PAUSED: Final = (
    "Version {live} is saved. The workflow stays paused, so it runs once someone resumes it."
)
TEST_FAILED: Final = "The check stopped, so the change didn’t go live."
DECLINED: Final = "Declined."
EXPIRED: Final = "Nobody approved it in time, so it was dropped."
STALE: Final = (
    "The workflow changed since, so this change was dropped. Open it in n8n again to change it."
)
GOING_BACK: Final = "Going back to version {version}."
"""Leads what changed, for the Operator, the Approver and the Teams card."""
BACK_STALE: Final = (
    "The workflow changed since, so going back was dropped. Press Roll back again if you still "
    "want it."
)
FROM_VERSION_SAID: Final = "From version {version}"
DONT_GO_BACK: Final = "Version {version} was never live before, so nothing changed."
DISCARDED: Final = "Discarded."
FIXING_SAID: Final = "Fixing it on practice copies."
"""What a checked change says, and why Deploy to live waits, while Fix it for me works on it."""
KEEPS_RUNNING: Final = "Version {base} keeps running."
KEEPS_RUNNING_UNTIL_YES: Final = "Version {base} keeps running until an Approver says yes."
KEEPS_RUNNING_UNTIL_BOTH: Final = "Version {base} keeps running until both Approvers say yes."
KEEPS_RUNNING_UNTIL_DEPLOYED: Final = "The live version keeps running until you deploy the copy."
STAYS_PAUSED: Final = "The workflow stays paused."
STAYS_TURNED_OFF: Final = "The workflow stays turned off."
COPY_GONE: Final = (
    "n8n no longer has the copy, so the change was dropped. Make a new copy in n8n to change it."
)
KEPT_AS_DRAFT: Final = "Kept as version {number} of the draft. Deploy it to live when it’s ready."
"""Done on a Planner-built draft (ADR 0058, amended 9 Dec 2026): the read-back is the draft's next
version, which only its own Deploy to live takes to the platform's n8n."""
NOT_FROM_HERE: Final = "This draft can’t be edited from here."
DRAFT_DEPLOYS_ITSELF: Final = "This workflow is still a draft. Use its own Deploy to live."
GOES_LIVE: Final[frozenset[str]] = frozenset({"read_back", "checked", "sent", "approved", "tried"})
"""Where a change stands on its way to live, which a draft's read-back never is."""
"""A draft the Planner didn't lay out. One the AI drafter built is edited on its own card, whose
Done makes the revision its Deploy to live sends."""
NOT_OWN: Final = "This workflow has no n8n workflow of its own yet."
GONE: Final = "This workflow was deleted in n8n, so it can’t be opened there."
SOFTWARE_PAGE: Final = "Change the Software watchlist on the Software page."
WAITS_NOW: Final = "A change to it is being deployed to live."
CHANGE_OPEN: Final = (
    "You have a change to it open. Deploy or discard that first, then press Roll back again."
)
ANOTHER_GOING: Final = "Another version of it is being deployed to live now."
DONE_FIRST: Final = "Press Done first, so the platform can check your copy."
FLAGGED: Final = "It can’t run on this platform under today’s rules, so it can’t be deployed."
EDIT_TO_FIX: Final = "Open in n8n to fix it."
"""The next step for the person who made the copy, which stays open in the sandbox until the
change is over. Nobody else can open it, so the words beside it name who has it."""
FLAGGED_NOW: Final = (
    "It can’t run on this platform under today’s rules, so it can’t be approved now. Ask "
    "whoever deployed it to change it with Open in n8n again."
)
DECIDED: Final = "It’s being deployed to live, so it can’t be discarded now."
COPY_REFUSED: Final = "n8n refused the copy, so it can’t be changed there."
NO_ACCESS: Final = "Only an Operator with n8n access can change a workflow in n8n."
CHANGE_NAME: Final = "a change to {name}"
"""How the Teams card names it: "Alice asks to set up a change to Release check."."""
CARD_CHANGES: Final = 3
"""At most this many What changed lines on the Teams card, fewer when they don't fit."""
IN_SANDBOX_SAID: Final = "Set in n8n"
"""A change is always made in a sandbox copy, so a setting it changed was set there."""
NOT_CHANGED_SAID: Final = "Not changed"
"""A setting the version in use already had, as the change left it."""
APPROVAL_LINE: Final = "It goes live only after an Approver approves it and its check passes."
CHECK_WORDS: Final[Mapping[str, str]] = {
    "every_scenario_passed": "All cases passed.",
    "safety_check": "It passes the safety check.",
}
NOT_CHECKED_NOW: Final = "It changed since the fix started, so the fix wasn’t kept."
FAILED_CHECK_WORDS: Final[Mapping[str, str]] = {
    "every_scenario_passed": "Some cases failed.",
    "safety_check": "It fails the safety check.",
}


def check_words(check: str, passed: bool) -> str:
    """The words for a check say what happened, so they never disagree with its badge."""
    return (CHECK_WORDS if passed else FAILED_CHECK_WORDS)[check]


def checked_said(simulation: SimulationView | None, can_deploy: bool, cant_run: str | None) -> str:
    """A checked change's words, led by the fact that decides what the person can do. Why it
    can't run, `cant_run`, comes first, and its cases on practice systems show below it (walk
    12, minor 4). Else a practice run with no result leads, in the card's words, with Try again
    below it (I21), or a scenario that failed on practice systems, in the words the Approver's
    check has for it. Deploy to live stays either way, since the Approver reads the result
    too."""
    if cant_run is not None:
        return cant_run
    if simulation is not None and simulation.state == "not_run" and simulation.said:
        return simulation.said
    if simulation is not None and simulation.state == "not_finished":
        return NOT_FINISHED
    if simulation is not None and any(c.verdict == "failed" for c in simulation.cases):
        return check_words("every_scenario_passed", False)
    return CHECKED if can_deploy else CHECKED_ONLY


def flagged(stops: Sequence[str], maker: str | None) -> str:
    """Why a change can't be deployed, with the checker's words for each stop. Only the person
    who made the copy can edit it, so they read the next step and anyone else reads who can.
    `maker` is None when the reader made it."""
    step = EDIT_TO_FIX if maker is None else f"Only {maker} can edit it in n8n."
    return " ".join([FLAGGED, *stops, step])


def kept_as_draft(number: int) -> str:
    return KEPT_AS_DRAFT.format(number=number)


def changing(name: str, since: datetime, zone: str, now: datetime) -> str:
    """Since a time on the day it was opened, else since its day and time."""
    at, today = since.astimezone(ZoneInfo(zone)), now.astimezone(ZoneInfo(zone))
    when = f"{at:%H:%M}" if at.date() == today.date() else f"{at:%a} {at.day} {at:%b}, {at:%H:%M}"
    return f"{name} is changing it in n8n since {when}."


def only_the_opener(name: str) -> str:
    return f"Only {name}, who made the copy, can press Done."


type ChangeState = Literal[
    "open",
    "read_back",
    "checked",
    "sent",
    "approved",
    "tried",
    "live",
    "test_failed",
    "declined",
    "abandoned",
]
type EndedWhy = Literal["declined", "expired", "stale", "abandoned"]
OVER: Final[frozenset[ChangeState]] = frozenset({"live", "test_failed", "declined", "abandoned"})
REOPENS: Final[frozenset[ChangeState]] = frozenset({"open", "read_back", "checked"})
"""The states its opener can go back to change the copy from."""
DISCARDS: Final[frozenset[ChangeState]] = frozenset({"open", "read_back", "checked", "sent"})


# One change, as it is kept


@dataclass(frozen=True)
class ChangeRow:
    change_id: str
    use_case_id: str
    name: str
    base_version: int
    base_digest: str
    opened_by: UserId
    opened_at: datetime
    copy_id: str | None
    """Its copy in the sandbox n8n. None for one that goes back to an earlier version, until
    someone opens it there."""
    document: dict[str, Any] | None
    digest: str | None
    grade: Grade | None
    findings: tuple[str, ...]
    read_back_at: datetime | None
    sent_by: UserId | None
    sent_at: datetime | None
    approval_id: str | None
    approved_at: datetime | None
    tried_at: datetime | None
    test_run_id: str | None
    test_draft: str | None
    live_at: datetime | None
    live_version: int | None
    stays_paused: bool
    test_failed_at: datetime | None
    problem: str | None
    ended_at: datetime | None
    ended_why: EndedWhy | None
    reason: str | None
    copy_removed_at: datetime | None
    back_to: int | None = None
    """The earlier version it is, word for word: Roll back to a version that needs two Approvers
    (ADR 0070, section 4). None once an edit or a fix may have changed it."""
    started_from: int | None = None
    """The earlier version such a change started from. It stays, whatever changed since."""
    renames: tuple[Rename, ...] = ()
    """Use react/react: each moved repository it reads by its new name, and nothing else changed
    (ADR 0065, amended 18 Dec 2026). Empty once someone opened it in n8n."""
    deploy: Deploy | None = None
    """Its newest deploy, which holds where it stands from Deploy to live on."""


ON_ITS_WAY: Final[Mapping[str, ChangeState]] = {
    "pressed": "sent",
    "waiting": "sent",
    "approved": "approved",
    "approval_off": "approved",
    "approval_not_needed": "approved",
    "moved": "tried",
    "tested": "tried",
    "on": "live",
    "test_failed": "test_failed",
    "failed": "test_failed",
    "declined": "declined",
    "withdrawn": "abandoned",
    "expired": "abandoned",
}
"""A change's state while its deploy says where it stands, until the change keeps the outcome."""


def practice_waits(simulation: SimulationView) -> str | None:
    """Why Deploy to live waits for the candidate's practice, or None when it doesn't. Its try
    runs, as a fresh change's does, or it has no try on the facts as they are now. One an older
    grade graded runs again at the change's first read, so only one whose facts can't be read
    now stays that way, and each read tries again (I27)."""
    match simulation.state:
        case "running":
            return SIMULATING
        case "not_started":
            return CANT_READ_DETAILS
        case _:
            return None


def change_state(row: ChangeRow, simulating: bool) -> ChangeState:
    """One state for each change, from what was kept and its deploy: the same words everywhere.
    `simulating` says its candidate is still being tried on practice systems."""
    if row.ended_why == "declined":
        return "declined"
    if row.ended_at is not None:
        return "abandoned"
    if row.live_at is not None:
        return "live"
    if row.test_failed_at is not None:
        return "test_failed"
    if row.deploy is not None:
        return ON_ITS_WAY[row.deploy.state]
    if row.read_back_at is not None:
        return "read_back" if simulating else "checked"
    return "open"


STATE_WORDS: Final[Mapping[ChangeState, str]] = {
    "open": OPEN,
    "read_back": READ_BACK,
    "sent": SENT,
    "approved": APPROVED,
    "tried": APPROVED,
    "test_failed": TEST_FAILED,
    "declined": DECLINED,
}
ENDED_WORDS: Final[Mapping[str, str]] = {
    "expired": EXPIRED,
    "stale": STALE,
    "abandoned": DISCARDED,
}
UNTIL_YES: Final[frozenset[ChangeState]] = frozenset({"sent"})
MEANWHILE: Final[frozenset[ChangeState]] = frozenset(
    {"open", "sent", "tried", "test_failed", "declined"}
)
"""The states whose words end with what runs meanwhile. A dropped change's words do too, unless
it went stale or the platform kept why it was dropped."""


def and_meanwhile(
    words: str,
    life: Lifecycle | None,
    base: int,
    until_yes: bool = False,
    open_: bool = False,
    both: bool = False,
) -> str:
    """The words, then what runs meanwhile as the workflow's lifecycle says: the version in use
    keeps running only while the workflow is on."""
    match life:
        case On() if open_:
            then = KEEPS_RUNNING_UNTIL_DEPLOYED
        case On():
            until = KEEPS_RUNNING_UNTIL_BOTH if both else KEEPS_RUNNING_UNTIL_YES
            then = (until if until_yes else KEEPS_RUNNING).format(base=base)
        case Paused():
            then = STAYS_PAUSED
        case ChangedOutside():
            then = STAYS_TURNED_OFF
        case Draft() | Deleted() | None:
            return words
    return f"{words} {then}"


def in_short_of(changes: Sequence[str], summary: str = "") -> str:
    """The Teams card's In short: the workflow's own summary when there is one, then what changed,
    as the approval page has them. It shows on the card once decided too, so it says nothing that
    stops being true then, such as what runs meanwhile: the card's own asking line says that.
    Each line is whole, so only as many as fit the card are named, and the rest are counted."""
    lead = f"{summary} " if summary else ""

    def told(shown: int) -> str:
        more = len(changes) - shown
        rest = [f"And {more} more. Open the request to see them all."] if more else []
        return " ".join([*changes[:shown], *rest])

    shown = min(len(changes), CARD_CHANGES)
    while shown > 1 and len(lead) + len(told(shown)) > CARD_SUMMARY_LIMIT:
        shown -= 1
    return f"{lead}{told(shown)}"


def said(row: ChangeRow, state: ChangeState, life: Lifecycle | None) -> str:
    """The change's words, the same wherever they show. `life` is its workflow's lifecycle now."""
    deploy = row.deploy
    match state:
        case "live":
            return (LIVE_PAUSED if row.stays_paused else LIVE).format(live=row.live_version)
        case "approved" | "tried" if deploy is not None and deploy.gave_up:
            return NOT_TRIED
        case "approved" | "tried" if deploy is not None and deploy.approval == "off":
            return APPROVAL_OFF
        case "approved" | "tried" if deploy is not None and deploy.approval == "not_needed":
            return NOT_NEEDED
        case "abandoned" if row.ended_why == "abandoned" and row.reason:
            return row.reason
        case "abandoned" if row.ended_why == "stale":
            return STALE if row.back_to is None else BACK_STALE
        case "abandoned":
            words = ENDED_WORDS[row.ended_why or "abandoned"]
        case "test_failed":
            words = row.problem or TEST_FAILED
        case "read_back" if row.back_to is not None:
            return GOING_BACK.format(version=row.back_to)
        case _ if state in MEANWHILE:
            words = STATE_WORDS[state]
        case _:
            return STATE_WORDS[state]
    both = deploy is not None and deploy.needs == TWO
    return and_meanwhile(words, life, row.base_version, state in UNTIL_YES, state == "open", both)


def what_changes(row: ChangeRow, base: Mapping[str, Any]) -> list[str]:
    """What differs from the version in use, `base`, led by the version it goes back to."""
    assert row.document is not None
    back = [] if row.back_to is None else [GOES_BACK.format(version=row.back_to)]
    back += [RENAMES.format(now=m.moved_to, was=m.repository) for m in row.renames]
    before = sites_we_set(base)
    ours = [
        f"The platform set the Site in “{block}” to {site}."
        for block, site in sites_we_set(row.document)
        if (block, site) not in before
    ]
    return [*back, *changes_between(base, row.document), *ours]


AFTER_YES: Final[Mapping[ChangeState, AfterYes]] = {
    "approved": "approved",
    "tried": "testing",
    "live": "live",
    "test_failed": "test_failed",
    "declined": "ended",
    "abandoned": "ended",
}


def after_yes(row: ChangeRow, life: Lifecycle | None) -> AfterYesView:
    """Where the change stands after its yes, in the words its workflow's page says. A yes the
    set-up job hasn't brought to the change yet reads as approved."""
    state = change_state(row, False)
    if state not in AFTER_YES:
        state = "approved"
    return AfterYesView(state=AFTER_YES[state], words=said(row, state, life))


def candidate_of(
    copy: Mapping[str, Any],
    live: Mapping[str, Any],
    keys: Mapping[str, MadeKey],
    use_case_id: str,
    note: NoteLine | None = None,
) -> dict[str, Any]:
    """The copy as the platform would run it: the copy's name, blocks, links and the settings a
    sandbox copy keeps, with the live version's other settings and the pinned output of each
    block it still has, Record the run after each trigger, the note's lines saying who made it,
    who changed it and when its steps ask an Approver, and what the sandbox form took out and the
    platform's keys put back (ADR 0058, point 2). Each block a test run would run for real is
    pinned before an approval binds the candidate's digest, so the deploy's test run writes the
    pins with it (DG-PIN)."""
    kept = hidden_back(copy, live)
    nodes = [
        {key: value for key, value in node.items() if key != "credentials"}
        for node in cast(list[Mapping[str, Any]], kept.get("nodes") or [])
    ]
    names = {str(node.get("name")) for node in nodes}
    pins = cast(Mapping[str, Any], live.get("pinData") or {})
    settings = cast(Mapping[str, Any], live.get("settings") or {})
    document: dict[str, Any] = {
        "name": kept.get("name"),
        "nodes": nodes,
        "connections": kept.get("connections") or {},
        "settings": {**deepcopy(dict(settings)), **sandbox_form(copy)["settings"]},
    }
    if kept_pins := {name: deepcopy(pin) for name, pin in pins.items() if name in names}:
        document["pinData"] = kept_pins
    if note is not None:
        document = with_note_line(document, note)
    recorded = with_approval_line(record_runs(document, use_case_id))
    return pin_for_tests(attach_keys(recorded, keys))


# The copy in the sandbox n8n


class ChangeCopies:
    """Every call this module makes to the gateway for a change's copy, owned by the change and
    keyed by the digest of the version it was copied from. The owner keeps it apart from every
    other change's copy and every drafted workflow's, even one of the same digest."""

    def __init__(self, gateway: Copying) -> None:
        self._gateway = gateway

    async def make(
        self, change_id: str, digest: str, live: Mapping[str, Any]
    ) -> DraftCopyOut | SandboxRefused | SandboxDidntAnswer:
        return await self._gateway.make_draft_copy(copy_owner("change", change_id), digest, live)

    async def move(
        self, change_id: str, digest: str, email: str
    ) -> DraftCopyOut | NoSandboxAccount | SandboxDidntAnswer | None:
        return await self._gateway.move_draft_copy(copy_owner("change", change_id), digest, email)

    async def back_in_space(
        self, change_id: str, digest: str, held: HeldCopyOut, email: str
    ) -> BackInSpace:
        owner = copy_owner("change", change_id)
        return await back_in_space(self._gateway, owner, digest, held, email)

    async def put(
        self, change_id: str, digest: str, version: Mapping[str, Any], copy_id: str
    ) -> DraftCopyOut | SandboxRefused | SandboxDidntAnswer:
        """The copy changed in place to `version`, wherever it sits, as Done or a person's
        space left it."""
        owner = copy_owner("change", change_id)
        return await self._gateway.make_draft_copy(owner, digest, version, copy_id, adopt=True)

    async def give_back(self, change_id: str, digest: str, copy_id: str) -> bool:
        """Moves the copy out of the person's space into the gateway's own, so they can't change
        it any more. False when the sandbox didn't answer."""
        owner = copy_owner("change", change_id)
        return await self._gateway.return_draft_copy(owner, digest, copy_id) is None

    async def read(
        self, change_id: str, digest: str, copy_id: str
    ) -> HeldCopyOut | SandboxDidntAnswer | None:
        return await self._gateway.draft_copy(copy_owner("change", change_id), digest, copy_id)

    async def remove(self, change_id: str, digest: str, copy_id: str) -> bool:
        owner = copy_owner("change", change_id)
        return await self._gateway.remove_draft_copy(owner, digest, copy_id) is None


# What the routes answer


class ChangeView(WireModel):
    """A change to a live workflow, made in the sandbox n8n (ADR 0058, decision 5)."""

    change_id: str
    use_case_id: str
    name: str = Field(description="The workflow's name.")
    state: ChangeState = Field(
        description="open: the copy is open in n8n. read_back: Done read it back, and it "
        "is being tried on practice copies. checked: it can be deployed to live. sent: its "
        "deploy waits for an Approver. approved: an Approver said yes, or approval was off, and "
        "it is going into n8n. tried: its check, which writes nothing, is under way. live: it "
        "is the version in use. test_failed: the check didn't pass, or it didn't go live, so "
        "the live version stays. declined: an Approver said no. abandoned: dropped, with said."
    )
    said: str = Field(description="The state in code's own words.")
    base_version: int = Field(description="The version in use it was made from.")
    opened_by: UserId
    opened_by_name: str
    opened_at: datetime
    editor_url: str | None = Field(
        description="The copy in n8n's editor, for the person who opened it, while it is open."
    )
    changes: list[str] = Field(
        description="What differs from the live version, in plain words, once it is read back."
    )
    grade: Grade | None = Field(description="The safety checker's grade, once it is read back.")
    findings: list[str] = Field(description="Why it isn't safe, in the checker's words.")
    simulation: SimulationView | None = Field(
        description="Its scenarios on practice copies, once it is read back."
    )
    approval_id: str | None = Field(
        description="Its deploy approval, once Deploy to live asked an Approver."
    )
    live_version: int | None = Field(description="The version it went live as.")
    back_to: int | None = Field(
        default=None,
        description="The earlier version it goes back to, as it was: Roll back to a version that "
        "needs two Approvers (ADR 0070). It has no copy in n8n until someone opens it there. Null "
        "for any other change, and once an edit or a fix changed it.",
    )
    renames: list[RepositoryMoveView] = Field(
        default_factory=list[RepositoryMoveView],
        description="Use react/react: each moved repository it reads by its new name, with nothing "
        "else changed (ADR 0065, amended 18 Dec 2026). Empty for any other change, and once "
        "someone opened it in n8n.",
    )
    reason: str | None = Field(description="Why an Approver declined it, from the short list.")
    can_done: bool = Field(description="Whether you can press Done now: you opened it.")
    can_deploy: bool = Field(description="Whether you can press Deploy to live now.")
    why_not_deploy: str | None = Field(
        description="Why Deploy to live can't be pressed now, in words to show."
    )
    approval_off: bool = Field(
        description="Approval is off, so Deploy to live puts it live with no Approver."
    )
    needs: DeployNeedsView | None = Field(
        default=None,
        description="How many Approvers a press asks now, and why when it is two. Null when there "
        "is no version to deploy.",
    )
    can_discard: bool = Field(description="Whether you can discard it now.")
    checks: list[CheckView] = Field(
        default_factory=list[CheckView],
        description="Checks before deploy, as the draft card shows them (DG15): one line per "
        "place it reads or posts to and per system n8n's own blocks call. Only once it is "
        "checked and passes the safety check.",
    )
    fixed: list[str] = Field(
        description="What Fix it for me set, one line for each block it changed, while the "
        "candidate is the version it kept (ADR 0055, amended 13 Dec 2026). Help for the reader, "
        "never the check: changes still lists everything that differs from the version in use.",
    )
    refinement: RefinementView | None = Field(
        default=None,
        description="Fix it for me on practice copies (ADR 0055, amended 9 Dec 2026): offered "
        "to an Operator once a checked candidate failed a case there, or how the fix of this "
        "candidate, or of the one it came from, stands. Its revision is always null.",
    )


class WorkflowChangeOut(WireModel):
    """Whether you can make a sandbox copy of the workflow to change it, and its newest change."""

    use_case_id: str
    sandbox: Literal["available", "unavailable"] = Field(
        description="available where an n8n with its editor is linked: a live workflow "
        "changes only with Open in n8n, and nothing opens it in the platform's n8n. "
        "unavailable where there is none, as on Azure today (ADR 0058, decision 6)."
    )
    can_change: bool = Field(
        description="Whether Open in n8n to change works for you now. It also opens your "
        "own change again to change it more."
    )
    why_not: str | None = Field(description="Why not, in words to show. Null when you can.")
    change: ChangeView | None = Field(description="Its newest change, if it has one.")


# What the changes reach


class Rules(Protocol):
    async def todays_rules(self) -> Team: ...


class RefineSide(Protocol):
    """Fix it for me on a change's practice cases (`change_refinements.py`)."""

    async def view(
        self,
        row: ChangeRow,
        state: ChangeState,
        simulation: SimulationView | None,
        viewer: Principal,
    ) -> RefinementView | None: ...

    async def working(self, change_id: str) -> bool:
        """Whether Fix it for me is working on the change now."""
        ...

    async def fixed(self, change_id: str, digest: str | None) -> list[str]: ...


@dataclass(frozen=True)
class _Live:
    """The version in use, as a change starts from it."""

    use_case_id: str
    name: str
    version: int
    document: dict[str, Any]
    draft: bool = False
    """A Planner-built draft, not live yet: Done keeps its read-back as the draft's next
    version (ADR 0058, amended 9 Dec 2026)."""


_LIVE = """
    SELECT u.engine, u.draft, u.deleted_at, u.deleted_in_n8n_at, u.current_version,
           v.template, v.name, v.document,
           u.made_in_n8n_by IS NULL AND EXISTS (
               SELECT 1 FROM builder.use_case_cards c
               WHERE c.use_case_id = v.use_case_id AND c.version = v.version
           ) AS laid_out
    FROM builder.use_cases u
    JOIN builder.use_case_versions v
      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
    WHERE u.use_case_id = %s
"""


async def _live(conn: Connection, use_case_id: str) -> _Live | Refused | NotFound:
    row = await (await conn.execute(_LIVE, (use_case_id,))).fetchone()
    if row is None or row["deleted_at"] is not None:
        return NotFound()
    if row["template"] == SOFTWARE_WATCHLIST.key:
        return Refused(SOFTWARE_PAGE)
    if row["engine"] != "own" or row["document"] is None:
        return Refused(NOT_OWN)
    if row["deleted_in_n8n_at"] is not None:
        return Refused(GONE)
    if row["draft"] and not row["laid_out"]:
        return Refused(NOT_FROM_HERE)
    return _Live(
        use_case_id,
        row["name"],
        int(row["current_version"]),
        row["document"],
        draft=bool(row["draft"]),
    )


class Changes:
    def __init__(
        self,
        db: Database,
        approvals: DeployApprovals,
        editors: Editors | None,
        sandbox: Copying | None,
        simulations: Simulations,
        rules: Rules,
        deploys: Deploys,
        time_zone: str,
        places: Places | None = None,
        schedules: ScheduleBook | None = None,
    ) -> None:
        self._db = db
        self._places = places
        self._schedules = schedules
        self._approvals = approvals
        self._editors = editors
        self._copies = None if sandbox is None else ChangeCopies(sandbox)
        self._simulations = simulations
        self._rules = rules
        self._deploys = deploys
        self._zone = time_zone
        self._cards = CardLibrary(db)
        self._when_draft_changed: list[Callable[[str], Awaitable[None]]] = []
        self._wake = asyncio.Event()
        self._refinements: RefineSide | None = None

    def serve_refinements(self, refinements: RefineSide) -> None:
        """Fix it for me on practice systems, bound once both are built."""
        self._refinements = refinements

    def when_draft_changed(self, hook: Callable[[str], Awaitable[None]]) -> None:
        """Called after Done kept a draft's next version, as Deploy to live ends a Planner
        layout's request that waits for the version before (I1, as I8 does for a saved time)."""
        self._when_draft_changed.append(hook)

    @property
    def offered(self) -> bool:
        """A sandbox n8n with its editor is linked (ADR 0058, decision 6)."""
        return self._copies is not None and self._editors is not None and self._editors.offered

    # What people see and do

    async def of_workflow(self, use_case_id: str, viewer: Principal) -> WorkflowChangeOut | None:
        async with self._db.connection("builder") as conn:
            live = await _live(conn, use_case_id)
            newest = await _newest(conn, use_case_id)
        if isinstance(live, NotFound):
            return None
        row = None if newest is None else await self._settled(newest.change_id)
        why_not = await self._why_not_open(live, row, viewer)
        return WorkflowChangeOut(
            use_case_id=use_case_id,
            sandbox="available" if self.offered else "unavailable",
            can_change=why_not is None,
            why_not=why_not,
            change=None if row is None else await self._view_of(row, viewer),
        )

    async def view(self, change_id: str, viewer: Principal) -> ChangeView | NotFound:
        row = await self._settled(change_id)
        return NotFound() if row is None else await self._view_of(row, viewer)

    async def open(
        self, use_case_id: str, person: Principal
    ) -> ChangeView | Refused | Forbidden | NotFound | Unavailable:
        """Make a sandbox copy to change: the version in use copied into the sandbox n8n and moved
        into the person's own space there. Their own change opens again to change it more, its
        copy back in their space as Done left it, or, while its candidate is the version Fix it
        for me kept, changed in place to that version first, so the fix isn't lost (I15). The row
        goes in only once the copy is in their space, under the change's own lock, never the
        workflow's, so a pause never waits for the sandbox."""
        if not self.offered:
            return Refused(NO_SANDBOX)
        assert self._editors is not None and self._copies is not None
        editing = await self._editors.editing(person.user_id)
        if not isinstance(editing, CanEdit):
            return cant_edit(editing, person)
        async with self._db.connection("builder") as conn:
            before = await _open_change(conn, use_case_id)
        if before is not None:
            await self._settle(before)
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"change:{use_case_id}", alone=True)
            live = await _live(uow.conn, use_case_id)
            if isinstance(live, NotFound | Refused):
                return live
            current = await _open_change(uow.conn, use_case_id, lock=True)
            if current is not None:
                current = await self._with_deploy(current)
                refused = await self._not_yours(current, person)
                if refused is not None:
                    return refused
                copy_id = current.copy_id
                if copy_id is None:
                    assert current.document is not None
                    made = await self._copies.make(
                        current.change_id, current.base_digest, current.document
                    )
                    if isinstance(made, SandboxRefused):
                        return Refused(f"{COPY_REFUSED} {findings_of(made)[0]}")
                    if isinstance(made, SandboxDidntAnswer):
                        return Unavailable(SandboxDown().words)
                    copy_id = made.workflow_id
                    # Kept at once, so a step that fails below never leaves a copy nobody removes.
                    await uow.conn.execute(
                        "UPDATE builder.changes SET copy_id = %s WHERE change_id = %s",
                        (copy_id, current.change_id),
                    )
                    current = replace(current, copy_id=copy_id)
                held = await self._copies.read(current.change_id, current.base_digest, copy_id)
                if isinstance(held, SandboxDidntAnswer):
                    return Unavailable(NOT_OPENED)
                if held is None:
                    await _ended(uow.conn, current.change_id, "abandoned", COPY_GONE, uow.now)
                    self._wake.set()
                    return Refused(COPY_GONE)
                if current.document is not None and await _a_fix_kept(uow.conn, current):
                    fixed = await self._with_the_fix(current, current.document, held)
                    if not isinstance(fixed, HeldCopyOut):
                        return fixed
                    held = fixed
                put = await self._into_space(uow.conn, current, held, editing.email)
                if put is not None:
                    return put
                await uow.conn.execute(
                    "UPDATE builder.changes SET document = NULL, digest = NULL, grade = NULL,"
                    " findings = NULL, read_back_at = NULL, back_to = NULL, renames = NULL"
                    " WHERE change_id = %s",
                    (current.change_id,),
                )
                change_id = current.change_id
            else:
                change_id = new_id("chg")
                base_digest = workflow_digest(live.document)
                made = await self._copies.make(change_id, base_digest, live.document)
                if isinstance(made, SandboxRefused):
                    return Refused(f"{COPY_REFUSED} {findings_of(made)[0]}")
                if isinstance(made, SandboxDidntAnswer):
                    return Unavailable(SandboxDown().words)
                match await self._copies.move(change_id, base_digest, editing.email):
                    case DraftCopyOut(workflow_id=copy_id):
                        pass
                    case NoSandboxAccount():
                        await self._copies.remove(change_id, base_digest, made.workflow_id)
                        return Refused(SANDBOX_NOT_MADE)
                    case SandboxDidntAnswer() | None:
                        await self._copies.remove(change_id, base_digest, made.workflow_id)
                        return Unavailable(NOT_OPENED)
                await uow.conn.execute(
                    "INSERT INTO builder.changes (change_id, use_case_id, name, base_version,"
                    " base_digest, opened_by, opened_at, copy_id)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        change_id,
                        use_case_id,
                        live.name,
                        live.version,
                        base_digest,
                        person.user_id,
                        uow.now,
                        copy_id,
                    ),
                )
                log.info("%s opened change %s of %s", person.user_id, change_id, use_case_id)
        return await self._viewed(change_id, person)

    async def go_back(
        self, use_case_id: str, version: int, person: Principal
    ) -> ChangeView | Refused | NotFound:
        """Roll back through Deploy to live, for a version that needs two Approvers (ADR 0070,
        section 4): a change that holds that earlier version, word for word, tried on practice
        systems as Done does. It needs no sandbox copy. Deploy to live then asks its Approvers.
        Asked again while it is open, it answers the same. Only a version that was live
        through the platform, as Roll back itself asks."""
        async with self._db.connection("builder") as conn:
            before = await _open_change(conn, use_case_id)
        if before is not None:
            await self._settle(before)
        team = await self._rules.todays_rules()
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"change:{use_case_id}", alone=True)
            live = await _live(uow.conn, use_case_id)
            if isinstance(live, NotFound | Refused):
                return live
            if live.draft:
                return Refused(DRAFT_DEPLOYS_ITSELF)
            current = await _open_change(uow.conn, use_case_id, lock=True)
            if current is None:
                document = await _was_live(uow.conn, use_case_id, version)
                if document is None or version >= live.version:
                    return Refused(DONT_GO_BACK.format(version=version))
                candidate = pin_for_tests(document)
                graded = grade(candidate, team.error_workflow, team.time_zone, team.known)
                if graded.grade != "can_run":
                    return Refused(" ".join([FLAGGED, *[f.text for f in graded.stops][:1]]))
                change_id = new_id("chg")
                await uow.conn.execute(
                    "INSERT INTO builder.changes (change_id, use_case_id, name, base_version,"
                    " base_digest, opened_by, opened_at, back_to, started_from, document, digest,"
                    " grade, findings, read_back_at)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        change_id,
                        use_case_id,
                        live.name,
                        live.version,
                        workflow_digest(live.document),
                        person.user_id,
                        uow.now,
                        version,
                        version,
                        json(candidate),
                        workflow_digest(candidate),
                        graded.grade,
                        json([f.text for f in graded.findings]),
                        uow.now,
                    ),
                )
                claimed = await self._simulations.claim(uow.conn, candidate, uow.now)
                log.info(
                    "%s goes back to version %d of %s, as change %s",
                    person.user_id,
                    version,
                    use_case_id,
                    change_id,
                )
            elif current.back_to == version:
                change_id, claimed = current.change_id, None
            else:
                current = await self._with_deploy(current)
                refused = await self._not_yours(current, person)
                return refused or Refused(CHANGE_OPEN)
        await self._simulations.start(claimed)
        return await self._viewed(change_id, person)

    async def rename(self, use_case_id: str, person: Principal) -> ChangeView | Refused | NotFound:
        """Use react/react (ADR 0065, amended 18 Dec 2026): a change that holds the version in use
        with each repository that moved on GitHub read by its new name, and nothing else changed,
        tried on practice systems as Done does. It needs no sandbox copy. Deploy to live then asks
        as for any change, and the version it makes says how it was made. Asked again while it is
        open, it answers the same."""
        async with self._db.connection("builder") as conn:
            before = await _open_change(conn, use_case_id)
        if before is not None:
            await self._settle(before)
        team = await self._rules.todays_rules()
        cards = {c.card_id: c for c in await self._cards.list()}
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"change:{use_case_id}", alone=True)
            live = await _live(uow.conn, use_case_id)
            if isinstance(live, NotFound | Refused):
                return live
            if live.draft:
                return Refused(DRAFT_DEPLOYS_ITSELF)
            current = await _open_change(uow.conn, use_case_id, lock=True)
            found = await moves_of(uow.conn, use_case_id)
            if current is not None:
                if not current.renames:
                    current = await self._with_deploy(current)
                    return await self._not_yours(current, person) or Refused(CHANGE_OPEN_FIRST)
                if (was := stale(current.renames, found)) is not None:
                    return Refused(moved_again(was))
                change_id, claimed = current.change_id, None
            else:
                moves = {m.repository: m.moved_to for m in found}
                if not moves:
                    return Refused(NOTHING_MOVED)
                before = workflow_report(SetUp("n8n", live.document, cards), team)
                reading = frozenset(
                    t.block.text
                    for t in before.touches
                    if t.action == "reads"
                    and t.place is not None
                    and t.place.text.casefold() in moves
                )
                candidate = pin_for_tests(renamed(live.document, moves, reading))
                report = workflow_report(SetUp("n8n", candidate, cards), team)
                read = {p.value.casefold() for p in places_named(report.touches)}
                if left := sorted(set(moves) & read):
                    return Refused(NOT_RENAMED.format(was=left[0]))
                graded = grade(candidate, team.error_workflow, team.time_zone, team.known)
                if graded.grade != "can_run":
                    return Refused(" ".join([FLAGGED, *[f.text for f in graded.stops][:1]]))
                change_id = new_id("chg")
                renames = [
                    {"repository": m.repository, "moved_to": m.moved_to, "id": m.id} for m in found
                ]
                await uow.conn.execute(
                    "INSERT INTO builder.changes (change_id, use_case_id, name, base_version,"
                    " base_digest, opened_by, opened_at, renames, document, digest, grade,"
                    " findings, read_back_at)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        change_id,
                        use_case_id,
                        live.name,
                        live.version,
                        workflow_digest(live.document),
                        person.user_id,
                        uow.now,
                        json(renames),
                        json(candidate),
                        workflow_digest(candidate),
                        graded.grade,
                        json([f.text for f in graded.findings]),
                        uow.now,
                    ),
                )
                claimed = await self._simulations.claim(uow.conn, candidate, uow.now)
                log.info(
                    "%s (signed in as %s) uses the new names %s of %s, as change %s",
                    person.user_id,
                    real_of(person) or person.user_id,
                    renames,
                    use_case_id,
                    change_id,
                )
        await self._simulations.start(claimed)
        return await self._viewed(change_id, person)

    async def done(
        self, change_id: str, person: Principal
    ) -> ChangeView | Refused | Forbidden | NotFound | Unavailable:
        """Takes the copy out of the person's space, so nothing saved there after Done goes
        unseen, then reads it back as the change's candidate, grades it with today's rules and
        tries it on practice systems. Only its opener presses Done. Something shaped like a key
        in it, a field on one of our blocks that no layout gives it, or no change at all, comes
        back as words, and the copy goes back into their space to put right. So does a stop of
        the safety check on a Planner-built draft, whose read-back becomes its next version."""
        row = await self._settled(change_id)
        if row is None:
            return NotFound()
        if self._copies is None:
            return Refused(NO_SANDBOX)
        state = change_state(row, False)
        if state in ("read_back", "checked"):
            return await self._view_of(row, person)
        if state != "open":
            return Refused(await self._said(row, state))
        if row.opened_by != person.user_id:
            names = await self._approvals.names([row.opened_by])
            return Forbidden(only_the_opener(names[row.opened_by]))
        team = await self._rules.todays_rules()
        changer = (await self._approvals.names([person.user_id]))[person.user_id]
        async with AsyncExitStack() as held_lock:
            uow = await held_lock.enter_async_context(self._db.transaction("builder"))
            await hold_workflow(uow.conn, f"change:{row.use_case_id}", alone=True)
            locked = await _row(uow.conn, change_id, lock=True)
            if locked is None or change_state(locked, False) != "open":
                # Another Done read it back while this one waited for the lock. Its page is drawn
                # as it stands now, once the lock is let go, so its checks ask the systems about
                # its writes holding nothing (#495).
                await held_lock.aclose()
                now = await self._settled(change_id)
                return NotFound() if now is None else await self._view_of(now, person)
            assert row.copy_id is not None  # Only a copy that is open takes Done.
            if not await self._copies.give_back(change_id, row.base_digest, row.copy_id):
                return Unavailable(NOT_READ)
            held = await self._copies.read(change_id, row.base_digest, row.copy_id)
            if isinstance(held, SandboxDidntAnswer):
                return Unavailable(NOT_READ)
            if held is None:
                await _ended(uow.conn, change_id, "abandoned", COPY_GONE, uow.now)
                self._wake.set()
                return Refused(COPY_GONE)
            copy = held.document.model_dump(mode="json")
            draft = await _a_draft(uow.conn, row.use_case_id)
            if draft:
                # Done writes a draft's next version, so from here it holds the workflow's own
                # lock too, as a time saved on the draft and its Deploy to live do, and decides by
                # what it reads under that lock. A draft is never kept as a live change: one that
                # went live while Done waited for the lock, as its Deploy to live's turn on holds
                # it, is dropped, since its editor never chose to change a live workflow. One this
                # page can't keep a version of is refused.
                await hold_workflow(uow.conn, row.use_case_id, alone=True)
                if await _newer(uow.conn, locked) or not await _a_draft(uow.conn, row.use_case_id):
                    await _ended(uow.conn, change_id, "stale", None, uow.now)
                    self._wake.set()
                    return Refused(STALE)
                live = await _live(uow.conn, row.use_case_id)
                if not isinstance(live, _Live):
                    refused = live if isinstance(live, Refused) else Refused(STALE)
                    return await self._put_back(uow.conn, locked, held, person, refused)
            base = await _version_document(uow.conn, row.use_case_id, row.base_version)
            if holds_a_key(copy):
                # Never the value, nor where it is: only that the read-back was refused.
                log.warning(
                    "refused to read change %s back from the sandbox: it holds a key", change_id
                )
                return await self._put_back(uow.conn, locked, held, person, Refused(KEY_IN_N8N))
            if (unheld := unheld_on_ours(copy)) is not None:
                return await self._put_back(uow.conn, locked, held, person, Refused(unheld))
            unchanged = Refused(nothing_kept(copy, base, self._zone))
            if sandbox_digest(copy) == sandbox_digest(base):
                return await self._put_back(uow.conn, locked, held, person, unchanged)
            note = NoteLine(await made_of(uow.conn, row.use_case_id), changer)
            candidate = candidate_of(copy, base, team.known.keys, row.use_case_id, note)
            if runs_as(base, candidate):
                return await self._put_back(uow.conn, locked, held, person, unchanged)
            graded = grade(candidate, team.error_workflow, team.time_zone, team.known)
            if draft:
                if graded.grade != "can_run":
                    # It would never pass Deploy to live, and a draft has no version to go back to.
                    why = flagged([f.text for f in graded.stops], None)
                    return await self._put_back(uow.conn, locked, held, person, Refused(why))
                await self._time_set(row.use_case_id, locked.base_version, base, candidate, person)
                mark = grading_mark(team.error_workflow, team.time_zone)
                number = await _keep_as_draft(uow, locked, candidate, graded, mark, person.user_id)
                await _ended(uow.conn, change_id, "abandoned", kept_as_draft(number), uow.now)
                self._wake.set()
            await uow.conn.execute(
                "UPDATE builder.changes SET document = %s, digest = %s, grade = %s,"
                " findings = %s, read_back_at = %s WHERE change_id = %s",
                (
                    json(candidate),
                    workflow_digest(candidate),
                    graded.grade,
                    json([f.text for f in graded.findings]),
                    uow.now,
                    change_id,
                ),
            )
            claimed = await self._simulations.claim(uow.conn, candidate, uow.now)
        await self._simulations.start(claimed)
        log.info("%s read change %s back from the sandbox", person.user_id, change_id)
        if draft:
            await self._draft_changed(row.use_case_id)
        return await self._viewed(change_id, person)

    async def _maker(self, person: UserId) -> Principal | None:
        """Whoever made a change, as a schedule saved in their name names them, while they are
        still an Operator. A schedule whose owner is no longer one stops until someone takes it
        over, so then it keeps the owner it had, and the maker stays a party as an author."""
        roles = await self._approvals.roles_now(person)
        if roles is None or Role.OPERATOR not in roles:
            return None
        names = await self._approvals.names([person])
        return Principal(person, roles, names.get(person, person))

    async def _time_moved(
        self, conn: Connection, row: ChangeRow, version: int, maker: Principal
    ) -> None:
        """Saves the time the change moved as `maker`'s, while `version` is still the version in
        use, under the workflow's lock and row lock, as the page's own save takes them."""
        await hold_workflow(conn, row.use_case_id, alone=False)
        current = await (
            await conn.execute(
                "SELECT current_version FROM builder.use_cases WHERE use_case_id = %s FOR UPDATE",
                (row.use_case_id,),
            )
        ).fetchone()
        if current is None or current["current_version"] != version:
            return
        before = await _version_document(conn, row.use_case_id, row.base_version)
        after = await _version_document(conn, row.use_case_id, version)
        await self._time_set(row.use_case_id, version, before, after, maker)

    async def _time_set(
        self,
        use_case_id: str,
        version: int,
        before: Mapping[str, Any],
        after: Mapping[str, Any],
        person: Principal,
    ) -> None:
        """A time changed in the sandbox is saved as a time saved on the page is, so whoever
        changed it owns the schedule and When names them (walk, 12 Dec 2026): a draft's at Done,
        a live workflow's once the change is the version in use. The new time is their work
        alone in `version` (ADR 0061, amended for I28). Called under the workflow's lock, as the
        page's save is, so no other save comes between. A save that fails fails the step that
        called it."""
        now = schedule_of(after, self._zone)
        if self._schedules is None or now is None or now == schedule_of(before, self._zone):
            return
        await self._schedules.save(UseCaseId(use_case_id), now, person)

    async def keep_refined(
        self,
        change_id: str,
        digest: str,
        document: Mapping[str, Any],
        by: UserId,
        marked: Callable[[Connection, str], Awaitable[None]],
    ) -> str | Refused:
        """A fix made on practice systems as the change's next read-back (ADR 0055, amended 9
        Dec 2026): it replaces the candidate, is graded under today's rules and tried on practice
        systems again, as Done does. Only while the change is checked and still holds the
        candidate `digest` the fix started from, and only when the safety checker grades it
        safe. Who asked for the fix, `by`, is a party to its Deploy to live, by the fix's own
        record that `marked` keeps in the same transaction, so a fixed candidate is never left
        unmarked.
        Its digest, or why not."""
        found = await self._row(change_id)
        if found is None:
            return Refused(NOT_CHECKED_NOW)
        team = await self._rules.todays_rules()
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"change:{found.use_case_id}", alone=True)
            locked = await _row(uow.conn, change_id, lock=True)
            assert locked is not None
            locked = await self._with_deploy(locked)
            if locked.digest != digest or change_state(locked, False) != "checked":
                return Refused(NOT_CHECKED_NOW)
            candidate = dict(document)
            graded = grade(candidate, team.error_workflow, team.time_zone, team.known)
            if graded.grade != "can_run":
                return Refused(FLAGGED)
            refined = workflow_digest(candidate)
            await uow.conn.execute(
                "UPDATE builder.changes SET document = %s, digest = %s, grade = %s,"
                " findings = %s, read_back_at = %s, back_to = NULL, renames = NULL"
                " WHERE change_id = %s",
                (
                    json(candidate),
                    refined,
                    graded.grade,
                    json([f.text for f in graded.findings]),
                    uow.now,
                    change_id,
                ),
            )
            await marked(uow.conn, refined)
            claimed = await self._simulations.claim(uow.conn, candidate, uow.now)
        await self._simulations.start(claimed)
        log.info("change %s: a fix asked by %s is its candidate now", change_id, by)
        return refined

    async def deploy(self, change_id: str, person: Principal) -> ChangeView | Refused | NotFound:
        """Deploy to live, once its scenarios ran and it passes the safety check. Its parties are
        the person who changed the copy and the person who pressed. It holds the change's lock,
        as Open and Done do, so the deploy names the candidate the change holds as it is pressed.
        Pressing again while it is on its way is refused with where it stands, unless it needs no
        Approver since, when it goes at once, or a step gave up, when it is tried again
        (`Deploys.press`)."""
        row = await self._settled(change_id)
        if row is None:
            return NotFound()
        await self._catch_up(row)
        # Its writes are asked about before the lock, and the checks inside only look them up
        # (#495).
        writes = await read_writes(self._places, [row.document])
        # So is whether one waiting for an Approver now needs none. The press works it out again.
        at_once = await self._needs_nobody_now(row, person.user_id)
        async with self._db.holding("builder", f"change:{row.use_case_id}") as uow:
            found = await _row(uow.conn, change_id, lock=True)
            assert found is not None
            locked = await self._with_deploy(found)
            waits = await self._practice_waits(locked)
            state = change_state(locked, waits is not None)
            checks = await self._checks(locked, state, writes, at_once)
            why = await self._why_not_deploy(locked, state, checks, person, waits, at_once)
            if why is not None:
                return Refused(why)
            if locked.renames and (
                was := stale(locked.renames, await moves_of(uow.conn, locked.use_case_id))
            ):
                return Refused(moved_again(was))
            assert locked.document is not None and locked.digest is not None
            if workflow_digest(locked.document) != locked.digest:
                log.error("change %s no longer matches its digest", change_id)
                return Refused(COPY_GONE)
            pressed = await self._deploys.press(
                Pressing(
                    use_case_id=locked.use_case_id,
                    subject_id=change_id,
                    revision=locked.base_version + 1,
                    digest=locked.digest,
                    ask=await self._ask(locked, person.user_id),
                    document=locked.document,
                ),
                person,
            )
            if isinstance(pressed, Stop):
                return Refused(pressed.words)
        log.info("%s pressed Deploy to live on change %s", person.user_id, change_id)
        return await self._viewed(change_id, person)

    async def try_again(self, change_id: str, person: Principal) -> ChangeView | Refused | NotFound:
        """Try again on a checked change's practice run that got no answer or didn't finish, as
        an Operator may (ADR 0054, I21). Once Deploy to live was pressed its result stays (ADR
        0061). It is no regrade, so it releases no paid fix."""
        row = await self._settled(change_id)
        if row is None:
            return NotFound()
        simulation = (await self._view_of(row, person)).simulation
        if simulation is None or not simulation.can_try_again:
            return Refused(await self._simulations.not_again(simulation, None))
        assert row.digest is not None and row.document is not None
        if not await self._simulations.again(row.digest, row.document):
            return Refused(SIMULATING)
        log.info("%s tried change %s on practice systems again", person.user_id, change_id)
        return await self._viewed(change_id, person)

    async def _ask(self, row: ChangeRow, by: UserId) -> DeployAsk:
        assert row.document is not None and row.digest is not None
        async with self._db.connection("builder") as conn:
            base = await _version_document(conn, row.use_case_id, row.base_version)
            # Whose work is in the version in use, which this replaces only once it is live,
            # or in what it puts back: a deploy of their own work is never theirs to approve
            # (ADR 0061, amended for I28).
            authors = await authors_after(conn, row.use_case_id, row.base_version, row.document)
        summary = wording_of((await self._report(row)).summary)
        changes = [*what_changes(row, base), *await self._fixed(row)]
        return DeployAsk(
            drafted_id=row.change_id,
            revision=row.base_version + 1,
            digest=Digest(row.digest),
            name=CHANGE_NAME.format(name=row.name),
            in_short=in_short_of(changes, summary),
            parties=await self._parties(row, by) | authors,
            sent_by=by,
        )

    async def discard(self, change_id: str, person: Principal) -> ChangeView | Refused | NotFound:
        """Drops a change nobody has decided on yet: its waiting request is withdrawn, as a
        drafted workflow's discard does, and its copy goes. A deploy that gave up before it moved
        anything is withdrawn too. The live version is left as it is."""
        row = await self._settled(change_id)
        if row is None:
            return NotFound()
        state = change_state(row, False)
        if state in OVER:
            return await self._view_of(row, person)
        deploy = row.deploy
        stuck = deploy is not None and deploy.gave_up and deploy.state in BEFORE_THE_MOVE
        if state not in DISCARDS and not stuck:
            return Refused(DECIDED)
        if deploy is not None and deploy.approval_id is not None:
            waiting = await self._approvals.get(deploy.approval_id)
            if waiting is not None and waiting.decisions:
                return Refused(DECIDED)
        await self._approvals.withdraw_waiting(change_id)
        if stuck:
            assert deploy is not None
            await self._deploys.withdraw(deploy, person.user_id)
        await self._end(change_id, "abandoned", None)
        await self._deploys.follow(row.use_case_id)
        log.info("%s discarded change %s", person.user_id, change_id)
        return await self._viewed(change_id, person)

    # The deploy approval's change side

    def owns(self, drafted_id: str) -> bool:
        return drafted_id.startswith(CHANGE_PREFIX)

    async def approval(self, state: SetUpState, reworded: bool) -> SideApproval | None:
        row = await self._settled(state.request.drafted_id)
        if row is None or row.document is None:
            return None
        report = await self._report(row)
        return SideApproval(
            name=row.name,
            use_case_id=row.use_case_id,
            report=view_of(report, row.use_case_id, row.name),
            held=STALE if row.digest != state.request.digest else await self._held(row, report),
            after_yes=after_yes(row, await self._life_now(row, change_state(row, False))),
            change=await self._evidence(row, report),
            document=row.document,
            in_use=row.base_version,
            back_to=row.back_to,
        )

    async def held_now(self, state: SetUpState) -> str | None:
        """Why a yes can't be taken on the change today: it ended, a new version came first, it
        holds another candidate than the one the request names, or today's rules find a flag in
        it."""
        row = await self._settled(state.request.drafted_id)
        if row is None or row.document is None or row.digest != state.request.digest:
            return STALE
        return await self._held(row, await self._report(row))

    async def approved(self, approved: ApprovedSetUp) -> SetUpFinished | TryAgain:
        """The yes came: its deploy takes it on from the approval."""
        await self._deploys.decided(approved.approval_id)
        return SetUpFinished()

    async def gave_up(self, approved: ApprovedSetUp, detail: str) -> None:
        """A deploy keeps its own tries, so nothing gives up here."""

    # Deploys' subject, through BesideDeploys

    async def beside(self, deploy: Deploy) -> Beside | None:
        assert deploy.subject_id is not None
        row = await self._row(deploy.subject_id)
        if row is None or row.document is None or row.digest is None:
            return None
        if change_state(row, False) in OVER:
            return None
        return Beside(
            use_case_id=row.use_case_id,
            document=row.document,
            digest=row.digest,
            stopped_version=row.base_version,
            authors=await self._parties(row, deploy.pressed_by),
            made="repository_renamed" if row.renames else "changed",
            back_to=row.back_to,
        )

    async def ask(self, deploy: Deploy) -> DeployAsk | Stop:
        """The deploy approval for the candidate the press named, while the change holds it."""
        assert deploy.subject_id is not None
        row = await self._row(deploy.subject_id)
        if row is None or row.digest != deploy.digest or change_state(row, False) in OVER:
            return Stop(NEWER_CAME_FIRST)
        return await self._ask(row, deploy.pressed_by)

    async def went_live(self, subject_id: str, went: WentLive) -> None:
        deploy = await self._deploys.of_subject(subject_id)
        tried = None if deploy is None else deploy.test_run_id
        await self._live(subject_id, went.version, went.paused, tried)

    async def _live(
        self, change_id: str, version: int, paused: bool, test_run_id: str | None
    ) -> None:
        """Live as `version`, with the test run its deploy tried it with, which a live change
        names (changes_live_was_tried). A time the change moved is saved first, as its maker's,
        in the schedule's own transaction, and only then is the change marked live, so it is never
        live with When naming whoever set the old time (walk, 12 Dec 2026). A save that fails
        leaves it not live, and the deploys' worker tries again. A retry after a save that went
        through saves the same values again, and loses nobody: whoever owned the schedule before
        joined the version's authors in a transaction that committed before the save."""
        row = await self._row(change_id)
        maker = None if row is None or row.live_at is not None else await self._maker(row.opened_by)
        async with self._db.transaction("builder") as uow:
            if row is not None and maker is not None:
                await self._time_moved(uow.conn, row, version, maker)
            await uow.conn.execute(
                "UPDATE builder.changes SET live_at = %s, live_version = %s, stays_paused = %s,"
                " test_run_id = coalesce(test_run_id, %s) WHERE change_id = %s AND live_at IS NULL",
                (uow.now, version, paused, test_run_id, change_id),
            )
        log.info("change %s is live as version %d", change_id, version)
        self._wake.set()

    # The worker

    async def work_once(self) -> None:
        """Settles each change still going from its deploy, and removes the copy of each that is
        over."""
        async with self._db.connection("builder") as conn:
            ids = [
                str(r["change_id"])
                for r in await (
                    await conn.execute(
                        "SELECT change_id FROM builder.changes WHERE copy_removed_at IS NULL"
                        " ORDER BY opened_at"
                    )
                ).fetchall()
            ]
        for change_id in ids:
            try:
                await self._work_on(change_id)
            except Exception:
                log.exception("change %s: the worker failed", change_id)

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

    async def _work_on(self, change_id: str) -> None:
        row = await self._settled(change_id)
        if row is None:
            return
        if change_state(row, False) not in OVER:
            return
        if row.copy_id is None or (
            self._copies is not None
            and await self._copies.remove(change_id, row.base_digest, row.copy_id)
        ):
            await self._mark(change_id, "copy_removed_at = %(now)s")

    # Inside

    async def _why_not_open(
        self, live: _Live | Refused, row: ChangeRow | None, viewer: Principal
    ) -> str | None:
        if not self.offered:
            return NO_SANDBOX
        assert self._editors is not None
        if isinstance(live, Refused):
            return live.words
        # Whose change is open comes first, so someone who can't open n8n still reads who has
        # it before they are offered Discard (walk Z1, W1).
        if row is not None and change_state(row, False) not in OVER:
            refused = await self._not_yours(row, viewer)
            if refused is not None:
                return refused.words
        if Role.OPERATOR not in viewer.roles or not await self._editors.may_edit(viewer.user_id):
            return NO_ACCESS
        return None

    async def _not_yours(self, row: ChangeRow, person: Principal) -> Refused | None:
        """Why the change can't be opened again by this person: someone else has it, or it went
        for approval."""
        if change_state(row, False) not in REOPENS:
            return Refused(WAITS_NOW)
        if row.opened_by != person.user_id:
            names = await self._approvals.names([row.opened_by])
            return Refused(
                changing(names[row.opened_by], row.opened_at, self._zone, self._db.clock())
            )
        return None

    async def _into_space(
        self, conn: Connection, row: ChangeRow, held: HeldCopyOut, email: str
    ) -> Refused | Unavailable | None:
        """Moves the change's copy, as `held` read it, into the person's own space to change.
        A copy the sandbox n8n lost since it was read is made again, and kept by its new id."""
        assert self._copies is not None
        match await self._copies.back_in_space(row.change_id, row.base_digest, held, email):
            case str() as copy_id:
                pass
            case SandboxRefused() as refused:
                return Refused(f"{COPY_REFUSED} {findings_of(refused)[0]}")
            case NoSandboxAccount():
                return Refused(SANDBOX_NOT_MADE)
            case SandboxDidntAnswer() | None:
                return Unavailable(NOT_OPENED)
        if copy_id != row.copy_id:
            await conn.execute(
                "UPDATE builder.changes SET copy_id = %s WHERE change_id = %s",
                (copy_id, row.change_id),
            )
        return None

    async def _parties(self, row: ChangeRow, pressed_by: UserId) -> frozenset[UserId]:
        """Who never approves the change's Deploy to live: who changed the copy, who pressed, and
        everyone who asked a fix the change kept. For one that started from an earlier version,
        also everyone that version names, whoever only rolled back to make it too (ADR 0070)."""
        async with self._db.connection("builder") as conn:
            asked = await _fix_askers(conn, row.change_id)
            named: frozenset[UserId] = frozenset()
            if row.started_from is not None:
                named = await _named_by(conn, row.use_case_id, row.started_from)
        return frozenset({row.opened_by, pressed_by, *asked, *named})

    async def _with_the_fix(
        self, row: ChangeRow, fixed: Mapping[str, Any], held: HeldCopyOut
    ) -> HeldCopyOut | Refused | Unavailable:
        """The change's copy changed in place to the version Fix it for me kept, wherever it sits,
        and read again. One the sandbox n8n lost since is made again from that version."""
        assert self._copies is not None
        match await self._copies.put(row.change_id, row.base_digest, fixed, held.workflow_id):
            case DraftCopyOut(workflow_id=copy_id):
                pass
            case SandboxRefused() as refused:
                return Refused(f"{COPY_REFUSED} {findings_of(refused)[0]}")
            case SandboxDidntAnswer():
                return Unavailable(NOT_OPENED)
        again = await self._copies.read(row.change_id, row.base_digest, copy_id)
        if not isinstance(again, HeldCopyOut):
            return Unavailable(NOT_OPENED)
        return again

    async def _put_back(
        self,
        conn: Connection,
        row: ChangeRow,
        held: HeldCopyOut,
        person: Principal,
        refused: Refused,
    ) -> Refused | Unavailable:
        """Done kept nothing, so the copy goes back into the person's space to put right. Why
        it didn't go back, when it didn't, else why Done kept nothing."""
        if self._editors is None:
            return refused
        editing = await self._editors.editing(person.user_id)
        if not isinstance(editing, CanEdit):
            return refused
        return await self._into_space(conn, row, held, editing.email) or refused

    async def _checks(
        self, row: ChangeRow, state: ChangeState, writes: Writes, at_once: bool
    ) -> tuple[Check, ...]:
        """Checks before deploy (DG15), while a press would put it on its way live and it passes
        the safety check: each place it reads or posts to, each system n8n's own blocks call,
        through the team's keys, and each write."""
        if row.grade != "can_run" or row.document is None:
            return ()
        if not _a_press_goes(row, state, at_once):
            return ()
        report = await self._report(row)
        return await version_checks(self._places, row.document, report, writes=writes)

    async def _needs_nobody_now(self, row: ChangeRow, by: UserId) -> bool:
        """Whether a change waiting for an Approver would need none if `by` pressed now: approval
        was turned off since, or the choice moved to Ask by risk and it only reads and reports."""
        if change_state(row, False) != "sent" or row.document is None or row.digest is None:
            return False
        parties = (await self._ask(row, by)).parties
        return (await self._deploys.needs(row.document, parties)).approvers == 0

    async def _why_not_deploy(
        self,
        row: ChangeRow,
        state: ChangeState,
        checks: Sequence[Check],
        person: Principal,
        waits: str | None,
        at_once: bool,
    ) -> str | None:
        """Why Deploy to live can't be pressed now, as `person` reads it. `waits` is why it waits
        for the candidate's practice (`practice_waits`). While its deploy waits for an Approver,
        a press goes only once it needs none (`at_once`), and one whose step gave up tries
        again."""
        deploy = row.deploy
        if state in GOES_LIVE:
            async with self._db.connection("builder") as conn:
                if await _a_draft(conn, row.use_case_id):
                    # Done keeps a draft's read-back as its next version, never as a change.
                    return DRAFT_DEPLOYS_ITSELF
        going = await self._deploys.going(row.use_case_id)
        if going is not None and going.subject_id != row.change_id:
            return ANOTHER_GOING
        if (
            state == "checked"
            and self._refinements is not None
            and await self._refinements.working(row.change_id)
        ):
            return FIXING_SAID
        match state:
            case "open":
                return DONE_FIRST
            case "read_back":
                return waits or SIMULATING
            case "checked" if row.grade != "can_run":
                return await self._flagged(row, person)
            case "checked":
                return checks_wait(checks)
            case "sent" if at_once:
                return checks_wait(checks)
            case "approved" | "tried" if deploy is not None and deploy.gave_up:
                return checks_wait(checks)
            case _:
                return await self._said(row, state)

    async def _cant_run(self, row: ChangeRow, state: ChangeState, person: Principal) -> str | None:
        """Why a checked change can't run, as `person` reads it, or None when it can."""
        if state != "checked" or row.grade == "can_run":
            return None
        return await self._flagged(row, person)

    async def _flagged(self, row: ChangeRow, person: Principal) -> str:
        """Why it can't be deployed: the checker's words for each stop, graded as Done grades it
        under today's rules, never a risk note's. Then the next step, for the person who made the
        copy."""
        assert row.document is not None
        team = await self._rules.todays_rules()
        graded = grade(row.document, team.error_workflow, team.time_zone, team.known)
        if person.user_id == row.opened_by:
            return flagged([f.text for f in graded.stops], None)
        names = await self._approvals.names([row.opened_by])
        return flagged([f.text for f in graded.stops], names[row.opened_by])

    async def _held(self, row: ChangeRow, report: WorkflowReport) -> str | None:
        state = change_state(row, False)
        if state in OVER:
            return await self._said(row, state)
        if report.stops:
            return FLAGGED_NOW
        return None

    async def _said(self, row: ChangeRow, state: ChangeState) -> str:
        return said(row, state, await self._life_now(row, state))

    async def _life_now(self, row: ChangeRow, state: ChangeState) -> Lifecycle | None:
        """What runs meanwhile, for the change's own view and its approval page alike. A change
        that ended says it only while the version it was made from is still in use. Once a newer
        one went live, as a fix of the change can (ADR 0055, amended 6 Dec 2026), that version
        no longer runs."""
        if state in OVER and await self._stale(row):
            return None
        return await self._life(row)

    async def _life(self, row: ChangeRow) -> Lifecycle | None:
        async with self._db.connection("builder") as conn:
            found = await (await conn.execute(_LIFE, (row.use_case_id,))).fetchone()
        return None if found is None else lifecycle_of(found)

    async def _report(self, row: ChangeRow) -> WorkflowReport:
        """Code's report of the candidate under today's rules, as a workflow a person changed in
        n8n, which goes live only after a yes. Only a setting the version in use didn't have
        says it was set in the sandbox."""
        assert row.document is not None
        back = row.back_to
        said = (
            RENAMED_SAID
            if row.renames
            else IN_SANDBOX_SAID
            if back is None
            else FROM_VERSION_SAID.format(version=back)
        )
        cards = {c.card_id: c for c in await self._cards.list()}
        team = await self._rules.todays_rules()
        async with self._db.connection("builder") as conn:
            base = await _version_document(conn, row.use_case_id, row.base_version)
        had = {
            (s.label, s.value) for s in workflow_report(SetUp("n8n", base, cards), team).settings
        }
        report = workflow_report(SetUp("n8n", row.document, cards, said), team)
        settings = tuple(
            replace(s, said=NOT_CHANGED_SAID) if (s.label, s.value) in had else s
            for s in report.settings
        )
        return replace(report, settings=settings, approval=APPROVAL_LINE)

    async def _evidence(self, row: ChangeRow, report: WorkflowReport) -> ChangeEvidenceView:
        assert row.document is not None and row.digest is not None
        async with self._db.connection("builder") as conn:
            base = await _version_document(conn, row.use_case_id, row.base_version)
        simulation = await self._simulations.view(row.digest, False)
        names = await self._approvals.names([row.opened_by])
        checks = [
            ("every_scenario_passed", simulation.all_clear()),
            ("safety_check", report.grade == "can_run"),
        ]
        return ChangeEvidenceView(
            change_id=row.change_id,
            use_case_id=row.use_case_id,
            base_version=row.base_version,
            made_by=names[row.opened_by],
            changes=what_changes(row, base),
            fixed=await self._fixed(row),
            checks=[
                ChangeCheckView.model_validate(
                    {"check": check, "passed": passed, "words": check_words(check, passed)}
                )
                for check, passed in checks
            ],
            simulation=simulation,
        )

    async def _fixed(self, row: ChangeRow) -> list[str]:
        if self._refinements is None:
            return []
        return await self._refinements.fixed(row.change_id, row.digest)

    async def _practice_waits(self, row: ChangeRow) -> str | None:
        if row.digest is None:
            return None
        return practice_waits(await self._simulations.view(row.digest, False))

    async def _catch_up(self, row: ChangeRow) -> None:
        """A checked change's practice result that an older rule graded, or that it never got, is
        tried again at its first read or press, since a change offers Try again only for a try
        with no result (browser check of d39c9c2ae, I21). Until then it reads as a fresh change
        whose practice runs."""
        if row.digest is None or row.document is None or change_state(row, False) != "checked":
            return
        await self._simulations.catch_up(row.digest, row.document, untried=True)

    async def _row(self, change_id: str) -> ChangeRow | None:
        async with self._db.connection("builder") as conn:
            return await _row(conn, change_id)

    async def _mark(self, change_id: str, assignments: LiteralString) -> None:
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                f"UPDATE builder.changes SET {assignments} WHERE change_id = %(change_id)s",
                {"now": uow.now, "change_id": change_id},
            )

    async def _end(self, change_id: str, why: EndedWhy, reason: str | None) -> None:
        async with self._db.transaction("builder") as uow:
            await _ended(uow.conn, change_id, why, reason, uow.now)
        self._wake.set()

    async def _fail(self, change_id: str, problem: str | None) -> None:
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.changes SET test_failed_at = %s, problem = %s"
                " WHERE change_id = %s AND live_at IS NULL AND test_failed_at IS NULL"
                " AND ended_at IS NULL",
                (uow.now, problem, change_id),
            )
        self._wake.set()

    async def _settled(self, change_id: str) -> ChangeRow | None:
        row = await self._row(change_id)
        return None if row is None else await self._settle(row)

    async def _settle(self, row: ChangeRow) -> ChangeRow:
        """The change as it stands now. Its deploy's end becomes the change's own: declined,
        expired, withdrawn, a test run that didn't pass, or live. One still waiting for an
        Approver, or not yet deployed, is dropped once a new version of the workflow came first,
        and its request is withdrawn. A deploy past the approval is left to its steps, which
        check the version in use under the workflow's lock."""
        row = await self._with_deploy(row)
        if row.ended_at is not None or row.live_at is not None or row.test_failed_at is not None:
            return row
        deploy = row.deploy
        match None if deploy is None else deploy.state:
            case "declined":
                assert deploy is not None
                await self._end(row.change_id, "declined", deploy.words)
            case "expired":
                await self._end(row.change_id, "expired", None)
            case "withdrawn":
                await self._end(row.change_id, "abandoned", None)
            case "failed" if (
                deploy is not None and as_said_now(deploy.words or "") == NEWER_CAME_FIRST
            ):
                await self._end(row.change_id, "stale", None)
            case "test_failed":
                await self._fail(row.change_id, None)
            case "failed":
                assert deploy is not None
                await self._fail(row.change_id, deploy.words)
            case "on":
                assert deploy is not None and deploy.version is not None
                paused = not isinstance(await self._life(row), On)
                await self._live(row.change_id, deploy.version, paused, deploy.test_run_id)
            case None | "pressed" | "waiting" if await self._stale(row):
                await self._approvals.withdraw_waiting(row.change_id)
                await self._end(row.change_id, "stale", None)
                await self._deploys.follow(row.use_case_id)
            case _:
                return row
        again = await self._row(row.change_id)
        assert again is not None
        return await self._with_deploy(again)

    async def _draft_changed(self, use_case_id: str) -> None:
        for hook in self._when_draft_changed:
            try:
                await hook(use_case_id)
            except Exception:
                # The version is kept. A request left waiting is still refused at the yes, since
                # its digest is no longer the version's.
                log.exception("after Done kept a version of draft %s", use_case_id)

    async def _with_deploy(self, row: ChangeRow) -> ChangeRow:
        return replace(row, deploy=await self._deploys.of_subject(row.change_id))

    async def _stale(self, row: ChangeRow) -> bool:
        async with self._db.connection("builder") as conn:
            return await _newer(conn, row)

    async def _viewed(self, change_id: str, viewer: Principal) -> ChangeView:
        row = await self._settled(change_id)
        assert row is not None
        return await self._view_of(row, viewer)

    async def _view_of(
        self, row: ChangeRow, viewer: Principal, writes: Writes = ASK_NOW
    ) -> ChangeView:
        """`writes` is ASK_NOW for a caller that holds no connection."""
        await self._catch_up(row)
        operator = Role.OPERATOR in viewer.roles
        # Only a checked change offers Try again: a fresh one is tried at once, and from Deploy
        # to live on its result stays.
        may_try = operator and change_state(row, False) == "checked"
        simulation = (
            None if row.digest is None else await self._simulations.view(row.digest, may_try)
        )
        waits = None if simulation is None else practice_waits(simulation)
        state = change_state(row, waits is not None)
        names = await self._approvals.names([row.opened_by])
        yours = viewer.user_id == row.opened_by
        editor = None if self._editors is None else self._editors.editor_url
        changes: list[str] = []
        if row.document is not None:
            async with self._db.connection("builder") as conn:
                base = await _version_document(conn, row.use_case_id, row.base_version)
            changes = what_changes(row, base)
        needs = None
        parties: frozenset[UserId] = frozenset()
        if state not in OVER and row.document is not None and row.digest is not None:
            # Someone who can't press would be no party to the press.
            presser = viewer.user_id if operator else row.opened_by
            parties = (await self._ask(row, presser)).parties
            needs = await self._deploys.needs(row.document, parties)
        at_once = state == "sent" and needs is not None and needs.approvers == 0
        checks = await self._checks(row, state, writes, at_once)
        why_not_deploy = await self._why_not_deploy(row, state, checks, viewer, waits, at_once)
        if needs is not None and operator and why_not_deploy is None:
            needs = await self._deploys.enough(needs, parties)
            why_not_deploy = needs.too_few
        can_deploy = operator and why_not_deploy is None
        deploy = row.deploy
        return ChangeView(
            change_id=row.change_id,
            use_case_id=row.use_case_id,
            name=row.name,
            state=state,
            said=checked_said(simulation, can_deploy, await self._cant_run(row, state, viewer))
            if state == "checked"
            else await self._said(row, state),
            base_version=row.base_version,
            opened_by=row.opened_by,
            opened_by_name=names[row.opened_by],
            opened_at=row.opened_at,
            editor_url=(
                f"{editor}/workflow/{row.copy_id}"
                if editor is not None and yours and state == "open"
                else None
            ),
            changes=changes,
            fixed=await self._fixed(row),
            grade=row.grade,
            findings=list(row.findings),
            simulation=simulation,
            approval_id=row.approval_id
            if deploy is None or deploy.approval_id is None
            else deploy.approval_id,
            live_version=row.live_version,
            back_to=row.back_to,
            renames=[
                RepositoryMoveView(repository=m.repository, moved_to=m.moved_to)
                for m in row.renames
            ],
            reason=row.reason if row.ended_why == "declined" else None,
            can_done=yours and state == "open",
            can_deploy=can_deploy,
            why_not_deploy=None if state in OVER else why_not_deploy,
            approval_off=await self._deploys.approval_off(),
            needs=None if needs is None else needs_view(needs),
            can_discard=operator and state in DISCARDS,
            checks=check_views(checks),
            refinement=None
            if self._refinements is None
            else await self._refinements.view(row, state, simulation, viewer),
        )


def _a_press_goes(row: ChangeRow, state: ChangeState, at_once: bool) -> bool:
    """Whether a press now would put the change on its way live: once it is checked, while its
    deploy waits for an Approver it no longer needs (`at_once`), which the press withdraws
    (`ends_at_a_press`), and once a step gave up, which the press tries again."""
    match state:
        case "checked":
            return True
        case "sent":
            return at_once
        case "approved" | "tried":
            return row.deploy is not None and row.deploy.gave_up
        case _:
            return False


async def _fix_askers(conn: Connection, change_id: str) -> frozenset[UserId]:
    """Everyone who asked a fix the change kept (ADR 0055, amended 13 Dec 2026). Opening the
    change again keeps the fix in the copy, so each stays a party to its Deploy to live for as
    long as the change lasts, besides who changed the copy and who pressed."""
    rows = await (
        await conn.execute(
            "SELECT DISTINCT asked_by FROM builder.change_refinements"
            " WHERE change_id = %s AND refined_digest IS NOT NULL",
            (change_id,),
        )
    ).fetchall()
    return frozenset(UserId(r["asked_by"]) for r in rows)


async def _a_fix_kept(conn: Connection, row: ChangeRow) -> bool:
    """The change's candidate is the version a fix kept."""
    found = await (
        await conn.execute(
            "SELECT 1 FROM builder.change_refinements WHERE change_id = %s AND refined_digest = %s",
            (row.change_id, row.digest),
        )
    ).fetchone()
    return found is not None


async def _ended(
    conn: Connection, change_id: str, why: EndedWhy, reason: str | None, now: datetime
) -> None:
    await conn.execute(
        "UPDATE builder.changes SET ended_at = %s, ended_why = %s, reason = %s"
        " WHERE change_id = %s AND ended_at IS NULL AND live_at IS NULL"
        " AND test_failed_at IS NULL",
        (now, why, reason, change_id),
    )
    log.info("change %s: ended (%s)", change_id, why)


async def _a_draft(conn: Connection, use_case_id: str) -> bool:
    """The workflow is still a draft, whatever else holds."""
    row = await (
        await conn.execute(
            "SELECT draft FROM builder.use_cases WHERE use_case_id = %s", (use_case_id,)
        )
    ).fetchone()
    return row is not None and bool(row["draft"])


async def _newer(conn: Connection, row: ChangeRow) -> bool:
    """A new version of the workflow came since the copy was made, or it's gone. A time saved on
    a draft changes its version in place (I8), so a draft's must still hold what was copied."""
    workflow = await (
        await conn.execute(
            "SELECT u.current_version, u.deleted_at, u.draft, v.document FROM builder.use_cases u"
            " JOIN builder.use_case_versions v"
            " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
            " WHERE u.use_case_id = %s",
            (row.use_case_id,),
        )
    ).fetchone()
    if workflow is None or workflow["deleted_at"] is not None:
        return True
    if workflow["current_version"] != row.base_version:
        return True
    return bool(workflow["draft"]) and workflow_digest(workflow["document"]) != row.base_digest


async def _keep_as_draft(
    uow: UnitOfWork,
    row: ChangeRow,
    candidate: Mapping[str, Any],
    graded: Graded,
    graded_by: str,
    by: UserId,
) -> int:
    """The read-back of a Planner-built draft as its next version, still a draft, made by `by`
    from the page, with the cards of the version it was made from (ADR 0058, amended 9 Dec 2026).
    The authors of the version before stay its authors and `by` joins them, since a draft's
    authors only grow until it goes live (`settle`), so everyone whose work is in it is a party
    to its Deploy to live and to its runs. The platform's n8n holds
    nothing of it, so n8n_version_id stays empty until the draft's own Deploy to live moves it."""
    before = await (
        await uow.conn.execute(
            "SELECT also FROM builder.use_case_versions WHERE use_case_id = %s AND version = %s",
            (row.use_case_id, row.base_version),
        )
    ).fetchone()
    assert before is not None
    authors = with_author(authors_from(before["also"]), by)
    number = row.base_version + 1
    document = dict(candidate)
    await uow.conn.execute(
        "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
        " instruction, params, created_at, document, digest, grade, made, made_by, made_via,"
        " also, findings, graded_by) SELECT use_case_id, %s, template, name, instruction, params,"
        " %s, %s, %s, %s, 'changed', %s, 'page', %s, %s, %s FROM builder.use_case_versions"
        " WHERE use_case_id = %s AND version = %s",
        (
            number,
            uow.now,
            json(document),
            run_digest(document),
            graded.grade,
            by,
            authors_json(authors),
            json([f.text for f in graded.findings]),
            graded_by,
            row.use_case_id,
            row.base_version,
        ),
    )
    await uow.conn.execute(
        "INSERT INTO builder.use_case_cards (use_case_id, version, position, card_id,"
        ' card_version, "values") SELECT use_case_id, %s, position, card_id, card_version,'
        ' "values" FROM builder.use_case_cards WHERE use_case_id = %s AND version = %s',
        (number, row.use_case_id, row.base_version),
    )
    await uow.conn.execute(
        "UPDATE builder.use_cases SET current_version = %s WHERE use_case_id = %s",
        (number, row.use_case_id),
    )
    await settle(uow.conn, row.use_case_id, number, row.base_version, [by], draft=True)
    log.info("%s kept change %s as version %d of its draft", by, row.change_id, number)
    return number


async def _named_by(conn: Connection, use_case_id: str, version: int) -> frozenset[UserId]:
    """Its authors, its publisher, and whoever made it, which a roll back of a paused workflow
    names nowhere else."""
    kept = await kept_version(conn, use_case_id, version)
    assert kept is not None, f"{use_case_id} has no version {version}"
    row = await (
        await conn.execute(
            "SELECT made_by FROM builder.use_case_versions WHERE use_case_id = %s AND version = %s",
            (use_case_id, version),
        )
    ).fetchone()
    made_by = None if row is None or row["made_by"] is None else UserId(row["made_by"])
    return frozenset(by for by in (*(a.by for a in kept.authors), made_by) if by is not None)


async def _version_document(conn: Connection, use_case_id: str, version: int) -> dict[str, Any]:
    row = await (
        await conn.execute(
            "SELECT document FROM builder.use_case_versions"
            " WHERE use_case_id = %s AND version = %s",
            (use_case_id, version),
        )
    ).fetchone()
    assert row is not None and row["document"] is not None
    return cast(dict[str, Any], row["document"])


async def _was_live(conn: Connection, use_case_id: str, version: int) -> dict[str, Any] | None:
    """The version as it ran, when it is one Roll back puts back: a record says it went live
    through the platform, and it stands as approved there."""
    versions = await versions_of(conn, use_case_id)
    target = next((v for v in versions if v.number == version), None)
    if target is None or target.held is None:
        return None
    row = await (
        await conn.execute(
            "SELECT made_in_n8n_by FROM builder.use_cases WHERE use_case_id = %s", (use_case_id,)
        )
    ).fetchone()
    if row is None or not approved(versions, version, row["made_in_n8n_by"] is None):
        return None
    document = target.held.document
    return None if await counted(conn, use_case_id, run_digest(document)) is None else document


_LIFE: Final = (
    "SELECT paused_at, paused_by, deleted_at, deleted_by, draft, changed_outside_at,"
    " changed_outside FROM builder.use_cases WHERE use_case_id = %s"
)

_COLUMNS: Final = (
    "change_id, use_case_id, name, base_version, base_digest, opened_by, opened_at, copy_id,"
    " document, digest, grade, findings, read_back_at, sent_by, sent_at, approval_id,"
    " approved_at, tried_at, test_run_id, test_draft, live_at, live_version, stays_paused,"
    " test_failed_at, problem, ended_at, ended_why, reason, copy_removed_at, back_to,"
    " started_from, renames"
)


async def _row(conn: Connection, change_id: str, lock: bool = False) -> ChangeRow | None:
    query = f"SELECT {_COLUMNS} FROM builder.changes WHERE change_id = %s"
    query += " FOR UPDATE" if lock else ""
    found = await (await conn.execute(query, (change_id,))).fetchone()
    return None if found is None else _from(found)


async def _open_change(conn: Connection, use_case_id: str, lock: bool = False) -> ChangeRow | None:
    query = (
        f"SELECT {_COLUMNS} FROM builder.changes WHERE use_case_id = %s"
        " AND ended_at IS NULL AND live_at IS NULL AND test_failed_at IS NULL"
    )
    query += " FOR UPDATE" if lock else ""
    found = await (await conn.execute(query, (use_case_id,))).fetchone()
    return None if found is None else _from(found)


async def _newest(conn: Connection, use_case_id: str) -> ChangeRow | None:
    found = await (
        await conn.execute(
            f"SELECT {_COLUMNS} FROM builder.changes WHERE use_case_id = %s"
            " ORDER BY opened_at DESC, change_id DESC LIMIT 1",
            (use_case_id,),
        )
    ).fetchone()
    return None if found is None else _from(found)


def _from(r: Mapping[str, Any]) -> ChangeRow:
    return ChangeRow(
        change_id=r["change_id"],
        use_case_id=r["use_case_id"],
        name=r["name"],
        base_version=int(r["base_version"]),
        base_digest=r["base_digest"],
        opened_by=UserId(r["opened_by"]),
        opened_at=r["opened_at"],
        copy_id=r["copy_id"],
        document=r["document"],
        digest=r["digest"],
        grade=r["grade"],
        findings=tuple(cast(Sequence[str], r["findings"] or ())),
        read_back_at=r["read_back_at"],
        sent_by=None if r["sent_by"] is None else UserId(r["sent_by"]),
        sent_at=r["sent_at"],
        approval_id=r["approval_id"],
        approved_at=r["approved_at"],
        tried_at=r["tried_at"],
        test_run_id=r["test_run_id"],
        test_draft=r["test_draft"],
        live_at=r["live_at"],
        live_version=r["live_version"],
        stays_paused=bool(r["stays_paused"]),
        test_failed_at=r["test_failed_at"],
        problem=r["problem"],
        ended_at=r["ended_at"],
        ended_why=r["ended_why"],
        reason=r["reason"],
        copy_removed_at=r["copy_removed_at"],
        back_to=r["back_to"],
        started_from=r["started_from"],
        renames=renames_of(r["renames"]),
    )
