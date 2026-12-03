"""Every Read source's places come from the reader the run time asks, so the checker allows a
read exactly where a run may read (ENGINE-PLAN 2.2). Before, the checker knew only GitHub's
releases and flagged every Jira and Confluence read (walkthrough of 3 Dec 2026, finding 4)."""

import pytest

from platform_api.orchestration import grade
from platform_api.orchestration.jira import SearchResult
from platform_api.orchestration.jira_tickets import JiraTickets
from platform_api.orchestration.n8n_calls import (
    CONFLUENCE_PAGE,
    JIRA_TICKETS,
    NodeCatalog,
    ReadCall,
)
from platform_api.settings import settings_from_env
from platform_api.wiring import node_writes, read_sources
from tests.support import LOCAL_ENV, TEAM_ZONE
from tests.test_confluence import FakeWiki
from tests.test_n8n_builder import ERROR_WORKFLOW, WRITES, N8nLab, lab, n8n_lab
from tests.test_workflow_check import node, release_check

pytestmark = pytest.mark.anyio

__all__ = ["lab", "n8n_lab"]


class NoJira:
    async def jql(self, jql: str, limit: int) -> SearchResult:
        raise AssertionError("listing the places reads no ticket")

    def browse_url(self, key: str) -> str:
        raise AssertionError("listing the places links no ticket")


def reading(source: str, place: str) -> dict[str, object]:
    document = release_check()
    node(document, "Read release")["parameters"] = {
        "source": source,
        "place": place,
        "query": "statusCategory = Done",
    }
    return document


@pytest.mark.parametrize(
    ("source", "place", "allowed"),
    [
        (JIRA_TICKETS, "MOCK", True),
        (JIRA_TICKETS, "OPS", False),
        (JIRA_TICKETS, "mock", False),
        (CONFLUENCE_PAGE, "123456", True),
        (CONFLUENCE_PAGE, "Software inventory", False),
        (CONFLUENCE_PAGE, "999", False),
    ],
)
async def test_the_checker_flags_a_read_exactly_where_the_run_time_refuses_it(
    n8n_lab: N8nLab, source: str, place: str, allowed: bool
):
    reads = {
        JIRA_TICKETS: JiraTickets(("MOCK",), NoJira()),
        CONFLUENCE_PAGE: FakeWiki().pages_allowed(),
    }
    facts = n8n_lab.facts(reads=reads)
    known = await facts.known({})
    catalog = NodeCatalog(facts, facts.sources, WRITES)

    findings = grade(reading(source, place), ERROR_WORKFLOW, TEAM_ZONE, known).findings
    flagged = "read_place_not_allowed" in {f.rule for f in findings}
    refused = await catalog.unknown_in(ReadCall(source, place, None)) is not None
    assert (flagged, refused) == (not allowed, not allowed)


async def test_a_jira_project_is_allowed_for_reading_exactly_where_a_jira_write_may_land():
    """One setting holds the team's Jira projects, so the draft card's one Jira question is right
    for a read and for a write."""
    settings = settings_from_env({**LOCAL_ENV, "WATCHLIST_JIRA_PROJECT": "OPS"})
    jira = read_sources(settings, NoJira(), FakeWiki().pages_allowed())[JIRA_TICKETS]

    read = [option.id for option in await jira.places(JIRA_TICKETS)]
    [write] = node_writes(settings)
    assert read == [option.id for option in write.places] == ["OPS"]
