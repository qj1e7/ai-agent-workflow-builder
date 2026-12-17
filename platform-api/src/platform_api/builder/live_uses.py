"""Which live workflows a change on Settings touches, from the deploy records that count, by the
same rule the sweep pauses them with (ADR 0061, section 4, and ADR 0071, section 7)."""

from collections.abc import Callable
from typing import Final

from platform_api.builder.deploys import SystemPlace, counted, deploying_again, place_moved
from platform_api.builder.lifecycle import On, Paused, lifecycle_of
from platform_api.db import Database

_LIVE: Final = """
    SELECT u.use_case_id, v.name, u.paused_at, u.paused_by, u.deleted_at, u.deleted_by, u.draft,
           u.changed_outside_at, u.changed_outside, v.digest
    FROM builder.use_cases u
    JOIN builder.use_case_versions v
      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
    WHERE u.engine = 'own' AND u.n8n_workflow_id IS NOT NULL
      AND u.deleted_at IS NULL AND u.deleted_in_n8n_at IS NULL AND v.digest IS NOT NULL
    ORDER BY v.name, u.use_case_id
"""
"""The live workflows the sweep looks at (sweep._OWN)."""


class DeployUses:
    """The orchestration's LiveUses port (asks_first.LiveUses), on builder.deploys."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def using(self, said: str) -> list[str]:
        return await live_workflows_at(self._db, lambda place: place.system == said)

    async def would_pause(
        self, said: str, address: str | None, account: str | None, gives: frozenset[str] | None
    ) -> list[str]:
        now = SystemPlace(said, address, account, gives=gives)
        return await live_workflows_at(
            self._db, lambda place: place.system == said and place_moved(place, now)
        )


async def live_workflows_at(db: Database, named: Callable[[SystemPlace], bool]) -> list[str]:
    """The name of each live workflow whose record that counts has such a place in it."""
    found: list[str] = []
    async with db.connection("builder") as conn:
        rows = await (await conn.execute(_LIVE)).fetchall()
        for row in rows:
            if not isinstance(lifecycle_of(row), On | Paused):
                continue
            if await deploying_again(conn, row["use_case_id"]):
                continue
            record = await counted(conn, row["use_case_id"], row["digest"])
            described = None if record is None else record.described
            if described is not None and any(named(place) for place in described.systems):
                found.append(row["name"])
    return found
