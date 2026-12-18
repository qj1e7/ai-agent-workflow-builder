"""Use react/react (ADR 0065, amended 18 Dec 2026): the version in use, with each GitHub repository
that moved named by its new name, and nothing else changed. The change that holds it goes live
only through Deploy to live."""

from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Final, cast

from pydantic import TypeAdapter

from platform_api.orchestration import RepositoryPin, RepositoryPins

RENAMES: Final = "Reads {now}, the new name of {was} on GitHub."
"""Leads what changed, for the Operator, the Approver and the Teams card."""
RENAMED_SAID: Final = "Its new name on GitHub"
NOTHING_MOVED: Final = "No repository it reads moved on GitHub, so there is nothing to change."
NOT_RENAMED: Final = (
    "{was} is set in a way the platform can’t change for you. Open it in n8n to change it."
)
CHANGE_OPEN_FIRST: Final = (
    "A change to it is open. Deploy or discard that first, then use the new name."
)


def moved_again(was: str) -> str:
    return (
        f"{was} moved again since this change was made, so it can’t go live. Discard it, then use "
        "the new name."
    )


@dataclass(frozen=True)
class Rename:
    repository: str
    """The name the version in use reads, in lower case."""
    moved_to: str
    id: int
    """GitHub's id for the repository approved under that name. The new name must lead to it."""


RENAMES_OF: Final = TypeAdapter(list[Rename])


def renames_of(value: object) -> tuple[Rename, ...]:
    return tuple(RENAMES_OF.validate_python(value or []))


def stale(renames: Iterable[Rename], moves: Iterable[Rename]) -> str | None:
    """The first name the change reads differently from where the record says it is now: the
    repository moved again, or a run read it back at its old name."""
    now = {(m.repository, m.moved_to, m.id) for m in moves}
    kept = {(r.repository, r.moved_to, r.id) for r in renames}
    return None if now == kept else sorted(r for r, _, _ in now ^ kept)[0]


def held_to(pins: RepositoryPins, renames: Iterable[Rename]) -> RepositoryPins:
    """The ids the worker found at the press, with each new name held to the id approved for its
    old name. One that leads elsewhere is pinned as no repository, so a run reads nothing from it
    and says so (ADR 0065, amended 18 Dec 2026)."""
    held = dict(pins)
    for rename in renames:
        name = rename.moved_to.casefold()
        if name in held and held[name].id != rename.id:
            held[name] = RepositoryPin(None)
    return held


def renamed(
    document: Mapping[str, Any], moves: Mapping[str, str], reading: frozenset[str]
) -> dict[str, Any]:
    """The document with each setting of a block in `reading`, the blocks code's report says read
    a moved repository, that names it whole and in any case, naming where it moved. Every other
    block stays as it was, a write's text included. `moves` is keyed by the name in lower case."""

    def swap(value: object) -> object:
        match value:
            case str() if value.casefold() in moves:
                return moves[value.casefold()]
            case dict():
                return {k: swap(v) for k, v in cast(dict[str, object], value).items()}
            case list():
                return [swap(v) for v in cast(list[object], value)]
            case _:
                return value

    copy = deepcopy(dict(document))
    for node in cast(list[dict[str, Any]], copy.get("nodes") or []):
        if "parameters" in node and node.get("name") in reading:
            node["parameters"] = swap(node["parameters"])
    return copy
