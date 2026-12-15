"""Checks before deploy gain a line for each write (ADR 0067, section 7). Deploy to live waits
while a write no longer fits, and an Approver's yes is refused with the same words. Each deploy
record keeps its write lines, and an older record gets them from its version the first time
they are needed.

The lines are asked of the practice Jira through the live check, as the platform wires it. A
test fails when the check is asked while a database connection is held (#495)."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import replace
from datetime import timedelta
from typing import Any

import httpx
import psycopg
import pytest

from platform_api.builder.deploys import Deploy
from platform_api.db import Database
from platform_api.key_places import LiveWrites
from platform_api.migrations import downgrade, upgrade
from platform_api.orchestration.dispatch import PRACTICE
from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter
from platform_api.orchestration.live_checks import JiraAccount, Limits, LiveChecks
from platform_api.practice_jira import PRACTICE_EMAIL, practice_token
from platform_api.shared import ApprovalId
from tests.conftest import PostgresUrls, truncate_all
from tests.held_connections import AskedFree, tracked
from tests.practice import BASE, SIGNING_KEY, PracticeKit, no_wait
from tests.support import approval_off
from tests.test_checks_before_deploy import PlacesLab, places_lab, places_lab_on, ready
from tests.test_deploys import given_up
from tests.test_live_checks import FAST, Through

pytestmark = pytest.mark.anyio

__all__ = ["places_lab"]

NEEDS = "Jira project MOCK now needs Component/s on new tickets."
FITS = "New tickets in Jira project MOCK fit"


def asked_of(
    lab: PlacesLab,
    kit: PracticeKit,
    jira: JiraRestAdapter | None = None,
    limits: Limits = FAST,
) -> AskedFree:
    """The live check as wiring builds it, asked of the practice Jira as the writer."""

    async def no_system_key() -> JiraAccount | None:
        return None

    writer = JiraAccount(PRACTICE, kit.jira if jira is None else jira)
    live = LiveChecks(lab.lab.db, writer, no_system_key, None, limits=limits, sleep=no_wait)
    asked = AskedFree(LiveWrites(live, "Task"))
    lab.places.writes = asked
    return asked


def written(view: dict[str, Any]) -> list[tuple[str, str]]:
    return [(c["state"], c["words"]) for c in view["checks"] if c["system"] == "Jira"]


async def test_migration_0064_adds_the_write_lines_of_a_deploy_and_takes_them_away(
    postgres: PostgresUrls,
):
    column = (
        "SELECT data_type FROM information_schema.columns WHERE table_schema = 'builder'"
        " AND table_name = 'deploys' AND column_name = 'live_lines'"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            assert conn.execute(column).fetchone() == ("jsonb",)
            downgrade("builder", postgres.owner, "0063")
            assert conn.execute(column).fetchone() is None
        finally:
            upgrade("builder", postgres.owner)
        assert conn.execute(column).fetchone() == ("jsonb",)


async def test_adr_test_8_a_deploy_whose_write_no_longer_fits_waits_and_names_the_field(
    places_lab: PlacesLab,
):
    lab = places_lab.lab
    kit = PracticeKit(lab.db)
    kit.store.require_field("MOCK", "Task", "components")
    asked = asked_of(places_lab, kit)

    with tracked():
        view = await ready(lab)
        refused = await lab.deploy(view["drafted_id"], view["revision"])

    assert written(view)[-1] == ("doesnt_fit", NEEDS)
    assert "Component/s" in NEEDS
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, "Fix 1 check first")
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")
    assert await lab.approvals.latest(view["drafted_id"]) is None, "no Approver is asked"
    assert asked.asked, "the press asked the live check"


async def test_a_write_that_fits_passes_its_line(places_lab: PlacesLab):
    lab = places_lab.lab
    asked_of(places_lab, PracticeKit(lab.db))

    with tracked():
        view = await ready(lab)

    assert written(view)[-1] == ("passed", FITS)
    assert (view["can_deploy"], view["why_not_deploy"]) == (True, None)


async def test_an_approver_s_yes_is_refused_while_a_write_doesn_t_fit_and_says_nothing_was_approved(
    places_lab: PlacesLab,
):
    """The team lead's decision for ADR 0067, section 7: a yes would put live a version whose
    first run the live check would stop, so it is refused, and the request stays open."""
    lab = places_lab.lab
    kit = PracticeKit(lab.db)
    asked = asked_of(places_lab, kit)
    view = await ready(lab)
    pressed = await lab.deploy(view["drafted_id"], view["revision"])
    assert pressed.status_code == 200, pressed.text
    approval_id = pressed.json()["approval"]["approval_id"]

    kit.store.require_field("MOCK", "Task", "components")
    with tracked():
        refused = await lab.approve(approval_id)

    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        f"{NEEDS} Nothing was approved, and the request stays open.",
    )
    page = await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")
    assert page.json()["you_can_decide"] is True, "the request stays open"
    assert asked.asked[-1] == [lab_line(kit)], "the yes asked about the press's own line"

    kit.store.require_field("MOCK", "Task", "components", default=True)
    assert (await lab.approve(approval_id)).status_code == 201


async def test_a_press_with_approval_off_while_a_request_waits_runs_the_write_lines(
    places_lab: PlacesLab,
):
    """The press that replaces the Approver's yes. An Operator pressed and the write fit. While
    the request waited, longer than a Fits reading is kept, Jira project MOCK began to need
    Component/s, and an Approver turned approval off. Pressing again would withdraw the request
    and go (`ends_at_a_press`), so it runs the checks a first press runs, and waits."""
    lab = places_lab.lab
    kit = PracticeKit(lab.db)
    asked = asked_of(places_lab, kit, limits=replace(FAST, reuse=timedelta(0)))
    view = await ready(lab)
    pressed = await lab.deploy(view["drafted_id"], view["revision"])
    assert pressed.status_code == 200, pressed.text
    approval_id = pressed.json()["approval"]["approval_id"]
    kit.store.require_field("MOCK", "Task", "components")
    assert lab.control is not None
    await approval_off(lab.control)

    with tracked():
        waiting = await lab.mine(view["drafted_id"])
        refused = await lab.deploy(view["drafted_id"], view["revision"])

    assert written(waiting)[-1] == ("doesnt_fit", NEEDS)
    assert (waiting["state"], waiting["can_deploy"], waiting["why_not_deploy"]) == (
        "waiting",
        False,
        "Fix 1 check first",
    )
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")
    assert (await deploy_of(places_lab, approval_id)).state == "waiting", "the request stays"
    assert asked.asked[-1] == [lab_line(kit)]

    kit.store.require_field("MOCK", "Task", "components", default=True)
    went = await lab.deploy(view["drafted_id"], view["revision"])
    assert went.status_code == 200, went.text
    assert (await deploy_of(places_lab, approval_id)).state == "withdrawn"


async def test_a_press_that_tries_a_stuck_deploy_again_runs_the_write_lines(
    places_lab: PlacesLab,
):
    """A press tries a deploy whose step gave up again, and that can put the version live, so
    it runs the checks a first press runs."""
    lab = places_lab.lab
    kit = PracticeKit(lab.db)
    asked_of(places_lab, kit, limits=replace(FAST, reuse=timedelta(0)))
    assert lab.control is not None
    await approval_off(lab.control)
    view = await ready(lab)
    lab.n8n.down = True
    pressed = await lab.deploy(view["drafted_id"], view["revision"])
    assert pressed.status_code == 200, pressed.text
    await given_up(lab, lab.db)
    lab.n8n.down = False
    kit.store.require_field("MOCK", "Task", "components")

    with tracked():
        stuck = await lab.mine(view["drafted_id"])
        refused = await lab.deploy(view["drafted_id"], view["revision"])

    assert (stuck["state"], stuck["deploy"]["stuck"]) == ("deploying", True)
    assert written(stuck)[-1] == ("doesnt_fit", NEEDS)
    assert (stuck["can_deploy"], stuck["why_not_deploy"]) == (False, "Fix 1 check first")
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")


def lab_line(kit: PracticeKit) -> dict[str, Any]:
    """The release check's one write, as the deploy record keeps it."""
    del kit
    return {
        "kind": "jira_new_ticket",
        "system": "Jira",
        "blocks": ["Propose a ticket"],
        "asks_as": "writer",
        "project": "MOCK",
        "issue_type": "Task",
        "by": "name",
        "sends": ["issuetype", "labels", "project", "summary"],
        "maybe": [],
        "not_checked": [],
    }


async def deploy_of(lab: PlacesLab, approval_id: str) -> Deploy:
    deploys = lab.lab.deploys
    assert deploys is not None
    deploy = await deploys.of_approval(ApprovalId(approval_id))
    assert deploy is not None
    return deploy


async def test_a_deploy_keeps_its_write_lines_and_an_older_one_gets_them_on_first_need(
    places_lab: PlacesLab,
):
    lab = places_lab.lab
    kit = PracticeKit(lab.db)
    asked_of(places_lab, kit)
    view = await ready(lab)
    pressed = await lab.deploy(view["drafted_id"], view["revision"])
    approval_id = pressed.json()["approval"]["approval_id"]

    kept = await deploy_of(places_lab, approval_id)
    assert kept.live_lines == (lab_line(kit),)

    async with lab.db.connection("builder") as conn:
        await conn.execute(
            "UPDATE builder.deploys SET live_lines = NULL WHERE deploy_id = %s", (kept.deploy_id,)
        )
    older = await deploy_of(places_lab, approval_id)
    assert older.live_lines is None, "a deploy pressed before this release"

    deploys = lab.deploys
    assert deploys is not None
    assert await deploys.live_lines(older) == (lab_line(kit),)
    assert (await deploy_of(places_lab, approval_id)).live_lines == (lab_line(kit),), "kept"


class Held(httpx.AsyncBaseTransport):
    """The practice Jira, which answers only once the test lets it."""

    def __init__(self, kit: PracticeKit) -> None:
        self.through = Through(kit)
        self.asked = asyncio.Event()
        self.answer = asyncio.Event()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.asked.set()
        await self.answer.wait()
        return await self.through.handle_async_request(request)


POOL = 3
"""Setting a draft up and pressing take up to three connections at once, nested under the
workflow's lock (#495, which #502 fixes)."""


@pytest.fixture
async def small_pool(postgres: PostgresUrls) -> AsyncIterator[Database]:
    truncate_all(postgres.owner)
    database = Database(postgres.contexts, pool_size=POOL)
    await database.open()
    try:
        yield database
    finally:
        await database.close()


async def test_while_jira_is_slow_to_answer_deploy_to_live_holds_no_connection(
    small_pool: Database,
):
    """#495: while Deploy to live waits on Jira, the test takes every connection of the pool, so
    the press holds none."""
    db = small_pool
    async with places_lab_on(db) as lab:
        kit = PracticeKit(db)
        view = await ready(lab.lab)
        held = Held(kit)
        slow = httpx.AsyncClient(transport=held)
        auth = JiraAuth.of("datacenter", practice_token(SIGNING_KEY), PRACTICE_EMAIL)
        asked_of(lab, kit, JiraRestAdapter(BASE, "datacenter", auth, slow, sleep=no_wait))

        with tracked():
            press = asyncio.create_task(lab.lab.deploy(view["drafted_id"], view["revision"]))
            await asyncio.wait_for(held.asked.wait(), 5)
            async with asyncio.timeout(5), AsyncExitStack() as stack:
                for _ in range(POOL):
                    conn = await stack.enter_async_context(db.connection("builder"))
                    await conn.execute("SELECT 1")
            held.answer.set()
            pressed = await press

        assert pressed.status_code == 200, pressed.text
