"""What our records say happened between the last run of a workflow that worked and a run of it
that stopped (#516, step 3): the two runs, each connection saved in between, and what their steps
passed on."""

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal, Protocol

import httpx

from platform_api.db import Database, UnitOfWork
from platform_api.orchestration.confirmations import ConfirmationDecision
from platform_api.orchestration.inputs_compared import (
    InputsCompared,
    N8nSilent,
    NotKept,
    inputs_compared,
)
from platform_api.orchestration.n8n import N8nError
from platform_api.orchestration.n8n_credentials import KeyPart, answered, key_saved
from platform_api.orchestration.runs import Failed
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.system_catalogue import CATALOGUE
from platform_api.orchestration.teams_setup import TellPart, tell_renewed, tell_saved
from platform_api.shared import N8nExecutionId, RunId, UseCaseId, acting_name

log = logging.getLogger(__name__)

N8N_WAIT_SECONDS: Final = 10.0
"""A person is waiting on the page, so a slow n8n is said as one that didn't answer."""

TELL_POSTS: Final = "Teams posts"
AI_MODEL: Final = "The AI model"


@dataclass(frozen=True)
class RanOnce:
    """A run, and the version its last execution ran. A retry replaces the execution."""

    run_id: RunId
    use_case_id: UseCaseId
    version: int
    """The workflow's version when the run started."""
    started_at: datetime
    last_at: datetime
    """When the run last changed, so when it stopped for one that stopped."""
    execution_id: N8nExecutionId | None
    n8n_version_id: str | None
    deploy_record: str | None


@dataclass(frozen=True)
class RunPair:
    stopped: RanOnce
    worked: RanOnce | None
    """The last run of the workflow that finished before it, or None when none ever did."""


@dataclass(frozen=True)
class NotStopped:
    """The run is still going, ended some other way, or was a test run, which follows a draft."""


@dataclass(frozen=True)
class ConnectionSaved:
    connection: str
    """As the workflow report names the system, or TELL_POSTS or AI_MODEL."""
    parts: tuple[KeyPart | TellPart, ...]
    """What changed, or nothing when the system was added."""
    by: str | None
    """Who saved it, as the settings history names them, with Act as (ADR 0069)."""
    at: datetime


class HeldExecutions(Protocol):
    async def as_held(self, execution_id: N8nExecutionId) -> Mapping[str, Any] | None: ...


class SinceItWorked:
    def __init__(self, db: Database, executions: HeldExecutions | None) -> None:
        self._db = db
        self._executions = executions
        self._store = Store()

    async def run(self, run_id: RunId) -> RunPair | NotStopped | None:
        """None when the platform has no such run."""
        async with self._db.transaction("orchestration") as uow:
            record = await self._store.load_run(uow, run_id)
            if record is None:
                return None
            spec = record.spec
            tested = spec.test or spec.stops_at_gate or spec.beside
            if not isinstance(record.state, Failed) or tested:
                return NotStopped()
            last = await self._store.last_finished(uow, spec.use_case_id, run_id)
            worked = None if last is None else await self._store.load_run(uow, last[0])
            return RunPair(
                await _ran_once(uow, record),
                None if worked is None else await _ran_once(uow, worked),
            )

    async def connections(self, since: datetime, until: datetime) -> tuple[ConnectionSaved, ...]:
        """Each connection saved in between, newest first. A line that asks for a change, or ends
        such a request, changed nothing, so it is left out."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    _SAVED,
                    {
                        "since": since,
                        "until": until,
                        "confirmed": ConfirmationDecision.CONFIRMED.value,
                    },
                )
            ).fetchall()
            renewed = await tell_renewed(conn)
        renewed_at = None if renewed is None else renewed[1]
        saved = (_saved(row, renewed_at) for row in rows)
        return tuple(each for each in saved if each is not None)

    async def inputs(self, stopped: RanOnce, worked: RanOnce) -> InputsCompared:
        """What the two runs' steps passed on, from n8n's own records. They are compared in memory,
        and only counts, types and the fields the settings name come back."""
        if stopped.execution_id is None:
            # It stopped before n8n started it, so it read nothing.
            return InputsCompared()
        if self._executions is None:
            return InputsCompared(unknown=(N8nSilent(),))
        if worked.execution_id is None:
            return InputsCompared(unknown=(NotKept("worked"),))
        try:
            async with asyncio.timeout(N8N_WAIT_SECONDS):
                then, now = await asyncio.gather(
                    self._executions.as_held(worked.execution_id),
                    self._executions.as_held(stopped.execution_id),
                )
        except (N8nError, httpx.HTTPError) as error:
            log.warning("n8n didn't give the two runs to compare: %s", answered(error))
            return InputsCompared(unknown=(N8nSilent(),))
        except TimeoutError:
            log.warning("n8n didn't give the two runs to compare in %s seconds", N8N_WAIT_SECONDS)
            return InputsCompared(unknown=(N8nSilent(),))
        if then is None or now is None:
            gone: Literal["stopped", "worked"] = "stopped" if now is None else "worked"
            return InputsCompared(unknown=(NotKept(gone),))
        return inputs_compared(then, now)


_SAVED: Final = """
    SELECT s.changed_at, s.area, s.summary, p.display, s.changed_by_real,
        r.display AS real_display
    FROM orchestration.settings_changes s
    LEFT JOIN orchestration.confirmations c ON c.id = s.confirmation_id
    LEFT JOIN orchestration.people p ON p.id = s.changed_by
    LEFT JOIN orchestration.people r ON r.id = s.changed_by_real
    WHERE s.area IN ('systems', 'model') AND s.changed_at > %(since)s AND s.changed_at <= %(until)s
        AND (s.confirmation_id IS NULL
            OR (s.confirmed_by IS NOT NULL AND c.decision = %(confirmed)s))
    ORDER BY s.id DESC
"""


async def _ran_once(uow: UnitOfWork, record: RunRecord) -> RanOnce:
    last = await (
        await uow.conn.execute(
            "SELECT execution_id, version_id, deploy_record FROM orchestration.executions"
            " WHERE run_id = %s ORDER BY linked_at DESC LIMIT 1",
            (record.run_id,),
        )
    ).fetchone()
    return RanOnce(
        record.run_id,
        record.spec.use_case_id,
        record.spec.use_case_version,
        record.started_at,
        record.updated_at,
        None if last is None else N8nExecutionId(last["execution_id"]),
        None if last is None else last["version_id"],
        None if last is None else last["deploy_record"],
    )


def _saved(row: Mapping[str, Any], tell_renewed_at: datetime | None) -> ConnectionSaved | None:
    real = None if row["changed_by_real"] is None else row["real_display"] or "Someone"
    by = None if row["display"] is None else acting_name(row["display"], real)
    at = row["changed_at"]
    if row["area"] == "model":
        return ConnectionSaved(AI_MODEL, ("settings",), by, at)
    if (key := key_saved(row["summary"])) is not None:
        return ConnectionSaved(_SAID.get(key.name, key.name), key.parts, by, at)
    # A renewal's line names only the flow, so when it was saved says whose renewal it is.
    tell = tell_saved(row["summary"]) or ("address" if at == tell_renewed_at else None)
    return None if tell is None else ConnectionSaved(TELL_POSTS, (tell,), by, at)


_SAID: Final = {system.name: system.said for system in CATALOGUE.values()}
