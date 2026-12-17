"""How many records a run holds at its Ask an Approver steps (ADR 0070, section 5). Our API counts
them, never n8n, and keeps one count for each step call, whether the step asked or not. A run
tried again makes new step calls, so its records count again: a step that makes a record would make
it again. The count of a step nobody was asked at is what the write gateway takes in place of an
approved request."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from platform_api.db import UnitOfWork
from platform_api.orchestration.n8n_calls import Above, AskStep, EveryTime, GuardedStep, IdField
from platform_api.orchestration.one_record import plain_id
from platform_api.orchestration.runs import Counted
from platform_api.orchestration.write_actions import Json, OnCount
from platform_api.shared import CountId, Digest, N8nExecutionId, RunId, new_id


def records_held(guards: Sequence[GuardedStep], changes: int, items: int) -> int:
    """What a run holds at a step that guards these blocks: each change it proposed that is still
    to make, and each item when one of n8n's own blocks after the step could change something, or
    nothing was proposed. An item counts as one, even with a list inside it."""
    counts_items = not changes or any(guarded.changes for guarded in guards)
    return changes + (items if counts_items else 0)


def records_at(step: AskStep, changes: int, items: int) -> int:
    return records_held(step.guards, changes, items)


@dataclass(frozen=True)
class Held:
    """The records a run holds at a step call: what the call brought, and what the run had counted
    before it."""

    here: int
    tries_before: int
    """Counted in another n8n execution of the run."""
    steps_before: int
    """Counted at another step of the same execution."""

    @property
    def records(self) -> int:
        return self.here + self.tries_before + self.steps_before


def counted_at(step: AskStep, held: Held, items: Sequence[Mapping[str, Json]]) -> Counted | None:
    """The run's records so far against the step's number, or None for a step that asks every
    time."""
    match step.when:
        case EveryTime():
            return None
        case Above(records=above, ids=ids):
            return Counted(
                held.records, above, _not_plain(ids, items), held.tries_before, held.steps_before
            )


def _not_plain(
    ids: Sequence[IdField], items: Sequence[Mapping[str, Json]]
) -> tuple[str, int] | None:
    """The first field, with its item's number, whose value n8n would put in a web address and
    isn't a plain id."""
    for number, item in enumerate(items, 1):
        for field in ids:
            if not plain_id(_value(item, field)):
                return ".".join(field), number
    return None


def _value(item: Mapping[str, Json], field: IdField) -> Json:
    value: Json = item
    for name in field:
        value = value.get(name) if isinstance(value, Mapping) else None
    return value


@dataclass(frozen=True)
class StepCall:
    """One call of an Ask an Approver step. A step has one call in an n8n execution, which n8n may
    send again."""

    run_id: RunId
    step: str
    execution: N8nExecutionId


class StepCounts:
    """The counts, one for each step call. Read and kept under the run's row lock, so two steps
    of a run never miss each other's."""

    async def before(self, uow: UnitOfWork, call: StepCall, here: int) -> Held:
        """What the run holds with the records this call brought."""
        row = await (
            await uow.conn.execute(
                "SELECT coalesce(sum(here) FILTER (WHERE execution_id <> %(execution)s), 0) "
                "AS tries, coalesce(sum(here) FILTER (WHERE execution_id = %(execution)s "
                "AND step <> %(step)s), 0) AS steps "
                "FROM orchestration.step_counts WHERE run_id = %(run_id)s",
                {"run_id": call.run_id, "step": call.step, "execution": call.execution},
            )
        ).fetchone()
        assert row is not None
        return Held(here, int(row["tries"]), int(row["steps"]))

    async def keep(
        self,
        uow: UnitOfWork,
        call: StepCall,
        held: Held,
        counted: Counted | None,
        digest: Digest,
    ) -> CountId:
        """`counted` is None for a step that asks every time, and `digest` is of what the step
        asked about or let go on."""
        row = await (
            await uow.conn.execute(
                "INSERT INTO orchestration.step_counts (count_id, run_id, execution_id, step, "
                "here, records, above, asked, digest, counted_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (run_id, execution_id, step) DO UPDATE SET here = EXCLUDED.here, "
                "records = EXCLUDED.records, above = EXCLUDED.above, asked = EXCLUDED.asked, "
                "digest = EXCLUDED.digest, counted_at = EXCLUDED.counted_at RETURNING count_id",
                (
                    new_id("cnt"),
                    call.run_id,
                    call.execution,
                    call.step,
                    held.here,
                    held.records,
                    None if counted is None else counted.above,
                    counted is None or counted.asks,
                    digest,
                    uow.now,
                ),
            )
        ).fetchone()
        assert row is not None
        return CountId(row["count_id"])

    async def let_go_on(self, uow: UnitOfWork, count_id: CountId) -> OnCount | None:
        """The count of a step nobody was asked at, for the write gateway."""
        row = await (
            await uow.conn.execute(
                "SELECT run_id, records, above, digest FROM orchestration.step_counts "
                "WHERE count_id = %s AND NOT asked",
                (count_id,),
            )
        ).fetchone()
        if row is None:
            return None
        return OnCount(
            count_id, RunId(row["run_id"]), row["records"], row["above"], Digest(row["digest"])
        )
