"""The GitHub the agents read while a run works (DG13): through platform-api, with GitHub's System
key, for one run and one task, only the repositories the reading card names, or the watchlist's,
and only a repository and its newest releases. A card that names none reads none."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from platform_api.app import create_app
from platform_api.builder.cards import VERSION_CHECKER as VERSION_CHECKER_CARD
from platform_api.builder.cards import VERSION_CHECKER_ID, card_spec
from platform_api.db import Database
from platform_api.monitoring import callback_for
from platform_api.orchestration import AnyApprover, ApprovalPolicy, ApprovalStep, CardRun, CardsTask
from platform_api.orchestration.agents import CardBlock, CardInput, CardSpec, CardToolId
from platform_api.orchestration.cards import card_bindings
from platform_api.orchestration.keys_in_use import KeyInUse, SettingsKeys
from platform_api.orchestration.n8n_calls import VERSION_FAILED, Deployed, Refused
from platform_api.orchestration.repository_pins import RepositoryPin, other_repository
from platform_api.orchestration.runs import Pending
from platform_api.orchestration.spec import RunSpec, Task
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.system_github import SystemGitHub
from platform_api.shared import RunId, TaskId, UseCaseId, UserId
from tests.support import ALICE, LOCAL_ENV, NOW, SPEC

pytestmark = pytest.mark.anyio

REPO = "langchain-ai/langgraph"
KEY = LOCAL_ENV["CALLBACK_SIGNING_KEY"]
VERSION_CHECKER = RunId("run_versions")
NO_REPOSITORY = RunId("run_free")
TWO_CARDS = RunId("run_two")
WATCHLIST = RunId("run_watchlist")
JIRA_ONLY = RunId("run_jira")
GITHUB_KEY = KeyInUse(
    "github",
    "githubApi",
    {"server": "https://ghe.example.test/api/v3", "accessToken": "settings-token"},
    "https://ghe.example.test/api/v3",
    None,
    from_settings=True,
)


def token_for(run_id: RunId, task: str = "work/1") -> str:
    expires = datetime.now(UTC) + timedelta(minutes=60)
    return callback_for(KEY, "http://platform-api:8000", run_id, TaskId(task), expires).token


def card(card_id: str, tool: CardToolId, inputs: list[CardInput]) -> CardSpec:
    return CardSpec(
        id=card_id,
        version=1,
        name="Reader",
        purpose="Reads.",
        inputs=inputs,
        blocks=[CardBlock(say="Read.", tool=tool)],
    )


def cards(*agents: tuple[CardSpec, dict[str, str]]) -> CardsTask:
    return CardsTask(tuple(CardRun(c, v, card_bindings(c, v)) for c, v in agents))


def spec_of(task: Task) -> RunSpec:
    return RunSpec(
        use_case_id=UseCaseId("uc_card"),
        use_case_version=1,
        use_case_name="Cards",
        owner=UserId("alice"),
        workflow="run",
        instruction="Read.",
        task=task,
        bindings={},
        approval_policy=ApprovalPolicy((ApprovalStep("Team approver", AnyApprover()),)),
    )


REPOSITORY = CardInput(name="GitHub repository", kind="github_repo")
READS = "github.read_releases"
RUNS = {
    VERSION_CHECKER: spec_of(
        cards(
            (card_spec(VERSION_CHECKER_CARD), {"GitHub repository": REPO, "Jira project": "MOCK"})
        )
    ),
    NO_REPOSITORY: spec_of(cards((card("crd_free", READS, []), {}))),
    TWO_CARDS: spec_of(
        cards(
            (card("crd_a", READS, [REPOSITORY]), {"GitHub repository": "acme/a"}),
            (card("crd_b", READS, [REPOSITORY]), {"GitHub repository": "acme/b"}),
        )
    ),
    WATCHLIST: SPEC,
    JIRA_ONLY: spec_of(
        cards(
            (
                card("crd_jira", "jira.search", [CardInput(name="Project", kind="jira_project")]),
                {"Project": "MOCK"},
            )
        )
    ),
}


class GitHubApi:
    def __init__(self, status: int = 200) -> None:
        self.asked: list[tuple[str, str | None]] = []
        self.status = status
        self.moved = False
        self.id = 7
        """GitHub's id for the repository REPO leads to now."""

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append((str(request.url), request.headers.get("authorization")))
        if self.moved and "/repos/" in request.url.path:
            tail = "/releases" if request.url.path.endswith("/releases") else ""
            to = f"https://ghe.example.test/api/v3/repositories/42{tail}"
            return httpx.Response(301, headers={"Location": to})
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "Not Found"})
        if request.url.path.endswith("/releases"):
            return httpx.Response(200, json=[{"tag_name": "1.2.16", "body": "Notes."}])
        name = "react/react" if self.moved else REPO
        return httpx.Response(200, json={"id": self.id, "full_name": name})


@dataclass
class Records:
    """Whether each run's record still makes its version deployed, as the node calls say it."""

    moved: set[RunId] = field(default_factory=set[RunId])
    deployed: dict[RunId, Deployed] = field(default_factory=dict[RunId, Deployed])
    """The record each run's reads keep to, when a test names one."""

    async def record_for_reads(self, run_id: RunId) -> Deployed | Refused | None:
        return VERSION_FAILED if run_id in self.moved else self.deployed.get(run_id)


@pytest.fixture
def github() -> GitHubApi:
    return GitHubApi()


@pytest.fixture
def records() -> Records:
    return Records()


@pytest.fixture
async def client(
    db: Database, github: GitHubApi, records: Records
) -> AsyncIterator[httpx.AsyncClient]:
    async with _client(db, github, records) as http:
        yield http


@asynccontextmanager
async def _client(
    db: Database, github: GitHubApi, records: Records | None = None
) -> AsyncIterator[httpx.AsyncClient]:
    async with db.transaction("orchestration") as uow:
        for index, (run_id, spec) in enumerate(RUNS.items()):
            record = RunRecord(
                run_id, spec, ALICE.user_id, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
            )
            await Store().insert_run(uow, record, f"run-{index}")
    app = create_app(LOCAL_ENV)
    api = httpx.AsyncClient(transport=httpx.MockTransport(github.answer))
    app.state.github = SystemGitHub(SettingsKeys({"github": GITHUB_KEY}), api, api)
    app.state.db = db
    app.state.node_calls = records or Records()
    app.state.jira = app.state.confluence = None  # Reads nothing here.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        yield http


async def read(
    client: httpx.AsyncClient,
    run_id: RunId,
    tail: str,
    card: str | None = VERSION_CHECKER_ID,
    token: str | None = None,
    method: str = "GET",
) -> httpx.Response:
    return await client.request(
        method,
        f"/internal/v1/runs/{run_id}/github/repos/{tail}",
        params={"task": "work/1", **({} if card is None else {"card": card})},
        headers={"X-Callback-Token": token or token_for(run_id)},
    )


async def test_the_release_check_s_version_checker_reads_its_repository_with_the_system_key(
    client: httpx.AsyncClient, github: GitHubApi
):
    answer = await read(client, VERSION_CHECKER, f"{REPO}/releases")

    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "status": "read",
        "releases": [
            {
                "tag": "1.2.16",
                "name": None,
                "published_at": None,
                "prerelease": False,
                "draft": False,
                "notes": "Notes.",
            }
        ],
        "moved": False,
    }
    assert github.asked == [
        (
            f"https://ghe.example.test/api/v3/repos/{REPO}/releases?per_page=30",
            "Bearer settings-token",
        )
    ]


async def test_a_watchlist_run_reads_its_software_s_repository(
    client: httpx.AsyncClient, github: GitHubApi
):
    answer = await read(client, WATCHLIST, "LangChain-AI/LangGraph", card=None)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"status": "found", "full_name": REPO, "moved": False}


async def test_the_agents_and_the_watchlist_read_the_repository_one_moved_to(
    client: httpx.AsyncClient, github: GitHubApi
):
    """I10: a run whose repository moved reads the new one, and the answer says it moved, so the
    watchlist can name where."""
    github.moved = True

    card = await read(client, VERSION_CHECKER, f"{REPO}/releases")
    watched = await read(client, WATCHLIST, REPO, card=None)

    assert (card.json()["status"], card.json()["moved"]) == ("read", True)
    assert watched.json() == {"status": "found", "full_name": "react/react", "moved": True}
    assert {key for _, key in github.asked} == {"Bearer settings-token"}
    assert all(url.startswith("https://ghe.example.test/api/v3/") for url, _ in github.asked)


async def test_a_card_that_names_no_repository_reads_none_with_the_key(
    client: httpx.AsyncClient, github: GitHubApi
):
    """The lead's security review of DG13: fail closed, so the System key never reads a
    repository nobody named."""
    answer = await read(client, NO_REPOSITORY, "acme/private/releases", card="crd_free")

    assert answer.status_code == 403
    assert github.asked == [], "no request, so no Authorization header, reached GitHub"
    assert "settings-token" not in answer.text


async def test_each_card_of_a_run_reads_only_its_own_repositories(
    client: httpx.AsyncClient, github: GitHubApi
):
    own_a = await read(client, TWO_CARDS, "acme/a/releases", card="crd_a")
    own_b = await read(client, TWO_CARDS, "acme/b", card="crd_b")
    a_reads_b = await read(client, TWO_CARDS, "acme/b/releases", card="crd_a")
    b_reads_a = await read(client, TWO_CARDS, "acme/a", card="crd_b")
    not_its_card = await read(client, TWO_CARDS, "acme/a/releases", card=VERSION_CHECKER_ID)
    no_card = await read(client, TWO_CARDS, "acme/a/releases", card=None)

    assert [r.status_code for r in (own_a, own_b)] == [200, 200]
    assert [r.status_code for r in (a_reads_b, b_reads_a, not_its_card, no_card)] == [403] * 4
    assert [url.split("/repos/")[1] for url, _ in github.asked] == [
        "acme/a/releases?per_page=30",
        "acme/b",
    ]


async def test_github_s_own_refusal_is_the_answer_with_its_status(db: Database):
    github = GitHubApi(status=404)
    async with _client(db, github) as http:
        answer = await read(http, VERSION_CHECKER, f"{REPO}/releases")

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"status": "not_read", "failure": "not_found", "code": 404}


async def test_a_token_for_another_run_or_none_that_is_valid_reads_nothing(
    client: httpx.AsyncClient, github: GitHubApi
):
    other = await read(client, VERSION_CHECKER, f"{REPO}/releases", token=token_for(WATCHLIST))
    made_up = await read(client, VERSION_CHECKER, f"{REPO}/releases", token="not-a-token")

    assert (other.status_code, made_up.status_code) == (401, 401)
    assert github.asked == []


async def test_a_run_that_doesn_t_read_github_or_that_repository_reads_nothing(
    client: httpx.AsyncClient, github: GitHubApi
):
    no_github = await read(client, JIRA_ONLY, f"{REPO}/releases", card="crd_jira")
    not_its_own = await read(client, VERSION_CHECKER, "acme/private/releases")
    not_watched = await read(client, WATCHLIST, "acme/private", card=None)
    a_card_on_a_watchlist = await read(client, WATCHLIST, REPO, card=VERSION_CHECKER_ID)
    no_run = await read(client, RunId("run_gone"), f"{REPO}/releases")

    assert [
        r.status_code for r in (no_github, not_its_own, not_watched, a_card_on_a_watchlist, no_run)
    ] == [403, 403, 403, 403, 404]
    assert github.asked == []


@pytest.mark.parametrize(
    ("method", "tail"),
    [
        ("GET", f"{REPO}/issues"),
        ("GET", f"{REPO}/releases/1"),
        ("GET", f"{REPO}/releases/latest"),
        ("GET", f"{REPO}/contents/README.md"),
        ("POST", f"{REPO}/releases"),
        ("DELETE", REPO),
    ],
)
async def test_no_read_but_a_repository_and_its_releases_reaches_github(
    client: httpx.AsyncClient, github: GitHubApi, method: str, tail: str
):
    answer = await read(client, VERSION_CHECKER, tail, method=method)

    assert answer.status_code in (404, 405), answer.text
    assert github.asked == []


async def test_github_s_search_is_not_read_through_the_platform(
    client: httpx.AsyncClient, github: GitHubApi
):
    answer = await client.get(
        f"/internal/v1/runs/{VERSION_CHECKER}/github/search/repositories",
        params={"task": "work/1", "q": "langgraph"},
        headers={"X-Callback-Token": token_for(VERSION_CHECKER)},
    )

    assert answer.status_code == 404
    assert github.asked == []


@pytest.mark.parametrize(
    ("run_id", "tail"),
    [
        (VERSION_CHECKER, f"github/repos/{REPO}/releases"),
        (JIRA_ONLY, "jira/tickets/MOCK-1"),
        (VERSION_CHECKER, "confluence/pages/123456"),
    ],
    ids=["GitHub", "Jira", "Confluence"],
)
async def test_an_agent_reads_nothing_once_a_system_its_run_s_record_names_moved(
    client: httpx.AsyncClient, github: GitHubApi, records: Records, run_id: RunId, tail: str
):
    """The Fable review of DG13, minor 2. Each read the agents make checks the run's record again,
    so a run in flight never reads a place an Operator moved since, under its old record."""
    records.moved.add(run_id)

    answer = await client.get(
        f"/internal/v1/runs/{run_id}/{tail}",
        params={"task": "work/1", "card": VERSION_CHECKER_ID},
        headers={"X-Callback-Token": token_for(run_id)},
    )

    assert (answer.status_code, answer.json()) == (403, {"detail": VERSION_FAILED.detail})
    assert github.asked == []


@pytest.mark.parametrize("now", [7, 9], ids=["the approved one", "another repository"])
async def test_a_card_reads_the_approved_repository_by_its_id_and_never_another(
    db: Database, github: GitHubApi, now: int
):
    """ADR 0065: the run's record keeps GitHub's id for the repository. The releases are read at
    the id's address, and nothing is read once the name leads to another repository."""
    pinned = Deployed("dep_v1", ALICE.user_id, {}, repositories={REPO: RepositoryPin(7)})
    github.id = now
    async with _client(db, github, Records(deployed={VERSION_CHECKER: pinned})) as client:
        answer = await read(client, VERSION_CHECKER, f"{REPO}/releases")

    releases = "https://ghe.example.test/api/v3/repositories/7/releases?per_page=30"
    if now == 7:
        assert answer.status_code == 200, answer.text
        assert [url for url, _ in github.asked][-1] == releases
    else:
        assert (answer.status_code, answer.json()["detail"]) == (403, other_repository(REPO))
        assert releases not in [url for url, _ in github.asked]


class UnreadFirst(GitHubApi):
    """GitHub can't find the repository the first time it is asked, and finds it after."""

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.status = 404 if not self.asked else 200
        return super().answer(request)


async def test_a_card_s_repository_is_answered_from_its_read_by_id_and_refused_when_unread(
    db: Database,
):
    """I18 review: the approved repository was read again by its name after the read checked
    against its id, and that check was skipped when the first read failed. The checked read is
    the answer, and a read that fails is refused."""
    pinned = Deployed("dep_v1", ALICE.user_id, {}, repositories={REPO: RepositoryPin(7)})
    github = UnreadFirst()
    async with _client(db, github, Records(deployed={VERSION_CHECKER: pinned})) as client:
        unread = await read(client, VERSION_CHECKER, REPO)
        found = await read(client, VERSION_CHECKER, REPO)

    assert unread.json() == {"status": "not_read", "failure": "not_found", "code": 404}
    assert found.json() == {"status": "found", "full_name": REPO, "moved": False}
    assert len(github.asked) == 2, "one read each, checked against the id"
