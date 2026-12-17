from collections.abc import Collection, Mapping
from typing import Protocol

from platform_api.db import Database
from platform_api.monitoring import RanWorkflow
from platform_api.shared import RunId, UseCaseId


class RunsKnown(Protocol):
    async def use_cases_of(self, run_ids: Collection[RunId]) -> dict[RunId, UseCaseId]: ...


class WorkflowsByRun:
    """Names the workflow of each run for AI usage, deleted workflows included."""

    def __init__(self, db: Database, runs: RunsKnown) -> None:
        self._db = db
        self._runs = runs

    async def workflows_of(self, run_ids: Collection[RunId]) -> Mapping[RunId, RanWorkflow]:
        ran = await self._runs.use_cases_of(run_ids)
        workflows = await self.workflows_called(set(ran.values()))
        return {run: workflows[use_case] for run, use_case in ran.items() if use_case in workflows}

    async def workflows_called(
        self, use_case_ids: Collection[UseCaseId]
    ) -> Mapping[UseCaseId, RanWorkflow]:
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT u.use_case_id, v.name, u.deleted_at IS NOT NULL AS deleted"
                    " FROM builder.use_cases u JOIN builder.use_case_versions v"
                    " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
                    " WHERE u.use_case_id = ANY(%s)",
                    (list(use_case_ids),),
                )
            ).fetchall()
        return {
            UseCaseId(row["use_case_id"]): RanWorkflow(
                UseCaseId(row["use_case_id"]), row["name"], row["deleted"]
            )
            for row in rows
        }
