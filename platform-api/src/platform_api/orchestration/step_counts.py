"""How many records a run holds at its Ask an Approver steps (ADR 0070, section 5). Our API counts
them, never n8n, and keeps one count for each step call, whether the step asked or not. The count
of a step nobody was asked at is what the write gateway takes in place of an approved request."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from platform_api.db import UnitOfWork
from platform_api.orchestration.n8n_calls import Above, AskStep, Counted, EveryTime, IdField
from platform_api.orchestration.one_record import plain_id
from platform_api.orchestration.write_actions import Json, OnCount
from platform_api.shared import CountId, Digest, N8nExecutionId, RunId, new_id


def records_at(step: AskStep, changes: int, items: int) -> int:
    """What a run holds at the step: each change it proposed that is still to make, and each item
    when one of n8n's own blocks after the step could change something, or nothing was proposed.
    An item counts as one, even with a list inside it."""
    counts_items = not changes or any(guarded.changes for guarded in step.guards)
    return changes + (items if counts_items else 0)


def counted_at(step: AskStep, records: int, items: Sequence[Mapping[str, Json]]) -> Counted | None:
    """The run's records so far against the step's number, or None for a step that asks every
    time."""
    match step.when:
        case EveryTime():
            return None
        case Above(records=above, ids=ids):
            return Counted(records, above, _not_plain(ids, items))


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
    """One call of an Ask an Approver step. A retry brings the same items, in another n8n
    execution, and is the same call."""

    run_id: RunId
    step: str
    execution: N8nExecutionId
    items: Digest


class StepCounts:
    """The counts, one for each step call. Read and kept under the run's row lock, so two steps
    of a run never miss each other's."""

    async def elsewhere(self, uow: UnitOfWork, call: StepCall) -> int:
        """The records of every other step call the run made."""
        row = await (
            await uow.conn.execute(
                "SELECT coalesce(sum(here), 0) AS records FROM orchestration.step_counts "
                "WHERE run_id = %s AND (step, items) <> (%s, %s)",
                (call.run_id, call.step, call.items),
            )
        ).fetchone()
        assert row is not None
        return int(row["records"])

    async def keep(
        self,
        uow: UnitOfWork,
        call: StepCall,
        here: int,
        records: int,
        above: int | None,
        asked: bool,
        digest: Digest,
    ) -> CountId:
        """`here` is what this call brought, `records` the run's so far with it, and `digest`
        what the step asked about or let go on."""
        row = await (
            await uow.conn.execute(
                "INSERT INTO orchestration.step_counts (count_id, run_id, step, items, "
                "execution_id, here, records, above, asked, digest, counted_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (run_id, step, items) DO UPDATE SET "
                "execution_id = EXCLUDED.execution_id, here = EXCLUDED.here, "
                "records = EXCLUDED.records, above = EXCLUDED.above, asked = EXCLUDED.asked, "
                "digest = EXCLUDED.digest, counted_at = EXCLUDED.counted_at RETURNING count_id",
                (
                    new_id("cnt"),
                    call.run_id,
                    call.step,
                    call.items,
                    call.execution,
                    here,
                    records,
                    above,
                    asked,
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
