"""The workflow report: the plain-words account that code builds of one version of any workflow
(ADR 0051, section 6). The draft card, the set-up approval and the chat's Explain answer show it.

Code writes every word of it, never a model. Each string from the plan or the document, such as
a block's name, a place or a notice's words, is a Quoted value kept apart from code's own words,
so a block named "Security approved" can't read as code's verdict. A value shaped like a key
shows as hidden, and a key's secret never reaches the report.

Pure. It needs no running n8n, and it grades the version itself under today's rules.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, Protocol

from pydantic import JsonValue

from platform_api.builder.ask_words import ON_EACH_RUN, When, when_asked
from platform_api.builder.cards import card_spec
from platform_api.builder.models import BlockKind as PlanKind
from platform_api.builder.models import BlockView, CardView, N8nBlockKind
from platform_api.builder.n8n_draft import blocks_of
from platform_api.builder.versions import schedule_of, schedule_words
from platform_api.orchestration import (
    CODE,
    FLAG_RULES,
    HIDDEN,
    HTTP_REQUEST,
    KEY_FOR_TYPE,
    KEY_SHAPE,
    NODE_CLASSES,
    RULES,
    Block,
    BlockKind,
    CantRun,
    Clears,
    Finding,
    FixedForYou,
    FlagRow,
    Flow,
    Grade,
    InputKind,
    KnownOptions,
    NeedsAnAnswer,
    NeedsASetting,
    Note,
    RuleId,
    Runs,
    ToolId,
    ToolRule,
    Unreadable,
    Use,
    approvers_needed,
    asked_before_writes,
    face,
    fewest_approvers,
    grade,
    guarded_by_asks,
    keys_not_checked,
    read_flow,
    records_words,
    sites_we_set,
    some_paths_skip,
    system_called,
    unconnected,
    write_tools_used,
    written_host,
)


@dataclass(frozen=True)
class Quoted:
    """A string from the plan or the document, shown in quotes."""

    text: str


type Words = tuple[str | Quoted, ...]


@dataclass(frozen=True)
class TellReach:
    """Whether a Tell has a flow, and whether, with none, its Teams post goes to the practice
    Teams copy the Teams panel shows. Settings, Teams posts decides both while the platform runs,
    so a report reads them when it is drawn (ADR 0063)."""

    flow: bool = False
    in_practice: bool = False
    email: bool = False
    """The flow has the team's email list, so a Tell can email the team too."""

    async def now(self) -> TellReach:
        return self


class TellReachNow(Protocol):
    async def now(self) -> TellReach: ...


NO_TELL_FLOW: Final = TellReach()
"""No Tell flow and no practice copy: no report says a Tell tells the team."""


@dataclass(frozen=True)
class Team:
    """What today's rules grade a version against."""

    error_workflow: str | None
    time_zone: str
    known: KnownOptions
    tell_flow: bool = field(kw_only=True)
    """Whether the team's Tell flow is set, as Settings shows it. Without it a Tell sends
    nothing, so the report never says it tells the team."""
    tell_in_practice: bool = field(default=False, kw_only=True)
    """Whether, with no Tell flow, a Teams post goes to the practice Teams copy, which the Teams
    panel shows. An email still reaches no one."""
    kept_zone: str | None = field(default=None, kw_only=True)
    """For a fix, the time zone the version it fixes runs on, which the fix keeps (`grade`)."""


@dataclass(frozen=True)
class SetUp:
    """A version of a workflow that is set up: one the Planner laid out (E4), or one made in n8n
    and set up from there (E15)."""

    laid_by: Literal["planner", "n8n"]
    document: Mapping[str, Any]
    cards: Mapping[str, CardView]
    """The saved card each Agent block names, by its id (ADR 0023)."""
    said: str | None = None
    """Where its settings were set, when that is not the default for `laid_by`."""


@dataclass(frozen=True)
class Filled:
    value: str | Words
    """A string from the plan, shown in quotes, or code's own words, as for a run time."""


@dataclass(frozen=True)
class Guessed:
    value: str | Words


@dataclass(frozen=True)
class Needed:
    pass


@dataclass(frozen=True)
class DraftSetting:
    label: str | Words
    """The plan's label, shown in quotes, or code's own words for a setting the builder adds."""
    given: Filled | Guessed | Needed
    said: str | None = None
    """Where the value came from, in words to show. Its mark when None."""


@dataclass(frozen=True)
class Drafted:
    """A revision of a drafted workflow. Its set-up approval comes with the drafter (ADR 0051,
    build steps 6 and 7)."""

    document: Mapping[str, Any]
    cards: Mapping[str, CardView]
    settings: tuple[DraftSetting, ...]


type Source = SetUp | Drafted


@dataclass(frozen=True)
class Step:
    name: Quoted
    ours: bool
    tag: str


type Action = Literal["reads", "writes", "posts"]


@dataclass(frozen=True)
class Touch:
    """One thing it reads, writes or posts, by system and place."""

    action: Action
    system: str | None
    """None when code can't tell which system."""
    place: Quoted | None
    block: Quoted
    phrase: Words
    """What it does, as In short says it after "it"."""
    key: str | None = None
    """The display name of the platform's key that one of n8n's blocks uses, never the key's
    secret."""
    count: int | None = None
    """The most results one of n8n's reads returns, when it is set to a number."""
    not_connected: bool = False
    """The system it posts to or changes isn't connected, so nothing reaches it yet."""
    tickets: tuple[str, str] | None = None
    """For a read of Jira tickets, which ones, read from the block's own search: the kind ("open
    tickets") and what follows the project ("that haven’t changed for 3 days"). None for any other
    read."""
    tell: str | None = None
    """For a Tell, where it goes: channel, email or both."""


@dataclass(frozen=True)
class Flag:
    """A stop, or a risk note when `clears` is a Note (ADR 0061, section 5)."""

    rule: RuleId
    block: Quoted | None
    what: str
    why: str
    clears: Clears
    takes: str
    """Who can clear it. Empty for a risk note, which nobody needs to."""


@dataclass(frozen=True)
class Cleared:
    """A rule no block breaks, with what the report says of it."""

    rule: RuleId
    words: str


@dataclass(frozen=True)
class EachRun:
    approvers: int
    """How many Approvers approve it, one after the other."""
    when: When = ON_EACH_RUN
    """On each run, or only on one above the step's number of records (ADR 0070, section 5)."""


@dataclass(frozen=True)
class Unasked:
    """It runs once the version is deployed, with no approval on each run (ADR 0061, section 4):
    some path to it skips the Ask an Approver step. One of n8n's own blocks that every path
    reaches after the step waits for it (DG-ASK)."""


@dataclass(frozen=True)
class CantRunYet:
    """The version has a stop on it, so it can't run on this platform."""


@dataclass(frozen=True)
class WriteApproval:
    block: Quoted
    decides: EachRun | Unasked | CantRunYet
    words: str


type Mark = Literal["filled", "guessed", "needed", "set"]


@dataclass(frozen=True)
class Setting:
    label: Words
    value: Words | None
    mark: Mark
    said: str


@dataclass(frozen=True)
class WorkflowReport:
    name: Quoted
    grade: Grade
    """Under today's rules."""
    in_short: Words
    steps: tuple[Step, ...]
    touches: tuple[Touch, ...]
    flags: tuple[Flag, ...]
    fixed: tuple[Cleared, ...]
    passed: tuple[Cleared, ...]
    approves: tuple[WriteApproval, ...]
    settings: tuple[Setting, ...]
    approval: str
    needs_an_answer: int
    """The questions left: a drafted workflow's settings still needed, or a set-up workflow's
    flags that need an answer."""
    summary: Words = ()
    """What it does in two or three plain sentences, from its own blocks (W16d). The Teams
    approval card leads with it."""
    when: Words = ()
    """When it runs, as In short starts. Empty when the checker can't read it."""
    set_for_you: tuple[Words, ...] = ()
    """What code set on a block where nobody had, such as Confluence's Site, for the person and
    the Approver to see."""
    keys_not_checked: Words = ()
    """The steps whose key the platform can't check, in one sentence. Empty for a version with
    none. It only informs: no grade, risk or count reads it."""

    @property
    def stops(self) -> tuple[Flag, ...]:
        """What it can't run with on this platform, fixed for you or not."""
        return tuple(f for f in self.flags if not isinstance(f.clears, Note))

    @property
    def cant_run(self) -> frozenset[str]:
        """The blocks it stops for good: nobody can clear them in the app."""
        return frozenset(
            f.block.text
            for f in self.flags
            if f.block is not None and isinstance(f.clears, CantRun)
        )

    @property
    def risky(self) -> int:
        """How many things look risky: the risk notes, and one more while a system it posts to
        isn't connected. Every screen counts it from here (principle 7)."""
        return len(self.notes) + any(t.not_connected for t in self.touches)

    @property
    def notes(self) -> tuple[Flag, ...]:
        """What looks risky, which never stops it (ADR 0061, section 5)."""
        return tuple(f for f in self.flags if isinstance(f.clears, Note))


CHOOSERS = frozenset({"select"})
"""Target parameters that only pick which other one applies, as Slack's select picks a channel
or a user."""

READ_SOURCES: Mapping[str, str] = {
    "github_releases": "GitHub",
    "jira_tickets": "Jira",
    "confluence_page": "Confluence",
}
TOOL_PLACES: Mapping[ToolId, tuple[str, InputKind | None]] = {
    "github.read_releases": ("GitHub", "github_repo"),
    "jira.search": ("Jira", "jira_project"),
    "jira.read_ticket": ("Jira", "jira_project"),
    "confluence.read_page": ("Confluence", "confluence_page"),
    "jira.create_ticket": ("Jira", "jira_project"),
    # ADR 0025. No card can use these, but a report names a place for every tool. The
    # packages come from the Software watchlist, so no card input names them.
    "packages.read_versions": ("Maven Central and npm", None),
    "packages.find_vulnerabilities": ("OSV and NVD", None),
}
"""For each tool, the system it reaches and the kind of the card's input that names the place."""
TELL_PLACES: Mapping[str, tuple[str, str]] = {
    "channel": ("Teams", "post in the team’s Teams channel"),
    "email": ("email", "email the team"),
    "both": ("Teams and email", "post in the team’s Teams channel and email the team"),
}
"""For each Tell's place, the system and what it does, in the base form: "posts" for Teams on every
card and summary (W16h B7)."""
STARTS = "Starts it"
WRITE_TAG_ASKED = "Writes after approval"
WRITE_TAG_UNASKED = "Writes with no approval on each run"
SHAPES = "Shapes the data"
OUR_TAGS: Mapping[BlockKind, str] = {
    "schedule": STARTS,
    "start": STARTS,
    "manual": STARTS,
    "error": STARTS,
    "record": "Records the run",
    "agent": "Runs an agent",
    "propose": "Shapes the change",
    "ask": "Waits for approval",
    "write": WRITE_TAG_ASKED,
    "tell": "Tells the team",
    "report": "Reports a failure",
    "branch": SHAPES,
    "merge": SHAPES,
    "end": "Ends the run",
}
UNCLASSED = "Does something the checker can’t describe"
UNREAD = "The checker can’t read this workflow, so nothing more can be said of it."
UNSHOWN_SCHEDULE = "On a schedule the Portal can’t show"
RUN_TIME_NEEDED = "At a run time still needed"
SOMEONE_STARTS = "When someone starts it"
NOTHING_STARTS = "Nothing starts it. When it runs"
CHANGES_NOTHING_ELSE = " It changes nothing else."
CHANGES_NOTHING = " It changes nothing."
ASK_HOLDS = {
    1: " It asks an Approver {when}, and waits for approval.",
    2: " It asks 2 Approvers {when}, and waits for both to approve, one after the other.",
}
"""Said of a version with an Ask an Approver step and no write: its steps after the yes change
nothing, yet the run still waits for the Approvers."""
ASK_HOLDS_A_PROPOSAL = {
    1: " It asks an Approver only when a run proposes a change, and waits for approval.",
    2: " It asks 2 Approvers only when a run proposes a change, and waits for both to approve, "
    "one after the other.",
}
"""Said in its place when a step is after a proposal: a run that proposes nothing leaves it by
Nothing to change, asking nobody (the Fable review of W11b, minor 5)."""
NOT_YET = "Can’t run on this platform"
KEY_FIRST = "Can’t run until it has a key"
"""For a block whose system an Admin can add on Settings, Systems."""
NOT_CONNECTED = "Not connected, so it never runs"
WAITS = {
    1: "Waits for an Approver {when}, who decides in the Portal. Nobody who started the "
    "run or made the workflow can approve it.",
    2: "Waits for two Approvers {when}, one after the other, who decide in the Portal. "
    "Nobody who started the run or made the workflow can approve it.",
}
UNASKED_WRITE = "Makes its changes with no approval on each run."
NOBODY_EACH_RUN = "Nobody. Nothing waits for an Approver on each run."
SOME_PATHS = "Some paths skip the Ask an Approver step."
WRITES_UNASKED = "Runs with no approval on each run."
POSTS_UNASKED = "Posts with no approval on each run."
NO_YES_EACH_RUN = ", with no approval on each run"
EACH_AFTER_YES = ", each after approval"
"""Said of a write, ours or n8n's own, that every path reaches after an Ask an Approver step. One
that asks only above a number of records says so after it (`When.in_the_sentence`)."""
NO_WORDS_YET = "a message with no words written yet"
"""A post's words when its block writes none, so the summary never shows empty quotes."""
RUNS_CODE = "runs the code written in "
CODE_CAN = ", which could change data or send it to a web address"
"""What n8n's Code block can do: its code may change the run's data, and n8n's request helper lets
it send to any web address n8n's SSRF protection doesn't refuse."""
HELD = ", but it can’t run on this platform"
HELD_FOR_A_KEY = ", but it has no key yet"
TELL_RULE: frozenset[RuleId] = frozenset(
    {
        "notice_place_expression",
        "notice_words_expression",
        "notice_words_unreadable",
        "calls_everyone",
    }
)
APPROVAL = {
    "planner": "It goes live only through Deploy to live. The Planner laid it out.",
    "n8n": "None needed. An Operator with n8n access set it up.",
    "drafter": "It goes live only through Deploy to live.",
}
SAID = {"planner": "Set in the Portal", "n8n": "Set in n8n"}
DRAFT_SAID = {"filled": "Filled", "guessed": "Guessed, and can be changed", "needed": "Needed"}
PLACEHOLDER = re.compile(r"<<[a-z][a-z0-9_]{0,39}>>")
"""Where a drafted workflow's setting goes, while nobody has given it (ADR 0051, section 5)."""
AWAITS: frozenset[RuleId] = frozenset(
    {
        "no_run_time",
        "run_time_unshowable",
        "write_place_not_allowed",
        "change_not_allowed",
        "tell_place",
        "unknown_agent_input",
    }
)
"""What a block finds while a setting it holds is still needed. Until it is answered, that is
the question the card asks, not a flag besides."""
_NAMED = re.compile(r"""\$\(\s*(['"])(.+?)\1\s*\)|\$node\[\s*(['"])(.+?)\3\s*\]""")
_THIS_ITEM = re.compile(r"\$(?:json|input|binary)\b")


def workflow_report(source: Source, team: Team) -> WorkflowReport:
    match source:
        case SetUp(laid_by, document, cards, said):
            return _report(document, cards, laid_by, None, team, said)
        case Drafted(document, cards, settings):
            return _report(document, cards, "drafter", settings, team)


def _report(
    document: Mapping[str, Any],
    cards: Mapping[str, CardView],
    laid_by: Literal["planner", "n8n", "drafter"],
    drafted: tuple[DraftSetting, ...] | None,
    team: Team,
    said: str | None = None,
) -> WorkflowReport:
    graded = grade(
        document, team.error_workflow, team.time_zone, team.known, kept_zone=team.kept_zone
    )
    name = _quote(str(document.get("name") or ""))
    awaiting = set[str]() if drafted is None else _awaiting(document)
    unnamed = set[str]() if drafted is None else _address_needed(document)
    loose = _never_run(document)
    flags = _flags(
        [
            f
            for f in graded.findings
            if not (f.block in awaiting and f.rule in AWAITS)
            and not (f.block in unnamed and f.rule == "platform_address")
            and not (f.block in loose and _a_note(f))
        ]
    )
    asked = sum(isinstance(f.clears, NeedsAnAnswer) for f in flags)
    try:
        flow = read_flow(document)
    except Unreadable:
        return WorkflowReport(
            name,
            graded.grade,
            (UNREAD,),
            (),
            (),
            flags,
            (),
            (),
            (),
            (),
            APPROVAL[laid_by],
            asked,
            (UNREAD,),
        )
    above: dict[RuleId, int | None] = {
        "no_yes_before_write": writes_asked_when(document).above,
        "reads_before_the_step": version_asks_when(document).above,
    }
    fixed, passed = _cleared(graded.findings, flow, laid_by != "n8n", above)
    order = [view.name for view in blocks_of(document)]
    held = {f.block for f in flags if not isinstance(f.clears, Note | FixedForYou)}
    no_key = {
        f.block
        for f in flags
        if f.rule == "no_platform_key" and isinstance(f.clears, NeedsASetting)
    } - {
        f.block
        for f in flags
        if f.rule != "no_platform_key" and not isinstance(f.clears, Note | FixedForYou)
    }
    unasked = [f for f in graded.findings if f.block and f.rule == "no_yes_before_write"]
    version = _Version(
        flow,
        order,
        cards,
        frozenset(f.block for f in unasked if f.block),
        some_paths_skip(flow),
        frozenset(f.block for f in graded.findings if f.block and f.rule in TELL_RULE),
        frozenset(f.block for f in graded.findings if f.block and f.rule == "operation_off"),
        {n: KEY_FIRST if _quote(n) in no_key else NOT_YET for n in order if _quote(n) in held},
        team.tell_flow,
        loose,
        _asked_by(document),
        _asked_when(document),
        tell_in_practice=team.tell_in_practice,
    )
    used = [cards[a] for a in _agents(flow) if a in cards]
    approvers = approvers_needed(
        [card_spec(c) for c in used],
        max((a.approvers for c in used for a in c.approvals), default=1),
    )
    touches = tuple(touch for n in order for touch in _touches(version, n))
    settings = (
        _set_settings(flow, order, document, team.time_zone, approvers, said or SAID[laid_by])
        if drafted is None
        else tuple(_draft_setting(s) for s in drafted)
    )
    when = _when(flow, document, team.time_zone, awaiting)
    return WorkflowReport(
        name,
        graded.grade,
        _in_short(
            when,
            touches,
            asked_approvers(document) or 0,
            asks_on_each_run(document),
            version_asks_when(document),
        ),
        tuple(_step(version, n) for n in order),
        touches,
        flags,
        fixed,
        passed,
        tuple(_approves(version, approvers)),
        settings,
        APPROVAL[laid_by],
        asked if drafted is None else sum(s.mark == "needed" for s in settings),
        _summary(touches),
        when,
        tuple(
            ("The platform set the Site in ", _quote(block), " to ", _quote(site), ".")
            for block, site in sites_we_set(document)
        ),
        _keys_not_checked([n for n in keys_not_checked(flow) if n not in loose]),
    )


def _keys_not_checked(names: Sequence[str]) -> Words:
    if not names:
        return ()
    needs = " needs" if len(names) == 1 else " need"
    return (*_joined([(_quote(n),) for n in names]), needs, " a key the platform can’t check.")


def _a_note(finding: Finding) -> bool:
    kept = next((row.clears for rule, row in FLAG_RULES.items() if rule == finding.rule), None)
    return isinstance(finding.clears or kept, Note)


def _never_run(document: Mapping[str, Any]) -> frozenset[str]:
    """The blocks no path from a start reaches. A risk note is about what a block does when a
    run reaches it, so one of these gets none: the flag that says it never runs is what is true
    of it (walk 10, minor 8)."""
    try:
        return frozenset(unconnected(read_flow(document)))
    except Unreadable:
        return frozenset()


@dataclass(frozen=True)
class _Version:
    """One graded version, as the report's sections read it."""

    flow: Flow
    order: Sequence[str]
    cards: Mapping[str, CardView]
    unasked: frozenset[str]
    """Our writes some path reaches with no Ask an Approver step before them."""
    some_paths: frozenset[str]
    """Those of them that other paths reach after the step."""
    told: frozenset[str]
    """n8n's notices that break the Tell rule."""
    changes: frozenset[str]
    """n8n's blocks the checker can't describe, such as a write."""
    held: Mapping[str, str]
    """The blocks with a stop on them, each with KEY_FIRST when a key is all it needs, or else
    NOT_YET."""
    tell_flow: bool
    unconnected: frozenset[str] = frozenset()
    """The blocks no path from a start reaches, which never run."""
    asked_by: Mapping[str, int] = field(default_factory=dict[str, int])
    """Each write, ours or n8n's own, that every path reaches after an Ask an Approver step,
    with the fewest Approvers a step that guards it asks (DG-ASK)."""
    asked_when: Mapping[str, When] = field(default_factory=dict[str, When])
    """Each Ask an Approver step, and each write one guards, with when it asks."""
    tell_in_practice: bool = False
    """A Teams post goes to the practice Teams copy (`Team.tell_in_practice`)."""


def quoted(text: str) -> Quoted:
    """A string from the plan or the document, with anything shaped like a key hidden."""
    return Quoted(KEY_SHAPE.sub(HIDDEN, text))


_quote = quoted


NAMES_ITS_BLOCKS: Final = frozenset({"not_checked_in_practice"})
"""The rules whose finding names several blocks, so the flag reads the finding's own words. Its
note has no Passed line: a version with none may still skip the approval step in practice."""


def _flags(findings: Sequence[Finding]) -> tuple[Flag, ...]:
    """Each finding in FLAG_RULES order, the stops and the risk notes."""
    flags: list[Flag] = []
    for rule, row in FLAG_RULES.items():
        for f in findings:
            if f.rule != rule:
                continue
            clears = f.clears or row.clears
            block = None if f.block is None else _quote(f.block)
            what = KEY_SHAPE.sub(HIDDEN, f.text) if rule in NAMES_ITS_BLOCKS else row.what
            flags.append(Flag(rule, block, what, row.why, clears, _takes(clears)))
    return tuple(flags)


def _takes(clears: Clears) -> str:
    match clears:
        case FixedForYou():
            return "The platform adds this itself when it builds a workflow. Here, fix it in n8n."
        case NeedsAnAnswer():
            return "The person setting it up answers it, in the chat or in n8n."
        case NeedsASetting(where):
            return f"{where} No approval clears it."
        case CantRun():
            return "Nobody can clear it in the app. The platform itself would have to change."
        case Note():
            return ""


def _cleared(
    findings: Sequence[Finding],
    flow: Flow,
    laid_by_code: bool,
    above: Mapping[RuleId, int | None],
) -> tuple[tuple[Cleared, ...], tuple[Cleared, ...]]:
    """Each rule no block breaks: under Added by the platform when code laid the workflow out
    and made sure of it here, else under Passed. A rule about something the workflow doesn't
    have, such as an Ask an Approver step or a ticket, is left out, so no line claims it. `above`
    is the number of records the steps a rule is about ask above, when they have one in use."""
    broken = {f.rule for f in findings}
    fixed: list[Cleared] = []
    passed: list[Cleared] = []
    for rule, row in FLAG_RULES.items():
        if rule in broken or not _applies(rule, flow):
            continue
        match row.clears:
            case FixedForYou(added) if laid_by_code:
                fixed.append(Cleared(rule, added))
            case _:
                passed.append(Cleared(rule, _passed(row, above.get(rule))))
    return tuple(fixed), tuple(passed)


def _passed(row: FlagRow, above: int | None) -> str:
    if above is None or row.passed_above is None:
        return row.passed
    return row.passed_above.format(records=records_words(above))


def _applies(rule: RuleId, flow: Flow) -> bool:
    """Whether the workflow has anything the rule is about."""
    match rule:
        case "not_platform_key" | "key_not_made" | "key_for_other_block":
            return bool(flow.of_kind("system"))
        case "runs_before_ours":
            return bool(flow.of_kind("record"))
        case "no_yes_before_write" | "write_place_not_allowed":
            return bool(flow.of_kind("write"))
        case (
            "second_yes" | "yes_leads_nowhere" | "proposed_after_the_step" | "reads_before_the_step"
        ):
            return bool(flow.of_kind("ask"))
        case "agent_never_proposes":
            return bool(flow.of_kind("ask")) and bool(flow.of_kind("agent"))
        case rule if rule in TELL_RULE:
            return any(_posts(block) for block in flow.blocks.values())
        case "change_not_allowed":
            return bool(flow.of_kind("propose", "agent"))
        case "unknown_agent" | "unknown_agent_input":
            return bool(flow.of_kind("agent"))
        case "tell_place":
            return bool(flow.of_kind("tell"))
        case "no_run_time" | "run_time_unshowable":
            return bool(flow.of_kind("schedule"))
        case "not_checked_in_practice":
            return False
        case _:
            return True


def _kind(flow: Flow, name: str) -> BlockKind | None:
    block = flow.blocks[name]
    return face(block.type, block.version, block.parameters).kind


def _step(version: _Version, name: str) -> Step:
    block = version.flow.blocks[name]
    ours = face(block.type, block.version, block.parameters).ours
    tag = (
        NOT_CONNECTED
        if name in version.unconnected
        else tag_of(
            block,
            version.held.get(name),
            name in version.unasked,
            version.asked_when.get(name, ON_EACH_RUN),
        )
    )
    return Step(_quote(name), ours, tag)


def tag_of(
    block: Block, held: str | None = None, unasked: bool = False, when: When = ON_EACH_RUN
) -> str:
    """What the block does, in the few words its step on the run line and the report show. Our
    write says it writes after approval only where an Ask an Approver step guards every path to
    it (ADR 0061), and above how many records where the step has a number in use."""
    seen = face(block.type, block.version, block.parameters)
    match seen.kind:
        case "write" if unasked:
            return WRITE_TAG_UNASKED
        case None:
            return held if held is not None and not seen.ours else UNCLASSED
        case "read":
            return f"Reads {_read_system(block.parameters)}"
        case "shape" | "system":
            return seen.tag or UNCLASSED
        case "ask" | "write":
            return f"{OUR_TAGS[seen.kind]}{_above(when)}"
        case kind:
            return OUR_TAGS.get(kind, UNCLASSED)


def _above(when: When) -> str:
    """Follows "after approval": nothing where the step asks on each run."""
    return "" if when.above is None else f" {when.words}"


OFF_THE_LINE: frozenset[N8nBlockKind] = frozenset(
    {"schedule", "start", "manual", "error", "record"}
)
"""The line's first step stands for whatever started the run, and Record the run, which the
platform puts after each trigger, is never a step of its own."""
LINE_KINDS: Mapping[N8nBlockKind, PlanKind] = {"ask": "approval", "write": "write_action"}


def block_steps(document: Mapping[str, Any] | None) -> list[BlockView]:
    """The run line's steps for a workflow with no agent to name a step after, as a drafted one
    or one made in n8n may be: each block a run meets, in order and by its own name, tagged with
    what it does as the report tags it."""
    blocks = [] if document is None else blocks_of(document)
    if document is None or not blocks or any(block.kind == "agent" for block in blocks):
        return []
    flow = read_flow(document)
    asked = {write.block for write in asked_before_writes(document) if write.asked}
    guarded = guarded_by_asks(document)
    approvers = {g.ask: g.approvers for g in guarded}
    only_when_proposed = {g.ask: not g.asks_with_nothing_proposed for g in guarded}
    when = _asked_when(document)
    on_line = [block for block in blocks if block.kind not in OFF_THE_LINE]
    loose = unconnected(flow)
    return [
        BlockView(
            key=f"step_{number}",
            name=block.name,
            description=NOT_CONNECTED
            if block.name in loose
            else tag_of(
                flow.blocks[block.name],
                unasked=block.name not in asked,
                when=when.get(block.name, ON_EACH_RUN),
            ),
            kind=LINE_KINDS.get(block.kind, "step"),
            approvers=approvers.get(block.name),
            only_when_proposed=only_when_proposed.get(block.name),
            asks_above=when[block.name].above if block.name in approvers else None,
            number_unused=when[block.name].why_unused if block.name in approvers else None,
        )
        for number, block in enumerate(on_line, start=1)
    ]


def _read_system(parameters: Mapping[str, JsonValue]) -> str:
    return READ_SOURCES.get(str(parameters.get("source")), "a source")


def _agents(flow: Flow) -> list[str]:
    return [str(b.parameters.get("agent")) for b in flow.of_kind("agent")]


def _inputs(parameters: Mapping[str, JsonValue]) -> list[tuple[str, str]]:
    """An Agent block's inputs, as its fixed collection holds them."""
    match parameters.get("inputs"):
        case {"input": list(rows)}:
            return [(str(r.get("name")), str(r.get("value"))) for r in rows if isinstance(r, dict)]
        case _:
            return []


def _card_place(
    card: CardView, values: Sequence[tuple[str, str]], kind: InputKind | None
) -> Quoted | None:
    names = [i.name for i in card.inputs if i.kind == kind]
    given = dict(values)
    return _given_place(given[names[0]]) if len(names) == 1 and names[0] in given else None


def _given_place(place: object) -> Quoted | None:
    """A place the workflow names, or nothing while it is still a question (`<<jira_project>>`),
    so the card never shows the placeholder as if it were the place."""
    if not isinstance(place, str) or PLACEHOLDER.fullmatch(place):
        return None
    return _quote(place)


def _touches(version: _Version, name: str) -> list[Touch]:
    if name in version.unconnected:
        return []
    flow = version.flow
    block = flow.blocks[name]
    seen = face(block.type, block.version, block.parameters)
    quoted = _quote(name)
    match seen.kind:
        case "read":
            system = _read_system(block.parameters)
            place = block.parameters.get("place")
            at = _given_place(place)
            tickets = _tickets(block.parameters) if system == "Jira" else None
            return [Touch("reads", system, at, quoted, _reads(system, at), tickets=tickets)]
        case "agent":
            card = version.cards.get(str(block.parameters.get("agent")))
            if card is None:
                return []
            values = _inputs(block.parameters)
            touches: list[Touch] = []
            for tool in card.tools:
                rule = RULES[tool]
                if rule.kind != "read":
                    continue
                system, kind = TOOL_PLACES[tool]
                at = _card_place(card, values, kind)
                touches.append(Touch("reads", system, at, quoted, _reads(system, at)))
            return touches
        case "write":
            return _writes(version, name)
        case "tell":
            where = str(block.parameters.get("where"))
            system, tells = TELL_PLACES.get(where, ("Teams", "post in a place that isn’t fixed"))
            if version.tell_flow:
                return [Touch("posts", system, None, quoted, (_says(tells),), tell=where)]
            if version.tell_in_practice and where == "channel":
                said = f"{_says(tells)}, in the practice Teams copy"
                return [Touch("posts", system, None, quoted, (said,), tell=where)]
            if version.tell_in_practice and where == "both":
                said = f"{_says(TELL_PLACES['channel'][1])}, in the practice Teams copy"
                return [
                    Touch("posts", "email", None, quoted, (said,), not_connected=True, tell=where)
                ]
            said = f"would {tells}"
            return [Touch("posts", system, None, quoted, (said,), not_connected=True, tell=where)]
        case "system":
            told = name in version.told
            return _n8n_touches(flow, name, told, _then(version, name))
        case None if not seen.ours:
            spec = KEY_FOR_TYPE.get(block.type)
            system = None if spec is None else spec.said
            host = called_host(block)
            then = _then(version, name)
            if block.type == CODE:
                return [Touch("writes", None, None, quoted, (RUNS_CODE, quoted, CODE_CAN, then))]
            if system is not None and name in version.changes:
                does: Words = (f"could change data in {system} through ",)
            elif host is not None:
                does = ("could change or send data at ", host, " through ")
            else:
                does = ("could change or send data through ",)
            return [Touch("writes", system, host, quoted, (*does, quoted, then))]
        case _:
            return []


_ORDER_BY = re.compile(r"\s+ORDER\s+BY\s+[\w\s,]+$", re.IGNORECASE)
_OPEN = re.compile(
    r'(statusCategory\s*!=\s*"?Done"?|resolution\s*=\s*"?Unresolved"?|status\s*=\s*"?Open"?)',
    re.IGNORECASE,
)
_QUIET = re.compile(r'updated\s*<=?\s*"?-(\d+)([dw])"?', re.IGNORECASE)
SEARCH_PICKS = "tickets that match its own search"


def _tickets(parameters: Mapping[str, JsonValue]) -> tuple[str, str]:
    """Which Jira tickets a Read block reads, said from its own search, never guessed. Only the
    clauses listed here are understood (open, and not updated for N days or weeks). A search with
    any other clause reads "tickets that match its own search"."""
    query = parameters.get("query")
    if not isinstance(query, str) or not query.strip():
        return ("tickets", "")
    clauses = re.split(r"\s+AND\s+", _ORDER_BY.sub("", query.strip()), flags=re.IGNORECASE)
    open_only, quiet = False, ""
    for clause in (c.strip().strip("()").strip() for c in clauses):
        if _OPEN.fullmatch(clause):
            open_only = True
        elif (m := _QUIET.fullmatch(clause)) is not None and not quiet:
            n = int(m[1])
            unit = ("day", "week")[m[2].lower() == "w"]
            quiet = f"that haven’t changed for {n} {unit}{'' if n == 1 else 's'}"
        else:
            return (SEARCH_PICKS, "")
    return ("open tickets" if open_only else "tickets", quiet)


def called_host(block: Block) -> Quoted | None:
    """The host an HTTP Request calls, when the block writes its address out. None for any other
    block, and for an address a run's data picks."""
    if block.type != HTTP_REQUEST:
        return None
    host = written_host(block.parameters.get("url"))
    return None if host is None else _quote(host)


def _reads(system: str, at: Quoted | None, count: int | None = None) -> Words:
    return _read(f"reads {_many(count)}{system}", at)


def _read(lead: str, at: Quoted | None) -> Words:
    return (lead,) if at is None else (f"{lead} ", at)


def _many(count: int | None) -> str:
    """How many results a read returns, as In short says it before the system, when it is set."""
    return "" if count is None else f"up to {count} results from "


def _count(parameters: Mapping[str, JsonValue]) -> int | None:
    """The most results one of n8n's reads returns: its Limit, which n8n reads only while Return
    All is off. Every read the class file names gives Limit that meaning. None when it returns
    all, or the number is n8n's default or an expression."""
    limit = parameters.get("limit")
    if parameters.get("returnAll") is True or isinstance(limit, bool) or not isinstance(limit, int):
        return None
    return limit if limit >= 1 else None


def _writes(version: _Version, name: str) -> list[Touch]:
    """What a Make the approved changes block writes: each change proposed before it, by an
    agent's write tool or a Propose a change block."""
    flow, cards = version.flow, version.cards
    then = NO_YES_EACH_RUN if name in version.unasked else _after_yes(version, name)
    before = _before(flow, name)
    proposed: dict[tuple[str, Quoted | None, str], None] = {}
    for earlier in (n for n in version.order if n in before):
        block = flow.blocks[earlier]
        match _kind(flow, earlier):
            case "agent":
                card = cards.get(str(block.parameters.get("agent")))
                if card is None:
                    continue
                values = _inputs(block.parameters)
                for rule in write_tools_used(card.tools):
                    system, kind = TOOL_PLACES[rule.id]
                    proposed[system, _card_place(card, values, kind), _verb(rule)] = None
            case "propose":
                rule = RULES.get(str(block.parameters.get("action")))
                if rule is None:
                    continue
                place = block.parameters.get("place")
                at = _given_place(place)
                proposed[TOOL_PLACES[rule.id][0], at, _verb(rule)] = None
            case _:
                continue
    quoted = _quote(name)
    if not proposed:
        phrase = _write_phrase("make the changes proposed in the run", None, then)
        return [Touch("writes", None, None, quoted, phrase)]
    return [
        Touch("writes", system, at, quoted, _write_phrase(verb, at, then))
        for system, at, verb in proposed
    ]


def _write_phrase(verb: str, at: Quoted | None, then: str) -> Words:
    where: Words = () if at is None else (" in ", at)
    return (f"can {verb}", *where, then)


def _after_yes(version: _Version, name: str) -> str:
    return f"{EACH_AFTER_YES}{version.asked_when.get(name, ON_EACH_RUN).in_the_sentence}"


def _then(version: _Version, name: str) -> str:
    """How one of n8n's blocks that changes or posts ends its line: it can't run while held, it
    runs after a yes when every path reaches it after an Ask an Approver step, and else with no
    approval (W16h A3)."""
    if name in version.held:
        return HELD_FOR_A_KEY if version.held[name] == KEY_FIRST else HELD
    return _after_yes(version, name) if name in version.asked_by else NO_YES_EACH_RUN


def _verb(rule: ToolRule) -> str:
    said = rule.action_name or rule.name
    return said[:1].lower() + said[1:]


def _before(flow: Flow, name: str) -> set[str]:
    """Every block a run passes before this one."""
    seen: set[str] = set()
    stack = [name]
    while stack:
        current = stack.pop()
        for edge in flow.edges:
            if edge.target == current and edge.source not in seen:
                seen.add(edge.source)
                stack.append(edge.source)
    return seen


NOTICE_WORDS: Final[Mapping[bool, tuple[str, str, str, str]]] = {
    False: ("post", " in {} ", " in {}", " in {}, in a place the run’s data picks"),
    True: ("email", " from {} to ", " from {}", " from {}, to an address the run’s data picks"),
}
"""A notice's verb and where it goes: a post is in its system, an email is sent from its system
to an address, never posted (walk 18 Dec, polish 9). Keyed by `Use.emails`."""


def _n8n_touches(flow: Flow, name: str, told: bool, then: str) -> list[Touch]:
    """What one of n8n's blocks for a system reads or posts, as its class row says, with `then`
    for how a notice's line ends (`_then`)."""
    block = flow.blocks[name]
    row = _n8n_row(block)
    if row is None:
        return []
    on, use = row
    quoted = _quote(name)
    spec = KEY_FOR_TYPE.get(block.type)
    named = spec.said if spec is not None else use.system
    # n8n's Teams block posts in Teams, and its key is another place than a Tell's (ADR 0071).
    system = system_called(block.type) or named
    key = None if spec is None else spec.name
    at = _n8n_place(block, use)
    if on == "read":
        count = _count(block.parameters)
        return [Touch("reads", system, at, quoted, _reads(named, at, count), key, count)]
    verb, placed, asked, picked = NOTICE_WORDS[use.emails]
    where: Words = (
        (placed.format(named), at)
        if at is not None
        else (asked.format(named),)
        if _asked(block, use)
        else (picked.format(named),)
    )
    said = _said(flow, name, [_at(block.parameters, path) for path in use.text])
    does = f"would {verb} " if then in (HELD, HELD_FOR_A_KEY) else f"{verb}s "
    return [Touch("posts", system, at, quoted, (does, *said, *where, then), key)]


def _n8n_row(block: Block) -> tuple[str, Use] | None:
    match NODE_CLASSES.verdict(block.type, block.version, block.parameters):
        case Runs(on, Use() as use):
            return on, use
        case _:
            return None


def _n8n_place(block: Block, use: Use) -> Quoted | None:
    """Where it reads or posts, or None when an expression picks it, nothing names it, or a
    setting still to be answered stands there as its placeholder (`<<channel_1>>`)."""
    shown = _places(block, use)
    picked = any(t.startswith("=") for t in shown)
    return None if picked or not shown or _asked(block, use) else _quote(", ".join(shown))


def _places(block: Block, use: Use) -> list[str]:
    return [
        use.label(path, t)
        for path in use.target
        if path not in CHOOSERS
        for t in _shown(_at(block.parameters, path))
    ]


def _asked(block: Block, use: Use) -> bool:
    """A setting still to be answered names the place, so the card never shows its placeholder
    as if it were the place (walk 4, minor 8)."""
    return any(PLACEHOLDER.search(t) for t in _places(block, use))


def _at(parameters: Mapping[str, JsonValue], path: str) -> JsonValue:
    value: JsonValue = dict(parameters)
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _shown(value: JsonValue) -> list[str]:
    """A place as it is written: a resource locator, or any collection, by its value."""
    match value:
        case None:
            return []
        case {"value": inner}:
            return _shown(inner)
        case dict() | list():
            return list(_texts(value))
        case _:
            return [str(value)]


def _texts(value: JsonValue) -> Iterable[str]:
    match value:
        case str():
            yield value
        case dict():
            for inner in value.values():
                yield from _texts(inner)
        case list():
            for inner in value:
                yield from _texts(inner)
        case _:
            return


def _said(flow: Flow, name: str, values: Sequence[JsonValue]) -> Words:
    """A post's words in full when they are written out, or which blocks' output they read."""
    texts = [t for value in values for t in _texts(value) if t.strip()]
    if not texts:
        return (NO_WORDS_YET,)
    expressions = [t for t in texts if t.startswith("=")]
    if not expressions:
        return (_quote(" ".join(texts)),)
    named = [m[2] or m[4] for t in expressions for m in _NAMED.finditer(t)]
    if any(_THIS_ITEM.search(t) for t in expressions):
        named += [e.source for e in flow.edges if e.target == name]
    read = [n for n in dict.fromkeys(named) if n in flow.blocks]
    if not read:
        return ("words the run’s data picks",)
    return ("what ", *_joined([(_quote(n),) for n in read]), " returned")


def _joined(items: Sequence[Words]) -> Words:
    out: list[str | Quoted] = []
    for index, item in enumerate(items):
        if index:
            out.append(" and " if index == len(items) - 1 else ", ")
        out.extend(item)
    return tuple(out)


def _asked_by(document: Mapping[str, Any]) -> dict[str, int]:
    guarded = guarded_by_asks(document)
    return {
        write.block: fewest_approvers(guarded, write.block) or 1
        for write in asked_before_writes(document)
        if write.asked
    }


def _asked_when(document: Mapping[str, Any]) -> dict[str, When]:
    guarded = guarded_by_asks(document)
    steps = [g.when for g in guarded]
    return {g.ask: when_asked([g.when], steps) for g in guarded} | {
        write.block: when_asked((g.when for g in guarded if write.block in g.blocks), steps)
        for write in asked_before_writes(document)
        if write.asked
    }


def version_asks_when(document: Mapping[str, Any]) -> When:
    """When the version's Ask an Approver steps ask, whether or not a write follows. On each run
    when it has none, or the checker can't read it."""
    try:
        steps = [g.when for g in guarded_by_asks(document)]
    except Unreadable:
        return ON_EACH_RUN
    return when_asked(steps, steps)


def writes_asked_when(document: Mapping[str, Any]) -> When:
    """When the steps before the version's own writes ask, beside `each_run_approvers`."""
    try:
        guarded = guarded_by_asks(document)
        ours = [write.block for write in asked_before_writes(document) if write.ours]
    except Unreadable:
        return ON_EACH_RUN
    return when_asked(
        (g.when for g in guarded if any(block in g.blocks for block in ours)),
        (g.when for g in guarded),
    )


def asks_on_each_run(document: Mapping[str, Any]) -> bool:
    """Whether every Ask an Approver step of the version asks on each run, as one with no
    proposal before it does, or one that guards one of n8n's own changes. A step after a
    proposal asks only when the run proposed a change. True when the checker can't read it, which
    claims no step at all."""
    try:
        return all(g.asks_with_nothing_proposed for g in guarded_by_asks(document))
    except Unreadable:
        return True


def asked_approvers(document: Mapping[str, Any]) -> int | None:
    """How many Approvers the version's Ask an Approver steps ask, the most any one asks, whether
    or not a write follows. None when it has no step, or the checker can't read it."""
    try:
        return max((g.approvers for g in guarded_by_asks(document)), default=None)
    except Unreadable:
        return None


def each_run_approvers(document: Mapping[str, Any]) -> int | None:
    """How many Approvers decide on each run before the version's own writes, one after the other:
    the fewest any Ask an Approver step that guards one of them asks. None when some path reaches
    one of them with no yes, or it has none. It reads the writes as the version's deploy record
    keeps them (`asked_before_writes`), so the line a page draws and the record never disagree. A
    version the checker can't read claims no step, as its report claims nothing."""
    try:
        ours = [write for write in asked_before_writes(document) if write.ours]
    except Unreadable:
        return None
    if not ours or not all(write.asked for write in ours):
        return None
    asked = _asked_by(document)
    return min(asked[write.block] for write in ours)


def _waits(version: _Version, name: str, count: int) -> WriteApproval:
    when = version.asked_when.get(name, ON_EACH_RUN)
    words = f"{WAITS[count].format(when=when.words)}{when.then}"
    return WriteApproval(_quote(name), EachRun(count, when), words)


def _approves(version: _Version, approvers: int) -> Iterable[WriteApproval]:
    """Whether each write waits for an Approver on each run, and for how many: the most the
    run's cards need or the step that guards it asks, as the gateway's request does."""
    for name in version.order:
        block = version.flow.blocks[name]
        seen = face(block.type, block.version, block.parameters)
        quoted = _quote(name)
        if seen.kind == "write":
            if name in version.some_paths:
                yield WriteApproval(quoted, Unasked(), SOME_PATHS)
            elif name in version.unasked:
                yield WriteApproval(quoted, Unasked(), UNASKED_WRITE)
            else:
                count = max(approvers, version.asked_by.get(name, 1))
                yield _waits(version, name, count)
        elif (seen.kind is None and not seen.ours) or (seen.kind == "system" and _posts(block)):
            if name in version.held:
                yield WriteApproval(quoted, CantRunYet(), f"{version.held[name]}.")
            elif name in version.asked_by:
                yield _waits(version, name, version.asked_by[name])
            elif seen.kind == "system":
                yield WriteApproval(quoted, Unasked(), POSTS_UNASKED)
            else:
                yield WriteApproval(quoted, Unasked(), WRITES_UNASKED)


def _posts(block: Block) -> bool:
    row = _n8n_row(block)
    return row is not None and row[0] == "notice"


def _when(
    flow: Flow, document: Mapping[str, Any], team_zone: str, awaiting: set[str] | None = None
) -> Words:
    schedule = schedule_of(document, team_zone)
    if schedule is not None:
        said = schedule_words(schedule.day, schedule.at)
        return (said[:1].upper() + said[1:],)
    if any(b.name in (awaiting or set()) for b in flow.of_kind("schedule")):
        return (RUN_TIME_NEEDED,)
    if flow.of_kind("schedule"):
        return (UNSHOWN_SCHEDULE,)
    if flow.of_kind("start", "manual"):
        return (SOMEONE_STARTS,)
    return (NOTHING_STARTS,)


def _in_short(
    when: Words,
    touches: Sequence[Touch],
    asks: int = 0,
    each_run: bool = True,
    asked: When = ON_EACH_RUN,
) -> Words:
    reads = list(
        dict.fromkeys((t.system, t.place, t.count) for t in touches if t.action == "reads")
    )
    said: list[str | Quoted] = [*when, ", it "]
    if reads:
        listed = [_read(f"{_many(c)}{s}", p) for s, p, c in reads]
        said += ["reads ", *_joined(listed), "."]
    else:
        said.append("runs.")
    for phrase in dict.fromkeys(t.phrase for t in touches if t.action != "reads"):
        said += [" It ", *phrase, "."]
    writes = any(t.action == "writes" for t in touches)
    said.append(CHANGES_NOTHING_ELSE if writes else CHANGES_NOTHING)
    if asks and not writes:
        # A run above the number asks only when it proposed something too, where each step is
        # after a proposal, so "only" holds for both.
        numbered = asked.above is not None
        only = "only " if numbered and asked.alike else ""
        holds = ASK_HOLDS if each_run or numbered else ASK_HOLDS_A_PROPOSAL
        said.append(f"{holds[asks].format(when=f'{only}{asked.words}')}{asked.then}")
    return tuple(said)


def _says(does: str) -> str:
    """A Tell's action in the third person: "post in …" becomes "posts in …"."""
    verb, _, rest = does.partition(" ")
    return f"{verb}s {rest}"


def _wont_post(system: str | None) -> str:
    """The one line for a system that isn't connected, on the card and on the Approver's page."""
    said = system or "Teams"
    return f"{said[:1].upper()}{said[1:]} isn’t connected, so it won’t post anything yet."


NO_EMAIL = "Email isn’t connected, so it won’t send anything yet."
TEAMS_CHANNEL = "the team’s Teams channel"
PRACTICE_COPY = ", in the practice Teams copy"


def _read_clause(touch: Touch) -> Words:
    """What one read reads, as the Approver's summary says it after "Reads"."""
    place = touch.place
    if touch.tickets is not None:
        noun, after = touch.tickets
        where: Words = (" in Jira project ", place) if place else (" in Jira",)
        return (noun, *where, *((" " + after,) if after else ()))
    if touch.system == "GitHub":
        return ("releases of GitHub repo ", place) if place else ("releases on GitHub",)
    first = touch.phrase[0] if touch.phrase else ""
    rest = first.removeprefix("reads ") if isinstance(first, str) else ""
    return (rest, *touch.phrase[1:])


def _post_clause(touch: Touch, what: str) -> tuple[str] | None:
    """Where a Tell's notice goes, as the summary says it. None while nothing goes anywhere."""
    practice = "practice Teams copy" in "".join(w for w in touch.phrase if isinstance(w, str))
    teams = f"{TEAMS_CHANNEL}{PRACTICE_COPY if practice else ''}"
    match touch.tell, touch.not_connected:
        case "email", False:
            return (f"emails {what} to the team",)
        case "both", False:
            return (f"posts {what} in {teams} and emails {what} to the team",)
        case (("channel" | "both"), _) if practice:
            return (f"posts {what} in {teams}",)
        case "channel", False:
            return (f"posts {what} in {teams}",)
        case _:
            return None


def _summary(touches: Sequence[Touch]) -> Words:
    """What the workflow does in two or three plain sentences: what it reads, where it posts,
    what else it does and whether it changes anything. Every word comes from the version's own
    blocks and settings, never from a model (principle 6)."""
    said = _doing(touches, True)
    writes = any(t.action == "writes" for t in touches)
    said.append(CHANGES_NOTHING_ELSE if writes else CHANGES_NOTHING)
    return _first_up(said)


def _first_up(said: Sequence[str | Quoted]) -> Words:
    return tuple(s.lstrip() if i == 0 and isinstance(s, str) else s for i, s in enumerate(said))


DOES_NOTHING = "Reads nothing and posts nothing."
CHANGES_NONE = "Nothing."
NOTHING_ELSE = " Nothing else."


type GlanceLabel = Literal["When", "Does", "Changes"]


def glance(when: Words, touches: Sequence[Touch]) -> tuple[tuple[GlanceLabel, Words], ...]:
    """The Approver's three rows (I2, 7 Dec 2026): When it runs, what it Does, which reads and
    posts, and what it Changes, each write in its own words and then "Nothing else.", or
    "Nothing." with none. Every word is the summary's, from the version's own blocks
    (principles 6 and 7)."""
    does = _first_up(_doing(touches, False)) or (DOES_NOTHING,)
    changed: list[str | Quoted] = []
    for phrase in dict.fromkeys(t.phrase for t in touches if t.action == "writes"):
        first, *rest = phrase or ("",)
        up = first[:1].upper() + first[1:] if isinstance(first, str) else first
        changed += [" " if changed else "", up, *rest, "."]
    changes: Words = (*changed, NOTHING_ELSE) if changed else (CHANGES_NONE,)
    return (("When", when), ("Does", does), ("Changes", changes))


def _doing(touches: Sequence[Touch], with_writes: bool) -> list[str | Quoted]:
    """What it reads, where it posts and what else it does, as the summary says it; its writes
    too unless the Changes row says them."""
    reads = list(dict.fromkeys(_read_clause(t) for t in touches if t.action == "reads"))
    tells = [t for t in touches if t.tell is not None]
    others = [
        t
        for t in touches
        if t.action != "reads" and t.tell is None and (with_writes or t.action != "writes")
    ]
    tickets = len(reads) == 1 and any(t.tickets for t in touches if t.action == "reads")
    what = "them" if tickets else "it"
    posts = [p for p in (_post_clause(t, what) for t in tells) if p is not None]
    said: list[str | Quoted] = []
    if reads:
        said += ["Reads ", *_joined(reads)]
    for post in posts:
        said += [
            ", and " if said else "",
            *(post if said else (post[0][:1].upper() + post[0][1:], *post[1:])),
        ]
    if said:
        said.append(".")
    for touch in tells:
        if touch.not_connected and touch.tell == "both" and touch.system == "email":
            said.append(f" {NO_EMAIL}")
        elif touch.not_connected:
            said.append(f" {_wont_post(touch.system)}")
    for phrase in dict.fromkeys(t.phrase for t in others):
        said += [" It ", *phrase, "."]
    return said


def _set_settings(
    flow: Flow,
    order: Sequence[str],
    document: Mapping[str, Any],
    team_zone: str,
    approvers: int,
    said: str,
) -> tuple[Setting, ...]:
    """Each value a workflow that is set up runs with, from its document."""
    settings: list[Setting] = []
    if flow.of_kind("schedule"):
        schedule = schedule_of(document, team_zone)
        when = (
            "a time the Portal can’t show"
            if schedule is None
            else schedule_words(schedule.day, schedule.at)
        )
        settings.append(Setting(("Run time",), (when,), "set", said))
    for name in order:
        block = flow.blocks[name]
        quoted = _quote(name)
        match _kind(flow, name):
            case "read":
                place = block.parameters.get("place")
                if isinstance(place, str):
                    settings.append(
                        Setting(("Where ", quoted, " reads"), (_quote(place),), "set", said)
                    )
            case "agent":
                for input_name, value in _inputs(block.parameters):
                    label: Words = (_quote(input_name), " for ", quoted)
                    settings.append(Setting(label, (_quote(value),), "set", said))
            case "system":
                settings += _n8n_settings(flow, name, said)
            case _:
                pass
    if flow.of_kind("write"):
        asks = each_run_approvers(document)
        count = None if asks is None else max(asks, approvers)
        who: Words = (
            (NOBODY_EACH_RUN,)
            if count is None
            else ("Any Approver" if count == 1 else f"{count} Approvers, one after the other",)
            + _only_for(document)
        )
        when = ON_EACH_RUN if asks is None else writes_asked_when(document)
        then: Words = (f".{when.then.removesuffix('.')}",) if when.then else ()
        settings.append(Setting((f"Who approves {when.words}",), (*who, *then), "set", said))
    return tuple(settings)


def _only_for(document: Mapping[str, Any]) -> Words:
    """When some write or change waits for nobody, the version's own writes the Approvers decide
    on, so the line never reads as covering one that isn't asked (the Fable review of walk 4's
    fixes, minor 3)."""
    writes = asked_before_writes(document)
    if all(write.asked for write in writes):
        return ()
    ours = [(_quote(write.block),) for write in writes if write.ours]
    return (", for ", *_joined(ours), " only")


def _n8n_settings(flow: Flow, name: str, said: str) -> list[Setting]:
    block = flow.blocks[name]
    row = _n8n_row(block)
    if row is None:
        return []
    on, use = row
    at = _n8n_place(block, use)
    named = any(_shown(_at(block.parameters, path)) for path in use.target)
    if on == "read" and not named:
        # A read that names nothing, such as Hacker News's stories, reads its system as a whole.
        return []
    verb = " reads" if on == "read" else " posts"
    value: Words = ("a place the run’s data picks",) if at is None else (at,)
    return [Setting(("Where ", _quote(name), verb), value, "set", said)]


def _draft_setting(setting: DraftSetting) -> Setting:
    label = _given_words(setting.label)
    match setting.given:
        case Filled(value):
            words, mark = _given_words(value), "filled"
        case Guessed(value):
            words, mark = _given_words(value), "guessed"
        case Needed():
            words, mark = None, "needed"
    return Setting(label, words, mark, setting.said or DRAFT_SAID[mark])


def _given_words(value: str | Words) -> Words:
    return (_quote(value),) if isinstance(value, str) else value


def _awaiting(document: Mapping[str, Any]) -> set[str]:
    """The blocks where a setting still needed stands as its placeholder."""
    try:
        flow = read_flow(document)
    except Unreadable:
        return set()
    return {
        name
        for name, block in flow.blocks.items()
        if any(PLACEHOLDER.fullmatch(t) for t in _texts(dict(block.parameters)))
    }


def _address_needed(document: Mapping[str, Any]) -> set[str]:
    """The blocks whose address is itself a setting still needed, as its placeholder. Only there
    does an address that isn't public wait for the answer: a placeholder anywhere else leaves a
    written address, and the flag stands."""
    try:
        flow = read_flow(document)
    except Unreadable:
        return set()
    return {
        name
        for name, block in flow.blocks.items()
        if (row := _n8n_row(block)) is not None
        and any(
            isinstance(address := _at(block.parameters, path), str)
            and PLACEHOLDER.fullmatch(address)
            for path in row[1].address
        )
    }
