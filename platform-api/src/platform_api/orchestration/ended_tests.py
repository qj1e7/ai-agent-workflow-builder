"""n8n keeps no ended test run to retry (ADR 0061, amended 6 Dec 2026, B1). n8n's own Retry of a
failed execution isn't a run by hand, so n8n runs the blocks after the failed one for real, pins
or not. Once a test run has ended, a deploy's, a draft's, a change's, a fix's or a live
workflow's, the platform reads n8n's record of each of its executions, keeps it, and deletes the
execution in its n8n. What read n8n's record before reads the kept copy after. A live run's
execution is never deleted, nor one n8n still runs or waits in, nor one whose record names another
workflow or another start item than the run's. Each delete is logged, and one that fails is tried
again after a short wait. A test run's execution is known from when n8n names it at the start, so
one that ends before any block of ours calls is deleted too.

The copy holds only what those readers read (`n8n.kept_form`), never what the test run read, and
goes once it is as old as n8n keeps an execution, EXECUTIONS_DATA_MAX_AGE hours (the security
review of B1). The delete's log stays."""

import asyncio
import contextlib
import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any, Final, Literal, LiteralString, Protocol

from psycopg.types.json import Jsonb

from platform_api.db import Connection, Database
from platform_api.orchestration.n8n import ExecutionRecord, kept_form, start_nonce_of
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_calls import CLOCKS_DIFFER, N8N_BEHIND_AT_MOST
from platform_api.orchestration.n8n_run_view import ENDED
from platform_api.shared import N8nExecutionId, RunId

log = logging.getLogger(__name__)

type TestExecutionStep = Literal["deleted"]
"""What the platform logs of an ended test run's execution, one row each."""

NOT_ITS_OWN = "not this run’s execution"
"""Why the sweep left an execution alone: n8n's record of that id names another workflow, mode
or start item than the run's, as after n8n was made afresh while the platform kept its data."""
BY_HAND: Final = frozenset({"manual", "retry"})
"""The modes of a test run's execution: n8n runs a test by hand, and n8n's own Retry of one."""
ENDED_IN_N8N = frozenset({"success", "error", "crashed", "canceled"})
"""n8n's statuses for an execution that ended. One still new, running or waiting stays, and so
does one whose status n8n says is unknown: it is read again soon, never deleted on a guess."""
RETRY_AFTER = timedelta(seconds=30)
"""How long a delete that failed first waits before it is tried again. Each try after waits
twice as long as the one before, up to 64 times this."""
LONGEST_WAIT = 64
STILL_RUNNING_AGAIN = timedelta(seconds=15)
"""How long the sweep waits to read again an execution n8n hadn't ended, one cheap read: a run
can end at the platform a moment before n8n ends its execution, as at a deadline, and a failed
one has Retry in n8n until it is gone (the Fable review of D5, m2)."""
SWEEP_EVERY = timedelta(seconds=15)
AT_MOST = 50
"""Executions one sweep takes, the longest ended first."""


class HeldExecutions(Protocol):
    """The platform's key on its n8n, for this sweep only."""

    async def execution_as_held(self, execution_id: str) -> Mapping[str, Any] | None:
        """n8n's record of the execution with its data, as n8n sends it. None when n8n no
        longer holds it."""
        ...

    async def delete_execution(self, execution_id: str) -> bool:
        """True once n8n deleted it, False when n8n no longer held it."""
        ...

    async def carrying(
        self, workflow_id: str, nonce: str, since: datetime, modes: frozenset[str]
    ) -> list[ExecutionRecord]:
        """Every execution of the workflow in `modes` since then that carries this start."""
        ...


class KeptExecutions:
    """The copy of n8n's record the platform kept of each ended test run's execution, read when
    n8n no longer has it."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def kept(self, execution_id: str) -> Mapping[str, Any] | None:
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT record FROM orchestration.kept_executions WHERE execution_id = %s",
                    (execution_id,),
                )
            ).fetchone()
        return None if row is None else row["record"]


async def named(conn: Connection, execution_id: str, run_id: RunId, at: datetime) -> None:
    """n8n named a test run's execution as it started it, before any block called, so the sweep
    finds it even when the run ends before one of ours calls: a workflow of n8n's own blocks
    only, an early failure, or the run's deadline (the Fable review of D5, B1). It never links
    the execution for the first call's version check.

    n8n made afresh while the platform kept its database gives ids again. An id another run
    held is this run's now: its row starts over, and the other run's kept copy goes, so the new
    execution is swept (the Fable re-check of D5, N3)."""
    await conn.execute(
        "DELETE FROM orchestration.kept_executions k USING orchestration.ended_test_executions t"
        " WHERE k.execution_id = t.execution_id AND t.execution_id = %s AND t.run_id <> %s",
        (execution_id, run_id),
    )
    await conn.execute(
        "INSERT INTO orchestration.ended_test_executions (execution_id, run_id, named_at)"
        " VALUES (%s, %s, %s) ON CONFLICT (execution_id) DO UPDATE SET"
        " run_id = EXCLUDED.run_id, named_at = EXCLUDED.named_at, kept_at = NULL,"
        " deleted_at = NULL, tries = 0, last_error = NULL, next_try_at = NULL, left_at = NULL"
        " WHERE orchestration.ended_test_executions.run_id <> EXCLUDED.run_id",
        (execution_id, run_id, at),
    )


_UNNAMED: LiteralString = """
SELECT s.nonce, s.run_id, s.n8n_workflow_id, s.issued_at, s.expires_at
FROM orchestration.starts s JOIN orchestration.runs r ON r.run_id = s.run_id
WHERE s.kind = 'test' AND s.used_at IS NULL AND s.lapsed_at IS NULL
  AND r.state = ANY(%s) AND jsonb_typeof(r.spec -> 'n8n') = 'object'
ORDER BY s.issued_at
LIMIT %s
"""
"""Each start of an ended test run's draft run that no execution used and that hasn't lapsed:
n8n may have run the draft from it while its answer was lost (the Fable re-check of D5, N1)."""

_DUE: LiteralString = """
WITH known AS (
    SELECT execution_id, run_id, linked_at AS since FROM orchestration.executions
    UNION ALL
    SELECT execution_id, run_id, named_at FROM orchestration.ended_test_executions
    WHERE named_at IS NOT NULL
), each_once AS (
    SELECT DISTINCT ON (execution_id) execution_id, run_id, since FROM known
    ORDER BY execution_id, since DESC, run_id DESC
)
SELECT x.execution_id, x.run_id FROM each_once x
JOIN orchestration.runs r ON r.run_id = x.run_id
LEFT JOIN orchestration.ended_test_executions k ON k.execution_id = x.execution_id
WHERE r.state = ANY(%s)
  AND (r.spec ->> 'test' = 'true' OR r.spec ->> 'stops_at_gate' = 'true')
  AND jsonb_typeof(r.spec -> 'n8n') = 'object'
  AND (k.execution_id IS NULL
       OR (k.deleted_at IS NULL AND k.left_at IS NULL
           AND (k.next_try_at IS NULL OR k.next_try_at <= %s)))
ORDER BY COALESCE(k.next_try_at, x.since), x.execution_id
LIMIT %s
"""
"""Each execution of an ended test run that n8n named at its start or that a block's first call
linked, not yet deleted in n8n, and due, the longest due first, so deletes that keep failing
never fill every sweep (the Fable review of D5, m3). An id two runs claim, as n8n made afresh
gives ids again, is the newest claim's (N3). The delete still checks n8n's record carries
that run's own start, so a wrong claim is left, never deleted."""


def _stopped_at(held: Mapping[str, Any]) -> datetime | None:
    """When n8n says the execution stopped, or None when it says nothing readable."""
    said = held.get("stoppedAt")
    if not isinstance(said, str):
        return None
    try:
        stopped = datetime.fromisoformat(said)
    except ValueError:
        return None
    return stopped if stopped.tzinfo is not None else None


class EndedTestRuns:
    def __init__(
        self, db: Database, n8n: HeldExecutions, keep_for: timedelta, at_most: int = AT_MOST
    ) -> None:
        """`keep_for`: how long n8n keeps an execution, EXECUTIONS_DATA_MAX_AGE. `at_most`: the
        executions one sweep takes."""
        self._db = db
        self._n8n = n8n
        self._keep_for = keep_for
        self._at_most = at_most

    async def sweep(self) -> list[str]:
        """Deletes in n8n each execution of a test run that ended, once its record is kept, and
        each kept record as old as n8n keeps an execution. The executions it deleted in n8n."""
        await self._prune()
        await self._name_unnamed()
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(_DUE, (sorted(ENDED), self._db.clock(), self._at_most))
            ).fetchall()
        deleted: list[str] = []
        for row in rows:
            execution_id, run_id = str(row["execution_id"]), RunId(row["run_id"])
            try:
                if await self._one(execution_id, run_id):
                    deleted.append(execution_id)
            except Exception as error:
                await self._failed(execution_id, run_id, str(error) or type(error).__name__)
                log.warning(
                    "could not delete execution %s of test run %s in n8n, tried again later: %s",
                    execution_id,
                    run_id,
                    error,
                )
        return deleted

    async def _name_unnamed(self) -> None:
        """Names each execution n8n ran by hand or retried from a start of an ended test run
        that the platform never recorded, as when n8n ran the draft but its answer was lost and
        the run ended before a try claimed it, so the sweep deletes it too. The start is then
        done with, as the trigger's sweep is with one it linked, and one n8n holds nothing of
        lapses once n8n could no longer take it (the Fable re-check of D5, N1)."""
        async with self._db.connection("orchestration") as conn:
            starts = await (await conn.execute(_UNNAMED, (sorted(ENDED), self._at_most))).fetchall()
        for start in starts:
            try:
                await self._name_from(start)
            except Exception as error:
                log.warning(
                    "could not look in n8n for the executions of start %s of test run %s,"
                    " so the sweep looks again: %s",
                    start["nonce"],
                    start["run_id"],
                    error,
                )

    async def _name_from(self, start: Mapping[str, Any]) -> None:
        since = start["issued_at"] - N8N_BEHIND_AT_MOST
        found = await self._n8n.carrying(start["n8n_workflow_id"], start["nonce"], since, BY_HAND)
        book = CallBook()
        async with self._db.transaction("orchestration") as uow:
            for record in found:
                await named(uow.conn, record.id, RunId(start["run_id"]), uow.now)
                log.info(
                    "named execution %s of test run %s, which n8n ran from its start %s",
                    record.id,
                    start["run_id"],
                    start["nonce"],
                )
            if found:
                await book.use_start(uow, start["nonce"], N8nExecutionId(found[0].id))
            elif uow.now > start["expires_at"] + CLOCKS_DIFFER + N8N_BEHIND_AT_MOST:
                await book.lapse(uow, start["nonce"])

    async def _one(self, execution_id: str, run_id: RunId) -> bool:
        held = await self._n8n.execution_as_held(execution_id)
        if held is None:
            await self._gone(execution_id, run_id)
            log.info("execution %s of test run %s: n8n no longer held it", execution_id, run_id)
            return False
        if held.get("status") not in ENDED_IN_N8N:
            await self._later(execution_id, run_id)
            return False
        if not await self._its_own(run_id, held):
            await self._left(execution_id, run_id)
            log.warning(
                "left execution %s in n8n: it is not test run %s's, so it was not deleted",
                execution_id,
                run_id,
            )
            return False
        await self._keep(execution_id, run_id, held)
        await self._n8n.delete_execution(execution_id)
        await self._gone(execution_id, run_id)
        log.info(
            "deleted execution %s of test run %s in n8n, its record kept", execution_id, run_id
        )
        return True

    async def _keep(self, execution_id: str, run_id: RunId, held: Mapping[str, Any]) -> None:
        """Keeps the copy, aged from when n8n says the execution stopped, as n8n ages it. A try
        again after a refused delete never makes it younger, and a copy as old as n8n keeps an
        execution is not kept (the Fable review of D5, m4)."""
        async with self._db.transaction("orchestration") as uow:
            stopped = min(_stopped_at(held) or uow.now, uow.now)
            await uow.conn.execute(
                "INSERT INTO orchestration.ended_test_executions"
                " (execution_id, run_id, kept_at) VALUES (%s, %s, %s)"
                " ON CONFLICT (execution_id) DO UPDATE SET kept_at ="
                " COALESCE(orchestration.ended_test_executions.kept_at, EXCLUDED.kept_at)",
                (execution_id, run_id, uow.now),
            )
            if stopped <= uow.now - self._keep_for:
                return
            await uow.conn.execute(
                "INSERT INTO orchestration.kept_executions"
                " (execution_id, record, kept_at, stopped_at) VALUES (%s, %s, %s, %s)"
                " ON CONFLICT (execution_id) DO UPDATE SET record = EXCLUDED.record",
                (execution_id, Jsonb(kept_form(held)), uow.now, stopped),
            )

    async def _its_own(self, run_id: RunId, held: Mapping[str, Any]) -> bool:
        """n8n's record names the run's workflow, a run by hand or n8n's retry of one, and the
        start item the platform gave this run (the Fable review of D5, m1)."""
        nonce = start_nonce_of(held)
        if nonce is None or held.get("mode") not in BY_HAND:
            return False
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT 1 FROM orchestration.starts"
                    " WHERE nonce = %s AND run_id = %s AND n8n_workflow_id = %s",
                    (nonce, run_id, str(held.get("workflowId"))),
                )
            ).fetchone()
        return row is not None

    async def _left(self, execution_id: str, run_id: RunId) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.ended_test_executions"
                " (execution_id, run_id, last_error, left_at) VALUES (%s, %s, %s, %s)"
                " ON CONFLICT (execution_id) DO UPDATE SET last_error = EXCLUDED.last_error,"
                " left_at = EXCLUDED.left_at, next_try_at = NULL",
                (execution_id, run_id, NOT_ITS_OWN, uow.now),
            )

    async def _prune(self) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "DELETE FROM orchestration.kept_executions WHERE stopped_at <= %s",
                (uow.now - self._keep_for,),
            )

    async def _gone(self, execution_id: str, run_id: RunId) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.ended_test_executions"
                " (execution_id, run_id, deleted_at) VALUES (%s, %s, %s)"
                " ON CONFLICT (execution_id) DO UPDATE SET deleted_at = EXCLUDED.deleted_at,"
                " next_try_at = NULL",
                (execution_id, run_id, uow.now),
            )

    async def _later(self, execution_id: str, run_id: RunId) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.ended_test_executions"
                " (execution_id, run_id, next_try_at) VALUES (%s, %s, %s)"
                " ON CONFLICT (execution_id) DO UPDATE SET next_try_at = EXCLUDED.next_try_at",
                (execution_id, run_id, uow.now + STILL_RUNNING_AGAIN),
            )

    async def _failed(self, execution_id: str, run_id: RunId, why: str) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.ended_test_executions"
                " (execution_id, run_id, tries, last_error, next_try_at)"
                " VALUES (%(id)s, %(run)s, 1, %(why)s, %(now)s + %(wait)s)"
                " ON CONFLICT (execution_id) DO UPDATE SET"
                " tries = orchestration.ended_test_executions.tries + 1,"
                " last_error = EXCLUDED.last_error,"
                " next_try_at = %(now)s + %(wait)s"
                "   * least(power(2, orchestration.ended_test_executions.tries), %(longest)s)",
                {
                    "id": execution_id,
                    "run": run_id,
                    "why": why[:500],
                    "now": uow.now,
                    "wait": RETRY_AFTER,
                    "longest": LONGEST_WAIT,
                },
            )

    async def sweep_forever(self, stop: asyncio.Event, every: timedelta = SWEEP_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.sweep()
            except Exception:
                log.exception("the sweep of ended test runs' executions failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())
