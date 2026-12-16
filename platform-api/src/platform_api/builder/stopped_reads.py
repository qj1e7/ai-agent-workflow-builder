"""What a fix's practice runs serve in place of the made-up samples (ADR 0072).

The replay of the stop serves what the stopped run read, so practice can show the stop. Every other
case keeps made-up values, so the cases still try both sides of a condition, in the shape the
system answers now, so a fix for that shape can pass them. Code removed every private detail before
a read came here, and the practice gateway removes them again."""

from collections.abc import Collection, Mapping, Sequence
from typing import Final, Protocol

from platform_api.db import Database
from platform_api.orchestration import Play, Sample, ScenarioSpec, made_up_like
from platform_api.shared import RunId

REPLAY_THE_STOP: Final = "replay_the_stop"
"""The coordinator's own case, which replays the stop (agent-runtime's fixing/replay.py)."""
MOST_READS: Final = 10
"""The gateway takes 20 samples, and each read is two."""


class RunReads(Protocol):
    async def reads(self, run_id: RunId) -> tuple[Sample, ...]: ...


MOST_FIXES: Final = 50
"""The fixes whose reads are held at once. A fix takes minutes, so far fewer are ever running."""


class StoppedReads:
    """What the run a fix is for read, from n8n's own record of it. Each fix's reads are held in
    memory from its first practice run, and written nowhere. n8n may delete its record while the
    fix is tried, and made-up data in its place could pass a fix that fixes nothing."""

    def __init__(self, db: Database, runs: RunReads) -> None:
        self._db = db
        self._runs = runs
        self._held: dict[str, tuple[Sample, ...]] = {}

    async def of_fix(self, fix_id: str) -> tuple[Sample, ...]:
        if fix_id in self._held:
            return self._held[fix_id]
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute("SELECT run_id FROM builder.fixes WHERE fix_id = %s", (fix_id,))
            ).fetchone()
        reads = () if row is None else await self._runs.reads(RunId(row["run_id"]))
        self._held[fix_id] = reads
        if len(self._held) > MOST_FIXES:
            del self._held[next(iter(self._held))]
        return reads


def serving(
    scenarios: Sequence[ScenarioSpec], reads: Sequence[Sample], blocks: Collection[str]
) -> tuple[list[ScenarioSpec], list[Sample]]:
    """The scenarios with the sample each read serves, and the samples to send with them. `blocks`
    names the version's blocks. A read no scenario names is served the last sample of its block,
    so the made-up ones go last."""
    real = {read.block: read for read in reads if read.block in blocks}
    real = dict(list(real.items())[:MOST_READS])
    made_up = {block: made_up_like(read) for block, read in real.items()}
    return (
        [
            _replaying(scenario, real)
            if scenario.name == REPLAY_THE_STOP
            else _in_shape(scenario, made_up)
            for scenario in scenarios
        ],
        [*real.values(), *made_up.values()],
    )


def _replaying(scenario: ScenarioSpec, real: Mapping[str | None, Sample]) -> ScenarioSpec:
    """Every read as the stopped run read it, with the places the scenario says are gone."""
    plays = {
        str(block): scenario.reads.get(str(block), Play(serve="recorded")).model_copy(
            update={"sample": read.id}
        )
        for block, read in real.items()
    }
    return scenario.model_copy(update={"reads": {**scenario.reads, **plays}})


def _in_shape(scenario: ScenarioSpec, made_up: Mapping[str | None, Sample]) -> ScenarioSpec:
    """The Scenario writer may name a made-up sample, which came in the old shape."""
    plays = {
        block: play
        if play.sample is None or block not in made_up
        else play.model_copy(update={"sample": made_up[block].id})
        for block, play in scenario.reads.items()
    }
    return scenario.model_copy(update={"reads": plays})
