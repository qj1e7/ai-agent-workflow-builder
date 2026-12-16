"""The Read block's Jira source (ENGINE-PLAN 2.2): the projects Jira's key can see, and the
tickets a query finds in one of them.

A place is any Jira project key, and Jira's key on Settings, Systems decides which projects it
reaches (ADR 0061, section 4). Only a key in Jira's shape goes into the query, so a place can't
add JQL of its own. A block's query is JQL without the project. It runs as `project = "P" AND
(<where>) ORDER BY <order>`, so it can narrow the project's tickets and sort them, and never
reach past them.
"""

import logging
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Final, Protocol

from platform_api.orchestration.jira import (
    JiraError,
    JiraIssue,
    JiraProject,
    JiraUnreached,
    SearchResult,
)
from platform_api.orchestration.n8n_calls import (
    JIRA_TICKETS,
    READ_LIMIT,
    CutOff,
    NodeOption,
    ReadRefused,
    SourceRead,
    not_read,
    refuses,
)
from platform_api.orchestration.write_actions import Json
from platform_api.shared import STORED_JIRA_PROJECT_PATTERN

NOT_A_PROJECT: Final = ReadRefused(
    "That place is not a Jira project key, such as MOCK or AB_1, so Jira was not asked."
)
UNBALANCED: Final = ReadRefused("The Jira query’s brackets don’t match, so it was not run.")
UNCLOSED: Final = ReadRefused("The Jira query has a quote that isn’t closed, so it was not run.")
LOOSE_ESCAPE: Final = ReadRefused(
    "The Jira query has a backslash outside quotes, so it was not run."
)
QUERY_REFUSED: Final = (
    "Jira refused to read {project}. Check that Jira’s key on Settings, Systems can see "
    "the project, and the fields and values in the query."
)
"""Our words for a read Jira refuses. Jira answers the same for a project its key can't see as
for one it doesn't have, or a query with a field it doesn't know. Jira's own words can name
projects, fields or users the platform's account sees, so only the platform team's log holds
them."""
_ORDER_BY: Final = re.compile(r"(?<![\w.])order\s+by\b", re.IGNORECASE)

log = logging.getLogger(__name__)


class JqlSearch(Protocol):
    async def jql(self, jql: str, limit: int) -> SearchResult: ...

    async def projects(self) -> list[JiraProject]: ...

    def browse_url(self, key: str) -> str: ...


def scoped(project: str, query: str) -> str | ReadRefused:
    """The query inside one project. The ORDER BY outside every quote and bracket is split off
    and kept last. Brackets and quotes must close, so the query's own brackets can't close the
    one around it: `x) OR (project = OTHER` never runs. A backslash outside quotes is refused,
    so a bracket this scan counts is one Jira counts too."""
    depth, quote, escaped = 0, "", False
    order: re.Match[str] | None = None
    for at, char in enumerate(query):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "\\":
            return LOOSE_ESCAPE
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return UNBALANCED
        elif depth == 0 and order is None:
            order = _ORDER_BY.match(query, at)
    if quote:
        return UNCLOSED
    if depth:
        return UNBALANCED
    where = (query if order is None else query[: order.start()]).strip()
    jql = f'project = "{project}"' + (f" AND ({where})" if where else "")
    return jql if order is None else f"{jql} ORDER BY {query[order.end() :].strip()}"


def _when(at: datetime | None) -> str | None:
    return None if at is None else at.astimezone(UTC).isoformat()


class JiraTickets:
    """Where a Read block reads Jira tickets: the editor lists the projects Jira's key can see,
    and a run reads whichever project its block names."""

    def __init__(self, jira: JqlSearch) -> None:
        self._jira = jira

    async def places(self, source: str) -> Sequence[NodeOption]:
        """None while Jira can't list them, as when it is down, so the editor offers nothing to
        pick rather than a guess."""
        if source != JIRA_TICKETS:
            return []
        try:
            projects = await self._jira.projects()
        except JiraError as error:
            log.warning("Jira could not list its projects for the editor: %s", error)
            return []
        return [
            NodeOption(project.key, project.name)
            for project in projects
            if STORED_JIRA_PROJECT_PATTERN.match(project.key)
        ]

    async def read(self, source: str, place: str, query: str | None) -> SourceRead:
        """At most READ_LIMIT of the project's tickets, in the query's order. A read Jira
        refuses (`refuses`) is refused in our words, since asking again changes nothing. A Jira
        that is down, slow or busy is a try again. Only tickets of the project pass on, whatever
        Jira sends."""
        if source != JIRA_TICKETS or STORED_JIRA_PROJECT_PATTERN.match(place) is None:
            return NOT_A_PROJECT
        jql = scoped(place, query or "")
        if isinstance(jql, ReadRefused):
            return jql
        try:
            page = await self._jira.jql(jql, READ_LIMIT)
        except JiraError as error:
            if not refuses(error.status):
                log.warning("Jira did not answer a Read block in %s: %s", place, error)
                said = None if isinstance(error, JiraUnreached) else str(error)
                return not_read("Jira", error.status, said)
            log.warning("Jira refused a Read block's query in %s: %s", place, error)
            return ReadRefused(QUERY_REFUSED.format(project=place))
        items = [self._item(issue) for issue in page.issues if issue.project == place]
        return CutOff(items) if page.cut_off else items

    def _item(self, issue: JiraIssue) -> Mapping[str, Json]:
        return {
            "kind": "ticket",
            "id": issue.key,
            "title": issue.title,
            "status": issue.status,
            "issue_type": issue.issue_type,
            "assignee": issue.assignee,
            "created_at": _when(issue.created_at),
            "updated_at": _when(issue.updated_at),
            "done_at": _when(issue.done_at),
            "url": self._jira.browse_url(issue.key),
        }
