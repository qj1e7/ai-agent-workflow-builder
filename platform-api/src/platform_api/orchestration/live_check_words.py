"""The words of the live check (ADR 0067), in one place, so the run's stop, the Approver's page,
checks before deploy and the Needs you row say the same thing.

The three lines a run shows are ADR 0067's table, word for word. A name Jira gives, such as a
field's, goes in only as capped data (`field_name`): it comes from Jira's create metadata answer,
never from an error, and a system's own error text never goes in at all.

Pure."""

import re
from collections.abc import Sequence
from typing import Final

from platform_api.orchestration.system_catalogue import N8N_CANT_REACH_CONFLUENCE

FIELD_NAME_LIMIT: Final = 60
"""The most characters of a field's name from Jira that a line repeats (ADR 0067, ADR 0055)."""

KEY_REFUSED: Final = "{system} refused the key. An Admin checks it on Settings, Systems."
_ADDRESS_REFUSED: Final = "The platform can’t use {system}’s address"
_SEE_HOW: Final = "An Admin presses Check now on Settings, Systems to see how to fix it."
NO_ANSWER: Final = "{system} didn’t answer, so nothing ran."
READ_ONLY_SIGN_IN: Final = (
    "{system} can only be read with this sign-in. An Admin can give it more access on Settings, "
    "Systems."
)
TEAMS_ONLY_READS: Final = (
    "The Microsoft Teams sign-in can only read. An Admin can give it Read and change on Settings, "
    "Systems."
)
LACKS_ACCESS: Final = (
    "The workflow needs {access} at Atlassian, which {system}’s sign-in doesn’t have. An Admin "
    "connects a service account that has it on Settings, Systems."
)
CANT_TELL_IN_TEAMS: Final = (
    "The platform can’t tell what “{block}” does in Microsoft Teams: it is an older version of "
    "n8n’s Teams block, a custom API call, or a choice made while the run runs. Write out what it "
    "does, in the newest version of the block."
)
NEVER_ASKED_FOR: Final = (
    "The workflow needs {access} at {provider}, which the platform never asks for. Take the step "
    "that needs it out."
)
"""For access beyond what Read and change asks for when a person signs in (ADR 0071, section 6).
A service account may have it. Where only a person signs in, nobody can give it."""
SIGN_IN_WORKS: Final = (
    "{system} refused the key, but the sign-in works now. If it happens again, an Admin checks it "
    "on Settings, Systems."
)
CANT_TELL_WHY: Final = "{system} refused the key. The platform couldn’t find out why."
"""A run whose step was refused halfway (ADR 0071, section 7): KEY_REFUSED when the sign-in is
over, or one of these."""
CONFLUENCE_KEY_REFUSED: Final = (
    "Confluence refused the key. Ask whoever set up the platform to check it."
)
"""For a Confluence the platform's settings name, which no Admin can fix on Settings, Systems."""

NEEDS: Final = "Jira project {project} now needs {fields} on new tickets."
NO_LONGER_TAKES: Final = "Jira project {project} no longer takes {fields} on new tickets."
NO_ISSUE_TYPE: Final = "Jira project {project} has no issue type {issue_type} now."
MAY_NOT_CREATE: Final = "The Jira account may not create tickets in project {project} now."
NOT_FOUND: Final = "Jira can’t find project {project} or its issue type {issue_type} now."
PAGE_GONE: Final = "Confluence page {page} can’t be found now."
MAY_NOT_UPDATE: Final = "The Confluence account may not update page {page} now."
SPACE_GONE: Final = "Confluence space {space} can’t be found now."

SET_WHILE_RUNNING: Final = "Not checked. “{block}” sets its {part} while the run runs."
OTHER_JIRA_CHANGE: Final = (
    "Not checked. Only a new Jira ticket is checked, and “{block}” makes another change in Jira."
)
OTHER_CONFLUENCE_CHANGE: Final = (
    "Not checked. Only a page update or a new page is checked, and “{block}” makes another "
    "change in Confluence."
)
MAY_CHANGE_CONFLUENCE: Final = (
    "Not checked. “{block}” calls Confluence itself, and may change something there."
)
USES_TEAMS: Final = (
    "Not checked. “{block}” uses the Microsoft Teams account. Only whether its sign-in has the "
    "access is checked."
)
OTHER_SYSTEM: Final = (
    "Not checked. Only Jira and Confluence are checked, and “{block}” may write to {system}."
)
NAMED_BY_TITLE: Final = "Not checked. “{block}” names its Confluence page by its title."
NO_PROJECT_NAMED: Final = (
    "Not checked. “{block}” names no Jira project for the tickets it proposes."
)
OLD_JIRA: Final = (
    "Not checked. This Jira is older than 8.4, so it can’t say what a new ticket needs."
)
NO_CONFLUENCE: Final = "Not checked. Confluence isn’t connected to the platform."
CONFLUENCE_NOT_ASKED: Final = {
    "not_connected": NO_CONFLUENCE,
    "n8n_cant_reach": f"Not checked. {N8N_CANT_REACH_CONFLUENCE}",
}
SPACE_BY_NUMBER: Final = "Not checked. Confluence can’t look up space {space} by its number."
PARTS_NOT_CHECKED: Final = "Fits. Not checked: {parts}."
PART_SET_WHILE_RUNNING: Final = "{part}, set while the run runs"
ADDING_PAGES: Final = "whether the account may add pages there"
"""A space a block adds pages to: only that it exists is checked (ADR 0067, section 2)."""

TICKETS_FIT: Final = "New tickets in Jira project {project} fit"
PAGE_FITS: Final = "Confluence page {page} can be updated"
SPACE_FOUND: Final = "Confluence space {space} found"
FITS_BUT: Final = "{fits}. Not checked: {parts}."
CANT_CHECK: Final = "{system} didn’t answer, so I can’t check {what}."
NEW_TICKETS: Final = "new tickets in Jira project {project}"
PAGE: Final = "Confluence page {page}"
NEW_PAGES: Final = "new pages in Confluence space {space}"
"""A line among the checks before deploy, which no run is behind: what fits, and what a system
that didn't answer leaves unchecked, as a place's line says it (ADR 0067, section 7)."""

ASKED_TICKET: Final = "Asked Jira whether the ticket still fits."
ASKED_TICKETS: Final = "Asked Jira whether the tickets still fit."
ASKED: Final = "Asked {systems} whether the workflow’s writes still fit."
STOPPED: Final = "Stopped by the live check. {words}"
"""A run's start (ADR 0067, section 5): what the check asked, and the stop, as the run's activity
and the refused block say them."""
CHECK_FAILED: Final = "The live check couldn’t finish, so nothing ran."
"""A run's start whose check broke or ran out of time on our side. It never passes (ADR 0067,
section 5: a run that stops halfway is worse than one that doesn't start)."""

YES_NOT_TAKEN: Final = "{what}, so your yes wasn’t taken."
YES_KEY_REFUSED: Final = (
    "{system} refused the key, so your yes wasn’t taken. An Admin checks it on Settings, Systems."
)
YES_CONFLUENCE_KEY_REFUSED: Final = (
    "Confluence refused the key, so your yes wasn’t taken. Ask whoever set up the platform to "
    "check it."
)
YES_NO_ANSWER: Final = "{system} didn’t answer, so your yes wasn’t taken. Try again in a minute."
YES_CHECK_FAILED: Final = (
    "The live check couldn’t finish, so your yes wasn’t taken. Try again in a minute."
)
"""An Approver's yes on a run waiting at Ask an Approver, which the live check didn't let through
(ADR 0067, section 6). The request stays open, so each line says what to do before pressing
Approve again."""

SHOWN_NAMES: Final = {
    "summary": "Summary",
    "description": "Description",
    "labels": "Labels",
    "components": "Components",
    "priority": "Priority",
    "assignee": "Assignee",
    "reporter": "Reporter",
    "parent": "Parent",
    "project": "Project",
    "issuetype": "Issue type",
}
"""Names for the fields a write sends, for a field Jira's answer no longer lists. A custom field
is named by its id."""

_UNSHOWN: Final = re.compile(r"[\x00-\x1f\x7f  ]+")


def field_name(name: str) -> str:
    """A field's name from Jira's answer, on one line and at most FIELD_NAME_LIMIT characters."""
    flat = " ".join(_UNSHOWN.sub(" ", name).split())
    if len(flat) <= FIELD_NAME_LIMIT:
        return flat
    return flat[: FIELD_NAME_LIMIT - 1].rstrip() + "…"


def asked(systems: Sequence[str], tickets: int) -> str:
    """What a run's start asked: of Jira only about new tickets, or of every system it asked."""
    if list(systems) == ["Jira"] and tickets:
        return ASKED_TICKET if tickets == 1 else ASKED_TICKETS
    return ASKED.format(systems=listed(systems))


def address_refused(system: str) -> str:
    """The platform sends no key to the system's address, so the system refused nothing. It stops
    a run as a refused key does (ADR 0067), in words of its own."""
    return f"{_ADDRESS_REFUSED.format(system=system)}. {_SEE_HOW}"


def yes_not_taken(result: str, said: str, system: str | None) -> str:
    """Why an Approver's yes wasn't taken, from the result that stopped the check, its line's
    words and the system the line asks. No system means the check couldn't finish on our side."""
    if system is None:
        return YES_CHECK_FAILED
    match result:
        case "doesnt_fit":
            return YES_NOT_TAKEN.format(what=said.removesuffix("."))
        case "key_refused" if said == address_refused(system):
            not_taken = YES_NOT_TAKEN.format(what=_ADDRESS_REFUSED.format(system=system))
            return f"{not_taken} {_SEE_HOW}"
        case "key_refused" if said == CONFLUENCE_KEY_REFUSED:
            return YES_CONFLUENCE_KEY_REFUSED
        case "key_refused":
            return YES_KEY_REFUSED.format(system=system)
        case _:
            return YES_NO_ANSWER.format(system=system)


def listed(names: Sequence[str]) -> str:
    """Names as a sentence lists them: A, A and B, or A, B and C."""
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"
