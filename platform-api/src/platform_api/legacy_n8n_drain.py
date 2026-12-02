"""The drain of what staff access to the platform's n8n left behind (ADR 0058, as amended 3 Dec
2026). Nobody works in the platform's n8n any more, and the code that let people hold a workflow
there is gone. A deployed system may still have what that code made: a workflow someone held in
their own n8n space, one a move left stranded outside the platform's project, and the staff
accounts. Until each is back, `builder.held_before` refuses every write and run on such a workflow.

Each tick comes at start and then each minute. First, for each held or stranded workflow, under its
row lock as every platform write takes it: whatever n8n runs is taken off, the workflow moves back
to the platform's project, whatever was published as it moved is taken off again, its draft gets
the platform's keys and the version in use's settings back, and only the version in use goes live
again, when the records say it is on and n8n would run nothing in it unchecked. Then, for each
staff account the platform made whose person holds nothing now: every live workflow in their space
is taken off, the keys there are noted so the credential sweep keeps them unused, and the account
ends, which moves the space to the platform's project (n8n moves it to the `transferId` the delete
names, the platform's project). n8n 2.42.6's public API can't disable another user or end their
sessions or API keys, so they could publish again between the turn-off and the delete. So after
the delete every workflow listed in their space, every workflow that arrived in the platform's
project with the delete, and every live one there the platform doesn't know is read and taken off,
and the account's record clears only once n8n shows each of them off. Every record clears only
once n8n confirmed each step, so a step n8n didn't answer is tried again at the next tick and
nothing is ever cleared on a guess.

The drain stops once nothing is left, and logs "the legacy n8n drain has nothing left". Delete this
module, `builder/held_before.py` and their callers once every deployed system has logged that. The
columns and the table that recorded holds stay: dropping them is the team lead's call."""

import asyncio
import contextlib
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final, Protocol

import httpx

from platform_api.builder.lifecycle import is_on, lifecycle_of
from platform_api.builder.versions import run_digest
from platform_api.db import Database, UnitOfWork, hold_workflow
from platform_api.orchestration import ChangedInN8n, attach_keys, unchecked
from platform_api.orchestration.n8n import (
    ListedWorkflow,
    N8nApi,
    N8nError,
    personal_spaces,
)

log = logging.getLogger(__name__)

DRAIN_EVERY: Final = timedelta(minutes=1)

_HELD = """
    SELECT u.use_case_id, u.n8n_workflow_id, u.deleted_in_n8n_at, u.held_by, u.n8n_stranded_at,
           u.draft, u.paused_at, u.paused_by, u.deleted_at, u.deleted_by, u.changed_outside_at,
           u.changed_outside, v.n8n_version_id, v.document, v.digest
    FROM builder.use_cases u
    LEFT JOIN builder.use_case_versions v
      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
    WHERE u.use_case_id = %s
    FOR UPDATE OF u
"""


class Drafts(Protocol):
    async def platform_project(self) -> str | None: ...

    async def own_workflow_ids(self) -> set[str]: ...

    async def kept(self, workflow_id: str, version_id: str) -> dict[str, Any] | None: ...

    async def go_live(self, workflow_id: str, version_id: str) -> None: ...


class Keys(Protocol):
    async def made(self) -> dict[str, str]:
        """The platform's own keys in n8n, by id."""
        ...


class NotYet(Exception):
    """n8n did not confirm a step, so the record stays for the next tick."""


@dataclass(frozen=True)
class Drained:
    taken_back: tuple[str, ...]
    """The use cases whose workflow came back to the platform's project."""
    ended: tuple[str, ...]
    """The people whose staff account in the platform's n8n ended."""
    left: int
    """How many workflows and accounts are left for the next tick."""


class LegacyN8nDrain:
    def __init__(self, db: Database, api: N8nApi, n8n: Drafts, keys: Keys) -> None:
        self._db = db
        self._api = api
        self._n8n = n8n
        self._keys = keys
        self._from_spaces: dict[str, set[str]] = {}
        """The workflows listed in each ending account's space, kept until each is seen off."""

    async def drain(self) -> Drained:
        home = await self._n8n.platform_project()
        if home is None:
            log.warning("no bootstrap has recorded the platform's n8n project, so nothing drains")
            return Drained((), (), await self._left())
        taken = [u for u in await self._held_ids() if await self._take_back(u, home)]
        ended = [p for p, user in await self._accounts() if await self._end(p, user, home)]
        left = await self._left()
        if taken or ended:
            log.info(
                "the legacy n8n drain took back %s and ended the staff accounts of %s; %d left",
                taken,
                ended,
                left,
            )
        return Drained(tuple(taken), tuple(ended), left)

    async def drain_forever(self, stop: asyncio.Event, every: timedelta = DRAIN_EVERY) -> None:
        while not stop.is_set():
            try:
                drained = await self.drain()
            except Exception:
                log.exception("the legacy n8n drain failed, and tries again")
            else:
                if drained.left == 0:
                    log.info("the legacy n8n drain has nothing left, so it stops")
                    return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())

    async def _take_back(self, use_case_id: str, home: str) -> bool:
        try:
            async with self._db.transaction("builder") as uow:
                await hold_workflow(uow.conn, use_case_id, alone=True)
                row = await (await uow.conn.execute(_HELD, (use_case_id,))).fetchone()
                if row is None or (row["held_by"] is None and row["n8n_stranded_at"] is None):
                    return False
                workflow_id = row["n8n_workflow_id"]
                if row["deleted_in_n8n_at"] is None and workflow_id is not None:
                    workflow = await self._api.workflow(workflow_id)
                    if workflow is not None:
                        await self._home(workflow_id, workflow.active_version_id, home)
                        await self._back_on(row, workflow_id)
                await _let_go(uow, use_case_id)
        except (N8nError, httpx.HTTPError, NotYet) as error:
            log.warning("could not take %s back yet: %s", use_case_id, error)
            return False
        log.info("took %s back from someone's n8n space", use_case_id)
        return True

    async def _home(self, workflow_id: str, live: str | None, home: str) -> None:
        """Off, then in the platform's project, then off again in case someone published it as
        it moved: there n8n lets a workflow use every key there is."""
        if live is not None:
            await self._api.unpublish(workflow_id)
        if await self._api.home_project(workflow_id) != home:
            await self._api.transfer(workflow_id, home)
            if await self._api.home_project(workflow_id) != home:
                raise NotYet(f"n8n did not move {workflow_id} to the platform's project")
        landed = await self._api.workflow(workflow_id)
        if landed is not None and landed.active_version_id is not None:
            await self._api.unpublish(workflow_id)

    async def _back_on(self, row: Mapping[str, Any], workflow_id: str) -> None:
        """The draft names the platform's keys and runs with the version in use's settings
        again. Only the version in use goes live, and only while the records say on, n8n would
        run nothing in it unchecked, and what n8n would run has the run digest the platform
        recorded for it. One left off is marked by the credential sweep."""
        made = await self._keys.made()
        draft = await self._api.workflow(workflow_id)
        if draft is None:
            return
        settings = None if row["document"] is None else row["document"].get("settings")

        def kept(document: dict[str, Any]) -> dict[str, Any]:
            keyed = attach_keys(document, made)
            return keyed if settings is None else {**keyed, "settings": settings}

        if kept(draft.document) != draft.document:
            written = await self._api.write(workflow_id, draft.version_id, kept, publish=False)
            if isinstance(written, ChangedInN8n):
                raise NotYet(f"{workflow_id} changed in n8n as its keys went back")
        in_use = row["n8n_version_id"]
        if in_use is None or not is_on(lifecycle_of(row)):
            return
        version = await self._n8n.kept(workflow_id, in_use)
        found = None if version is None else unchecked(version, made)
        if version is None or found:
            log.warning("left %s off in n8n: its version in use can't be checked now", workflow_id)
            return
        if run_digest(version) != _recorded_digest(row):
            log.warning(
                "left %s off in n8n: what n8n would run isn't the version in use the platform"
                " recorded",
                workflow_id,
            )
            return
        await self._n8n.go_live(workflow_id, in_use)

    async def _end(self, person: str, n8n_user_id: str, home: str) -> bool:
        """The record clears only once n8n shows off every workflow that came from the space, so
        one published between the turn-off and the delete is taken off too, at the next tick if
        n8n doesn't answer now."""
        from_space = self._from_spaces.setdefault(person, set())
        try:
            space = (await personal_spaces(self._api)).get(n8n_user_id)
            listed = [] if space is None else await self._api.workflows_in(space)
            from_space |= {item.workflow.id for item in listed}
            for item in listed:
                if item.workflow.active_version_id is not None:
                    await self._api.unpublish(item.workflow.id)
            if space is not None:
                await self._keep_unused(space, n8n_user_id)
            before = {item.workflow.id for item in await self._api.workflows_in(home)}
            await self._api.delete_user(n8n_user_id, home)
            at_home = await self._api.workflows_in(home)
            from_space |= {item.workflow.id for item in at_home} - before
            await self._all_off(from_space | await self._unknown_live(at_home))
        except (N8nError, httpx.HTTPError, NotYet) as error:
            log.warning("could not end the staff account of %s yet: %s", person, error)
            return False
        self._from_spaces.pop(person, None)
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.people SET n8n_user_id = NULL, n8n_invite = NULL,"
                " n8n_invited_at = NULL WHERE id = %s AND n8n_user_id = %s",
                (person, n8n_user_id),
            )
        log.info("ended the staff account of %s in the platform's n8n", person)
        return True

    async def _all_off(self, workflow_ids: set[str]) -> None:
        for workflow_id in sorted(workflow_ids):
            workflow = await self._api.workflow(workflow_id)
            if workflow is None or workflow.active_version_id is None:
                continue
            await self._api.unpublish(workflow_id)
            again = await self._api.workflow(workflow_id)
            if again is not None and again.active_version_id is not None:
                raise NotYet(f"n8n still runs {workflow_id}")
            log.warning("took %s off: it came from a staff account's space", workflow_id)

    async def _unknown_live(self, at_home: list[ListedWorkflow]) -> set[str]:
        """Each live workflow in the platform's project that is neither the platform's own nor a
        use case's, as one moved from a space would be. It covers a restart that lost the list
        of what the space held."""
        known = await self._n8n.own_workflow_ids()
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT n8n_workflow_id AS id FROM builder.use_cases"
                    " WHERE n8n_workflow_id IS NOT NULL"
                    " UNION SELECT restoring_in_n8n FROM builder.use_cases"
                    " WHERE restoring_in_n8n IS NOT NULL"
                )
            ).fetchall()
        known |= {row["id"] for row in rows}
        return {
            item.workflow.id
            for item in at_home
            if item.workflow.active_version_id is not None and item.workflow.id not in known
        }

    async def _keep_unused(self, space: str, n8n_user_id: str) -> None:
        """Notes each key in the space, which n8n moves to the platform's project as the account
        ends, so the credential sweep keeps it there unused, never as the platform's."""
        made = await self._keys.made()
        found = [c.id for c in await self._api.credentials() if c.project == space]
        async with self._db.transaction("orchestration") as uow:
            for key in found:
                if key not in made:
                    await uow.conn.execute(
                        "INSERT INTO orchestration.n8n_quarantined_keys (key_id, n8n_user_id,"
                        " quarantined_at) VALUES (%s, %s, %s) ON CONFLICT (key_id) DO NOTHING",
                        (key, n8n_user_id, uow.now),
                    )

    async def _held_ids(self) -> list[str]:
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT use_case_id FROM builder.use_cases"
                    " WHERE held_by IS NOT NULL OR n8n_stranded_at IS NOT NULL"
                    " ORDER BY use_case_id"
                )
            ).fetchall()
        return [row["use_case_id"] for row in rows]

    async def _accounts(self) -> list[tuple[str, str]]:
        """Each staff account whose person holds no workflow now, since ending it would move what
        they still hold into the platform's project as it is."""
        async with self._db.connection("builder") as conn:
            holding = {
                row["held_by"]
                for row in await (
                    await conn.execute(
                        "SELECT DISTINCT held_by FROM builder.use_cases WHERE held_by IS NOT NULL"
                    )
                ).fetchall()
            }
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT id, n8n_user_id FROM orchestration.people"
                    " WHERE n8n_user_id IS NOT NULL ORDER BY id"
                )
            ).fetchall()
        return [(row["id"], row["n8n_user_id"]) for row in rows if row["id"] not in holding]

    async def _left(self) -> int:
        async with self._db.connection("builder") as conn:
            held = await (
                await conn.execute(
                    "SELECT count(*) AS n FROM builder.use_cases"
                    " WHERE held_by IS NOT NULL OR n8n_stranded_at IS NOT NULL"
                )
            ).fetchone()
        async with self._db.connection("orchestration") as conn:
            accounts = await (
                await conn.execute(
                    "SELECT count(*) AS n FROM orchestration.people WHERE n8n_user_id IS NOT NULL"
                )
            ).fetchone()
        assert held is not None and accounts is not None
        return int(held["n"]) + int(accounts["n"])


def _recorded_digest(row: Mapping[str, Any]) -> str | None:
    """The run digest recorded as the platform wrote the version in use, else one from the
    platform's own record of it, as the drift check takes it."""
    document = row["document"]
    if row["digest"] is not None or document is None:
        return row["digest"]
    return run_digest(document)


async def _let_go(uow: UnitOfWork, use_case_id: str) -> None:
    await uow.conn.execute(
        "UPDATE builder.use_cases SET held_by = NULL, held_since = NULL, n8n_stranded_at = NULL"
        " WHERE use_case_id = %s",
        (use_case_id,),
    )
    await uow.conn.execute(
        "UPDATE builder.n8n_holds SET taken_back_at = %s"
        " WHERE use_case_id = %s AND taken_back_at IS NULL",
        (uow.now, use_case_id),
    )
