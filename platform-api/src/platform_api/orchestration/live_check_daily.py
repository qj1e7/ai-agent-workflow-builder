"""The daily live check (ADR 0067, section 4): once a day each live workflow's writes are asked
again of the real systems, so the team hears before the run day, not on it.

- Every replica runs the loop, as connection checks run. A round claims the records in use of live
  workflows that are due, a few at a time, and moves their due time on before it asks
  (`LiveCheckRecords.claim_due`, FOR UPDATE SKIP LOCKED), so replicas don't repeat each other.
- A Doesn't fit is confirmed by a fresh second reading about 5 minutes later, at a later round.
  Only then does the workflow get its one Needs you row.
- Key refused and No answer set nothing: connection checks already show a broken key or an
  outage.
- Any reading that fits clears the row, the daily one or a run's start (`LiveCheckRecords.found`).
- The row says what doesn't fit in the words a run the check stops says, the fields Jira's answer
  named, and who can fix it (section 8, as ADR 0066's 13 Dec amendment changed it).

A record keeps this state as JSON (`live_check_json`, builder.deploys.live_check), written only
through the builder's port. The check only reads and calls no AI model. Nothing here holds a
database connection while a system is asked: the claim and each result are short transactions of
their own."""

import asyncio
import contextlib
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol

from pydantic import BaseModel, ValidationError

from platform_api.db import Clock
from platform_api.orchestration.live_check_lines import JiraNewTicket, WriteLine, line_of
from platform_api.orchestration.live_checks import DoesntFit, LiveCheck

log = logging.getLogger(__name__)

CHECK_EVERY: Final = timedelta(minutes=5)
"""How often a replica looks for records that are due, as connection checks do."""
EACH_DAY: Final = timedelta(days=1)
CONFIRM_AFTER: Final = timedelta(minutes=5)
"""A Doesn't fit raises the row only when a reading at least this long after the first agrees."""
CLAIMED_FOR: Final = timedelta(minutes=2)
"""A claimed record is due again after this, should the replica that claimed it stop. Each check
ends within 8 seconds (ADR 0067, section 5)."""
AT_ONCE: Final = 5
"""How many records a round claims and checks at once. Each check takes a database connection
only for its short reads and writes, so a round leaves the pool to everyone else."""

type LiveCheckFixBy = Literal["jira_admin", "platform_team", "n8n_copy"]
"""Who can fix a write that doesn't fit (ADR 0067, section 8, as ADR 0066 amended it): a Jira
admin, for our block, whose fields are set in code; the platform team, for our block when Jira
has no issue type by the name the platform's settings give; or someone the platform lets open the
workflow's copy in n8n, for n8n's own blocks."""


@dataclass(frozen=True)
class Problem:
    """A reading that doesn't fit, as the row says it."""

    words: str
    """The words a run the check stops says (`live_check_words`)."""
    fields: tuple[str, ...]
    """The required fields the write doesn't send, by the names Jira's create metadata gave
    them, each capped. Empty when the problem isn't a field."""
    fix_by: LiveCheckFixBy


type LiveCheckFound = Problem | Literal["fits", "no_answer"]
"""What one reading found for a record: a write that doesn't fit, every line that fits or says
Not checked, or a system that refused the key or didn't answer, which sets nothing."""


@dataclass(frozen=True)
class LiveCheckRow:
    """A workflow's Needs you row: a Doesn't fit that a second reading confirmed."""

    problem: Problem
    first_seen_at: datetime
    confirmed_at: datetime
    checked_at: datetime
    """When the reading that gave `problem` was made."""
    stopped_run: str | None
    """The run the live check stopped at its start, which Home shows as part of this row."""


@dataclass(frozen=True)
class LiveCheckState:
    """What a record in use keeps of its daily live check."""

    due_at: datetime | None = None
    """When the next reading is due. None: at once."""
    checked_at: datetime | None = None
    """When the last reading that answered was made."""
    problem: Problem | None = None
    """The newest reading that doesn't fit, until one fits."""
    first_seen_at: datetime | None = None
    confirmed_at: datetime | None = None
    """When a second reading agreed, which raised the row. None while it waits for one."""
    stopped_run: str | None = None
    """The run the live check stopped at its start (ADR 0067, section 5), until one fits."""

    @property
    def confirming(self) -> bool:
        """A first Doesn't fit waits for its second reading, which must be fresh."""
        return self.problem is not None and self.confirmed_at is None

    @property
    def row(self) -> LiveCheckRow | None:
        problem, first, confirmed, checked = (
            self.problem,
            self.first_seen_at,
            self.confirmed_at,
            self.checked_at,
        )
        if problem is None or first is None or confirmed is None or checked is None:
            return None
        return LiveCheckRow(problem, first, confirmed, checked, self.stopped_run)


def fix_by(line: WriteLine, result: DoesntFit) -> LiveCheckFixBy:
    """Our block asks as the writer: its fields are set in code, so no change to the workflow
    can fix it (ADR 0067, section 8)."""
    if isinstance(line, JiraNewTicket) and line.asks_as == "writer":
        return "platform_team" if result.issue_type_missing else "jira_admin"
    return "n8n_copy"


def found_by(check: LiveCheck) -> LiveCheckFound:
    """The result that would stop a run, as the row says it: a line that doesn't fit before a
    refused key, and that before no answer (`LiveCheck.stop`)."""
    stop = check.stop
    if stop is None:
        return "fits"
    if not isinstance(stop, DoesntFit):
        return "no_answer"
    line = next(line for line, result in check.readings if result is stop)
    return Problem(stop.words, stop.fields, fix_by(line, stop))


def after_reading(
    state: LiveCheckState | None, found: LiveCheckFound, now: datetime
) -> LiveCheckState:
    """The record's state after a reading made at `now`."""
    kept = LiveCheckState() if state is None else state
    match found:
        case "fits":
            return LiveCheckState(due_at=now + EACH_DAY, checked_at=now)
        case "no_answer":
            wait = CONFIRM_AFTER if kept.confirming else EACH_DAY
            return replace(kept, due_at=now + wait)
        case Problem():
            first = kept.first_seen_at
            if kept.problem is None or first is None:
                return replace(
                    kept,
                    due_at=now + CONFIRM_AFTER,
                    checked_at=now,
                    problem=found,
                    first_seen_at=now,
                    confirmed_at=None,
                )
            if kept.confirmed_at is None and now - first < CONFIRM_AFTER:
                return replace(kept, due_at=first + CONFIRM_AFTER, checked_at=now, problem=found)
            return replace(
                kept,
                due_at=now + EACH_DAY,
                checked_at=now,
                problem=found,
                confirmed_at=kept.confirmed_at or now,
            )


class _Problem(BaseModel):
    words: str
    fields: tuple[str, ...]
    fix_by: LiveCheckFixBy


class _State(BaseModel):
    due_at: datetime | None = None
    checked_at: datetime | None = None
    problem: _Problem | None = None
    first_seen_at: datetime | None = None
    confirmed_at: datetime | None = None
    stopped_run: str | None = None


def live_check_json(state: LiveCheckState) -> dict[str, Any]:
    """The state as a record keeps it."""
    problem = state.problem
    return {
        "due_at": _at(state.due_at),
        "checked_at": _at(state.checked_at),
        "problem": None
        if problem is None
        else {"words": problem.words, "fields": list(problem.fields), "fix_by": problem.fix_by},
        "first_seen_at": _at(state.first_seen_at),
        "confirmed_at": _at(state.confirmed_at),
        "stopped_run": state.stopped_run,
    }


def live_check_state(value: object) -> LiveCheckState | None:
    """A record's state as it keeps it. None for a record never checked, and for one this release
    can't read, which is due at once."""
    if value is None:
        return None
    try:
        kept = _State.model_validate(value)
    except ValidationError:
        return None
    problem = kept.problem
    return LiveCheckState(
        due_at=kept.due_at,
        checked_at=kept.checked_at,
        problem=None if problem is None else Problem(problem.words, problem.fields, problem.fix_by),
        first_seen_at=kept.first_seen_at,
        confirmed_at=kept.confirmed_at,
        stopped_run=kept.stopped_run,
    )


def _at(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


@dataclass(frozen=True)
class LiveCheckDue:
    record: str
    """The deploy record in use."""
    lines: tuple[Mapping[str, Any], ...]
    """Its write lines, as it keeps them (`live_check_lines.lines_json`)."""
    state: LiveCheckState | None
    """As it was when claimed."""


class LiveCheckRecords(Protocol):
    """The use case builder's records in use, which orchestration may not import."""

    async def claim_due(self, now: datetime, until: datetime, limit: int) -> Sequence[LiveCheckDue]:
        """At most `limit` records in use of live workflows whose reading is due at `now`, each
        claimed until `until`, so no other replica takes it meanwhile."""
        ...

    async def claim_use_case(self, use_case_id: str, until: datetime) -> LiveCheckDue | None:
        """The record in use of one live workflow, claimed until `until` whether or not its
        reading is due. None when it has none."""
        ...

    async def found(self, record: str, found: LiveCheckFound, now: datetime) -> None:
        """Keeps on the record what a reading made at `now` found (`after_reading`)."""
        ...

    async def stopped(self, record: str, run_id: str) -> None:
        """The live check stopped this run of the record at its start (ADR 0067, section 5)."""
        ...


class Checks(Protocol):
    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck: ...


class DailyLiveChecks:
    def __init__(self, checks: Checks, records: LiveCheckRecords, clock: Clock) -> None:
        self._checks = checks
        self._records = records
        self._clock = clock

    async def check_forever(self, stop: asyncio.Event, every: timedelta = CHECK_EVERY) -> None:
        """Reads what is due every few minutes, beside the connection checks."""
        while not stop.is_set():
            try:
                await self.check_due()
            except Exception as error:
                log.warning("the daily live check did not finish: %s", type(error).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())

    async def check_due(self) -> int:
        """Reads every record due, a few at a time, and says how many."""
        read = 0
        while True:
            at = self._clock()
            due = await self._records.claim_due(at, at + CLAIMED_FOR, AT_ONCE)
            if not due:
                return read
            ended = await asyncio.gather(
                *(self._read(record, at) for record in due), return_exceptions=True
            )
            for record, end in zip(due, ended, strict=True):
                if isinstance(end, Exception):
                    log.warning(
                        "deploy %s: the daily live check did not finish: %s",
                        record.record,
                        type(end).__name__,
                    )
            read += len(due)

    async def check_now(self, use_case_id: str) -> bool:
        """Dev sign-in only: reads one workflow's record now, and again as if `CONFIRM_AFTER`
        had passed, so a Doesn't fit becomes its row at once. It only reads. False when the
        workflow has no record in use."""
        at = self._clock()
        for now in (at, at + CONFIRM_AFTER):
            due = await self._records.claim_use_case(use_case_id, now + CLAIMED_FOR)
            if due is None:
                return False
            await self._read(due, now, fresh=True)
        return True

    async def _read(self, due: LiveCheckDue, now: datetime, *, fresh: bool = False) -> None:
        try:
            lines = [line_of(line) for line in due.lines]
        except ValueError:
            log.warning("deploy %s: its write lines can't be read, so it isn't checked", due.record)
            await self._records.found(due.record, "no_answer", now)
            return
        fresh = fresh or (due.state is not None and due.state.confirming)
        checked = await self._checks.check(lines, fresh=fresh)
        await self._records.found(due.record, found_by(checked), now)
