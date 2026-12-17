"""The daily live check's records (ADR 0067, section 4): each live workflow's record in use, and
the state of its live check, which raises the workflow's one Needs you row
(builder.deploys.live_check).

Orchestration may not import the builder, so its daily check asks through its LiveCheckRecords
port, and wiring hands it this. Each call is a short transaction of its own, and none is open
while a system is asked. What the state means is orchestration's (`live_check_daily`)."""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Final, Protocol

from psycopg.rows import DictRow

from platform_api.builder.checks_before_deploy import LiveLine
from platform_api.builder.deploys import Deploy, live_check_of_use_case, live_checks_due
from platform_api.db import Database, UnitOfWork, json
from platform_api.orchestration import (
    LiveCheckDue,
    LiveCheckFound,
    LiveCheckState,
    after_reading,
    live_check_json,
    live_check_state,
)

ROW_WAIT: Final = timedelta(seconds=2)
"""How long keeping a reading or a stop waits for the record's row, held by a deploy or another
reading, before it gives up and raises: a run's first call waits on it, so a held row never
stalls the run. A reading not kept is made again at the next check."""


class KeptLines(Protocol):
    async def get(self, deploy_id: str) -> Deploy | None: ...

    async def live_lines(self, deploy: Deploy) -> tuple[LiveLine, ...]:
        """The record's write lines, made from its version the first time a check needs them
        when it keeps none yet (`Deploys.live_lines`)."""
        ...


class LiveCheckRows:
    def __init__(
        self, db: Database, lines: KeptLines | None = None, *, row_wait: timedelta = ROW_WAIT
    ) -> None:
        self._db = db
        self._lines = lines
        self._row_wait = f"{int(row_wait.total_seconds() * 1000)}ms"

    async def claim_due(self, now: datetime, until: datetime, limit: int) -> list[LiveCheckDue]:
        async with self._db.transaction("builder") as uow:
            claimed = await live_checks_due(uow.conn, now, until, limit)
        return [
            LiveCheckDue(deploy.deploy_id, await self._lines_of(deploy), live_check_state(kept))
            for deploy, kept in claimed
        ]

    async def claim_use_case(self, use_case_id: str, until: datetime) -> LiveCheckDue | None:
        """The record in use of one live workflow, claimed until `until`, due or not."""
        async with self._db.transaction("builder") as uow:
            claimed = await live_check_of_use_case(uow.conn, use_case_id, until)
        if claimed is None:
            return None
        deploy, kept = claimed
        return LiveCheckDue(deploy.deploy_id, await self._lines_of(deploy), live_check_state(kept))

    async def lines(self, record: str) -> tuple[LiveLine, ...] | None:
        """The write lines of a record, as a run's start checks them (ADR 0067, section 5). None
        when there is no such record, or none can be made for it, which stops the run: an empty
        tuple would let it go on with nothing asked. Read in a short transaction of its own,
        which has ended before any system is asked."""
        async with self._db.transaction("builder") as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT live_lines FROM builder.deploys WHERE deploy_id = %s", (record,)
                )
            ).fetchone()
        if row is None:
            return None
        if row["live_lines"] is not None:
            return tuple(row["live_lines"])
        deploy = None if self._lines is None else await self._lines.get(record)
        if deploy is None:
            return None  # Gone between the two reads, or its lines can't be made here.
        return await self._lines_of(deploy)

    async def systems(self, record: str) -> tuple[str, ...]:
        """The names of the systems a record says its version uses. None for a record from before
        records named them."""
        async with self._db.transaction("builder") as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT systems FROM builder.deploys WHERE deploy_id = %s", (record,)
                )
            ).fetchone()
        return () if row is None else tuple(s["system"] for s in row["systems"] or ())

    async def _lines_of(self, deploy: Deploy) -> tuple[LiveLine, ...]:
        if deploy.live_lines is not None:
            return deploy.live_lines
        return () if self._lines is None else await self._lines.live_lines(deploy)

    async def found(self, record: str, found: LiveCheckFound, now: datetime) -> None:
        """Under the record's row lock, so a run's stop kept meanwhile isn't lost. Raises when
        the row is held longer than its short wait."""
        async with self._db.transaction("builder") as uow:
            row = await self._locked(uow, record)
            if row is not None:
                kept = live_check_state(row["live_check"])
                await _keep(uow, record, after_reading(kept, found, now))

    async def stopped(self, record: str, run_id: str) -> None:
        """Raises when the record's row is held longer than its short wait."""
        async with self._db.transaction("builder") as uow:
            row = await self._locked(uow, record)
            if row is not None:
                kept = live_check_state(row["live_check"]) or LiveCheckState()
                await _keep(uow, record, replace(kept, stopped_run=run_id))

    async def _locked(self, uow: UnitOfWork, record: str) -> DictRow | None:
        """The record's row, locked until the transaction ends. None when there is no such
        record. Waits at most ROW_WAIT for it, then raises LockNotAvailable."""
        await uow.conn.execute("SELECT set_config('lock_timeout', %s, true)", (self._row_wait,))
        return await (
            await uow.conn.execute(
                "SELECT live_check FROM builder.deploys WHERE deploy_id = %s FOR UPDATE",
                (record,),
            )
        ).fetchone()


async def _keep(uow: UnitOfWork, record: str, state: LiveCheckState) -> None:
    await uow.conn.execute(
        "UPDATE builder.deploys SET live_check = %s WHERE deploy_id = %s",
        (json(live_check_json(state)), record),
    )
