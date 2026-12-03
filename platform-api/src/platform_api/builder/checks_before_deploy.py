"""Checks before deploy (DG14): one line for each place a draft names and each system n8n's own
blocks use, read against the real systems through the team's keys, read only. Deploy to live
waits until every line passes.

A place's line says whether the system holds it. A system's line says whether it is added on
Settings, Systems and its key works. A system that isn't added names the System form that adds
it, so the card opens that form where the person is.

Pure, but for the ports the platform fills in."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol, cast

from platform_api.builder.drafted_settings import SettingNow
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

type CheckState = Literal["passed", "not_found", "not_added", "not_working", "no_answer"]
type SystemState = Literal["working", "not_working", "not_added"]

WAITS: Final = 3.0
"""The longest one check waits on its system, in seconds."""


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
    setting: str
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


def fix_first(failing: int) -> str:
    return f"Fix {failing} {'check' if failing == 1 else 'checks'} first"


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


async def _find(reach: Reach, place: PlaceToCheck) -> Found:
    try:
        return await asyncio.wait_for(reach.find(place.kind, place.value), WAITS)
    except TimeoutError:
        return Unreached(f"{SYSTEM_OF[place.kind]} didn't answer in time.")
