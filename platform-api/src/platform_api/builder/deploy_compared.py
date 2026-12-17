"""What a deploy's approval compares its version with (ADR 0074): for the decision card, the last
approved version its press found and what differs from it (`Since`), and for the page, what
differs from the version in use, with that approval's own page. Code compares the stored
versions, never a model."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from zoneinfo import ZoneInfo

from platform_api.builder.deploys import Deploy
from platform_api.builder.drafted_views import ComparedView
from platform_api.builder.versions import NO_CHANGE, as_n8n_runs, changes_between
from platform_api.db import Connection
from platform_api.decision_card import each
from platform_api.orchestration import Unreadable, read_flow

SAME_VERSION: Final = "The workflow itself didn’t change."
NEVER_APPROVED: Final = "No version of this workflow was approved before, so read all of it."
CANT_COMPARE: Final = "We can’t compare this with version {version}, so read all of it."
GOES_BACK: Final = "Goes back to version {version}, as it was."
NO_PAGE: Final = "Its approval page wasn’t kept."


@dataclass(frozen=True)
class ApprovedVersion:
    version: int
    by: tuple[str, ...]
    """Who approved it, by name, in order."""
    at: datetime | None
    """When the last of them did. None when the platform didn't keep it."""


@dataclass(frozen=True)
class BackTo:
    """The earlier version a roll back goes to."""

    version: int
    approved: ApprovedVersion | None
    """Its own approval, or None when no Approver approved it."""


@dataclass(frozen=True)
class Since:
    """What the card's What changed row starts from (ADR 0074, section 3)."""

    approved: ApprovedVersion | None
    """The last approved version, or None when no version was approved before."""
    edits: tuple[str, ...] | None
    """What differs from it. Empty when the workflow is the same, and None when code can't
    compare the two, or there is none to compare with."""
    in_use: int
    in_use_edits: int | None
    """How many differences the page lists from the version in use. None when code can't compare
    them."""
    no_approver: tuple[int, ...]
    """The versions since, up to the one in use, that went live without an Approver."""
    back_to: BackTo | None = None


def readable(document: Mapping[str, Any]) -> bool:
    try:
        read_flow(as_n8n_runs(document))
    except Unreadable:
        return False
    return True


def edits_between(
    before: Mapping[str, Any] | None, after: Mapping[str, Any]
) -> tuple[str, ...] | None:
    """What differs from `before`, with a word where a new value isn't shown. None when the
    platform holds no document for it, or can't read one of the two, which is never read as
    unchanged."""
    if before is None or not readable(before) or not readable(after):
        return None
    return tuple(e for e in changes_between(before, after, say_hidden=True) if e != NO_CHANGE)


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


def differs(in_use: int, edits: tuple[str, ...] | None) -> list[str]:
    """The page's lines of what differs from the version in use: the edits the card counts
    (`edits_between`), or the one line that says there are none or that code can't compare."""
    if edits is None:
        return [CANT_COMPARE.format(version=in_use)]
    return list(edits) or [NO_CHANGE]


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
