"""The Confluence page an agent reads while a card run works: one run, one task, and a page named
by its id that the reading card names. The card comes from the agent runtime's code, the page from
the model, so text the agent read can never steer it to another page (the security review of
DG15)."""

from collections.abc import AsyncIterator
from dataclasses import replace

import httpx
import pytest

from platform_api.app import create_app
from platform_api.db import Database
from platform_api.orchestration import CardRun, CardsTask
from platform_api.orchestration.agents import CardBlock, CardInput, CardSpec
from platform_api.orchestration.cards import card_bindings
from platform_api.orchestration.confluence_reads_http import NOT_CONNECTED, ONLY_ITS_PAGES
from platform_api.orchestration.confluence_rest import ConfluencePages
from platform_api.orchestration.runs import Pending
from platform_api.orchestration.spec import RunSpec
from platform_api.orchestration.store import RunRecord, Store
from platform_api.shared import RunId
from tests.support import ALICE, LOCAL_ENV, NOW, SPEC
from tests.test_confluence import INVENTORY, FakeWiki
from tests.test_github_reads_http import Records
from tests.test_jira_reads_http import CARD_RUN, OTHER_RUN, TASK, card_spec, header, token_for

WIKI = "crd_wiki"
"""The card that reads the inventory page, and the page the key can't read."""
JIRA = "crd_a"
"""card_spec's Jira card, which names no page."""


def wiki_spec() -> RunSpec:
    reader = CardSpec(
        id=WIKI,
        version=1,
        name="Inventory reader",
        purpose="Reads the inventory.",
        inputs=[
            CardInput(name="Inventory", kind="confluence_page"),
            CardInput(name="Locked", kind="confluence_page"),
        ],
        blocks=[CardBlock(say="Read it.", tool="confluence.read_page")],
    )
    values = {"Inventory": INVENTORY.id, "Locked": "555"}
    jira = card_spec()
    assert isinstance(jira.task, CardsTask)
    agents = (CardRun(reader, values, card_bindings(reader, values)), *jira.task.agents)
    return replace(jira, task=CardsTask(agents))


pytestmark = pytest.mark.anyio


@pytest.fixture
def wiki() -> FakeWiki:
    return FakeWiki()


@pytest.fixture
async def app_and_client(
    db: Database, wiki: FakeWiki
) -> AsyncIterator[tuple[object, httpx.AsyncClient]]:
    async with db.transaction("orchestration") as uow:
        for run_id, spec, key in ((CARD_RUN, wiki_spec(), "a"), (OTHER_RUN, SPEC, "b")):
            record = RunRecord(
                run_id, spec, ALICE.user_id, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
            )
            await Store().insert_run(uow, record, key)
    app = create_app(LOCAL_ENV)
    app.state.db = db
    app.state.confluence = wiki.pages_allowed()
    app.state.node_calls = Records()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield app, client


@pytest.fixture
def client(app_and_client: tuple[object, httpx.AsyncClient]) -> httpx.AsyncClient:
    return app_and_client[1]


def read(
    client: httpx.AsyncClient,
    page: str,
    run: RunId = CARD_RUN,
    token: str | None = None,
    card: str | None = WIKI,
):
    return client.get(
        f"/internal/v1/runs/{run}/confluence/pages/{page}",
        params={"task": TASK} | ({} if card is None else {"card": card}),
        headers=header(token),
    )


async def test_a_page_is_read_by_its_id_as_its_plain_lines(client: httpx.AsyncClient):
    r = await read(client, "123456")
    assert r.status_code == 200
    page = r.json()
    assert (page["id"], page["title"], page["version"]) == ("123456", "Software inventory", 4)
    assert page["text"].splitlines()[1] == "LangGraph | 1.2.14 | 2026-11-04"
    assert "storage" not in page, "only the page's lines go to the agents"


@pytest.mark.parametrize(
    "page", ["999", "Board salaries", "software%20INVENTORY", "..%2F..%2Fuser%2Fcurrent"]
)
async def test_an_agent_naming_a_page_its_card_doesn_t_is_refused_unasked(
    client: httpx.AsyncClient, wiki: FakeWiki, page: str
):
    """The key reaches the page, but the model named it, so only the card's own pages count. A
    title is never read, even the card's own page's."""
    r = await read(client, page)
    assert (r.status_code, r.json()["detail"]) == (403, ONLY_ITS_PAGES)
    assert wiki.seen == []


async def test_a_card_reads_only_its_own_pages_never_another_card_s(
    client: httpx.AsyncClient, wiki: FakeWiki
):
    other = await read(client, INVENTORY.id, card=JIRA)
    unnamed = await read(client, INVENTORY.id, card="crd_nobody")
    assert [(r.status_code, r.json()["detail"]) for r in (other, unnamed)] == [
        (403, ONLY_ITS_PAGES)
    ] * 2
    missing = await read(client, INVENTORY.id, card=None)
    assert missing.status_code == 422, "the runtime's code names the card on every read"
    assert wiki.seen == []


async def test_a_page_the_key_can_t_read_is_424_with_confluence_s_answer(
    client: httpx.AsyncClient,
):
    r = await read(client, "555")
    assert (r.status_code, r.json()["detail"]) == (
        424,
        "Confluence refused to read the page (403).",
    )


async def test_only_a_card_run_with_its_own_token_reads(client: httpx.AsyncClient, wiki: FakeWiki):
    assert (await read(client, "123456", token="bad")).status_code == 401
    other = await read(client, "123456", token=token_for(OTHER_RUN))
    assert other.status_code == 401
    release = await read(client, "123456", run=OTHER_RUN, token=token_for(OTHER_RUN))
    assert (release.status_code, release.json()["detail"]) == (
        403,
        "This run does not read Confluence",
    )
    assert wiki.seen == []


async def test_not_connected_every_page_is_refused_in_plain_words(
    app_and_client: tuple[object, httpx.AsyncClient],
):
    app, client = app_and_client
    app.state.confluence = ConfluencePages((INVENTORY,), None)  # type: ignore[attr-defined]
    r = await read(client, "123456")
    assert (r.status_code, r.json()["detail"]) == (424, NOT_CONNECTED)


async def test_a_refusal_is_424_with_its_words_and_an_outage_is_503(
    client: httpx.AsyncClient, wiki: FakeWiki
):
    wiki.mode = "refusing"
    refused = await read(client, "123456")
    assert refused.status_code == 424
    assert "CONFLUENCE_API_TOKEN" in refused.json()["detail"]
    wiki.mode = "down"
    down = await read(client, "123456")
    assert (down.status_code, down.json()["detail"]) == (503, "Confluence could not answer")


async def test_a_page_confluence_no_longer_has_is_404(client: httpx.AsyncClient, wiki: FakeWiki):
    del wiki.pages["123456"]
    r = await read(client, "123456")
    assert (r.status_code, r.json()["detail"]) == (404, "Confluence has no such page")
