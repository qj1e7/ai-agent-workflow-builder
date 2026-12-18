"""What our records say happened between the last run of a workflow that worked and a run of it
that stopped (#516, step 3): the two runs, each connection saved in between, and what their steps
passed on."""

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal, Protocol, assert_never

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
from platform_api.orchestration.n8n_credentials import answered
from platform_api.orchestration.runs import Failed
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.system_catalogue import CATALOGUE
from platform_api.orchestration.systems_history import (
    LABELS,
    LineKind,
    PointsTo,
    PostsKind,
    read_systems_line,
)
from platform_api.orchestration.teams_setup import flow_end, renewals_shown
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
    stopped_at: str | None = None
    """The step it stopped at, by its name in n8n, when the stop names one."""
    live_check: bool = False
    """The live check stopped it before any step ran (ADR 0067)."""


@dataclass(frozen=True)
class RunPair:
    stopped: RanOnce
    worked: RanOnce | None
    """The last run of the workflow that finished before it, or None when none ever did."""


@dataclass(frozen=True)
class NotStopped:
    """The run is still going, ended some other way, or was a test run, which follows a draft."""


type SavedPart = Literal["address", "account", "key", "settings", "removed"]


@dataclass(frozen=True)
class Repointed:
    """Where a save's line says a connection pointed before it and after it. None means it
    pointed nowhere, and a place with no address means the line doesn't say."""

    was: PointsTo | None
    now: PointsTo | None


@dataclass(frozen=True)
class ConnectionSaved:
    connection: str
    """As the workflow report names the system, or TELL_POSTS or AI_MODEL."""
    parts: tuple[SavedPart, ...]
    """What changed, or nothing when the system or its key was added."""
    by: str | None
    """Who saved it, as the settings history names them, with Act as (ADR 0069). None for the
    platform's settings."""
    at: datetime
    moved: Repointed | None = None
    """None for a save that says nothing of where it points."""
    in_settings: bool = False
    """The platform's settings changed it, and no person on Settings did."""


@dataclass(frozen=True)
class SaveNotRead:
    """A line of the settings history that can't be read, or can't be tied to a connection."""

    connection: str | None
    """The one it may be about, or None when it may be about any."""
    by: str | None
    at: datetime


@dataclass(frozen=True)
class RenewalUnsure:
    """The platform made a key from its settings again, and couldn't tell if it was a new one."""

    connection: str
    by: str | None
    at: datetime


type Save = ConnectionSaved | SaveNotRead | RenewalUnsure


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

    async def saves(self, since: datetime) -> tuple[Save, ...]:
        """Each save of a connection since then, newest first. A line that asks for a change, or
        ends such a request, changed nothing, so it is left out."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    _SAVED, {"since": since, "confirmed": ConfirmationDecision.CONFIRMED.value}
                )
            ).fetchall()
            renewals = await renewals_shown(conn)
        found = (_saved(row, renewals) for row in rows)
        return tuple(each for each in found if each is not None)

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
    WHERE s.area IN ('systems', 'model') AND s.changed_at > %(since)s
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
    failure = record.state.failure if isinstance(record.state, Failed) else None
    return RanOnce(
        record.run_id,
        record.spec.use_case_id,
        record.spec.use_case_version,
        record.started_at,
        record.updated_at,
        None if last is None else N8nExecutionId(last["execution_id"]),
        None if last is None else last["version_id"],
        None if last is None else last["deploy_record"],
        None if failure is None else failure.block,
        failure is not None and failure.live_check is not None,
    )


_NOT_SAID: Final = PointsTo(None)


def _saved(row: Mapping[str, Any], renewals: Mapping[datetime, PostsKind]) -> Save | None:
    """None for a line about Teams posts that no workflow sends, or a sign-in that changed
    nothing."""
    real = None if row["changed_by_real"] is None else row["real_display"] or "Someone"
    by = None if row["display"] is None else acting_name(row["display"], real)
    at = row["changed_at"]
    if row["area"] == "model":
        return ConnectionSaved(AI_MODEL, ("settings",), by, at)
    line = read_systems_line(row["summary"])
    if line is None:
        return SaveNotRead(None, by, at)
    said = line.said
    if said.get("posts", LABELS["tell"]) != LABELS["tell"]:
        return None
    match line.kind:
        case LineKind.KEY_ADDED | LineKind.SIGN_IN_ADDED:
            moved = Repointed(_NOT_SAID, PointsTo.read(said["now"]))
            return ConnectionSaved(_SAID[said["system"]], (), by, at, moved)
        case LineKind.SIGN_IN_REFUSED | LineKind.SIGN_IN_APP_SET_UP | LineKind.SIGN_IN_APP_CHANGED:
            return None
        case LineKind.SIGN_IN_ENDED:
            return SaveNotRead(_SAID[said["system"]], by, at)
        case LineKind.KEY_RENEWED | LineKind.SIGN_IN_RENEWED:
            was, now = PointsTo.read(said["was"]), PointsTo.read(said["now"])
            parts: tuple[SavedPart, ...] = (*parts_moved(was, now), "key")
            return ConnectionSaved(_SAID[said["system"]], parts, by, at, Repointed(was, now))
        case LineKind.KEY_GIVEN:
            return ConnectionSaved(_SAID[said["system"]], (), by, at, in_settings=True)
        case LineKind.KEY_RENEWED_IN_SETTINGS:
            return ConnectionSaved(_SAID[said["system"]], ("key",), by, at, in_settings=True)
        case LineKind.KEY_REMOVED:
            moved = Repointed(_NOT_SAID, None)
            return ConnectionSaved(
                _SAID[said["system"]], ("removed",), by, at, moved, in_settings=True
            )
        case LineKind.KEY_REMOVED_BY_ADMIN:
            moved = Repointed(PointsTo.read(said["was"]), None)
            return ConnectionSaved(_SAID[said["system"]], ("removed",), by, at, moved)
        case LineKind.KEY_UNSURE:
            return RenewalUnsure(_SAID[said["system"]], by, at)
        case LineKind.FLOW_CONNECTED:
            moved = Repointed(None, PointsTo(said["end"]))
            return ConnectionSaved(TELL_POSTS, ("address",), by, at, moved)
        case LineKind.FLOW_CHANGED:
            moved = Repointed(PointsTo(flow_end(said["was"])), PointsTo(said["end"]))
            return ConnectionSaved(TELL_POSTS, ("address",), by, at, moved)
        case LineKind.FLOW_DISCONNECTED:
            return ConnectionSaved(TELL_POSTS, ("address",), by, at, Repointed(_NOT_SAID, None))
        case LineKind.FLOW_RENEWED:
            kind = renewals.get(at)
            if kind is None:
                return SaveNotRead(TELL_POSTS, by, at)
            return ConnectionSaved(TELL_POSTS, ("address",), by, at) if kind == "tell" else None
        case LineKind.CHANNEL_RENAMED | LineKind.EMAILS_CHANGED:
            return ConnectionSaved(TELL_POSTS, ("settings",), by, at)
        case _:
            assert_never(line.kind)


def parts_moved(was: PointsTo, now: PointsTo) -> tuple[Literal["address", "account"], ...]:
    address = ("address",) if was.address != now.address else ()
    return (*address, "account") if was.account != now.account else address


_SAID: Final = {system.name: system.said for system in CATALOGUE.values()}
