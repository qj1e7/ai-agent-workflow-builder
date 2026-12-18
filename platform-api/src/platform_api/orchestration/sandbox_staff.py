"""Operators' accounts in the sandbox n8n (ADR 0058, decision 3 and point 7). People edit in the
sandbox n8n, never in the platform's, so this is what Settings shows of n8n where a sandbox is.

The People list still decides who may: an Operator with n8n access, who is no Approver. Their
account is made through the simulation gateway's account route when they need it, which is when
they look at their n8n access, keyed by their email so asking again is harmless. The gateway
answers n8n's password link while the account waits for its password. It is sealed at rest,
shown only to its person at the sandbox editor's address, and dropped once the account is ready.
It is never logged.

The sandbox n8n's database is in memory, so a ready account is asked again after a minute, and
one waiting for its password on every look. An account whose person may no longer hold one is
ended through the gateway by the settle loop. Nothing here reaches the platform's n8n.

Where there is no sandbox, as on Azure today, nothing is asked and the words say so (decision 6).

Edit in n8n on a draft asks `editing` first: the person's ready account, or why they can't edit
there now, in the same words Settings shows.
"""

import asyncio
import contextlib
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

from platform_api.db import Database
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.simulation_driver import NoSandboxAccount, SandboxDidntAnswer
from platform_api.orchestration.simulation_gateway import AccountOut
from platform_api.shared import UserId

log = logging.getLogger(__name__)

ASK_AGAIN_AFTER: Final = timedelta(minutes=1)
OTHERS_WAIT: Final = timedelta(seconds=2)
"""How long the People list waits for the gateway to answer for other people's accounts."""
SETTLE_EVERY: Final = timedelta(seconds=15)

NO_ACCESS: Final = "Only people with n8n access can open n8n. An Admin can add it in Settings."
APPROVERS_NO_ACCESS: Final = (
    "Approvers can’t have n8n access. An Operator with n8n access can open it."
)
NO_SANDBOX: Final = "Editing in n8n isn’t available here."
SET_PASSWORD: Final = (
    "Set your password for n8n first. The link is on your row in Settings, People."
)
NOT_MADE: Final = "n8n made no account for you. Try again in a minute."
DIDNT_ANSWER: Final = "n8n didn’t answer. Try again in a minute."


def set_password_of(name: str) -> str:
    """SET_PASSWORD while an Admin acts as `name`: n8n's sign-in stays theirs (ADR 0069, section
    5), so the link shows only to them."""
    return (
        f"{name} hasn’t set a password for n8n yet. Only {name} sees the link, on their own row in "
        "Settings, People."
    )


def no_access_words(approver: bool) -> str:
    """No one can add n8n access for an Approver, so they are told who can open it instead."""
    return APPROVERS_NO_ACCESS if approver else NO_ACCESS


def at_editor(link: str, editor_url: str) -> str:
    """n8n's password link at the address people open n8n from. n8n builds the link from its own
    address, which a browser outside the platform's network can't reach. n8n's path goes under
    the editor address's path unless it already starts with it, and the query, which holds the
    token, stays exactly as n8n gave it."""
    n8n, editor = urlsplit(link), urlsplit(editor_url)
    prefix = editor.path.rstrip("/")
    path = n8n.path if n8n.path.startswith(f"{prefix}/") else f"{prefix}{n8n.path}"
    return urlunsplit((editor.scheme, editor.netloc, path, n8n.query, n8n.fragment))


type AccountState = Literal["none", "invited", "ready"]


@dataclass(frozen=True)
class MyN8n:
    """What a person's own Settings page shows about n8n."""

    access: bool
    account: AccountState
    set_password_url: str | None = field(repr=False)
    can_open: bool
    why_not: str | None
    editor_url: str | None


@dataclass(frozen=True)
class NoN8nAccess:
    words: str = NO_ACCESS


@dataclass(frozen=True)
class StaffClosed:
    words: str


@dataclass(frozen=True)
class NotYet:
    words: str


@dataclass(frozen=True)
class CanEdit:
    """The person may edit in the sandbox n8n now, where they sign in with this email."""

    person: UserId
    email: str


@dataclass(frozen=True)
class SandboxDown:
    words: str = DIDNT_ANSWER


type SandboxEditing = NoN8nAccess | StaffClosed | NotYet | SandboxDown | CanEdit
"""Whether a person may edit in the sandbox n8n now, and the words when not: 403 without access,
409 where there is no sandbox or their account isn't ready, 503 when the sandbox didn't answer."""


class SandboxGateway(Protocol):
    """The gateway's account routes, as SimulationClient signs them."""

    async def sandbox_account(
        self, email: str
    ) -> AccountOut | NoSandboxAccount | SandboxDidntAnswer: ...

    async def end_sandbox_account(self, email: str) -> SandboxDidntAnswer | None: ...


@dataclass(frozen=True)
class _Person:
    id: UserId
    email: str
    access: bool
    on_list: bool
    operator: bool
    approver: bool

    @property
    def may_hold(self) -> bool:
        return self.access and self.on_list and self.operator and not self.approver


@dataclass(frozen=True)
class _Kept:
    email: str
    n8n_user_id: str
    sealed_link: str | None
    checked_at: datetime


_PERSON = (
    "SELECT id, email, n8n_access, removed_at IS NULL AS on_list, is_operator, is_approver"
    " FROM orchestration.people WHERE id = %s"
)


def _state(kept: _Kept | str) -> AccountState:
    if isinstance(kept, str):
        return "none"
    return "ready" if kept.sealed_link is None else "invited"


def _person(row: Mapping[str, Any]) -> _Person:
    return _Person(
        UserId(row["id"]),
        row["email"],
        row["n8n_access"],
        row["on_list"],
        row["is_operator"],
        row["is_approver"],
    )


class SandboxStaff:
    def __init__(
        self,
        db: Database,
        gateway: SandboxGateway | None,
        box: KeyBox | None,
        editor_url: str | None,
    ) -> None:
        self._db = db
        self._gateway = gateway
        self._box = box
        self.editor_url = None if editor_url is None else editor_url.rstrip("/")
        self._nudged = asyncio.Event()

    @property
    def offered(self) -> bool:
        """A sandbox n8n is linked, its editor has an address people open, and links can be
        sealed."""
        return None not in (self._gateway, self._box, self.editor_url)

    def nudge(self) -> None:
        """Someone's access changed, or the platform is stopping, so the next settle comes now."""
        self._nudged.set()

    async def mine(self, person: UserId) -> MyN8n:
        row = await self._person(person)
        if row is None or not row.may_hold:
            words = no_access_words(row is not None and row.approver)
            return MyN8n(False, "none", None, False, words, None)
        if not self.offered:
            return MyN8n(True, "none", None, False, NO_SANDBOX, None)
        kept = await self._account(row)
        if isinstance(kept, str):
            return MyN8n(True, "none", None, False, kept, None)
        if kept.sealed_link is None:
            return MyN8n(True, "ready", None, True, None, self.editor_url)
        assert self._box is not None and self.editor_url is not None
        opened = self._box.open(kept.sealed_link)
        link = None if opened is None else at_editor(opened, self.editor_url)
        return MyN8n(True, "invited", link, False, SET_PASSWORD, None)

    async def accounts(self, viewer: UserId | None = None) -> dict[UserId, AccountState]:
        """The People list's view: each account of a person who may hold one, read as `mine`
        reads it, so a row never says more than the sandbox n8n holds now. The viewer's own row
        comes first and waits as long as their own line does, since the page asks for both at
        once. The other rows wait for the gateway at most OTHERS_WAIT, and a row it didn't answer
        for claims no account."""
        if not self.offered:
            return {}
        said: dict[UserId, AccountState] = {}
        if viewer is not None and (row := await self._person(viewer)) is not None and row.may_hold:
            said[viewer] = _state(await self._account(row))
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT p.id, p.email, p.n8n_access, p.removed_at IS NULL AS on_list,"
                    " p.is_operator, p.is_approver FROM orchestration.sandbox_accounts a"
                    " JOIN orchestration.people p ON p.id = a.person_id"
                )
            ).fetchall()
        others = [p for p in map(_person, rows) if p.may_hold and p.id != viewer]
        asked: dict[UserId, asyncio.Task[_Kept | str]] = {}
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(OTHERS_WAIT.total_seconds()), asyncio.TaskGroup() as group:
                for person in others:
                    asked[person.id] = group.create_task(self._account(person))
        said.update(
            (person, _state(task.result()))
            for person, task in asked.items()
            if task.done() and not task.cancelled()
        )
        return said

    async def may_edit(self, person: UserId) -> bool:
        """Whether the People list lets the person edit in the sandbox n8n, which is linked. It
        asks nothing of the gateway, so a card can say it on every read."""
        if not self.offered:
            return False
        row = await self._person(person)
        return row is not None and row.may_hold

    async def editing(self, person: UserId) -> SandboxEditing:
        """The person's account, ready for them to edit in, or why they can't now."""
        row = await self._person(person)
        if row is None or not row.may_hold:
            return NoN8nAccess(no_access_words(row is not None and row.approver))
        if not self.offered:
            return StaffClosed(NO_SANDBOX)
        kept = await self._account(row)
        if kept == DIDNT_ANSWER:
            return SandboxDown()
        if isinstance(kept, str):
            return NotYet(kept)
        if kept.sealed_link is not None:
            return NotYet(SET_PASSWORD)
        return CanEdit(row.id, kept.email)

    async def login_of(self, person: UserId) -> str | None:
        """The email the person signs in to the sandbox n8n with, as the gateway last answered.
        None without access, a sandbox or an account."""
        row = await self._person(person)
        if row is None or not row.may_hold or not self.offered:
            return None
        kept = await self._kept(person)
        return None if kept is None else kept.email

    async def settle(self) -> list[UserId]:
        """Ends the sandbox account of each person who may no longer hold one. One the gateway
        can't end now stays on record, so the next settle tries again."""
        if self._gateway is None:
            return []
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT a.person_id, a.email, p.id, p.email AS person_email, p.n8n_access,"
                    " p.removed_at IS NULL AS on_list, p.is_operator, p.is_approver"
                    " FROM orchestration.sandbox_accounts a"
                    " JOIN orchestration.people p ON p.id = a.person_id ORDER BY a.person_id"
                )
            ).fetchall()
        ended: list[UserId] = []
        for row in rows:
            person = _person({**row, "email": row["person_email"]})
            if person.may_hold:
                continue
            if await self._gateway.end_sandbox_account(row["email"]) is not None:
                log.warning("the gateway did not end the sandbox account of %s", person.id)
                continue
            await self._forget(person.id)
            log.info("ended the sandbox account of %s", person.id)
            ended.append(person.id)
        return ended

    async def settle_forever(self, stop: asyncio.Event, every: timedelta = SETTLE_EVERY) -> None:
        while not stop.is_set():
            self._nudged.clear()
            try:
                await self.settle()
            except Exception:
                log.exception("the sandbox accounts could not be settled")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._nudged.wait(), every.total_seconds())

    async def _account(self, row: _Person) -> _Kept | str:
        """The person's account, ready as the gateway answered it within the last minute, else
        asked again. An account waiting for its password is always asked again, since the person
        sets it in n8n and only the sandbox knows when. Words when there is none to show."""
        assert self._gateway is not None and self._box is not None
        kept = await self._kept(row.id)
        login = row.email.strip().lower()
        if kept is not None and kept.email != login:
            # Their email changed on the People list, so the account under the old one goes first.
            # Until the gateway ends it, the row stays, so no new account is made beside it.
            if await self._gateway.end_sandbox_account(kept.email) is not None:
                return DIDNT_ANSWER
            await self._forget(row.id)
            kept = None
        if (
            kept is not None
            and kept.sealed_link is None
            and self._db.clock() - kept.checked_at < ASK_AGAIN_AFTER
        ):
            return kept
        answer = await self._gateway.sandbox_account(login)
        match answer:
            case NoSandboxAccount():
                await self._forget(row.id)
                return NOT_MADE
            case SandboxDidntAnswer():
                return DIDNT_ANSWER
            case AccountOut(state="invited", set_password_url=None):
                # Without its link the person couldn't set a password, so it isn't shown as ready.
                log.warning("the gateway answered an invited sandbox account with no link")
                return DIDNT_ANSWER
            case AccountOut():
                link = answer.set_password_url if answer.state == "invited" else None
                return await self._keep(row.id, answer, link)

    async def _keep(self, person: UserId, answer: AccountOut, link: str | None) -> _Kept:
        assert self._box is not None
        sealed = None if link is None else self._box.seal(link)
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.sandbox_accounts (person_id, email, n8n_user_id,"
                " sealed_link, checked_at) VALUES (%s, %s, %s, %s, %s)"
                " ON CONFLICT (person_id) DO UPDATE SET email = EXCLUDED.email,"
                " n8n_user_id = EXCLUDED.n8n_user_id, sealed_link = EXCLUDED.sealed_link,"
                " checked_at = EXCLUDED.checked_at",
                (person, answer.email, answer.n8n_user_id, sealed, uow.now),
            )
            now = uow.now
        return _Kept(answer.email, answer.n8n_user_id, sealed, now)

    async def _forget(self, person: UserId) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "DELETE FROM orchestration.sandbox_accounts WHERE person_id = %s", (person,)
            )

    async def _kept(self, person: UserId) -> _Kept | None:
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT email, n8n_user_id, sealed_link, checked_at"
                    " FROM orchestration.sandbox_accounts WHERE person_id = %s",
                    (person,),
                )
            ).fetchone()
        if row is None:
            return None
        return _Kept(row["email"], row["n8n_user_id"], row["sealed_link"], row["checked_at"])

    async def _person(self, person: UserId) -> _Person | None:
        async with self._db.connection("orchestration") as conn:
            row = await (await conn.execute(_PERSON, (person,))).fetchone()
        return None if row is None else _person(row)
