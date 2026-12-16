import asyncio
import logging
import secrets
from collections.abc import AsyncGenerator, Callable, Collection, Iterable, Mapping
from contextlib import aclosing, asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, NewType, Protocol

from psycopg import sql

from platform_api.db import Database, UnitOfWork, json
from platform_api.monitoring.agent_events import AgentEvent
from platform_api.monitoring.events import (
    COORDINATOR,
    PLATFORM,
    ActivityEvent,
    FixHandedBack,
    FixProposed,
    FixStarted,
    PendingEvent,
    SupportReportedData,
    activity_event_adapter,
    agent_actor,
    current_failure,
    person_actor,
    user_actor,
)
from platform_api.monitoring.fix_events import (
    FIX_TIME_LIMIT,
    FixData,
    FixDecidedData,
    FixHandedBackData,
    FixOutcomeData,
    FixStartedData,
    fix_dedupe_key,
    fix_kind,
    fix_outcome_key,
    fix_outcome_kind,
    fix_outcome_summary,
    fix_summary,
)
from platform_api.shared import ApprovalId, Principal, RunId, TaskId, UserId

CHANNEL = "run_events"
Generation = NewType("Generation", str)
COPIED_CHANNEL = "run_events_copied"
logger = logging.getLogger(__name__)

_COLUMNS = "run_id, seq, ts, actor, kind, summary, data"
_INSERT = f"""
    INSERT INTO monitoring.run_events (run_id, seq, ts, actor, kind, summary, data, dedupe_key)
    VALUES (%(run_id)s, %(seq)s, %(ts)s, %(actor)s, %(kind)s, %(summary)s, %(data)s, %(dedupe_key)s)
    ON CONFLICT (run_id, dedupe_key) DO NOTHING
    RETURNING {_COLUMNS}
"""
_READ_AFTER = f"""
    SELECT {_COLUMNS} FROM monitoring.run_events
    WHERE run_id = %(run_id)s AND seq > %(after)s ORDER BY seq
"""

_READ_KINDS = f"""
    SELECT {_COLUMNS} FROM monitoring.run_events
    WHERE run_id = %(run_id)s AND kind = ANY(%(kinds)s) ORDER BY seq
"""
_STOP_AND_FIX_KINDS = [
    "run_failed",
    "run_retried",
    "fix_started",
    "fix_proposed",
    "fix_handed_back",
]

_WHO_ACTED = """
    SELECT run_id, kind, actor -> 'real' ->> 'id' AS real, data ->> 'approval_id' AS approval_id,
        (data ->> 'step')::int AS step
    FROM monitoring.run_events
    WHERE run_id = ANY(%(run_ids)s) AND kind IN ('run_created', 'approval_decided')
"""


@dataclass(frozen=True)
class WhoActed:
    """Who was really signed in as each run started and as each request was decided (ADR 0069,
    section 5). None where nobody acted as someone else, and no entry where the log has no line."""

    started: Mapping[RunId, UserId | None]
    decided: Mapping[tuple[ApprovalId, int], UserId | None]
    """By the request and the step of it."""


type FixRefusal = Literal[
    "not_stopped", "another_fix", "not_started", "ended", "deadline", "conflict"
]


@dataclass(frozen=True)
class FixRefused:
    """Why the log took no event of a fix: the run isn't stopped, another fix runs on it, this
    fix never started at this stop, it already ended or ran out of time, a start's deadline
    isn't within 20 minutes, or this step was written before with other data."""

    why: FixRefusal


@dataclass(frozen=True)
class LoggedEvent:
    run_id: RunId
    seq: int
    ts: datetime
    actor: dict[str, object]
    kind: str
    summary: str
    data: dict[str, object]
    dedupe_key: str


class EventReader(Protocol):
    async def read_after(self, run_id: RunId, after: int) -> list[ActivityEvent]: ...


class CopyStatus(Protocol):
    @property
    def behind(self) -> bool: ...

    def check_soon(self) -> None: ...


class EventCopy(Protocol):
    async def ensure(self) -> Generation: ...

    async def put(self, event: LoggedEvent) -> None: ...


class PostgresEvents:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def read_after(self, run_id: RunId, after: int) -> list[ActivityEvent]:
        async with self._db.transaction("monitoring") as uow:
            rows = await (
                await uow.conn.execute(_READ_AFTER, {"run_id": run_id, "after": after})
            ).fetchall()
        return [activity_event_adapter.validate_python(row) for row in rows]


def copied_notice(run_id: RunId, seq: int) -> str:
    return f"{run_id} {seq}"


def read_notice(payload: str) -> tuple[RunId, int | None] | None:
    run_text, _, seq = payload.partition(" ")
    if not run_text or (seq and not seq.isdigit()):
        return None
    return RunId(run_text), int(seq) if seq else None


class Wakeup:
    def __init__(self) -> None:
        self._flag = asyncio.Event()
        self._named_no_seq = True
        self._highest_named = 0

    def wake(self, copied: int | None) -> None:
        if copied is None:
            self._named_no_seq = True
        else:
            self._highest_named = max(self._highest_named, copied)
        self._flag.set()

    def due_after(self, cursor: int) -> bool:
        self._flag.clear()
        due = self._named_no_seq or self._highest_named > cursor
        self._named_no_seq = False
        return due

    async def wait(self, cursor: int, recheck: float, at_most: float | None = None) -> None:
        with suppress(TimeoutError):
            async with asyncio.timeout(recheck if self._highest_named > cursor else at_most):
                await self._flag.wait()


class NotificationHub:
    def __init__(
        self, db: Database, *, channel: str = CHANNEL, reconnect_delay: float = 1.0
    ) -> None:
        self._db = db
        self._channel = channel
        self._reconnect_delay = reconnect_delay
        self._subscribers: dict[RunId, set[Wakeup]] = {}
        self._on_run: list[Callable[[RunId], None]] = []
        self._on_connect: list[Callable[[], None]] = []
        self._listening = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    @property
    def listening(self) -> bool:
        return self._listening.is_set()

    def watch(self, on_run: Callable[[RunId], None], on_connect: Callable[[], None]) -> None:
        self._on_run.append(on_run)
        self._on_connect.append(on_connect)

    async def start(self) -> None:
        self._task = asyncio.create_task(self._listen_forever())
        await self._listening.wait()

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    @asynccontextmanager
    async def wakeups(self, run_id: RunId) -> AsyncGenerator[Wakeup]:
        wakeup = Wakeup()
        self._subscribers.setdefault(run_id, set()).add(wakeup)
        try:
            yield wakeup
        finally:
            wakeups = self._subscribers[run_id]
            wakeups.discard(wakeup)
            if not wakeups:
                del self._subscribers[run_id]

    async def _listen_forever(self) -> None:
        while True:
            try:
                await self._listen()
            except Exception:
                logger.warning("The %s listener lost its connection.", self._channel, exc_info=True)
            self._listening.clear()
            await asyncio.sleep(self._reconnect_delay)

    async def _listen(self) -> None:
        async with self._db.connection("monitoring") as conn:
            await conn.set_autocommit(True)
            try:
                await conn.execute(sql.SQL("LISTEN {}").format(sql.Identifier(self._channel)))
                self._listening.set()
                # Anything committed while we were not listening is invisible to us, so
                # every subscriber re-reads once.
                for wakeups in self._subscribers.values():
                    self._wake(wakeups, None)
                for on_connect in self._on_connect:
                    on_connect()
                async for notification in conn.notifies():
                    notice = read_notice(notification.payload)
                    if notice is None:
                        logger.warning(
                            "Skipped a %s notice that names no run: %r",
                            self._channel,
                            notification.payload,
                        )
                        continue
                    run_id, copied = notice
                    self._wake(self._subscribers.get(run_id, ()), copied)
                    for on_run in self._on_run:
                        on_run(run_id)
            finally:
                self._listening.clear()
                with suppress(Exception):
                    await conn.set_autocommit(False)

    @staticmethod
    def _wake(wakeups: Iterable[Wakeup], copied: int | None) -> None:
        for wakeup in wakeups:
            wakeup.wake(copied)


class ActivityLog:
    def __init__(
        self,
        db: Database,
        *,
        copy: EventReader | None = None,
        status: CopyStatus | None = None,
        reconnect_delay: float = 1.0,
        copy_wait: float = 2.0,
        short_read_recheck: float = 0.25,
        read_retry: float = 1.0,
    ) -> None:
        self._db = db
        self._postgres = PostgresEvents(db)
        self._copy = copy
        self._status = status
        self._reader: EventReader = self._postgres if copy is None else copy
        self._copy_wait = copy_wait
        self._short_read_recheck = short_read_recheck
        self._read_retry = read_retry
        channel = CHANNEL if copy is None else COPIED_CHANNEL
        self._hub = NotificationHub(db, channel=channel, reconnect_delay=reconnect_delay)

    @property
    def database(self) -> Database:
        return self._db

    @property
    def listening(self) -> bool:
        return self._hub.listening

    async def start(self) -> None:
        await self._hub.start()

    async def stop(self) -> None:
        await self._hub.stop()

    async def who_acted(self, run_ids: Collection[RunId]) -> WhoActed:
        async with self._db.transaction("monitoring") as uow:
            rows = await (await uow.conn.execute(_WHO_ACTED, {"run_ids": list(run_ids)})).fetchall()
        return WhoActed(
            {RunId(r["run_id"]): r["real"] for r in rows if r["kind"] == "run_created"},
            {
                (ApprovalId(r["approval_id"]), r["step"]): r["real"]
                for r in rows
                if r["kind"] == "approval_decided"
            },
        )

    async def append(
        self, uow: UnitOfWork, run_id: RunId, events: Iterable[PendingEvent]
    ) -> list[ActivityEvent]:
        """Appends to one run serialize on an advisory lock, which the commit releases, so seq
        order is commit order and readers never see a gap."""
        await uow.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (run_id,))
        seq = await self.last_seq(uow, run_id)
        stored: list[ActivityEvent] = []
        for event in events:
            row = await (
                await uow.conn.execute(
                    _INSERT,
                    {
                        "run_id": run_id,
                        "seq": seq + 1,
                        "ts": event.ts or uow.now,
                        "actor": json(event.actor.model_dump(mode="json")),
                        "kind": event.kind,
                        "summary": event.summary,
                        "data": json(event.data.model_dump(mode="json")),
                        "dedupe_key": event.dedupe_key or f"once:{secrets.token_hex(16)}",
                    },
                )
            ).fetchone()
            if row is None:
                continue
            seq += 1
            stored.append(activity_event_adapter.validate_python(row))
        await uow.conn.execute("SELECT pg_notify(%s, %s)", (CHANNEL, run_id))
        return stored

    async def note_support_report(
        self, run_id: RunId, request_id: str, reporter: Principal
    ) -> None:
        """Marks on the run that a person reported a problem with it to the team. Once per
        request: asking again for the same request writes nothing. It holds no copy of the
        person's note."""
        by = person_actor(reporter)
        event = PendingEvent(
            by,
            "support_reported",
            f"{by.subject} reported a problem with this run to the team.",
            SupportReportedData(request_id=request_id, reported_by=reporter.user_id),
            dedupe_key=f"support:{request_id}",
        )
        async with self._db.transaction("monitoring") as uow:
            await self.append(uow, run_id, [event])

    async def note_fix(self, run_id: RunId, data: FixData) -> FixRefused | None:
        """Writes one event of a fix on the stopped run, as the coordinator (ADR 0055, section 8),
        with the summary code writes from its fields. Only while the run is stopped, so a retry
        ends what the fix may say. One fix at a time on a run, each from its start to its end or
        its deadline, whichever comes first. After the deadline only its hand-back for time is
        written. A repeat writes nothing, and the same step with other data is refused. It never
        changes the run or any approval."""
        key = fix_dedupe_key(data)
        async with self._db.transaction("monitoring") as uow:
            await uow.conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (run_id,)
            )
            written = await (
                await uow.conn.execute(
                    "SELECT data FROM monitoring.run_events WHERE run_id = %s AND dedupe_key = %s",
                    (run_id, key),
                )
            ).fetchone()
            if written is not None:
                same = written["data"] == data.model_dump(mode="json")
                return None if same else FixRefused("conflict")
            rows = await (
                await uow.conn.execute(
                    _READ_KINDS, {"run_id": run_id, "kinds": _STOP_AND_FIX_KINDS}
                )
            ).fetchall()
            events = [activity_event_adapter.validate_python(r) for r in rows]
            why = _fix_refusal(events, data, uow.now)
            if why is not None:
                return FixRefused(why)
            event = PendingEvent(COORDINATOR, fix_kind(data), fix_summary(data), data, key)
            await self.append(uow, run_id, [event])
        return None

    async def note_fix_outcome(self, run_id: RunId, data: FixOutcomeData) -> FixRefused | None:
        """Writes what happened to a fix after it was handed in (ADR 0055, section 8): the
        Approver's yes or no, and how its test run went, each once. Only for a fix this run's log
        started, whether or not the run is still stopped. A yes comes from the Approver; how the
        test run went, from the platform. A repeat writes nothing, and other data is refused."""
        key = fix_outcome_key(data)
        async with self._db.transaction("monitoring") as uow:
            await uow.conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (run_id,)
            )
            written = await (
                await uow.conn.execute(
                    "SELECT data FROM monitoring.run_events WHERE run_id = %s AND dedupe_key = %s",
                    (run_id, key),
                )
            ).fetchone()
            if written is not None:
                same = written["data"] == data.model_dump(mode="json")
                return None if same else FixRefused("conflict")
            started = await (
                await uow.conn.execute(
                    "SELECT 1 FROM monitoring.run_events WHERE run_id = %s AND dedupe_key = %s",
                    (run_id, f"fix:{data.fix_id}:started"),
                )
            ).fetchone()
            if started is None:
                return FixRefused("not_started")
            actor = (
                user_actor(data.by, data.by_name) if isinstance(data, FixDecidedData) else PLATFORM
            )
            event = PendingEvent(
                actor, fix_outcome_kind(data), fix_outcome_summary(data), data, key
            )
            await self.append(uow, run_id, [event])
        return None

    async def last_seq(self, uow: UnitOfWork, run_id: RunId) -> int:
        row = await (
            await uow.conn.execute(
                "SELECT coalesce(max(seq), 0) AS seq FROM monitoring.run_events WHERE run_id = %s",
                (run_id,),
            )
        ).fetchone()
        assert row is not None
        return int(row["seq"])

    async def last_seqs(self, uow: UnitOfWork, run_ids: Collection[RunId]) -> dict[RunId, int]:
        if not run_ids:
            return {}
        rows = await (
            await uow.conn.execute(
                "SELECT run_id, max(seq) AS seq FROM monitoring.run_events "
                "WHERE run_id = ANY(%s) GROUP BY run_id",
                (list(run_ids),),
            )
        ).fetchall()
        found = {RunId(row["run_id"]): int(row["seq"]) for row in rows}
        return {run_id: found.get(run_id, 0) for run_id in run_ids}

    async def read_after(self, run_id: RunId, after: int) -> list[ActivityEvent]:
        if self._copy is None or self._copy_behind():
            return await self._postgres.read_after(run_id, after)
        return await self._read_when_copied(run_id, after)

    async def subscribe(self, run_id: RunId, after: int) -> AsyncGenerator[ActivityEvent]:
        """While the copy is behind, the stream reads PostgreSQL every read_retry, since no
        copied notice may come. A read of the copy fails after copy_wait, as the SDK retries a
        lost connection for longer."""
        cursor = after
        at_most = None if self._status is None else self._read_retry
        async with self._hub.wakeups(run_id) as wakeup:
            while True:
                behind = self._copy_behind()
                if wakeup.due_after(cursor) or behind:
                    reader = self._postgres if behind else self._reader
                    limit = None if reader is self._postgres else self._copy_wait
                    try:
                        async with asyncio.timeout(limit):
                            events = await reader.read_after(run_id, cursor)
                    except Exception as error:
                        logger.warning(
                            "Could not read the events of %s after %s: %r", run_id, cursor, error
                        )
                        if self._status is not None:
                            self._status.check_soon()
                        await asyncio.sleep(self._read_retry)
                        wakeup.wake(None)
                        continue
                    for event in events:
                        cursor = event.seq
                        yield event
                await wakeup.wait(cursor, self._short_read_recheck, at_most)

    def _copy_behind(self) -> bool:
        return self._status is not None and self._status.behind

    async def _read_when_copied(self, run_id: RunId, after: int) -> list[ActivityEvent]:
        async with self._db.transaction("monitoring") as uow:
            logged = await self.last_seq(uow, run_id)
        if logged <= after:
            return []
        events: list[ActivityEvent] = []
        try:
            async with (
                asyncio.timeout(self._copy_wait),
                aclosing(self.subscribe(run_id, after)) as stream,
            ):
                async for event in stream:
                    events.append(event)
                    if event.seq >= logged:
                        return events
        except Exception as error:
            logger.warning(
                "Read %s from PostgreSQL: its copy stopped at %s of %s (%r).",
                run_id,
                events[-1].seq if events else after,
                logged,
                error,
            )
        return await self._postgres.read_after(run_id, after)

    async def ingest_agent_events(
        self, uow: UnitOfWork, run_id: RunId, task_id: TaskId, events: Iterable[AgentEvent]
    ) -> list[ActivityEvent]:
        pending = [
            PendingEvent(
                agent_actor(event.agent.id, event.agent.display),
                event.kind,
                event.summary,
                event.data,
                dedupe_key=f"agent:{task_id}:{event.agent_seq}",
                ts=event.ts,
            )
            for event in events
        ]
        return await self.append(uow, run_id, pending)


def _fix_refusal(events: list[ActivityEvent], data: FixData, now: datetime) -> FixRefusal | None:
    """A fix belongs to the stop it started at: its events count only after that stop's
    failure. Past its deadline it counts as handed back for time, even with no event to say so."""
    failure = current_failure(events)
    if failure is None:
        return "not_stopped"
    since = [e for e in events if e.seq > failure.seq]
    starts = {e.data.fix_id: e.data for e in since if isinstance(e, FixStarted)}
    ended = {e.data.fix_id for e in since if isinstance(e, FixProposed | FixHandedBack)}
    if isinstance(data, FixStartedData):
        if not now < data.ends_by <= now + FIX_TIME_LIMIT:
            return "deadline"
        running = [f for f, start in starts.items() if f not in ended and now < start.ends_by]
        return "another_fix" if running else None
    start = starts.get(data.fix_id)
    if start is None:
        return "not_started"
    if data.fix_id in ended:
        return "ended"
    for_time = isinstance(data, FixHandedBackData) and data.why == "time_limit"
    return "ended" if now >= start.ends_by and not for_time else None
