"""The versions sweep (ENGINE-PLAN 2.5, D7, D9). Every minute, and when the Portal asks, it looks
at each workflow the platform's n8n carries.

The drift check (ADR 0058, decision 5). Nobody changes a workflow in the platform's n8n by hand,
so what n8n runs is always a version the platform wrote there. Each look compares the run digest
of what n8n runs, the live version with the workflow's settings, with the one the platform
recorded as it wrote the version in use. One that differs was changed outside the platform: it is
turned off, marked changed outside with what changed in plain words, and kept beside the pauses
and resumes in the workflow's moves. The change made in n8n is never kept as a version. The ways
back are Put back the approved version, which writes the version in use, the approved one, back
as it was, and a change through a sandbox copy, which starts from it and goes live on an Approver's
yes. While the platform's own draft sits beside the live version, as a
fix or a change is tried, the workflow's settings are that draft's, so the live version is
compared with the settings the platform kept. A version written before the platform recorded its
digest takes one at its first look from the platform's own record of it, the workflow it wrote,
never from what n8n holds then, which someone may have changed already. Only a version with no
record the platform can read takes n8n's, and only while n8n runs the very version the platform
wrote: another one there was changed outside the platform. The log says which.

n8n running a workflow the platform has off, with the blocks it approved, is turned off again,
and so is a draft nobody has turned on. A workflow n8n no longer has is marked deleted in n8n, its
open request is cancelled, and its runs and versions stay. A look at every workflow also takes
off each live workflow in the platform's n8n project that is neither a workflow's nor the
platform's own: nobody puts one there now, so one there came from outside the platform.

The sweep holds the use case's row while it looks, as every platform write does, so a write the
platform is making is never taken for one made outside it.

Each look also grades again the version in use when its grade was made under other rules, or
another error workflow, than the ones in force now, and marks it, so a rule that changed with a
release, such as a block the class file now turns off, shows on every workflow however many looks
that takes (ENGINE-PLAN E11). The grade uses the error workflow the last bootstrap recorded, ready
or not, so a stale safe grade never outlives a bootstrap that failed; with none recorded every
workflow needs a fix, and none of its runs starts.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Protocol

import httpx

from platform_api.builder.deploys import (
    TELL_SYSTEMS,
    Described,
    SystemPlace,
    Systems,
    counted,
    deploying_again,
    key_removed,
    moved_places,
)
from platform_api.builder.lifecycle import (
    ChangedOutside,
    Draft,
    On,
    Paused,
    changed_outside,
    is_on,
    lifecycle_of,
    to_columns,
)
from platform_api.builder.moves import RESTORE_ASK_LIVES
from platform_api.builder.use_case_simulations import UseCaseSimulations
from platform_api.builder.versions import NO_CHANGE, changes_between, digest_again, run_digest
from platform_api.db import Database, UnitOfWork, hold_workflow, json
from platform_api.orchestration import (
    GRADING_RULES,
    Grade,
    Graded,
    KnownOptions,
    ListedWorkflow,
    N8nDrafts,
    N8nError,
    N8nWorkflow,
    check_platform,
    grade,
)
from platform_api.shared import UseCaseId, shortened

log = logging.getLogger(__name__)

SWEEP_EVERY = timedelta(seconds=60)
ASKED_GAP = timedelta(seconds=5)
"""A look the Portal asks for within this long of the last one, at the same workflow or at all,
is not made again."""
LOOK_SECONDS = 10.0
"""How long a look at one workflow may hold its row. n8n slower than this is looked at again at
the next sweep, so it never holds up Undo or a schedule save for long."""
UNNAMED: Final = "Changed in a way our platform can’t name."
"""What changed, when the blocks, the schedule and the settings read the same but n8n runs
something else, such as a block's own options."""

_OWN = """
    SELECT u.use_case_id, u.current_version, u.n8n_workflow_id, u.n8n_draft_id, u.paused_at,
           u.paused_by, u.deleted_at, u.deleted_by, u.draft, u.changed_outside_at,
           u.changed_outside, v.n8n_version_id, v.document, v.digest, v.grade, v.findings,
           v.graded_by
    FROM builder.use_cases u
    JOIN builder.use_case_versions v
      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
    WHERE u.engine = 'own' AND u.deleted_at IS NULL AND u.deleted_in_n8n_at IS NULL
"""
_KNOWN = (
    "SELECT n8n_workflow_id, restoring_in_n8n, deleted_at, deleted_in_n8n_at"
    " FROM builder.use_cases FOR SHARE"
)
"""Every use case, read under a share lock: a write that puts a workflow live holds its use
case's row until it commits, so this read waits for it and counts it. Deleted ones are left out
here, not in the query: a filter there would skip a row a restore is bringing back from deleted
without waiting for it."""


class OpenRequests(Protocol):
    async def cancel_for_deleted(self, use_case_id: UseCaseId) -> int:
        """Ends the use case's open request as cancelled, with nothing written, and tells its
        Approvers (D7). How many it ended."""
        ...


class Graders(Protocol):
    async def known(self) -> KnownOptions: ...


class PlatformsOwn(Protocol):
    async def own_workflow_ids(self) -> set[str]: ...


def in_platform_shape(document: Mapping[str, Any], time_zone: str) -> bool:
    """Whether a workflow is exactly one of the platform's own as bootstrap loads it. A name alone
    never spares a workflow, since anyone who can edit in n8n can set one. Only the error
    workflow setting is left unchecked, because bootstrap may not have recorded that id yet."""
    return all(f.rule == "no_error_workflow" for f in check_platform(document, None, time_zone))


async def strangers(
    db: Database, own: PlatformsOwn, listed: Sequence[ListedWorkflow], time_zone: str
) -> set[str]:
    """Each workflow live in the platform's n8n project, as n8n listed them, that is neither a
    use case's nor the platform's own: one the last bootstrap recorded, or one exactly in the
    shape bootstrap loads its own in (`in_platform_shape`), for the moment before it records it.
    A deleted use case's workflow counts as a stranger. The use cases are read after the list, so
    one put live before n8n listed it is counted."""
    live = [item.workflow for item in listed if item.workflow.active_version_id is not None]
    if not live:
        return set()
    async with db.transaction("builder") as uow:
        rows = await (await uow.conn.execute(_KNOWN)).fetchall()
    known = {
        workflow_id
        for row in rows
        if row["deleted_at"] is None and row["deleted_in_n8n_at"] is None
        for workflow_id in (row["n8n_workflow_id"], row["restoring_in_n8n"])
        if workflow_id is not None
    }
    known |= await own.own_workflow_ids()
    return {
        workflow.id
        for workflow in live
        if workflow.id not in known and not in_platform_shape(workflow.document, time_zone)
    }


@dataclass(frozen=True)
class Drifted:
    """Changed outside the platform, so it was turned off and marked."""

    use_case_id: str
    changes: tuple[str, ...]


@dataclass(frozen=True)
class Gone:
    use_case_id: str


@dataclass(frozen=True)
class Regraded:
    """The version in use, graded again under the rules in force, with another grade. Its record
    is changed in place, so its publisher, its earlier authors and how it came about stay as
    they were."""

    use_case_id: str
    version: int
    grade: Grade


type Seen = Drifted | Gone | Regraded


def grading_mark(error_workflow: str | None, zone: str) -> str:
    """What a grade was made under: this release's rules, the error workflow and the team's
    time zone. A version marked otherwise is graded again."""
    return f"{GRADING_RULES} {error_workflow} {zone}"


def drift(row: Mapping[str, Any], workflow: N8nWorkflow, running: Mapping[str, Any]) -> bool:
    """Whether what n8n runs differs from the version the platform wrote. The workflow's settings
    are the platform's own draft's while that draft sits beside the live version, so then the
    live version is compared with the settings the platform kept."""
    if run_digest(running) == row["digest"]:
        return False
    draft = row["n8n_draft_id"]
    platforms_draft_beside = (
        draft is not None
        and workflow.version_id == draft
        and workflow.active_version_id == row["n8n_version_id"] != draft
    )
    if not platforms_draft_beside:
        return True
    kept_settings = {**running, "settings": row["document"].get("settings")}
    return run_digest(kept_settings) != row["digest"]


def moved_systems(described: Described | None, held: Mapping[str, SystemPlace]) -> list[str]:
    """The names of the systems a deploy record names that moved (`moved_places`)."""
    return [was.system for was, _ in moved_places(described, held)]


OLD_STEP: Final = " Deploy to live again to turn it back on."
"""The step the sweep stored after what moved until 4 Dec 2026 (walk 7). It may no longer work,
so words stored then are read without it (`said_now`). Deploy to live again's answer names the
step that works now (`redeploys.Redeploys.way_back`)."""


def said_now(changes: Sequence[str]) -> list[str]:
    """What a workflow's stored mark says, without a step the sweep stored with it before."""
    return [change.removesuffix(OLD_STEP) for change in changes]


CHANGE_THROUGH_SANDBOX: Final = "Change it with Open in n8n, then deploy the change to live."
"""The way back for a version that can't go live again as it is."""

CHANGED_IN_N8N_TOO: Final = (
    f"n8n holds another version of it now, so it can’t go live again as it was. "
    f"{CHANGE_THROUGH_SANDBOX}"
)
"""The one way back for a workflow off for a changed system that was then changed in n8n too:
Put back would write the version whose record names the old places, and Deploy to live again
would put live a copy n8n no longer holds (the final review of the deploy gate, minor 3)."""


TELL_MOVED: Final = "Teams posts go through another flow now."
"""A Tell's place moved: a different Tell flow is connected (ADR 0063, section 5)."""


def moved_words(described: Described | None, held: Mapping[str, SystemPlace]) -> str | None:
    """What changed about the systems a deploy record names, or None when nothing did. The system
    of a sign-in that only lost access is still where it was (ADR 0071, section 7). One whose key
    was removed says that, wherever it is now (ADR 0080)."""
    found = moved_places(described, held)
    removed = [was.system for was, now in found if key_removed(was, now)]
    moved = [(was, now) for was, now in found if not key_removed(was, now)]
    less = [was.system for was, now in moved if was == now]
    names = [was.system for was, now in moved if was != now]
    said = [
        *(KEY_REMOVED.format(system=system) for system in removed),
        *(LESS_ACCESS.format(system=system) for system in less),
    ]
    return " ".join([*([what_moved(names)] if names else ()), *said]) or None


def what_moved(names: Sequence[str]) -> str:
    others = [name for name in names if name not in TELL_SYSTEMS]
    if len(others) < len(names):
        return f"{_what_moved(others)} {TELL_MOVED}" if others else TELL_MOVED
    return _what_moved(names)


def _what_moved(names: Sequence[str]) -> str:
    if len(names) == 1 and " " not in names[0]:
        return f"{names[0]}’s address or account changed."
    if len(names) == 1:
        # A name with a comma in it, as "Jira, for approved changes", closes with one.
        closing = "," if "," in names[0] else ""
        return f"The address or account of {names[0]}{closing} changed."
    return f"The address or account of {', '.join(names[:-1])} and {names[-1]} changed."


KEY_REMOVED: Final = "{system}’s key was removed."
LESS_ACCESS: Final = "{system}’s sign-in can do less now than this workflow needs."
LOGGED: Final = 1000
"""The most characters of what changed that the log line holds. The workflow's mark keeps it all."""


def what_changed(approved: Mapping[str, Any], running: Mapping[str, Any]) -> tuple[str, ...]:
    lines = changes_between(approved, running)
    return tuple(UNNAMED if line == NO_CHANGE else line for line in lines)


async def _restore_asked(uow: UnitOfWork, workflow_id: str) -> bool:
    """n8n lost this workflow with every other it held, a short while ago, so a person did not
    delete it, and the restore asked for saves it again. One lost after the ask was deleted."""
    row = await (
        await uow.conn.execute(
            "SELECT 1 FROM builder.n8n_restore WHERE %s = ANY(missing) AND asked_at > now() - %s",
            (workflow_id, RESTORE_ASK_LIVES),
        )
    ).fetchone()
    return row is not None


class VersionsSweep:
    def __init__(
        self,
        db: Database,
        n8n: N8nDrafts,
        graders: Graders,
        requests: OpenRequests | None,
        team_zone: str,
        look_seconds: float = LOOK_SECONDS,
        *,
        simulations: UseCaseSimulations,
        systems: Systems | None = None,
    ) -> None:
        self._db = db
        self._simulations = simulations
        self._systems = systems
        self._zone = team_zone
        self._n8n = n8n
        self._graders = graders
        self._requests = requests
        self._look_seconds = look_seconds
        self._lock = asyncio.Lock()
        self._last: dict[str | None, datetime] = {}
        """When each workflow, or all of them as None, was last looked at."""
        self._settle: Callable[[], Awaitable[None]] | None = None
        self.looked_at_all = False
        """Whether a look at every workflow has finished since platform-api started. Until then a
        version may still carry an older release's grade, so the start isn't finished."""

    def settles_with(self, settle: Callable[[], Awaitable[None]]) -> None:
        """What each look does first: the Tell setup keeps the first flow beside each record
        that named none, so the look compares by the flow each record goes by (ADR 0063)."""
        self._settle = settle

    async def sweep(self, use_case_id: str | None = None) -> list[Seen]:
        """One look at every workflow n8n carries or is to carry, or at one."""
        async with self._lock:
            self._last[use_case_id] = self._db.clock()
            return await self._sweep(use_case_id)

    async def asked(self, use_case_id: str | None = None) -> list[Seen]:
        """A look the Portal asked for, made at most once every few seconds."""
        async with self._lock:
            now = self._db.clock()
            last = self._last.get(use_case_id)
            if last is not None and now - last < ASKED_GAP:
                return []
            self._last[use_case_id] = now
            return await self._sweep(use_case_id)

    async def sweep_forever(self, stop: asyncio.Event, every: timedelta = SWEEP_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.sweep()
            except Exception:
                log.exception("the versions sweep failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())

    async def _sweep(self, use_case_id: str | None) -> list[Seen]:
        if self._settle is not None:
            await self._settle()
        found = await self._each(use_case_id)
        if use_case_id is None:
            await self._strangers_off()
            self.looked_at_all = True
        return found

    async def _strangers_off(self) -> None:
        try:
            home = await self._n8n.platform_project()
            if home is None:
                return
            listed = await self._n8n.workflows_in(home)
            for workflow_id in sorted(await strangers(self._db, self._n8n, listed, self._zone)):
                await self._n8n.go_off(workflow_id)
                log.warning(
                    "took %s off: it was live in the platform's n8n project, and is neither a"
                    " workflow's nor the platform's own",
                    workflow_id,
                )
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not look for other live workflows in n8n: %s", error)

    async def _each(self, use_case_id: str | None) -> list[Seen]:
        async with self._db.connection("builder") as conn:
            where = "" if use_case_id is None else " AND u.use_case_id = %s"
            params = () if use_case_id is None else (use_case_id,)
            rows = await (await conn.execute(_OWN + where, params)).fetchall()
        if not rows:
            return []
        known = await self._graders.known()
        error_workflow = (
            await self._n8n.error_workflow_id() or await self._n8n.recorded_error_workflow_id()
        )
        mark = grading_mark(error_workflow, self._zone)
        held = None if self._systems is None else await self._systems.held()
        found: list[Seen] = []
        for row in rows:
            try:
                async with asyncio.timeout(self._look_seconds):
                    seen = await self._look(row["use_case_id"], known, error_workflow, mark, held)
            except (N8nError, httpx.HTTPError, TimeoutError) as error:
                log.warning("could not look at %s in n8n: %s", row["use_case_id"], error)
                continue
            if seen is None:
                continue
            found.append(seen)
            if isinstance(seen, Gone) and self._requests is not None:
                await self._requests.cancel_for_deleted(UseCaseId(seen.use_case_id))
        return found

    async def _look(
        self,
        use_case_id: str,
        known: KnownOptions,
        error_workflow: str | None,
        mark: str,
        held: Mapping[str, SystemPlace] | None,
    ) -> Seen | None:
        """A version the sweep grades again is tried on practice systems: its row is kept in the
        same transaction, and its try starts once it commits (ADR 0054)."""
        claimed = None
        async with self._db.transaction("builder") as uow:
            seen = await self._seen(uow, use_case_id, known, error_workflow, mark, held)
            if isinstance(seen, Regraded):
                claimed = await self._simulations.claim(uow.conn, use_case_id, uow.now)
        await self._simulations.start(claimed)
        return seen

    async def _seen(
        self,
        uow: UnitOfWork,
        use_case_id: str,
        known: KnownOptions,
        error_workflow: str | None,
        mark: str,
        held: Mapping[str, SystemPlace] | None,
    ) -> Seen | None:
        # Before the row, in the order a press takes them, so a press and a look never wait on
        # each other in a ring.
        await hold_workflow(uow.conn, f"deploy:{use_case_id}", alone=False)
        mine = _OWN + " AND u.use_case_id = %s FOR UPDATE OF u"
        row = await (await uow.conn.execute(mine, (use_case_id,))).fetchone()
        if row is None:
            return None
        if again := await digest_again(uow.conn, use_case_id):
            log.info("digested the versions of %s again under this release's rule", use_case_id)
            row["digest"] = again.get(row["digest"], row["digest"])
        workflow_id = row["n8n_workflow_id"]
        if workflow_id is None:
            # A draft Deploy to live hasn't moved into n8n yet: only its digests are looked after.
            return None
        workflow = await self._n8n.look(workflow_id)
        if isinstance(lifecycle_of(row), Draft):
            if workflow is not None and workflow.active_version_id is not None:
                await self._n8n.go_off(workflow_id)
                log.warning("n8n ran %s, a draft nobody has turned on: off again", use_case_id)
            return await _graded_again(uow, row, error_workflow, self._zone, known, mark)
        if workflow is None and await _restore_asked(uow, workflow_id):
            log.info("n8n lost %s, which the restore asked for saves again", workflow_id)
            return None
        if workflow is None:
            await uow.conn.execute(
                "UPDATE builder.use_cases SET deleted_in_n8n_at = %s WHERE use_case_id = %s",
                (uow.now, use_case_id),
            )
            log.warning("n8n no longer has %s, the workflow of %s", workflow_id, use_case_id)
            return Gone(use_case_id)
        if row["document"] is None:
            return None
        live = workflow.active_version_id
        running = None if live is None else await self._n8n.as_run(workflow, live)
        if live is not None and running is None:
            log.warning("n8n holds %s of %s but did not show it", live, workflow_id)
            return None
        if row["digest"] is None:
            first = await self._first_digest(uow, row, workflow, running)
            if not isinstance(first, Mapping):
                return first
            row = first
        if running is not None:
            if drift(row, workflow, running):
                return await self._turn_off(uow, row, workflow, running)
            if not is_on(lifecycle_of(row)):
                await self._n8n.go_off(workflow_id)
                log.warning("n8n ran %s, which the platform has off: off again", use_case_id)
        if (
            held is not None
            and isinstance(lifecycle_of(row), On | Paused)
            and not await deploying_again(uow.conn, use_case_id)
        ):
            record = await counted(uow.conn, use_case_id, row["digest"])
            if words := moved_words(None if record is None else record.described, held):
                return await self._systems_off(uow, row, words)
        return await _graded_again(uow, row, error_workflow, self._zone, known, mark)

    async def _first_digest(
        self,
        uow: UnitOfWork,
        row: Mapping[str, Any],
        workflow: N8nWorkflow,
        running: Mapping[str, Any] | None,
    ) -> Mapping[str, Any] | Drifted | None:
        """The row with the digest of a version written before the platform recorded digests,
        recorded now: its record's, or with no record to read, what n8n runs while that is the
        version the platform wrote. n8n running another version turns the workflow off, with no
        digest."""
        use_case_id, version = row["use_case_id"], row["current_version"]
        if _readable(row["document"]):
            digest = run_digest(row["document"])
            source = "the platform's own record of it"
        elif running is None:
            log.warning(
                "version %d of %s has no record the platform can read and n8n runs none of it,"
                " so it has no digest yet",
                version,
                use_case_id,
            )
            return None
        elif workflow.active_version_id != row["n8n_version_id"]:
            log.warning(
                "version %d of %s has no record the platform can read, and n8n runs %s, not %s,"
                " the version the platform wrote",
                version,
                use_case_id,
                workflow.active_version_id,
                row["n8n_version_id"],
            )
            return await self._turn_off(uow, row, workflow, running)
        else:
            digest = run_digest(running)
            source = "what n8n runs, the version the platform wrote"
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET digest = %s"
            " WHERE use_case_id = %s AND version = %s",
            (digest, use_case_id, version),
        )
        log.info("recorded the digest of version %d of %s from %s", version, use_case_id, source)
        return {**row, "digest": digest}

    async def _turn_off(
        self,
        uow: UnitOfWork,
        row: Mapping[str, Any],
        workflow: N8nWorkflow,
        running: Mapping[str, Any],
    ) -> Drifted | None:
        """Off in n8n first, so the mark never says off while n8n runs it. n8n's draft is the
        one the platform has seen now, so the change through a sandbox copy can write over it. What
        n8n holds is never kept as a version."""
        use_case_id = row["use_case_id"]
        changes = what_changed(row["document"], running)
        state = changed_outside(lifecycle_of(row), uow.now, changes)
        if not isinstance(state, ChangedOutside):
            return None
        await self._n8n.go_off(row["n8n_workflow_id"])
        columns = to_columns(state)
        await uow.conn.execute(
            "UPDATE builder.use_cases SET paused_at = %s, paused_by = %s, changed_outside_at = %s,"
            " changed_outside = %s, n8n_draft_id = %s WHERE use_case_id = %s",
            (
                columns.paused_at,
                columns.paused_by,
                columns.changed_outside_at,
                json(list(changes)),
                workflow.version_id,
                use_case_id,
            ),
        )
        await uow.conn.execute(
            "INSERT INTO builder.use_case_moves (use_case_id, move, moved_by, via, moved_at,"
            " changes) VALUES (%s, 'changed_outside', NULL, NULL, %s, %s)",
            (use_case_id, uow.now, json(list(changes))),
        )
        log.warning(
            "%s was changed in n8n outside the platform, so it was turned off: %s",
            use_case_id,
            shortened(" ".join(changes), LOGGED),
        )
        return Drifted(use_case_id, changes)

    async def _systems_off(
        self, uow: UnitOfWork, row: Mapping[str, Any], words: str
    ) -> Drifted | None:
        """A system the deployed version uses has another address or account now, can do less, or
        had its key removed,
        so the version is no longer deployed: its runs stop at their first call, and the workflow
        goes off with why, as one changed outside does. Resume and Pause change nothing then. A
        paused one keeps its pause for when it goes live again (ADR 0061, section 4). It keeps
        what moved and no step, as the way back may change while it is off: Deploy to live again's
        answer names it (DG9)."""
        use_case_id = row["use_case_id"]
        state = changed_outside(lifecycle_of(row), uow.now, (words,))
        if not isinstance(state, ChangedOutside):
            return None
        await self._n8n.go_off(row["n8n_workflow_id"])
        columns = to_columns(state)
        await uow.conn.execute(
            "UPDATE builder.use_cases SET paused_at = %s, paused_by = %s, changed_outside_at = %s,"
            " changed_outside = %s WHERE use_case_id = %s",
            (
                columns.paused_at,
                columns.paused_by,
                columns.changed_outside_at,
                json([words]),
                use_case_id,
            ),
        )
        await uow.conn.execute(
            "INSERT INTO builder.use_case_moves (use_case_id, move, moved_by, via, moved_at,"
            " changes) VALUES (%s, 'changed_outside', NULL, NULL, %s, %s)",
            (use_case_id, uow.now, json([words])),
        )
        log.warning("%s went off: %s", use_case_id, words)
        return Drifted(use_case_id, (words,))


def _readable(document: Mapping[str, Any]) -> bool:
    """A record of the workflow the platform wrote: its blocks at least."""
    return isinstance(document.get("nodes"), list)


async def _graded_again(
    uow: UnitOfWork,
    row: Mapping[str, Any],
    error_workflow: str | None,
    zone: str,
    known: KnownOptions,
    mark: str,
) -> Regraded | None:
    """The version in use graded under the rules in force when its grade was made under others or
    none, as builder 0042 leaves an old one: a Draft's too, since Deploy to live's turn on reads
    it (the Fable review of DG10, minor 4)."""
    if row["graded_by"] == mark or row["document"] is None:
        return None
    return await _regraded(uow, row, grade(row["document"], error_workflow, zone, known), mark)


async def _regraded(
    uow: UnitOfWork, row: Mapping[str, Any], graded: Graded, mark: str
) -> Regraded | None:
    findings = [f.text for f in graded.findings]
    use_case_id, version = row["use_case_id"], row["current_version"]
    await uow.conn.execute(
        "UPDATE builder.use_case_versions SET grade = %s, findings = %s, graded_by = %s"
        " WHERE use_case_id = %s AND version = %s",
        (graded.grade, json(findings), mark, use_case_id, version),
    )
    if (graded.grade, findings) == (row["grade"], row["findings"] or []):
        return None
    log.warning(
        "version %d of %s grades %s now, from %s: %s",
        version,
        use_case_id,
        graded.grade,
        row["grade"],
        "; ".join(findings),
    )
    return Regraded(use_case_id, version, graded.grade)
