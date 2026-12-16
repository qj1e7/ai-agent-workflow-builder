"""What changed since a workflow last worked, for the page of a run that stopped (#516, step 3).

Everything here is worked out by code from what the platform recorded: the versions that went live,
the connections saved, and n8n's record of what each step passed on. No model is asked. What the
platform can't tell is said as unknown, never as "nothing changed".
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from platform_api.builder.deploys import APPROVED_JIRA, TELL_SYSTEMS, SystemPlace
from platform_api.builder.versions import changes_between
from platform_api.orchestration import (
    AI_MODEL,
    TELL_POSTS,
    TYPE_OF,
    AgentsRead,
    ConnectionSaved,
    Emptied,
    FarFrom,
    FieldGone,
    FieldRetyped,
    InputChange,
    InputsCompared,
    InputUnknown,
    KeyPart,
    N8nSilent,
    NoLongerEmpty,
    NotKept,
    NotRunThen,
)
from platform_api.shared import RunId
from platform_api.wire import WireModel


@dataclass(frozen=True)
class WentLive:
    version: int
    at: datetime
    by: str | None
    """Who put it live, or None for a version the platform carried over itself."""
    how: Literal["deployed", "saved_its_schedule"]


@dataclass(frozen=True)
class NewVersion:
    then: int
    """The version that ran when it last worked."""
    now: int
    live: WentLive | None
    """None when no deploy record names the version."""
    steps: tuple[str, ...]
    """How the steps differ, in the words of the version list. Empty when a version's steps are no
    longer kept, which is an unknown of its own."""
    earlier: tuple[WentLive, ...]
    """Each version that went live in between and is in use no more, newest first."""


@dataclass(frozen=True)
class ConnectionChanged:
    connection: str
    parts: tuple[KeyPart | Literal["settings"], ...]
    """What changed, or nothing when the system was added."""
    by: str | None
    at: datetime | None
    """None, as `by` is, when only the two deploy records show the change."""


type Change = NewVersion | ConnectionChanged | InputChange


@dataclass(frozen=True)
class StepsNotKept:
    version: int


@dataclass(frozen=True)
class SystemsNotRecorded:
    pass


type CantTell = StepsNotKept | SystemsNotRecorded | InputUnknown


@dataclass(frozen=True)
class NeverWorked:
    pass


@dataclass(frozen=True)
class Changed:
    since: datetime
    changes: tuple[Change, ...]
    """At least one."""
    not_reached: tuple[str, ...]
    unknown: tuple[CantTell, ...]


@dataclass(frozen=True)
class NothingRecorded:
    since: datetime
    not_reached: tuple[str, ...]


@dataclass(frozen=True)
class Unknown:
    """No change was found, and something couldn't be checked."""

    since: datetime
    not_reached: tuple[str, ...]
    unknown: tuple[CantTell, ...]


type WhatChanged = NeverWorked | Changed | NothingRecorded | Unknown


@dataclass(frozen=True)
class RanVersion:
    """What the platform kept of the version a run ran."""

    number: int
    document: Mapping[str, Any] | None
    systems: tuple[SystemPlace, ...] | None
    """The systems its deploy record names, or None when no record does."""


@dataclass(frozen=True)
class Facts:
    since: datetime
    worked: RanVersion
    stopped: RanVersion
    went_live: tuple[WentLive, ...]
    """Each version that went live after the one that worked, newest first."""
    saved: tuple[ConnectionSaved, ...]
    """Each connection saved in between, newest first, whether this workflow uses it or not."""
    inputs: InputsCompared


def what_changed(facts: Facts | None) -> WhatChanged:
    """`facts` is None for a workflow that never worked."""
    if facts is None:
        return NeverWorked()
    changes: list[Change] = []
    unknown: list[CantTell] = []
    if facts.worked.number != facts.stopped.number:
        changes.append(_new_version(facts))
        unknown.extend(
            StepsNotKept(ran.number)
            for ran in (facts.worked, facts.stopped)
            if ran.document is None
        )
    used = facts.stopped.systems
    if used is None:
        unknown.append(SystemsNotRecorded())
    changes.extend(_connections(facts, used or ()))
    changes.extend(facts.inputs.changes)
    unknown.extend(facts.inputs.unknown)
    not_reached = facts.inputs.not_reached
    if changes:
        return Changed(facts.since, tuple(changes), not_reached, tuple(unknown))
    if unknown:
        return Unknown(facts.since, not_reached, tuple(unknown))
    return NothingRecorded(facts.since, not_reached)


def _new_version(facts: Facts) -> NewVersion:
    then, now = facts.worked, facts.stopped
    live = next((each for each in facts.went_live if each.version == now.number), None)
    steps = (
        ()
        if then.document is None or now.document is None
        else tuple(changes_between(then.document, now.document))
    )
    earlier = tuple(each for each in facts.went_live if each.version != now.number)
    return NewVersion(then.number, now.number, live, steps, earlier)


def _connections(facts: Facts, used: Sequence[SystemPlace]) -> list[ConnectionChanged]:
    """The newest save of each kind for each connection the workflow uses, then each place the two
    deploy records name differently and no save explains."""
    uses = {_connection(place.system) for place in used}
    if _asks_an_agent(facts.stopped.document):
        uses.add(AI_MODEL)
    found: dict[tuple[str, object], ConnectionChanged] = {}
    for save in facts.saved:
        if save.connection in uses:
            change = ConnectionChanged(save.connection, save.parts, save.by, save.at)
            found.setdefault((save.connection, save.parts), change)
    said = {connection for connection, _ in found}
    before = {place.system: place for place in facts.worked.systems or ()}
    for place in used:
        was = before.get(place.system)
        connection = _connection(place.system)
        if was is None or was == place or connection in said:
            continue
        said.add(connection)
        moved: list[KeyPart] = ["address"] if was.address != place.address else []
        if was.account != place.account:
            moved.append("account")
        found[connection, None] = ConnectionChanged(connection, tuple(moved), None, None)
    return list(found.values())


def _connection(system: str) -> str:
    if system in TELL_SYSTEMS:
        return TELL_POSTS
    return "Jira" if system == APPROVED_JIRA else system


def _asks_an_agent(document: Mapping[str, Any] | None) -> bool:
    return document is not None and any(
        node.get("type") == TYPE_OF["agent"] for node in document.get("nodes") or ()
    )


NEVER_WORKED: Final = "This workflow hasn’t worked yet, so there’s no earlier run to compare."


class FoundChangeView(WireModel):
    kind: Literal["new_version", "connection", "input"]
    words: str = Field(description="The change in one or two plain sentences.")
    details: list[str] = Field(
        description="For a new version, how its steps differ, then each earlier version that went "
        "live in between. Empty for any other kind."
    )


class WhatChangedView(WireModel):
    run_id: RunId
    state: Literal["changed", "nothing_recorded", "unknown", "never_worked"] = Field(
        description="changed: at least one change was found. nothing_recorded: everything was "
        "checked and nothing changed. unknown: no change was found and something couldn't be "
        "checked. never_worked: no run of the workflow ever finished."
    )
    words: str = Field(description="What the state means, in one or two plain sentences.")
    changes: list[FoundChangeView] = Field(
        description="New versions first, then connections, then what the steps passed on."
    )
    not_checked: list[str] = Field(
        description="Each thing the platform couldn't compare, in one sentence with why."
    )


def view_of(run_id: RunId, changed: WhatChanged, zone: ZoneInfo) -> WhatChangedView:
    if isinstance(changed, NeverWorked):
        return WhatChangedView(
            run_id=run_id,
            state="never_worked",
            words=NEVER_WORKED,
            changes=[],
            not_checked=[],
        )
    since = _when(changed.since, zone)
    unknown: tuple[CantTell, ...] = ()
    changes: tuple[Change, ...] = ()
    match changed:
        case Changed():
            state, words = "changed", f"It last worked on {since}."
            changes, unknown = changed.changes, changed.unknown
        case NothingRecorded():
            state = "nothing_recorded"
            words = (
                f"Nothing we record changed since it last worked on {since}. "
                "Check the other system next."
            )
        case Unknown():
            state, unknown = "unknown", changed.unknown
            words = (
                f"We found no change since it last worked on {since}, "
                "but we couldn’t check everything."
            )
    not_checked = [_unknown_words(each) for each in unknown]
    if changed.not_reached:
        not_checked.append(_not_reached_words(changed.not_reached))
    return WhatChangedView(
        run_id=run_id,
        state=state,
        words=words,
        changes=[_change_view(each, zone) for each in changes],
        not_checked=not_checked,
    )


def _change_view(change: Change, zone: ZoneInfo) -> FoundChangeView:
    match change:
        case NewVersion(then, now, live, steps, earlier):
            words = (
                f"It ran version {now}. Version {then} ran when it last worked."
                if live is None
                else _live_words(live, zone)
            )
            details = [*steps, *(_live_words(each, zone) for each in earlier)]
            return FoundChangeView(kind="new_version", words=words, details=details)
        case ConnectionChanged():
            return FoundChangeView(
                kind="connection", words=_connection_words(change, zone), details=[]
            )
        case _:
            return FoundChangeView(kind="input", words=_input_words(change), details=[])


def _live_words(live: WentLive, zone: ZoneInfo) -> str:
    said = f"Version {live.version} went live on {_when(live.at, zone)}."
    if live.by is None:
        return said
    did = "deployed it" if live.how == "deployed" else "saved its schedule"
    return f"{said} {live.by} {did}."


def _connection_words(change: ConnectionChanged, zone: ZoneInfo) -> str:
    whose = f"{change.connection}{'’' if change.connection.endswith('s') else '’s'}"
    if change.parts == ("key",):
        said = f"{whose} key was renewed"
    elif change.parts:
        were = "was" if len(change.parts) == 1 and change.parts != ("settings",) else "were"
        said = f"{whose} {_and(change.parts)} {were} changed"
    else:
        said = f"{change.connection} was added"
    if change.at is None:
        return f"{said}. We have no record of who changed it, or when."
    by = "" if change.by is None else f", by {change.by}"
    return f"{said} on {_when(change.at, zone)}{by}."


def _input_words(change: InputChange) -> str:
    match change:
        case Emptied(block, then):
            return f"“{block}” passed on no records. Last time it passed on {then}."
        case NoLongerEmpty(block, now):
            return f"“{block}” passed on {_records(now)}. Last time it passed on none."
        case FarFrom(block, then, now):
            return f"“{block}” passed on {_records(now)}. Last time it passed on {then}."
        case FieldGone(block, field):
            return f"“{block}” no longer passes on “{field}”, which a step uses."
        case FieldRetyped(block, field, then, now):
            return f"“{block}” now passes on “{field}” as {now}. Last time it was {then}."


def _unknown_words(unknown: CantTell) -> str:
    match unknown:
        case StepsNotKept(version):
            return f"We no longer have version {version}’s steps, so we can’t compare them."
        case SystemsNotRecorded():
            return "We have no record of the systems it uses, so we can’t check its connections."
        case N8nSilent():
            return "n8n didn’t answer, so we can’t compare what its steps passed on."
        case NotKept(run):
            which = "this run" if run == "stopped" else "the run that worked"
            return f"n8n no longer has {which}, so we can’t compare what its steps passed on."
        case NotRunThen(block):
            return f"“{block}” didn’t run when it last worked, so we can’t compare it."
        case AgentsRead(block):
            return f"“{block}” is an agent, and we don’t keep what it read."


def _not_reached_words(blocks: Sequence[str]) -> str:
    shown = [f"“{block}”" for block in blocks[:3]]
    if len(blocks) > len(shown):
        shown.append(f"{len(blocks) - len(shown)} more")
    return f"It stopped before {_and(shown)} passed anything on, so there’s nothing to compare."


def _and(words: Sequence[str]) -> str:
    *most, last = words
    return f"{', '.join(most)} and {last}" if most else last


def _records(count: int) -> str:
    return "1 record" if count == 1 else f"{count} records"


def _when(at: datetime, zone: ZoneInfo) -> str:
    shown = at.astimezone(zone)
    return f"{shown.day} {shown:%b}, {shown:%H:%M}"
