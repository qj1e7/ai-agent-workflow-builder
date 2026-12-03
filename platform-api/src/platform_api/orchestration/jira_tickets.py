"""The Read block's Jira source (ENGINE-PLAN 2.2): the team's Jira projects, and the tickets a
query finds in one of them.

The projects come from the platform's settings. A place is one of them, written exactly as the
settings write it, and nothing else, so neither a block nor a person can name another project.
A block's query is JQL without the project. It runs as `project = "P" AND (<where>) ORDER BY
<order>`, so it can narrow the project's tickets and sort them, and never reach past them.
"""

import logging
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Final, Protocol

from platform_api.orchestration.jira import JiraIssue, JiraRefused, JiraUnavailable, SearchResult
from platform_api.orchestration.n8n_calls import (
    JIRA_TICKETS,
    READ_LIMIT,
    CutOff,
    NodeOption,
    ReadFailed,
    ReadRefused,
    SourceRead,
)
from platform_api.orchestration.write_actions import Json

NOT_ALLOWED: Final = ReadRefused("That Jira project is not one the platform may read.")
UNBALANCED: Final = ReadRefused("The Jira query's brackets don't match, so it was not run.")
UNCLOSED: Final = ReadRefused("The Jira query has a quote that isn't closed, so it was not run.")
LOOSE_ESCAPE: Final = ReadRefused(
    "The Jira query has a backslash outside quotes, so it was not run."
)
QUERY_REFUSED: Final = "Jira refused the query{status}. Check the fields and values in it."
"""Our words for a query Jira refuses. Jira's own can name projects, fields or users the
platform's account sees, so only the platform team's log holds them."""
_ORDER_BY: Final = re.compile(r"(?<![\w.])order\s+by\b", re.IGNORECASE)

log = logging.getLogger(__name__)


class JqlSearch(Protocol):
    async def jql(self, jql: str, limit: int) -> SearchResult: ...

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
    """Where a Read block reads Jira tickets, so the editor's options, the checker and the check
    at run time list the same projects."""

    def __init__(self, projects: Sequence[str], jira: JqlSearch) -> None:
        self._projects = tuple(projects)
        self._jira = jira

    async def places(self, source: str) -> Sequence[NodeOption]:
        if source != JIRA_TICKETS:
            return []
        return [NodeOption(project, project) for project in self._projects]

    async def read(self, source: str, place: str, query: str | None) -> SourceRead:
        """At most READ_LIMIT of the project's tickets, in the query's order. A query Jira
        refuses is refused in our words, since asking again changes nothing. A Jira that is down
        is a try again. Only tickets of the project pass on, whatever Jira sends."""
        if source != JIRA_TICKETS or place not in self._projects:
            return NOT_ALLOWED
        jql = scoped(place, query or "")
        if isinstance(jql, ReadRefused):
            return jql
        try:
            page = await self._jira.jql(jql, READ_LIMIT)
        except JiraRefused as refused:
            log.warning("Jira refused a Read block's query in %s: %s", place, refused)
            status = "" if refused.status is None else f" ({refused.status})"
            return ReadRefused(QUERY_REFUSED.format(status=status))
        except JiraUnavailable as unavailable:
            return ReadFailed(str(unavailable))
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
