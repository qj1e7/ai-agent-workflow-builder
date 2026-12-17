"""The credential sweep, seen from the workflows (ENGINE-PLAN E17, ADR 0045 section 2).

Every minute the platform deletes every key in n8n it did not make, and makes its own again where
they are gone or changed. Its own keys never leave its project. This module says what that means
for the workflows: every workflow in the platform's own n8n project whose published version has a
stop n8n would run past or before the platform's first call (`platform_stops`), such as a key the
platform did not make or one no longer bound to its host, is taken off in n8n, and marked Needs a
fix when a use case names it. In the platform's project n8n lets a workflow use every key there
is, so no such version stays live there, whoever published it and however it got there. A risk
note never takes a workflow off, and neither does one of the platform's own keys that n8n is
without for now, as while a save renews it. Nothing is deleted.

Once a day it also plants a key of its own making that it does not record as its own, which the
next sweep must delete within a minute, as the self-test of the whole guard.
"""

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Protocol

import httpx
import psycopg

from platform_api.db import Database
from platform_api.orchestration import (
    KeyRemoved,
    ListedWorkflow,
    MadeKey,
    N8nError,
    PlatformAddresses,
    answered,
    platform_stops,
)

log = logging.getLogger(__name__)

SWEEP_EVERY = timedelta(seconds=60)
MARK_WAIT = "SET LOCAL lock_timeout = '5s'"
"""A mark waits on a workflow's row this long at most, so a lock cycle fails, and the next sweep
runs, in place of hanging."""
TAKEN_OFF = (
    "The version published in n8n can’t run on this platform now, such as with a key the "
    "platform no longer holds, so the platform took it off in n8n. Deploy it to live again."
)
OFF_IN_N8N = (
    "It is on here, but n8n has it off, so it does not run. Pause it and resume it to put it "
    "back on, or open it in n8n to see why."
)
STILL_ON = (
    "The version published in n8n can’t run on this platform now, and n8n did not take it off "
    "when asked. The platform tries again each minute."
)


class Keys(Protocol):
    async def sweep(self) -> list[KeyRemoved]: ...

    async def ours(self) -> dict[str, MadeKey]: ...

    async def plant(self) -> str | None: ...


class Spaces(Protocol):
    async def platform_project(self) -> str | None: ...

    async def workflows_in(self, project_id: str) -> list[ListedWorkflow]: ...

    async def kept(self, workflow_id: str, version_id: str) -> dict[str, Any] | None: ...

    async def go_off(self, workflow_id: str) -> None: ...


@dataclass(frozen=True)
class KeysSwept:
    removed: tuple[KeyRemoved, ...]
    taken_off: tuple[str, ...]
    """The workflows in the platform's project taken off in n8n, each named by a use case marked
    Needs a fix."""


class KeySweep:
    def __init__(self, db: Database, keys: Keys, n8n: Spaces, addresses: PlatformAddresses) -> None:
        self._db = db
        self._keys = keys
        self._n8n = n8n
        self._addresses = addresses
        self._lock = asyncio.Lock()

    async def sweep(self) -> KeysSwept:
        """Takes off first, so a mark that waits on a row never keeps a stopped version live.
        Marks wait at most MARK_WAIT, and one that waits too long is made at the next sweep."""
        async with self._lock:
            removed = await self._keys.sweep()
            taken_off = await self._take_off()
            try:
                await self._keys.plant()
            except (N8nError, httpx.HTTPError) as error:
                log.warning(
                    "the sweep's daily self-test did not start: %s, %s",
                    type(error).__name__,
                    answered(error),
                )
            return KeysSwept(tuple(removed), tuple(taken_off))

    async def sweep_forever(self, stop: asyncio.Event, every: timedelta = SWEEP_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.sweep()
            except Exception:
                log.exception("the credential sweep failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())

    async def _take_off(self) -> list[str]:
        """Each workflow in the platform's project whose published version has a stop n8n would
        run whatever the platform says, named by a use case or not, is taken off in n8n. A use
        case that names it is marked Needs a fix. One whose published version n8n can't show
        counts too."""
        home = await self._n8n.platform_project()
        if home is None:
            return []
        taken: list[str] = []
        stuck: list[str] = []
        listed_home = await self._n8n.workflows_in(home)
        # After the list, so the key of a workflow that went live by then is among them.
        ours = await self._keys.ours()
        for listed in listed_home:
            workflow = listed.workflow
            if workflow.active_version_id is None:
                continue
            try:
                live = listed.live or await self._n8n.kept(workflow.id, workflow.active_version_id)
            except (N8nError, httpx.HTTPError) as error:
                log.warning("n8n did not show the live version of %s: %s", workflow.id, error)
                live = None
            if live is not None and not platform_stops(live, ours, self._addresses):
                continue
            try:
                await self._n8n.go_off(workflow.id)
            except (N8nError, httpx.HTTPError) as error:
                log.error("could not take %s off in n8n: %s", workflow.id, answered(error))
                stuck.append(workflow.id)
                continue
            log.warning("took %s off in n8n: it has a stop n8n would run past", workflow.id)
            taken.append(workflow.id)
        live = [w.workflow.id for w in listed_home if w.workflow.active_version_id is not None]
        off = [w.workflow.id for w in listed_home if w.workflow.active_version_id is None]
        checked = [w for w in live if w not in taken and w not in stuck]
        await self._mark_off(taken, stuck, [*off, *taken, *stuck], checked)
        return taken

    async def _mark_off(
        self, taken: list[str], stuck: list[str], off: list[str], checked: list[str]
    ) -> None:
        """Marks from what n8n shows, not from what this process remembers: each workflow in the
        platform's project that the records say is on, and n8n has off, is marked Needs a fix, so
        it never shows as on and safe while it does not run. One taken off just now says why, and
        so does one n8n would not take off, which is tried again at the next sweep. One live again
        and checked loses that mark. A workflow paused, a draft or deleted is off on purpose, so it
        is left alone, and loses a mark that says it is on here. A row held too long is marked at
        the next sweep."""
        said = [*taken, *stuck]
        try:
            async with self._db.transaction("builder") as uow:
                await uow.conn.execute(MARK_WAIT)
                await uow.conn.execute(
                    "UPDATE builder.use_cases SET n8n_key_finding = CASE"
                    " WHEN n8n_workflow_id = ANY(%s) THEN %s WHEN n8n_workflow_id = ANY(%s) THEN %s"
                    " ELSE %s END, n8n_key_found_at = %s"
                    " WHERE n8n_workflow_id = ANY(%s) AND NOT draft AND paused_at IS NULL"
                    " AND changed_outside_at IS NULL"
                    " AND deleted_at IS NULL"
                    " AND deleted_in_n8n_at IS NULL"
                    " AND (n8n_key_finding IS NULL OR n8n_workflow_id = ANY(%s))",
                    (taken, TAKEN_OFF, stuck, STILL_ON, OFF_IN_N8N, uow.now, off, said),
                )
                await uow.conn.execute(
                    "UPDATE builder.use_cases SET n8n_key_finding = NULL, n8n_key_found_at = NULL"
                    " WHERE n8n_workflow_id = ANY(%s) AND NOT draft AND paused_at IS NULL"
                    " AND changed_outside_at IS NULL"
                    " AND deleted_at IS NULL"
                    " AND n8n_key_finding = ANY(%s)",
                    (checked, [TAKEN_OFF, OFF_IN_N8N, STILL_ON]),
                )
                await uow.conn.execute(
                    "UPDATE builder.use_cases SET n8n_key_finding = NULL, n8n_key_found_at = NULL"
                    " WHERE n8n_key_finding = %s"
                    " AND (draft OR paused_at IS NOT NULL OR changed_outside_at IS NOT NULL"
                    " OR deleted_at IS NOT NULL)",
                    (OFF_IN_N8N,),
                )
        except psycopg.errors.LockNotAvailable:
            log.error("a held row kept workflows n8n has off from being marked; next sweep")
