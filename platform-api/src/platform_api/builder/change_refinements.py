"""Fix it for me when a change's practice cases fail (ADR 0055, amended 9 Dec 2026, I4).

A change to a live workflow (ADR 0058, decision 5) is read back and tried on practice systems
when its opener presses Done. When a case fails there, an Operator may ask Fix it for me beside
the failures, before Deploy to live. It is the loop that refines a draft's Check (ADR 0054,
section 7, `refinements.py`), started from the change's own candidate: the version the cases
ran, with the plan Done read back. The Scenario writer, the simulation on practice systems in
the sandbox n8n and the Fix drafter run under a fix's limits, and the drafter changes only the
blocks where a case failed. It writes nothing, posts nothing, asks nobody and never reaches the
platform's n8n.

The refined version is kept only while the refinement runs, with no setting changed, the change
inside the blocks where a case failed, a simulation platform-api ran that every case passed, and
the safety checker's grade of safe. It then replaces the change's candidate, which is graded and
tried on practice systems again as any read-back is. It goes live only as any change does:
through Deploy to live, with the approval switch's one Approver who isn't a party. Who asked for
the refinement is a party. Each candidate is refined once."""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, LiteralString, Protocol, cast

from platform_api.builder.changes import FIXING_SAID, ChangeRow, ChangeState, ChangeView
from platform_api.builder.drafted_views import RefinementRoundView, RefinementState, RefinementView
from platform_api.builder.drafted_workflows import DraftedWorkflows, NotFound, Refused
from platform_api.builder.fix_parts import (
    CHANGE_REFINE,
    MOST_CALLS,
    FixRevisionOut,
    ModelCall,
    refine_token,
)
from platform_api.builder.fixed_values import (
    FIXED_VALUES,
    FixedValue,
    fixed_lines,
    fixed_values,
    logged,
)
from platform_api.builder.fixes import (
    NOT_READY,
    OFF,
    UNSAFE,
    NotStored,
    all_clear,
    approvers_kept,
    changed_blocks,
    named_digest,
    plan_key,
    same_shape,
    settings_kept,
)
from platform_api.builder.refinements import (
    CALL_COLUMNS,
    ENDED,
    MOST_NAMED,
    NOT_STORED,
    NOT_TAKEN,
    OUTSIDE,
    REFINE_TIME_LIMIT,
    SETTING,
    UNCHANGED_SAID,
    UNPROVEN,
    WHY_SAID,
    RefineModels,
    RefineRuntime,
    RefineSettings,
    checked_case,
    event_key,
    failed_at,
    gave_up_why,
    replaced,
    tried,
)
from platform_api.builder.simulation_views import SimulationView
from platform_api.builder.simulations import Simulations, regraded_at
from platform_api.db import Connection, Database, hold_workflow, json
from platform_api.monitoring import FixData, FixHandedBackData, FixProposedData
from platform_api.orchestration import (
    CauseFound,
    FixAccepted,
    RefineAsked,
    RefineStartRequest,
    WorkflowPlan,
)
from platform_api.shared import Principal, Role, UserId, new_id

log = logging.getLogger(__name__)

# The words people see. Each is listed under "Words to confirm" in the pull request.
OFFERED: Final = (
    "A case failed on practice systems. I can fix the blocks where it failed and try every case "
    "again."
)
GAVE_UP_SAID: Final = "I couldn’t fix it. {why}"
NOTHING_TO_FIX: Final = "No case failed on practice systems, so there’s nothing to fix."
FIXED_ONCE: Final = "This version was fixed once already."
CANT_FIX: Final = "This change can’t be fixed here. Edit it in the sandbox instead."
FIX_OFF: Final = OFF
"""One wording for the fact, on a change's practice cases and on a stopped run."""
FIXING_NOW: Final = "It’s being fixed now."
NO_MODEL_FIX: Final = "No AI model is connected yet, so it can’t be fixed."
NOT_STARTED: Final = f"{WHY_SAID[NOT_TAKEN]} Try again."
TRIED_ONCE: Final = "Fix it for me was tried on this version already."
NOT_HELD_SAID: Final = (
    "I fixed it on practice systems, but a case failed when it was checked again. Edit it in the "
    "sandbox instead."
)


def fixed_said(rounds: int) -> str:
    return (
        f"Fixed on practice systems in {rounds} {'round' if rounds == 1 else 'rounds'}. "
        "It’s checked again like any change."
    )


class ChangeSide(Protocol):
    """What a change's refinement reaches of the changes."""

    async def view(self, change_id: str, viewer: Principal) -> ChangeView | NotFound: ...

    async def keep_refined(
        self,
        change_id: str,
        digest: str,
        document: Mapping[str, Any],
        by: UserId,
        marked: Callable[[Connection, str], Awaitable[None]],
    ) -> str | Refused: ...


@dataclass(frozen=True)
class ChangeRefineRow:
    fix_id: str
    change_id: str
    digest: str
    asked_by: UserId
    started_at: datetime
    ends_by: datetime
    refined_digest: str | None
    refined_key: str | None
    unchanged: bool
    proposed_at: datetime | None
    handed_back_at: datetime | None
    handed_back_why: str | None
    simulated: Mapping[str, Mapping[str, Any]]
    replaced_at: datetime | None
    changed: tuple[FixedValue, ...]
    """What the fix it kept set, as platform-api found it (ADR 0055, amended 13 Dec 2026)."""

    def state(self, now: datetime) -> RefinementState:
        if self.refined_digest is not None:
            return "refined"
        if self.unchanged:
            return "unchanged"
        if self.handed_back_at is not None or now >= self.ends_by:
            return "gave_up"
        return "refining"

    @property
    def ended(self) -> bool:
        return self.proposed_at is not None or self.handed_back_at is not None


class ChangeRefinements:
    def __init__(
        self,
        db: Database,
        drafted: DraftedWorkflows,
        simulations: Simulations,
        runtime: RefineRuntime,
        models: RefineModels,
        settings: RefineSettings,
    ) -> None:
        self._db = db
        self._drafted = drafted
        self._simulations = simulations
        self._runtime = runtime
        self._models = models
        self.settings = settings
        self._changes: ChangeSide | None = None

    def serve(self, changes: ChangeSide) -> None:
        """The changes, bound once both are built."""
        self._changes = changes

    @property
    def available(self) -> bool:
        """Simulation mode's model is on, and there is a simulation n8n here."""
        return self.settings.on and self._simulations.available

    # The start

    async def start(self, change_id: str, person: Principal) -> ChangeView | Refused | NotFound:
        """Starts Fix it for me on the change's candidate, for an Operator, whom the route
        checked, while the change offers it. A start the agent runtime didn't take tried nothing,
        so it says so and the offer stays."""
        changes = self._changes
        if changes is None or not self.available:
            return Refused(FIX_OFF)
        view = await changes.view(change_id, person)
        if isinstance(view, NotFound):
            return view
        offer = view.refinement
        if offer is None:
            return Refused(NOTHING_TO_FIX)
        if offer.state == "refining":
            return Refused(FIXING_NOW)
        if offer.state != "offered" or not offer.can_start:
            return Refused(FIXED_ONCE if offer.state == "refined" else TRIED_ONCE)
        model = await self._models.access()
        if model is None:
            return Refused(NO_MODEL_FIX)
        ran = await self._drafted.change_plan(change_id)
        if ran is None:
            return Refused(CANT_FIX)
        gaps = await self._simulations.gaps(ran.digest)
        blocks = {b.name for b in ran.plan.blocks}
        failed = [checked_case(case, blocks) for case in gaps.failed][:MOST_NAMED]
        if not failed:
            return Refused(NOTHING_TO_FIX)
        facts = await self._drafted.drafter_facts()
        row = await self._begin(change_id, ran.digest, person.user_id)
        if isinstance(row, Refused):
            return row
        token = refine_token(
            self.settings.signing_key, change_id, row.fix_id, row.ends_by, CHANGE_REFINE
        )
        asked = RefineStartRequest(
            drafted_id=change_id,
            request=RefineAsked(
                fix_id=row.fix_id,
                asked_by=person.user_id,
                ends_by=row.ends_by,
                version=ran.plan,
                failed=failed,
                not_reached=[],
            ),
            facts=facts,
            model=model,
            platform_url=self.settings.platform_url,
            token=token,
        )
        try:
            answer = await self._runtime.start_refinement(asked)
            detail = None if isinstance(answer, FixAccepted) else answer.detail
        except Exception as error:
            # Only the error's type: its words could quote the change.
            detail = type(error).__name__
        if detail is not None:
            log.warning("change refinement %s: the runtime didn't take it: %s", row.fix_id, detail)
            await self._not_taken(change_id, row.fix_id)
            return Refused(NOT_STARTED)
        log.info("%s asked Fix it for me on change %s", person.user_id, change_id)
        return await changes.view(change_id, person)

    async def _begin(
        self, change_id: str, digest: str, asked_by: UserId
    ) -> ChangeRefineRow | Refused:
        """Keeps the refinement, one for each change at a time and one for each candidate, under
        the change's refinement lock. A candidate the fix no longer holds, one the runtime never
        took, one whose fix ran out of time with nothing kept, or one whose outdated result was
        tried again since its fix ended with nothing kept, may be fixed again (`_holds`), until
        MOST_RELEASED of the candidate's fixes were released.
        A fix that ran out of time without a word from the coordinator is ended here first."""
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"refine:{change_id}", alone=True)
            regraded = await regraded_at(uow.conn, digest)
            rows = await _rows_of(uow.conn, change_id)
            released = _released(rows, digest)
            for row in rows:
                if row.state(uow.now) == "refining":
                    return Refused(FIXING_NOW)
                if _holds(row, digest, uow.now, regraded, released):
                    return Refused(FIXED_ONCE if row.refined_digest is not None else TRIED_ONCE)
                if _ran_out(row, uow.now) and row.handed_back_at is None:
                    await uow.conn.execute(
                        "UPDATE builder.change_refinements SET handed_back_at = %s,"
                        " handed_back_why = 'time_limit' WHERE fix_id = %s",
                        (uow.now, row.fix_id),
                    )
                if row.digest == digest and replaced(
                    row.state(uow.now), row.started_at, regraded, released
                ):
                    await uow.conn.execute(
                        "UPDATE builder.change_refinements SET replaced_at = %s"
                        " WHERE fix_id = %s AND replaced_at IS NULL",
                        (uow.now, row.fix_id),
                    )
            fix_id = new_id("fix")
            await uow.conn.execute(
                "INSERT INTO builder.change_refinements (fix_id, change_id, digest, asked_by,"
                " started_at, ends_by) VALUES (%s, %s, %s, %s, %s, %s)",
                (fix_id, change_id, digest, asked_by, uow.now, uow.now + REFINE_TIME_LIMIT),
            )
            row = await _row(uow.conn, fix_id)
        assert row is not None
        return row

    # What the change panel shows

    async def working(self, change_id: str) -> bool:
        """Whether a fix is working on the change now, so Deploy to live waits for it."""
        async with self._db.connection("builder") as conn:
            rows = await _rows_of(conn, change_id)
        return any(row.state(self._db.clock()) == "refining" for row in rows)

    async def view(
        self,
        row: ChangeRow,
        state: ChangeState,
        simulation: SimulationView | None,
        viewer: Principal,
    ) -> RefinementView | None:
        """The refinement of the change's candidate, or of the one it came from, as it stands.
        Or the offer to an Operator, once the candidate is checked, safe, a plan holds it, and a
        case failed on practice systems, where refining is on and a model is connected. Where it
        would be offered but refining is off here, the line that says so, in place of a button."""
        if row.digest is None or state not in ("read_back", "checked"):
            # Once Deploy to live was pressed, a fix can no longer be kept, so none shows.
            return None
        failed = (
            simulation is not None
            and simulation.state == "done"
            and any(c.verdict == "failed" for c in simulation.cases)
        )
        async with self._db.connection("builder") as conn:
            regraded = await regraded_at(conn, row.digest)
            rows = await _rows_of(conn, row.change_id)
            released = _released(rows, row.digest)
            for kept in rows:
                if _holds(kept, row.digest, self._db.clock(), regraded, released):
                    return await self._view_of(conn, kept, held=not failed)
        operator = Role.OPERATOR in viewer.roles
        if not (operator and state == "checked" and row.grade == "can_run"):
            return None
        if not failed:
            return None
        if not (await self._simulations.gaps(row.digest)).failed:
            return None
        if await self._models.access() is None:
            return None
        if await self._drafted.change_plan(row.change_id) is None:
            return None
        if not self.available:
            return RefinementView(
                state="off", said=FIX_OFF, rounds=[], revision=None, ends_by=None, can_start=False
            )
        return RefinementView(
            state="offered", said=OFFERED, rounds=[], revision=None, ends_by=None, can_start=True
        )

    async def _view_of(
        self, conn: Connection, row: ChangeRefineRow, *, held: bool
    ) -> RefinementView:
        """`held`: no case failed when the fixed version was tried on practice systems again, so
        the panel never calls a version fixed while its own cases say otherwise."""
        state = row.state(self._db.clock())
        rounds = await _rounds(conn, row.fix_id)
        match state:
            case "refined":
                said = fixed_said(len(rounds)) if held else NOT_HELD_SAID
            case "unchanged":
                said = UNCHANGED_SAID
            case "gave_up":
                why = row.handed_back_why or "time_limit"
                done = await tried(conn, "builder.change_refinement_events", row.fix_id)
                ran = await self._drafted.change_plan(row.change_id)
                original = None if ran is None else row.simulated.get(plan_key(ran.plan))
                part = sorted(failed_at(original))
                why = gave_up_why(why, done, rounds, row.simulated, part)
                said = GAVE_UP_SAID.format(why=why)
            case _:
                said = FIXING_SAID
        return RefinementView(
            state=state,
            said=said,
            rounds=rounds,
            revision=None,
            ends_by=row.ends_by if state == "refining" else None,
            can_start=False,
        )

    # What the coordinator's routes reach

    async def note(self, change_id: str, fix_id: str, data: FixData) -> str | None:
        """One event of the refinement, kept by the change under the rules a drafted workflow's
        refinement keeps them (`Refinements.note`)."""
        kind, number = event_key(data)
        async with self._db.transaction("builder") as uow:
            row = await _row(uow.conn, fix_id, lock=True)
            if row is None or row.change_id != change_id:
                return "not_started"
            same = await (
                await uow.conn.execute(
                    "SELECT data FROM builder.change_refinement_events"
                    " WHERE fix_id = %s AND kind = %s AND number = %s",
                    (fix_id, kind, number),
                )
            ).fetchone()
            written = data.model_dump(mode="json")
            if same is not None:
                return None if same["data"] == written else "conflict"
            for_time = isinstance(data, FixHandedBackData) and data.why == "time_limit"
            if row.ended or (uow.now >= row.ends_by and not for_time):
                return "ended"
            if isinstance(data, FixProposedData) and not _names_what_was_kept(row, data):
                raise NotStored(NOT_STORED)
            await uow.conn.execute(
                "INSERT INTO builder.change_refinement_events (fix_id, kind, number, data, at)"
                " VALUES (%s, %s, %s, %s, %s)",
                (fix_id, kind, number, json(written), uow.now),
            )
            if isinstance(data, FixProposedData):
                await uow.conn.execute(
                    "UPDATE builder.change_refinements SET proposed_at = %s WHERE fix_id = %s",
                    (uow.now, fix_id),
                )
            elif isinstance(data, FixHandedBackData):
                await uow.conn.execute(
                    "UPDATE builder.change_refinements SET handed_back_at = %s,"
                    " handed_back_why = %s WHERE fix_id = %s",
                    (uow.now, data.why, fix_id),
                )
        return None

    async def store(
        self, change_id: str, fix_id: str, plan: WorkflowPlan, cause: CauseFound | None
    ) -> FixRevisionOut:
        """The refined version as the change's candidate, once, or the candidate as checked when
        it comes back unchanged. NotStored says why not."""
        row = await self._row(fix_id)
        if row is None or row.change_id != change_id or self._changes is None:
            raise NotStored(ENDED, 409)
        ran = await self._drafted.change_plan(change_id)
        if ran is None:
            raise NotStored(ENDED, 409)
        key = plan_key(plan)
        if row.refined_key == key and row.refined_digest is not None:
            return FixRevisionOut(version=ran.version, digest=named_digest(row.refined_digest))
        if row.ended or row.state(self._db.clock()) != "refining" or ran.digest != row.digest:
            raise NotStored(ENDED, 409)
        original = ran.plan
        part = set(cause.failed_part) if cause is not None else set[str]()
        if not all_clear(row.simulated.get(key), changed_blocks(original, plan), part):
            raise NotStored(UNPROVEN, 409)
        if plan == original:
            await self._unchanged(fix_id)
            return FixRevisionOut(version=ran.version, digest=named_digest(row.digest))
        if not settings_kept(original, plan) or not approvers_kept(original, plan, ran.sources):
            raise NotStored(SETTING)
        if (
            not part
            or not part <= failed_at(row.simulated.get(plan_key(original)))
            or not same_shape(original, plan)
            or not changed_blocks(original, plan) <= part
        ):
            raise NotStored(OUTSIDE)
        laid = await self._drafted.fix_laid(ran, plan, ran.sources)
        if laid is None:
            raise NotStored(NOT_READY, 503)
        if laid.grade != "can_run":
            raise NotStored(UNSAFE)
        values = fixed_values(original, plan, await self._in_use(change_id))
        kept = await self._changes.keep_refined(
            change_id,
            row.digest,
            laid.document,
            row.asked_by,
            lambda conn, refined: _mark_refined(
                conn, fix_id, refined, key, self._db.clock(), values
            ),
        )
        if isinstance(kept, Refused):
            raise NotStored(kept.words, 409)
        log.info(
            "change refinement %s: kept a new candidate of %s, asked by %s. It changed %s",
            fix_id,
            change_id,
            row.asked_by,
            logged(values),
        )
        return FixRevisionOut(version=ran.version, digest=named_digest(kept))

    async def fixed(self, change_id: str, digest: str | None) -> list[str]:
        """What Fix it for me set, one line for each block, while the candidate `digest` is the
        version it kept. Nothing once the candidate is another."""
        if digest is None:
            return []
        async with self._db.connection("builder") as conn:
            rows = await _rows_of(conn, change_id)
        kept = next((r for r in rows if r.refined_digest == digest), None)
        return [] if kept is None else fixed_lines(kept.changed)

    async def _in_use(self, change_id: str) -> WorkflowPlan | None:
        """The plan of the version in use the change was made from."""
        async with self._db.connection("builder") as conn:
            found = await (
                await conn.execute(
                    "SELECT use_case_id, base_version FROM builder.changes WHERE change_id = %s",
                    (change_id,),
                )
            ).fetchone()
        if found is None:
            return None
        ran = await self._drafted.version_plan(found["use_case_id"], int(found["base_version"]))
        return None if ran is None else ran.plan

    async def time_zone(self, fix_id: str) -> str | None:
        """The time zone the change's candidate runs on, which the refinement keeps."""
        row = await self._row(fix_id)
        ran = None if row is None else await self._drafted.change_plan(row.change_id)
        return None if ran is None else ran.time_zone

    async def take_call(self, fix_id: str, kind: ModelCall) -> bool:
        column = CALL_COLUMNS[kind]
        async with self._db.transaction("builder") as uow:
            taken = await (
                await uow.conn.execute(
                    f"UPDATE builder.change_refinements SET {column} = {column} + 1"
                    f" WHERE fix_id = %s AND {column} < %s RETURNING fix_id",
                    (fix_id, MOST_CALLS[kind]),
                )
            ).fetchone()
        return taken is not None

    async def simulated_on(
        self, fix_id: str, plan: WorkflowPlan, results: Mapping[str, Any]
    ) -> None:
        """Keeps a simulation platform-api ran, each case's latest grade on the plan."""
        key = plan_key(plan)
        async with self._db.transaction("builder") as uow:
            row = await _row(uow.conn, fix_id, lock=True)
            if row is None:
                return
            kept = {**row.simulated.get(key, {}), **results}
            await uow.conn.execute(
                "UPDATE builder.change_refinements SET simulated = simulated || %s"
                " WHERE fix_id = %s",
                (json({key: kept}), fix_id),
            )

    async def _not_taken(self, change_id: str, fix_id: str) -> None:
        """Ends a refinement the runtime never took, at once, and says why in plain words."""
        await self.note(change_id, fix_id, FixHandedBackData(fix_id=fix_id, why="gave_up"))
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.change_refinements SET handed_back_why = %s,"
                " handed_back_at = coalesce(handed_back_at, %s) WHERE fix_id = %s",
                (NOT_TAKEN, uow.now, fix_id),
            )

    async def _row(self, fix_id: str) -> ChangeRefineRow | None:
        async with self._db.connection("builder") as conn:
            return await _row(conn, fix_id)

    async def _unchanged(self, fix_id: str) -> None:
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.change_refinements SET unchanged = true WHERE fix_id = %s",
                (fix_id,),
            )


def _holds(
    row: ChangeRefineRow, digest: str, now: datetime, regraded: datetime | None, released: int
) -> bool:
    """The refinement belongs to the candidate `digest`: the fixed version it kept, or the
    candidate it started from while it runs or once it ended without a fix. Opening the change
    again keeps the fixed version in the copy (I15), so a candidate a person changed after the
    fix is a new one, never fixed. A start the runtime never
    took tried nothing, and a fix that ran out of time kept nothing, so none of them holds it.
    Nor does one that ended without a fix once the candidate's outdated result was tried again
    since it began, `regraded`, while fewer than MOST_RELEASED of its fixes were `released`
    (`replaced`), nor one already released."""
    if row.refined_digest is not None:
        return digest == row.refined_digest
    if row.handed_back_why == NOT_TAKEN or _ran_out(row, now) or row.replaced_at is not None:
        return False
    return digest == row.digest and not replaced(row.state(now), row.started_at, regraded, released)


def _released(rows: Sequence[ChangeRefineRow], digest: str) -> int:
    """How many fixes of the candidate an outdated practice result released."""
    return sum(1 for r in rows if r.digest == digest and r.replaced_at is not None)


def _ran_out(row: ChangeRefineRow, now: datetime) -> bool:
    """It ran out of time with nothing kept, as one does when the coordinator or platform-api
    stopped midway."""
    if row.refined_digest is not None or row.unchanged:
        return False
    if row.handed_back_why == "time_limit":
        return True
    return row.handed_back_at is None and row.proposed_at is None and now >= row.ends_by


async def _mark_refined(
    conn: Connection,
    fix_id: str,
    refined: str,
    key: str,
    now: datetime,
    values: Sequence[FixedValue],
) -> None:
    """The fixed candidate's digest, kept in the transaction that makes it the candidate, while
    the refinement still runs: one that ended, or whose time ran out while `store` laid the plan
    out, keeps nothing."""
    row = await _row(conn, fix_id, lock=True)
    if row is None or row.ended or now >= row.ends_by:
        raise NotStored(ENDED, 409)
    await conn.execute(
        "UPDATE builder.change_refinements SET refined_digest = %s, refined_key = %s,"
        " changed = %s WHERE fix_id = %s",
        (refined, key, json(FIXED_VALUES.dump_python(list(values), mode="json")), fix_id),
    )


def _names_what_was_kept(row: ChangeRefineRow, data: FixProposedData) -> bool:
    if row.refined_digest is not None:
        return data.digest == named_digest(row.refined_digest)
    return row.unchanged and data.digest == named_digest(row.digest)


async def _rounds(conn: Connection, fix_id: str) -> list[RefinementRoundView]:
    rows = await (
        await conn.execute(
            "SELECT data FROM builder.change_refinement_events"
            " WHERE fix_id = %s AND kind = 'fix_round' ORDER BY number",
            (fix_id,),
        )
    ).fetchall()
    return [
        RefinementRoundView(
            round=r["data"]["round"], passed=r["data"]["passed"], scenarios=r["data"]["scenarios"]
        )
        for r in rows
    ]


SELECT: Final[LiteralString] = (
    "SELECT fix_id, change_id, digest, asked_by, started_at, ends_by, refined_digest,"
    " refined_key, unchanged, proposed_at, handed_back_at, handed_back_why, simulated,"
    " replaced_at, changed FROM builder.change_refinements"
)


async def _row(conn: Connection, fix_id: str, lock: bool = False) -> ChangeRefineRow | None:
    query = f"{SELECT} WHERE fix_id = %s" + (" FOR UPDATE" if lock else "")
    row = await (await conn.execute(query, (fix_id,))).fetchone()
    return None if row is None else _from(row)


async def _rows_of(conn: Connection, change_id: str) -> list[ChangeRefineRow]:
    """A change's refinements, the newest first."""
    rows = await (
        await conn.execute(f"{SELECT} WHERE change_id = %s ORDER BY started_at DESC", (change_id,))
    ).fetchall()
    return [_from(row) for row in rows]


def _from(r: Mapping[str, Any]) -> ChangeRefineRow:
    return ChangeRefineRow(
        fix_id=r["fix_id"],
        change_id=r["change_id"],
        digest=r["digest"],
        asked_by=UserId(r["asked_by"]),
        started_at=r["started_at"],
        ends_by=r["ends_by"],
        refined_digest=r["refined_digest"],
        refined_key=r["refined_key"],
        unchanged=r["unchanged"],
        proposed_at=r["proposed_at"],
        handed_back_at=r["handed_back_at"],
        handed_back_why=r["handed_back_why"],
        simulated=cast(Mapping[str, Mapping[str, Any]], r["simulated"] or {}),
        replaced_at=r["replaced_at"],
        changed=tuple(FIXED_VALUES.validate_python(r["changed"] or [])),
    )
