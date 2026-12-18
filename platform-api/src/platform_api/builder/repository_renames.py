"""Use react/react (ADR 0065, amended 18 Dec 2026): the version in use, with each GitHub repository
that moved named by its new name, and nothing else changed. The change that holds it goes live
only through Deploy to live."""

from collections.abc import Mapping
from copy import deepcopy
from typing import Any, Final, cast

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


def renamed(document: Mapping[str, Any], moves: Mapping[str, str]) -> dict[str, Any]:
    """The document with every block setting that names a moved repository, whole and in any
    case, naming where it moved. `moves` is keyed by the name in lower case."""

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
        if "parameters" in node:
            node["parameters"] = swap(node["parameters"])
    return copy
