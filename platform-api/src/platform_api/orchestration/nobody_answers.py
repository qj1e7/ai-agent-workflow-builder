"""What an Admin sets for a request nobody answers (ADR 0076, sections 2 and 7): when the first
reminder goes, and which Approvers are its backups. One Admin changes either at once, as neither
gives anyone a new power. Each change is a line of the settings history, and the other Admins are
told in Needs you until they put it away. Nothing here is read by the gate."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Final

from platform_api.db import Database, UnitOfWork
from platform_api.orchestration.confirmations import ConfirmationStore
from platform_api.orchestration.people import Person, on_list
from platform_api.orchestration.people_store import PeopleStore
from platform_api.orchestration.reminders import WAITS, RemindAfter, remind_after_now
from platform_api.shared import Principal, UserId, may_change_settings, real_of
from platform_api.wire import ApproverRef

ONLY_AN_ADMIN: Final = "Only an Admin can change Settings."
NOT_AN_APPROVER: Final = "Only an Approver can be a backup."


@dataclass(frozen=True)
class NobodyAnswersNow:
    remind_after: RemindAfter
    approvers: tuple[ApproverRef, ...]
    backups: frozenset[UserId]


@dataclass(frozen=True)
class OnlyAnAdmin:
    message: str = ONLY_AN_ADMIN


@dataclass(frozen=True)
class NotAnApprover:
    message: str = NOT_AN_APPROVER


@dataclass(frozen=True)
class NotOnTheList:
    pass


@dataclass(frozen=True)
class News:
    """A change another Admin made, as Needs you tells it."""

    id: int
    at: datetime
    said: str


class NobodyAnswers:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._people = PeopleStore()
        self._history = ConfirmationStore()

    async def view(self) -> NobodyAnswersNow:
        async with self.db.transaction("orchestration") as uow:
            return await self._now(uow)

    async def set_remind_after(
        self, person: Principal, to: RemindAfter
    ) -> NobodyAnswersNow | OnlyAnAdmin:
        """Counts from the next request. One that waits keeps the wait it was sent with."""
        async with self.db.transaction("orchestration") as uow:
            people = await self._locked(uow)
            if not _admin_now(people, person):
                return OnlyAnAdmin()
            was = await remind_after_now(uow)
            if was != to:
                await uow.conn.execute(
                    "INSERT INTO orchestration.nobody_answers (remind_after) VALUES (%s)"
                    " ON CONFLICT (id) DO UPDATE SET remind_after = EXCLUDED.remind_after",
                    (to,),
                )
                said = (
                    f"{person.display} moved the first reminder to {WAITS[to].words}, from"
                    f" {WAITS[was].words}."
                )
                await self._tell(uow, people, person, said)
            return await self._now(uow)

    async def set_backup(
        self, person: Principal, approver: str, on: bool
    ) -> NobodyAnswersNow | OnlyAnAdmin | NotAnApprover | NotOnTheList:
        """Counts from the next message of any request."""
        async with self.db.transaction("orchestration") as uow:
            people = await self._locked(uow)
            if not _admin_now(people, person):
                return OnlyAnAdmin()
            about = next((p for p in people if p.id == approver), None)
            if about is None:
                return NotOnTheList()
            if not about.is_approver:
                return NotAnApprover()
            if about.is_backup != on:
                await self._people.save(uow, replace(about, is_backup=on))
                said = (
                    f"{person.display} made {about.display} a backup Approver."
                    if on
                    else f"{person.display} took {about.display} off the backup Approvers."
                )
                await self._tell(uow, people, person, said)
            return await self._now(uow)

    async def news(self, viewer: Principal) -> list[News]:
        """What this Admin has not put away, the newest first. Empty for anyone else."""
        if not may_change_settings(viewer.roles):
            return []
        async with self.db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT c.id, c.changed_at, c.summary, p.display, r.display AS really"
                    " FROM orchestration.admin_news n"
                    " JOIN orchestration.settings_changes c ON c.id = n.change_id"
                    " LEFT JOIN orchestration.people p ON p.id = c.changed_by"
                    " LEFT JOIN orchestration.people r ON r.id = c.changed_by_real"
                    " WHERE n.admin = %s AND n.put_away_at IS NULL ORDER BY c.id DESC",
                    (viewer.user_id,),
                )
            ).fetchall()
        return [
            News(
                row["id"],
                row["changed_at"],
                row["summary"]
                if row["really"] is None
                else f"{row['summary']} {row['really']} was acting as {row['display']}.",
            )
            for row in rows
        ]

    async def put_away(self, change: int, viewer: Principal) -> bool:
        """False when it was never told to them. Putting it away again changes nothing."""
        async with self.db.transaction("orchestration") as uow:
            done = await uow.conn.execute(
                "UPDATE orchestration.admin_news SET"
                " put_away_by_real = CASE WHEN put_away_at IS NULL THEN %s"
                "  ELSE put_away_by_real END,"
                " put_away_at = COALESCE(put_away_at, %s)"
                " WHERE change_id = %s AND admin = %s",
                (real_of(viewer), uow.now, change, viewer.user_id),
            )
        return done.rowcount == 1

    async def _locked(self, uow: UnitOfWork) -> list[Person]:
        await self._people.lock(uow)
        return on_list(await self._people.all(uow))

    async def _tell(
        self, uow: UnitOfWork, people: list[Person], person: Principal, said: str
    ) -> None:
        """Keeps the change, and tells every Admin but the one really signed in."""
        change = await self._history.record_change(
            uow, "approval", person.user_id, said, changed_by_real=real_of(person)
        )
        made_it = real_of(person) or person.user_id
        for admin in people:
            if admin.is_admin and admin.id != made_it:
                await uow.conn.execute(
                    "INSERT INTO orchestration.admin_news (change_id, admin) VALUES (%s, %s)",
                    (change, admin.id),
                )

    async def _now(self, uow: UnitOfWork) -> NobodyAnswersNow:
        approvers = [p for p in on_list(await self._people.all(uow)) if p.is_approver]
        approvers.sort(key=lambda p: (p.display, p.id))
        return NobodyAnswersNow(
            await remind_after_now(uow),
            tuple(ApproverRef(id=p.id, display=p.display) for p in approvers),
            frozenset(p.id for p in approvers if p.is_backup),
        )


def _admin_now(people: list[Person], person: Principal) -> bool:
    """The role as the locked People list has it, so one taken away a moment ago counts."""
    return any(p.id == person.user_id and may_change_settings(p.roles) for p in people)
