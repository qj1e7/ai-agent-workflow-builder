from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from platform_api.shared import UserId

RESTORE_WINDOW = timedelta(days=1)


@dataclass(frozen=True)
class Draft:
    """Set up, and not turned on yet (ADR 0044)."""


@dataclass(frozen=True)
class On:
    pass


@dataclass(frozen=True)
class Paused:
    at: datetime
    by: UserId


@dataclass(frozen=True)
class ChangedOutside:
    """Changed in the platform's n8n outside the platform, so the versions sweep turned it off
    (ADR 0058, decision 5). Pause and Resume change nothing: Put back the approved version, or a
    change through a sandbox copy and an Approver's yes, puts it back on."""

    at: datetime
    changes: tuple[str, ...]
    """What n8n runs differs in from the version an Approver approved, in plain words."""
    paused: Paused | None = None
    """The pause an Operator made before it was changed outside, kept for when a new version goes
    live: it goes live paused."""


@dataclass(frozen=True)
class Deleted:
    at: datetime
    by: UserId
    before: Draft | On | Paused | ChangedOutside

    @property
    def restore_until(self) -> datetime:
        return self.at + RESTORE_WINDOW


type Lifecycle = Draft | On | Paused | ChangedOutside | Deleted


@dataclass(frozen=True)
class AlreadyDeleted:
    pass


@dataclass(frozen=True)
class TooLate:
    until: datetime


def is_on(state: Lifecycle) -> bool:
    return isinstance(state, On)


def is_paused(state: Lifecycle) -> bool:
    """An Operator's pause is in force, also under a change made outside or a delete."""
    match state:
        case Paused():
            return True
        case ChangedOutside(paused=paused):
            return paused is not None
        case Deleted(before=before):
            return is_paused(before)
        case _:
            return False


def pause(state: Lifecycle, now: datetime, by: UserId) -> Lifecycle | AlreadyDeleted:
    """A workflow changed outside the platform is off already, so its pause is kept inside the
    mark, for when Put back or a new version puts it back: it stays paused then."""
    match state:
        case On():
            return Paused(now, by)
        case ChangedOutside(paused=None):
            return replace(state, paused=Paused(now, by))
        case Draft() | Paused() | ChangedOutside():
            return state
        case Deleted():
            return AlreadyDeleted()


def only_stops(before: Lifecycle, after: Lifecycle) -> bool:
    """The move is a pause, which changes no document, so nothing may hold it back."""
    match before, after:
        case On(), Paused():
            return True
        case ChangedOutside(paused=None), ChangedOutside(paused=Paused()):
            return True
        case _:
            return False


def resume(state: Lifecycle) -> Lifecycle | AlreadyDeleted:
    """A draft stays a draft: only turning it on publishes it. A workflow changed outside the
    platform stays off until a change through a sandbox copy goes live."""
    match state:
        case On() | Paused():
            return On()
        case Draft() | ChangedOutside():
            return state
        case Deleted():
            return AlreadyDeleted()


def turn_on(state: Lifecycle) -> Lifecycle | AlreadyDeleted:
    """Once it was turned on, turning it on again changes nothing, even while it is paused."""
    match state:
        case Draft():
            return On()
        case On() | Paused() | ChangedOutside():
            return state
        case Deleted():
            return AlreadyDeleted()


def changed_outside(
    state: Lifecycle, now: datetime, changes: tuple[str, ...]
) -> Lifecycle | AlreadyDeleted:
    """The versions sweep found what n8n runs differs from the approved version. A draft has
    nothing live to differ."""
    match state:
        case On():
            return ChangedOutside(now, changes)
        case Paused():
            return ChangedOutside(now, changes, state)
        case ChangedOutside(paused=paused):
            return ChangedOutside(now, changes, paused)
        case Draft():
            return state
        case Deleted():
            return AlreadyDeleted()


def went_live(state: Lifecycle) -> Lifecycle:
    """A new version went live on an Approver's yes, a fix's or a change's through a sandbox copy,
    or an Operator put back the approved version. A workflow changed outside the platform is as it
    was before: paused if an Operator had paused it, else on."""
    match state:
        case ChangedOutside(paused=paused):
            return On() if paused is None else paused
        case Draft() | On() | Paused() | Deleted():
            return state


def deployed_again(state: Lifecycle) -> Lifecycle | AlreadyDeleted:
    """Deploy to live again put the same version live with today's places, which clears the
    sweep's mark as a new version does (`went_live`). A deleted workflow stays deleted."""
    match state:
        case Deleted():
            return AlreadyDeleted()
        case _:
            return went_live(state)


def delete(state: Lifecycle, now: datetime, by: UserId) -> Deleted:
    match state:
        case Draft() | On() | Paused() | ChangedOutside():
            return Deleted(now, by, state)
        case Deleted():
            return state


def restore(state: Lifecycle, now: datetime) -> Lifecycle | TooLate:
    match state:
        case Draft() | On() | Paused() | ChangedOutside():
            return state
        case Deleted(before=before):
            return before if now <= state.restore_until else TooLate(state.restore_until)


@dataclass(frozen=True)
class Columns:
    paused_at: datetime | None
    paused_by: UserId | None
    deleted_at: datetime | None
    deleted_by: UserId | None
    draft: bool = False
    changed_outside_at: datetime | None = None
    changed_outside: tuple[str, ...] | None = None


def to_columns(state: Lifecycle) -> Columns:
    match state:
        case Draft():
            return Columns(None, None, None, None, draft=True)
        case On():
            return Columns(None, None, None, None)
        case Paused(at, by):
            return Columns(at, by, None, None)
        case ChangedOutside(at, changes, paused):
            kept = to_columns(On() if paused is None else paused)
            return replace(kept, changed_outside_at=at, changed_outside=changes)
        case Deleted(at, by, before):
            kept = to_columns(before)
            return replace(kept, deleted_at=at, deleted_by=by)


def from_columns(columns: Columns) -> Lifecycle:
    before: Draft | On | Paused | ChangedOutside = Draft() if columns.draft else On()
    if columns.paused_at is not None and columns.paused_by is not None:
        before = Paused(columns.paused_at, columns.paused_by)
    if columns.changed_outside_at is not None and columns.changed_outside is not None:
        paused = before if isinstance(before, Paused) else None
        before = ChangedOutside(columns.changed_outside_at, columns.changed_outside, paused)
    if columns.deleted_at is not None and columns.deleted_by is not None:
        return Deleted(columns.deleted_at, columns.deleted_by, before)
    return before


def lifecycle_of(row: Mapping[str, Any]) -> Lifecycle:
    changes = row["changed_outside"]
    return from_columns(
        Columns(
            row["paused_at"],
            row["paused_by"],
            row["deleted_at"],
            row["deleted_by"],
            row["draft"],
            row["changed_outside_at"],
            None if changes is None else tuple(str(change) for change in changes),
        )
    )
