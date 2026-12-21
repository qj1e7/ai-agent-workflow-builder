"""The Check card shows a simulation's results (ADR 0054, PR 7). Once the safety checker has
graded a drafted revision with nothing still needed, code runs it through its scenarios in the
background. The card leads with the result, code's grade comes first and the explainer's sentence
only helps. A failed case doesn't block Turn on, and a result belongs to its version's digest.
Where there is no simulation n8n the card says so, and it never shows running past the limit.
A revision that still needs a setting says it will be tried once every setting is filled."""

import asyncio
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import httpx
import psycopg
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder.deploys import TEST_FAILED, Deploys, Stop
from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS
from platform_api.builder.drafted_workflows import DraftedWorkflows
from platform_api.builder.simulation_views import (
    SimulatedBlockView,
    SimulatedCaseView,
    SimulationView,
)
from platform_api.builder.simulations import (
    ON_ITS_WAY,
    SIMULATING,
    TESTED_SINCE,
    Gaps,
    Simulations,
    regraded_at,
)
from platform_api.db import Database, json
from platform_api.orchestration import workflow_digest
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.people_store import People
from platform_api.orchestration.scenario_grades import WAIT_LIMIT_SECONDS
from platform_api.orchestration.simulation_driver import (
    DIDNT_ANSWER,
    NotSimulated,
    Simulated,
)
from platform_api.orchestration.simulation_gateway import (
    CoverageOut,
    NotTriedOut,
    ResultOut,
    SimulationOut,
)
from platform_api.orchestration.workflow_check import KNOWN_WRITES_RULE, KnownOptions
from platform_api.shared import TEAM_TIME_ZONE
from tests.conftest import PostgresUrls
from tests.support import LOCAL_ENV
from tests.test_deploy_approvals import Channel
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import (
    WORDS,
    Channels,
    Drafter,
    Facts,
    N8n,
    Trials,
    deploys_for,
    drafted,
)

pytestmark = pytest.mark.anyio

NOTE = '"Read releases" stopped the run with no reason people can act on.'
PINNED = NotTriedOut(block="Post the notice", why="No mock runs for it, so its output is pinned.")


def case(kind: str, verdict: str, happened: str = "It ran to the end.") -> ResultOut:
    return ResultOut(
        name=kind,
        kind=kind,  # type: ignore[arg-type]
        verdict=verdict,  # type: ignore[arg-type]
        expected=f"What code expects of {kind}.",
        happened=happened,
        ran=[] if verdict == "not_tried" else ["Every Monday", "Read releases"],
        not_tried=[PINNED] if verdict == "passed" else [],
        ending=None if verdict == "not_tried" else "finished",
        stopped_at=None,
        plays=[],
    )


def simulated(*cases: ResultOut, notes: Mapping[str, str] | None = None) -> Simulated:
    tried = [c for c in cases if c.verdict != "not_tried"]
    return Simulated(
        SimulationOut(
            tried=len(tried),
            passed=sum(c.verdict == "passed" for c in cases),
            results=list(cases),
            coverage=CoverageOut(not_reached=[], not_tried=[PINNED], kinds_without_a_scenario=[]),
            blocks=[],
            scenarios_from="templates",
            refused=[],
        ),
        dict(notes or {}),
    )


SIMULATED_ALL_PASSED = simulated(case("happy_path", "passed"), case("nothing_new", "passed"))

SIX_FIVE = simulated(
    case("happy_path", "passed"),
    case("nothing_new", "passed"),
    case("source_not_found", "failed", "It failed, and n8n names no block."),
    case("timeout", "passed"),
    case("approver_says_no", "passed"),
    case("odd_data", "passed"),
    notes={"source_not_found": NOTE},
)


@dataclass
class Driver:
    """The simulation, faked: what it was sent, and what it answers, once let go."""

    answers: list[Simulated | NotSimulated] = field(
        default_factory=lambda: [SIX_FIVE]  # pyright: ignore[reportUnknownLambdaType]
    )
    versions: list[Mapping[str, Any]] = field(default_factory=list[Mapping[str, Any]])
    never_propose: list[frozenset[str]] = field(default_factory=list[frozenset[str]])
    hold: asyncio.Event | None = None
    stubborn: bool = False
    """Ignores being stopped at its limit, as a call stuck past its timeout would."""

    async def run(
        self, version: Mapping[str, Any], never_propose: frozenset[str] = frozenset()
    ) -> Simulated | NotSimulated:
        self.versions.append(version)
        self.never_propose.append(never_propose)
        while self.hold is not None and not self.hold.is_set():
            try:
                await self.hold.wait()
            except asyncio.CancelledError:
                if not self.stubborn:
                    raise
        return self.answers.pop(0) if self.answers else SIX_FIVE


@dataclass
class Bench:
    db: Database
    drafted: DraftedWorkflows
    simulations: Simulations
    driver: Driver
    client: httpx.AsyncClient
    approvals: DeployApprovals
    deploys: Deploys
    trials: Trials

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.client.request(method, path, headers={"X-Dev-User": user}, json=body)

    async def start(self, user: str = "alice") -> dict[str, Any]:
        """A drafted release check with who says yes answered, so nothing is still needed."""
        r = await self.call(user, "POST", "/api/v1/drafted-workflows", {"words": WORDS})
        assert r.status_code == 202, r.text
        await self.drafted.settle()
        first = await self.read(r.json()["drafted_id"], user)
        waits = "waiting" if self.simulations.available else "unavailable"
        assert first["simulation"]["state"] == waits, "a revision still needing a setting waits"
        body = {"revision": first["revision"], "setting": APPROVERS, "choice": ANY_APPROVER}
        path = f"/api/v1/drafted-workflows/{first['drafted_id']}/answers"
        r = await self.call(user, "POST", path, body)
        assert r.status_code == 200, r.text
        return r.json()

    async def read(self, drafted_id: str, user: str = "bob") -> dict[str, Any]:
        r = await self.call(user, "GET", f"/api/v1/drafted-workflows/{drafted_id}")
        assert r.status_code == 200, r.text
        return r.json()

    async def again(self, drafted_id: str, revision: int, user: str = "alice") -> httpx.Response:
        return await self.call(
            user,
            "POST",
            f"/api/v1/drafted-workflows/{drafted_id}/simulation",
            {"revision": revision},
        )

    async def digests(self) -> list[str]:
        async with self.db.connection("builder") as conn:
            rows = await (
                await conn.execute("SELECT digest FROM builder.simulations ORDER BY started_at")
            ).fetchall()
        return [str(r["digest"]) for r in rows]


async def bench_of(
    db: Database, driver: Driver | None, limit: timedelta | None = None
) -> AsyncIterator[Bench]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    approvals = DeployApprovals(db, Channel(), people, "https://portal.example", TEAM_TIME_ZONE)
    simulations = Simulations(db, driver) if limit is None else Simulations(db, driver, limit=limit)
    drafted_workflows = DraftedWorkflows(
        db,
        Drafter(answers=[drafted(release_check()), drafted(release_check("friday 09:00"))]),
        approvals,
        Facts(),
        N8n(),
        "https://portal.example",
        TEAM_TIME_ZONE.key,
        Channels(),
        simulations=simulations,
    )
    approvals.serve(drafted_workflows)
    deploys, trials, _ = deploys_for(db, approvals, drafted_workflows, people)
    app = create_app(LOCAL_ENV)
    app.state.people = people
    app.state.drafted = drafted_workflows
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Bench(
            db,
            drafted_workflows,
            simulations,
            driver or Driver(),
            client,
            approvals,
            deploys,
            trials,
        )
    if driver is not None and driver.hold is not None:
        driver.hold.set()
    await drafted_workflows.settle()


@pytest.fixture
async def bench(postgres: PostgresUrls, db: Database) -> AsyncIterator[Bench]:
    async for made in bench_of(db, Driver()):
        yield made


async def test_once_a_graded_revision_needs_nothing_it_is_simulated_in_the_background(
    bench: Bench,
):
    view = await bench.start()
    await bench.drafted.settle()
    after = await bench.read(view["drafted_id"])

    [version] = bench.driver.versions
    assert set(version) == {"name", "nodes", "connections", "settings"}
    assert version["name"] == "Release check"
    sim = after["simulation"]
    assert (sim["state"], sim["tried"], sim["passed"]) == ("done", 6, 5)
    assert sim["case_seconds"] == WAIT_LIMIT_SECONDS
    assert [c["kind"] for c in sim["cases"]][:2] == ["happy_path", "nothing_new"]
    assert sim["said"] is None


async def test_each_practice_run_takes_the_agents_the_checker_knows_never_propose(bench: Bench):
    """As the draft's card reads its risk note, so the grader and the note never disagree (ADR
    0055, amended 6 Dec 2026). Until the facts are wired, every Agent counts."""
    known = KnownOptions(
        frozenset({"crd_release_reader", "crd_version_checker"}),
        {},
        {},
        proposes=frozenset({"crd_version_checker"}),
    )

    async def known_now() -> KnownOptions:
        return known

    bench.simulations.knows_agents_from(known_now)
    await bench.start()
    await bench.drafted.settle()

    assert bench.driver.never_propose == [frozenset({"crd_release_reader"})]


READER_CARD = "crd_release_reader"


def version_with(*nodes: dict[str, Any]) -> dict[str, Any]:
    start = {
        "id": "s",
        "name": "Start from the Portal",
        "type": "CUSTOM.wabStartFromPortal",
        "typeVersion": 1,
        "position": [0, 0],
        "parameters": {},
    }
    return {"name": "Read and send", "nodes": [start, *nodes], "connections": {}, "settings": {}}


AGENT = {
    "id": "a",
    "name": "Read the notes",
    "type": "CUSTOM.wabAgent",
    "typeVersion": 1,
    "position": [200, 0],
    "parameters": {"agent": READER_CARD},
}
WITH_AN_AGENT = version_with(AGENT)
WITH_NO_AGENT = version_with({**AGENT, "type": "n8n-nodes-base.noOp", "parameters": {}})


@dataclass
class Cards:
    """The card library as the safety checker knows it now: which known cards can propose."""

    proposes: frozenset[str] = frozenset()
    fails: bool = False

    async def known(self) -> KnownOptions:
        if self.fails:
            raise RuntimeError("the facts can't be read")
        return KnownOptions(frozenset({READER_CARD}), {}, {}, proposes=self.proposes)


async def practised(
    db: Database, driver: Driver, cards: Cards, version: dict[str, Any]
) -> tuple[Simulations, str]:
    simulations = Simulations(db, driver)
    simulations.knows_agents_from(cards.known)
    async with db.transaction("builder") as uow:
        claimed = await simulations.claim(uow.conn, version, uow.now)
    await simulations.start(claimed)
    await simulations.settle()
    return simulations, workflow_digest(version)


async def test_a_result_graded_before_an_agent_s_card_changed_counts_as_never_tried(
    postgres: PostgresUrls, db: Database
):
    """The Fable review of D3, major 1. Practice graded the version with its agent as one that
    never proposes, so a run that skipped the Ask passed. Once the card can propose, that grade
    no longer holds: the result counts as never tried, and a new try is graded strictly."""
    cards, driver = Cards(), Driver()
    simulations, digest = await practised(db, driver, cards, WITH_AN_AGENT)
    assert (await simulations.view(digest, True)).state == "done"

    cards.proposes = frozenset({READER_CARD})

    seen = await simulations.view(digest, True)
    assert (seen.state, seen.tried, seen.cases, seen.can_try_again) == ("not_started", 0, [], True)
    assert (await simulations.view(digest, False)).can_try_again is False
    assert await simulations.gaps(digest) == Gaps((), ())
    assert await simulations.again(digest, WITH_AN_AGENT)
    await simulations.settle()
    assert driver.never_propose == [frozenset({READER_CARD}), frozenset()]
    assert (await simulations.view(digest, True)).state == "done"
    assert not await simulations.again(digest, WITH_AN_AGENT), "a current result isn't redone"


async def test_a_result_kept_before_the_practice_mark_counts_as_never_tried(
    postgres: PostgresUrls, db: Database
):
    """A result kept before this build was graded by the older rule, so it is tried again."""
    cards, driver = Cards(), Driver()
    simulations = Simulations(db, driver)
    simulations.knows_agents_from(cards.known)
    digest = workflow_digest(WITH_NO_AGENT)
    kept = {"tried": 1, "passed": 1, "cases": [], "not_tried": [], "not_reached": [], "failed": []}
    async with db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.simulations (digest, state, started_at, finished_at, result)"
            " VALUES (%s, 'done', %s, %s, %s)",
            (digest, uow.now, uow.now, json(kept)),
        )

    assert (await simulations.view(digest, True)).state == "not_started"
    assert await simulations.again(digest, WITH_NO_AGENT)
    await simulations.settle()
    assert (await simulations.view(digest, True)).state == "done"


async def test_a_result_an_older_grade_graded_is_tried_again_when_its_version_is_kept(
    postgres: PostgresUrls, db: Database
):
    """Walk of 12 Dec 2026: Done on a flipped "Newer?" reused the practice result of the same
    version from that morning, which the grade before turned_at named no step for, so Fix it for
    me started from cases that named none. A result the grade before this one graded counts as
    never tried, and keeping its version tries it again."""
    cards, driver = Cards(), Driver()
    simulations = Simulations(db, driver)
    simulations.knows_agents_from(cards.known)
    digest = workflow_digest(WITH_NO_AGENT)
    older = {"rule": KNOWN_WRITES_RULE, "agents": [], "never_propose": []}
    kept = {"tried": 1, "passed": 1, "cases": [], "not_tried": [], "not_reached": [], "failed": []}
    async with db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.simulations (digest, state, started_at, finished_at, result)"
            " VALUES (%s, 'done', %s, %s, %s)",
            (digest, uow.now, uow.now, json({**kept, "graded_on": older})),
        )

    assert (await simulations.view(digest, True)).state == "not_started"
    async with db.transaction("builder") as uow:
        claimed = await simulations.claim(uow.conn, WITH_NO_AGENT, uow.now)
    assert claimed is not None, "kept again, its version is tried again"
    await simulations.start(claimed)
    await simulations.settle()
    assert (await simulations.view(digest, True)).state == "done"
    async with db.transaction("builder") as uow:
        assert await simulations.claim(uow.conn, WITH_NO_AGENT, uow.now) is None


OLDER_GRADE = "2026-12-06"
"""A grade before this one, as a result kept before GRADE_RULE last changed reads."""


async def graded_before(db: Database, digest: str) -> None:
    """The digest's finished try, as the grade before this one kept it."""
    async with db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.simulations SET result = jsonb_set(result, '{graded_on,grade}', %s)"
            " WHERE digest = %s AND state = 'done'",
            (json(OLDER_GRADE), digest),
        )


async def test_a_result_an_older_grade_graded_is_tried_again_at_its_first_read(
    postgres: PostgresUrls, db: Database
):
    """Browser check of d39c9c2ae: a version checked before GRADE_RULE changed counted as never
    tried, and nothing tried it again until someone kept the version again. Its first read now
    does, and the finished try it leaves is current."""
    cards, driver = Cards(), Driver()
    simulations, digest = await practised(db, driver, cards, WITH_NO_AGENT)
    await graded_before(db, digest)
    assert (await simulations.view(digest, True)).state == "not_started"

    assert await simulations.catch_up(digest, WITH_NO_AGENT)
    assert (await simulations.view(digest, True)).state == "running"
    await simulations.settle()
    assert (await simulations.view(digest, True)).state == "done"
    assert not await simulations.catch_up(digest, WITH_NO_AGENT), "current, so read as it is"
    assert len(driver.versions) == 2


async def test_two_reads_at_once_try_an_outdated_result_again_only_once(
    postgres: PostgresUrls, db: Database
):
    """Two readers, as two platform-api processes, both find the result outdated. The row moves
    to running only from the finished try they read, so one of them starts it."""
    hold = asyncio.Event()
    cards, driver = Cards(), Driver(hold=hold)
    hold.set()
    first, digest = await practised(db, driver, cards, WITH_NO_AGENT)
    second = Simulations(db, driver)
    second.knows_agents_from(cards.known)
    await graded_before(db, digest)
    hold.clear()

    started = await asyncio.gather(
        first.catch_up(digest, WITH_NO_AGENT), second.catch_up(digest, WITH_NO_AGENT)
    )
    assert sorted(started) == [False, True]
    hold.set()
    await first.settle()
    await second.settle()
    assert len(driver.versions) == 2, "tried once at the read, once before"


async def test_only_an_outdated_result_is_tried_again_at_a_read(
    postgres: PostgresUrls, db: Database
):
    """A read tries nothing else again: not a current result, not one whose facts can't be read
    now (which may still be current), not one practice systems didn't answer (Try again does),
    and a version never tried only for a change, which has no Try again (`untried`)."""
    cards, driver = Cards(), Driver(answers=[SIX_FIVE, NotSimulated(DIDNT_ANSWER, again=True)])
    agent, agent_digest = await practised(db, driver, cards, WITH_AN_AGENT)
    assert not await agent.catch_up(agent_digest, WITH_AN_AGENT)
    cards.fails = True
    assert not await agent.catch_up(agent_digest, WITH_AN_AGENT)
    cards.fails = False
    assert (await agent.view(agent_digest, True)).state == "done"

    plain, plain_digest = await practised(db, driver, cards, WITH_NO_AGENT)
    assert (await plain.view(plain_digest, True)).state == "not_run"
    assert not await plain.catch_up(plain_digest, WITH_NO_AGENT, untried=True)

    other = version_with({**AGENT, "type": "n8n-nodes-base.noOp", "name": "Other"})
    other_digest = workflow_digest(other)
    assert not await plain.catch_up(other_digest, other)
    assert await plain.catch_up(other_digest, other, untried=True)
    await plain.settle()
    assert (await plain.view(other_digest, True)).state == "done"


async def test_a_draft_s_result_an_older_grade_graded_is_tried_again_when_it_is_read(
    bench: Bench,
):
    """The Check card's first read tries an outdated result again, so it shows running and
    then the current result, not never tried with Try it now."""
    view = await bench.start()
    await bench.drafted.settle()
    drafted_id = view["drafted_id"]
    [digest] = await bench.digests()
    await graded_before(bench.db, digest)

    bench.driver.hold = asyncio.Event()
    assert (await bench.read(drafted_id, "bob"))["simulation"]["state"] == "running"
    bench.driver.hold.set()
    await bench.drafted.settle()
    assert (await bench.read(drafted_id, "bob"))["simulation"]["state"] == "done"
    assert len(bench.driver.versions) == 2


async def test_a_result_is_current_until_the_facts_it_was_graded_on_change(
    postgres: PostgresUrls, db: Database
):
    """A version with no Agent was graded with every Agent counted, so the cards never matter to
    it. A version with one whose facts can't be read now counts as never tried, the strict side."""
    cards = Cards()
    plain, plain_digest = await practised(db, Driver(), cards, WITH_NO_AGENT)
    with_agent, agent_digest = await practised(db, Driver(), cards, WITH_AN_AGENT)

    cards.fails = True

    assert (await plain.view(plain_digest, True)).state == "done"
    assert (await with_agent.view(agent_digest, True)).state == "not_started"


WAITING = {
    "state": "waiting",
    "started_at": None,
    "case_seconds": WAIT_LIMIT_SECONDS,
    "tried": 0,
    "passed": 0,
    "cases": [],
    "not_tried": [],
    "said": None,
    "can_try_again": False,
}


async def test_a_revision_that_still_needs_a_setting_waits_and_is_tried_once_it_is_filled(
    bench: Bench,
):
    r = await bench.call("alice", "POST", "/api/v1/drafted-workflows", {"words": WORDS})
    assert r.status_code == 202, r.text
    await bench.drafted.settle()
    drafted_id = r.json()["drafted_id"]

    for user in ("alice", "bob"):
        first = await bench.read(drafted_id, user)
        assert first["needed"] == 1
        assert first["simulation"] == WAITING, "it waits: never not available, never running"
    assert (bench.driver.versions, await bench.digests()) == ([], [])
    refused = await bench.again(drafted_id, first["revision"])
    assert refused.status_code == 409

    body = {"revision": first["revision"], "setting": APPROVERS, "choice": ANY_APPROVER}
    bench.driver.hold = asyncio.Event()
    answered = await bench.call(
        "alice", "POST", f"/api/v1/drafted-workflows/{drafted_id}/answers", body
    )
    assert answered.status_code == 200, answered.text
    assert answered.json()["simulation"]["state"] == "running"
    bench.driver.hold.set()
    await bench.drafted.settle()

    assert (await bench.read(drafted_id))["simulation"]["state"] == "done"
    assert len(bench.driver.versions) == 1


async def test_where_there_is_no_simulation_n8n_a_revision_needing_a_setting_promises_no_try(
    postgres: PostgresUrls, db: Database
):
    async for bench in bench_of(db, None):
        r = await bench.call("alice", "POST", "/api/v1/drafted-workflows", {"words": WORDS})
        assert r.status_code == 202, r.text
        await bench.drafted.settle()

        sim = (await bench.read(r.json()["drafted_id"]))["simulation"]

        assert sim == {**WAITING, "state": "unavailable"}


async def test_a_failed_case_leads_with_code_s_grade_and_the_explainer_only_helps_and_turn_on_stays(
    bench: Bench,
):
    view = await bench.start()
    await bench.drafted.settle()
    after = await bench.read(view["drafted_id"], "alice")

    [failed] = [c for c in after["simulation"]["cases"] if c["verdict"] == "failed"]
    assert failed == {
        "kind": "source_not_found",
        "verdict": "failed",
        "expected": "What code expects of source_not_found.",
        "happened": "It failed, and n8n names no block.",
        "note": NOTE,
    }
    assert (after["can_deploy"], after["why_not_deploy"]) == (True, None)
    assert after["simulation"]["not_tried"] == [PINNED.model_dump()]


async def test_a_case_no_block_can_play_shows_as_not_tried_never_as_passed(
    postgres: PostgresUrls, db: Database
):
    driver = Driver(
        answers=[
            simulated(
                case("happy_path", "passed"),
                case(
                    "timeout", "not_tried", "No block here can play this case, so it was not tried."
                ),
            )
        ]
    )
    async for bench in bench_of(db, driver):
        view = await bench.start()
        await bench.drafted.settle()
        sim = (await bench.read(view["drafted_id"]))["simulation"]

        assert (sim["tried"], sim["passed"]) == (1, 1)
        assert [(c["kind"], c["verdict"]) for c in sim["cases"]] == [
            ("happy_path", "passed"),
            ("timeout", "not_tried"),
        ]


async def test_a_step_no_case_reached_is_named_with_the_steps_practice_didn_t_run(
    postgres: PostgresUrls, db: Database
):
    """Walk 12 Dec, 03e: the Jira draft read "4 passed" while its Refine it offer said no case
    reached every block. A step no case reached is a step practice didn't run, so the result names
    it beside the pinned one, and is never all clear."""
    every_case = SIMULATED_ALL_PASSED.out.model_copy(
        update={
            "coverage": CoverageOut(
                not_reached=["Tell the team"], not_tried=[PINNED], kinds_without_a_scenario=[]
            )
        }
    )
    driver = Driver(answers=[Simulated(every_case, {})])
    async for bench in bench_of(db, driver):
        view = await bench.start()
        await bench.drafted.settle()
        sim = (await bench.read(view["drafted_id"]))["simulation"]

        assert (sim["tried"], sim["passed"]) == (2, 2)
        assert sim["not_tried"] == [
            PINNED.model_dump(),
            {"block": "Tell the team", "why": "No case reached it."},
        ]
        assert not SimulationView.model_validate(sim).all_clear()


def test_only_a_run_where_every_case_passed_and_every_step_ran_is_all_clear():
    """The one rule for a practice tick or a Passed mark: every case tried and passed (#418), and
    no step practice didn't run (walk 12 Dec)."""
    passed = SimulatedCaseView(
        kind="happy_path", verdict="passed", expected="e", happened="h", note=None
    )
    untried = passed.model_copy(update={"kind": "timeout", "verdict": "not_tried"})
    done = SimulationView(
        state="done",
        started_at=None,
        case_seconds=WAIT_LIMIT_SECONDS,
        tried=1,
        passed=1,
        cases=[passed],
        not_tried=[],
        said=None,
        can_try_again=False,
    )
    step = SimulatedBlockView(block="Get top 5 stories", why="No practice system stands in.")

    assert done.all_clear()
    assert not done.model_copy(update={"not_tried": [step]}).all_clear()
    assert not done.model_copy(update={"cases": [passed, untried]}).all_clear()
    assert not done.model_copy(update={"cases": []}).all_clear()
    assert not done.model_copy(update={"state": "running"}).all_clear()


async def test_while_it_runs_the_card_says_so_with_each_case_s_limit(
    postgres: PostgresUrls, db: Database
):
    async for bench in bench_of(db, Driver(hold=asyncio.Event())):
        view = await bench.start()

        sim = view["simulation"]
        assert sim["state"] == "running"
        assert sim["started_at"] is not None
        assert sim["case_seconds"] == WAIT_LIMIT_SECONDS
        assert (sim["tried"], sim["passed"], sim["cases"]) == (0, 0, [])
        assert sim["can_try_again"] is False


async def test_a_simulation_past_its_limit_never_shows_running_and_can_be_tried_again(
    postgres: PostgresUrls, db: Database
):
    driver = Driver(hold=asyncio.Event())
    async for bench in bench_of(db, driver, limit=timedelta(0)):
        view = await bench.start()
        drafted_id = view["drafted_id"]

        alice = (await bench.read(drafted_id, "alice"))["simulation"]
        bob = (await bench.read(drafted_id, "bob"))["simulation"]

        assert (alice["state"], alice["can_try_again"]) == ("not_finished", True)
        assert (bob["state"], bob["can_try_again"]) == ("not_finished", False)
        assert alice["cases"] == []


async def test_results_belong_to_the_digest_so_a_new_revision_never_shows_an_old_result(
    bench: Bench,
):
    view = await bench.start()
    await bench.drafted.settle()
    drafted_id = view["drafted_id"]
    assert (await bench.read(drafted_id))["simulation"]["state"] == "done"
    bench.driver.hold = asyncio.Event()
    r = await bench.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        {"words": "run it on Fridays instead", "revision": view["revision"]},
    )
    assert r.status_code == 202, r.text
    async with asyncio.timeout(5):
        while len(bench.driver.versions) < 2:
            await asyncio.sleep(0.01)
    newer = await bench.read(drafted_id)

    assert newer["revision"] == view["revision"] + 1
    assert newer["simulation"]["state"] == "running"
    assert newer["simulation"]["cases"] == []
    assert len(set(await bench.digests())) == 2
    bench.driver.hold.set()
    await bench.drafted.settle()
    assert (await bench.read(drafted_id))["simulation"]["state"] == "done"


async def test_where_there_is_no_simulation_n8n_the_card_says_so_and_claims_no_result(
    postgres: PostgresUrls, db: Database
):
    async for bench in bench_of(db, None):
        view = await bench.start()
        await bench.drafted.settle()
        sim = (await bench.read(view["drafted_id"], "alice"))["simulation"]

        assert sim == {
            "state": "unavailable",
            "started_at": None,
            "case_seconds": WAIT_LIMIT_SECONDS,
            "tried": 0,
            "passed": 0,
            "cases": [],
            "not_tried": [],
            "said": None,
            "can_try_again": False,
        }
        r = await bench.again(view["drafted_id"], view["revision"])
        assert r.status_code == 409
        assert await bench.digests() == []


async def test_practice_systems_that_didn_t_answer_say_so_and_an_operator_can_try_again(
    postgres: PostgresUrls, db: Database
):
    driver = Driver(answers=[NotSimulated(DIDNT_ANSWER, again=True), SIX_FIVE])
    async for bench in bench_of(db, driver):
        view = await bench.start()
        await bench.drafted.settle()
        drafted_id = view["drafted_id"]
        sim = (await bench.read(drafted_id, "alice"))["simulation"]
        assert (sim["state"], sim["said"], sim["can_try_again"]) == (
            "not_run",
            DIDNT_ANSWER,
            True,
        )
        assert (await bench.read(drafted_id, "bob"))["simulation"]["can_try_again"] is False

        assert (await bench.again(drafted_id, view["revision"], "bob")).status_code == 403
        older = await bench.again(drafted_id, view["revision"] - 1)
        newest = {"detail": "A newer revision is below.", "revision": view["revision"]}
        assert (older.status_code, older.json()) == (409, newest)
        driver.hold = asyncio.Event()
        r = await bench.again(drafted_id, view["revision"])
        assert r.status_code == 200, r.text
        assert r.json()["simulation"]["state"] == "running"
        driver.hold.set()
        await bench.drafted.settle()

        assert (await bench.read(drafted_id))["simulation"]["state"] == "done"
        assert len(driver.versions) == 2


async def test_a_simulation_already_running_is_not_started_twice(
    postgres: PostgresUrls, db: Database
):
    driver = Driver(hold=asyncio.Event())
    async for bench in bench_of(db, driver):
        view = await bench.start()

        r = await bench.again(view["drafted_id"], view["revision"])

        assert (r.status_code, r.json()["detail"]) == (409, SIMULATING)
        assert len(driver.versions) == 1


async def test_the_running_row_is_kept_with_the_revision_so_a_poll_never_sees_it_untried(
    postgres: PostgresUrls, db: Database, monkeypatch: pytest.MonkeyPatch
):
    """The row is written in the revision's own transaction. Here the process stops right after,
    before any simulation starts: a poll still reads running, never untried."""

    async def stopped(*_: object, **__: object) -> None:
        return None

    monkeypatch.setattr(Simulations, "start", stopped)
    driver = Driver()
    async for bench in bench_of(db, driver):
        view = await bench.start()

        assert view["simulation"]["state"] == "running"
        assert (await bench.read(view["drafted_id"]))["simulation"]["state"] == "running"
        assert driver.versions == []


async def test_a_revision_never_tried_says_so_and_an_operator_can_try_it_now(
    postgres: PostgresUrls, db: Database
):
    async for bench in bench_of(db, Driver()):
        view = await bench.start()
        await bench.drafted.settle()
        drafted_id = view["drafted_id"]
        with psycopg.connect(postgres.owner, autocommit=True) as conn:
            conn.execute("DELETE FROM builder.simulations")

        alice = (await bench.read(drafted_id, "alice"))["simulation"]
        bob = (await bench.read(drafted_id, "bob"))["simulation"]

        assert (alice["state"], alice["said"], alice["can_try_again"]) == (
            "not_started",
            None,
            True,
        )
        assert (bob["state"], bob["can_try_again"]) == ("not_started", False)
        r = await bench.again(drafted_id, view["revision"])
        assert r.status_code == 200, r.text
        await bench.drafted.settle()
        assert (await bench.read(drafted_id))["simulation"]["state"] == "done"


async def test_once_shutdown_begins_no_new_simulation_starts(postgres: PostgresUrls, db: Database):
    driver = Driver()
    async for bench in bench_of(db, driver):
        bench.simulations.cancel()

        view = await bench.start()
        async with asyncio.timeout(5):
            await bench.drafted.settle()

        assert driver.versions == []
        assert (view["simulation"]["state"], view["simulation"]["can_try_again"]) == (
            "not_started",
            False,
        )
        assert (await bench.again(view["drafted_id"], view["revision"])).status_code == 409


async def test_a_try_past_its_limit_counts_as_ended_so_try_again_starts_anew(
    postgres: PostgresUrls, db: Database
):
    driver = Driver(hold=asyncio.Event(), stubborn=True)
    async for bench in bench_of(db, driver, limit=timedelta(seconds=0.2)):
        view = await bench.start()
        drafted_id = view["drafted_id"]
        await asyncio.sleep(0.3)
        assert (await bench.read(drafted_id, "alice"))["simulation"]["state"] == "not_finished"

        r = await bench.again(drafted_id, view["revision"])

        assert r.status_code == 200, r.text
        assert r.json()["simulation"]["state"] == "running"
        assert len(driver.versions) == 2


async def test_simulated_runs_never_show_as_runs_or_in_the_activity_log(bench: Bench):
    view = await bench.start()
    await bench.drafted.settle()
    assert (await bench.read(view["drafted_id"]))["simulation"]["state"] == "done"

    async with bench.db.connection("orchestration") as conn:
        runs = await (await conn.execute("SELECT count(*) AS n FROM orchestration.runs")).fetchone()
    async with bench.db.connection("monitoring") as conn:
        events = await (
            await conn.execute("SELECT count(*) AS n FROM monitoring.run_events")
        ).fetchone()
    async with bench.db.connection("builder") as conn:
        kept = await (
            await conn.execute(
                "SELECT digest FROM builder.drafted_revisions WHERE drafted_id = %s"
                " AND revision = %s",
                (view["drafted_id"], view["revision"]),
            )
        ).fetchone()
    assert runs is not None and events is not None and kept is not None
    assert (runs["n"], events["n"]) == (0, 0)
    assert await bench.digests() == [kept["digest"]]


async def test_a_revision_never_tried_is_tried_as_the_workflow_it_is_set_up_as(
    bench: Bench, postgres: PostgresUrls
):
    """Set-up grades the approved revision again and keeps it as a workflow's version 1, so a
    digest that was never tried, such as one that waited for a write key, is tried then."""
    view = await bench.start()
    await bench.drafted.settle()
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM builder.simulations")
    drafted_id = view["drafted_id"]
    sent = await bench.call(
        "carol",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/deploy",
        {"revision": view["revision"]},
    )
    assert sent.status_code == 200, sent.text
    approval_id = sent.json()["approval"]["approval_id"]
    page = (await bench.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    decided = await bench.call(
        "bob",
        "POST",
        f"/api/v1/deploy-approvals/{approval_id}/decisions",
        {"verdict": "approve", "digest": page["digest"]},
    )
    assert decided.status_code == 201, decided.text

    await bench.approvals.work_once()
    await bench.deploys.work_once()

    assert (await bench.read(drafted_id))["state"] == "deploying"
    assert await bench.digests() == [page["digest"]]
    await bench.drafted.settle()
    assert len(bench.driver.versions) == 2


async def test_walk8_the_approver_s_page_shows_the_cases_and_the_ask_step_the_card_showed(
    bench: Bench,
):
    """Carol's card shows the practice cases, so the deploy approval page shows Bob the same
    ones, with their results and how many Approvers the Ask an Approver step asks."""
    view = await bench.start()
    await bench.drafted.settle()
    card = await bench.read(view["drafted_id"], "carol")
    sent = await bench.call(
        "carol",
        "POST",
        f"/api/v1/drafted-workflows/{view['drafted_id']}/deploy",
        {"revision": view["revision"]},
    )
    assert sent.status_code == 200, sent.text
    approval_id = sent.json()["approval"]["approval_id"]

    page = (await bench.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()

    assert page["simulation"] == {**card["simulation"], "can_try_again": False}
    assert (page["simulation"]["state"], page["simulation"]["tried"]) == ("done", 6)
    assert [c["verdict"] for c in page["simulation"]["cases"]].count("failed") == 1
    assert page["approvers"] == 1


async def test_i6_an_operator_tries_a_finished_draft_again_on_practice_systems(bench: Bench):
    """I6 (ADR 0061, amended 9 Dec 2026): Test run on a drafted workflow's draft tries its
    newest revision on practice systems again once its try finished. An Approver can't."""
    view = await bench.start()
    await bench.drafted.settle()
    drafted_id = view["drafted_id"]

    alice = (await bench.read(drafted_id, "alice"))["simulation"]
    bob = (await bench.read(drafted_id, "bob"))["simulation"]
    assert (alice["state"], alice["can_try_again"]) == ("done", True)
    assert bob["can_try_again"] is False
    assert (await bench.again(drafted_id, view["revision"], "bob")).status_code == 403

    bench.driver.hold = asyncio.Event()
    r = await bench.again(drafted_id, view["revision"])
    assert r.status_code == 200, r.text
    assert r.json()["simulation"]["state"] == "running"
    second = await bench.again(drafted_id, view["revision"])
    assert (second.status_code, second.json()["detail"]) == (409, SIMULATING)
    bench.driver.hold.set()
    await bench.drafted.settle()

    assert (await bench.read(drafted_id))["simulation"]["state"] == "done"
    assert len(bench.driver.versions) == 2, "the same revision, tried again"
    assert (await bench.read(drafted_id))["state"] == "draft"


async def test_safety_i6_a_drafted_workflow_s_practice_result_stays_while_its_deploy_goes(
    bench: Bench,
):
    """Nobody changes the practice result while an Approver decides on it, and once its deploy's
    test run failed, that version's Test run is the one in the platform's n8n (ADR 0061, amended
    9 Dec 2026)."""
    view = await bench.start()
    await bench.drafted.settle()
    drafted_id, revision = view["drafted_id"], view["revision"]
    path = f"/api/v1/drafted-workflows/{drafted_id}/deploy"
    sent = await bench.call("carol", "POST", path, {"revision": revision})
    assert sent.status_code == 200, sent.text
    approval_id = sent.json()["approval"]["approval_id"]

    assert (await bench.read(drafted_id, "alice"))["simulation"]["can_try_again"] is False
    refused = await bench.again(drafted_id, revision)
    assert (refused.status_code, refused.json()["detail"]) == (409, ON_ITS_WAY)

    bench.trials.answer = Stop(TEST_FAILED)
    page = (await bench.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    yes = {"verdict": "approve", "digest": page["digest"]}
    decided = f"/api/v1/deploy-approvals/{approval_id}/decisions"
    assert (await bench.call("bob", "POST", decided, yes)).status_code == 201
    for _ in range(6):
        await bench.approvals.work_once()
        await bench.deploys.work_once()

    after = await bench.read(drafted_id, "alice")
    assert (after["state"], after["deploy"]["state"]) == ("draft", "test_failed")
    assert after["simulation"]["can_try_again"] is False
    refused = await bench.again(drafted_id, revision)
    assert (refused.status_code, refused.json()["detail"]) == (409, TESTED_SINCE)
    assert len(bench.driver.versions) == 1, "never tried again"


async def test_a_read_never_tries_an_outdated_result_again_while_its_deploy_keeps_it(
    bench: Bench,
):
    """Safety review of 111d7a669: a draft's first read tried an outdated result again even
    while its deploy was on its way, or after that deploy's test run failed, which Test run
    never does (ADR 0061). It also marked the result regraded, which releases a refinement
    that kept nothing. Nothing is tried, and nothing is marked, while the deploy keeps it."""
    view = await bench.start()
    await bench.drafted.settle()
    drafted_id, revision = view["drafted_id"], view["revision"]
    [digest] = await bench.digests()
    path = f"/api/v1/drafted-workflows/{drafted_id}/deploy"
    sent = await bench.call("carol", "POST", path, {"revision": revision})
    assert sent.status_code == 200, sent.text
    approval_id = sent.json()["approval"]["approval_id"]

    await graded_before(bench.db, digest)
    assert (await bench.read(drafted_id, "alice"))["simulation"]["state"] != "running"
    await bench.drafted.settle()
    assert len(bench.driver.versions) == 1, "not tried while on its way"
    async with bench.db.connection("builder") as conn:
        assert await regraded_at(conn, digest) is None

    bench.trials.answer = Stop(TEST_FAILED)
    page = (await bench.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    yes = {"verdict": "approve", "digest": page["digest"]}
    decided = f"/api/v1/deploy-approvals/{approval_id}/decisions"
    assert (await bench.call("bob", "POST", decided, yes)).status_code == 201
    for _ in range(6):
        await bench.approvals.work_once()
        await bench.deploys.work_once()
    await bench.drafted.settle()
    tried = len(bench.driver.versions)
    async with bench.db.connection("builder") as conn:
        marked = await regraded_at(conn, digest)

    await graded_before(bench.db, digest)
    after = await bench.read(drafted_id, "alice")
    assert after["deploy"]["state"] == "test_failed"
    assert after["simulation"]["state"] != "running"
    await bench.drafted.settle()
    assert len(bench.driver.versions) == tried, "not tried once its deploy's test run failed"
    async with bench.db.connection("builder") as conn:
        assert await regraded_at(conn, digest) == marked


async def test_a_case_that_turned_away_from_the_yes_keeps_the_block_a_refinement_starts_from(
    postgres: PostgresUrls, db: Database
):
    """Walk of 12 Dec 2026: Normal run ran to the end past “Newer?”, so nothing stopped it. The
    Check keeps “Newer?” as where it failed, so Fix it for me and Refine it can change it."""
    turned = case("happy_path", "failed").model_copy(update={"turned_at": "Newer?"})
    driver = Driver(answers=[simulated(turned, case("nothing_new", "passed"))])
    simulations, digest = await practised(db, driver, Cards(), WITH_NO_AGENT)
    gaps = await simulations.gaps(digest)
    assert [dict(c) for c in gaps.failed] == [
        {"kind": "happy_path", "step": "Newer?", "why": "finished"}
    ]
