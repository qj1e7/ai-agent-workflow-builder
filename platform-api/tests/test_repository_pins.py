"""ADR 0065 (I18): a live workflow reads the GitHub repository that was approved, by the id GitHub
gives it. A move of that same repository keeps working and is told. Another repository under the
approved name is never read: the run stops at the read and says why."""

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, cast

import httpx
import pytest

from platform_api.builder.deploys import Deploys, repositories_moved
from platform_api.builder.home import RepositoryMovedItem, moved_items
from platform_api.builder.models import RenamingView, RepositoryMoveView, UseCaseView
from platform_api.builder.n8n_facts import BuilderWorkflowFacts
from platform_api.orchestration import (
    GitHubRepositoryIds,
    RepositoryPin,
    RepositoryPins,
    SystemGitHub,
)
from platform_api.orchestration.jira import PRACTICE_SITE
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import (
    Answer,
    NodeCatalog,
    Publisher,
    RanVersion,
    Refused,
    SourceRead,
)
from platform_api.orchestration.people_store import People
from platform_api.orchestration.repository_pins import not_checked, other_repository
from tests.conftest import PostgresUrls
from tests.support import NOW
from tests.test_deploys import record, turned_off
from tests.test_drafted_workflows import Lab, Rules, lab
from tests.test_n8n_calls import (
    ALICE,
    DEPLOYED,
    JIRA,
    REPO,
    Calls,
    FakeN8n,
    FakeSources,
    FakeWorkflows,
)
from tests.test_orchestrator import mint, open_harness
from tests.test_system_github import Row

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

ID = 677277
API = "https://api.github.com"
MADE = "2021-01-01T00:00:00Z"


def github(names: dict[str, tuple[int, str, str]]) -> tuple[SystemGitHub, list[str]]:
    """GitHub, answering each name with (id, name now, made at). A name that moved is sent on
    to its id, as GitHub does. Every path asked is kept."""
    asked: list[str] = []
    by_id = {i: (now, made) for i, now, made in names.values()}

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        asked.append(path)
        for name, (i, now, made) in names.items():
            if path == f"/repos/{name}":
                if now != name:
                    return httpx.Response(301, headers={"Location": f"{API}/repositories/{i}"})
                return httpx.Response(200, json={"id": i, "full_name": now, "created_at": made})
        for i, (now, made) in by_id.items():
            if path == f"/repositories/{i}":
                return httpx.Response(200, json={"id": i, "full_name": now, "created_at": made})
            if path == f"/repositories/{i}/releases":
                return httpx.Response(200, json=[{"tag_name": "1.2.16", "name": "1.2.16"}])
        return httpx.Response(404, json={})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return SystemGitHub(Row(None), client, client), asked


@dataclass
class Pinned:
    """Our builder's pinned reads, with each move it was asked to keep."""

    facts: BuilderWorkflowFacts
    noted: list[tuple[str, str, str]] = field(default_factory=list[tuple[str, str, str]])

    async def read_pinned(self, repo: str, pinned: int) -> tuple[SourceRead, str | None]:
        return await self.facts.read_pinned(repo, pinned)

    async def note_moved(self, record: str, repo: str, now: str) -> None:
        self.noted.append((record, repo, now))


@dataclass
class PinnedCalls:
    calls: Calls
    pinned: Pinned
    asked: list[str]


@pytest.fixture
async def make(postgres: PostgresUrls) -> AsyncIterator[Any]:
    async with open_harness(postgres) as h:

        def build(
            names: dict[str, tuple[int, str, str]], pins: RepositoryPins | None
        ) -> PinnedCalls:
            system, asked = github(names)
            pinned = Pinned(BuilderWorkflowFacts(h.db, cast(Any, None), system, ()))
            n8n, workflows, sources = FakeN8n(), FakeWorkflows(), FakeSources()
            deployed = replace(DEPLOYED, repositories=pins)
            workflows.versions["v1"] = RanVersion("can_run", Publisher(ALICE), deployed=deployed)
            calls = NodeCalls(
                h.db,
                h.log,
                h.agent,
                mint,
                NodeCatalog(workflows, sources, [JIRA]),
                workflows,
                n8n,
                sources,
                {"jira": PRACTICE_SITE},
                pinned=pinned,
            )
            return PinnedCalls(Calls(h, n8n, workflows, sources, calls), pinned, asked)

        yield build


async def test_a_renamed_repository_with_the_same_id_keeps_working_and_tells(make: Any):
    t: PinnedCalls = make({REPO: (ID, "langgraph/langgraph", MADE)}, {REPO: RepositoryPin(ID)})
    t.calls.started("101")

    answer = await t.calls.call("101")

    assert isinstance(answer, Answer)
    assert [item["id"] for item in answer.items] == ["1.2.16"]
    assert f"/repositories/{ID}/releases" in t.asked, "the releases are read by the id"
    assert t.calls.sources.reads == [], "never by the name"
    assert t.pinned.noted == [("dep_v1", REPO, "langgraph/langgraph")]


async def test_a_different_repository_under_the_approved_name_stops_the_read_and_tells(
    make: Any,
):
    t: PinnedCalls = make({REPO: (999, REPO, MADE)}, {REPO: RepositoryPin(ID)})
    t.calls.started("101")

    assert await t.calls.call("101") == Refused(422, other_repository(REPO))

    assert t.asked == [f"/repos/{REPO}"], "nothing is read from the other repository"
    assert t.calls.sources.reads == []
    assert t.pinned.noted == []


@pytest.mark.parametrize(
    ("pins", "said"),
    [({}, not_checked(REPO)), ({REPO: RepositoryPin(None)}, other_repository(REPO))],
    ids=["not checked", "replaced before it was recorded"],
)
async def test_a_name_the_record_keeps_no_id_for_is_never_read(
    make: Any, pins: RepositoryPins, said: str
):
    t: PinnedCalls = make({REPO: (ID, REPO, MADE)}, pins)
    t.calls.started("101")

    assert await t.calls.call("101") == Refused(422, said)

    assert t.asked == []


async def test_a_record_with_no_ids_recorded_yet_reads_by_name_as_before(make: Any):
    t: PinnedCalls = make({REPO: (ID, REPO, MADE)}, None)
    t.calls.started("101")

    assert isinstance(await t.calls.call("101"), Answer)

    assert t.calls.sources.reads == [("github_releases", REPO, None)]
    assert t.asked == []


@dataclass
class Ids:
    """GitHub's answer for each name, or None while it doesn't answer."""

    now: RepositoryPins | None = None
    asked: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])

    async def pins(self, names: Sequence[str], pressed_at: datetime) -> RepositoryPins | None:
        self.asked.append(tuple(names))
        return None if self.now is None else {n: self.now[n] for n in names}


def pinning(lab: Lab, ids: Ids) -> None:
    assert lab.control is not None
    deploys = Deploys(
        lab.db,
        lab.approvals,
        lab.control,
        People(lab.db),
        lab.trials,
        Rules(),
        lab.deploys._systems,  # pyright: ignore[reportPrivateUsage, reportOptionalMemberAccess]
        repository_ids=ids,
    )
    lab.drafted.serve_deploys(deploys)
    lab.deploys = deploys


async def test_the_move_waits_until_the_ids_are_recorded_then_a_move_is_told(lab: Lab):
    ids = Ids()
    pinning(lab, ids)
    await turned_off(lab)
    view = await lab.start(user="alice")
    await lab.deploy(view["drafted_id"], view["revision"], user="alice")

    await lab.work()

    waiting = await record(lab, view["drafted_id"])
    assert (waiting.state, waiting.repositories) == ("approval_off", None), "nothing moved"
    [names] = set(ids.asked)
    [repo] = names
    ids.now = {repo: RepositoryPin(ID)}

    assert lab.deploys is not None
    await lab.deploys.work_once(lab.db.clock() + timedelta(minutes=1))
    await lab.work()

    on = await record(lab, view["drafted_id"])
    assert (on.state, on.repositories) == ("on", {repo: RepositoryPin(ID)})

    await BuilderWorkflowFacts(lab.db, cast(Any, None), None, ()).note_moved(
        on.deploy_id, repo, "new-owner/new-name"
    )

    line = f"{repo} moved to new-owner/new-name."
    async with lab.db.connection("builder") as conn:
        moved = await repositories_moved(conn, [on.use_case_id])
    assert moved == {on.use_case_id: [(repo, "new-owner/new-name")]}, "the workflow's page says it"
    move = RepositoryMoveView(repository=repo, moved_to="new-owner/new-name")
    page = UseCaseView.model_construct(
        use_case_id=on.use_case_id,
        name="LangGraph check",
        repositories_moved=[line],
        repository_moves=[move],
        renaming=None,
    )
    assert moved_items([page], operator=True) == [
        RepositoryMovedItem(
            use_case_id=on.use_case_id,
            use_case_name="LangGraph check",
            lines=[line],
            moves=[move],
            renaming=None,
        )
    ], "so does an Operator's Needs you, with Use new-owner/new-name"
    on_its_way = RenamingView(
        change_id="chg_01", renames=[move], stage="waiting", moved_again=False
    )
    waiting = page.model_copy(update={"renaming": on_its_way})
    assert [i.renaming for i in moved_items([waiting], operator=True)] == [on_its_way], (
        "while its new version waits for Deploy to live, the row says so"
    )
    assert moved_items([page], operator=False) == [], "an Approver can't change it"


async def test_a_record_from_before_gets_its_ids_from_the_worker(lab: Lab):
    """ADR 0065, 5: an old record has no ids. The worker records them at its next round, and a
    repository GitHub made after the press is recorded as not the approved one."""
    ids = Ids()
    pinning(lab, ids)
    await turned_off(lab)
    view = await lab.start(user="alice")
    await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    ids.now = {}
    await lab.work()
    on = await record(lab, view["drafted_id"])
    [repo] = ids.asked[-1]
    async with lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET repositories = NULL WHERE deploy_id = %s", (on.deploy_id,)
        )
    ids.now = {repo: RepositoryPin(None)}

    await lab.work()

    assert (await record(lab, view["drafted_id"])).repositories == {repo: RepositoryPin(None)}


async def test_github_s_answer_decides_each_id_the_worker_records():
    system, _ = github(
        {
            "a/kept": (1, "a/kept", MADE),
            "a/moved": (2, "b/moved", MADE),
            "a/newer": (3, "a/newer", (NOW + timedelta(days=1)).isoformat()),
        }
    )

    pins = await GitHubRepositoryIds(system).pins(["a/kept", "a/moved", "a/newer", "a/gone"], NOW)

    assert pins == {
        "a/kept": RepositoryPin(1),
        "a/moved": RepositoryPin(2, "b/moved"),
        "a/newer": RepositoryPin(None),
        "a/gone": RepositoryPin(None),
    }
