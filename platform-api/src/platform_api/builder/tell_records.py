"""The deploy records, as a save of the Tell flow on Settings needs them (ADR 0063, section 5).

A record keeps what it named. Beside a Tell's place that named no flow it keeps the first flow
connected after the deploy, who connected it and when, and beside a host named before ADR 0063
the flow in use at the upgrade. That pauses nothing. The save asks first, naming the live
workflows a different flow would pause, by the same rule the sweep pauses them with."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any, Final

from platform_api.builder.deploys import (
    TELL_NONE,
    TELL_SYSTEMS,
    FirstFlow,
    SystemPlace,
    flow_of,
    place_json,
    tell_moved,
)
from platform_api.builder.live_uses import live_workflows_at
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

    async def would_pause(self, flow: FlowMark) -> list[str]:
        """The live workflows connecting `flow` would pause: each the sweep looks at whose
        record that counts has a Tell place that goes by another flow (`tell_moved`)."""
        now = SystemPlace("Teams", flow.mark, None)
        return await live_workflows_at(
            self._db, lambda place: place.system in TELL_SYSTEMS and tell_moved(place, now)
        )
