"""The approval switch (ADR 0061, section 2, as ADR 0069, section 4, narrows it): whether Deploy
to live waits for an Approver. On by default. An Admin changes it. Turning approval on happens at
once. Turning it off waits until a second Admin, never the asker, confirms. A request to turn it
off ends after 24 hours, when its asker stops being an Admin, or when anyone turns approval on.
Each change is a row of the settings history, so the history is the switch's log."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final

from platform_api.db import Database, UnitOfWork
from platform_api.orchestration.confirmations import (
    LOCK_PEOPLE,
    Confirmation,
    ConfirmationDecision,
    ConfirmationId,
    ConfirmationKind,
    ConfirmationStore,
    DecideRefusal,
    DecideRefused,
    decide,
    digest_of,
    why_not,
)
from platform_api.orchestration.service import RolesNow
from platform_api.shared import Principal, UserId, may_change_settings, new_id, real_of


@dataclass(frozen=True)
class Flip:
    by: UserId
    by_name: str
    at: datetime
    confirmed_by: UserId | None = None
    """The second Admin who confirmed turning it off. None for turning it on, and for a switch
    an Approver turned off alone before ADR 0069."""
    confirmed_by_name: str | None = None


@dataclass(frozen=True)
class On:
    last: Flip | None
    """None while it is on as the platform was set up."""


@dataclass(frozen=True)
class Off:
    last: Flip


type SwitchState = On | Off


@dataclass(frozen=True)
class OffRequest:
    """A request to turn approval off, waiting for a second Admin."""

    confirmation: Confirmation
    asked_by_name: str
    why_not: DecideRefusal | None
    """Why the viewer may not decide it, or None when they may."""


@dataclass(frozen=True)
class SwitchNow:
    state: SwitchState
    waiting: OffRequest | None


@dataclass(frozen=True)
class OnlyAnAdmin:
    message: str = "Only an Admin can change Settings."


@dataclass(frozen=True)
class NotConfirmed:
    message: str = "Asking to turn approval off needs a confirm first. Nothing changed."


@dataclass(frozen=True)
class AlreadyAsked:
    message: str = (
        "Another Admin already asked to turn approval off. Confirm their request, or keep "
        "approval on."
    )


@dataclass(frozen=True)
class NothingWaiting:
    pass


ENSURE_ROW: Final = (
    "INSERT INTO orchestration.approval_switch (id, is_on) VALUES (true, true) "
    "ON CONFLICT (id) DO NOTHING"
)
READ: Final = (
    "SELECT s.is_on, s.changed_by, s.changed_at, s.confirmed_by, p.display, "
    "c.display AS confirmed_by_display "
    "FROM orchestration.approval_switch s "
    "LEFT JOIN orchestration.people p ON p.id = s.changed_by "
    "LEFT JOIN orchestration.people c ON c.id = s.confirmed_by"
)
ENDED_WORDS: Final = "because nobody confirmed it within 24 hours"

_history = ConfirmationStore()


def _state(row: dict[str, Any] | None) -> SwitchState:
    """A missing row reads as on, the safe side."""
    if row is None:
        return On(None)
    last = None
    if row["changed_by"] is not None:
        by = UserId(row["changed_by"])
        confirmed = row["confirmed_by"]
        last = Flip(
            by,
            row["display"] or by,
            row["changed_at"],
            None if confirmed is None else UserId(confirmed),
            None if confirmed is None else (row["confirmed_by_display"] or confirmed),
        )
    if row["is_on"]:
        return On(last)
    assert last is not None, "approval_switch_off_names_who"
    return Off(last)


async def _display(uow: UnitOfWork, person: UserId) -> str:
    row = await (
        await uow.conn.execute("SELECT display FROM orchestration.people WHERE id = %s", (person,))
    ).fetchone()
    return person if row is None else str(row["display"])


async def _waiting_one(uow: UnitOfWork, lock: bool = False) -> Confirmation | None:
    return await _history.open_one(uow, ConfirmationKind.APPROVAL_OFF, None, lock=lock)


async def close_off_asked_by(
    uow: UnitOfWork,
    asker: UserId,
    asker_name: str,
    closed_by: UserId,
    closed_by_real: UserId | None,
    why: str,
) -> None:
    """Closes the waiting request to turn approval off if the asker made it, when the asker
    leaves the list or stops being an Admin (ADR 0069, section 4). The caller holds the People
    lock, so the order is People, then the confirmation."""
    waiting = await _waiting_one(uow, lock=True)
    if waiting is None or waiting.asked_by != asker:
        return
    await _history.close(uow, waiting.id, closed_by)
    await _history.record_change(
        uow,
        "approval",
        closed_by,
        f"{asker_name}’s request to turn approval off was closed, because {asker_name} {why}.",
        confirmation_id=waiting.id,
        changed_by_real=closed_by_real,
    )


async def _end(uow: UnitOfWork, waiting: Confirmation) -> None:
    """Closes a request that waited 24 hours unconfirmed. The asker's own line says so, as nobody
    decided it."""
    asker = await _display(uow, waiting.asked_by)
    await _history.close(uow, waiting.id, waiting.asked_by)
    await _history.record_change(
        uow,
        "approval",
        waiting.asked_by,
        f"{asker}’s request to turn approval off ended, {ENDED_WORDS}.",
        confirmation_id=waiting.id,
        changed_by_real=await _history.asked_real(uow, waiting),
    )


class ApprovalSwitch:
    def __init__(self, db: Database, people: RolesNow) -> None:
        self._db = db
        self._people = people

    async def state(self) -> SwitchState:
        async with self._db.transaction("orchestration") as uow:
            return await self._read(uow)

    async def turned_off(self) -> Flip | None:
        """Who turned it off, who confirmed it and when, while it is off."""
        state = await self.state()
        return state.last if isinstance(state, Off) else None

    async def view(self, viewer: Principal) -> SwitchNow:
        """The switch, and the request to turn it off that waits, if one does. A request that
        ended after 24 hours is not shown; the next change to the switch closes it."""
        async with self._db.transaction("orchestration") as uow:
            return await self._now(uow, viewer)

    async def turn_off(
        self, person: Principal, confirmed: bool
    ) -> SwitchNow | OnlyAnAdmin | NotConfirmed | AlreadyAsked:
        """Asks a second Admin to confirm turning approval off. Nothing changes until one does."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(LOCK_PEOPLE)
            if not await self._admin_now(uow, person.user_id):
                return OnlyAnAdmin()
            if not confirmed:
                return NotConfirmed()
            if isinstance(await self._read(uow), Off):
                return await self._now(uow, person)
            waiting = await _waiting_one(uow, lock=True)
            if waiting is not None and waiting.ended(uow.now):
                await _end(uow, waiting)
            elif waiting is not None and waiting.asked_by == person.user_id:
                return await self._now(uow, person)
            elif waiting is not None:
                return AlreadyAsked()
            change = {"on": False}
            asked = await _history.ask(
                uow,
                Confirmation(
                    id=ConfirmationId(new_id("cfm")),
                    kind=ConfirmationKind.APPROVAL_OFF,
                    about=None,
                    change=change,
                    digest=digest_of(
                        ConfirmationKind.APPROVAL_OFF, None, person.user_id, uow.now, change
                    ),
                    asked_by=person.user_id,
                    asked_at=uow.now,
                ),
            )
            await _history.record_change(
                uow,
                "approval",
                person.user_id,
                f"{person.display} asked to turn approval off. Another Admin must confirm "
                "within 24 hours.",
                confirmation_id=asked.id,
                changed_by_real=real_of(person),
            )
            return await self._now(uow, person)

    async def turn_on(self, person: Principal) -> SwitchNow | OnlyAnAdmin:
        """Turns approval on at once, and ends a request to turn it off, if one waits."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(LOCK_PEOPLE)
            if not await self._admin_now(uow, person.user_id):
                return OnlyAnAdmin()
            waiting = await _waiting_one(uow, lock=True)
            if waiting is not None and waiting.ended(uow.now):
                await _end(uow, waiting)
            elif waiting is not None:
                asker = await _display(uow, waiting.asked_by)
                await _history.close(uow, waiting.id, person.user_id)
                await _history.record_change(
                    uow,
                    "approval",
                    person.user_id,
                    f"{person.display} kept approval on, so {asker}’s request to turn it off "
                    "ended.",
                    confirmation_id=waiting.id,
                    changed_by_real=real_of(person),
                )
            await self._set_on(uow, person)
            return await self._now(uow, person)

    async def decide(
        self, person: Principal, confirmation_id: str, confirm: bool, digest: str
    ) -> Confirmation | DecideRefused | NothingWaiting:
        """A second Admin's decision on a request to turn approval off. Confirming it turns
        approval off, and the switch then names the asker and the Admin who confirmed."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(LOCK_PEOPLE)
            waiting = await _history.load(uow, confirmation_id, lock=True)
            if waiting is None or waiting.kind is not ConfirmationKind.APPROVAL_OFF:
                return NothingWaiting()
            roles = await self._people.roles_now(uow, person.user_id)
            fresh = replace(person, roles=roles or frozenset())
            decision = ConfirmationDecision.CONFIRMED if confirm else ConfirmationDecision.NOT_NOW
            decided = decide(
                waiting,
                fresh,
                decision,
                digest,
                uow.now,
                asker_is_admin=await self._admin_now(uow, waiting.asked_by),
            )
            if isinstance(decided, DecideRefused):
                if decided.reason is DecideRefusal.ENDED:
                    await _end(uow, waiting)
                return decided
            if not await _history.record_decision(uow, decided):
                return DecideRefused(DecideRefusal.ALREADY_DECIDED)
            asker = await _display(uow, waiting.asked_by)
            if confirm:
                await self._set_off(uow, waiting.asked_by, person.user_id)
                summary = (
                    f"{person.display} confirmed turning approval off, as {asker} asked. "
                    "Deploy to live no longer waits for an Approver."
                )
            else:
                summary = (
                    f"{person.display} said not now to turning approval off, as {asker} asked."
                )
            await _history.record_change(
                uow,
                "approval",
                waiting.asked_by,
                summary,
                confirmed_by=person.user_id,
                confirmation_id=waiting.id,
                changed_by_real=await _history.asked_real(uow, waiting),
                confirmed_by_real=real_of(person),
            )
            return decided

    async def _admin_now(self, uow: UnitOfWork, person: UserId) -> bool:
        """The role as it is now, held until the change commits, so a role taken away a moment
        ago counts (ADR 0029)."""
        roles = await self._people.roles_now(uow, person)
        return roles is not None and may_change_settings(roles)

    async def _set_on(self, uow: UnitOfWork, person: Principal) -> None:
        """Logs a flip only when the switch changes, so a repeat changes nothing."""
        if not await self._is_on_for_update(uow):
            await uow.conn.execute(
                "UPDATE orchestration.approval_switch "
                "SET is_on = true, changed_by = %s, changed_at = %s, confirmed_by = NULL",
                (person.user_id, uow.now),
            )
            await _history.record_change(
                uow,
                "approval",
                person.user_id,
                f"{person.display} turned approval on.",
                changed_by_real=real_of(person),
            )

    async def _set_off(self, uow: UnitOfWork, asker: UserId, confirmer: UserId) -> None:
        if await self._is_on_for_update(uow):
            await uow.conn.execute(
                "UPDATE orchestration.approval_switch "
                "SET is_on = false, changed_by = %s, changed_at = %s, confirmed_by = %s",
                (asker, uow.now, confirmer),
            )

    async def _is_on_for_update(self, uow: UnitOfWork) -> bool:
        await uow.conn.execute(ENSURE_ROW)
        row = await (
            await uow.conn.execute("SELECT is_on FROM orchestration.approval_switch FOR UPDATE")
        ).fetchone()
        assert row is not None
        return bool(row["is_on"])

    async def _now(self, uow: UnitOfWork, viewer: Principal) -> SwitchNow:
        state = await self._read(uow)
        waiting = await _waiting_one(uow)
        if waiting is None or waiting.ended(uow.now):
            return SwitchNow(state, None)
        reason = why_not(
            waiting,
            viewer,
            uow.now,
            asker_is_admin=await self._admin_now(uow, waiting.asked_by),
        )
        return SwitchNow(state, OffRequest(waiting, await _display(uow, waiting.asked_by), reason))

    async def _read(self, uow: UnitOfWork) -> SwitchState:
        return _state(await (await uow.conn.execute(READ)).fetchone())
