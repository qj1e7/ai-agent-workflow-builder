"""AI usage: how many AI calls each workflow made in a month, and about what they cost. The numbers
are Langfuse's own (docs/design/ai-usage-page.md), so the platform counts nothing again."""

import asyncio
import logging
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Final, Literal, Protocol
from zoneinfo import ZoneInfo

from platform_api.db import Clock
from platform_api.monitoring.langfuse_calls import (
    READ_SECONDS,
    CallGroup,
    LangfuseCalls,
    LangfuseNotRead,
    Tally,
)
from platform_api.shared import RunId, UseCaseId

log = logging.getLogger(__name__)

RUN_TRACES: Final = frozenset({"agent-run", "fix"})
"""The agent runtime's traces of an agent's step in a run, and of a fix for a stopped run. Their
session is the run's id."""
CHAT_TRACE: Final = "planner-turn"
"""The agent runtime's trace of one Planner answer. Its session is the chat's id."""
KEPT_FOR: Final = timedelta(minutes=1)
MONTHS_BACK: Final = 12


@dataclass(frozen=True)
class RanWorkflow:
    use_case_id: UseCaseId
    name: str
    deleted: bool


class WorkflowsOfRuns(Protocol):
    async def workflows_of(self, run_ids: Collection[RunId]) -> Mapping[RunId, RanWorkflow]:
        """The workflow of each run the platform knows. Other ids are left out."""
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
        workflows: WorkflowsOfRuns,
        zone: ZoneInfo,
        clock: Clock,
    ) -> None:
        self._langfuse = langfuse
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
        start, end = self._midnight(month), self._midnight(_after(month, 1))
        try:
            async with asyncio.timeout(READ_SECONDS):
                first, ours, judges = await asyncio.gather(
                    langfuse.first_day(
                        self._midnight(_after(this_month, -MONTHS_BACK)),
                        self._midnight(_after(this_month, 1)),
                    ),
                    langfuse.ours(start, end),
                    langfuse.judges(start, end),
                )
        except (LangfuseNotRead, TimeoutError) as error:
            log.warning(
                "AI usage could not be read from Langfuse: %s", str(error) or type(error).__name__
            )
            return UsageNotRead()
        starts = None if first is None else first.astimezone(self._zone).date()
        known = await self._workflows.workflows_of(
            {RunId(group.session) for group in ours if group.trace in RUN_TRACES and group.session}
        )
        lines = _lines(ours, known)
        if judges:
            lines["judge"] = sum(judges.values(), Tally())
        without_cost = [
            (group, tally)
            for group, tally in [*ours.items(), *judges.items()]
            if tally.calls_without_cost
        ]
        usage = MonthUsage(
            month=month,
            so_far=month == this_month,
            months=_months(starts, this_month, month),
            workflows=tuple(
                sorted(
                    (WorkflowUsage(w, t) for w, t in lines.items() if isinstance(w, RanWorkflow)),
                    key=lambda line: (
                        -line.tally.cost,
                        -line.tally.calls,
                        line.workflow.name.casefold(),
                    ),
                )
            ),
            planner_chat=lines.get("planner_chat"),
            judge=lines.get("judge"),
            untied=lines.get("untied"),
            total=sum(lines.values(), Tally()),
            models_without_price=_models_without_price(without_cost),
            failed_without_cost=sum(tally.calls for group, tally in without_cost if group.failed),
            no_calls_before=starts if starts and starts > month else None,
        )
        self._kept[month] = (now, usage)
        return usage

    def _month_of(self, at: datetime) -> date:
        return at.astimezone(self._zone).date().replace(day=1)

    def _midnight(self, day: date) -> datetime:
        return datetime.combine(day, time(), self._zone)


type Line = RanWorkflow | Literal["planner_chat", "judge", "untied"]


def _lines(
    ours: Mapping[CallGroup, Tally], known: Mapping[RunId, RanWorkflow]
) -> dict[Line, Tally]:
    """Each call in one line only, so the total is the sum of the lines."""
    lines: dict[Line, Tally] = {}
    for group, tally in ours.items():
        line: Line = "planner_chat" if group.trace == CHAT_TRACE else "untied"
        if group.trace in RUN_TRACES and group.session:
            line = known.get(RunId(group.session), line)
        lines[line] = lines.get(line, Tally()) + tally
    return lines


def _models_without_price(without_cost: Iterable[tuple[CallGroup, Tally]]) -> tuple[str, ...]:
    """Tokens that cost nothing at all are the sign of a model Langfuse holds no price for."""
    return tuple(
        sorted(
            {
                group.model
                for group, tally in without_cost
                if group.model
                and not group.failed
                and not tally.cost
                and tally.tokens_in + tally.tokens_out
            }
        )
    )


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
