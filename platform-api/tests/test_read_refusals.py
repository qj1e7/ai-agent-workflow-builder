"""Every system our Read block reads tells a refusal of the request itself from an answer a later
try may pass (W16d item 7). A 4xx other than 408 and 429 is refused, so the block gets the same
refusal on each try and the run stops for good (`block_failure`). No answer, a timeout, a 5xx, a
408 or a 429 is a try again."""

from typing import Any, cast

import httpx
import pytest

from platform_api.builder.n8n_facts import BuilderWorkflowFacts
from platform_api.orchestration.confluence_rest import ConfluencePages, ConfluenceRest
from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter
from platform_api.orchestration.jira_tickets import JiraTickets
from platform_api.orchestration.n8n_calls import (
    CONFLUENCE_PAGE,
    GITHUB_RELEASES,
    JIRA_TICKETS,
    Refused,
    SourceRead,
    TryLater,
    read_answer,
)
from platform_api.orchestration.simulated_calls import MockGitHub
from platform_api.orchestration.system_github import SystemGitHub
from platform_api.settings import ConfluencePage
from tests.practice import no_wait
from tests.test_system_github import Row

pytestmark = pytest.mark.anyio

REFUSED = (400, 401, 403, 404, 405, 406, 410, 415, 422)
LATER = (408, 429, 500, 502, 503)
PAGE = ConfluencePage("123456", "Software inventory")
REPO = "langchain-ai/langgraph"


def answering(status: int) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, json={}))
    )


async def jira(status: int) -> SourceRead:
    auth = JiraAuth.of("datacenter", "t", None)
    adapter = JiraRestAdapter(
        "https://jira.example", "datacenter", auth, answering(status), sleep=no_wait
    )
    return await JiraTickets(adapter).read(JIRA_TICKETS, "MOCK", "status = Open")


async def confluence(status: int) -> SourceRead:
    rest = ConfluenceRest("https://wiki.example/wiki", "Bearer t", answering(status), sleep=no_wait)
    return await ConfluencePages((PAGE,), rest).read(CONFLUENCE_PAGE, PAGE.id, None)


async def github(status: int, repo: str = REPO) -> SourceRead:
    github = SystemGitHub(Row(None), answering(status), answering(status))
    facts = BuilderWorkflowFacts(cast(Any, None), cast(Any, None), github, ())
    return await facts.sources.read(GITHUB_RELEASES, repo, None)


async def mock_github(status: int, repo: str = REPO) -> SourceRead:
    return await MockGitHub("http://mock-github:8200", answering(status)).releases(repo)


SYSTEMS = {"Jira": jira, "Confluence": confluence, "GitHub": github, "mock GitHub": mock_github}


async def test_our_read_block_reads_the_repository_one_moved_to():
    """I10: a live run of a facebook/react release check reads react/react's releases."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/facebook/react/releases":
            to = "https://api.github.com/repositories/10270250/releases"
            return httpx.Response(301, headers={"Location": to})
        return httpx.Response(200, json=[{"tag_name": "v19.2.0", "name": "19.2.0"}])

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    github = SystemGitHub(Row(None), client, client)
    facts = BuilderWorkflowFacts(cast(Any, None), cast(Any, None), github, ())

    read = await facts.sources.read(GITHUB_RELEASES, "facebook/react", None)

    assert isinstance(read, list)
    assert [release["id"] for release in read] == ["v19.2.0"]


async def test_our_read_block_tries_a_move_it_couldn_t_read_again_and_says_it_moved():
    """GitHub's redirect reached no one this time. The next try may, as for any hop that fails."""

    def moved(request: httpx.Request) -> httpx.Response:
        to = "https://elsewhere.example.test/repositories/42/releases"
        return httpx.Response(301, headers={"Location": to})

    client = httpx.AsyncClient(transport=httpx.MockTransport(moved))
    github = SystemGitHub(Row(None), client, client)
    facts = BuilderWorkflowFacts(cast(Any, None), cast(Any, None), github, ())

    answer = read_answer(await facts.sources.read(GITHUB_RELEASES, "facebook/react", None))

    assert answer == TryLater(
        "GitHub says that repository moved, but its new address couldn’t be read.", shown=True
    )


@pytest.mark.parametrize("system", SYSTEMS)
@pytest.mark.parametrize("status", REFUSED)
async def test_a_refusal_of_the_request_itself_is_refused_on_every_try(system: str, status: int):
    assert isinstance(read_answer(await SYSTEMS[system](status)), Refused)


@pytest.mark.parametrize("system", SYSTEMS)
@pytest.mark.parametrize("status", LATER)
async def test_an_answer_a_later_try_may_pass_is_a_try_again(system: str, status: int):
    assert isinstance(read_answer(await SYSTEMS[system](status)), TryLater)


@pytest.mark.parametrize("read", [github, mock_github], ids=["GitHub", "mock GitHub"])
async def test_a_name_that_is_no_repository_is_refused_in_practice_as_live(read: Any):
    assert isinstance(read_answer(await read(200, "no-slash")), Refused)
