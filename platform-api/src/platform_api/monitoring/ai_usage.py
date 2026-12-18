"""AI usage: how many AI calls each workflow made in a month, and about what they cost. The numbers
are Langfuse's own (docs/design/ai-usage-page.md), so the platform counts nothing again. Those of a
day whose traces may be gone were saved before (ADR 0050)."""

import asyncio
import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Final, Protocol
from zoneinfo import ZoneInfo

from platform_api.db import Clock
from platform_api.monitoring.langfuse_calls import (
    READ_SECONDS,
    LangfuseCalls,
    LangfuseNotRead,
    Tally,
)
from platform_api.monitoring.saved_usage import SavedMonth, SavedUsage
from platform_api.monitoring.usage_lines import Usage, added, runs_in, usage_lines
from platform_api.shared import RunId, UseCaseId

log = logging.getLogger(__name__)

KEPT_FOR: Final = timedelta(minutes=1)
MONTHS_BACK: Final = 12
BORDER_TRIES: Final = 3


@dataclass(frozen=True)
class RanWorkflow:
    use_case_id: UseCaseId
    name: str
    deleted: bool


class WorkflowsOfRuns(Protocol):
    async def workflows_of(self, run_ids: Collection[RunId]) -> Mapping[RunId, RanWorkflow]:
        """The workflow of each run the platform knows. Other ids are left out."""
        ...

    async def workflows_called(
        self, use_case_ids: Collection[UseCaseId]
    ) -> Mapping[UseCaseId, RanWorkflow]:
        """Each of these workflows, deleted ones included."""
        ...


@dataclass(frozen=True)
class NotCounted:
    """Langfuse isn't set up on this platform, so nothing records its AI calls."""


@dataclass(frozen=True)
class UsageNotRead:
    """Langfuse didn't answer."""


@dataclass(frozen=True)
class MonthNotOffered:
    """The month is neither this one nor one of the 12 before it."""


@dataclass(frozen=True)
class WorkflowUsage:
    workflow: RanWorkflow
    tally: Tally


@dataclass(frozen=True)
class MonthUsage:
    month: date
    so_far: bool
    months: tuple[date, ...]
    """The months to pick from, newest first."""
    workflows: tuple[WorkflowUsage, ...]
    """The dearest first."""
    planner_chat: Tally | None
    judge: Tally | None
    """The calls of the judge, which scores the Planner's answers (ADR 0050)."""
    untied: Tally | None
    """Calls that are neither the Planner's chat nor of a workflow the platform knows."""
    total: Tally
    models_without_price: tuple[str, ...]
    failed_without_cost: int
    no_calls_before: date | None
    """The day Langfuse's calls start, when the month began before it."""


type UsageRead = MonthNotOffered | NotCounted | UsageNotRead | MonthUsage


class AiUsage:
    """Reads a month at most once a minute, and people who ask at once share one read."""

    def __init__(
        self,
        langfuse: LangfuseCalls | None,
        saved: SavedUsage,
        workflows: WorkflowsOfRuns,
        zone: ZoneInfo,
        clock: Clock,
    ) -> None:
        self._langfuse = langfuse
        self._saved = saved
        self._workflows = workflows
        self._zone = zone
        self._clock = clock
        self._kept: dict[date, tuple[datetime, MonthUsage]] = {}
        self._reading: dict[date, asyncio.Task[MonthUsage | UsageNotRead]] = {}

    async def close(self) -> None:
        for reading in self._reading.values():
            reading.cancel()
        if self._langfuse is not None:
            await self._langfuse.close()

    async def month(self, month: date | None = None) -> UsageRead:
        """The usage in the month that starts on this day, or in the month now."""
        now = self._clock()
        this_month = self._month_of(now)
        month = month or this_month
        if not _after(this_month, -MONTHS_BACK) <= month <= this_month:
            return MonthNotOffered()
        if self._langfuse is None:
            return NotCounted()
        self._kept = {m: kept for m, kept in self._kept.items() if now - kept[0] < KEPT_FOR}
        if month in self._kept:
            return self._kept[month][1]
        reading = self._reading.get(month)
        if reading is None:
            reading = asyncio.create_task(self._read(self._langfuse, month, now))
            self._reading[month] = reading
            reading.add_done_callback(lambda _: self._reading.pop(month, None))
        return await asyncio.shield(reading)

    async def _read(
        self, langfuse: LangfuseCalls, month: date, now: datetime
    ) -> MonthUsage | UsageNotRead:
        this_month = self._month_of(now)
        try:
            starts, lines, known = await self._month(langfuse, month, this_month)
        except (LangfuseNotRead, TimeoutError) as error:
            log.warning(
                "AI usage could not be read from Langfuse: %s", str(error) or type(error).__name__
            )
            return UsageNotRead()
        tallies: dict[str, Tally] = {}
        ran: dict[RanWorkflow, Tally] = {}
        for line, tally in lines.items():
            workflow = None if line.use_case_id is None else known.get(line.use_case_id)
            if workflow is not None:
                ran[workflow] = ran.get(workflow, Tally()) + tally
                continue
            kind = "untied" if line.kind == "workflow" else line.kind
            tallies[kind] = tallies.get(kind, Tally()) + tally
        usage = MonthUsage(
            month=month,
            so_far=month == this_month,
            months=_months(starts, this_month, month),
            workflows=tuple(
                sorted(
                    (WorkflowUsage(workflow, tally) for workflow, tally in ran.items()),
                    key=lambda line: (
                        -line.tally.cost,
                        -line.tally.calls,
                        line.workflow.name.casefold(),
                    ),
                )
            ),
            planner_chat=tallies.get("planner_chat"),
            judge=tallies.get("judge"),
            untied=tallies.get("untied"),
            total=sum(lines.values(), Tally()),
            models_without_price=tuple(
                sorted({line.model for line in lines if line.model and line.without_price})
            ),
            failed_without_cost=sum(
                tally.calls_without_cost for line, tally in lines.items() if line.failed
            ),
            no_calls_before=starts if starts and starts > month else None,
        )
        self._kept[month] = (now, usage)
        return usage

    async def _month(
        self, langfuse: LangfuseCalls, month: date, this_month: date
    ) -> tuple[date | None, Usage, Mapping[UseCaseId, RanWorkflow]]:
        """The day the calls start, the month's lines and the workflows they name."""
        since = _after(this_month, -MONTHS_BACK)
        for _ in range(BORDER_TRIES):
            saved = await self._saved.month(month, _after(month, 1), since)
            async with asyncio.timeout(READ_SECONDS):
                starts, lines, known = await self._from_langfuse(langfuse, month, this_month, saved)
            # Traces go only from before the border, so the answer holds while the border stood.
            if await self._saved.until() == saved.until:
                break
        else:
            raise LangfuseNotRead("traces were being deleted")
        both = added(saved.lines, lines)
        named = {line.use_case_id for line in both if line.use_case_id} - known.keys()
        if named:
            known = {**known, **await self._workflows.workflows_called(named)}
        return starts, both, known

    async def _from_langfuse(
        self, langfuse: LangfuseCalls, month: date, this_month: date, saved: SavedMonth
    ) -> tuple[date | None, Usage, Mapping[UseCaseId, RanWorkflow]]:
        """The part of the month after the saved days. Langfuse isn't asked when there is none."""
        start, end = self._midnight(month), self._midnight(_after(month, 1))
        if saved.until is not None:
            start = max(start, saved.until)

        async def first_day() -> date | None:
            if saved.first_day is not None:
                return saved.first_day
            since = self._midnight(_after(this_month, -MONTHS_BACK))
            first = await langfuse.first_day(
                since if saved.until is None else max(since, saved.until),
                self._midnight(_after(this_month, 1)),
            )
            return None if first is None else first.astimezone(self._zone).date()

        if start >= end:
            return await first_day(), {}, {}
        starts, ours, judges = await asyncio.gather(
            first_day(), langfuse.ours(start, end), langfuse.judges(start, end)
        )
        ran = await self._workflows.workflows_of(runs_in(ours))
        lines = usage_lines(ours, judges, {run: w.use_case_id for run, w in ran.items()})
        return starts, lines, {w.use_case_id: w for w in ran.values()}

    def _month_of(self, at: datetime) -> date:
        return at.astimezone(self._zone).date().replace(day=1)

    def _midnight(self, day: date) -> datetime:
        return datetime.combine(day, time(), self._zone)


def _after(month: date, months: int) -> date:
    years, index = divmod(month.year * 12 + month.month - 1 + months, 12)
    return date(years, index + 1, 1)


def _months(starts: date | None, this_month: date, shown: date) -> tuple[date, ...]:
    months = {this_month, shown}
    month = this_month
    while starts is not None and month > starts:
        month = _after(month, -1)
        months.add(month)
    return tuple(sorted(months, reverse=True))
