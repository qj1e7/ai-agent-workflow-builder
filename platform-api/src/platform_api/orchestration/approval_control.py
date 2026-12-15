"""The approval control (ADR 0070, section 1): how many Approvers Deploy to live waits for. Always
ask, the default, Ask by risk, or Off. An Admin chooses. Moving to Always ask happens at once.
Moving to Ask by risk or Off waits until a second Admin, never the asker, confirms, from Off to Ask
by risk too. That request ends after 24 hours, when its asker stops being an Admin, or when anyone
moves to Always ask. Each change is a row of the settings history, so the history is the control's
log."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Literal, assert_never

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

type ApprovalChoice = Literal["always_ask", "ask_by_risk", "off"]
type Lower = Literal["ask_by_risk", "off"]
"""A choice that can let a version go live without an Approver, so it takes two Admins."""

CHOICE_NAMES: Final[dict[ApprovalChoice, str]] = {
    "always_ask": "Always ask",
    "ask_by_risk": "Ask by risk",
    "off": "Off",
}
TO_WORDS: Final[dict[Lower, str]] = {
    "ask_by_risk": "move to Ask by risk",
    "off": "turn approval off",
}
"""What a request asks for, in words that follow "asked to" and "request to"."""
MOVING_WORDS: Final[dict[Lower, str]] = {
    "ask_by_risk": "moving to Ask by risk",
    "off": "turning approval off",
}
THEN_WORDS: Final[dict[Lower, str]] = {
    "ask_by_risk": "A workflow that only reads and reports no longer waits for an Approver.",
    "off": "Deploy to live no longer waits for an Approver.",
}


@dataclass(frozen=True)
class Flip:
    by: UserId
    by_name: str
    at: datetime
    confirmed_by: UserId | None = None
    """The second Admin who confirmed a lower choice. None for moving to Always ask."""
    confirmed_by_name: str | None = None


@dataclass(frozen=True)
class AlwaysAsk:
    last: Flip | None
    """None while it is as the platform was set up."""


@dataclass(frozen=True)
class AskByRisk:
    last: Flip


@dataclass(frozen=True)
class Off:
    last: Flip


type ControlState = AlwaysAsk | AskByRisk | Off


def choice_of(state: ControlState) -> ApprovalChoice:
    match state:
        case AlwaysAsk():
            return "always_ask"
        case AskByRisk():
            return "ask_by_risk"
        case Off():
            return "off"
        case _:
            assert_never(state)


@dataclass(frozen=True)
class LowerRequest:
    """A request for a lower choice, waiting for a second Admin."""

    confirmation: Confirmation
    to: Lower
    asked_by_name: str
    why_not: DecideRefusal | None
    """Why the viewer may not decide it, or None when they may."""


@dataclass(frozen=True)
class ControlNow:
    state: ControlState
    waiting: LowerRequest | None


@dataclass(frozen=True)
class OnlyAnAdmin:
    message: str = "Only an Admin can change Settings."


@dataclass(frozen=True)
class NotConfirmed:
    to: Lower

    @property
    def message(self) -> str:
        return f"Asking to {TO_WORDS[self.to]} needs a confirm first. Nothing changed."


@dataclass(frozen=True)
class AlreadyAsked:
    """Another request waits: someone else's, or the same person's for the other choice."""

    to: Lower

    @property
    def message(self) -> str:
        return (
            f"A request to {TO_WORDS[self.to]} already waits for a second Admin. Confirm it, or "
            "use Always ask."
        )


@dataclass(frozen=True)
class NothingWaiting:
    pass


ENSURE_ROW: Final = (
    "INSERT INTO orchestration.approval_control (id, choice) VALUES (true, 'always_ask') "
    "ON CONFLICT (id) DO NOTHING"
)
READ: Final = (
    "SELECT s.choice, s.changed_by, s.changed_at, s.confirmed_by, p.display, "
    "c.display AS confirmed_by_display "
    "FROM orchestration.approval_control s "
    "LEFT JOIN orchestration.people p ON p.id = s.changed_by "
    "LEFT JOIN orchestration.people c ON c.id = s.confirmed_by"
)
ENDED_WORDS: Final = "because nobody confirmed it within 24 hours"

_history = ConfirmationStore()


def _state(row: dict[str, Any] | None) -> ControlState:
    """A missing row reads as Always ask, the safe side."""
    if row is None:
        return AlwaysAsk(None)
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
    choice: ApprovalChoice = row["choice"]
    if choice == "always_ask":
        return AlwaysAsk(last)
    assert last is not None, "approval_control_lower_names_two"
    return AskByRisk(last) if choice == "ask_by_risk" else Off(last)


def lower_of(confirmation: Confirmation) -> Lower:
    """The choice a request asks for, as its change keeps it."""
    to = confirmation.change["choice"]
    if to not in TO_WORDS:
        raise ValueError(f"confirmation {confirmation.id} asks for no choice the control has")
    return to


async def _display(uow: UnitOfWork, person: UserId) -> str:
    row = await (
        await uow.conn.execute("SELECT display FROM orchestration.people WHERE id = %s", (person,))
    ).fetchone()
    return person if row is None else str(row["display"])


async def _waiting_one(uow: UnitOfWork, lock: bool = False) -> Confirmation | None:
    return await _history.open_one(uow, ConfirmationKind.APPROVAL, None, lock=lock)


async def close_choice_asked_by(
    uow: UnitOfWork,
    asker: UserId,
    asker_name: str,
    closed_by: UserId,
    closed_by_real: UserId | None,
    why: str,
) -> None:
    """Closes the waiting request for a lower choice if the asker made it, when the asker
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
        f"{asker_name}’s request to {TO_WORDS[lower_of(waiting)]} was closed, because "
        f"{asker_name} {why}.",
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
        f"{asker}’s request to {TO_WORDS[lower_of(waiting)]} ended, {ENDED_WORDS}.",
        confirmation_id=waiting.id,
        changed_by_real=await _history.asked_real(uow, waiting),
    )


class ApprovalControl:
    def __init__(self, db: Database, people: RolesNow) -> None:
        self._db = db
        self._people = people

    async def state(self) -> ControlState:
        async with self._db.transaction("orchestration") as uow:
            return await self._read(uow)

    async def turned_off(self) -> Flip | None:
        """Who turned approval off, who confirmed it and when, while it is off."""
        state = await self.state()
        return state.last if isinstance(state, Off) else None

    async def view(self, viewer: Principal) -> ControlNow:
        """The choice in use, and the request for a lower one that waits, if one does. A request
        that ended after 24 hours is not shown; the next change to the control closes it."""
        async with self._db.transaction("orchestration") as uow:
            return await self._now(uow, viewer)

    async def ask_for(
        self, person: Principal, to: Lower, confirmed: bool
    ) -> ControlNow | OnlyAnAdmin | NotConfirmed | AlreadyAsked:
        """Asks a second Admin to confirm a lower choice. Nothing changes until one does."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(LOCK_PEOPLE)
            if not await self._admin_now(uow, person.user_id):
                return OnlyAnAdmin()
            if not confirmed:
                return NotConfirmed(to)
            if choice_of(await self._read(uow)) == to:
                return await self._now(uow, person)
            waiting = await _waiting_one(uow, lock=True)
            if waiting is not None and waiting.ended(uow.now):
                await _end(uow, waiting)
            elif waiting is not None:
                if waiting.asked_by == person.user_id and lower_of(waiting) == to:
                    return await self._now(uow, person)
                return AlreadyAsked(lower_of(waiting))
            change = {"choice": to}
            asked = await _history.ask(
                uow,
                Confirmation(
                    id=ConfirmationId(new_id("cfm")),
                    kind=ConfirmationKind.APPROVAL,
                    about=None,
                    change=change,
                    digest=digest_of(
                        ConfirmationKind.APPROVAL, None, person.user_id, uow.now, change
                    ),
                    asked_by=person.user_id,
                    asked_at=uow.now,
                ),
            )
            await _history.record_change(
                uow,
                "approval",
                person.user_id,
                f"{person.display} asked to {TO_WORDS[to]}. Another Admin must confirm within "
                "24 hours.",
                confirmation_id=asked.id,
                changed_by_real=real_of(person),
            )
            return await self._now(uow, person)

    async def always_ask(self, person: Principal) -> ControlNow | OnlyAnAdmin:
        """Moves to Always ask at once, and ends a request for a lower choice, if one waits."""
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
                    f"{asker}’s request to {TO_WORDS[lower_of(waiting)]} ended, because "
                    f"{person.display} chose Always ask.",
                    confirmation_id=waiting.id,
                    changed_by_real=real_of(person),
                )
            # Logged only when the choice changes, so a repeat changes nothing.
            if await self._choice_for_update(uow) != "always_ask":
                await self._set(uow, "always_ask", person.user_id, None)
                await _history.record_change(
                    uow,
                    "approval",
                    person.user_id,
                    f"{person.display} moved to Always ask.",
                    changed_by_real=real_of(person),
                )
            return await self._now(uow, person)

    async def decide(
        self, person: Principal, confirmation_id: str, confirm: bool, digest: str
    ) -> Confirmation | DecideRefused | NothingWaiting:
        """A second Admin's decision on a request for a lower choice. Confirming it puts the
        choice in use, which then names the asker and the Admin who confirmed."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(LOCK_PEOPLE)
            waiting = await _history.load(uow, confirmation_id, lock=True)
            if waiting is None or waiting.kind is not ConfirmationKind.APPROVAL:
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
            to = lower_of(waiting)
            if confirm:
                await self._choice_for_update(uow)
                await self._set(uow, to, waiting.asked_by, person.user_id)
                summary = (
                    f"{person.display} confirmed {MOVING_WORDS[to]}, as {asker} asked. "
                    f"{THEN_WORDS[to]}"
                )
            else:
                summary = f"{person.display} said not now to {MOVING_WORDS[to]}, as {asker} asked."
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

    async def _set(
        self, uow: UnitOfWork, choice: ApprovalChoice, by: UserId, confirmed_by: UserId | None
    ) -> None:
        await uow.conn.execute(
            "UPDATE orchestration.approval_control "
            "SET choice = %s, changed_by = %s, changed_at = %s, confirmed_by = %s",
            (choice, by, uow.now, confirmed_by),
        )

    async def _choice_for_update(self, uow: UnitOfWork) -> ApprovalChoice:
        await uow.conn.execute(ENSURE_ROW)
        row = await (
            await uow.conn.execute("SELECT choice FROM orchestration.approval_control FOR UPDATE")
        ).fetchone()
        assert row is not None
        return row["choice"]

    async def _now(self, uow: UnitOfWork, viewer: Principal) -> ControlNow:
        state = await self._read(uow)
        waiting = await _waiting_one(uow)
        if waiting is None or waiting.ended(uow.now):
            return ControlNow(state, None)
        reason = why_not(
            waiting,
            viewer,
            uow.now,
            asker_is_admin=await self._admin_now(uow, waiting.asked_by),
        )
        asker = await _display(uow, waiting.asked_by)
        return ControlNow(state, LowerRequest(waiting, lower_of(waiting), asker, reason))

    async def _read(self, uow: UnitOfWork) -> ControlState:
        return _state(await (await uow.conn.execute(READ)).fetchone())
