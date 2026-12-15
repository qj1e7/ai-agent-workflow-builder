"""A workflow the Planner builds from our blocks is tried on practice systems too (ADR 0054,
section 1). Each version is tried once, by its digest, where the safety checker grades it: Set
up, a new schedule, a roll back. A change made in n8n is never kept as a version, so it is never
tried. Its Check shows the same result a drafted
workflow's card shows, and reading it never starts a try. A simulation is not a run, a pass
turns nothing on, and only an Operator can try it again."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import psycopg
import pytest

from platform_api.builder.moves import Restored
from platform_api.builder.simulations import (
    NO_SIMULATION,
    ON_ITS_WAY,
    SIMULATING,
    TESTED_SINCE,
    DraftVersion,
    Simulations,
)
from platform_api.builder.use_case_simulations import UseCaseSimulations
from platform_api.builder.watchlist import MovedToN8n
from platform_api.db import Database
from platform_api.orchestration.scenario_grades import WAIT_LIMIT_SECONDS
from platform_api.orchestration.simulation_driver import DIDNT_ANSWER, NotSimulated
from platform_api.orchestration.version_digest import workflow_digest
from tests.conftest import PostgresUrls
from tests.fake_n8n import FakeN8n
from tests.support import BOB
from tests.test_builder_lifecycle import Lab
from tests.test_drafted_simulations import SIX_FIVE, Driver
from tests.test_n8n_builder import BODY, N8nLab, lab
from tests.test_n8n_lifecycle import made, version_row
from tests.test_n8n_versions import (
    DAVE,
    DAVE_IN_N8N,
    Requests,
    at_seven_thirty,
    kept_as_published_in_n8n,
    on_n8n,
    without_yes,
)
from tests.test_use_case_moves import lose_n8n, moving

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

PATH = "/api/v1/use-cases/{use_case_id}/simulation"
CHANGED = "It changed since you opened it. Open it again."


@dataclass
class Tried:
    own: N8nLab
    simulations: Simulations
    driver: Driver

    async def check(self, use_case_id: str, user: str = "alice") -> dict[str, Any]:
        r = await self.own.lab.call(
            user, "GET", f"/api/v1/use-cases/{use_case_id}/simulation", template=PATH
        )
        assert r.status_code == 200, r.text
        return r.json()

    async def again(self, use_case_id: str, version: int, user: str = "alice") -> httpx.Response:
        return await self.own.lab.call(
            user,
            "POST",
            f"/api/v1/use-cases/{use_case_id}/simulation",
            {"version": version},
            template=PATH,
        )

    async def digests(self) -> list[str]:
        return await digests_in(self.own.lab.h.db)

    async def digest_of(self, use_case_id: str, version: int) -> str:
        return workflow_digest((await version_row(self.own, use_case_id, version))["document"])

    async def sent(self, count: int) -> None:
        """Waits until the driver has been sent this many versions."""
        async with asyncio.timeout(5):
            while len(self.driver.versions) < count:
                await asyncio.sleep(0.01)

    async def sweep(self) -> int:
        sweep = self.own.lab.builder.sweep
        assert sweep is not None
        return len(await sweep.sweep())


async def digests_in(db: Database) -> list[str]:
    async with db.connection("builder") as conn:
        rows = await (
            await conn.execute("SELECT digest FROM builder.simulations ORDER BY started_at")
        ).fetchall()
    return [str(r["digest"]) for r in rows]


async def tried_of(lab: Lab, driver: Driver | None) -> AsyncIterator[Tried]:
    n8n = FakeN8n()
    simulations = Simulations(lab.h.db, driver)
    checks = UseCaseSimulations(lab.h.db, simulations)
    on_n8n(lab, n8n, Requests(n8n), simulations=checks)
    lab.app.state.use_case_simulations = checks
    yield Tried(N8nLab(lab, n8n), simulations, driver or Driver())
    if driver is not None and driver.hold is not None:
        driver.hold.set()
    await simulations.settle()


@pytest.fixture
async def tried(lab: Lab) -> AsyncIterator[Tried]:
    async for made_ in tried_of(lab, Driver()):
        yield made_


async def test_set_up_starts_the_try_of_the_version_the_safety_checker_graded(tried: Tried):
    tried.driver.hold = asyncio.Event()

    use_case_id, _ = await made(tried.own)

    assert await tried.digests() == [await tried.digest_of(use_case_id, 1)], "kept with it"
    await tried.sent(1)
    first = await tried.check(use_case_id)
    assert (first["use_case_id"], first["version"]) == (use_case_id, 1)
    sim = first["simulation"]
    assert (sim["state"], sim["case_seconds"], sim["cases"]) == ("running", WAIT_LIMIT_SECONDS, [])
    assert sim["can_try_again"] is False
    tried.driver.hold.set()
    await tried.simulations.settle()

    done = (await tried.check(use_case_id))["simulation"]
    assert (done["state"], done["tried"], done["passed"]) == ("done", 6, 5)
    [version] = tried.driver.versions
    assert set(version) == {"name", "nodes", "connections", "settings"}
    assert version["name"] == BODY["name"]


async def test_reading_the_check_never_starts_a_try(tried: Tried, postgres: PostgresUrls):
    use_case_id, _ = await made(tried.own)
    await tried.simulations.settle()
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM builder.simulations")

    alice = (await tried.check(use_case_id, "alice"))["simulation"]
    bob = (await tried.check(use_case_id, "bob"))["simulation"]

    assert (alice["state"], alice["can_try_again"]) == ("not_started", True)
    assert (bob["state"], bob["can_try_again"]) == ("not_started", False)
    assert await tried.digests() == []
    assert len(tried.driver.versions) == 1, "only Set up's try"
    # Held, so the try is still running when the answer is read, however fast CI is.
    tried.driver.hold = asyncio.Event()
    r = await tried.again(use_case_id, 1)
    assert r.status_code == 200, r.text
    assert r.json()["simulation"]["state"] == "running"
    tried.driver.hold.set()
    await tried.simulations.settle()


async def test_a_new_schedule_of_a_draft_is_graded_again_and_tried_by_its_new_digest(
    tried: Tried,
):
    use_case_id, _ = await made(tried.own)
    await tried.simulations.settle()
    assert (await tried.check(use_case_id))["simulation"]["state"] == "done"
    tried.driver.hold = asyncio.Event()

    saved = await tried.own.lab.call(
        "alice",
        "PUT",
        f"/api/v1/use-cases/{use_case_id}/schedule",
        {"day": "friday", "at": "17:30", "expected_version": 1},
    )

    assert saved.status_code == 200, saved.text
    assert len(set(await tried.digests())) == 2
    await tried.sent(2)
    newer = (await tried.check(use_case_id))["simulation"]
    assert (newer["state"], newer["cases"]) == ("running", []), "never the older result"


async def test_a_new_schedule_of_a_workflow_that_is_on_tries_its_new_version(tried: Tried):
    use_case_id, _ = await made(tried.own, on=True)
    await tried.simulations.settle()

    saved = await tried.own.lab.call(
        "carol",
        "PUT",
        f"/api/v1/use-cases/{use_case_id}/schedule",
        {"day": "monday", "at": "09:00", "expected_version": 1},
    )

    assert saved.status_code == 200, saved.text
    assert await tried.digests() == [
        await tried.digest_of(use_case_id, 1),
        await tried.digest_of(use_case_id, 2),
    ]
    await tried.simulations.settle()
    assert (await tried.check(use_case_id))["version"] == 2
    assert len(tried.driver.versions) == 2


@pytest.mark.parametrize(
    "change",
    [at_seven_thirty, without_yes, lambda w: w["settings"].update(saveDataErrorExecution="all")],
)
async def test_a_workflow_changed_outside_the_platform_is_never_tried(tried: Tried, change: Any):
    """The change made in n8n is never kept as a version, so there is nothing new to try."""
    use_case_id, workflow_id = await made(tried.own, on=True)
    await tried.simulations.settle()
    tried.own.n8n.publish_as(workflow_id, DAVE_IN_N8N, change)

    assert await tried.sweep() == 1

    view = await tried.own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")
    assert (view.json()["version"], view.json()["state"]) == (1, "changed_outside")
    assert await tried.digests() == [await tried.digest_of(use_case_id, 1)]
    await tried.simulations.settle()
    assert len(tried.driver.versions) == 1


async def test_a_move_to_n8n_tries_the_version_it_lays_out(lab: Lab, postgres: PostgresUrls):
    driver = Driver()
    simulations = Simulations(lab.h.db, driver)
    m = moving(lab, postgres.owner, UseCaseSimulations(lab.h.db, simulations))
    use_case_id = await m.shared()
    assert (driver.versions, await digests_in(lab.h.db)) == ([], []), "nothing to try yet"

    moved = await m.moves.move(use_case_id)

    assert isinstance(moved, MovedToN8n)
    document = (await m.version(use_case_id, moved.version))["document"]
    assert await digests_in(lab.h.db) == [workflow_digest(document)]
    await simulations.settle()
    assert len(driver.versions) == 1


async def test_a_restore_tries_the_version_it_puts_back(lab: Lab, postgres: PostgresUrls):
    driver = Driver()
    simulations = Simulations(lab.h.db, driver)
    m = moving(lab, postgres.owner, UseCaseSimulations(lab.h.db, simulations))
    use_case_id = await m.shared()
    moved = await m.moves.move(use_case_id)
    assert isinstance(moved, MovedToN8n)
    await simulations.settle()
    await lose_n8n(m)

    [restored] = await m.moves.restore_if_asked()

    assert isinstance(restored, Restored)
    document = (await m.version(use_case_id, moved.version))["document"]
    tried = await digests_in(lab.h.db)
    assert (len(tried), tried[-1]) == (2, workflow_digest(document)), "a new error workflow"
    await simulations.settle()
    assert len(driver.versions) == 2


async def test_putting_an_earlier_version_back_shows_its_result_and_tries_nothing_again(
    tried: Tried,
):
    """Version 2 was published in n8n and kept before the drift check, so it was never tried."""
    use_case_id, workflow_id = await made(tried.own, on=True)
    known = await tried.own.lab.builder.facts.known()
    db = tried.own.lab.h.db
    await kept_as_published_in_n8n(
        db, tried.own.n8n, known, use_case_id, workflow_id, at_seven_thirty, DAVE_IN_N8N, DAVE
    )
    await tried.simulations.settle()

    back = await tried.own.lab.call(
        "carol",
        "POST",
        f"/api/v1/use-cases/{use_case_id}/versions/1/rollback",
        {"via": "page", "in_use": 2},
    )

    assert back.status_code == 200, back.text
    assert len(await tried.digests()) == 1, "one try for each digest"
    check = await tried.check(use_case_id)
    assert (check["version"], check["simulation"]["state"]) == (3, "done")
    assert len(tried.driver.versions) == 1


async def test_a_pass_turns_nothing_on_and_is_never_a_run_or_in_the_activity_log(tried: Tried):
    use_case_id, _ = await made(tried.own)
    await tried.simulations.settle()
    assert (await tried.check(use_case_id))["simulation"]["state"] == "done"

    view = await tried.own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")
    assert view.json()["state"] == "draft", "a pass never turns it on"
    db = tried.own.lab.h.db
    async with db.connection("orchestration") as conn:
        runs = await (await conn.execute("SELECT count(*) AS n FROM orchestration.runs")).fetchone()
    async with db.connection("monitoring") as conn:
        events = await (
            await conn.execute("SELECT count(*) AS n FROM monitoring.run_events")
        ).fetchone()
    assert runs is not None and events is not None
    assert (runs["n"], events["n"]) == (0, 0)


async def test_only_an_operator_can_try_it_again_once_practice_systems_didn_t_answer(lab: Lab):
    driver = Driver(answers=[NotSimulated(DIDNT_ANSWER, again=True), SIX_FIVE])
    async for tried in tried_of(lab, driver):
        use_case_id, _ = await made(tried.own)
        await tried.simulations.settle()

        alice = (await tried.check(use_case_id, "alice"))["simulation"]
        bob = (await tried.check(use_case_id, "bob"))["simulation"]
        assert (alice["state"], alice["said"], alice["can_try_again"]) == (
            "not_run",
            DIDNT_ANSWER,
            True,
        )
        assert bob["can_try_again"] is False

        assert (await tried.again(use_case_id, 1, "bob")).status_code == 403
        stale = await tried.again(use_case_id, 2)
        assert (stale.status_code, stale.json()["detail"]) == (409, CHANGED)
        driver.hold = asyncio.Event()
        r = await tried.again(use_case_id, 1)
        assert r.status_code == 200, r.text
        assert r.json()["simulation"]["state"] == "running"
        running = await tried.again(use_case_id, 1)
        assert (running.status_code, running.json()["detail"]) == (409, SIMULATING)
        driver.hold.set()
        await tried.simulations.settle()

        assert (await tried.check(use_case_id))["simulation"]["state"] == "done"
        assert len(driver.versions) == 2


async def test_where_there_is_no_simulation_n8n_the_check_says_so_and_claims_no_result(lab: Lab):
    async for tried in tried_of(lab, None):
        use_case_id, _ = await made(tried.own)

        sim = (await tried.check(use_case_id))["simulation"]

        assert (sim["state"], sim["started_at"], sim["can_try_again"]) == (
            "unavailable",
            None,
            False,
        )
        refused = await tried.again(use_case_id, 1)
        assert (refused.status_code, refused.json()["detail"]) == (409, NO_SIMULATION)
        assert await tried.digests() == []


async def test_once_shutdown_begins_no_new_try_starts(tried: Tried):
    tried.simulations.cancel()

    use_case_id, _ = await made(tried.own)

    sim = (await tried.check(use_case_id))["simulation"]
    assert (sim["state"], sim["can_try_again"]) == ("not_started", False)
    assert (tried.driver.versions, await tried.digests()) == ([], [])


async def test_a_workflow_with_no_n8n_workflow_of_its_own_has_nothing_to_try(lab: Lab):
    driver = Driver()
    simulations = Simulations(lab.h.db, driver)
    lab.app.state.use_case_simulations = UseCaseSimulations(lab.h.db, simulations)
    created = await lab.call("alice", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]

    r = await lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/simulation")

    assert r.status_code == 200, r.text
    assert r.json()["simulation"] is None
    assert driver.versions == []
    nothing = await lab.call(
        "alice", "POST", f"/api/v1/use-cases/{use_case_id}/simulation", {"version": 1}
    )
    assert nothing.status_code == 409


async def test_an_unknown_or_deleted_workflow_has_no_check(tried: Tried):
    unknown = await tried.own.lab.call("alice", "GET", "/api/v1/use-cases/uc_nope/simulation")
    assert unknown.status_code == 404
    use_case_id, _ = await made(tried.own)
    assert (await tried.own.lab.move("alice", "delete", use_case_id)).status_code == 200

    gone = await tried.own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/simulation")

    assert gone.status_code == 404


async def test_i2_a_layout_s_approval_page_shows_the_practice_result_the_operator_saw(
    tried: Tried,
):
    """I2: the Approver's page ticks the practice check for a Planner layout too, from the try
    of the exact version pressed, as a drafted workflow's page does. It never offers to try
    again there."""
    use_case_id = (await tried.own.create()).json()["use_case_id"]
    await tried.simulations.settle()
    await tried.own.planner.control.always_ask(BOB)

    pressed = await tried.own.planner.press(use_case_id)
    assert pressed.status_code == 200, pressed.text
    approval_id = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    page = await tried.own.lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")

    assert page.status_code == 200, page.text
    shown = page.json()["simulation"]
    assert (shown["state"], shown["tried"], shown["passed"]) == ("done", 6, 5)
    assert shown["can_try_again"] is False


async def test_i6_an_operator_tries_a_draft_again_on_practice_systems_after_its_try_finished(
    tried: Tried,
):
    """I6 (team lead, 8 Dec; ADR 0061, amended 9 Dec 2026): Test run on every draft before
    Deploy to live. On a draft no deploy has moved, it tries the draft's version on practice
    systems again, in the sandbox n8n only. It writes no deploy record, starts no run and leaves
    the draft a draft. An Approver can't, and a second press while it goes starts nothing."""
    use_case_id = await fresh(tried)
    await tried.simulations.settle()
    calls_before = len(tried.own.n8n.calls)
    before = await _deploys_and_runs(tried)

    done = (await tried.check(use_case_id))["simulation"]
    assert (done["state"], done["can_try_again"]) == ("done", True)
    assert (await tried.check(use_case_id, "bob"))["simulation"]["can_try_again"] is False
    assert (await tried.again(use_case_id, 1, "bob")).status_code == 403

    tried.driver.hold = asyncio.Event()
    r = await tried.again(use_case_id, 1)
    assert r.status_code == 200, r.text
    assert r.json()["simulation"]["state"] == "running"
    running = await tried.again(use_case_id, 1)
    assert (running.status_code, running.json()["detail"]) == (409, SIMULATING)
    tried.driver.hold.set()
    await tried.simulations.settle()

    assert (await tried.check(use_case_id))["simulation"]["state"] == "done"
    assert len(tried.driver.versions) == 2, "the same version, tried again in the sandbox n8n"
    assert len(tried.own.n8n.calls) == calls_before, "the platform's n8n is never called"
    view = await tried.own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")
    assert view.json()["state"] == "draft"
    assert await _deploys_and_runs(tried) == before, "no deploy record and no run"


async def fresh(tried: Tried) -> str:
    """A draft the Planner laid out that no deploy has moved."""
    created = await tried.own.create()
    assert created.status_code == 201, created.text
    return created.json()["use_case_id"]


async def _deploys_and_runs(tried: Tried) -> tuple[int, int]:
    db = tried.own.lab.h.db
    async with db.connection("builder") as conn:
        deploys = await (await conn.execute("SELECT count(*) AS n FROM builder.deploys")).fetchone()
    async with db.connection("orchestration") as conn:
        runs = await (await conn.execute("SELECT count(*) AS n FROM orchestration.runs")).fetchone()
    assert deploys is not None and runs is not None
    return deploys["n"], runs["n"]


async def test_i6_a_workflow_that_is_on_is_not_tried_again_once_its_try_finished(tried: Tried):
    """Test run on practice systems is for a draft. A workflow that is on keeps its result."""
    use_case_id, _ = await made(tried.own, on=True)
    await tried.simulations.settle()

    assert (await tried.check(use_case_id))["simulation"]["can_try_again"] is False
    refused = await tried.again(use_case_id, 1)
    assert refused.status_code == 409


async def test_safety_i6_the_practice_result_stays_while_a_deploy_of_the_draft_goes(
    tried: Tried,
):
    """The Approver decides beside the practice result, so nobody replaces or blanks it while a
    deploy of the draft waits for a yes, is approved or is tested (the safety review of I6). The
    start checks again by itself, for a deploy pressed since the page was read."""
    use_case_id = await fresh(tried)
    await tried.simulations.settle()
    shown = (await tried.check(use_case_id))["simulation"]
    assert shown["can_try_again"] is True
    planner = tried.own.planner
    await planner.control.always_ask(BOB)

    async def stays() -> None:
        assert (await tried.check(use_case_id))["simulation"] == {**shown, "can_try_again": False}
        refused = await tried.again(use_case_id, 1)
        assert (refused.status_code, refused.json()["detail"]) == (409, ON_ITS_WAY)
        document = (await version_row(tried.own, use_case_id, 1))["document"]
        draft = DraftVersion(use_case_id, document)
        assert not await tried.simulations.again(workflow_digest(document), document, draft)
        assert len(tried.driver.versions) == 1, "never tried again"

    assert (await planner.press(use_case_id)).status_code == 200
    link = (await planner.read(use_case_id))["approval_link"]
    await stays()
    assert (await planner.approve(link.rsplit("/", 1)[1])).status_code == 201
    await stays()
    planner.runs.passes = False
    await planner.work()
    deploy = await planner.deploys.latest(use_case_id)
    assert deploy is not None and deploy.state == "moved"
    await stays()


async def test_i6_a_declined_draft_may_be_tried_again(tried: Tried):
    use_case_id = await fresh(tried)
    await tried.simulations.settle()
    planner = tried.own.planner
    await planner.control.always_ask(BOB)
    assert (await planner.press(use_case_id)).status_code == 200
    approval_id = (await planner.read(use_case_id))["approval_link"].rsplit("/", 1)[1]
    page = await tried.own.lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")
    declined = await tried.own.lab.call(
        "bob",
        "POST",
        f"/api/v1/deploy-approvals/{approval_id}/decisions",
        {"verdict": "decline", "digest": page.json()["digest"], "reason": "Not needed"},
    )
    assert declined.status_code == 201, declined.text
    await planner.work()

    assert (await tried.check(use_case_id))["simulation"]["can_try_again"] is True
    assert (await tried.again(use_case_id, 1)).status_code == 200


async def test_i6_a_version_whose_deploy_s_test_run_failed_keeps_only_the_platform_s_test_run(
    tried: Tried,
):
    """One Test run for one draft (ADR 0061, amended 9 Dec 2026): the version whose deploy's test
    run failed is test-run in the platform's n8n, never on practice systems too. A new version of
    the draft, as a time saved on it makes, is a fresh one again."""
    use_case_id = await fresh(tried)
    await tried.simulations.settle()
    planner = tried.own.planner
    await planner.approval_off()
    planner.runs.fails = True
    assert (await planner.press(use_case_id)).status_code == 200
    await planner.work()

    page = (await tried.own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (page["state"], page["test_run_refused"]) == ("draft", None)
    assert (await tried.check(use_case_id))["simulation"]["can_try_again"] is False
    refused = await tried.again(use_case_id, 1)
    assert (refused.status_code, refused.json()["detail"]) == (409, TESTED_SINCE)

    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    time = {"day": "every_day", "at": "06:45", "expected_version": page["version"]}
    saved = await tried.own.lab.call("alice", "PUT", path, time)
    assert saved.status_code == 200, saved.text
    await tried.simulations.settle()
    page = (await tried.own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert page["state"] == "draft" and page["test_run_refused"] is not None
    assert (await tried.check(use_case_id))["simulation"]["can_try_again"] is True
