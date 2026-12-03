"""Our Read block reads what its source's key can reach (ADR 0061, section 4, DG13). No list of
places stops a read: our API passes the place to its source, and the source's own answer
decides. A place the key reaches is read, and one it can't reach fails in the system's words.
Propose a change keeps its allowed places, since the team lead's answer covered Read only."""

import logging

import pytest

from platform_api.db import Database
from platform_api.orchestration import grade
from platform_api.orchestration.n8n_calls import (
    CONFLUENCE_PAGE,
    GITHUB_RELEASES,
    JIRA_TICKETS,
    Answer,
    NodeCatalog,
    ProposeCall,
    ReadCall,
    Refused,
    TryLater,
    read_answer,
)
from platform_api.settings import settings_from_env
from platform_api.wiring import node_writes, read_sources
from tests.practice import PracticeKit
from tests.support import LOCAL_ENV, TEAM_ZONE
from tests.test_confluence import FakeWiki
from tests.test_jira_tickets import refusing_jira
from tests.test_n8n_builder import ERROR_WORKFLOW, N8nLab, lab, n8n_lab
from tests.test_workflow_check import node, release_check, with_block

pytestmark = pytest.mark.anyio

__all__ = ["lab", "n8n_lab"]

TEAM = settings_from_env({**LOCAL_ENV, "WATCHLIST_JIRA_PROJECT": "MOCK"})
"""The team's Jira project is MOCK, and Jira's key also reaches OPS."""


async def key_reaching_ops(db: Database) -> PracticeKit:
    kit = PracticeKit(db, projects=("MOCK",))
    await kit.store.create("OPS", "Another team's ticket", "", [], "Task")
    return kit


@pytest.mark.parametrize(
    ("source", "place"),
    [
        (JIRA_TICKETS, "OPS"),
        (CONFLUENCE_PAGE, "999"),
        (GITHUB_RELEASES, "someone/else"),
    ],
)
async def test_no_list_of_places_stops_a_read_in_the_checker_or_before_its_source_answers(
    n8n_lab: N8nLab, source: str, place: str
):
    kit = await key_reaching_ops(n8n_lab.lab.h.db)
    facts = n8n_lab.facts(reads=read_sources(kit.jira, FakeWiki().pages_allowed()))
    catalog = NodeCatalog(facts, facts.sources, node_writes(TEAM))

    graded = grade(reading(source, place), ERROR_WORKFLOW, TEAM_ZONE, await facts.known({}))
    assert [f.rule for f in graded.findings if f.block == "Read release"] == []
    assert graded.grade == "can_run"
    assert await catalog.unknown_in(ReadCall(source, place, None)) is None


async def test_a_jira_project_the_key_reaches_is_read_and_one_it_can_t_fails_in_jira_s_words(
    db: Database, caplog: pytest.LogCaptureFixture
):
    kit = await key_reaching_ops(db)
    reached = read_sources(kit.jira, FakeWiki().pages_allowed())[JIRA_TICKETS]
    answer = read_answer(await reached.read(JIRA_TICKETS, "OPS", None))
    assert isinstance(answer, Answer)
    assert [item["id"] for item in answer.items] == ["OPS-1"]

    unreached = read_sources(refusing_jira([]), FakeWiki().pages_allowed())[JIRA_TICKETS]
    with caplog.at_level(logging.WARNING):
        refused = read_answer(await unreached.read(JIRA_TICKETS, "HR", None))
    assert isinstance(refused, Refused)
    assert refused.detail.startswith("Jira refused to read HR (400).")


async def test_a_confluence_page_the_key_reaches_is_read_by_its_id_and_one_it_can_t_fails(
    db: Database,
):
    """999 is on no list. 555 is a page the key may not read, so Confluence answers 403."""
    kit = await key_reaching_ops(db)
    pages = read_sources(kit.jira, FakeWiki().pages_allowed())[CONFLUENCE_PAGE]

    answer = read_answer(await pages.read(CONFLUENCE_PAGE, "999", None))
    assert isinstance(answer, Answer)
    assert [item["title"] for item in answer.items] == ["Board salaries"]
    assert read_answer(await pages.read(CONFLUENCE_PAGE, "555", None)) == TryLater(
        "Confluence refused to read the page (403)."
    )


async def test_the_editor_offers_the_projects_jira_s_key_can_see(n8n_lab: N8nLab):
    kit = await key_reaching_ops(n8n_lab.lab.h.db)
    facts = n8n_lab.facts(reads=read_sources(kit.jira, FakeWiki().pages_allowed()))
    catalog = NodeCatalog(facts, facts.sources, node_writes(TEAM))

    offered = await catalog.options("places", {"source": JIRA_TICKETS})
    assert [option.id for option in offered] == ["MOCK", "OPS"]


async def test_a_propose_to_a_project_the_key_reaches_is_still_refused_outside_the_team_s(
    n8n_lab: N8nLab,
):
    """The team lead's answer covered our Read block only: a change still lands only in the
    team's Jira projects, at run time and in the checker."""
    kit = await key_reaching_ops(n8n_lab.lab.h.db)
    facts = n8n_lab.facts(reads=read_sources(kit.jira, FakeWiki().pages_allowed()))
    catalog = NodeCatalog(facts, facts.sources, node_writes(TEAM))
    propose = ProposeCall("jira.create_ticket", "OPS", "Upgrade", "", None)

    assert await catalog.unknown_in(propose) == Refused(
        422, 'Our platform does not know the place "OPS".'
    )
    assert (
        await catalog.unknown_in(ProposeCall("jira.create_ticket", "MOCK", "Up", "", None)) is None
    )
    document = with_block(
        release_check(),
        "CUSTOM.wabProposeChange",
        "Propose",
        parameters={"action": "jira.create_ticket", "place": "OPS"},
    )
    findings = grade(document, ERROR_WORKFLOW, TEAM_ZONE, await facts.known({})).findings
    assert "change_not_allowed" in {f.rule for f in findings}


def reading(source: str, place: str) -> dict[str, object]:
    document = release_check()
    node(document, "Read release")["parameters"] = {
        "source": source,
        "place": place,
        "query": "statusCategory = Done",
    }
    return document
