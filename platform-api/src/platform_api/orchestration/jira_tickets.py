"""The Read block's Jira source (ENGINE-PLAN 2.2): the team's Jira projects, and the tickets a
query finds in one of them.

The projects come from the platform's settings. A place is one of them, written exactly as the
settings write it, and nothing else, so neither a block nor a person can name another project.
"""

from collections.abc import Sequence
from typing import Protocol

from platform_api.orchestration.jira import SearchResult
from platform_api.orchestration.n8n_calls import (
    JIRA_TICKETS,
    NodeOption,
    ReadFailed,
    SourceRead,
)


class JqlSearch(Protocol):
    async def jql(self, jql: str, limit: int) -> SearchResult: ...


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
        return ReadFailed("Our platform does not read this source yet.")
