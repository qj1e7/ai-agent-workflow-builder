"""Checks before deploy (DG14): one line for each place a version names and each system n8n's own
blocks use, read against the real systems through the team's keys, read only. Deploy to live
waits until every line passes, for a drafted workflow, a Planner layout, a change and a fix
alike (DG15). A drafted version's places are the ones its settings name. A version with no
settings, as a Planner layout or a change, names its places where code's report says it reads
or posts.

A place's line says whether the system holds it. A system's line says whether it is added on
Settings, Systems and its key works. A system that isn't added names the System form that adds
it, so the card opens that form where the person is.

Pure, but for the ports the platform fills in."""

import asyncio
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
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
from platform_api.shared import JIRA_PROJECT_PATTERN
from platform_api.wire import REPO_PATTERN

type CheckState = Literal["passed", "not_found", "not_added", "not_working", "no_answer"]
type SystemState = Literal["working", "not_working", "not_added"]

WAITS: Final = 3.0
"""The longest one check waits on its system, in seconds."""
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
    """The system Settings, Systems adds or fixes it as, or None when no Operator can there."""


class SystemsNow(Protocol):
    async def now(self) -> Mapping[str, SystemNow]:
        """Each system a key serves, by the name the workflow report gives it. A system that is
        missing here, as the team's Teams channel Tell posts to, is the platform's own."""
        ...


class Places(Reach, SystemsNow, Protocol):
    """What the team's keys reach, and the state of each system, as the platform reads them."""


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

    @property
    def passed(self) -> bool:
        return self.state == "passed"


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
    """Each system n8n's own blocks call, as code's report names it."""
    nodes = cast(list[Mapping[str, Any]], document.get("nodes") or [])
    theirs = {
        str(node.get("name"))
        for node in nodes
        if not str(node.get("type", "")).startswith("CUSTOM.")
    }
    return [t.system for t in touches if t.system and t.block.text in theirs]


def fix_first(failing: int) -> str:
    return f"Fix {failing} {'check' if failing == 1 else 'checks'} first"


def checks_wait(checks: Sequence[Check]) -> str | None:
    """Why Deploy to live waits for the checks, or None once every one passed."""
    failing = sum(not c.passed for c in checks)
    return fix_first(failing) if failing else None


def place_check(place: PlaceToCheck, found: Found, system: SystemNow | None) -> Check:
    name = SYSTEM_OF[place.kind]
    noun = NOUN[place.kind]
    match found:
        case Named(name=title):
            said = title if place.kind == "confluence_page" else place.value
            return Check("passed", f"{noun} {said} found", name, None, place.setting)
        case None:
            return Check("not_found", f"{noun} {place.value} not found.", name, None, place.setting)
        case NotAdded():
            words = f"{name} isn't added yet, so I can't check {place.value}."
            return Check("not_added", words, name, _fixes(system), place.setting)
        case Unreached():
            if system is not None and system.state == "not_working":
                words = f"{name} isn't working, so I can't check {place.value}."
                return Check("not_working", words, name, system.system_id, place.setting)
            words = f"{name} didn't answer, so I can't check {place.value}."
            return Check("no_answer", words, name, None, place.setting)


def system_check(name: str, system: SystemNow) -> Check:
    match system.state:
        case "working":
            return Check("passed", f"{name} is added and working", name, None, None)
        case "not_working":
            words = f"{name} isn't working, so the workflow can't reach it."
            return Check("not_working", words, name, system.system_id, None)
        case "not_added":
            words = f"{name} isn't added yet, so the workflow can't reach it."
            return Check("not_added", words, name, system.system_id, None)


def _fixes(system: SystemNow | None) -> str | None:
    return None if system is None else system.system_id


async def checks_for(
    reach: Reach, systems: SystemsNow, places: Sequence[PlaceToCheck], used: Sequence[str]
) -> tuple[Check, ...]:
    """Every check, each place looked up at once. `used` is the systems n8n's own blocks call,
    which a place's line already covers for its own system."""
    now = await systems.now()
    found = await asyncio.gather(*(_find(reach, place) for place in places))
    lines = [
        place_check(p, f, now.get(SYSTEM_OF[p.kind])) for p, f in zip(places, found, strict=True)
    ]
    placed = {SYSTEM_OF[p.kind] for p in places}
    named = dict.fromkeys(n for n in used if n in now and n not in placed)
    return (*lines, *(system_check(n, now[n]) for n in named))


async def version_checks(
    places: Places | None,
    document: Mapping[str, Any],
    report: WorkflowReport,
    settings: Sequence[SettingNow] | None = None,
) -> tuple[Check, ...]:
    """Every check of a version: the places its settings name, or the places code's report names
    for one with no settings, and each system n8n's own blocks call. None while the platform
    reads no system."""
    if places is None:
        return ()
    named = places_of(settings) if settings is not None else places_named(report.touches)
    return await checks_for(places, places, named, n8n_systems(document, report.touches))


async def _find(reach: Reach, place: PlaceToCheck) -> Found:
    try:
        return await asyncio.wait_for(reach.find(place.kind, place.value), WAITS)
    except TimeoutError:
        return Unreached(f"{SYSTEM_OF[place.kind]} didn't answer in time.")
