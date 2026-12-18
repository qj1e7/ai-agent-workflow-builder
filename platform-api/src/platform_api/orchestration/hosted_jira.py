"""What n8n's own Jira blocks can't do on a Jira the company hosts (ADR 0079, section 3).

Read from the block in n8n 2.42.6. It drops labels without a word, since it shows its Labels field
for Cloud or for a user name and password, never for a token. It names people by Cloud's account
id, which such a Jira doesn't know, and it asks for a changelog at an address only Cloud has.

Pure."""

from collections.abc import Mapping
from typing import Any, Final, cast

JIRA_BLOCKS: Final = frozenset({"n8n-nodes-base.jira", "n8n-nodes-base.jiraTool"})

LABELS: Final = (
    "“{name}” sets labels, and n8n leaves them out on a Jira your company hosts. Take the labels "
    "out."
)
PERSON: Final = (
    "“{name}” looks up or deletes a person, which n8n can’t do on a Jira your company hosts."
)
CHANGELOG: Final = (
    "“{name}” reads a ticket’s changelog, which n8n can’t do on a Jira your company hosts. Use Get "
    "an issue, with changelog under Expand."
)
PEOPLE: Final = (
    "“{name}” emails people by name, which n8n can’t do on a Jira your company hosts. Pick a "
    "group, the assignee or the reporter."
)


def cant_there(document: Mapping[str, Any]) -> list[str]:
    """A line for each step that n8n can't do there, with what to do instead."""
    nodes = cast(list[Mapping[str, Any]], document.get("nodes") or [])
    return [
        words.format(name=node.get("name"))
        for node in nodes
        if node.get("type") in JIRA_BLOCKS and not node.get("disabled")
        if (words := _cant(_inside(node, "parameters"))) is not None
    ]


def _cant(parameters: Mapping[str, Any]) -> str | None:
    # n8n leaves a value out when it is the one the block starts on.
    does = (parameters.get("resource", "issue"), parameters.get("operation", "create"))
    match does:
        case ("issue", "create" | "update" as change):
            sets = _inside(parameters, "additionalFields" if change == "create" else "updateFields")
            return LABELS if sets.get("labels") or sets.get("serverLabels") else None
        case ("issue", "changelog"):
            return CHANGELOG
        case ("issue", "notify") if not parameters.get("jsonParameters"):
            picked = _inside(parameters, "notificationRecipientsUi")
            return PEOPLE if _inside(picked, "notificationRecipientsValues").get("users") else None
        case ("user", "get" | "delete"):
            return PERSON
        case _:
            return None


def _inside(held: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    value = held.get(name)
    return cast(Mapping[str, Any], value) if isinstance(value, Mapping) else {}
