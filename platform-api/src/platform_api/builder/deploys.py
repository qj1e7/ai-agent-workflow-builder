"""Deploy to live (ADR 0061, section 1): one press takes a version from the sandbox to on.

Each press is one deploy, a state machine kept in builder.deploys and logged step by step in
builder.deploy_steps. While approval is on, the press sends a deploy approval and waits;
with it off, it records that approval was off and goes. Then the target moves the version into the
platform's n8n, the real test run tries it, which writes nothing, and the version goes live in the
name of the person who pressed. A test that fails leaves the workflow off with the reason.

Each step is keyed by the deploy's id and asks again what is already done, so a worker restart
picks a deploy up where it stopped and never makes a second workflow. A deploy that is on is the
record of a deployed version ("Hold one meaning of deployed version", DEPLOY-GATE-PLAN): its run
digest, n8n's workflow and version ids and the settings it went live with, who pressed and who
approved or that approval was off, each system's address and account, and for each write whether
every path to it passes an Ask an Approver step.

A carry path makes a new n8n version from a deployed one, such as Save schedule. `carry` writes its
record, in state carried, which counts as one that is on does, and only for the change that path
may make (`may_carry`)."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, LiteralString, Protocol, cast, get_args
from zoneinfo import ZoneInfo

from psycopg import sql
from pydantic import TypeAdapter

from platform_api.builder.ask_words import when_asked
from platform_api.builder.asked_steps import ask_steps, write_approvers
from platform_api.builder.card_store import CardLibrary
from platform_api.builder.checks_before_deploy import LiveLine, WriteLines, places_named
from platform_api.builder.repository_renames import Rename, held_to, renames_of
from platform_api.builder.versions import SCHEDULE_TYPE, run_digest, same_settings
from platform_api.builder.workflow_report import (
    EachRun,
    SetUp,
    Team,
    WorkflowReport,
    workflow_report,
)
from platform_api.db import Connection, Database, UnitOfWork, json
from platform_api.orchestration import (
    ADDS_AND_EDITS_PAGES,
    NOBODY_ELSE,
    NOT_RECORDED,
    RETRY_POLICY,
    TYPE_OF,
    ApprovalChoice,
    ApprovalOff,
    Approved,
    AskStep,
    Closed,
    ControlState,
    Declined,
    DeployApprovals,
    DeployAsk,
    Ended,
    Kept,
    Linked,
    LiveCheckRow,
    RanWith,
    Reason,
    RepositoryPins,
    RetryPolicy,
    Risk,
    RiskLevel,
    RolesNow,
    SettingsCheck,
    TryAgain,
    access_needed,
    asked_before_writes,
    choice_of,
    fed_by,
    high_risk,
    live_check_state,
    pins_json,
    pins_of,
    press_of,
    request_of,
    risk_of,
    systems_keyed,
    workflow_digest,
)
from platform_api.shared import ApprovalId, Principal, Role, UserId, new_id

log = logging.getLogger(__name__)

type DeployState = Literal[
    "pressed",
    "waiting",
    "approved",
    "approval_off",
    "approval_not_needed",
    "moved",
    "tested",
    "on",
    "carried",
    "test_failed",
    "failed",
    "declined",
    "withdrawn",
    "expired",
]
type Approval = Literal["asked", "off", "not_needed", "before_adr_0061"]
"""asked: an Approver decides, or decided. off: approval was off at the press. not_needed: the
choice was Ask by risk, and the version only reads and reports (ADR 0070). before_adr_0061: a
version that went live before Deploy to live, with no Approver on record."""
type CarryPath = Literal["save_schedule", "engine_move"]
"""save_schedule: Save schedule, the workflow's and the Software watchlist's, which change only
when a run starts. engine_move: a workflow moved off the shared run workflow onto its own n8n
workflow, laid out by code from its version in use."""
type KeptPath = CarryPath | Literal["add_the_yes_back"]
"""A carried record's path as the record keeps it: add_the_yes_back is Add the yes back's, which
put Ask an Approver back before each write until DG10. Such a record still counts."""

ORDER: Final[tuple[DeployState, ...]] = cast(
    tuple[DeployState, ...], get_args(DeployState.__value__)
)
"""The states in the order a deploy takes them, so steps kept in the same moment read in order."""
COUNTS: Final[tuple[DeployState, ...]] = ("on", "carried")
"""A record in one of these makes the version it names deployed ("Hold one meaning of deployed
version", DEPLOY-GATE-PLAN). Deploy to live takes a press to on. A carry path writes carried."""
AT_ONCE: Final[frozenset[DeployState]] = frozenset({"approval_off", "approval_not_needed"})
"""A press nobody had to approve, on its way to the move."""
GOING: Final[frozenset[DeployState]] = frozenset(
    {"pressed", "waiting", "approved", *AT_ONCE, "moved", "tested"}
)
"""A deploy still on its way. A workflow has one at most."""
WORKED: Final[frozenset[DeployState]] = frozenset({"approved", *AT_ONCE, "moved", "tested"})
"""The states whose next step the worker takes on its own."""
AFTER_THE_MOVE: Final[frozenset[DeployState]] = frozenset({"moved", "tested"})
NEXT: Final[Mapping[DeployState, frozenset[DeployState]]] = {
    "pressed": frozenset({"waiting", *AT_ONCE, "withdrawn", "failed"}),
    "waiting": frozenset({"approved", "declined", "withdrawn", "expired"}),
    "approved": frozenset({"moved", "waiting", "failed", "withdrawn"}),
    "approval_off": frozenset({"moved", "pressed", "failed", "withdrawn"}),
    "approval_not_needed": frozenset({"moved", "pressed", "failed", "withdrawn"}),
    "moved": frozenset({"tested", "test_failed", "failed", "withdrawn"}),
    "tested": frozenset({"on", "failed", "withdrawn"}),
}
"""Every step a deploy may take. Nothing leaves an ended state. A press withdraws a deploy that
gave up at any step before on (`ends_at_a_press`). One that needs more Approvers right before the
move goes back to ask them (`Deploys._needs_more`)."""
TWO: Final = 2
"""How many different Approvers a version that deletes or changes access needs (ADR 0070)."""
NEVER_LIVE: Final[frozenset[DeployState]] = frozenset(
    {"test_failed", "failed", "declined", "withdrawn", "expired"}
)
"""The ends of a deploy that put nothing live. One that asked an Approver tells its request
(`_end_its_request`)."""
BY_THE_PRESSER: Final[frozenset[DeployState]] = frozenset({"pressed", *AT_ONCE, "on"})
"""The steps logged in the name of the person who pressed: the press, the press nobody had to
approve, and the turn on, which publishes the version as theirs."""
LEASE: Final = timedelta(minutes=5)
"""Long enough for a step to move a workflow into n8n and read it back."""
POLL: Final = timedelta(seconds=2)
"""How soon to look at a test run again."""
WORK_EVERY: Final = timedelta(seconds=5)

SKIPPED_WORDS: Final = "skips the Ask an Approver step on some paths"
NO_STEP_WORDS: Final = "runs with no approval on each run"
"""Each reads after the write's quoted name on the approval page, which adds the full stop (W16h
A3). `write_words` says the rest."""
TEST_FAILED: Final = "The check stopped, so it never went live. The workflow stays as it was."
TEST_DIDNT_START: Final = (
    "The check didn’t start, so it never went live. The workflow stays as it was."
)
TEST_NOTHING_TO_CHECK: Final = (
    "The watchlist is empty, so the check had nothing to do and it never went live. The workflow "
    "stays as it was. Add software, then press Deploy to live again."
)
"""A Software watchlist's test run reads its list, so with nothing on it there is nothing to test.
Check now refuses the same with its own words."""
TEST_NO_START: Final = (
    "It has no Start from the Portal block, so the check couldn’t start and it never went live. "
    "The workflow stays as it was. Add the block, then press Deploy to live again."
)
TEST_NEEDS_A_MODEL: Final = (
    "The check needs an AI model, and none is connected, so it never went live. The workflow "
    "stays as it was. Connect one in Settings, then press Deploy to live again."
)
"""An agent workflow's test run asks the model, so with none connected it can't start (I17)."""
NOT_SAFE_NOW: Final = (
    "It no longer passes the safety check, so it never went live. The workflow stays as it was."
)
STAYS: Final = " The workflow stays as it was."


def never_live(words: str) -> str:
    """The words of a deploy of a workflow that was never live: it has nothing to stay as, so it
    drops the sentence (W16h B5). A workflow that was live keeps it."""
    return words.replace(STAYS, "")


GONE: Final = "The workflow was deleted since."
NOT_AS_DRAWN: Final = "It changed after you looked at it. Look again before you deploy it."
"""A press from a page that drew another version than the one it would put live."""
NOT_AS_PRESSED: Final = "It changed after Deploy to live was pressed, so it wasn’t tried."
NOT_THE_MOVED_VERSION: Final = (
    "A newer version was saved meanwhile, so it never went live. The workflow stays as it "
    "was. Press Deploy to live again."
)
KEY_REMOVED_SINCE: Final = (
    "{system}’s key was removed after this was pressed. Press Deploy to live again."
)
CONNECTED_IT_SINCE: Final = (
    "{who} connected its Teams flow after approving it, so that approval doesn’t count and it "
    "never went live. The workflow stays as it was. Press Deploy to live again."
)
"""An Approver who became a party after their yes. With two Approvers, days may pass between the
first yes and the move (ADR 0070, section 3)."""
NO_LONGER_AN_OPERATOR: Final = (
    "The person who pressed Deploy to live is no longer an Operator, so it never went live. The "
    "workflow stays as it was. An Operator can press Deploy to live again."
)
PRESSED_BEFORE_THE_UPGRADE: Final = (
    "It was pressed before an upgrade, so it never went live. The workflow stays as it was. "
    "Press Deploy to live again."
)
PRESSED_BEFORE_ITS_STEPS: Final = (
    "It was pressed before an upgrade, and the version changed since, so it never went live. "
    "The workflow stays as it was. Press Deploy to live again."
)


APPROVED_JIRA: Final = "Jira, for approved changes"
"""Where our Make the approved changes block writes, as the JIRA_ writer account that only the
write connector holds (DG13), the one system it writes. Jira itself names Jira's System key:
where n8n's Jira block and our reads go. A record names each it uses, so it shows which identity
each path uses, and names this for every write of ours, even one whose changes code can't read
before it runs (the Fable review of DG13, minor 3)."""
JIRA_IDENTITIES: Final = frozenset({"Jira", APPROVED_JIRA})


@dataclass(frozen=True)
class FirstFlow:
    """For a Tell's place whose record named no flow: the first flow connected after the deploy,
    who connected it and when, kept beside what the record named (ADR 0063, section 5)."""

    mark: str
    end: str | None
    by: UserId | None
    by_name: str | None
    at: datetime


TELL_NONE: Final = "not set up"
"""A Tell's place in a record written while no Tell flow was connected: no flow."""
TELL_SYSTEMS: Final = frozenset({"Teams", "email", "Teams and email"})
"""The systems a Tell's place names (workflow_report.TELL_PLACES)."""
FLOW_MARKS: Final = ("flow:", "address:")
"""How a flow's one-way mark starts (orchestration.teams_flows), never an address."""


@dataclass(frozen=True)
class SystemPlace:
    """A system a version uses, with the address and account the platform holds for it. For a
    Tell's place, the address is the one-way mark of the flow it posts through, or TELL_NONE, and
    never an address (ADR 0063)."""

    system: str
    address: str | None
    account: str | None
    end: str | None = field(default=None, compare=False)
    """For a Tell's place, the last 4 characters of the flow's id, which tell flows apart. Words
    only."""
    first: FirstFlow | None = field(default=None, compare=False)
    """For a Tell's place that named no flow, the first flow connected after it."""
    account_name: str | None = field(default=None, compare=False)
    """What people call the account, where `account` is only its id in the system. A name can
    change, so it is for words only (ADR 0078)."""
    needs: frozenset[str] = field(default=frozenset(), compare=False)
    """In a deploy record: the access at the provider the version's changes there need, beyond
    reading, for a system that signs in (ADR 0071, section 7)."""
    gives: frozenset[str] | None = field(default=None, compare=False)
    """As the platform holds it now: what the system's sign-in may do. None for a key, whose access
    nobody tells the platform."""
    removals: int = field(default=0, compare=False)
    """How many times an Admin had removed the system's key (ADR 0080). 0 in a record from before
    that was kept."""

    @property
    def account_said(self) -> str | None:
        return self.account_name or self.account


@dataclass(frozen=True)
class Renewal:
    """An Operator's save of a key for a system that had one, which pauses nothing (ADR 0061,
    section 4): who saved it last, and when."""

    by: str
    at: datetime


@dataclass(frozen=True)
class AskedWrite:
    block: str
    asked: bool
    """Every path to it leaves an Ask an Approver step by its Yes exit."""
    fed_by: tuple[str, ...] = ()
    """Our blocks that add to a run's proposal on some path to it (DG7). A record from before
    keeps none, so a write it doesn't ask for makes nothing."""
    ours: bool = True
    """Our Make the approved changes, whose writes the gateway checks by this record. One of
    n8n's own write blocks never calls our API, so the record names it for people only (DG10). A
    record from before DG10 names only ours."""
    registers_in: str | None = None
    """For a trigger that registers itself in its system as the workflow goes on, such as a Jira
    Trigger, that system. None for a write, and in a record from before."""
    approvers: int = 1
    """The fewest Approvers an Ask an Approver step that guards it asks, one after the other
    (DG-ASK). A record from before keeps 1."""


@dataclass(frozen=True)
class Described:
    systems: tuple[SystemPlace, ...]
    writes: tuple[AskedWrite, ...]
    asks: Mapping[str, AskStep] = field(default_factory=dict[str, AskStep])
    """What the press worked out of each Ask an Approver step. The record keeps it apart from
    the systems, as `Deploy.asks`."""
    repositories: tuple[str, ...] = ()
    """Each GitHub repository the version reads, as code's report names it (ADR 0065)."""


@dataclass(frozen=True)
class Deploy:
    deploy_id: str
    use_case_id: str
    subject_id: str | None
    """The id its deploy approval is filed under: a drafted workflow's, a Planner layout's
    workflow id, a change's or a fix's. None for a record from before Deploy to live."""
    revision: int | None
    digest: str | None
    state: DeployState
    pressed_by: UserId
    pressed_at: datetime
    approval: Approval
    approval_id: ApprovalId | None
    approved_by: UserId | None
    approval_off_by: UserId | None
    approval_off_at: datetime | None
    version: int | None
    n8n_workflow_id: str | None
    n8n_version_id: str | None
    settings: Mapping[str, Any] | None
    run_digest: str | None
    described: Described | None
    """None until the worker works it out, as for a record from before Deploy to live."""
    test_run_id: str | None
    words: str | None
    """Why it ended as it did, in words to show: the decline's reason, or why the test or the
    move didn't pass."""
    gave_up: bool
    held_for_a_press: bool
    """Its next step waits for someone to press Deploy to live, as a fix an Approver approved
    before Deploy to live waits (builder 0039)."""
    carried_path: KeptPath | None = None
    carried_from: str | None = None
    """The record a carry path made this one from. None for a move off the shared run workflow,
    which had none."""
    asks: Mapping[str, AskStep] | None = None
    """Each Ask an Approver step of its version, with its count and what it guards (DG-ASK).
    None until the worker works them out, for a record from before: until then a run of it asks
    nobody."""
    systems_before: tuple[SystemPlace, ...] | None = None
    """What the record named before its Jira was described again (builder 0044): the worker keeps
    every other system at the place named here, and describes only Jira's two identities with
    the places held then. None once it has."""
    press_again: bool = False
    """builder 0044 cleared what it uses while it waited for an Approver, or was approved and not
    yet moved. Its Approver saw one Jira, so it never counts with the places held since: it goes
    no further, and a press ends it and asks again."""
    repositories: RepositoryPins | None = None
    """GitHub's id for each repository the version reads (ADR 0065). None until the worker records
    them, which the move waits for."""
    live_lines: tuple[LiveLine, ...] | None = None
    """The version's write lines as the live check made them at the press (ADR 0067), which every
    later check reads. None for a record from before, and a carried one, until a check first
    needs them (`Deploys.live_lines`)."""
    approvers: tuple[UserId, ...] = ()
    """Each Approver who said yes to it, in order. `approved_by` is the last of them."""
    needs: int | None = None
    """How many different Approvers it was sent to, or 0 when nobody had to approve it. None for a
    record from before ADR 0070 was built."""
    choice: ApprovalChoice | None = None
    """What the approval control said at the press, or when it later needed more Approvers. None
    for a record from before the control had three choices."""
    risk: Risk | None = None
    """The version's level and why, as code worked it out then (ADR 0070, section 6). A record
    from before the three choices has one only when it was high. None for any other."""
    last_approved: Kept[str | None] = NOT_RECORDED
    """The deploy of the workflow's last approved version, as the press found it (ADR 0074,
    section 1), which nothing changes later. None when no version was approved before. Not
    recorded for a press from before it was kept, and for a carried record, which asks nobody."""


@dataclass(frozen=True)
class Needs:
    """How many Approvers a version needs now (ADR 0070)."""

    approvers: int
    choice: ApprovalChoice
    risk: Risk
    off: ApprovalOffFlip | None = None
    """Who turned approval off and when, while it is off."""
    too_few: str | None = None
    """Why it can't be sent: fewer people could approve it than it needs."""

    @property
    def approval(self) -> Approval:
        """What the record of a press says about its approval."""
        if self.approvers > 0:
            return "asked"
        return "not_needed" if self.off is None else "off"


@dataclass(frozen=True)
class Moved:
    version: int
    n8n_workflow_id: str
    n8n_version_id: str
    settings: Mapping[str, Any]
    document: Mapping[str, Any]
    """The version as n8n holds it, whose run digest the record keeps."""
    test_run_id: str | None = None
    """Its test run, when the move started it too, as a change's or a fix's move beside the
    version in use does."""


@dataclass(frozen=True)
class Live:
    """The version the turn on put in use, as n8n holds it."""

    version: int
    n8n_version_id: str


@dataclass(frozen=True)
class Stop:
    """It can't go on, for good, in words to show."""

    words: str


@dataclass(frozen=True)
class Passed:
    pass


class Target(Protocol):
    """What one kind of version does at its own steps: a drafted workflow's (DG4), a Planner
    layout's (DG5), and a change's or a fix's beside the version in use (DG6). Each call is for
    one deploy, so asking twice changes nothing."""

    def owns(self, deploy: Deploy) -> bool: ...

    async def ask(self, deploy: Deploy) -> DeployAsk | Stop:
        """The deploy approval for the version, with its parties, or why it can't go."""
        ...

    async def document(self, deploy: Deploy) -> Mapping[str, Any] | None:
        """The version the deploy names, as it will go into n8n."""
        ...

    async def move(self, deploy: Deploy, by: Principal) -> Moved | Stop | TryAgain:
        """The version in the platform's n8n, not yet live: created, read back and its digest
        compared, or one an earlier try left there adopted. `by` pressed Deploy to live."""
        ...

    async def newest(self, deploy: Deploy) -> bool | None:
        """Whether a new workflow's draft is still the revision the deploy pressed, and not
        discarded, so an Operator may test-run it again after its test run failed (ADR 0061,
        amended 6 Dec 2026). None for a version that is no new workflow's draft: a change's, a
        fix's and Deploy to live again's are never test-run again."""
        ...


class TurnsOn(Protocol):
    async def turn_on(self, deploy: Deploy, by: Principal) -> Live | Stop | TryAgain:
        """Publishes the version the deploy moved, and nothing else."""
        ...


class Trials(TurnsOn, Protocol):
    """The use case builder's test run and turn on, which the deploy runs in the name of the
    person who pressed."""

    async def start(
        self, use_case_id: str, by: Principal, key: str, marked: bool = False
    ) -> str | Stop:
        """`marked`: the workflow may be marked changed outside, as Deploy to live again's is
        while it goes. Every other target's test run is refused on a marked workflow."""
        ...

    async def outcome(self, run_id: str) -> Passed | Stop | None:
        """None while the test run still runs."""
        ...


class Rules(Protocol):
    async def todays_rules(self) -> Team: ...


class Systems(Protocol):
    async def held(self) -> Mapping[str, SystemPlace]:
        """Each system's address and account as the platform holds them now, by the name the
        workflow report gives it."""
        ...

    async def renewals(self) -> Mapping[str, Renewal]:
        """Each system whose key was renewed, by the same name, with the last renewal."""
        ...

    async def key_savers(self) -> Mapping[str, UserId]:
        """Each system whose key a person saved, by the same name, with who saved it last."""
        ...

    async def connectors(self) -> Mapping[str, frozenset[UserId]]:
        """Each system a person connected, by the same name, with everyone who saved its key
        since its address or account last changed (ADR 0070, section 2)."""
        ...

    async def settings_only(self) -> frozenset[str]:
        """Each system whose key, or Teams flow, only the platform's settings give, by the same
        name. Nothing notes a new one, so a stopped run's page can't tell if it was renewed."""
        ...

    async def without_key(self) -> frozenset[str]:
        """Each system the platform reads with no key, so it signs in as no account."""
        ...


@dataclass(frozen=True)
class HeldNow:
    """The systems as the platform's settings and keys hold them, which stay as they are while
    it runs. DG9 reads System keys instead."""

    places: Mapping[str, SystemPlace]
    savers: dict[str, UserId] = field(default_factory=dict[str, UserId])

    async def held(self) -> Mapping[str, SystemPlace]:
        return self.places

    async def renewals(self) -> Mapping[str, Renewal]:
        return {}

    async def key_savers(self) -> Mapping[str, UserId]:
        return self.savers

    async def connectors(self) -> Mapping[str, frozenset[UserId]]:
        return {system: frozenset({by}) for system, by in self.savers.items()}

    async def settings_only(self) -> frozenset[str]:
        return frozenset(self.places) - self.savers.keys()

    async def without_key(self) -> frozenset[str]:
        return frozenset()


class RepositoryIds(Protocol):
    async def pins(self, names: Sequence[str], pressed_at: datetime) -> RepositoryPins | None:
        """The id each name leads to now, or None while GitHub can't say."""
        ...


class Control(Protocol):
    async def state(self) -> ControlState: ...


@dataclass(frozen=True)
class Pressing:
    """A version a target checked and may deploy now."""

    use_case_id: str
    subject_id: str | None
    revision: int | None
    digest: str
    ask: DeployAsk
    document: Mapping[str, Any]


@dataclass(frozen=True)
class Reached:
    state: DeployState
    fields: Mapping[str, object]
    by: UserId | None = None
    logged: str | None = None
    """What the log says in place of words that name a person."""


@dataclass(frozen=True)
class Wait:
    pass


type Step = Reached | Wait | TryAgain


class Deploys:
    def __init__(
        self,
        db: Database,
        approvals: DeployApprovals,
        control: Control,
        people: RolesNow,
        trials: Trials,
        rules: Rules,
        systems: Systems,
        retry: RetryPolicy = RETRY_POLICY,
        repository_ids: RepositoryIds | None = None,
        writes: WriteLines | None = None,
    ) -> None:
        self._db = db
        self._approvals = approvals
        self._control = control
        self._people = people
        self._trials = trials
        self._rules = rules
        self._systems = systems
        self._retry = retry
        self._repository_ids = repository_ids
        """With none, the platform reads no GitHub repository by its id, as before ADR 0065."""
        self._writes = writes
        """What makes a version's write lines (ADR 0067). With none, a record keeps none."""
        self._cards = CardLibrary(db)
        self._targets: list[_Served] = []
        self._wake = asyncio.Event()
        self._also: list[Callable[[], Awaitable[None]]] = []

    def serve(
        self, target: Target, turns_on: TurnsOn | None = None, *, tests_marked: bool = False
    ) -> None:
        """A target, bound once both are built, with its own turn on where the builder's isn't
        the one, as for a version that replaces the one in use. `tests_marked`: its test run
        starts on a workflow marked changed outside, as Deploy to live again's does."""
        self._targets.append(_Served(target, turns_on or self._trials, tests_marked))

    def nudge(self) -> None:
        self._wake.set()

    def also_each_round(self, work: Callable[[], Awaitable[None]]) -> None:
        """Work the worker does at the end of each round, as ending the draft test records whose
        run ended (ADR 0061, amended 6 Dec 2026)."""
        self._also.append(work)

    async def still_newest(self, deploy: Deploy) -> bool | None:
        """Whether the deploy's new workflow's draft is still the revision it pressed (`newest`).
        None for any other kind of version, and for one no target serves."""
        served = next((s for s in self._targets if s.target.owns(deploy)), None)
        return None if served is None else await served.target.newest(deploy)

    async def needs(
        self, document: Mapping[str, Any], parties: Collection[UserId], *, again: bool = False
    ) -> Needs:
        """How many Approvers the version needs as things are now, and why (ADR 0070). `parties`
        are its parties once it is pressed. `again` is Deploy to live again, which somebody other
        than them always looks at while approval is on."""
        return await self._needs(document, parties, again, None)

    async def _needs(
        self,
        document: Mapping[str, Any],
        parties: Collection[UserId],
        again: bool,
        described: Described | None,
    ) -> Needs:
        state = await self._control.state()
        choice = choice_of(state)
        risk = await self._risk(document, parties, described)
        off = (
            ApprovalOffFlip(state.last.by, state.last.at)
            if isinstance(state, ApprovalOff)
            else None
        )
        return Needs(approvers_for(choice, risk.level, again), choice, risk, off)

    async def _risk(
        self,
        document: Mapping[str, Any],
        parties: Collection[UserId],
        described: Described | None,
    ) -> Risk:
        """The version's level, with who connected what it uses held against its parties. The
        Tell flow is connected only when every place it posts to names one."""
        if risky := high_risk(document):
            return Risk("high", risky)
        described = described or await self._describe(document)
        connectors = await self._systems.connectors()
        tells = [p for p in described.systems if p.system in TELL_SYSTEMS]
        return risk_of(
            document,
            tell_connected=bool(tells) and all(flow_of(p) is not None for p in tells),
            connected_by_a_party=[
                p.system
                for p in described.systems
                if not connectors.get(p.system, frozenset[UserId]()).isdisjoint(parties)
            ],
        )

    async def enough(self, needs: Needs, parties: Collection[UserId]) -> Needs:
        """The same, saying why it can't be sent when fewer people could approve it than it
        needs. At least two people are always Approvers (ADR 0069), but its maker and whoever
        presses can be those two, and then not even one is left (ADR 0076)."""
        if needs.approvers == 0:
            return needs
        could = await self._approvals.could_approve(parties)
        if len(could) >= needs.approvers:
            return needs
        return replace(needs, too_few=too_few(could) if needs.approvers == TWO else NOBODY_ELSE)

    async def to_go_back(self, document: Mapping[str, Any], record: Deploy | None) -> Needs | None:
        """What going back to an earlier version needs, when Roll back can't put it back at once:
        approval is on, it deletes something or changes who has access, and two people never
        approved it, as when it went live with approval off or before ADR 0070 (section 4).
        `record` is the newest that counts for it."""
        risky = high_risk(document)
        choice = choice_of(await self._control.state())
        if not risky or choice == "off" or (record is not None and len(record.approvers) >= TWO):
            return None
        return Needs(TWO, choice, Risk("high", risky))

    async def press(self, pressing: Pressing, person: Principal) -> Deploy | Stop:
        """Deploy to live. The version goes at once when it needs no Approver, else it asks one,
        or two for a version that deletes or changes access (ADR 0070). A version too few people
        could approve isn't sent, and the answer says so. The choice and the level are read under
        the workflow's deploy lock, so the press and its record name the same ones, whatever the
        page showed. Pressing again while a deploy is on its way answers that deploy, and tries a
        step that gave up again, unless that deploy must end and this press start afresh
        (`ends_at_a_press`)."""
        deploy_id = new_id("dep")
        async with self._db.holding("builder", f"deploy:{pressing.use_case_id}") as uow:
            going = await _going(uow.conn, pressing.use_case_id)
            described = await self._describe(pressing.document)
            parties = pressing.ask.parties
            needs = await self._needs(
                pressing.document, parties, is_again(pressing.subject_id), described
            )
            at_once = needs.approvers == 0
            if going is None or ends_at_a_press(going, at_once):
                needs = await self.enough(needs, parties)
                if needs.too_few is not None:
                    return Stop(needs.too_few)
            if going is not None and ends_at_a_press(going, at_once):
                if going.state == "waiting" and going.subject_id is not None:
                    await self._approvals.withdraw_waiting(going.subject_id)
                await self._reach(going, Reached("withdrawn", {}, person.user_id))
                going = None
            if going is None:
                lines = (
                    None if self._writes is None else self._writes.write_lines(pressing.document)
                )
                before = await last_approved(uow.conn, pressing.use_case_id)
                await _insert(uow, deploy_id, pressing, person, described, lines, needs, before)
            elif going.gave_up or going.held_for_a_press:
                await _again(uow.conn, going, person.user_id, uow.now)
        self.nudge()
        if going is not None:
            return going
        log.info(
            "%s pressed Deploy to live on %s, %s, level %s, approval %s",
            person.user_id,
            pressing.use_case_id,
            needs.choice,
            needs.risk.level,
            needs.approval if at_once else f"asked of {needs.approvers}",
        )
        deploy = await self.get(deploy_id)
        assert deploy is not None
        if not at_once:
            deploy = await self._send(deploy, pressing.ask)
        return deploy

    async def live_lines(self, deploy: Deploy) -> tuple[LiveLine, ...]:
        """The write lines the record keeps, made at its press (ADR 0067). A record from before
        keeps none, nor does a carried one, so the first check that needs them makes them from
        the version the record names and keeps them. None to check when that version can't be
        read again, as the move then stops it."""
        if deploy.live_lines is not None:
            return deploy.live_lines
        if self._writes is None or (document := await self._document(deploy)) is None:
            return ()
        lines = self._writes.write_lines(document)
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.deploys SET live_lines = %s"
                " WHERE deploy_id = %s AND live_lines IS NULL",
                (json(lines), deploy.deploy_id),
            )
        return tuple(lines)

    async def decided(self, approval_id: ApprovalId) -> None:
        """The deploy approval has an answer, or ended: the deploy follows it now."""
        deploy = await self.of_approval(approval_id)
        if deploy is not None and deploy.state == "waiting":
            await self._follow(deploy)
        self.nudge()

    async def follow(self, use_case_id: str) -> None:
        """The workflow's deploy that waits for an Approver follows its request now, as when a
        new revision replaced it or a discard withdrew it."""
        going = await self.going(use_case_id)
        if going is not None and going.state == "waiting":
            await self._follow(going)

    async def withdraw(self, deploy: Deploy, by: UserId) -> None:
        """Ends a deploy before the move in a person's name, as a discard of its drafted
        workflow or fix does, or a new press of Deploy to live again whose request went out of
        date."""
        await self._reach(deploy, Reached("withdrawn", {}, by))

    async def get(self, deploy_id: str) -> Deploy | None:
        return await self._one("deploy_id = %s", deploy_id)

    async def renewals(self) -> Mapping[str, Renewal]:
        """Each system whose key was renewed, with the last renewal, as the Systems port says."""
        return await self._systems.renewals()

    async def tell_connectors(self, deploy: Deploy) -> frozenset[UserId]:
        """Who connected a Tell flow the deploy's record named none for (`tell_connectors`)."""
        return tell_connectors(deploy.described, await self._systems.key_savers())

    async def latest(self, use_case_id: str) -> Deploy | None:
        """The newest deploy of the workflow, a record from before Deploy to live included. A
        carried record is no press, so it is never one."""
        return await self._one(
            "use_case_id = %s AND state <> 'carried' ORDER BY pressed_at DESC, deploy_id DESC"
            " LIMIT 1",
            use_case_id,
        )

    async def of_subject(self, subject_id: str) -> Deploy | None:
        """The newest deploy filed under a drafted workflow, a change or a fix."""
        return await self._one(
            "subject_id = %s ORDER BY pressed_at DESC, deploy_id DESC LIMIT 1", subject_id
        )

    async def going(self, use_case_id: str) -> Deploy | None:
        async with self._db.connection("builder") as conn:
            return await _going(conn, use_case_id)

    async def of_approval(self, approval_id: ApprovalId) -> Deploy | None:
        """The press the deploy approval was asked for, from the moment the request is sent. Until
        the deploy keeps the request, only the request's own id names the press, and who may
        decide it is checked against the press all the same (the safety review of one press, one
        request). A carried record keeps its source's approval, so it is never one: the Approver
        never saw what it carries."""
        return await self._one(
            "(approval_id = %s OR deploy_id = %s) AND state <> 'carried'",
            approval_id,
            press_of(approval_id),
        )

    async def unanswered(self, person: UserId) -> Mapping[ApprovalId, str]:
        """The requests this person's presses sent that ended with no answer, each with its
        workflow, for their Needs you (ADR 0076). One leaves once they press Deploy to live on
        that workflow again, whatever version, once anyone sends the same one again, and with its
        deleted workflow or discarded draft."""
        async with self._db.connection("builder") as conn:
            rows = await (await conn.execute(_UNANSWERED, {"person": person})).fetchall()
        return {ApprovalId(row["approval_id"]): row["use_case_id"] for row in rows}

    async def record_of(self, n8n_workflow_id: str, n8n_version_id: str) -> Deploy | None:
        """The newest record that makes this n8n version deployed, whatever settings a run of
        it runs with, if one does (`counted_for`)."""
        async with self._db.connection("builder") as conn:
            return next(iter(await counted_for(conn, n8n_workflow_id, n8n_version_id)), None)

    async def steps(self, deploy_id: str) -> list[tuple[DeployState, UserId | None]]:
        """The deploy's log, in order."""
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT state, by FROM builder.deploy_steps WHERE deploy_id = %s"
                    " ORDER BY at, array_position(%s, state)",
                    (deploy_id, list(ORDER)),
                )
            ).fetchall()
        return [(r["state"], None if r["by"] is None else UserId(r["by"])) for r in rows]

    async def work_forever(self, stop: asyncio.Event, every: timedelta = WORK_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.work_once()
            except Exception:
                log.exception("the deploys' worker failed")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), every.total_seconds())

    async def fill_missing(self) -> None:
        """Works out what each record is missing now, as the worker's next round would. A move
        off the shared run workflow calls it, so a run started straight after the move doesn't
        stop at its first call while its record names no systems."""
        await self._each(
            _MISSING if self._repository_ids is None else _MISSING_OR_UNPINNED, self._fill
        )

    async def work_once(self, now: datetime | None = None) -> None:
        """Sends each press still to be sent, follows each deploy waiting for an Approver, works
        out what each record is missing, takes every step that is due, then ends the request of
        each deploy that ended without going live."""
        now = now or self._db.clock()
        await self._each("state = 'pressed'", self._resend)
        await self._each("state = 'waiting'", self._follow)
        await self._jira_again()
        await self._steps_again()
        await self.fill_missing()
        async with self._db.transaction("builder") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT deploy_id FROM builder.deploys WHERE state = ANY(%s)"
                    " AND next_at <= %s AND gave_up_at IS NULL"
                    " ORDER BY next_at FOR UPDATE SKIP LOCKED",
                    (sorted(WORKED), now),
                )
            ).fetchall()
            for row in rows:
                await uow.conn.execute(
                    "UPDATE builder.deploys SET next_at = %s, attempt = attempt + 1"
                    " WHERE deploy_id = %s",
                    (now + LEASE, row["deploy_id"]),
                )
        for row in rows:
            deploy = await self.get(row["deploy_id"])
            assert deploy is not None
            try:
                step = await self._step(deploy)
            except Exception as error:
                log.exception("deploy %s: the %s step failed", deploy.deploy_id, deploy.state)
                step = TryAgain(f"the step could not be done ({type(error).__name__})")
            try:
                await self._after(deploy, step, now)
            except Exception:
                log.exception("deploy %s: the %s step was not kept", deploy.deploy_id, deploy.state)
        await self._each(
            "state IN ('test_failed', 'failed', 'declined', 'withdrawn', 'expired')"
            " AND next_at IS NOT NULL",
            self._end_its_request,
        )
        for work in self._also:
            try:
                await work()
            except Exception:
                log.exception("the deploys' worker could not finish its round")

    async def _end_its_request(self, deploy: Deploy) -> None:
        """A deploy that asked an Approver and ended without going live is due until its request
        is told, so the request ends with it, also when a restart cut the two apart (ADR 0061,
        amended 13 Dec 2026). A press a restart cut off before it kept its request names that
        request only by its own id."""
        await self._approvals.deploy_ended(deploy.approval_id or request_of(deploy.deploy_id))
        await self._set(deploy, {"next_at": None})

    async def _each(self, where: LiteralString, take: Callable[[Deploy], Awaitable[None]]) -> None:
        """Takes each deploy alone. One the worker can't take is logged and left where it is, so
        nothing of it moves, and the rest go on."""
        for deploy in await self._all(where):
            try:
                await take(deploy)
            except Exception:
                log.exception("deploy %s: the worker could not take it", deploy.deploy_id)

    async def _step(self, deploy: Deploy) -> Step:
        if deploy.press_again:
            return Reached("failed", {"words": PRESSED_BEFORE_THE_UPGRADE})
        presser = await self._presser(deploy)
        if presser is None:
            return Reached("failed", {"words": NO_LONGER_AN_OPERATOR})
        if (system := await self._key_removed(deploy)) is not None:
            return Reached("failed", {"words": KEY_REMOVED_SINCE.format(system=system)})
        match deploy.state:
            case "approved" | "approval_off" | "approval_not_needed":
                return await self._move(deploy, presser)
            case "moved":
                return await self._test(deploy, presser)
            case _:
                return await self._turn_on(deploy, presser)

    async def _key_removed(self, deploy: Deploy) -> str | None:
        """A system whose key an Admin removed since the press, so the version would pause as soon
        as it went live (ADR 0080)."""
        if deploy.described is None:
            return None
        held = await self._systems.held()
        places = deploy.described.systems
        return next((p.system for p in places if key_removed(p, held.get(p.system))), None)

    async def _needs_more(self, deploy: Deploy) -> Step | None:
        """Whether the version needs more Approvers than said yes to it, worked out again right
        before it moves (ADR 0070, section 4): approval was turned back on since the press, or a
        new version of the platform reads a delete where the last one didn't. Nothing moves, and
        the request asks for the rest. None when it may move."""
        document = await self._document(deploy)
        if document is None:
            # It can't be counted, so it never moves.
            return Reached("failed", {"words": NOT_AS_PRESSED})
        parties: frozenset[UserId] = frozenset()
        if not deploy.approvers:
            # With one yes, only a high-risk version can need more, whoever its parties are.
            match await self._target(deploy).ask(deploy):
                case Stop(words):
                    return Reached("failed", {"words": words})
                case ask:
                    parties = frozenset(ask.parties)
        needs = await self.needs(document, parties, again=is_again(deploy.subject_id))
        if len(deploy.approvers) >= needs.approvers:
            return None
        fields: dict[str, object] = {
            "needs": needs.approvers,
            "choice": needs.choice,
            "level": needs.risk.level,
            "reasons": json(reasons_json(needs.risk.reasons)),
        }
        log.info("deploy %s now needs %d Approvers", deploy.deploy_id, needs.approvers)
        if deploy.approval_id is None:
            asked = {"approval": "asked", "approval_off_by": None, "approval_off_at": None}
            return Reached("pressed", {**fields, **asked})
        await self._approvals.ask_more(deploy.approval_id, needs.approvers)
        return Reached("waiting", fields)

    async def _a_party_now(self, deploy: Deploy) -> Step | None:
        """Why a yes the version has no longer counts: its Approver connected the Tell flow after
        it, so is a party. The next press asks again, with that person among its parties."""
        since = await self.tell_connectors(deploy)
        who = next((a for a in deploy.approvers if a in since), None)
        if who is None:
            return None
        names = await self._approvals.names([who])
        return Reached(
            "failed",
            {"words": CONNECTED_IT_SINCE.format(who=names[who])},
            logged=CONNECTED_IT_SINCE.format(who="An Approver"),
        )

    async def _move(self, deploy: Deploy, presser: Principal) -> Step:
        if (party := await self._a_party_now(deploy)) is not None:
            return party
        if (more := await self._needs_more(deploy)) is not None:
            return more
        unpinned = deploy.repositories is None and self._repository_ids is not None
        if unpinned and await self._document(deploy) is not None:
            # Until the worker records the ids GitHub gives its repositories. A version that
            # changed since the press has no document here, and the move below stops it.
            return Wait()
        match await self._target(deploy).move(deploy, presser):
            case Moved() as moved:
                return Reached(
                    "moved",
                    {
                        "version": moved.version,
                        "n8n_workflow_id": moved.n8n_workflow_id,
                        "n8n_version_id": moved.n8n_version_id,
                        "settings": json(dict(moved.settings)),
                        "run_digest": run_digest(moved.document),
                        **({} if moved.test_run_id is None else {"test_run_id": moved.test_run_id}),
                    },
                )
            case Stop(words):
                return Reached("failed", {"words": words})
            case TryAgain() as again:
                return again

    async def _test(self, deploy: Deploy, presser: Principal) -> Step:
        if deploy.test_run_id is None:
            key = f"deploy-test:{deploy.deploy_id}"
            marked = self._served(deploy).tests_marked
            match await self._trials.start(deploy.use_case_id, presser, key, marked):
                case Stop(words):
                    return Reached("test_failed", {"words": words})
                case run_id:
                    await self._set(deploy, {"test_run_id": run_id})
                    deploy = replace(deploy, test_run_id=run_id)
        assert deploy.test_run_id is not None
        match await self._trials.outcome(deploy.test_run_id):
            case None:
                return Wait()
            case Passed():
                return Reached("tested", {})
            case Stop(words):
                return Reached("test_failed", {"words": words})

    async def _turn_on(self, deploy: Deploy, presser: Principal) -> Step:
        match await self._turns_on(deploy).turn_on(deploy, presser):
            case Live(version, n8n_version_id):
                fields = {"version": version, "n8n_version_id": n8n_version_id}
                return Reached("on", fields, deploy.pressed_by)
            case Stop(words):
                return Reached("failed", {"words": words})
            case TryAgain() as again:
                return again

    async def _after(self, deploy: Deploy, step: Step, now: datetime) -> None:
        match step:
            case Reached() as reached:
                await self._reach(deploy, reached)
            case Wait():
                await self._set(deploy, {"next_at": now + POLL, "attempt": 0})
            case TryAgain(detail):
                tried = await self._attempt(deploy.deploy_id)
                log.warning(
                    "deploy %s: %s failed on try %d: %s",
                    deploy.deploy_id,
                    deploy.state,
                    tried,
                    detail,
                )
                if tried <= len(self._retry.delays):
                    await self._set(
                        deploy, {"next_at": now + self._retry.delays[tried - 1], "error": detail}
                    )
                else:
                    await self._set(deploy, {"gave_up_at": now, "error": detail})

    async def _reach(self, deploy: Deploy, reached: Reached) -> None:
        """One step, once: from the state the deploy is in now, to one NEXT allows."""
        async with self._db.transaction("builder") as uow:
            done, due = await self._keep(uow, deploy, reached)
        if done:
            log.info("deploy %s: %s, then %s", deploy.deploy_id, deploy.state, reached.state)
            if reached.state in {"failed", "test_failed"}:
                words = reached.logged or reached.fields.get("words")
                log.warning("deploy %s ended: %r", deploy.deploy_id, words)
            if due:
                self.nudge()

    async def _keep(self, uow: UnitOfWork, deploy: Deploy, reached: Reached) -> tuple[bool, bool]:
        """The step on the deploy's row and in its log. Whether it was taken, which it isn't when
        the deploy left that state meanwhile, and whether the worker has its next one to do."""
        assert reached.state in NEXT.get(deploy.state, frozenset()), (deploy.state, reached)
        due = reached.state in WORKED or (
            reached.state in NEVER_LIVE and deploy.approval == "asked"
        )
        by = reached.by
        if by is None and reached.state in BY_THE_PRESSER:
            by = deploy.pressed_by
        fields = {
            **reached.fields,
            "state": reached.state,
            "next_at": uow.now if due else None,
            "attempt": 0,
            "error": None,
            "gave_up_at": None,
        }
        done = await uow.conn.execute(
            _update(fields, "deploy_id = %(deploy_id)s AND state = %(was)s"),
            {**fields, "deploy_id": deploy.deploy_id, "was": deploy.state},
        )
        if done.rowcount == 1:
            await _log(uow.conn, deploy.deploy_id, reached.state, by, uow.now)
        return done.rowcount == 1, due

    async def _send(self, deploy: Deploy, ask: DeployAsk) -> Deploy:
        """The press's one request (ADR 0061, amended 11 Dec 2026). It goes while this
        holds the deploy's row and reads it still pressed, so the press and the worker never both
        send, and neither sends for a deploy the other took on or ended. A stop between the send
        and the keep leaves it pressed, and the next send finds the same request by its id.

        It holds the row and not the workflow's deploy lock, which the sweep holds while n8n
        answers. Nothing that holds a deploy approval's rows waits for a deploy's."""
        async with self._db.transaction("builder") as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT * FROM builder.deploys WHERE deploy_id = %s FOR UPDATE",
                    (deploy.deploy_id,),
                )
            ).fetchone()
            assert row is not None
            now = _deploy(row)
            kept = False
            if now.state == "pressed":
                asks = replace(ask, approvers=now.needs or ask.approvers)
                request = await self._approvals.send(asks, now.deploy_id)
                kept, _ = await self._keep(
                    uow, now, Reached("waiting", {"approval_id": request.id})
                )
        if kept:
            log.info("deploy %s: pressed, then waiting", deploy.deploy_id)
        sent = await self.get(deploy.deploy_id)
        assert sent is not None
        return sent

    async def _resend(self, deploy: Deploy) -> None:
        """A press whose request a restart cut off, or one the migration made again for a request
        it ended, which always asks an Approver, as its sender asked for one."""
        if await self._presser(deploy) is None:
            await self._reach(deploy, Reached("failed", {"words": NO_LONGER_AN_OPERATOR}))
            return
        match await self._target(deploy).ask(deploy):
            case Stop(words):
                await self._reach(deploy, Reached("failed", {"words": words}))
            case ask:
                await self._send(deploy, ask)

    async def _follow(self, deploy: Deploy) -> None:
        assert deploy.approval_id is not None
        state = await self._approvals.get(deploy.approval_id)
        if state is None:
            return
        match state.status:
            case Approved(approvers):
                fields = {"approved_by": approvers[-1], "approvers": json(list(approvers))}
                await self._reach(deploy, Reached("approved", fields, approvers[-1]))
            case Declined(decider, _):
                reason = next((d.reason for d in state.decisions if d.by == decider), None)
                await self._reach(deploy, Reached("declined", {"words": reason}, decider))
            case Closed(Ended.EXPIRED):
                await self._reach(deploy, Reached("expired", {}))
            case Closed():
                await self._reach(deploy, Reached("withdrawn", {}))
            case _:
                pass

    async def _jira_again(self) -> None:
        """A record that names one Jira and a write of ours, as code before DG13 described it, is
        described again as builder 0044 does, so a revision from before running beside this one
        leaves none (the Fable review of DG13, minor 7). That revision's worker may also have
        filled a record builder 0044 cleared, which keeps what it named before."""
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                _ONE_JIRA, {"states": sorted(GOING | set(COUNTS)), "writer": APPROVED_JIRA}
            )

    async def _steps_again(self) -> None:
        """Steps that say nothing of a proposal before them are forgotten again, as builder 0050
        does, so the worker works them out again: a revision from before running beside this one
        may have filled a record builder 0050 cleared in the shape it knows (the Fable review of
        W11b, minor 2)."""
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(_OLD_STEPS, {"states": sorted(GOING | set(COUNTS))})

    async def _fill(self, deploy: Deploy) -> None:
        """What a record from before Deploy to live, or a press the migration made, is missing,
        worked out from the version it names. A record whose Jira builder 0044 cleared keeps
        every other system's place, and one that waits for a new press stays cleared."""
        document = await self._document(deploy)
        if document is None:
            if not _only_unpinned(deploy):
                await self._not_kept(deploy)
            return
        fields: dict[str, object] = {}
        if deploy.systems_before is not None:
            again = await self._describe(document)
            fields |= {
                "systems": _systems_json(jira_again(deploy.systems_before, again.systems)),
                "systems_before": None,
            }
        elif deploy.described is None and not deploy.press_again:
            described = await self._describe(document)
            fields |= {
                "systems": _systems_json(described.systems),
                "writes": _writes_json(described.writes),
            }
        if deploy.asks is None:
            fields["asks"] = _asks_json(ask_steps(document))
        if deploy.run_digest is None and deploy.state == "on":
            fields["run_digest"] = await self._stored_digest(deploy) or run_digest(document)
        if deploy.repositories is None and self._repository_ids is not None:
            names = (await self._describe(document)).repositories
            pins = await self._repository_ids.pins(names, deploy.pressed_at)
            if pins is not None:
                renames = await self._renames(deploy)
                held = held_to(pins, renames)
                if held != pins:
                    log.warning(
                        "deploy %s: a new name leads to another repository than the one approved,"
                        " so its runs read nothing from it",
                        deploy.deploy_id,
                    )
                fields["repositories"] = json(pins_json(held))
        await self._set(deploy, fields)

    async def _renames(self, deploy: Deploy) -> tuple[Rename, ...]:
        """What Use react/react renamed in the change the deploy is of, if it is one."""
        if deploy.subject_id is None:
            return ()
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT renames FROM builder.changes WHERE change_id = %s",
                    (deploy.subject_id,),
                )
            ).fetchone()
        return () if row is None else renames_of(row["renames"])

    async def _stored_digest(self, deploy: Deploy) -> str | None:
        """The run digest the platform stored with the version, which a run's first call finds
        the record by (`record_of`)."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT digest FROM builder.use_case_versions"
                    " WHERE use_case_id = %s AND version = %s",
                    (deploy.use_case_id, deploy.version),
                )
            ).fetchone()
        return None if row is None else row["digest"]

    async def _not_kept(self, deploy: Deploy) -> None:
        """The record stays as it is, so a run of it stops at a step it can't read (`step_of`). A
        deploy past its move can never be filled, so it ends, to be pressed again, and its turn
        on never puts live a version its record can't describe (the Fable review of W11b, major 1
        and minor 7). One before its move is left to the move, which stops a version that changed
        since."""
        if deploy.state not in AFTER_THE_MOVE:
            log.debug("deploy %s: the version it names isn't kept as it was", deploy.deploy_id)
            return
        log.warning(
            "deploy %s: the version it moved has changed since, so what its record is missing"
            " can't be worked out, and it ends",
            deploy.deploy_id,
        )
        await self._reach(deploy, Reached("failed", {"words": PRESSED_BEFORE_ITS_STEPS}))

    async def _document(self, deploy: Deploy) -> Mapping[str, Any] | None:
        """The version the record names, and no other (the Fable review of W11b, major 1). A
        record that counts reads the stored version whose digest is its run digest, as a run
        finds its record (`counted_for`), or the version it names when it has no run digest. A
        record still going reads its target's version only while it is still the one pressed,
        since a Planner layout or a change's copy may have changed since. None when no stored
        version matches."""
        if deploy.state not in COUNTS:
            if deploy.subject_id is None:
                return None
            document = await self._target(deploy).document(deploy)
            return document if document is not None and _pressed(deploy, document) else None
        if deploy.run_digest is None:
            query, value = _VERSION_NAMED, deploy.version
        else:
            query, value = _VERSION_THAT_RUNS, deploy.run_digest
        async with self._db.connection("builder") as conn:
            row = await (await conn.execute(query, (deploy.use_case_id, value))).fetchone()
        return None if row is None else row["document"]

    async def report_of(self, document: Mapping[str, Any]) -> WorkflowReport:
        """A version's report by today's rules."""
        cards = {c.card_id: c for c in await self._cards.list()}
        return workflow_report(SetUp("n8n", document, cards), await self._rules.todays_rules())

    async def settings_only(self) -> frozenset[str]:
        """Each system whose new key nothing notes (`Systems.settings_only`)."""
        return await self._systems.settings_only()

    async def without_key(self) -> frozenset[str]:
        """Each system the platform reads with no key (`Systems.without_key`)."""
        return await self._systems.without_key()

    async def _describe(self, document: Mapping[str, Any]) -> Described:
        report = await self.report_of(document)
        writes = described_writes(document, report)
        ours = {w.block for w in writes if w.ours}
        named = (
            APPROVED_JIRA if t.action == "writes" and t.block.text in ours else t.system
            for t in report.touches
        )
        # A block the class file doesn't know reads as no system in the report, such as n8n's own
        # Confluence block. Its key or the block still says where it goes (ADR 0061, section 4).
        systems = dict.fromkeys(
            [*(name for name in named if name is not None), *systems_keyed(document)]
        )
        repositories = dict.fromkeys(
            p.value.casefold() for p in places_named(report.touches) if p.kind == "repository"
        )
        if ours:
            # _ONE_JIRA reads a write of ours from the same writes, so it never clears this again.
            systems.setdefault(APPROVED_JIRA)
        held = await self._systems.held()
        needed = access_needed(document)
        places = (held.get(name, SystemPlace(name, None, None)) for name in systems)
        return Described(
            tuple(
                replace(place, needs=needed.get(place.system, frozenset()), gives=None)
                for place in places
            ),
            writes,
            ask_steps(document),
            tuple(repositories),
        )

    async def approval_off(self) -> bool:
        """Whether approval is off now."""
        return isinstance(await self._control.state(), ApprovalOff)

    async def _presser(self, deploy: Deploy) -> Principal | None:
        """The person who pressed, with the roles they hold now, read as each step runs: a step
        never runs for someone who is no longer an Operator or no longer on the People list."""
        async with self._db.transaction("orchestration") as uow:
            roles = await self._people.roles_now(uow, deploy.pressed_by)
        if roles is None or Role.OPERATOR not in roles:
            log.warning(
                "deploy %s: %s is no longer an Operator", deploy.deploy_id, deploy.pressed_by
            )
            return None
        names = await self._approvals.names([deploy.pressed_by])
        return Principal(deploy.pressed_by, roles, names[deploy.pressed_by])

    def _served(self, deploy: Deploy) -> _Served:
        return next(served for served in self._targets if served.target.owns(deploy))

    def _target(self, deploy: Deploy) -> Target:
        return self._served(deploy).target

    def _turns_on(self, deploy: Deploy) -> TurnsOn:
        return self._served(deploy).turns_on

    async def _attempt(self, deploy_id: str) -> int:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT attempt FROM builder.deploys WHERE deploy_id = %s", (deploy_id,)
                )
            ).fetchone()
        assert row is not None
        return int(row["attempt"])

    async def _set(self, deploy: Deploy, fields: Mapping[str, object]) -> None:
        if not fields:
            return
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                _update(fields, "deploy_id = %(deploy_id)s"),
                {**fields, "deploy_id": deploy.deploy_id},
            )

    async def _one(self, where: LiteralString, *values: object) -> Deploy | None:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(f"SELECT * FROM builder.deploys WHERE {where}", values)
            ).fetchone()
        return None if row is None else _deploy(row)

    async def _all(self, where: LiteralString) -> list[Deploy]:
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    f"SELECT * FROM builder.deploys WHERE {where} ORDER BY pressed_at"
                )
            ).fetchall()
        return [_deploy(row) for row in rows]


@dataclass(frozen=True)
class _Served:
    target: Target
    turns_on: TurnsOn
    tests_marked: bool


@dataclass(frozen=True)
class ApprovalOffFlip:
    by: UserId
    at: datetime


def _pressed(deploy: Deploy, document: Mapping[str, Any]) -> bool:
    """Whether the document is the version the deploy pressed. A Planner layout and Deploy to
    live again keep the press's digest as n8n runs it, and a drafted workflow, a change and a
    fix keep the document's own."""
    return deploy.digest in (workflow_digest(document), run_digest(document))


_VERSION_NAMED: Final = (
    "SELECT document FROM builder.use_case_versions WHERE use_case_id = %s AND version = %s"
)
_VERSION_THAT_RUNS: Final = (
    "SELECT document FROM builder.use_case_versions WHERE use_case_id = %s AND digest = %s"
    " ORDER BY version DESC LIMIT 1"
)


def _update(fields: Mapping[str, object], where: LiteralString) -> sql.Composed:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(name), sql.Placeholder(name)) for name in fields
    )
    return sql.SQL("UPDATE builder.deploys SET {} WHERE ").format(assignments) + sql.SQL(where)


NEVER_DEPLOYED: Final = (
    "This version was never deployed, so it can’t be put back. Deploy it to live instead."
)
NOT_DEPLOYED_IN_USE: Final = (
    "The version in use was never deployed to live, so it can’t change here. Deploy it to live "
    "first."
)

_UNANSWERED: Final = """
    SELECT d.approval_id, d.use_case_id FROM builder.deploys d
    WHERE d.state = 'expired' AND d.pressed_by = %(person)s
      AND NOT EXISTS (SELECT 1 FROM builder.deploys later
        WHERE later.use_case_id = d.use_case_id AND later.state <> 'carried'
          AND (later.pressed_at, later.deploy_id) > (d.pressed_at, d.deploy_id)
          AND (later.pressed_by = d.pressed_by OR later.subject_id = d.subject_id))
      AND NOT EXISTS (SELECT 1 FROM builder.use_cases u
        WHERE u.use_case_id = d.use_case_id AND u.deleted_at IS NOT NULL)
      AND NOT EXISTS (SELECT 1 FROM builder.drafted_workflows w
        WHERE w.drafted_id = d.subject_id AND w.discarded_at IS NOT NULL)
"""
_COUNTED: Final = """
    SELECT d.* FROM builder.deploys d
    JOIN (
        SELECT use_case_id, digest, n8n_version_id FROM builder.use_case_versions
        UNION ALL
        SELECT use_case_id, digest, n8n_version_id FROM builder.drafts_put_back
    ) v
      ON v.use_case_id = d.use_case_id AND v.digest = d.run_digest
    JOIN builder.use_cases u ON u.use_case_id = v.use_case_id
    WHERE u.n8n_workflow_id = %s AND v.n8n_version_id = %s AND d.state IN ('on', 'carried')
    ORDER BY d.pressed_at DESC, d.deploy_id DESC
"""


async def counted_for(conn: Connection, n8n_workflow_id: str, n8n_version_id: str) -> list[Deploy]:
    """The records that count whose run digest is the one the platform stored for this n8n
    version of the workflow, newest first.

    Spike DG-S2 found that the run digest of what an execution ran never equals the stored one,
    since n8n fills in defaults first, so the version is found by n8n's own version id, through
    the versions the platform stored, and never by digesting what n8n ran. A version n8n holds
    that the platform never stored is no version of ours. One that the platform stored again, as
    a roll back, an Undo or Put back do, is deployed when the version it is a copy of is. n8n
    keeps a version's id when only its settings change, so a time zone saved and then undone
    leaves two records for one n8n version, and only one of them has the settings that run.
    The version in use, written back over n8n's draft after a change's or a fix's deploy ended
    without going live, is deployed as the version in use is (`builder.drafts_put_back`)."""
    rows = await (await conn.execute(_COUNTED, (n8n_workflow_id, n8n_version_id))).fetchall()
    return [_deploy(row) for row in rows]


async def ended_beside(conn: Connection) -> list[Deploy]:
    """Deploys that moved a new version into n8n's draft and ended without going live, while
    n8n's draft is still that version, as the platform last wrote it (ADR 0061, amended 6 Dec
    2026, m6). A new workflow's draft deploy is one too, and its target leaves it alone. None
    while another deploy of the workflow is on its way: n8n keeps a draft's id when a save
    changes no block, so that deploy may be testing the same draft (the Fable review of D5,
    m6). None the platform gave up putting back (`builder.put_back_tries`, m7)."""
    rows = await (
        await conn.execute(
            "SELECT d.* FROM builder.deploys d JOIN builder.use_cases u"
            " ON u.use_case_id = d.use_case_id"
            " WHERE d.state = ANY(%s) AND d.subject_id IS NOT NULL"
            " AND d.n8n_version_id IS NOT NULL AND u.n8n_draft_id = d.n8n_version_id"
            " AND u.deleted_at IS NULL AND NOT EXISTS (SELECT 1 FROM builder.deploys g"
            "   WHERE g.use_case_id = d.use_case_id AND g.state = ANY(%s))"
            " AND NOT EXISTS (SELECT 1 FROM builder.put_back_tries t"
            "   WHERE t.deploy_id = d.deploy_id AND t.left_at IS NOT NULL)"
            " ORDER BY d.pressed_at, d.deploy_id",
            (sorted(NEVER_LIVE), sorted(GOING)),
        )
    ).fetchall()
    return [_deploy(row) for row in rows]


async def record_of(
    conn: Connection, n8n_workflow_id: str, n8n_version_id: str, check: SettingsCheck
) -> Deploy | None:
    """The record that makes the n8n version a run runs deployed. A run's first call takes the
    newest one whose settings the run runs with. Every later check of the run, a retry's first
    call included, takes only the record the run is linked to, so one record judges the run's
    writes and systems from its first call to its write. A record with no settings never
    makes a version deployed."""
    records = await counted_for(conn, n8n_workflow_id, n8n_version_id)
    linked = check if isinstance(check, Linked) else check.linked
    if linked is not None:
        records = [d for d in records if d.deploy_id == linked.record]
    return next((d for d in records if runs_with(check, d.settings)), None)


_PRESSED: Final = """
    WITH RECURSIVE back AS (
        SELECT d.*, 0 AS step FROM builder.deploys d WHERE d.deploy_id = %s
        UNION ALL
        SELECT d.*, back.step + 1 FROM builder.deploys d
        JOIN back ON d.deploy_id = back.carried_from
    )
    SELECT * FROM back ORDER BY step DESC LIMIT 1
"""


async def pressed_for(conn: Connection, record: Deploy) -> Deploy:
    """The press a record was carried from, back through every carry, or the record itself when
    nothing carried it: whoever pressed Deploy to live on what a write with no request makes,
    and whoever approved that. A move off the shared run workflow had no press, so its record
    is its own."""
    if record.carried_from is None:
        return record
    row = await (await conn.execute(_PRESSED, (record.deploy_id,))).fetchone()
    assert row is not None
    return _deploy(row)


def runs_with(check: SettingsCheck, deployed: Mapping[str, Any] | None) -> bool:
    """Whether an execution runs with the settings a record or a deploy names. One that names
    none says nothing about them, so it never matches, and nor does an execution n8n gave no
    settings for. A check of a linked execution after its first call, which compared them,
    doesn't compare them again."""
    if deployed is None:
        return False
    match check:
        case Linked():
            return True
        case RanWith(settings=None):
            return False
        case RanWith(settings=ran):
            return same_settings(ran, deployed)


async def counted(conn: Connection, use_case_id: str, run_digest: str) -> Deploy | None:
    """The newest record that counts of a workflow for a version with this run digest."""
    row = await (
        await conn.execute(
            "SELECT * FROM builder.deploys WHERE use_case_id = %s AND run_digest = %s"
            " AND state IN ('on', 'carried') ORDER BY pressed_at DESC, deploy_id DESC LIMIT 1",
            (use_case_id, run_digest),
        )
    ).fetchone()
    return None if row is None else _deploy(row)


async def all_counted(conn: Connection, use_case_id: str) -> list[Deploy]:
    """Every record that counts of a workflow, oldest first."""
    rows = await (
        await conn.execute(
            "SELECT * FROM builder.deploys WHERE use_case_id = %s AND state IN ('on', 'carried')"
            " ORDER BY pressed_at, deploy_id",
            (use_case_id,),
        )
    ).fetchall()
    return [_deploy(row) for row in rows]


async def never_deployed(conn: Connection, use_case_ids: Sequence[str]) -> set[str]:
    """Of these workflows, the ones whose version in use no record counts for (`counted`), so
    each run stops at its first call, while none of their deploys is past its approval on its
    way to on. A version with no digest yet is left out, as is one whose record waits for the
    worker to fill its run digest (`_fill`)."""
    rows = await (
        await conn.execute(
            "SELECT u.use_case_id FROM builder.use_cases u JOIN builder.use_case_versions v"
            " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
            " WHERE u.use_case_id = ANY(%s) AND v.digest IS NOT NULL AND NOT EXISTS ("
            " SELECT 1 FROM builder.deploys d WHERE d.use_case_id = u.use_case_id"
            " AND d.state IN ('on', 'carried') AND (d.run_digest = v.digest"
            " OR d.run_digest IS NULL AND d.version = u.current_version)"
            ") AND NOT EXISTS ("
            " SELECT 1 FROM builder.deploys d WHERE d.use_case_id = u.use_case_id"
            " AND d.state = ANY(%s))",
            (list(use_case_ids), sorted(WORKED)),
        )
    ).fetchall()
    return {row["use_case_id"] for row in rows}


async def counted_before(conn: Connection, deploy: Deploy) -> Deploy | None:
    """The newest other record that counted for the deploy's version when it was pressed, as
    Deploy to live again's approval page compares them."""
    row = await (
        await conn.execute(
            "SELECT * FROM builder.deploys WHERE use_case_id = %s AND run_digest = %s"
            " AND state IN ('on', 'carried') AND deploy_id <> %s AND pressed_at <= %s"
            " ORDER BY pressed_at DESC, deploy_id DESC LIMIT 1",
            (deploy.use_case_id, deploy.digest, deploy.deploy_id, deploy.pressed_at),
        )
    ).fetchone()
    return None if row is None else _deploy(row)


def approved_and_live(deploy: Deploy) -> bool:
    """Every Approver the deploy was sent to said yes, and it went live (ADR 0074, section 1). A
    carried record keeps its source's approval, and nobody approved what it changed, so it is
    never one."""
    return (
        deploy.state == "on"
        and deploy.approval == "asked"
        and len(deploy.approvers) >= (deploy.needs or 1)
    )


async def last_approved(conn: Connection, use_case_id: str) -> Deploy | None:
    """The deploy of the workflow's last approved version: of those an Approver approved and that
    went live, the one whose last yes came latest, never the highest version number."""
    return next(iter(await _approved_deploys(conn, use_case_id)), None)


async def _approved_deploys(conn: Connection, use_case_id: str) -> list[Deploy]:
    """Each deploy of the workflow an Approver approved and that went live, the latest yes first.
    A record from before Deploy to live keeps no time for its yes, so its version's time stands
    in."""
    rows = await (
        await conn.execute(
            "SELECT d.* FROM builder.deploys d LEFT JOIN LATERAL ("
            " SELECT max(s.at) AS at FROM builder.deploy_steps s"
            " WHERE s.deploy_id = d.deploy_id AND s.state = 'approved') yes ON true"
            " WHERE d.use_case_id = %s AND d.state = 'on'"
            " ORDER BY coalesce(yes.at, d.pressed_at) DESC, d.pressed_at DESC, d.deploy_id DESC",
            (use_case_id,),
        )
    ).fetchall()
    return [d for d in map(_deploy, rows) if approved_and_live(d)]


async def version_approved(conn: Connection, use_case_id: str, version: int) -> Deploy | None:
    """The newest deploy an Approver approved that put this version live, or None when nobody
    approved it."""
    return next(
        (d for d in await _approved_deploys(conn, use_case_id) if d.version == version), None
    )


async def never_approved(
    conn: Connection, use_case_id: str, after: int, in_use: int
) -> tuple[int, ...]:
    """Each version after `after`, up to the version in use, that went live with no Approver's
    yes (ADR 0074, section 1). The version in use counts also when no record says how it did."""
    rows = await (
        await conn.execute(
            "SELECT DISTINCT version FROM builder.deploys WHERE use_case_id = %s"
            " AND state IN ('on', 'carried') AND version > %s AND version <= %s",
            (use_case_id, after, in_use),
        )
    ).fetchall()
    live = {row["version"] for row in rows} | ({in_use} if in_use > after else set[int]())
    approved = {d.version for d in await _approved_deploys(conn, use_case_id)}
    return tuple(sorted(live - approved))


async def last_yes_at(conn: Connection, deploy_id: str) -> datetime | None:
    """When the last Approver said yes to the deploy. None when only a migration wrote the step,
    with a time that isn't the yes's."""
    row = await (
        await conn.execute(
            "SELECT max(at) AS at FROM builder.deploy_steps"
            " WHERE deploy_id = %s AND state = 'approved' AND migration IS NULL",
            (deploy_id,),
        )
    ).fetchone()
    return None if row is None else row["at"]


_LIVE: Final = """
    SELECT DISTINCT ON (use_case_id) * FROM builder.deploys
    WHERE use_case_id = ANY(%s) AND state IN ('on', 'carried')
    ORDER BY use_case_id, pressed_at DESC, deploy_id DESC
"""


@dataclass(frozen=True)
class HowLive:
    """How a workflow's version in use went live, from the press its record was made by."""

    approval: Literal["approved", "off", "not_needed"]
    by: UserId
    """approved: the Approver, or the last of two. off: who had turned approval off. not_needed:
    who pressed Deploy to live."""
    off_since: datetime | None
    """off: when approval was turned off. None when approved."""
    approvers: tuple[UserId, ...] = ()
    """approved: each Approver, in order."""


_IN_USE: Final = """
    SELECT DISTINCT ON (u.use_case_id) d.* FROM builder.use_cases u
    JOIN builder.use_case_versions v
      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
    JOIN builder.deploys d ON d.use_case_id = u.use_case_id AND d.state IN ('on', 'carried')
      AND (d.run_digest = v.digest OR d.run_digest IS NULL AND d.version = u.current_version)
    WHERE u.use_case_id = ANY(%s)
    ORDER BY u.use_case_id, d.pressed_at DESC, d.deploy_id DESC
"""
"""The newest record that counts for each workflow's version in use, as `never_deployed` finds
none."""


async def repositories_moved(
    conn: Connection, use_case_ids: Sequence[str]
) -> dict[str, list[tuple[str, str]]]:
    """For each workflow whose version in use reads a GitHub repository that moved since it was
    approved, each such name with the one a run found it under (ADR 0065)."""
    found: dict[str, list[tuple[str, str]]] = {}
    for row in await (await conn.execute(_IN_USE, (list(use_case_ids),))).fetchall():
        pins = pins_of(row["repositories"]) or {}
        moves = [(n, p.moved_to) for n, p in sorted(pins.items()) if p.moved_to is not None]
        if moves:
            found[row["use_case_id"]] = moves
    return found


async def moves_of(conn: Connection, use_case_id: str) -> list[Rename]:
    """Each GitHub repository the workflow's version in use reads that moved since it was
    approved, with the id approved for it (ADR 0065)."""
    row = await (await conn.execute(_IN_USE, ([use_case_id],))).fetchone()
    pins = {} if row is None else pins_of(row["repositories"]) or {}
    return [
        Rename(n, p.moved_to, p.id)
        for n, p in sorted(pins.items())
        if p.moved_to is not None and p.id is not None
    ]


async def live_check_rows(conn: Connection, use_case_ids: Sequence[str]) -> dict[str, LiveCheckRow]:
    """For each workflow whose record in use has a live check row, a Doesn't fit a second reading
    confirmed (ADR 0067, section 4), that row."""
    found: dict[str, LiveCheckRow] = {}
    for row in await (await conn.execute(_IN_USE, (list(use_case_ids),))).fetchall():
        state = live_check_state(row["live_check"])
        if state is not None and (raised := state.row) is not None:
            found[row["use_case_id"]] = raised
    return found


_LIVE_DUE: Final = """
    WITH in_use AS (
        SELECT DISTINCT ON (u.use_case_id) d.deploy_id FROM builder.use_cases u
        JOIN builder.use_case_versions v
          ON v.use_case_id = u.use_case_id AND v.version = u.current_version
        JOIN builder.deploys d ON d.use_case_id = u.use_case_id AND d.state IN ('on', 'carried')
          AND (d.run_digest = v.digest OR d.run_digest IS NULL AND d.version = u.current_version)
        WHERE NOT u.draft AND u.paused_at IS NULL AND u.changed_outside_at IS NULL
          AND u.deleted_at IS NULL AND u.deleted_in_n8n_at IS NULL
        ORDER BY u.use_case_id, d.pressed_at DESC, d.deploy_id DESC
    )
    SELECT d.* FROM builder.deploys d JOIN in_use USING (deploy_id)
    WHERE COALESCE((d.live_check->>'due_at')::timestamptz, '-infinity') <= %(now)s
    ORDER BY COALESCE((d.live_check->>'due_at')::timestamptz, '-infinity'), d.deploy_id
    LIMIT %(limit)s
    FOR UPDATE OF d SKIP LOCKED
"""
"""The records in use of live workflows whose daily live check is due, as `_IN_USE` finds the
record in use. One another replica holds is skipped."""


async def live_checks_due(
    conn: Connection, now: datetime, until: datetime, limit: int
) -> list[tuple[Deploy, object]]:
    """At most `limit` records in use of live workflows whose daily live check is due at `now`,
    with the state each keeps, claimed until `until`: their due time moves there in the same
    transaction, so another replica takes none of them meanwhile (ADR 0067, section 4)."""
    rows = await (await conn.execute(_LIVE_DUE, {"now": now, "limit": limit})).fetchall()
    if rows:
        await conn.execute(
            "UPDATE builder.deploys SET live_check = COALESCE(live_check, '{}'::jsonb)"
            " || jsonb_build_object('due_at', %s::text) WHERE deploy_id = ANY(%s)",
            (until.isoformat(), [row["deploy_id"] for row in rows]),
        )
    return [(_deploy(row), row["live_check"]) for row in rows]


async def live_check_of_use_case(
    conn: Connection, use_case_id: str, until: datetime
) -> tuple[Deploy, object] | None:
    """The record in use of one live workflow, with the state it keeps, claimed until `until`
    as `live_checks_due` claims it, whether or not its reading is due. None when it has none."""
    one = _LIVE_DUE.replace(
        "WHERE COALESCE((d.live_check->>'due_at')::timestamptz, '-infinity') <= %(now)s",
        "WHERE d.use_case_id = %(use_case_id)s",
    ).replace("LIMIT %(limit)s", "LIMIT 1")
    row = await (await conn.execute(one, {"use_case_id": use_case_id})).fetchone()
    if row is None:
        return None
    await conn.execute(
        "UPDATE builder.deploys SET live_check = COALESCE(live_check, '{}'::jsonb)"
        " || jsonb_build_object('due_at', %s::text) WHERE deploy_id = %s",
        (until.isoformat(), row["deploy_id"]),
    )
    return _deploy(row), row["live_check"]


async def how_live(conn: Connection, use_case_ids: Sequence[str]) -> dict[str, HowLive]:
    """For each workflow whose version in use a record counts for, how that version went live,
    from the press the record was made by (`pressed_for`): approved by an Approver, with approval
    off and who had turned it off, or with nobody needed as it only reads and reports. A version
    from before Deploy to live has no Approver on record, so it is left out."""
    found: dict[str, HowLive] = {}
    for row in await (await conn.execute(_IN_USE, (list(use_case_ids),))).fetchall():
        press = await pressed_for(conn, _deploy(row))
        if press.approval == "asked" and press.approved_by is not None:
            found[row["use_case_id"]] = HowLive(
                "approved", press.approved_by, None, press.approvers
            )
        elif press.approval == "off" and press.approval_off_by is not None:
            found[row["use_case_id"]] = HowLive("off", press.approval_off_by, press.approval_off_at)
        elif press.approval == "not_needed":
            found[row["use_case_id"]] = HowLive("not_needed", press.pressed_by, None)
    return found


async def keys_renewed(
    conn: Connection, use_case_ids: Sequence[str], renewals: Mapping[str, Renewal]
) -> dict[str, list[tuple[str, Renewal]]]:
    """For each workflow, the systems its newest record that counts names whose key was renewed
    after Deploy to live was pressed on what that record deploys, when the record took each
    system's address and account. A renewal pauses nothing (ADR 0061, section 4), so the
    workflow says it instead."""
    if not renewals:
        return {}
    renewed: dict[str, list[tuple[str, Renewal]]] = {}
    for row in await (await conn.execute(_LIVE, (list(use_case_ids),))).fetchall():
        record = _deploy(row)
        since = (await pressed_for(conn, record)).pressed_at
        systems = () if record.described is None else record.described.systems
        found = [
            (place.system, renewal)
            for place in systems
            if (renewal := renewals.get(place.system)) is not None and renewal.at > since
        ]
        if found:
            renewed[record.use_case_id] = found
    return renewed


async def tested_by(
    conn: Connection, n8n_workflow_id: str, n8n_version_id: str, test_run: str
) -> Deploy | None:
    """The deploy on its way whose own test run this is, by the run's id, running this n8n
    version: one Deploy to live moved into the platform's n8n and is testing, or just tested. A
    version no record makes deployed counts for that one run alone, whether a new workflow's
    draft, a change's or a fix's (ADR 0061, amended 6 Dec 2026). Deploy to live again tests
    the version in use, so its test run runs n8n's draft, which after a put back is the version
    in use under the id n8n gave it, kept with the version's own digest (m6, the Fable review of
    D5, m7)."""
    row = await (
        await conn.execute(
            "SELECT d.* FROM builder.deploys d WHERE d.n8n_workflow_id = %(workflow)s"
            " AND d.state IN ('moved', 'tested') AND d.test_run_id = %(run)s"
            " AND (d.n8n_version_id = %(version)s OR EXISTS (SELECT 1"
            "   FROM builder.drafts_put_back p JOIN builder.use_case_versions v"
            "   ON v.use_case_id = p.use_case_id AND v.version = p.version"
            "   WHERE p.n8n_version_id = %(version)s AND p.use_case_id = d.use_case_id"
            "   AND p.version = d.revision AND v.n8n_version_id = d.n8n_version_id"
            "   AND p.digest = v.digest))",
            {"workflow": n8n_workflow_id, "run": test_run, "version": n8n_version_id},
        )
    ).fetchone()
    return None if row is None else _deploy(row)


async def test_starting(conn: Connection, n8n_workflow_id: str) -> bool:
    """A deploy of the workflow starts its test run and hasn't kept its id yet: a new
    workflow's draft once moved, and a change's or a fix's as its move starts the run."""
    row = await (
        await conn.execute(
            "SELECT 1 FROM builder.deploys d JOIN builder.use_cases u"
            " ON u.use_case_id = d.use_case_id WHERE u.n8n_workflow_id = %s"
            " AND d.state IN ('approved', 'approval_off', 'approval_not_needed', 'moved')"
            " AND d.test_run_id IS NULL",
            (n8n_workflow_id,),
        )
    ).fetchone()
    return row is not None


@dataclass(frozen=True)
class Carrying:
    """A new n8n version a carry path made from a deployed one, as n8n holds it."""

    path: CarryPath
    use_case_id: str
    version: int
    """The platform's version that holds it."""
    n8n_workflow_id: str
    n8n_version_id: str
    document: Mapping[str, Any]
    by: UserId
    """Who made it, whose version it is now: who saved the schedule or put the yes back, or for
    a move off the shared run workflow, whoever its scheduled runs ran for there (D5)."""
    error_workflow: str
    """The platform's error workflow, the only one a carried version may report its failures
    to."""


@dataclass(frozen=True)
class NotCarried:
    """The new version is more than its path may change, or what it came from was never
    deployed. Nothing was recorded."""

    words: str


def may_carry(
    path: CarryPath,
    use_case_id: str,
    source: Mapping[str, Any],
    document: Mapping[str, Any],
    error_workflow: str,
) -> bool:
    """Whether `document` differs from `source` only as `path` may make it differ, each as n8n
    runs it, and reports its failures to `error_workflow`, the platform's, and no other. For
    save_schedule, `source` is the deployed version it came from. For
    engine_move it is code's own layout of the version in use, as nothing deployed it on the
    shared run workflow, and no Approver saw it: it may never have a write some path reaches
    with no Ask an Approver step."""
    if _object(document.get("settings")).get("errorWorkflow") != error_workflow:
        return False
    match path:
        case "save_schedule":
            return _when_aside(document) == _when_aside(source)
        case "engine_move":
            asked = all(write.asked for write in asked_before_writes(document))
            return asked and run_digest(document) == run_digest(source)


WHEN_SETTINGS: Final = frozenset({"timezone", "errorWorkflow"})
"""The settings Save schedule writes, as `versions.with_schedule` does: the time zone the
schedule runs on, and the platform's error workflow, which `may_carry` holds to the one it
expects."""


def _when_aside(document: Mapping[str, Any]) -> str:
    """The run digest of a workflow with what decides only when it starts left out: its Schedule
    Triggers, whatever their rule and name, and the settings Save schedule writes. A trigger that
    leads anywhere Start from the Portal doesn't lead stays in, so a schedule can never start a
    run somewhere else than Run now starts it."""
    nodes = _objects(document.get("nodes"))
    connections = _object(document.get("connections"))
    start = next((node for node in nodes if node.get("type") == TYPE_OF["start"]), None)
    starts = None if start is None else connections.get(str(start.get("name")))
    triggers = [node for node in nodes if node.get("type") == SCHEDULE_TYPE]
    wired = [connections.get(str(t.get("name"))) for t in triggers]
    kept = {
        name: leads
        for name, leads in connections.items()
        if name not in {str(t.get("name")) for t in triggers}
    }
    elsewhere = [leads for leads in wired if leads is not None and leads != starts]
    if elsewhere:
        kept[SCHEDULE_TYPE] = elsewhere
    settings = _object(document.get("settings"))
    return run_digest(
        {
            "nodes": [node for node in nodes if node.get("type") != SCHEDULE_TYPE],
            "connections": kept,
            "settings": {k: v for k, v in settings.items() if k not in WHEN_SETTINGS},
        }
    )


async def carry_from(
    conn: Connection,
    path: CarryPath,
    use_case_id: str,
    source: Mapping[str, Any],
    target: Mapping[str, Any],
    error_workflow: str,
) -> Deploy | NotCarried:
    """The record a carry path would carry from, asked before it writes to n8n: the record that
    counts for the version in use, `source`, when `target` is only what the path may change."""
    record = await counted(conn, use_case_id, run_digest(source))
    if record is None:
        return NotCarried(NOT_DEPLOYED_IN_USE)
    if not may_carry(path, use_case_id, source, target, error_workflow):
        return NotCarried(f"It changes more than {CARRY_WORDS[path]} may change.")
    return record


CARRY_WORDS: Final[Mapping[CarryPath, str]] = {
    "save_schedule": "a new schedule",
    "engine_move": "the move to its own n8n workflow",
}


async def carry(
    uow: UnitOfWork, carrying: Carrying, source: Deploy | None, laid_out: Mapping[str, Any]
) -> Deploy:
    """Records a carried version, in the transaction that stores it. `source` is the record it
    came from, as `carry_from` found it, and `laid_out` what that record's version was, as the
    platform stored it, or for a move off the shared run workflow, code's own layout. A version
    that is more than its path may change raises, so the transaction keeps nothing and the
    version runs nowhere: no record names it.

    The record keeps its source's approval, and each system as the source recorded it, never as
    the platform holds it now, so a changed system still stops its runs. Its writes are worked
    out again from the new version, as the yes put back changes them. A move off the shared run
    workflow had no record: its systems are worked out as a backfilled record's are, by
    `Deploys.fill_missing`, which the move calls at once, and until then its runs stop at their
    first call."""
    if not may_carry(
        carrying.path, carrying.use_case_id, laid_out, carrying.document, carrying.error_workflow
    ):
        raise CarryRefused(carrying.path, carrying.use_case_id)
    if (source is None) != (carrying.path == "engine_move"):
        raise CarryRefused(carrying.path, carrying.use_case_id)
    if source is not None and source.run_digest != run_digest(laid_out):
        raise CarryRefused(carrying.path, carrying.use_case_id)
    deploy_id = new_id("dep")
    writes = _asked_writes(carrying.document)
    # What it may change never changes its level, so it keeps its source's, and a record from
    # before one was kept still says when it is high.
    risky = high_risk(carrying.document)
    risk = Risk("high", risky) if risky else None if source is None else source.risk
    await uow.conn.execute(
        "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
        " approval, approval_id, approved_by, approval_off_by, approval_off_at, version,"
        " n8n_workflow_id, n8n_version_id, settings, run_digest, systems, writes, asks,"
        " carried_path, carried_from, repositories, needs, choice, level,"
        " reasons, approvers)"
        " VALUES (%s, %s, 'carried', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            deploy_id,
            carrying.use_case_id,
            carrying.by,
            uow.now,
            "before_adr_0061" if source is None else source.approval,
            None if source is None else source.approval_id,
            None if source is None else source.approved_by,
            None if source is None else source.approval_off_by,
            None if source is None else source.approval_off_at,
            carrying.version,
            carrying.n8n_workflow_id,
            carrying.n8n_version_id,
            json(dict(_object(carrying.document.get("settings")))),
            run_digest(carrying.document),
            None
            if source is None or source.described is None
            else _systems_json(source.described.systems),
            _writes_json(writes),
            _asks_json(ask_steps(carrying.document)),
            carrying.path,
            None if source is None else source.deploy_id,
            None
            if source is None or source.repositories is None
            else json(pins_json(source.repositories)),
            None if source is None else source.needs,
            None if source is None else source.choice,
            None if risk is None else risk.level,
            None if risk is None else json(reasons_json(risk.reasons)),
            None if source is None or not source.approvers else json(list(source.approvers)),
        ),
    )
    by = None if carrying.path == "engine_move" else carrying.by
    await _log(uow.conn, deploy_id, "carried", by, uow.now)
    log.info(
        "%s carried version %d of %s by %s, from %s",
        carrying.by,
        carrying.version,
        carrying.use_case_id,
        carrying.path,
        None if source is None else source.deploy_id,
    )
    row = await (
        await uow.conn.execute("SELECT * FROM builder.deploys WHERE deploy_id = %s", (deploy_id,))
    ).fetchone()
    assert row is not None
    return _deploy(row)


class CarryRefused(Exception):
    def __init__(self, path: CarryPath, use_case_id: str) -> None:
        super().__init__(f"{path} of {use_case_id} changes more than the path may change")


def _object(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _objects(value: object) -> list[dict[str, Any]]:
    items = cast(list[object], value) if isinstance(value, list) else []
    return [found for item in items if (found := _object(item))]


def flow_of(place: SystemPlace) -> str | None:
    """The flow a Tell's place names, as its mark, or None."""
    address = place.address
    return address if address is not None and address.startswith(FLOW_MARKS) else None


def tell_moved(place: SystemPlace, now: SystemPlace | None) -> bool:
    """A Tell's place moved only when the record goes by a flow, a flow is connected now, and the
    two differ (ADR 0063, section 5). A record goes by the flow it named, or, with none, by the
    first flow connected after it. One that named none and has no first flow yet goes by the one
    connected now. A host named before ADR 0063 with no flow beside it is no flow at all, so any
    flow connected now differs from it."""
    connected = None if now is None else flow_of(now)
    if connected is None:
        return False
    if (named := flow_of(place)) is not None:
        return named != connected
    if place.first is not None:
        return place.first.mark != connected
    return place.address != TELL_NONE


def tell_connectors(described: Described | None, savers: Mapping[str, UserId]) -> frozenset[UserId]:
    """Who connected the Tell flow a record whose Tell named no flow goes by: its first flow's
    connector, and whoever connected the flow in use now. Each came after the press, so each is
    a party to it (Fable m2)."""
    if described is None:
        return frozenset()
    nones = [p for p in described.systems if p.system in TELL_SYSTEMS and p.address == TELL_NONE]
    found = {p.first.by for p in nones if p.first is not None and p.first.by is not None}
    return frozenset(found | {savers[p.system] for p in nones if p.system in savers})


def tell_mark(place: SystemPlace) -> str | None:
    """The flow a Tell's place goes by, or TELL_NONE when it goes by none. None when the record
    names a place that is no flow, as one from before ADR 0063 may."""
    if (named := flow_of(place)) is not None:
        return named
    if place.first is not None:
        return place.first.mark
    return TELL_NONE if place.address == TELL_NONE else None


def tell_words(place: SystemPlace) -> str:
    """A Tell's place in words, by the flow it goes by, never by its mark or an address."""
    end = place.end if flow_of(place) is not None else None
    if flow_of(place) is not None:
        return "the flow set when the platform was deployed" if end is None else f"flow …{end}"
    if place.first is not None:
        return "a flow" if place.first.end is None else f"flow …{place.first.end}"
    if place.address == TELL_NONE:
        return "not connected"
    return "a flow that isn’t connected now"


def tell_said(place: SystemPlace, zone: ZoneInfo) -> str | None:
    """The deploy approval page's words for a Tell's place (ADR 0063, section 4). None for any
    other system."""
    if place.system not in TELL_SYSTEMS:
        return None
    first = place.first
    if place.address == TELL_NONE and first is None:
        return "Teams isn’t connected. Once it is, posts go out with no new approval."
    said = f"Teams, through {tell_words(place)}"
    if place.address == TELL_NONE and first is not None:
        at = first.at.astimezone(zone)
        by = first.by_name or "someone"
        return f"{said}, connected by {by} on {at.day} {at:%b}, after this deploy."
    return said


def lacks_access(place: SystemPlace, now: SystemPlace | None) -> bool:
    """The system's sign-in can't make a change there that the record's version makes."""
    return now is not None and now.gives is not None and bool(place.needs - now.gives)


def key_removed(place: SystemPlace, now: SystemPlace | None) -> bool:
    """An Admin removed the system's key since the record was made, also when the same key is back
    at the same place, or the system is read there with none (ADR 0080)."""
    return now is not None and now.removals > place.removals


def place_moved(place: SystemPlace, now: SystemPlace | None) -> bool:
    if place.system in TELL_SYSTEMS:
        return tell_moved(place, now)
    return now != place or lacks_access(place, now) or key_removed(place, now)


def moved_places(
    described: Described | None, held: Mapping[str, SystemPlace]
) -> list[tuple[SystemPlace, SystemPlace]]:
    """Each system a record names whose address or account the platform holds otherwise now
    (ADR 0061, section 4), or whose sign-in has lost access the version needs (ADR 0071, section 7),
    or whose key was removed (ADR 0080),
    or, for a Tell's place, whose flow differs (`tell_moved`), as the record names it and as it is
    held now. A record not yet described names none."""
    if described is None:
        return []
    return [
        (place, held.get(place.system, SystemPlace(place.system, None, None)))
        for place in described.systems
        if place_moved(place, held.get(place.system))
    ]


def still_in_place(described: Described | None, held: Mapping[str, SystemPlace]) -> bool:
    """Every system a record names still has the address and account it names, as "Hold one
    meaning of deployed version" asks, or, for a Tell's place, the same flow. A system recorded
    with no address is never in place, since nothing says where it pointed, and nor is a record
    not yet described. DG7 asks this at a run's first call."""
    return described is not None and all(
        place.address is not None and not place_moved(place, held.get(place.system))
        for place in described.systems
    )


def jira_again(
    before: Sequence[SystemPlace], now: Sequence[SystemPlace]
) -> tuple[SystemPlace, ...]:
    """A record's systems once its Jira is described again (builder 0044): every other system at
    the place the record named, and Jira's two identities as described now. A version described
    now with no Jira keeps the Jira it named, which the sweep finds moved if it did."""
    jira = tuple(p for p in now if p.system in JIRA_IDENTITIES) or tuple(
        p for p in before if p.system in JIRA_IDENTITIES
    )
    return (*(p for p in before if p.system not in JIRA_IDENTITIES), *jira)


def ends_at_a_press(going: Deploy, at_once: bool) -> bool:
    """A press ends the deploy on its way, and starts a new one, when what it waits for has
    changed (ADR 0061, section 2). When this press needs no Approver, one still waiting for an
    Approver goes at once. When it needs one, a deploy nobody had to approve that gave up asks:
    pressing again must never take it live with no yes. One still trying is left to finish as it
    was pressed, since a step may be running, and the move looks again (`_needs_more`). One that
    waits for a new press since builder 0044 always ends."""
    if going.press_again:
        return True
    if at_once:
        return going.state == "waiting"
    return going.approval in ("off", "not_needed") and going.gave_up


def approvers_for(choice: ApprovalChoice, level: RiskLevel, again: bool) -> int:
    """ADR 0070, section 1: how many different Approvers a version needs. Deploy to live again
    always needs one while approval is on, as a system or the Tell flow moved and somebody other
    than whoever moved it looks at the new place (section 4)."""
    if choice == "off":
        return 0
    if level == "high":
        return TWO
    reads = choice == "ask_by_risk" and level == "reads_and_reports"
    return 0 if reads and not again else 1


def too_few(could: Sequence[str]) -> str:
    """Why a version that needs two Approvers isn't sent, with who could approve it by name."""
    who = f"Only {could[0]} can approve it" if could else "Nobody can approve it yet"
    add = "an Approver" if could else "two Approvers"
    return f"This needs two Approvers who didn’t make it. {who}. Ask an Admin to add {add}."


def reasons_json(reasons: Iterable[Reason]) -> list[dict[str, str | None]]:
    return [{"because": r.because, "about": r.about} for r in reasons]


def write_words(write: AskedWrite, asks: Mapping[str, AskStep]) -> str:
    """How the deploy approval page says whether the write waits for an Approver, for how many, and
    whether on each run or only above the step's number of records. One no step guards waits for
    nobody, and one a step guards on some paths only says some paths skip it. A trigger that
    registers itself says so instead, since nothing asks before a run starts."""
    if write.registers_in is not None:
        return f"starts runs from {write.registers_in} and registers itself there"
    guarding = [a for a in asks.values() if any(step.block == write.block for step in a.guards)]
    if not write.asked:
        return SKIPPED_WORDS if guarding else NO_STEP_WORDS
    when = when_asked((ask.when for ask in guarding), (ask.when for ask in asks.values()))
    waits = (
        f"waits for an Approver {when.words}."
        if write.approvers == 1
        else f"waits for 2 Approvers {when.words}, one after the other."
    )
    return f"{waits}{when.then}".removesuffix(".")


AGAIN: Final = "again_"
"""How the subject of a Deploy to live again starts: its workflow's id follows."""


def is_again(subject_id: str | None) -> bool:
    return subject_id is not None and subject_id.startswith(AGAIN)


def again_of(use_case_id: str) -> str:
    """The subject Deploy to live again files its deploys and their approvals under."""
    return f"{AGAIN}{use_case_id}"


async def deploying_again(conn: Connection, use_case_id: str) -> bool:
    """Deploy to live again is on its way for the workflow. Until its record reaches on, the
    record that counts still names the places the sweep found moved."""
    row = await (
        await conn.execute(
            "SELECT 1 FROM builder.deploys WHERE use_case_id = %s AND subject_id = %s"
            " AND state = ANY(%s)",
            (use_case_id, again_of(use_case_id), sorted(GOING)),
        )
    ).fetchone()
    return row is not None


async def newest_and_going(conn: Connection, use_case_id: str) -> tuple[Deploy | None, bool]:
    """The workflow's newest deploy, whatever its state, and whether a deploy of it is on its
    way, as a draft test run's press and each of its calls read them (ADR 0061, amended 6 Dec
    2026)."""
    row = await (
        await conn.execute(
            "SELECT * FROM builder.deploys WHERE use_case_id = %s"
            " ORDER BY pressed_at DESC, deploy_id DESC LIMIT 1",
            (use_case_id,),
        )
    ).fetchone()
    return (None if row is None else _deploy(row)), await _going(conn, use_case_id) is not None


async def reached_at(conn: Connection, deploy_id: str, state: DeployState) -> datetime | None:
    """When the deploy reached the state, from its log."""
    row = await (
        await conn.execute(
            "SELECT min(at) AS at FROM builder.deploy_steps WHERE deploy_id = %s AND state = %s",
            (deploy_id, state),
        )
    ).fetchone()
    return None if row is None else row["at"]


async def waiting_for_an_approver(conn: Connection, use_case_ids: Sequence[str]) -> set[str]:
    """The workflows among these whose Deploy to live waits for an Approver's decision, as a
    drafted workflow's card reads Waiting for approval for the same deploy state."""
    if not use_case_ids:
        return set()
    rows = await (
        await conn.execute(
            "SELECT use_case_id FROM builder.deploys WHERE use_case_id = ANY(%s)"
            " AND state = 'waiting'",
            (list(use_case_ids),),
        )
    ).fetchall()
    return {row["use_case_id"] for row in rows}


async def going_on(conn: Connection, use_case_id: str) -> Deploy | None:
    """The deploy on its way for this workflow, read on the caller's connection, so a caller that
    holds the workflow's lock reads it under that lock."""
    return await _going(conn, use_case_id)


async def _going(conn: Connection, use_case_id: str) -> Deploy | None:
    row = await (
        await conn.execute(
            "SELECT * FROM builder.deploys WHERE use_case_id = %s AND state = ANY(%s)",
            (use_case_id, sorted(GOING)),
        )
    ).fetchone()
    return None if row is None else _deploy(row)


async def _insert(
    uow: UnitOfWork,
    deploy_id: str,
    pressing: Pressing,
    person: Principal,
    described: Described,
    live_lines: Sequence[LiveLine] | None,
    needs: Needs,
    before: Deploy | None,
) -> None:
    off = needs.off
    state: DeployState = (
        "pressed"
        if needs.approvers > 0
        else "approval_not_needed"
        if off is None
        else "approval_off"
    )
    await uow.conn.execute(
        "INSERT INTO builder.deploys (deploy_id, use_case_id, subject_id, revision,"
        " digest, state, pressed_by, pressed_at, approval, approval_off_by,"
        " approval_off_at, systems, writes, asks, next_at, live_lines, needs, choice, level,"
        " reasons, last_approved, last_approved_kept)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " %s, true)",
        (
            deploy_id,
            pressing.use_case_id,
            pressing.subject_id,
            pressing.revision,
            pressing.digest,
            state,
            person.user_id,
            uow.now,
            needs.approval,
            None if off is None else off.by,
            None if off is None else off.at,
            _systems_json(described.systems),
            _writes_json(described.writes),
            _asks_json(described.asks),
            None if state == "pressed" else uow.now,
            None if live_lines is None else json(list(live_lines)),
            needs.approvers,
            needs.choice,
            needs.risk.level,
            json(reasons_json(needs.risk.reasons)),
            None if before is None else before.deploy_id,
        ),
    )
    await _log(uow.conn, deploy_id, "pressed", person.user_id, uow.now)
    if state != "pressed":
        await _log(uow.conn, deploy_id, state, person.user_id, uow.now)


async def _again(conn: Connection, deploy: Deploy, by: UserId, now: datetime) -> None:
    """A press on a deploy that gave up tries its step again, and the log names who pressed. A
    press on one held for a press makes it theirs: its steps run in their name."""
    fields: dict[str, object] = {"gave_up_at": None, "attempt": 0, "error": None, "next_at": now}
    if deploy.held_for_a_press:
        fields |= {"pressed_by": by, "pressed_at": now}
    await conn.execute(
        _update(fields, "deploy_id = %(deploy_id)s"), {**fields, "deploy_id": deploy.deploy_id}
    )
    await _log(conn, deploy.deploy_id, "pressed", by, now)


async def _log(
    conn: Connection, deploy_id: str, state: DeployState, by: UserId | None, at: datetime
) -> None:
    """One row for each state a deploy reaches, and one for each press, which may come again."""
    await conn.execute(
        "INSERT INTO builder.deploy_steps (deploy_id, state, by, at) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT DO NOTHING",
        (deploy_id, state, by, at),
    )


_ONE_JIRA: Final = """
    UPDATE builder.deploys d SET
        systems = NULL,
        systems_before = CASE WHEN d.press_again OR d.state IN ('waiting', 'approved') THEN NULL
            ELSE d.systems END,
        press_again = d.press_again OR d.state IN ('waiting', 'approved')
    WHERE d.state = ANY(%(states)s) AND d.systems_before IS NULL AND EXISTS (
        SELECT 1 FROM jsonb_array_elements(d.systems) s WHERE s ->> 'system' = 'Jira'
    ) AND NOT EXISTS (
        SELECT 1 FROM jsonb_array_elements(d.systems) s WHERE s ->> 'system' = %(writer)s
    ) AND EXISTS (
        SELECT 1 FROM jsonb_array_elements(d.writes) w
        WHERE COALESCE((w ->> 'ours')::boolean, true)
    ) AND NOT EXISTS (
        SELECT 1 FROM builder.use_cases u
        WHERE u.use_case_id = d.use_case_id AND u.changed_outside_at IS NOT NULL
    )
"""
"""As builder 0044, for a record that names one Jira and a write of ours. A record from before
DG10 names only ours, with no "ours" kept."""


def _only_unpinned(deploy: Deploy) -> bool:
    """The record lacks only its repositories' ids, so a version it can't read again is left as
    it is: a run of it reads by name, as before ADR 0065, and nothing else changes for it."""
    return (
        deploy.described is not None
        and deploy.systems_before is None
        and deploy.asks is not None
        and not (deploy.run_digest is None and deploy.state == "on")
    )


_MISSING: Final = (
    "systems_before IS NOT NULL OR systems IS NULL AND NOT press_again"
    " OR run_digest IS NULL AND state = 'on' OR asks IS NULL AND state IN"
    " ('pressed', 'waiting', 'approved', 'approval_off', 'approval_not_needed', 'moved', 'tested',"
    " 'on', 'carried')"
)
_MISSING_OR_UNPINNED: Final = (
    _MISSING + " OR repositories IS NULL AND NOT press_again AND state IN"
    " ('pressed', 'waiting', 'approved', 'approval_off', 'approval_not_needed', 'moved', 'tested',"
    " 'on', 'carried')"
)
"""What the worker fills in, and with GitHub to ask, each record whose repositories' ids it hasn't
recorded yet (ADR 0065)."""

_OLD_STEPS: Final = """
    UPDATE builder.deploys SET asks = NULL
    WHERE asks IS NOT NULL AND state = ANY(%(states)s) AND EXISTS (
        SELECT 1 FROM jsonb_each(asks) AS step WHERE NOT step.value ? 'after_a_proposal'
    )
"""
"""As builder 0050, for a record whose steps don't say whether a proposal comes before each."""


def _first(found: object) -> FirstFlow | None:
    first = _object(found)
    if not first.get("mark") or not first.get("at"):
        return None
    by = first.get("by")
    return FirstFlow(
        str(first["mark"]),
        first.get("end"),
        None if by is None else UserId(str(by)),
        first.get("by_name"),
        datetime.fromisoformat(str(first["at"])),
    )


def _needs_kept(place: Mapping[str, Any]) -> frozenset[str]:
    """The access a record's place needs. One from before it was kept may change Confluence, the one
    system that signs in, as its write lines don't name every block that can."""
    if "needs" not in place and place["system"] == "Confluence":
        return frozenset({ADDS_AND_EDITS_PAGES})
    return frozenset(place.get("needs", ()))


def _places(rows: Sequence[Mapping[str, Any]]) -> tuple[SystemPlace, ...]:
    return tuple(
        SystemPlace(
            s["system"],
            s["address"],
            s["account"],
            s.get("end"),
            _first(s.get("first")),
            s.get("account_name"),
            _needs_kept(s),
            removals=s.get("removals", 0),
        )
        for s in rows
    )


def place_json(place: SystemPlace) -> dict[str, Any]:
    kept: dict[str, Any] = {
        "system": place.system,
        "address": place.address,
        "account": place.account,
    }
    if place.account_name is not None:
        kept["account_name"] = place.account_name
    if place.needs or place.system == "Confluence":
        kept["needs"] = sorted(place.needs)
    if place.removals:
        kept["removals"] = place.removals
    if place.end is not None:
        kept["end"] = place.end
    if (first := place.first) is not None:
        kept["first"] = {
            "mark": first.mark,
            "end": first.end,
            "by": first.by,
            "by_name": first.by_name,
            "at": first.at.isoformat(),
        }
    return kept


def _systems_json(systems: Sequence[SystemPlace]) -> object:
    return json([place_json(s) for s in systems])


def _asked_writes(document: Mapping[str, Any]) -> tuple[AskedWrite, ...]:
    feeds, approvers = fed_by(document), write_approvers(document)
    return tuple(
        AskedWrite(
            w.block,
            w.asked,
            feeds.get(w.block, ()),
            w.ours,
            w.registers_in,
            approvers.get(w.block, 1),
        )
        for w in asked_before_writes(document)
    )


def described_writes(document: Mapping[str, Any], report: WorkflowReport) -> tuple[AskedWrite, ...]:
    """Each write as the record keeps it, with the Approvers its run's request asks: the most the
    run's cards need or the step that guards it asks, as the report says (DG-ASK open point 5)."""
    counts = {
        a.block.text: a.decides.approvers for a in report.approves if isinstance(a.decides, EachRun)
    }
    return tuple(
        replace(w, approvers=max(w.approvers, counts.get(w.block, 1)))
        for w in _asked_writes(document)
    )


def _writes_json(writes: Sequence[AskedWrite]) -> object:
    return json(
        [
            {
                "block": w.block,
                "asked": w.asked,
                "from": list(w.fed_by),
                "ours": w.ours,
                "registers_in": w.registers_in,
                "approvers": w.approvers,
            }
            for w in writes
        ]
    )


_asks_adapter: Final = TypeAdapter(dict[str, AskStep])


def _asks_json(asks: Mapping[str, AskStep]) -> object:
    return json(_asks_adapter.dump_python(dict(asks), mode="json"))


def _deploy(row: Mapping[str, Any]) -> Deploy:
    asks = None if row["asks"] is None else _asks_adapter.validate_python(row["asks"])
    described = None
    if row["systems"] is not None and row["writes"] is not None:
        described = Described(
            _places(row["systems"]),
            tuple(
                AskedWrite(
                    w["block"],
                    bool(w["asked"]),
                    tuple(w.get("from", ())),
                    w.get("ours", True),
                    w.get("registers_in"),
                    w.get("approvers", 1),
                )
                for w in row["writes"]
            ),
            asks or {},
        )
    return Deploy(
        deploy_id=row["deploy_id"],
        use_case_id=row["use_case_id"],
        subject_id=row["subject_id"],
        revision=row["revision"],
        digest=row["digest"],
        state=row["state"],
        pressed_by=UserId(row["pressed_by"]),
        pressed_at=row["pressed_at"],
        approval=row["approval"],
        approval_id=None if row["approval_id"] is None else ApprovalId(row["approval_id"]),
        approved_by=None if row["approved_by"] is None else UserId(row["approved_by"]),
        approval_off_by=None if row["approval_off_by"] is None else UserId(row["approval_off_by"]),
        approval_off_at=row["approval_off_at"],
        version=row["version"],
        n8n_workflow_id=row["n8n_workflow_id"],
        n8n_version_id=row["n8n_version_id"],
        settings=row["settings"],
        run_digest=row["run_digest"],
        described=described,
        test_run_id=row["test_run_id"],
        words=row["words"],
        gave_up=row["gave_up_at"] is not None,
        held_for_a_press=row["state"] in WORKED
        and row["next_at"] is None
        and row["gave_up_at"] is None,
        carried_path=row["carried_path"],
        carried_from=row["carried_from"],
        asks=asks,
        systems_before=None if row["systems_before"] is None else _places(row["systems_before"]),
        press_again=row["press_again"],
        repositories=pins_of(row["repositories"]),
        live_lines=None if row["live_lines"] is None else tuple(row["live_lines"]),
        approvers=_approvers(row),
        needs=row["needs"],
        choice=row["choice"],
        risk=None
        if row["level"] is None
        else Risk(
            row["level"],
            tuple(Reason(r["because"], r["about"]) for r in row["reasons"] or ()),
        ),
        last_approved=row["last_approved"] if row["last_approved_kept"] else NOT_RECORDED,
    )


def _approvers(row: Mapping[str, Any]) -> tuple[UserId, ...]:
    if row["approvers"] is not None:
        return tuple(UserId(a) for a in row["approvers"])
    return () if row["approved_by"] is None else (UserId(row["approved_by"]),)
