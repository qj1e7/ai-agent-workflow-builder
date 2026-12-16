"""Each drafted revision's copy in the sandbox n8n (ADR 0058, decisions 1, 2, 4 and 6). platform-api
reaches the sandbox n8n only through the simulation gateway, which makes a revision's copy once for
its owner and digest (orchestration/sandbox.py). Every copy of a drafted workflow is owned by
`drafted:<drafted_id>`, so two drafted workflows with the same plan never share one.

A revision's building mark goes in the transaction that keeps it, and the gateway is asked once
that commits, in the background, so no request waits for the sandbox. The builder's revision
stays the record. It keeps the copy's id, and asks again with that id when someone reads the
drafted workflow or tries it again on practice systems, so a copy lost to a restart of the
sandbox n8n is made again, and one the gateway lost track of is taken back.

A person edits the newest revision's copy in their own space there (decision 3). While it is open
for editing, nothing here makes it again or removes it. Done first moves it back to the gateway's
own space, so what it reads is final, and moves it into their space again when it keeps nothing.
Their copy becomes the revision Done keeps: the gateway changes it in place to that revision, and
checks it is in the gateway's own space. A copy that isn't keeps a mark, and the sweep tries again
each minute. Each drafted workflow keeps one live copy, so once a revision's copy is built or
refused, every older revision's copy goes, removed by the id the builder kept, unless the newest
revision shares it.

Once a drafted workflow is set up, the platform's n8n holds the approved version, and every copy
of it goes (decision 4). Once its drafter discards it, every copy goes too. A copy that won't go
is tried again by the sweep and never holds the set-up back. Where there is no sandbox n8n, as on
Azure today, nothing is asked and the state is unavailable (decision 6).

n8n's words in a refusal could hold what a block was given, so anything shaped like a key is
hidden before they are kept, and they never go to a log."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Protocol, cast

from platform_api.builder.drafted_views import DraftedSandboxView
from platform_api.db import Connection, Database, hold_workflow, json
from platform_api.orchestration import (
    DRAFT_SECONDS,
    HIDDEN,
    KEY_SHAPE,
    CopyOwner,
    DraftCopyOut,
    HeldCopyOut,
    NoSandboxAccount,
    SandboxDidntAnswer,
    SandboxRefused,
    copy_owner,
)
from platform_api.request_cause import apart

log = logging.getLogger(__name__)

ASK_AGAIN_AFTER: Final = timedelta(minutes=1)
"""A read of the drafted workflow asks the gateway about its copy at most this often."""
BUILDING_LIMIT: Final = timedelta(seconds=2 * DRAFT_SECONDS)
"""A copy still building after this was cut off, as by a restart, and is asked for again."""
SWEEP_EVERY: Final = timedelta(minutes=1)
FINDINGS_KEPT: Final = 5
FINDING_CHARS: Final = 500
FINDINGS_SENT: Final = 3
SENT_CHARS: Final = 400
"""What of n8n's words go to the drafter, which takes at most 2000 characters of words."""
LEFT: Final = ("building", "built", "not_answered")
ENDED_NOT_LIVE: Final = ("test_failed", "failed", "declined", "withdrawn", "expired")
"""A deploy that ended and left its draft a draft (`_lived`), whose copies the sweep keeps while
its workflow is still a draft in the platform's n8n (W16h A1)."""
"""The states in which the sandbox n8n may hold a copy."""


@dataclass(frozen=True)
class CopyBuilding:
    """Asked for, with no answer yet."""

    since: datetime


@dataclass(frozen=True)
class CopyBuilt:
    """The sandbox n8n took it, and its read-back matched the revision."""

    workflow_id: str


@dataclass(frozen=True)
class CopyRefused:
    """n8n refused it, or kept something other than what was sent, so no copy is left."""

    findings: tuple[str, ...]
    """n8n's words."""
    sent_back: bool
    """n8n's words went back to the drafter once already, for this revision or an earlier one of
    the same drafted workflow, so none go back on their own again and these stay as advice."""


@dataclass(frozen=True)
class CopyNotAnswered:
    """The gateway or the sandbox n8n didn't answer. It is asked again on the next read."""

    at: datetime
    workflow_id: str | None
    """The id of a copy made before, which the gateway may still hold."""


@dataclass(frozen=True)
class CopyRemoved:
    """Its drafted workflow was set up, and the copy went."""


@dataclass(frozen=True)
class NoSandbox:
    """There is no sandbox n8n here."""


type SandboxCopy = (
    CopyBuilding | CopyBuilt | CopyRefused | CopyNotAnswered | CopyRemoved | NoSandbox
)


class Copying(Protocol):
    """The gateway's routes for a draft's copy, as SimulationClient calls them."""

    async def make_draft_copy(
        self,
        owner: CopyOwner,
        digest: str,
        version: Mapping[str, Any],
        workflow_id: str | None = None,
        *,
        adopt: bool = False,
    ) -> DraftCopyOut | SandboxRefused | SandboxDidntAnswer: ...

    async def draft_copy(
        self, owner: CopyOwner, digest: str, workflow_id: str | None = None
    ) -> HeldCopyOut | SandboxDidntAnswer | None: ...

    async def move_draft_copy(
        self, owner: CopyOwner, digest: str, email: str, workflow_id: str | None = None
    ) -> DraftCopyOut | NoSandboxAccount | SandboxDidntAnswer | None: ...

    async def return_draft_copy(
        self, owner: CopyOwner, digest: str, workflow_id: str
    ) -> SandboxDidntAnswer | None: ...

    async def remove_draft_copy(
        self, owner: CopyOwner, digest: str, workflow_id: str | None = None
    ) -> SandboxDidntAnswer | None: ...


type BackInSpace = str | SandboxRefused | NoSandboxAccount | SandboxDidntAnswer | None
"""The copy's id once it is in the person's space, or why it isn't: None when the gateway holds no
such copy for the owner."""


async def back_in_space(
    gateway: Copying, owner: CopyOwner, digest: str, held: HeldCopyOut, email: str
) -> BackInSpace:
    """Moves a copy Done took out of a person's space back into it, for them to change, unless it
    sits there already. A gateway that lost track of the copy, as after it restarted, first takes
    it back by its id as `held` read it, which changes nothing in it. One the sandbox n8n lost
    since is made again from that, and answers its new id."""
    if held.person == email.strip().lower():
        return held.workflow_id
    workflow_id = held.workflow_id
    moved = await gateway.move_draft_copy(owner, digest, email, workflow_id)
    if moved is None:
        document = held.document.model_dump(mode="json")
        taken = await gateway.make_draft_copy(owner, digest, document, workflow_id, adopt=True)
        if not isinstance(taken, DraftCopyOut):
            return taken
        workflow_id = taken.workflow_id
        moved = await gateway.move_draft_copy(owner, digest, email, workflow_id)
    return workflow_id if isinstance(moved, DraftCopyOut) else moved


def owner_of(drafted_id: str) -> CopyOwner:
    """Whose copies they are in the sandbox n8n: the drafted workflow's."""
    return copy_owner("drafted", drafted_id)


type Refusing = Callable[[str, int, tuple[str, ...]], Awaitable[None]]
"""What the drafted workflows do with a refusal: keep it, and send it back to the drafter when
it may go."""


def copy_of(row: Mapping[str, Any], sent_back: int | None) -> SandboxCopy | None:
    """A revision's copy as its row keeps it. None when it was never asked for. `sent_back` is
    the revision of its drafted workflow whose refusal went back to the drafter."""
    match row["sandbox"]:
        case None:
            return None
        case "building":
            return CopyBuilding(row["sandbox_at"])
        case "built":
            return CopyBuilt(str(row["sandbox_workflow_id"]))
        case "refused":
            number = int(row["revision"])
            findings = tuple(str(f) for f in row["sandbox_findings"] or ())
            return CopyRefused(findings, sent_back is not None and sent_back <= number)
        case "not_answered":
            return CopyNotAnswered(row["sandbox_at"], row["sandbox_workflow_id"])
        case _:
            return CopyRemoved()


def findings_of(refused: SandboxRefused) -> tuple[str, ...]:
    """n8n's words as they are kept: a few, each cut short, with anything shaped like a key
    hidden."""
    kept = [KEY_SHAPE.sub(HIDDEN, f.strip())[:FINDING_CHARS] for f in refused.findings]
    return tuple(f for f in kept if f)[:FINDINGS_KEPT] or ("n8n gave no reason.",)


def sent_back_words(findings: tuple[str, ...]) -> str:
    """The Edit the drafter gets for a revision the sandbox n8n refused (decision 1, and ADR
    0051, section 1, step 6): n8n's words, with the plan as it stands."""
    said = " ".join(_sentence(f[:SENT_CHARS]) for f in findings[:FINDINGS_SENT])
    return (
        f"n8n refused this draft. n8n said: {said} Change the plan so n8n takes it, "
        "and keep the rest as it is."
    )


def _sentence(text: str) -> str:
    return text if text.endswith((".", "!", "?")) else f"{text}."


async def record(
    conn: Connection,
    drafted_id: str,
    number: int,
    copy: SandboxCopy,
    now: datetime,
    *,
    move_back: bool = False,
) -> None:
    """Keeps where a revision's copy is. A copy's id stays after it is lost, for the gateway to
    take back, and goes once n8n refused it, as it then holds none. With `move_back`, a built
    copy a person edited still sits in their space, to go back to the gateway's own. Every other
    record clears that mark, as when the copy is opened for editing again."""
    if move_back and not isinstance(copy, CopyBuilt):
        raise ValueError("only a built copy moves back")
    state: str
    workflow_id: str | None = None
    findings: list[str] | None = None
    match copy:
        case CopyBuilt(workflow_id=workflow_id):
            state = "built"
        case CopyRefused(findings=said):
            state, findings = "refused", list(said)
        case CopyNotAnswered():
            state = "not_answered"
        case CopyRemoved():
            state = "removed"
        case CopyBuilding() | NoSandbox():
            raise ValueError("a copy is marked building as its revision is kept")
    await conn.execute(
        "UPDATE builder.drafted_revisions SET sandbox = %s, sandbox_at = %s,"
        " sandbox_workflow_id = CASE WHEN %s THEN NULL"
        " ELSE coalesce(%s::text, sandbox_workflow_id) END,"
        " sandbox_findings = %s, sandbox_move_back = %s WHERE drafted_id = %s AND revision = %s",
        (
            state,
            now,
            findings is not None,
            workflow_id,
            None if findings is None else json(findings),
            move_back,
            drafted_id,
            number,
        ),
    )


class SandboxCopies:
    def __init__(self, db: Database, gateway: Copying | None) -> None:
        self._db = db
        self._gateway = gateway
        self._refusing: Refusing | None = None
        self._asked: dict[tuple[str, int], datetime] = {}
        self._going: dict[tuple[str, int], asyncio.Task[None]] = {}
        self._removing: dict[str, asyncio.Task[None]] = {}

    def serve(self, refusing: Refusing) -> None:
        """The drafted workflows' side, bound once both are built."""
        self._refusing = refusing

    @property
    def available(self) -> bool:
        """Whether there is a sandbox n8n here."""
        return self._gateway is not None

    @property
    def building(self) -> str | None:
        """The mark a new revision is kept with: building, or none where there is no sandbox."""
        return "building" if self.available else None

    def view(self, copy: SandboxCopy | None, set_up: bool) -> DraftedSandboxView | None:
        """What the card shows of a drafted revision's copy. One never asked for is asked for
        now, unless its drafted workflow was set up before there was a sandbox."""
        if not self.available:
            copy = NoSandbox()
        elif copy is None:
            if set_up:
                return None
            copy = CopyBuilding(self._db.clock())
        state, workflow_id, findings, sent_back = "building", None, [], False
        match copy:
            case CopyBuilding():
                pass
            case CopyBuilt(workflow_id=workflow_id):
                state = "built"
            case CopyRefused(findings=said, sent_back=sent_back):
                state, findings = "refused", list(said)
            case CopyNotAnswered():
                state = "not_answered"
            case CopyRemoved():
                state = "removed"
            case NoSandbox():
                state = "unavailable"
        return DraftedSandboxView(
            state=state, workflow_id=workflow_id, findings=findings, sent_back=sent_back
        )

    def start(self, drafted_id: str, number: int, adopt: str | None = None) -> None:
        """Asks for a new revision's copy, once the transaction that kept it commits. With
        `adopt`, the copy a person edited, which becomes this revision's."""
        if self.available:
            self._ask(drafted_id, number, adopt, adopt=adopt is not None)

    def ensure(self, drafted_id: str, number: int, copy: SandboxCopy | None) -> None:
        """Asks again for a revision's copy that may be lost, by its id when it has one, at most
        once a minute (decision 2). A refused or removed one is left as it is, and so is one open
        for editing, which the caller never passes here."""
        if not self.available:
            return
        now = self._db.clock()
        match copy:
            case None:
                kept = None
            case CopyBuilt(workflow_id=kept) | CopyNotAnswered(workflow_id=kept):
                pass
            case CopyBuilding(since=since) if now - since > BUILDING_LIMIT:
                kept = None
            case _:
                return
        for key, at in list(self._asked.items()):
            if now - at >= ASK_AGAIN_AFTER:
                del self._asked[key]
        if (drafted_id, number) not in self._asked:
            self._ask(drafted_id, number, kept)

    def remove(self, drafted_id: str) -> None:
        """Removes every copy of a drafted workflow that was set up (decision 4) or discarded,
        in the background. One that won't go is kept as it is, for the sweep."""
        if not self.available or drafted_id in self._removing:
            return
        task = asyncio.create_task(self._remove(drafted_id), context=apart())
        self._removing[drafted_id] = task
        task.add_done_callback(lambda _: self._removing.pop(drafted_id, None))

    async def sweep(self) -> None:
        """Removes every copy left of a drafted workflow that was set up or discarded, and moves
        back each copy a person edited that Done kept and that didn't go back. A workflow still
        a draft in the platform's n8n, not deleted, whose newest deploy ended without going live,
        keeps its copies, since a person may change it in the sandbox again (W16h A1). Its next
        move removes them, as the first one did."""
        if not self.available:
            return
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT DISTINCT r.drafted_id FROM builder.drafted_revisions r"
                    " JOIN builder.drafted_workflows d USING (drafted_id)"
                    " LEFT JOIN builder.use_cases u ON u.use_case_id = d.use_case_id"
                    " WHERE (d.discarded_at IS NOT NULL OR (d.set_up_at IS NOT NULL AND NOT"
                    " (u.draft AND u.deleted_at IS NULL AND COALESCE((SELECT e.state"
                    "   FROM builder.deploys e WHERE e.subject_id = d.drafted_id"
                    "   ORDER BY e.pressed_at DESC, e.deploy_id DESC LIMIT 1) = ANY(%s), false))))"
                    " AND r.sandbox = ANY(%s)",
                    (list(ENDED_NOT_LIVE), list(LEFT)),
                )
            ).fetchall()
            due = await (
                await conn.execute(
                    "SELECT drafted_id, revision FROM builder.drafted_revisions"
                    " WHERE sandbox_move_back"
                )
            ).fetchall()
        for row in rows:
            self.remove(str(row["drafted_id"]))
        for row in due:
            drafted_id, number = str(row["drafted_id"]), int(row["revision"])
            try:
                await self._move_back(drafted_id, number)
            except Exception as error:
                log.error(
                    "could not move back the edited copy of %s revision %d: %s",
                    drafted_id,
                    number,
                    type(error).__name__,
                )
        while removing := [task for task in self._removing.values() if not task.done()]:
            await asyncio.gather(*removing, return_exceptions=True)

    async def sweep_forever(self, stop: asyncio.Event, every: timedelta = SWEEP_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.sweep()
            except Exception as error:
                log.error("the sweep of sandbox copies failed: %s", type(error).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())

    async def ready(
        self,
        conn: Connection,
        drafted_id: str,
        number: int,
        digest: str,
        document: Mapping[str, Any],
        copy: SandboxCopy | None,
        now: datetime,
    ) -> str | SandboxRefused | SandboxDidntAnswer:
        """The revision's copy, there now and as the revision is, for a person to open: the one
        it keeps, changed back in place should anyone have changed it since, else a new one. Kept
        as built in the caller's transaction."""
        gateway = self._gateway
        assert gateway is not None
        kept = copy.workflow_id if isinstance(copy, CopyBuilt | CopyNotAnswered) else None
        made = await gateway.make_draft_copy(
            owner_of(drafted_id), digest, document, kept, adopt=kept is not None
        )
        if not isinstance(made, DraftCopyOut):
            return made
        await record(conn, drafted_id, number, CopyBuilt(made.workflow_id), now)
        return made.workflow_id

    async def move(
        self, drafted_id: str, digest: str, email: str, workflow_id: str
    ) -> DraftCopyOut | NoSandboxAccount | SandboxDidntAnswer | None:
        """Moves the revision's copy, exactly the workflow `ready` answered, into the person's
        own space in the sandbox n8n."""
        assert self._gateway is not None
        return await self._gateway.move_draft_copy(owner_of(drafted_id), digest, email, workflow_id)

    async def held(
        self, drafted_id: str, digest: str, workflow_id: str
    ) -> HeldCopyOut | SandboxDidntAnswer | None:
        """The copy a person has open, by the id the builder kept, as the sandbox n8n holds it
        now. None when it holds none, or there is no sandbox n8n any more."""
        if self._gateway is None:
            return None
        return await self._gateway.draft_copy(owner_of(drafted_id), digest, workflow_id)

    async def give_back(self, drafted_id: str, digest: str, workflow_id: str) -> bool:
        """Moves the copy a person has open out of their space into the gateway's own, so what
        Done reads next is final. False when the sandbox didn't answer."""
        assert self._gateway is not None
        owner = owner_of(drafted_id)
        return await self._gateway.return_draft_copy(owner, digest, workflow_id) is None

    async def back_in_space(
        self, drafted_id: str, digest: str, held: HeldCopyOut, email: str
    ) -> BackInSpace:
        assert self._gateway is not None
        return await back_in_space(self._gateway, owner_of(drafted_id), digest, held, email)

    def going(self) -> list[asyncio.Task[None]]:
        tasks = [*self._going.values(), *self._removing.values()]
        return [task for task in tasks if not task.done()]

    async def settle(self) -> None:
        """Waits for every ask this process started, as a test or a shutdown does."""
        while going := self.going():
            await asyncio.gather(*going, return_exceptions=True)

    def _ask(self, drafted_id: str, number: int, kept: str | None, *, adopt: bool = False) -> None:
        key = (drafted_id, number)
        if key in self._going:
            return
        self._asked[key] = self._db.clock()
        task = asyncio.create_task(self._make(drafted_id, number, kept, adopt), context=apart())
        self._going[key] = task
        task.add_done_callback(lambda _: self._going.pop(key, None))

    async def _make(self, drafted_id: str, number: int, kept: str | None, adopt: bool) -> None:
        gateway, refusing = self._gateway, self._refusing
        assert gateway is not None and refusing is not None
        try:
            async with self._db.connection("builder") as conn:
                row = await (
                    await conn.execute(
                        "SELECT document, digest FROM builder.drafted_revisions"
                        " WHERE drafted_id = %s AND revision = %s",
                        (drafted_id, number),
                    )
                ).fetchone()
            if row is None or row["document"] is None or row["digest"] is None:
                return
            digest = str(row["digest"])
            document = cast(dict[str, Any], row["document"])
            owner = owner_of(drafted_id)
            match await gateway.make_draft_copy(owner, digest, document, kept, adopt=adopt):
                case DraftCopyOut(workflow_id=workflow_id):
                    copy: SandboxCopy = CopyBuilt(workflow_id)
                case SandboxRefused() as refused:
                    log.info("the sandbox n8n refused %s revision %d", drafted_id, number)
                    await refusing(drafted_id, number, findings_of(refused))
                    await self._tidy(drafted_id)
                    return
                case SandboxDidntAnswer():
                    copy = CopyNotAnswered(self._db.clock(), kept)
            adopted = adopt and isinstance(copy, CopyBuilt) and copy.workflow_id == kept
            async with self._db.transaction("builder") as uow:
                await record(uow.conn, drafted_id, number, copy, uow.now, move_back=adopted)
            if isinstance(copy, CopyBuilt):
                if adopted:
                    await self._move_back(drafted_id, number)
                await self._tidy(drafted_id)
        except Exception as error:
            # Only the error's type: its words could hold the revision's.
            log.error(
                "could not make the sandbox copy of %s revision %d: %s",
                drafted_id,
                number,
                type(error).__name__,
            )

    async def _move_back(self, drafted_id: str, number: int) -> None:
        """The copy a person edited is now the revision's, so it goes back to the gateway's own
        space, and the person can't keep editing a copy the platform no longer tracks. Only the id
        that was kept moves, and never while the drafted workflow is open for editing again: the
        lock orders this after Edit in n8n, which clears the mark. A copy that doesn't go keeps
        its mark, for the sweep to try again."""
        gateway = self._gateway
        assert gateway is not None
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"drafted:{drafted_id}", alone=True)
            row = await (
                await uow.conn.execute(
                    "SELECT r.digest, r.sandbox_workflow_id FROM builder.drafted_revisions r"
                    " JOIN builder.drafted_workflows d USING (drafted_id)"
                    " WHERE r.drafted_id = %s AND r.revision = %s AND r.sandbox_move_back"
                    " AND d.in_n8n_id IS NULL",
                    (drafted_id, number),
                )
            ).fetchone()
            if row is None:
                return
            owner, digest, kept = owner_of(drafted_id), row["digest"], row["sandbox_workflow_id"]
            if await gateway.return_draft_copy(owner, digest, kept) is not None:
                log.warning(
                    "the sandbox n8n kept the edited copy of %s revision %d", drafted_id, number
                )
                return
            await uow.conn.execute(
                "UPDATE builder.drafted_revisions SET sandbox_move_back = false"
                " WHERE drafted_id = %s AND revision = %s",
                (drafted_id, number),
            )

    async def _remove(self, drafted_id: str) -> None:
        try:
            async with self._db.connection("builder") as conn:
                rows = await (
                    await conn.execute(
                        "SELECT revision, digest, sandbox_workflow_id"
                        " FROM builder.drafted_revisions"
                        " WHERE drafted_id = %s AND sandbox = ANY(%s) ORDER BY revision",
                        (drafted_id, list(LEFT)),
                    )
                ).fetchall()
            await self._gone(drafted_id, rows)
        except Exception as error:
            log.error(
                "could not remove the sandbox copies of %s: %s", drafted_id, type(error).__name__
            )

    async def _tidy(self, drafted_id: str) -> None:
        """One live copy for each drafted workflow: every older revision's copy goes, unless the
        newest revision or the person who has it open for editing holds it. Not while the newest
        revision's copy is still asked for, as that ask tidies once it is answered."""
        try:
            await self._tidied(drafted_id)
        except Exception as error:
            log.error(
                "could not remove the older sandbox copies of %s: %s",
                drafted_id,
                type(error).__name__,
            )

    async def _tidied(self, drafted_id: str) -> None:
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT r.revision, r.digest, r.sandbox, r.sandbox_workflow_id, d.in_n8n_id"
                    " FROM builder.drafted_revisions r"
                    " JOIN builder.drafted_workflows d USING (drafted_id)"
                    " WHERE r.drafted_id = %s ORDER BY r.revision",
                    (drafted_id,),
                )
            ).fetchall()
        if not rows or rows[-1]["sandbox"] == "building":
            return
        newest = rows[-1]
        held = {newest["sandbox_workflow_id"], newest["in_n8n_id"]} - {None}
        older = [
            row
            for row in rows[:-1]
            if row["sandbox"] in LEFT
            and row["sandbox_workflow_id"] not in held
            and (row["sandbox_workflow_id"] is not None or row["digest"] != newest["digest"])
        ]
        await self._gone(drafted_id, older)

    async def _gone(self, drafted_id: str, rows: Sequence[Mapping[str, Any]]) -> None:
        """Removes each revision's copy, by the id the builder kept when it has one, so a gateway
        that restarted leaves none behind, and marks it removed. Revisions that share a copy ask
        once. One that won't go is kept as it is, to be tried again."""
        gateway = self._gateway
        assert gateway is not None
        owner = owner_of(drafted_id)
        asked: dict[str, bool] = {}
        for row in rows:
            number, digest = int(row["revision"]), str(row["digest"])
            workflow_id: str | None = row["sandbox_workflow_id"]
            if workflow_id is None:
                went = await gateway.remove_draft_copy(owner, digest) is None
            elif workflow_id in asked:
                went = asked[workflow_id]
            else:
                went = await gateway.remove_draft_copy(owner, digest, workflow_id) is None
                asked[workflow_id] = went
            if not went:
                log.warning("the sandbox n8n kept the copy of %s revision %d", drafted_id, number)
                continue
            async with self._db.transaction("builder") as uow:
                await record(uow.conn, drafted_id, number, CopyRemoved(), uow.now)
