"""A workflow still held in someone's n8n space from before ADR 0058, or left outside the
platform's n8n project by a move that didn't finish. Until the legacy drain
(platform_api/legacy_n8n_drain.py) has taken it back, the platform fails closed: no write and no
run acts on it, and only Pause still works, since stopping changes no document. This module goes
with the drain."""

from dataclasses import dataclass
from typing import Final

from platform_api.db import Connection

HELD_BEFORE: Final = (
    "This workflow is still in someone’s n8n space from before, so nothing can change or run "
    "in it until the platform has taken it back. That takes a minute or two. Pause still works."
)


@dataclass(frozen=True)
class HeldBefore:
    words: str = HELD_BEFORE


async def held_before(conn: Connection, use_case_id: str) -> HeldBefore | None:
    """Why nothing may act on the workflow now, read under the caller's lock, or None."""
    row = await (
        await conn.execute(
            "SELECT held_by, n8n_stranded_at FROM builder.use_cases WHERE use_case_id = %s",
            (use_case_id,),
        )
    ).fetchone()
    if row is None or (row["held_by"] is None and row["n8n_stranded_at"] is None):
        return None
    return HeldBefore()
