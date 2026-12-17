"""What a deploy's approval page compares its version with (ADR 0074, building order 2): what
differs from the version in use, and the last approved version its press found, with that
approval's own page. Code compares the stored versions, never a model. The decision card doesn't
read it."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Final
from zoneinfo import ZoneInfo

from platform_api.builder.deploys import Deploy
from platform_api.builder.drafted_views import ComparedView
from platform_api.builder.versions import changes_between
from platform_api.db import Connection
from platform_api.decision_card import each

SAME_VERSION: Final = "The workflow itself didn’t change."
NEVER_APPROVED: Final = "No version of this workflow was approved before, so read all of it."
CANT_COMPARE: Final = "We can’t compare this with version {version}, so read all of it."
NO_PAGE: Final = "Its approval page wasn’t kept."


async def version_document(
    conn: Connection, use_case_id: str, version: int
) -> Mapping[str, Any] | None:
    row = await (
        await conn.execute(
            "SELECT document FROM builder.use_case_versions"
            " WHERE use_case_id = %s AND version = %s",
            (use_case_id, version),
        )
    ).fetchone()
    return None if row is None else row["document"]


def differs(in_use: int, held: Mapping[str, Any] | None, new: Mapping[str, Any]) -> list[str]:
    """What differs from the version in use, `held`. A version the platform holds no document
    for is said, never read as unchanged."""
    if held is None:
        return [CANT_COMPARE.format(version=in_use)]
    return changes_between(held, new)


def compared_view(
    in_use: int,
    changes: list[str],
    before: Deploy | None,
    names: Sequence[str],
    at: datetime | None,
    zone: ZoneInfo,
) -> ComparedView:
    """`before` is the deploy of the last approved version, `names` who approved it, and `at` when
    the last of them did, or None when the platform didn't keep it."""
    if before is None:
        said = NEVER_APPROVED
    else:
        who = "".join(piece.text for piece in each(names))
        here = None if at is None else at.astimezone(zone)
        when = "" if here is None else f" on {here.day} {here:%b %Y}"
        page = "" if before.approval_id is not None else f" {NO_PAGE}"
        said = (
            f"The last version an Approver approved is version {before.version}."
            f" {who} approved it{when}.{page}"
        )
    return ComparedView(
        in_use=in_use,
        changes=changes,
        last_approved=said,
        last_approval_id=None if before is None else before.approval_id,
    )
