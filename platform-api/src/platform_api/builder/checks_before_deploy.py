"""Checks before deploy (DG14): one line for each place a version names and each system n8n's own
blocks use, read against the real systems through the team's keys, read only. Deploy to live
waits until every line passes, for a drafted workflow, a Planner layout, a change and a fix
alike (DG15). A drafted version's places are the ones its settings name. A version with no
settings, as a Planner layout or a change, names its places where code's report says it reads
or posts.

A place's line says whether the system holds it, and a repository that moved on GitHub passes
and names where it moved to (I10). A system's line says whether it is added on
Settings, Systems and its key works. A system that isn't added names the System form that adds
it, so the card opens that form where the person is.

A write's line says whether it still fits the real system, as the live check asks it, as the
account that makes the write (ADR 0067, section 7). Doesn't fit, a key refused and no answer
wait, and Not checked passes. The live check waits up to 8 seconds on the systems, so a way to
live that takes a connection, a transaction or the workflow's lock asks first (`read_writes`) and
inside only looks its lines up (#495).

Pure, but for the ports the platform fills in."""

import asyncio
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, Protocol, cast

from platform_api.builder.drafted_settings import PAGE_ID, SettingNow
from platform_api.builder.place_links import (
    NOUN,
    SYSTEM_OF,
    Found,
    Named,
    NotAdded,
    PlaceKind,
    Reach,
    Unreached,
)
from platform_api.builder.workflow_report import Touch, WorkflowReport
from platform_api.orchestration import (
    SignedInSite,
    called_hosts,
    cant_there,
    kept_from,
    other_sites,
    picks_a_site,
    system_called,
)
from platform_api.shared import JIRA_PROJECT_PATTERN
from platform_api.wire import REPO_PATTERN

type CheckState = Literal[
    "passed", "not_found", "not_added", "not_working", "no_answer", "doesnt_fit", "not_checked"
]
type SystemState = Literal["working", "not_working", "not_added"]
type WriteOutcome = Literal["fits", "doesnt_fit", "key_refused", "no_answer", "not_checked"]
type LiveLine = Mapping[str, Any]
"""One write of a version, as orchestration's live check makes it and a deploy record keeps it
(`builder.deploys.live_lines`). The use case builder reads only its "system"."""

PASSES: Final[frozenset[CheckState]] = frozenset({"passed", "not_checked"})
"""A write line that says Not checked passes: nothing claims a check that didn't happen, and
nothing waits on one that can't be made first (ADR 0067, section 2)."""
WRITE_STATES: Final[Mapping[WriteOutcome, CheckState]] = {
    "fits": "passed",
    "doesnt_fit": "doesnt_fit",
    "key_refused": "not_working",
    "no_answer": "no_answer",
    "not_checked": "not_checked",
}
WRITES_CHANGED: Final = (
    "The workflow changed while I checked what it writes to {system}. Try again."
)
"""A line no read before the lock covered: the version changed between the two."""

WAITS: Final = 3.0
"""The longest one check waits on its system, in seconds."""
REPO_WAITS: Final = 3 * WAITS + 1
"""The longest a repository's check waits. GitHub gets WAITS to answer, and when it says the
repository moved, its new address gets twice that (system_github.FOLLOWS_FOR). GitHub's reader ends
each read itself, a second before this does, so the line always knows whether GitHub answered."""
SANDBOX: Final = "practice n8n"
SANDBOX_WAITS: Final = (
    "n8n didn’t answer, so I can’t tell a practice address from a real one, and Deploy "
    "to live waits until I can."
)
KIND_OF: Final[Mapping[str, PlaceKind]] = {name: kind for kind, name in SYSTEM_OF.items()}
SHAPES: Final[Mapping[PlaceKind, re.Pattern[str]]] = {
    "jira_project": JIRA_PROJECT_PATTERN,
    "repository": re.compile(REPO_PATTERN),
    "confluence_page": PAGE_ID,
    "channel": re.compile(r"#[a-z0-9][a-z0-9_-]{0,79}"),
}
"""How each system names a place its key can look up. A place written any other way, as the
watchlist's own list or the id n8n's block picked a channel by, is left to the checker."""


@dataclass(frozen=True)
class SystemNow:
    state: SystemState
    system_id: str | None
    """The system Settings, Systems adds or fixes it as, or None when no Admin can there."""
    n8n_cant: str | None = None
    """What a version is told when one of n8n's own blocks calls the system and n8n never gets its
    key (ADR 0078). None for a system n8n has a key for, or would get one for."""
    site: SignedInSite | None = None
    """For a system that signs in, the one site a version may use (ADR 0071, section 5)."""
    hosted: bool = False
    """The company hosts it, so some of n8n's steps don't work there (ADR 0079, section 3)."""
    reads_with: str | None = None
    """What the platform's own reads go on with while the system isn't added, in words, or None
    when nothing is left to read it with (ADR 0080). n8n's own block never has it."""


class SystemsNow(Protocol):
    async def now(self) -> Mapping[str, SystemNow]:
        """Each system a key serves, by the name the workflow report gives it. A system that is
        missing here, as the team's Teams channel Tell posts to, is the platform's own."""
        ...


class PracticeHosts(Protocol):
    async def practice_hosts(self) -> frozenset[str] | None:
        """The hosts only the sandbox reaches, which a live block can't (the gateway's one list,
        mock_setup.practice_hosts). Empty with no sandbox, and None when it didn't answer."""
        ...


@dataclass(frozen=True)
class WriteReading:
    outcome: WriteOutcome
    words: str
    """The line's words beside Deploy to live, from the live check."""
    system: str


class WriteLines(Protocol):
    def write_lines(self, document: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Each write of the version, as its deploy record keeps it. Asks no system."""
        ...


class WriteChecks(WriteLines, Protocol):
    async def check_writes(
        self, lines: Sequence[LiveLine], *, fresh: bool = False
    ) -> Sequence[WriteReading]:
        """Whether each line still fits the real system, in its order (ADR 0067). It only reads,
        calls no AI model and waits up to 8 seconds, so never while a connection is held.
        `fresh` takes no Fits read before it began, where the live check would reuse one from
        the last 10 minutes."""
        ...


class Places(Reach, SystemsNow, PracticeHosts, WriteChecks, Protocol):
    """What the team's keys reach, the state of each system, the sandbox's practice addresses,
    and whether each write still fits, as the platform reads them."""


@dataclass(frozen=True)
class PlaceToCheck:
    setting: str | None
    """The setting that names it, for a drafted version. None for a place code's report names."""
    kind: PlaceKind
    value: str


@dataclass(frozen=True)
class Check:
    state: CheckState
    words: str
    system: str
    system_id: str | None
    """Set when the person can add or fix the system on its form, from the check."""
    setting: str | None
    """The setting whose place it checks. Its question's choices fix a place not found."""
    says_the_change: bool = False
    """Its words already say what to change in the sandbox, as a practice address's line does, so
    a refusal that adds the way back doesn't name the sandbox again (`redeploys.refused_again`)."""

    @property
    def passed(self) -> bool:
        return self.state in PASSES


@dataclass(frozen=True)
class AskNow:
    """Ask the systems about a version's writes as its checks run: only for a caller that holds
    no connection, transaction or lock (#495)."""


ASK_NOW: Final = AskNow()


@dataclass(frozen=True)
class WritesRead:
    """Each write line of some versions with its check, asked before a way to live takes a
    connection or the workflow's lock. Inside, a version's lines are only looked up."""

    checks: Mapping[str, Check] = field(default_factory=dict[str, Check])

    def of(self, lines: Sequence[LiveLine]) -> tuple[Check, ...]:
        """Each line's check. A line no read covered says to try again."""
        return tuple(self.checks.get(line_key(line)) or _unread(line) for line in lines)


NOTHING_READ: Final = WritesRead()
type Writes = WritesRead | AskNow


def line_key(line: LiveLine) -> str:
    return json.dumps(line, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def write_check(reading: WriteReading) -> Check:
    """A write's line: Key refused is a key that isn't working, as a system's line says it."""
    return Check(WRITE_STATES[reading.outcome], reading.words, reading.system, None, None)


def _unread(line: LiveLine) -> Check:
    system = line.get("system")
    named = system if isinstance(system, str) and system else "Jira"
    return Check("no_answer", WRITES_CHANGED.format(system=named), named, None, None)


async def lines_checked(
    writes: WriteChecks | None, lines: Sequence[LiveLine], *, fresh: bool = False
) -> tuple[Check, ...]:
    """Each line's check, asked now: only where no connection, transaction or lock is held."""
    if writes is None or not lines:
        return ()
    return tuple(write_check(r) for r in await writes.check_writes(lines, fresh=fresh))


async def read_writes(
    writes: WriteChecks | None, documents: Iterable[Mapping[str, Any] | None]
) -> WritesRead:
    """Asks once about every write line of these versions. Call it before taking a connection, a
    transaction or a lock, then pass what it read to the checks inside (#495)."""
    if writes is None:
        return NOTHING_READ
    lines = {
        line_key(line): line
        for document in documents
        if document is not None
        for line in writes.write_lines(document)
    }
    checks = await lines_checked(writes, list(lines.values()))
    return WritesRead(dict(zip(lines, checks, strict=True)))


def places_of(settings: Sequence[SettingNow]) -> list[PlaceToCheck]:
    """Each place a setting gives a value, filled or a guess, that a system's key can look up.
    Where Propose a change writes is left to the checker, which holds it to the team's projects
    that the platform's own Jira account writes to."""
    return [
        PlaceToCheck(s.id, cast(PlaceKind, s.kind), s.value)
        for s in settings
        if s.kind in SYSTEM_OF and s.value is not None and s.mark != "needed" and not s.writes
    ]


def places_named(touches: Iterable[Touch]) -> list[PlaceToCheck]:
    """Each place a version with no settings reads or posts to, once, as code's report names it.
    Where a change is written is left to the checker, as for a draft."""
    found: dict[tuple[PlaceKind, str], PlaceToCheck] = {}
    for touch in touches:
        kind = KIND_OF.get(touch.system or "")
        if touch.action == "writes" or kind is None or touch.place is None:
            continue
        if SHAPES[kind].fullmatch(value := touch.place.text):
            found.setdefault((kind, value), PlaceToCheck(None, kind, value))
    return list(found.values())


def n8n_systems(document: Mapping[str, Any], touches: Iterable[Touch]) -> list[str]:
    """Each system n8n's own blocks call, as code's report names it, or as the block's type does
    where the report can't say what the block does."""
    nodes = cast(list[Mapping[str, Any]], document.get("nodes") or [])
    by_type = (system_called(str(n.get("type", ""))) for n in nodes if not n.get("disabled"))
    theirs = {
        str(node.get("name"))
        for node in nodes
        if not str(node.get("type", "")).startswith("CUSTOM.")
    }
    return [
        *(t.system for t in touches if t.system and t.block.text in theirs),
        *(name for name in by_type if name is not None),
    ]


def systems_kept_from(document: Mapping[str, Any]) -> list[str]:
    """Each system n8n's own blocks call without ever getting its key (ADR 0078). The report names
    no system for such a block, since the checker doesn't know what it does."""
    nodes = cast(list[Mapping[str, Any]], document.get("nodes") or [])
    named = (kept_from(str(n.get("type", ""))) for n in nodes if not n.get("disabled"))
    return [name for name in named if name is not None]


def fix_first(failing: int) -> str:
    return f"Fix {failing} {'check' if failing == 1 else 'checks'} first"


def checks_wait(checks: Sequence[Check]) -> str | None:
    """Why Deploy to live waits for the checks, or None once every one passed. The lines that
    wait for the sandbox aren't anyone's to fix, so one sentence says why for all of them."""
    unsure = sum(c.state == "no_answer" and c.system == SANDBOX for c in checks)
    failing = sum(not c.passed for c in checks) - unsure
    said = [fix_first(failing) if failing else None, SANDBOX_WAITS if unsure else None]
    return ". ".join(s for s in said if s) or None


def place_check(place: PlaceToCheck, found: Found, system: SystemNow | None) -> Check:
    name = SYSTEM_OF[place.kind]
    noun = NOUN[place.kind]
    way = "" if system is None or system.reads_with is None else f", read with {system.reads_with}"
    match found:
        case Named(name=title) if place.kind == "repository" and _other_repo(place.value, title):
            return Check("passed", f"{place.value} moved to {title}.", name, None, place.setting)
        case Named(name=title):
            said = title if place.kind == "confluence_page" else place.value
            return Check("passed", f"{noun} {said} found{way}", name, None, place.setting)
        case None:
            words = f"{noun} {place.value} not found{way}."
            return Check("not_found", words, name, None, place.setting)
        case NotAdded():
            words = f"{name} isn’t added yet, so I can’t check {place.value}."
            return Check("not_added", words, name, _fixes(system), place.setting)
        case Unreached(words=why, answered=answered):
            if system is not None and system.state == "not_working":
                words = f"{name} isn’t working, so I can’t check {place.value}."
                return Check("not_working", words, name, system.system_id, place.setting)
            words = (
                f"I can’t check {place.value}. {why}"
                if answered
                else f"{name} didn’t answer, so I can’t check {place.value}."
            )
            return Check("no_answer", words, name, None, place.setting)


def _other_repo(asked: str, now: str) -> bool:
    """Whether GitHub answers for another name than the one asked for. Case alone is no other."""
    return asked.casefold() != now.casefold()


def system_check(name: str, system: SystemNow) -> Check:
    """What one of n8n's own blocks gets from the system."""
    if system.n8n_cant is not None:
        return Check("doesnt_fit", system.n8n_cant, name, None, None, says_the_change=True)
    match system.state:
        case "working":
            return Check("passed", f"{name} is added and working", name, None, None)
        case "not_working":
            words = f"{name} isn’t working, so the workflow can’t reach it."
            return Check("not_working", words, name, system.system_id, None)
        case "not_added":
            who = "the workflow" if system.reads_with is None else f"n8n’s {name} block"
            words = f"{name} isn’t added yet, so {who} can’t reach it."
            return Check("not_added", words, name, system.system_id, None)


def _fixes(system: SystemNow | None) -> str | None:
    return None if system is None else system.system_id


async def checks_for(
    reach: Reach,
    systems: SystemsNow,
    places: Sequence[PlaceToCheck],
    used: Sequence[str],
    kept: Sequence[str] = (),
) -> tuple[Check, ...]:
    """Every check, each place looked up at once. `used` is the systems n8n's own blocks call,
    which a place's line already covers for its own system, unless the place was read with
    something n8n's block doesn't have. `kept` is the ones whose key
    n8n may never get, where a place's line speaks only for our own block."""
    now = await systems.now()
    found = await asyncio.gather(*(_find(reach, place) for place in places))
    lines = [
        place_check(p, f, now.get(SYSTEM_OF[p.kind])) for p, f in zip(places, found, strict=True)
    ]
    placed = {SYSTEM_OF[p.kind] for p in places}
    theirs = [n for n in used if n in now and (n not in placed or now[n].reads_with is not None)]
    # The settings' own Confluence has no id here, and says nothing of n8n's block.
    cant = [n for n in kept if n in now and now[n].n8n_cant is not None]
    signs_in = [n for n in kept if n in now and now[n].system_id is not None and n not in placed]
    named = dict.fromkeys((*theirs, *cant, *signs_in))
    return (*lines, *(system_check(n, now[n]) for n in named))


async def version_checks(
    places: Places | None,
    document: Mapping[str, Any],
    report: WorkflowReport,
    settings: Sequence[SettingNow] | None = None,
    *,
    writes: Writes,
) -> tuple[Check, ...]:
    """Every check of a version: the places its settings name, or the places code's report names
    for one with no settings, each system n8n's own blocks call, and each write. None while the
    platform reads no system. `writes` is what a read before the caller's lock found, or ASK_NOW
    for a caller that holds no connection."""
    if places is None:
        return ()
    named = places_of(settings) if settings is not None else places_named(report.touches)
    used = n8n_systems(document, report.touches)
    kept = systems_kept_from(document)
    if isinstance(writes, AskNow):
        lines, writes = await asyncio.gather(
            checks_for(places, places, named, used, kept), read_writes(places, [document])
        )
    else:
        lines = await checks_for(places, places, named, used, kept)
    wrote = writes.of(places.write_lines(document))
    practice = practice_checks(called_hosts(document), await places.practice_hosts())
    sites = site_checks(document, await places.now()) if picks_a_site(document) else ()
    cant = cant_there(document)
    hosted = hosted_checks(cant, await places.now()) if cant else ()
    return (*lines, *sites, *hosted, *wrote, *practice)


def hosted_checks(cant: Sequence[str], now: Mapping[str, SystemNow]) -> tuple[Check, ...]:
    """A line for each step n8n can't do on the Jira the company hosts, when that is the one
    added."""
    jira = now.get("Jira")
    if jira is None or not jira.hosted:
        return ()
    return tuple(
        Check("doesnt_fit", words, "Jira", None, None, says_the_change=True) for words in cant
    )


def site_checks(document: Mapping[str, Any], now: Mapping[str, SystemNow]) -> tuple[Check, ...]:
    """A line for each of n8n's own blocks on another site than the one its system's sign-in is
    for (ADR 0071, section 5)."""
    return tuple(
        Check("doesnt_fit", words, name, None, None, says_the_change=True)
        for name, system in now.items()
        if system.site is not None
        for words in other_sites(document, system.site)
    )


def refusal(checks: Sequence[Check]) -> str | None:
    """Why a version can't go live, for a way to live that shows no list of checks: Deploy to
    live again, Put back, Roll back, Undo, Save schedule, Resume, Restore and the move to its own
    n8n workflow. Each check that didn't pass says why in the words its line has beside Deploy to
    live, so every way refuses alike. None once every one passed."""
    return " ".join(c.words for c in checks if not c.passed) or None


async def why_not_live(
    places: Places | None, document: Mapping[str, Any], report: WorkflowReport, *, writes: Writes
) -> str | None:
    """The checks before deploy of a version that goes live some other way than Deploy to live,
    as one refusal."""
    return refusal(await version_checks(places, document, report, writes=writes))


def practice_checks(
    called: Sequence[tuple[str, str]], practice: frozenset[str] | None
) -> list[Check]:
    """A line for each block that calls a practice address only the sandbox reaches: built there,
    it would reach nothing once live. While the sandbox doesn't answer, one line for each block
    that calls a written address, since nobody can tell."""
    if practice is None:
        blocks = dict.fromkeys(block for block, _ in called)
        return [Check("no_answer", _unsure(block), SANDBOX, None, None) for block in blocks]
    return [
        Check("not_found", _practice(block, host), block, None, None, says_the_change=True)
        for block, host in dict.fromkeys(called)
        if host in practice
    ]


def _practice(block: str, host: str) -> str:
    return (
        f"“{block}” calls {host}, a practice address that live runs can’t reach. Change it to the "
        "real address with Open in n8n."
    )


def _unsure(block: str) -> str:
    return f"n8n didn’t answer, so I can’t check that “{block}” calls a real address."


async def _find(reach: Reach, place: PlaceToCheck) -> Found:
    longest = REPO_WAITS if place.kind == "repository" else WAITS
    try:
        return await asyncio.wait_for(reach.find(place.kind, place.value), longest)
    except TimeoutError:
        return Unreached(f"{SYSTEM_OF[place.kind]} didn’t answer in time.")
