"""Once a day, saves the AI usage of each day older than 60 days and then deletes its traces
(ADR 0050). The saved days end at one border. What is before it may be deleted, and what is after
it is read from Langfuse, so every step may be done again and no call is counted twice or lost."""

import asyncio
import contextlib
import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Final, LiteralString, Protocol
from zoneinfo import ZoneInfo

from platform_api.db import Clock, Database, UnitOfWork
from platform_api.monitoring.langfuse_calls import LangfuseCalls, LangfuseNotRead
from platform_api.monitoring.langfuse_traces import LangfuseTraces
from platform_api.monitoring.saved_usage import DayNotSaved, SavedDays
from platform_api.monitoring.usage_lines import runs_in, usage_lines
from platform_api.shared import RunId, UseCaseId

log = logging.getLogger(__name__)

KEPT_DAYS: Final = 60
A_DAY: Final = timedelta(days=1)
LOOK_EVERY: Final = timedelta(minutes=10)
RUN_LIMIT: Final = timedelta(hours=1)
STALE_AFTER: Final = timedelta(hours=26)


class RunWorkflows(Protocol):
    async def use_cases_of(self, run_ids: Collection[RunId]) -> Mapping[RunId, UseCaseId]:
        """The workflow of each run the platform knows. Other ids are left out."""
        ...


class _Stopping(Exception):
    """platform-api is stopping, so the rest waits for its next start."""


@dataclass(frozen=True)
class _Claim:
    at: datetime
    asked_until: datetime | None
    """Every trace before this was asked to be deleted by an earlier run."""


class OldTraces:
    def __init__(
        self,
        db: Database,
        calls: LangfuseCalls,
        traces: LangfuseTraces,
        runs: RunWorkflows,
        saved: SavedDays,
        zone: ZoneInfo,
        clock: Clock,
    ) -> None:
        self._db = db
        self._calls = calls
        self._traces = traces
        self._runs = runs
        self._saved = saved
        self._zone = zone
        self._clock = clock

    async def close(self) -> None:
        await self._calls.close()
        await self._traces.close()

    async def clean_forever(self, stop: asyncio.Event, every: timedelta = LOOK_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.clean_if_due(stop)
            except Exception as error:
                log.warning("old traces could not be looked at: %s", type(error).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())

    async def clean_if_due(self, stop: asyncio.Event) -> bool:
        """Whether this copy did the day's work to its end. A run that fails waits a day."""
        claim = await self._claim()
        if claim is None:
            return False
        try:
            async with asyncio.timeout(RUN_LIMIT.total_seconds()):
                return await self._clean(claim, stop)
        except _Stopping:
            await self._update("tried_at = NULL", ())
        except (LangfuseNotRead, DayNotSaved, TimeoutError) as error:
            log.warning(
                "old traces stay until tomorrow's try: %s", str(error) or type(error).__name__
            )
        return False

    async def _clean(self, claim: _Claim, stop: asyncio.Event) -> bool:
        cutoff = self._midnight(claim.at.astimezone(self._zone).date() - timedelta(KEPT_DAYS))
        saved_until = await self._save_days(cutoff, stop)
        until = cutoff if saved_until is None else min(cutoff, saved_until)
        # A trace that goes on past a border waits for the next run, so a day's grace. With the 60
        # days and the day between two runs, that makes the 62 days of ADR 0050.
        stuck = claim.asked_until is not None and await self._traces.any_before(
            claim.asked_until - A_DAY
        )
        asked = await self._delete(until, stop)
        others = await self._traces.count_of_others_before(cutoff)
        await self._update("asked_until = %s, others_stay = %s", (until, others))
        log.info(
            "asked Langfuse to delete %d traces from before %s.%s",
            asked,
            until.isoformat(),
            _others_stay(others),
        )
        if stuck:
            log.warning("Langfuse still has traces from over 62 days ago, which it was to delete")
            return False
        await self._update("done_at = %s", (self._clock(),))
        return True

    async def _save_days(self, cutoff: datetime, stop: asyncio.Event) -> datetime | None:
        """Saves each day not saved yet from before `cutoff`, and says where the saved days end."""
        starts_at = await self._saved.until()
        if starts_at is None:
            first = await self._calls.first_call(cutoff)
            if first is None:
                return None
            starts_at = self._midnight(first.astimezone(self._zone).date())
        while starts_at < cutoff:
            if stop.is_set():
                raise _Stopping
            day = starts_at.astimezone(self._zone).date()
            ends_at = min(self._midnight(day + A_DAY), cutoff)
            await self._save_day(starts_at, ends_at, day)
            starts_at = ends_at
        return starts_at

    async def _save_day(self, starts_at: datetime, ends_at: datetime, day: date) -> None:
        ours = await self._calls.ours(starts_at, ends_at)
        judges = await self._calls.judges(starts_at, ends_at)
        workflow_of = await self._runs.use_cases_of(runs_in(ours))
        if (ours, judges) != (
            await self._calls.ours(starts_at, ends_at),
            await self._calls.judges(starts_at, ends_at),
        ):
            raise DayNotSaved("Langfuse gave two different totals for one day")
        await self._saved.save(starts_at, ends_at, day, usage_lines(ours, judges, workflow_of))

    async def _delete(self, until: datetime, stop: asyncio.Event) -> int:
        asked = 0
        async for batch in self._traces.before(until):
            if stop.is_set():
                raise _Stopping
            await self._traces.delete(batch)
            asked += len(batch)
        return asked

    async def _claim(self) -> _Claim | None:
        """The day's work, for one copy only: the others find it claimed."""
        async with self._db.transaction("monitoring") as uow:
            row = await (
                await uow.conn.execute(
                    "INSERT INTO monitoring.old_traces AS t (tried_at) VALUES (%s)"
                    " ON CONFLICT (id) DO UPDATE SET tried_at = excluded.tried_at"
                    " WHERE t.tried_at IS NULL OR t.tried_at <= %s RETURNING asked_until",
                    (uow.now, uow.now - A_DAY),
                )
            ).fetchone()
            return None if row is None else _Claim(uow.now, row["asked_until"])

    async def _update(self, change: LiteralString, given: tuple[object, ...]) -> None:
        async with self._db.transaction("monitoring") as uow:
            await uow.conn.execute(f"UPDATE monitoring.old_traces SET {change}", given)

    def _midnight(self, day: date) -> datetime:
        return datetime.combine(day, time(), self._zone)


def _others_stay(others: int) -> str:
    if not others:
        return ""
    traces, stay = ("trace", "stays") if others == 1 else ("traces", "stay")
    return (
        f" {others} older {traces} of other environments in this Langfuse project {stay}: the "
        "platform deletes only its own"
    )


async def old_traces_line(uow: UnitOfWork, environment: str | None) -> tuple[bool, str]:
    """Whether a run did all its work within STALE_AFTER, for the platform's own checks."""
    if environment is None:
        return False, (
            "traces older than 60 days are not deleted: LANGFUSE_TRACING_ENVIRONMENT is not set, "
            "so platform-api can’t tell which traces are its own"
        )
    row = await (
        await uow.conn.execute(
            "SELECT done_at, others_stay FROM monitoring.old_traces WHERE id = 1"
        )
    ).fetchone()
    if row is None or row["done_at"] is None:
        return False, "traces older than 60 days have not been deleted yet. It is tried once a day"
    done, others = row["done_at"], _others_stay(row["others_stay"])
    if uow.now - done <= STALE_AFTER:
        return True, f"traces older than 60 days were deleted at {done.isoformat()}.{others}"
    return False, (
        f"traces older than 60 days were last deleted at {done.isoformat()}. It is tried once a "
        f"day, and the log of platform-api says why it failed.{others}"
    )
