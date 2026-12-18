"""What changed since a workflow last worked, for the page of a run that stopped (#516, step 3).

Everything here is worked out by code from what the platform recorded: the versions that went live,
the connections saved, and n8n's record of what each step passed on. No model is asked. What the
platform can't tell is said as unknown, never as "nothing changed".
"""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from operator import itemgetter
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from platform_api.builder.deploys import APPROVED_JIRA, TELL_SYSTEMS, SystemPlace, flow_of
from platform_api.builder.key_sweep import SWEEP_EVERY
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
    N8nSilent,
    NoLongerEmpty,
    NotKept,
    NotRunThen,
    PointsTo,
    RenewalUnsure,
    Repointed,
    Save,
    SavedPart,
    SaveNotRead,
    parts_moved,
)
from platform_api.shared import RunId
from platform_api.wire import WireModel

NOTED_WITHIN: Final = 2 * SWEEP_EVERY
"""A key renewed in the platform's settings is noted at the key sweep's next round, so a run can
stop on it first. The second round covers a slow one."""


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
    """As the workflow report names the system, APPROVED_JIRA, TELL_POSTS or AI_MODEL."""
    parts: tuple[SavedPart, ...]
    """What changed, or nothing when the system or its key was added."""
    by: str | None
    at: datetime | None
    """None when no save says so, and only the places our records name show it."""
    in_settings: bool = False
    """The platform's settings changed it: the settings history says so, or no save explains it."""


type Change = NewVersion | ConnectionChanged | InputChange


@dataclass(frozen=True)
class StepsNotKept:
    version: int


@dataclass(frozen=True)
class SystemsNotRecorded:
    run: Literal["stopped", "worked"]


@dataclass(frozen=True)
class PlaceNotRecorded:
    system: str


@dataclass(frozen=True)
class MayUseTheModel:
    """The AI model's settings were changed, and nothing says whether the version asks it."""

    version: int
    by: str | None
    at: datetime


@dataclass(frozen=True)
class ChangedAfter:
    """The platform's settings took away or replaced a key after the stop. The old key may have
    stopped working before that, so it may still be why."""

    connection: str
    parts: tuple[SavedPart, ...]
    at: datetime


@dataclass(frozen=True)
class KeyNotNoted:
    """The run stopped at a system whose key, or Teams flow, only the platform's settings give."""

    system: str


type CantTell = (
    StepsNotKept
    | SystemsNotRecorded
    | PlaceNotRecorded
    | SaveNotRead
    | RenewalUnsure
    | ChangedAfter
    | KeyNotNoted
    | MayUseTheModel
    | InputUnknown
)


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
    calls: str | None
    """The system the step it stopped at calls, or None when it calls none we can name."""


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
    described_at: datetime | None
    """When that record read where each system points. None for a carried one, which keeps the
    places of the record it came from."""


@dataclass(frozen=True)
class Facts:
    since: datetime
    """When the run that worked started."""
    until: datetime
    """When the other run stopped."""
    worked: RanVersion
    stopped: RanVersion
    went_live: tuple[WentLive, ...]
    """Each version that went live after the one that worked, newest first."""
    saves: tuple[Save, ...]
    """Each connection saved since the one that worked, newest first, whether this workflow uses
    it or not. Those after the stop only tell whose change a place held now is."""
    held: Mapping[str, SystemPlace]
    """Where the platform holds each system to point now."""
    settings_only: frozenset[str]
    """Each system whose key, or Teams flow, only the platform's settings give now, by the name
    its place has. Nothing notes a new one."""
    calls: str | None
    """The system the step it stopped at calls."""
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
    changes.extend(_connections(facts))
    unknown.extend(_connections_unknown(facts))
    changes.extend(facts.inputs.changes)
    unknown.extend(facts.inputs.unknown)
    not_reached = facts.inputs.not_reached
    if changes:
        return Changed(facts.since, tuple(changes), not_reached, tuple(unknown))
    if unknown:
        return Unknown(facts.since, not_reached, tuple(unknown))
    return NothingRecorded(facts.since, not_reached, facts.calls)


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


def _connections(facts: Facts) -> list[ConnectionChanged]:
    """The newest save of each kind for each connection the workflow uses, then each change no
    save explains."""
    uses = _uses(facts)
    found: dict[tuple[str, object, bool], ConnectionChanged] = {}
    for save in facts.saves:
        if not isinstance(save, ConnectionSaved) or save.connection not in uses:
            continue
        if save.at <= _noted_by(facts, save):
            found.setdefault(
                (save.connection, save.parts, save.in_settings),
                ConnectionChanged(
                    save.connection, save.parts, save.by, save.at, in_settings=save.in_settings
                ),
            )
    # A line nobody can read may be about any connection, so it may have moved the place.
    all_read = not any(
        isinstance(save, SaveNotRead) and save.connection is None for save in facts.saves
    )
    unsaid = (
        ConnectionChanged(
            TELL_POSTS if place.system in TELL_SYSTEMS else place.system,
            parts,
            None,
            None,
            in_settings=all_read,
        )
        for place in facts.stopped.systems or ()
        for parts in _unsaid(facts, place)
    )
    return [*found.values(), *dict.fromkeys(unsaid)]


def _noted_by(facts: Facts, save: ConnectionSaved) -> datetime:
    """The latest a save can be noted and still have come before the stop."""
    by_the_sweep = save.in_settings and save.parts == ("key",)
    return facts.until + NOTED_WITHIN if by_the_sweep else facts.until


def _connections_unknown(facts: Facts) -> Iterator[CantTell]:
    if facts.stopped.systems is None:
        yield SystemsNotRecorded("stopped")
    elif facts.worked.systems is None:
        yield SystemsNotRecorded("worked")
    uses = _uses(facts)
    in_between = [save for save in facts.saves if save.at <= facts.until]
    for save in in_between:
        if isinstance(save, SaveNotRead) and (save.connection is None or save.connection in uses):
            yield save
    yield from _settings_keys_unknown(facts, uses)
    if facts.stopped.document is None:
        model = next((save for save in in_between if save.connection == AI_MODEL), None)
        if model is not None:
            yield MayUseTheModel(facts.stopped.number, model.by, model.at)
    for place in facts.stopped.systems or ():
        named = (_then(facts, place), place, facts.held.get(place.system))
        if any(at is not None and at.address is None for at in map(_points_to, named)):
            yield PlaceNotRecorded(place.system)


def _settings_keys_unknown(facts: Facts, uses: set[str]) -> Iterator[CantTell]:
    """What the platform can't say of the keys its settings give."""
    first_after: dict[tuple[str, object], ChangedAfter] = {}
    for save in facts.saves:
        if save.connection not in uses:
            continue
        if isinstance(save, RenewalUnsure):
            yield save
        elif (
            isinstance(save, ConnectionSaved)
            and save.in_settings
            and save.parts
            and save.at > _noted_by(facts, save)
        ):
            after = ChangedAfter(save.connection, save.parts, save.at)
            first_after[save.connection, save.parts] = after
    yield from first_after.values()
    not_noted = [
        place.system
        for place in facts.stopped.systems or ()
        if place.system in facts.settings_only
        and facts.calls in (place.system, _connection(place.system))
    ]
    if not_noted:
        # Jira's reads with no key of their own sign in with the approved changes' one.
        yield KeyNotNoted(facts.calls if facts.calls in not_noted else not_noted[0])


def _uses(facts: Facts) -> set[str]:
    """Each connection the stopped version uses, as a save names it."""
    uses = {_connection(place.system) for place in facts.stopped.systems or ()}
    return uses | {AI_MODEL} if _asks_an_agent(facts.stopped.document) else uses


def _unsaid(facts: Facts, place: SystemPlace) -> Iterator[tuple[SavedPart, ...]]:
    """What moved with no save to say so. It walks where our records say the system pointed, one
    after the other: when it last worked, before and after each save, when the stopped version
    was deployed, and now. A change after a save that came after the stop can't explain the stop,
    so the walk ends there."""
    system = place.system
    saved_as = TELL_POSTS if system in TELL_SYSTEMS else system
    steps = [
        (save.at, save.moved)
        for save in facts.saves
        if isinstance(save, ConnectionSaved) and save.connection == saved_as and save.moved
    ]
    then, deployed = _then(facts, place), facts.stopped.described_at
    if then is None:
        steps = [step for step in steps if step[0] > (deployed or facts.until)]
    elif deployed is not None and deployed > facts.since:
        steps.append((deployed, Repointed(_points_to(place), _points_to(place))))
    at = _points_to(then or place)
    for when, moved in sorted(steps, key=itemgetter(0)):
        yield from _gap(system, at, moved.was)
        at = moved.now
        if when > facts.until:
            return
    yield from _gap(system, at, _points_to(facts.held.get(system)))


def _gap(
    system: str, was: PointsTo | None, now: PointsTo | None
) -> Iterator[tuple[SavedPart, ...]]:
    if was is None or was.address is None or (now is not None and now.address is None):
        return
    moved: tuple[SavedPart, ...] = ("removed",) if now is None else parts_moved(was, now)
    if moved:
        yield ("address",) if system in TELL_SYSTEMS else moved


def _then(facts: Facts, place: SystemPlace) -> SystemPlace | None:
    """Where the record of the run that worked says the system pointed."""
    worked = facts.worked.systems or ()
    return next((then for then in worked if then.system == place.system), None)


def _points_to(place: SystemPlace | None) -> PointsTo | None:
    """None for a system the platform holds no place for, one whose key an Admin removed (ADR 0080)
    included, and a Tell with no flow."""
    if place is None or (place.address is None and place.removals):
        return None
    if place.system not in TELL_SYSTEMS:
        return PointsTo(place.address, place.account, place.account_name)
    if (flow := flow_of(place)) is not None:
        return PointsTo(place.end or flow)
    return None if place.first is None else PointsTo(place.first.end or place.first.mark)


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
                f"Check {changed.calls or 'the other system'} next."
            )
        case Unknown():
            state, unknown = "unknown", changed.unknown
            words = (
                f"We found no change since it last worked on {since}, "
                "but we couldn’t check everything."
            )
    not_checked = list(dict.fromkeys(_unknown_words(each, zone) for each in unknown))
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


def _connection_said(
    connection: str, parts: tuple[SavedPart, ...], *, in_settings: bool = False
) -> str:
    approved = connection == APPROVED_JIRA
    name = "Jira" if approved else connection
    whose = f"{name}{'’' if name.endswith('s') else '’s'}"
    where = " in the platform’s settings" if in_settings else ""
    match parts:
        case ():
            return f"{whose} key was added{where}" if in_settings else f"{name} was added"
        case ("key",):
            return f"{whose} key was renewed{where}"
        case ("removed",):
            from_settings = " from the platform’s settings" if in_settings else ""
            return f"{whose} key was removed{from_settings}"
        case _:
            what = f"{_and(parts)}{' for approved changes' if approved else ''}"
            were = "was" if len(parts) == 1 and parts != ("settings",) else "were"
            return f"{whose} {what} {were} changed{where}"


def _connection_words(change: ConnectionChanged, zone: ZoneInfo) -> str:
    said = _connection_said(change.connection, change.parts, in_settings=change.in_settings)
    if change.at is None:
        unsaid = "when" if change.in_settings else "who changed it, or when"
        return f"{said}. We have no record of {unsaid}."
    return f"{said} on {_when_and_who(change.at, change.by, zone)}."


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


def _unknown_words(unknown: CantTell, zone: ZoneInfo) -> str:
    match unknown:
        case StepsNotKept(version):
            return f"We no longer have version {version}’s steps, so we can’t compare them."
        case SystemsNotRecorded("stopped"):
            return "We have no record of the systems it uses, so we can’t check its connections."
        case SystemsNotRecorded():
            return (
                "We have no record of the systems it used when it last worked, so we can’t tell if "
                "one moved."
            )
        case PlaceNotRecorded(system):
            return f"We have no record of where “{system}” pointed, so we can’t check it."
        case SaveNotRead(None, by, at):
            return (
                f"{by or 'Someone'} saved a change in Settings on {_when(at, zone)} that we can’t "
                "read, so we can’t tell if it matters here."
            )
        case SaveNotRead(connection, by, at):
            return (
                f"{by or 'Someone'} renewed a Teams flow’s address on {_when(at, zone)}, and we "
                f"can’t tell if it was the one for {connection}."
            )
        case RenewalUnsure(connection):
            return f"We can’t tell if {connection}’s key was renewed in the platform’s settings."
        case ChangedAfter(connection, parts, at):
            said = _connection_said(connection, parts, in_settings=True)
            return (
                f"{said} on {_when(at, zone)}, after this run stopped, so we can’t tell if it "
                "matters here."
            )
        case KeyNotNoted(system):
            name, key = _connection(system), f"{_connection(system)}’s key"
            if system == APPROVED_JIRA:
                key = f"{key} for approved changes"
            elif system in TELL_SYSTEMS:
                name, key = "Teams", "the Teams flow’s address"
            return (
                f"We don’t record when {key} is renewed in the platform’s settings. "
                f"Check {name} next."
            )
        case MayUseTheModel(version, by, at):
            return (
                f"{AI_MODEL}’s settings were changed on {_when_and_who(at, by, zone)}. We no "
                f"longer have version {version}’s steps, so we can’t tell if it uses the model."
            )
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


def _when_and_who(at: datetime, by: str | None, zone: ZoneInfo) -> str:
    return _when(at, zone) if by is None else f"{_when(at, zone)}, by {by}"
