"""Gathers what the platform recorded between the last run that worked and one that stopped, for
`what_changed` to compare (#516, step 3)."""

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import Protocol

from platform_api.builder.asked_steps import system_called
from platform_api.builder.deploys import Deploy, Systems, all_counted, reached_at
from platform_api.builder.versions import Version, versions_of
from platform_api.builder.what_changed import (
    Facts,
    RanVersion,
    WentLive,
    WhatChanged,
    what_changed,
)
from platform_api.db import Connection, Database
from platform_api.orchestration import NotStopped, RanOnce, SinceItWorked, Unreadable
from platform_api.shared import RunId, UserId


class Names(Protocol):
    async def names(self, ids: Iterable[UserId]) -> Mapping[UserId, str]: ...


class WhatChangedSince:
    def __init__(self, db: Database, runs: SinceItWorked, people: Names, systems: Systems) -> None:
        self._db = db
        self._runs = runs
        self._people = people
        self._systems = systems

    async def of(self, run_id: RunId) -> WhatChanged | NotStopped | None:
        """None when the platform has no such run."""
        found = await self._runs.run(run_id)
        if found is None or isinstance(found, NotStopped):
            return found
        stopped, worked = found.stopped, found.worked
        if worked is None:
            return what_changed(None)
        async with self._db.connection("builder") as conn:
            versions = await versions_of(conn, stopped.use_case_id)
            records = await all_counted(conn, stopped.use_case_id)
            then, _ = _ran(worked, versions, records)
            now, record = _ran(stopped, versions, records)
            between = _first_live(records, then.number, now.number)
            live_at = [await _live_at(conn, each) for each in between.values()]
        names = await self._people.names([each.pressed_by for each in between.values()])
        saves, held, settings_only, inputs = await asyncio.gather(
            self._runs.saves(worked.started_at),
            self._systems.held(),
            self._systems.settings_only(),
            self._runs.inputs(stopped, worked),
        )
        went_live = tuple(
            WentLive(
                version,
                at,
                None if record.carried_path == "engine_move" else names[record.pressed_by],
                "saved_its_schedule" if record.carried_path == "save_schedule" else "deployed",
            )
            for (version, record), at in zip(between.items(), live_at, strict=True)
        )
        return what_changed(
            Facts(
                worked.started_at,
                stopped.last_at,
                then,
                now,
                went_live,
                saves,
                held,
                settings_only,
                _calls(stopped, now, record),
                inputs,
            )
        )


def _calls(stopped: RanOnce, ran: RanVersion, record: Deploy | None) -> str | None:
    """The system the step it stopped at calls. The live check stops a run before any step, over
    a write it asked about, so then it is the one system the version's writes go to."""
    if stopped.live_check:
        lines = None if record is None else record.live_lines
        systems = {str(line["system"]) for line in lines or ()}
        return systems.pop() if len(systems) == 1 else None
    if ran.document is None or stopped.stopped_at is None:
        return None
    try:
        return system_called(ran.document, stopped.stopped_at)
    except Unreadable:
        return None


def _ran(
    ran: RanOnce, versions: Sequence[Version], records: Sequence[Deploy]
) -> tuple[RanVersion, Deploy | None]:
    """The version a run ran, with its record: the one its deploy record names, else the one n8n
    says it ran, else the workflow's version when it started."""
    record = next((each for each in records if each.deploy_id == ran.deploy_record), None)
    if record is not None and record.version is not None:
        number = record.version
    else:
        same = [
            version.number
            for version in versions
            if version.held is not None and version.held.version_id == ran.n8n_version_id
        ]
        number = ran.version if not same or ran.version in same else same[0]
        record = next((each for each in reversed(records) if each.version == number), None)
    version = next((each for each in versions if each.number == number), None)
    return RanVersion(
        number,
        None if version is None else version.drawn,
        None if record is None or record.described is None else record.described.systems,
        None if record is None or record.carried_path is not None else record.pressed_at,
    ), record


def _first_live(records: Sequence[Deploy], after: int, to: int) -> dict[int, Deploy]:
    """The record that first put each version after one live, up to another, newest first."""
    first: dict[int, Deploy] = {}
    for record in records:
        if record.version is not None and after < record.version <= to:
            first.setdefault(record.version, record)
    return dict(sorted(first.items(), reverse=True))


async def _live_at(conn: Connection, record: Deploy) -> datetime:
    """A carried record is live from the moment it was made."""
    return await reached_at(conn, record.deploy_id, "on") or record.pressed_at
