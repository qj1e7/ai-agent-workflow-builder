"""No two workflows share a name, so a line such as "Carol asks to set up Weekly digest" names
one workflow. A new workflow whose name is taken gets the next free number after it, and the
Planner's set-up card says that name before it is set up."""

import re
from collections.abc import Collection
from typing import Final

from platform_api.db import Connection

NAME_LIMIT: Final = 80
NUMBERED: Final = re.compile(r"^(.*\S) (\d+)$")


def free_name(wanted: str, taken: Collection[str]) -> str:
    """The name, or the next free number after it when another workflow has it. Names match
    whatever their case."""
    wanted = wanted.strip()
    used = {name.strip().casefold() for name in taken}
    if wanted.casefold() not in used:
        return wanted
    numbered = NUMBERED.match(wanted)
    base, number = (numbered[1], int(numbered[2]) + 1) if numbered else (wanted, 2)
    while True:
        end = f" {number}"
        name = f"{base[: NAME_LIMIT - len(end)].rstrip()}{end}"
        if name.casefold() not in used:
            return name
        number += 1


async def names_in_use(conn: Connection, besides: str) -> list[str]:
    """Every workflow's name but the one `besides` names: each workflow not deleted, paused or
    not, by the name of the version in use, and each drafted workflow neither discarded nor set
    up yet, by its newest plan's name."""
    rows = await (
        await conn.execute(
            "SELECT v.name FROM builder.use_cases u JOIN builder.use_case_versions v"
            " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
            " WHERE u.deleted_at IS NULL AND u.use_case_id <> %s"
            " UNION ALL"
            " SELECT name FROM (SELECT DISTINCT ON (d.drafted_id) r.plan->>'name' AS name"
            " FROM builder.drafted_workflows d"
            " JOIN builder.drafted_revisions r ON r.drafted_id = d.drafted_id"
            " WHERE d.discarded_at IS NULL AND d.set_up_at IS NULL AND r.plan IS NOT NULL"
            " AND d.use_case_id <> %s ORDER BY d.drafted_id, r.revision DESC) newest",
            (besides, besides),
        )
    ).fetchall()
    return [row["name"] for row in rows]
