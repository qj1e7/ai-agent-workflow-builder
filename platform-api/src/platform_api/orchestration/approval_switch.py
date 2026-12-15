"""The approval switch (ADR 0061, section 2): whether Deploy to live waits for an Approver. On by
default. Only an Approver flips it, alone, and turning it off needs a confirm first. Each flip is
a row of the settings history, so the history is the switch's log."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from platform_api.db import Database, UnitOfWork
from platform_api.orchestration.confirmations import ConfirmationStore
from platform_api.orchestration.service import RolesNow
from platform_api.shared import Principal, Role, UserId, real_of


@dataclass(frozen=True)
class Flip:
    by: UserId
    by_name: str
    at: datetime


@dataclass(frozen=True)
class On:
    last: Flip | None
    """None while it is on as the platform was set up."""


@dataclass(frozen=True)
class Off:
    last: Flip


type SwitchState = On | Off


@dataclass(frozen=True)
class OnlyAnApprover:
    message: str = "Only an Approver can change this."


@dataclass(frozen=True)
class NotConfirmed:
    message: str = "Turning approval off needs a confirm first. Nothing changed."


ENSURE_ROW: Final = (
    "INSERT INTO orchestration.approval_switch (id, is_on) VALUES (true, true) "
    "ON CONFLICT (id) DO NOTHING"
)
READ: Final = (
    "SELECT s.is_on, s.changed_by, s.changed_at, p.display "
    "FROM orchestration.approval_switch s "
    "LEFT JOIN orchestration.people p ON p.id = s.changed_by"
)

_history = ConfirmationStore()


def _state(row: dict[str, Any] | None) -> SwitchState:
    """A missing row reads as on, the safe side."""
    if row is None:
        return On(None)
    last = None
    if row["changed_by"] is not None:
        by = UserId(row["changed_by"])
        last = Flip(by, row["display"] or by, row["changed_at"])
    if row["is_on"]:
        return On(last)
    assert last is not None, "approval_switch_off_names_who"
    return Off(last)


class ApprovalSwitch:
    def __init__(self, db: Database, people: RolesNow) -> None:
        self._db = db
        self._people = people

    async def state(self) -> SwitchState:
        async with self._db.transaction("orchestration") as uow:
            return await self._read(uow)

    async def turned_off(self) -> Flip | None:
        """Who turned it off and when, while it is off."""
        state = await self.state()
        return state.last if isinstance(state, Off) else None

    async def turn_off(
        self, person: Principal, confirmed: bool
    ) -> SwitchState | OnlyAnApprover | NotConfirmed:
        async with self._db.transaction("orchestration") as uow:
            if not await self._approver_now(uow, person):
                return OnlyAnApprover()
            if not confirmed:
                return NotConfirmed()
            return await self._set(uow, person, on=False)

    async def turn_on(self, person: Principal) -> SwitchState | OnlyAnApprover:
        async with self._db.transaction("orchestration") as uow:
            if not await self._approver_now(uow, person):
                return OnlyAnApprover()
            return await self._set(uow, person, on=True)

    async def _approver_now(self, uow: UnitOfWork, person: Principal) -> bool:
        """The role as it is now, held until the flip commits, so a role taken away a moment ago
        counts (ADR 0029)."""
        roles = await self._people.roles_now(uow, person.user_id)
        return roles is not None and Role.APPROVER in roles

    async def _set(self, uow: UnitOfWork, person: Principal, on: bool) -> SwitchState:
        """Logs a flip only when the switch changes, so a repeat changes nothing."""
        await uow.conn.execute(ENSURE_ROW)
        row = await (
            await uow.conn.execute("SELECT is_on FROM orchestration.approval_switch FOR UPDATE")
        ).fetchone()
        assert row is not None
        if row["is_on"] != on:
            await uow.conn.execute(
                "UPDATE orchestration.approval_switch "
                "SET is_on = %s, changed_by = %s, changed_at = %s",
                (on, person.user_id, uow.now),
            )
            summary = f"{person.display} turned approval {'on' if on else 'off'}."
            await _history.record_change(
                uow, "approval", person.user_id, summary, changed_by_real=real_of(person)
            )
        return await self._read(uow)

    async def _read(self, uow: UnitOfWork) -> SwitchState:
        return _state(await (await uow.conn.execute(READ)).fetchone())
