"""n8n keeps no ended test run to retry (ADR 0061, amended 6 Dec 2026, B1). n8n's own Retry of a
failed execution isn't a run by hand, so n8n runs the blocks after the failed one for real, pins
or not. Once a test run has ended, a deploy's, a draft's, a change's, a fix's or a live
workflow's, the platform reads n8n's record of each of its executions, keeps it, and deletes the
execution in its n8n. What read n8n's record before reads the kept copy after. A live run's
execution is never deleted, nor one n8n still runs or waits in. Each delete is logged, and one
that fails is tried again after a short wait."""

import asyncio
import contextlib
import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import Any, Literal, LiteralString, Protocol

from psycopg.types.json import Jsonb

from platform_api.db import Database
from platform_api.orchestration.n8n_run_view import ENDED
from platform_api.shared import RunId

log = logging.getLogger(__name__)

type TestExecutionStep = Literal["deleted"]
"""What the platform logs of an ended test run's execution, one row each."""

ENDED_IN_N8N = frozenset({"success", "error", "crashed", "canceled"})
"""n8n's statuses for an execution that ended. One still new, running or waiting stays."""
RETRY_AFTER = timedelta(seconds=30)
"""How long a delete that failed waits before it is tried again."""
STILL_RUNNING_AGAIN = timedelta(minutes=5)
"""How long the sweep waits to read again an execution n8n still runs or waits in."""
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


class KeptExecutions:
    """The copy of n8n's record the platform kept of each ended test run's execution, read when
    n8n no longer has it."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def kept(self, execution_id: str) -> Mapping[str, Any] | None:
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT record FROM orchestration.ended_test_executions"
                    " WHERE execution_id = %s AND record IS NOT NULL",
                    (execution_id,),
                )
            ).fetchone()
        return None if row is None else row["record"]


_DUE: LiteralString = """
SELECT e.execution_id, e.run_id FROM orchestration.executions e
JOIN orchestration.runs r ON r.run_id = e.run_id
LEFT JOIN orchestration.ended_test_executions k ON k.execution_id = e.execution_id
WHERE r.state = ANY(%s)
  AND (r.spec ->> 'test' = 'true' OR r.spec ->> 'stops_at_gate' = 'true')
  AND jsonb_typeof(r.spec -> 'n8n') = 'object'
  AND (k.execution_id IS NULL
       OR (k.deleted_at IS NULL AND (k.next_try_at IS NULL OR k.next_try_at <= %s)))
ORDER BY e.linked_at, e.execution_id
LIMIT %s
"""


class EndedTestRuns:
    def __init__(self, db: Database, n8n: HeldExecutions) -> None:
        self._db = db
        self._n8n = n8n

    async def sweep(self) -> list[str]:
        """Deletes in n8n each execution of a test run that ended, once its record is kept.
        The executions it deleted."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(_DUE, (sorted(ENDED), self._db.clock(), AT_MOST))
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
                    "could not delete execution %s of test run %s in n8n, tried again in %s: %s",
                    execution_id,
                    run_id,
                    RETRY_AFTER,
                    error,
                )
        return deleted

    async def _one(self, execution_id: str, run_id: RunId) -> bool:
        held = await self._n8n.execution_as_held(execution_id)
        if held is None:
            await self._gone(execution_id, run_id)
            log.info("execution %s of test run %s: n8n no longer held it", execution_id, run_id)
            return False
        if held.get("status") not in ENDED_IN_N8N:
            await self._later(execution_id, run_id)
            return False
        await self._keep(execution_id, run_id, held)
        await self._n8n.delete_execution(execution_id)
        await self._gone(execution_id, run_id)
        log.info(
            "deleted execution %s of test run %s in n8n, its record kept", execution_id, run_id
        )
        return True

    async def _keep(self, execution_id: str, run_id: RunId, held: Mapping[str, Any]) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.ended_test_executions"
                " (execution_id, run_id, record, kept_at) VALUES (%s, %s, %s, %s)"
                " ON CONFLICT (execution_id) DO UPDATE SET record = EXCLUDED.record,"
                " kept_at = EXCLUDED.kept_at",
                (execution_id, run_id, Jsonb(dict(held)), uow.now),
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
                " VALUES (%s, %s, 1, %s, %s)"
                " ON CONFLICT (execution_id) DO UPDATE SET"
                " tries = orchestration.ended_test_executions.tries + 1,"
                " last_error = EXCLUDED.last_error, next_try_at = EXCLUDED.next_try_at",
                (execution_id, run_id, why[:500], uow.now + RETRY_AFTER),
            )

    async def sweep_forever(self, stop: asyncio.Event, every: timedelta = SWEEP_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.sweep()
            except Exception:
                log.exception("the sweep of ended test runs' executions failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())
