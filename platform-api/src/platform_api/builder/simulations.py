"""A workflow version tried on practice systems (ADR 0054). Once the safety checker has graded a
version, code runs it through its scenarios in the simulation n8n, in the background, and keeps
code's grades by the version's digest. A Check card reads them back for the digest of the version
it shows, so a changed version never shows an older result. A digest is tried once, whichever
workflow holds it: a drafted revision and the workflow it is set up as share one try.

A version's running row is written in the transaction that keeps it (`claim`), and the
simulation starts once it commits (`start`), so a poll never reads a new version as untried.

A checked change's or draft's first read tries its version again once its finished try is
outdated, graded on facts that changed since (`catch_up`), so a GRADE_RULE change never leaves a
version that was checked before as never tried. A version kept again whose try got no answer or
ran past its limit is tried again too, as when Done reads the same copy back (I21).

Test run on a draft starts a finished try of its version again (ADR 0061, amended 9 Dec 2026),
never while a deploy of the draft is on its way, so the result an Approver decides beside stays,
and never for the version whose deploy's test run failed, which is test-run in the platform's n8n.

A finished try keeps what it was graded on: the grader's rule and which of the agents the version
names never propose (ADR 0055, amended 6 Dec 2026). Once those differ from the facts now, as when
an agent's card gains a write tool, the try counts as never tried, so Try it now runs it again
(the Fable review of D3, major 1).

A simulation is not a run. It never writes a run or an activity event, and never stands in for
the test run that Turn on starts. A failed case blocks nothing: the card leads with it, and the
person decides. Where there is no simulation n8n, the card says so and claims no result, and a
try that runs past its limit counts as ended: the card shows it as not finished, never as
running for good."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Protocol, cast

from platform_api.builder.deploys import newest_and_going
from platform_api.builder.simulation_views import (
    SimulatedBlockView,
    SimulatedCaseView,
    SimulationView,
)
from platform_api.builder.versions import run_digest
from platform_api.db import Connection, Database, hold_workflow, json
from platform_api.orchestration import (
    DIDNT_ANSWER,
    GRADE_RULE,
    KNOWN_WRITES_RULE,
    SIMULATION_SECONDS,
    WAIT_LIMIT_SECONDS,
    KnownOptions,
    NotSimulated,
    Simulated,
    SimulationOut,
    agents_named,
    never_proposes,
    workflow_digest,
)
from platform_api.request_cause import apart

log = logging.getLogger(__name__)

NO_SIMULATION: Final = "Practice copies aren’t available here."
SIMULATING: Final = "Trying it on practice copies."
"""The running state's one wording, which the card shows too."""
NOT_FINISHED: Final = "It didn’t finish on practice copies in time, so there is no result."
"""A try past its limit, in the card's words."""
NOTHING_TO_TRY: Final = "There’s nothing to try again on practice copies."
ON_ITS_WAY: Final = "It’s on its way to live, so its practice result stays as it is."
TESTED_SINCE: Final = "Deploy to live tested it since, so it isn’t tried on practice copies again."
NOT_REACHED: Final = "No case reached it."
"""Why practice didn't run a step it could have run: no case's run got that far."""


@dataclass(frozen=True)
class DraftVersion:
    """A draft's newest version, which Test run may try again once its try finished (I6)."""

    use_case_id: str
    document: Mapping[str, Any]


@dataclass(frozen=True)
class Claimed:
    """A version's try, claimed in the transaction that keeps the version and started after."""

    digest: str
    document: Mapping[str, Any]
    started_at: datetime


class Simulating(Protocol):
    async def run(
        self, version: Mapping[str, Any], never_propose: frozenset[str] = frozenset()
    ) -> Simulated | NotSimulated: ...


type KnownNow = Callable[[], Awaitable[KnownOptions]]
"""The safety checker's known options as they are now, as the draft's card reads its notes."""


def _short(digest: str) -> str:
    """Enough of a digest to name its try in a log line."""
    return digest[:12]


class Simulations:
    def __init__(
        self,
        db: Database,
        driver: Simulating | None,
        *,
        limit: timedelta = timedelta(seconds=SIMULATION_SECONDS),
    ) -> None:
        self._db = db
        self._driver = driver
        self._limit = limit
        self._closed = False
        self._running: dict[str, tuple[asyncio.Task[None], datetime]] = {}
        self._known: KnownNow | None = None

    def knows_agents_from(self, known: KnownNow) -> None:
        """Where each try reads the agents the platform knows never propose, once the builder's
        facts exist, so its grader counts the same Agents as known write steps as the card's risk
        note does (ADR 0055, amended 6 Dec 2026). Until then every Agent counts."""
        self._known = known

    async def _never_propose(self) -> frozenset[str]:
        return frozenset() if self._known is None else never_proposes(await self._known())

    async def _current(self, result: Mapping[str, Any]) -> bool:
        """Whether a finished try was graded on the facts as they are now. One whose facts can't
        be read now is not, the strict side."""
        return await self._graded_now(result) is True

    async def _graded_now(self, result: Mapping[str, Any]) -> bool | None:
        """True when a finished try was graded on the facts as they are now, False once they
        differ, and None when they can't be read now, when it may still be current. A try kept
        before tries kept their mark, by another rule or by another grade, differs. A version
        that names no agent never reads them."""
        found = result.get("graded_on")
        if not isinstance(found, dict):
            return False
        mark = cast(dict[str, Any], found)
        named, kept = mark.get("agents"), mark.get("never_propose")
        if mark.get("rule") != KNOWN_WRITES_RULE or mark.get("grade") != GRADE_RULE:
            return False
        if not isinstance(named, list):
            return False
        if not isinstance(kept, list):
            return False
        if not named:
            return not kept
        try:
            never = await self._never_propose()
        except Exception as error:
            log.warning("could not read the agents for a practice result: %s", type(error).__name__)
            return None
        return _graded_on(frozenset(cast(list[str], named)), never) == mark

    async def _stale(self, digest: str) -> datetime | None:
        """When a finished try that is no longer current finished, so Try again can redo it."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT finished_at, result FROM builder.simulations"
                    " WHERE digest = %s AND state = 'done'",
                    (digest,),
                )
            ).fetchone()
        if row is None or await self._current(row["result"]):
            return None
        return cast(datetime, row["finished_at"])

    @property
    def available(self) -> bool:
        """Whether there is a simulation n8n here."""
        return self._driver is not None

    def _going(self, digest: str) -> bool:
        """A try still under way. Past its limit it counts as ended, whatever its task does."""
        going = self._running.get(digest)
        if going is None:
            return False
        task, started_at = going
        return not task.done() and self._db.clock() - started_at <= self._limit

    async def claim(
        self, conn: Connection, document: Mapping[str, Any], now: datetime
    ) -> Claimed | None:
        """The one claim for every version, a drafted revision's and a workflow's: the running
        row for its digest's first try, in the transaction that keeps the version. None where
        there is no simulation n8n, once shutdown began, or when the digest has a try already,
        unless that try is outdated (`_redo`), got no answer or ran past its limit (`_retry`).
        The caller starts it once the transaction commits."""
        if self._driver is None or self._closed:
            return None
        digest = workflow_digest(document)
        started_at = (
            await _insert(conn, digest, now)
            or await self._redo(conn, digest, now)
            or await self._retry(conn, digest, now)
        )
        return None if started_at is None else Claimed(digest, dict(document), started_at)

    async def _retry(self, conn: Connection, digest: str, now: datetime) -> datetime | None:
        """The running row again for a try with no result that Try again would start: the
        practice systems didn't answer, or it ran past its limit (I21). Its result was never
        graded, so `regraded_at` stays and no paid refinement is released."""
        row = await (
            await conn.execute(
                "UPDATE builder.simulations SET state = 'running', started_at = %s,"
                " finished_at = NULL, result = NULL, said = NULL, again = false"
                " WHERE digest = %s AND ((state = 'not_run' AND again)"
                " OR (state = 'running' AND started_at < %s)) RETURNING started_at",
                (now, digest, now - self._limit),
            )
        ).fetchone()
        return None if row is None else cast(datetime, row["started_at"])

    async def _redo(self, conn: Connection, digest: str, now: datetime) -> datetime | None:
        """The running row again for a finished try that is no longer current, as one an older
        grade graded, so a version kept again is never shown that grade. None otherwise."""
        row = await (
            await conn.execute(
                "SELECT result FROM builder.simulations WHERE digest = %s AND state = 'done'"
                " FOR UPDATE",
                (digest,),
            )
        ).fetchone()
        if row is None:
            return None
        graded_now = await self._graded_now(row["result"])
        if graded_now is True:
            return None
        # Only an outdated result marks the try regraded: one whose facts can't be read now may
        # still be current, so it is tried again without releasing a refinement.
        redone = await (
            await conn.execute(
                "UPDATE builder.simulations SET state = 'running', started_at = %s,"
                " finished_at = NULL, result = NULL, said = NULL, again = false,"
                " regraded_at = coalesce(%s, regraded_at) WHERE digest = %s AND state = 'done'"
                " RETURNING started_at",
                (now, now if graded_now is False else None, digest),
            )
        ).fetchone()
        return None if redone is None else cast(datetime, redone["started_at"])

    async def catch_up(
        self,
        digest: str,
        document: Mapping[str, Any],
        *,
        untried: bool = False,
        draft: DraftVersion | None = None,
    ) -> bool:
        """Tries a checked version again at its first read once its finished try is outdated:
        graded on facts that changed since, as when GRADE_RULE changes (browser check of
        d39c9c2ae). Only Done and keeping a revision claim a try, so without this a version
        checked before stays never tried until someone keeps it again. `untried` tries one that
        has no try at all too, for a change, which offers Try again only for a try with no
        result, and for a draft stored with a key's old name (#560). Nothing else is tried again:
        a current try, one whose facts can't be read now, one that wasn't run, one past its
        limit, or a `draft`'s while its deploy keeps its result (`_kept_for`), read under the
        lock Deploy to live takes, as Test run does (ADR 0061). Two reads at once start it once:
        the row moves to running only from the finished try they read, and a first try is
        inserted once. False when nothing was started."""
        if self._driver is None or self._closed or self._going(digest):
            return False
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT state, finished_at, result FROM builder.simulations WHERE digest = %s",
                    (digest,),
                )
            ).fetchone()
        if row is not None and (
            row["state"] != "done" or await self._graded_now(row["result"]) is not False
        ):
            return False
        if row is None and not untried:
            return False
        async with self._db.transaction("builder") as uow:
            if draft is not None:
                await hold_workflow(uow.conn, f"deploy:{draft.use_case_id}", alone=True)
                if await _kept_for(uow.conn, draft) is not None:
                    return False
            if row is None:
                started_at = await _insert(uow.conn, digest, uow.now)
            else:
                redone = await (
                    await uow.conn.execute(
                        "UPDATE builder.simulations SET state = 'running', started_at = %s,"
                        " finished_at = NULL, result = NULL, said = NULL, again = false,"
                        " regraded_at = %s WHERE digest = %s AND state = 'done'"
                        " AND finished_at = %s RETURNING started_at",
                        (uow.now, uow.now, digest, row["finished_at"]),
                    )
                ).fetchone()
                started_at = None if redone is None else cast(datetime, redone["started_at"])
        if started_at is None:
            return False
        await self.start(Claimed(digest, dict(document), started_at))
        return True

    async def start(self, claimed: Claimed | None) -> None:
        """Runs the try a claim began, in the background. Should that fail, its row reads as not
        finished once past the limit, with Try again."""
        driver = self._driver
        if claimed is None or driver is None or self._closed:
            return
        digest = claimed.digest
        try:
            if (older := self._running.get(digest)) is not None:
                older[0].cancel()
            run = self._run(driver, digest, dict(claimed.document), claimed.started_at)
            task = asyncio.create_task(run, context=apart())
            self._running[digest] = (task, claimed.started_at)
            task.add_done_callback(lambda _: self._forget(digest, task))
        except Exception as error:
            log.error("could not start simulating %s: %s", _short(digest), type(error).__name__)

    async def again(
        self, digest: str, document: Mapping[str, Any], draft: DraftVersion | None = None
    ) -> bool:
        """Tries the version again when it was never tried, wasn't run, ran past its limit, or
        was graded on facts that changed since. Test run on a `draft` does so once its try
        finished too, while nothing keeps its result (`_kept_for`). That is read here, under the
        lock Deploy to live takes, so a try never blanks a result an Approver was just asked
        about (ADR 0061, amended 9 Dec 2026). False when nothing was started."""
        if self._driver is None or self._closed or self._going(digest):
            return False
        stale = await self._stale(digest)
        async with self._db.transaction("builder") as uow:
            finished_too = False
            if draft is not None:
                await hold_workflow(uow.conn, f"deploy:{draft.use_case_id}", alone=True)
                finished_too = await _kept_for(uow.conn, draft) is None
            started_at = await _insert(uow.conn, digest, uow.now)
            if started_at is None:
                row = await (
                    await uow.conn.execute(
                        "UPDATE builder.simulations SET state = 'running', started_at = %s,"
                        " finished_at = NULL, result = NULL, said = NULL, again = false"
                        " WHERE digest = %s"
                        " AND (state = 'not_run' OR (state = 'running' AND started_at < %s)"
                        " OR (state = 'done' AND (finished_at = %s OR %s)))"
                        " RETURNING started_at",
                        (uow.now, digest, uow.now - self._limit, stale, finished_too),
                    )
                ).fetchone()
                started_at = None if row is None else cast(datetime, row["started_at"])
        if started_at is None:
            return False
        await self.start(Claimed(digest, dict(document), started_at))
        return True

    def _forget(self, digest: str, task: asyncio.Task[None]) -> None:
        going = self._running.get(digest)
        if going is not None and going[0] is task:
            del self._running[digest]

    def cancel(self) -> None:
        """Stops every simulation this process started and refuses new ones, as a shutdown does.
        Each stays running in the table, so past its limit the card shows it as not finished."""
        self._closed = True
        for task, _ in self._running.values():
            task.cancel()

    async def settle(self) -> None:
        """Waits for every simulation this process started, as a test or a shutdown does."""
        while going := [task for task, _ in self._running.values() if not task.done()]:
            await asyncio.gather(*going, return_exceptions=True)

    async def _run(
        self, driver: Simulating, digest: str, version: dict[str, Any], started_at: datetime
    ) -> None:
        try:
            never = await self._never_propose()
            graded_on = _graded_on(agents_named(version), never)
            done = await asyncio.wait_for(driver.run(version, never), self._limit.total_seconds())
        except TimeoutError:
            # Kept as it is: past its limit the card shows it as not finished.
            log.warning("the simulation of %s ran past its limit", _short(digest))
            return
        except Exception as error:
            # Only the error's type: its words could hold the version's.
            log.error("the simulation of %s failed: %s", _short(digest), type(error).__name__)
            done, graded_on = NotSimulated(DIDNT_ANSWER, again=True), None
        try:
            await self._keep(digest, started_at, done, graded_on)
        except Exception as error:
            log.error(
                "could not keep the simulation of %s: %s", _short(digest), type(error).__name__
            )

    async def _keep(
        self,
        digest: str,
        started_at: datetime,
        done: Simulated | NotSimulated,
        graded_on: Mapping[str, Any] | None,
    ) -> None:
        """Kept only for the try it began, so an older try never overwrites a newer one."""
        match done:
            case Simulated(out=out, notes=notes):
                result = {**_result(out, notes), "graded_on": graded_on}
                state, said, again = "done", None, False
            case NotSimulated(words=words, again=again):
                state, result, said = "not_run", None, words
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.simulations SET state = %s, finished_at = %s, result = %s,"
                " said = %s, again = %s WHERE digest = %s AND state = 'running'"
                " AND started_at = %s",
                (
                    state,
                    uow.now,
                    None if result is None else json(result),
                    said,
                    again,
                    digest,
                    started_at,
                ),
            )

    def _empty(self) -> SimulationView:
        return SimulationView(
            state="unavailable",
            started_at=None,
            case_seconds=WAIT_LIMIT_SECONDS,
            tried=0,
            passed=0,
            cases=[],
            not_tried=[],
            said=None,
            can_try_again=False,
        )

    def waiting(self) -> SimulationView:
        """A version that still needs a setting, tried once every setting is filled. Where there
        is no simulation n8n it is never tried, and the card says so instead."""
        empty = self._empty()
        return empty.model_copy(update={"state": "waiting"}) if self.available else empty

    async def gaps(self, digest: str) -> Gaps:
        """The failed cases and the blocks no case reached in a finished try of the digest, or
        none while it isn't done."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT result FROM builder.simulations WHERE digest = %s AND state = 'done'",
                    (digest,),
                )
            ).fetchone()
        result: Mapping[str, Any] = {} if row is None else row["result"]
        if row is not None and not await self._current(result):
            return Gaps((), ())
        return Gaps(tuple(result.get("failed", ())), tuple(result.get("not_reached", ())))

    async def not_again(self, shown: SimulationView | None, draft: DraftVersion | None) -> str:
        """Why a press on this result started nothing, in words to show."""
        if shown is not None and shown.state == "running":
            return SIMULATING
        if shown is None or shown.state != "done" or draft is None:
            return NOTHING_TO_TRY
        async with self._db.connection("builder") as conn:
            return await _kept_for(conn, draft) or NOTHING_TO_TRY

    async def view(
        self, digest: str, operator: bool, draft: DraftVersion | None = None
    ) -> SimulationView:
        """A version's simulation, by its digest, as this person may act on it. A `draft`'s an
        Operator may try again once its try finished too, while nothing keeps its result (I6)."""
        empty = self._empty()
        if not self.available:
            return empty
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT state, started_at, result, said, again FROM builder.simulations"
                    " WHERE digest = %s",
                    (digest,),
                )
            ).fetchone()
        can_start = operator and not self._closed
        if row is None:
            return empty.model_copy(update={"state": "not_started", "can_try_again": can_start})
        started_at = cast(datetime, row["started_at"])
        at = {"started_at": started_at}
        match row["state"]:
            case "running" if self._db.clock() - started_at > self._limit:
                return empty.model_copy(
                    update={**at, "state": "not_finished", "can_try_again": can_start}
                )
            case "running":
                return empty.model_copy(update={**at, "state": "running"})
            case "not_run":
                return empty.model_copy(
                    update={
                        **at,
                        "state": "not_run",
                        "said": row["said"],
                        "can_try_again": can_start and bool(row["again"]),
                    }
                )
            case _ if not await self._current(row["result"]):
                return empty.model_copy(update={"state": "not_started", "can_try_again": can_start})
            case _:
                done = _done(empty.model_copy(update=at), row["result"])
                if not can_start or draft is None:
                    return done
                async with self._db.connection("builder") as conn:
                    kept = await _kept_for(conn, draft)
                return done.model_copy(update={"can_try_again": kept is None})


async def _kept_for(conn: Connection, draft: DraftVersion) -> str | None:
    """Why a draft's finished try stays as it is, in words to show, or None when Test run may try
    it again (ADR 0061, amended 9 Dec 2026). While a deploy of it is on its way, an Approver
    decides beside that result, so nobody replaces it. The version whose deploy's test run
    failed is test-run in the platform's n8n, so it has no second Test run here."""
    newest, going = await newest_and_going(conn, draft.use_case_id)
    if going:
        return ON_ITS_WAY
    if newest is None or newest.state != "test_failed":
        return None
    # A drafted revision's press names its workflow digest, and a layout's its run digest.
    digests = (workflow_digest(draft.document), run_digest(draft.document))
    return TESTED_SINCE if newest.digest in digests else None


async def regraded_at(conn: Connection, digest: str) -> datetime | None:
    """When the digest's try last began again because its result was outdated, graded on facts
    that changed since (`_redo`, `catch_up`), or None if it never did. Test run and Try again
    leave it as it was, as does a try that wasn't run or ran past its limit."""
    row = await (
        await conn.execute(
            "SELECT regraded_at FROM builder.simulations WHERE digest = %s", (digest,)
        )
    ).fetchone()
    return None if row is None else cast(datetime | None, row["regraded_at"])


async def _insert(conn: Connection, digest: str, now: datetime) -> datetime | None:
    """A first try for the digest, or None when it has one already."""
    row = await (
        await conn.execute(
            "INSERT INTO builder.simulations (digest, state, started_at)"
            " VALUES (%s, 'running', %s) ON CONFLICT (digest) DO NOTHING RETURNING started_at",
            (digest, now),
        )
    ).fetchone()
    return None if row is None else cast(datetime, row["started_at"])


def _graded_on(named: frozenset[str], never: frozenset[str]) -> dict[str, Any]:
    """What a try's grade rests on: the grader's rule and grade, the agents the version names,
    and which of them never propose, as the grader counted them."""
    return {
        "rule": KNOWN_WRITES_RULE,
        "grade": GRADE_RULE,
        "agents": sorted(named),
        "never_propose": sorted(named & never),
    }


def _result(out: SimulationOut, notes: Mapping[str, str]) -> dict[str, Any]:
    """What the card shows of code's grades, with the explainer's sentence beside a failure."""
    return {
        "tried": out.tried,
        "passed": out.passed,
        "cases": [
            {
                "kind": r.kind,
                "verdict": r.verdict,
                "expected": r.expected,
                "happened": r.happened,
                "note": notes.get(r.name) if r.verdict == "failed" else None,
            }
            for r in out.results
        ],
        "not_tried": [{"block": n.block, "why": n.why} for n in out.coverage.not_tried],
        "not_reached": list(out.coverage.not_reached),
        "failed": [
            {"kind": r.kind, "step": r.step, "why": r.ending}
            for r in out.results
            if r.verdict == "failed"
        ],
    }


@dataclass(frozen=True)
class Gaps:
    """What a refinement can start from (ADR 0054, section 7): each case that failed, where and
    how it ended, and the blocks no case reached. A try kept before these were kept has none."""

    failed: tuple[Mapping[str, Any], ...]
    not_reached: tuple[str, ...]

    def __bool__(self) -> bool:
        return bool(self.failed or self.not_reached)


def _done(view: SimulationView, result: Mapping[str, Any]) -> SimulationView:
    """A finished try as the card reads it. A step no case reached is a step practice didn't
    run, as a pinned one is, so the result names it and is never all clear (walk 12 Dec)."""
    pinned = [SimulatedBlockView.model_validate(n) for n in result["not_tried"]]
    unreached = [
        SimulatedBlockView(block=name, why=NOT_REACHED) for name in result.get("not_reached", ())
    ]
    return view.model_copy(
        update={
            "state": "done",
            "tried": result["tried"],
            "passed": result["passed"],
            "cases": [SimulatedCaseView.model_validate(c) for c in result["cases"]],
            "not_tried": [*pinned, *unreached],
        }
    )
