"""The deploy records, as a save of the Tell flow on Settings needs them (ADR 0063, section 5).

A record keeps what it named. Beside a Tell's place that named no flow it keeps the first flow
connected after the deploy, who connected it and when, and beside a host named before ADR 0063
the flow in use at the upgrade. That pauses nothing. The save asks first how many live
workflows a different flow would pause, by the same rule the sweep pauses them with."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any, Final

from platform_api.builder.deploys import (
    TELL_NONE,
    TELL_SYSTEMS,
    FirstFlow,
    SystemPlace,
    counted,
    deploying_again,
    flow_of,
    place_json,
    tell_moved,
)
from platform_api.builder.lifecycle import On, Paused, lifecycle_of
from platform_api.db import Database, UnitOfWork, json
from platform_api.orchestration import FlowMark, TellFlowConnected

_NAMING_NONE: Final = """
    SELECT deploy_id, pressed_at, systems FROM builder.deploys
    WHERE jsonb_typeof(systems) = 'array' AND EXISTS (
        SELECT 1 FROM jsonb_array_elements(systems) AS place
        WHERE place->>'system' = ANY(%(tells)s) AND NOT place ? 'first'
          AND coalesce(place->>'address', '') NOT LIKE 'flow:%%'
          AND coalesce(place->>'address', '') NOT LIKE 'address:%%'
    )
    ORDER BY deploy_id
    FOR UPDATE
"""
_LIVE: Final = """
    SELECT u.use_case_id, u.paused_at, u.paused_by, u.deleted_at, u.deleted_by, u.draft,
           u.changed_outside_at, u.changed_outside, v.digest
    FROM builder.use_cases u
    JOIN builder.use_case_versions v
      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
    WHERE u.engine = 'own' AND u.n8n_workflow_id IS NOT NULL
      AND u.deleted_at IS NULL AND u.deleted_in_n8n_at IS NULL AND v.digest IS NOT NULL
"""
"""The live workflows the sweep looks at (sweep._OWN)."""


def _first_for(
    place: Mapping[str, Any], pressed_at: datetime, flows: Sequence[TellFlowConnected]
) -> TellFlowConnected | None:
    if place.get("address") == TELL_NONE:
        return next((f for f in flows if f.at >= pressed_at), None)
    # A host named before ADR 0063 goes by the flow in use at the upgrade, and no other.
    return next((f for f in flows if f.at_upgrade), None)


def _with_first(place: SystemPlace, flow: TellFlowConnected) -> SystemPlace:
    first = FirstFlow(flow.flow.mark, flow.flow.end, flow.by, flow.by_name, flow.at)
    return replace(place, first=first)


class DeployTellRecords:
    """The orchestration's TellRecords port (teams_setup.TellRecords), on builder.deploys."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def note_first(self, flows: Sequence[TellFlowConnected]) -> None:
        """Beside each record's Tell place that named no flow, the first flow connected after the
        record, and beside a host named before, the flow in use at the upgrade. A place with one
        already keeps it, so a second call changes nothing."""
        ordered = sorted(flows, key=lambda f: f.at)
        if not ordered:
            return
        async with self._db.transaction("builder") as uow:
            rows = await (
                await uow.conn.execute(_NAMING_NONE, {"tells": sorted(TELL_SYSTEMS)})
            ).fetchall()
            for row in rows:
                await self._note(uow, row, ordered)

    async def _note(
        self, uow: UnitOfWork, row: Mapping[str, Any], flows: Sequence[TellFlowConnected]
    ) -> None:
        changed = False
        kept: list[dict[str, Any]] = []
        for found in row["systems"]:
            place = dict(found)
            if (
                place.get("system") in TELL_SYSTEMS
                and "first" not in place
                and flow_of(SystemPlace(place["system"], place.get("address"), None)) is None
                and (flow := _first_for(place, row["pressed_at"], flows)) is not None
            ):
                named = SystemPlace(place["system"], place.get("address"), place.get("account"))
                place = place_json(_with_first(named, flow)) | {
                    k: v for k, v in place.items() if k not in ("system", "address", "account")
                }
                changed = True
            kept.append(place)
        if changed:
            await uow.conn.execute(
                "UPDATE builder.deploys SET systems = %s WHERE deploy_id = %s",
                (json(kept), row["deploy_id"]),
            )

    async def would_pause(self, flow: FlowMark) -> int:
        """How many live workflows connecting `flow` would pause: each the sweep looks at whose
        record that counts has a Tell place that goes by another flow (`tell_moved`)."""
        now = SystemPlace("Teams", flow.mark, None)
        return await live_workflows_at(
            self._db, lambda place: place.system in TELL_SYSTEMS and tell_moved(place, now)
        )


async def would_pause_at(db: Database, now: SystemPlace) -> int:
    """How many live workflows pause once the platform holds the system as `now`: each whose
    record that counts names another address or account for it (ADR 0071, section 7)."""
    return await live_workflows_at(db, lambda place: place.system == now.system and place != now)


async def live_workflows_at(db: Database, named: Callable[[SystemPlace], bool]) -> int:
    """How many live workflows have a record that counts with such a place in it."""
    found = 0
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
                found += 1
    return found
