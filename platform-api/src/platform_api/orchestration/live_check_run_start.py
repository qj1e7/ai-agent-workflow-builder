"""The live check at a run's start (ADR 0067, section 5): before any block of the workflow runs,
the write lines of the deploy record the run runs under are asked of the real systems.

- A run's first call asks it before the transaction that links the run, and Run now asks it
  before the start is posted to n8n, so no database connection, transaction or lock is held while
  a system is asked (`RunStartChecks.check`).
- Before it asks any system, it looks up in our own database each system the record names. One
  whose sign-in is over, or whose token in n8n ended, stops the run too, even a run that only
  reads (ADR 0071, section 7).
- Only Fits, or lines that all say Not checked, let the run go on. Doesn't fit, Key refused and No
  answer stop it, and so does a check that broke or ran out of time on our side: a failure never
  passes.
- A reading that lets the run go on clears the workflow's Needs you row, when at least one of its
  lines was answered by a system, and one that stops it names the run on the record, so Home
  shows the two as one item (`live_check_daily`). Both wait only briefly for the record's row,
  and neither changes what the check found.
- An Approver's yes on a run waiting at Ask an Approver asks the same check of the run's record,
  afresh, before the yes is taken (ADR 0067, section 6, `Orchestrator.decide`).

It only reads, calls no AI model, and asks as the account that makes each write (`LiveChecks`)."""

import asyncio
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Protocol

from platform_api.db import Clock
from platform_api.monitoring import (
    PLATFORM,
    LiveCheckAskedData,
    LiveCheckStoppedData,
    PendingEvent,
)
from platform_api.orchestration import live_check_words as words
from platform_api.orchestration.keys_in_use import SignInOver
from platform_api.orchestration.live_check_daily import Checks, LiveCheckFound
from platform_api.orchestration.live_check_lines import JiraNewTicket, line_of
from platform_api.orchestration.live_checks import (
    LIMITS,
    DoesntFit,
    KeyRefused,
    NotChecked,
    Stop,
)
from platform_api.wire import LiveCheckStop

log = logging.getLogger(__name__)

OVERRUN_SECONDS: Final = 2.0
"""How long past the check's own 8 seconds a start waits for its reads of our own database,
before the check counts as not finished, which stops the run."""


@dataclass(frozen=True)
class Stopping:
    """Why the live check stops a run, as the run and its block say it."""

    result: LiveCheckStop
    words: str
    fields: tuple[str, ...] = ()
    system: str | None = None
    """The system whose line stopped it, or None when the check couldn't finish on our side."""


@dataclass(frozen=True)
class StartChecked:
    """The live check of one deploy record at a run's start."""

    record: str
    stop: Stopping | None
    """None when the run may go on: every line fits or says Not checked."""
    asked: tuple[str, ...] = ()
    """The systems it asked, oldest line first. Empty when it asked none."""
    tickets: int = 0
    """How many of its lines asked Jira about a new ticket."""

    def events(self, attempt: int) -> list[PendingEvent]:
        """What the run's activity says of it, once for each attempt of the run, so Run now's
        check before its start and its first call's check say it once."""
        said: list[PendingEvent] = []
        if self.asked:
            said.append(
                PendingEvent(
                    PLATFORM,
                    "live_check_asked",
                    words.asked(self.asked, self.tickets),
                    LiveCheckAskedData(systems=list(self.asked)),
                    dedupe_key=f"live_check_asked:{attempt}",
                )
            )
        stop = self.stop
        if stop is not None:
            said.append(
                PendingEvent(
                    PLATFORM,
                    "live_check_stopped",
                    words.STOPPED.format(words=stop.words),
                    LiveCheckStoppedData(
                        result=stop.result, words=stop.words, fields=list(stop.fields)
                    ),
                    dedupe_key=f"live_check_stopped:{attempt}",
                )
            )
        return said


class SignInsNow(Protocol):
    async def over(self, systems: Collection[str]) -> tuple[str, SignInOver] | None: ...


class RunStartRecords(Protocol):
    """The use case builder's deploy records, which orchestration may not import."""

    async def systems(self, record: str) -> Collection[str]:
        """The names of the systems the record says its version uses."""
        ...

    async def lines(self, record: str) -> Sequence[Mapping[str, Any]] | None:
        """The record's write lines, as it keeps them (`live_check_lines.lines_json`). None when
        there is no such record."""
        ...

    async def found(self, record: str, found: LiveCheckFound, now: datetime) -> None: ...

    async def stopped(self, record: str, run_id: str) -> None: ...


class RunStartChecks:
    def __init__(
        self,
        checks: Checks,
        records: RunStartRecords,
        clock: Clock,
        *,
        sign_ins: SignInsNow | None,
        limit_seconds: float = LIMITS.total_seconds + OVERRUN_SECONDS,
    ) -> None:
        self._checks = checks
        self._records = records
        self._clock = clock
        self._sign_ins = sign_ins
        self._limit = limit_seconds

    async def check(self, record: str, *, fresh: bool = False) -> StartChecked:
        """The record's lines, asked of the real systems. Call it with no database connection
        held: it takes its own short reads, then asks each system for up to 8 seconds in all.
        `fresh` lets no Fits reading from before this check answer it, as an Approver's yes
        asks (ADR 0067, section 6)."""
        try:
            async with asyncio.timeout(self._limit):
                kept = await self._records.lines(record)
                if kept is None:
                    raise LookupError("no such deploy record")
                if (over := await self._signed_out(record)) is not None:
                    return StartChecked(record, over)
                checked = await self._checks.check([line_of(line) for line in kept], fresh=fresh)
        except Exception as error:
            log.warning(
                "deploy %s: the live check didn't finish, so it doesn't pass: %s",
                record,
                type(error).__name__,
            )
            return StartChecked(record, Stopping("no_answer", words.CHECK_FAILED))
        answered = [
            (line, result)
            for line, result in checked.readings
            if not isinstance(result, NotChecked)
        ]
        asked = tuple(dict.fromkeys(line.system for line, _ in answered))
        tickets = sum(1 for line, _ in answered if isinstance(line, JiraNewTicket))
        stop = checked.stop
        if stop is not None:
            system = next((line.system for line, said in checked.readings if said is stop), None)
            return StartChecked(record, _stopping(stop, system), asked, tickets)
        if answered:
            # Only a reading a system answered clears the row and moves the daily check on. Not
            # checked lines read nothing, so they leave both as they are.
            try:
                await self._records.found(record, "fits", self._clock())
            except Exception as error:
                log.warning(
                    "deploy %s: a reading that fits could not clear its row: %s",
                    record,
                    type(error).__name__,
                )
        return StartChecked(record, None, asked, tickets)

    async def _signed_out(self, record: str) -> Stopping | None:
        if self._sign_ins is None:
            return None
        match await self._sign_ins.over(await self._records.systems(record)):
            case None:
                return None
            case system, "refused":
                said = words.KEY_REFUSED.format(system=system)
                return Stopping("key_refused", said, system=system)
            case system, "no_answer":
                said = words.NO_ANSWER.format(system=system)
                return Stopping("no_answer", said, system=system)
            case _:
                return Stopping("no_answer", words.CHECK_FAILED)

    async def stopped(self, record: str, run_id: str) -> None:
        """Names the run the check stopped on its record, so Home shows the row and the run as
        one item. The run is stopped either way, and a record row held too long leaves it
        unnamed."""
        try:
            await self._records.stopped(record, run_id)
        except Exception as error:
            log.warning(
                "deploy %s: could not name run %s the live check stopped: %s",
                record,
                run_id,
                type(error).__name__,
            )


def _stopping(stop: Stop, system: str | None) -> Stopping:
    match stop:
        case DoesntFit(words=said, fields=fields):
            return Stopping("doesnt_fit", said, fields, system)
        case KeyRefused(words=said):
            return Stopping("key_refused", said, system=system)
        case _:
            return Stopping("no_answer", stop.words, system=system)
