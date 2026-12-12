import asyncio
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder import Builder, Watchlist
from platform_api.builder.cards import VERSION_CHECKER_ID
from platform_api.builder.lifecycle import (
    RESTORE_WINDOW,
    AlreadyDeleted,
    ChangedOutside,
    Columns,
    Deleted,
    Lifecycle,
    On,
    Paused,
    TooLate,
    changed_outside,
    delete,
    from_columns,
    is_on,
    pause,
    restore,
    resume,
    to_columns,
    went_live,
)
from platform_api.builder.models import UseCaseScheduleIn
from platform_api.builder.versions import ChangedSince
from platform_api.builder.watchlist import schedule_view
from platform_api.db import Database
from platform_api.orchestration import (
    ChooseResult,
    DraftResult,
    LibraryCard,
    NoModel,
    RuntimeDown,
    SavedSchedule,
    Schedule,
    ScheduleBook,
)
from platform_api.orchestration.people_store import People
from platform_api.orchestration.runs import AwaitingApproval, StepName
from platform_api.shared import N8nExecutionId, Role, RunId, UseCaseId, UserId
from tests.conftest import PostgresUrls
from tests.declared import declared_status
from tests.support import ALICE, CAROL, LOCAL_ENV, NOW, TEAM_ZONE
from tests.test_builder_http import NothingLearned
from tests.test_card_runs import output, ticket
from tests.test_orchestrator import Harness, open_harness

pytestmark = pytest.mark.anyio

ALICE_ID = UserId("alice")
CAROL_ID = UserId("carol")
LATER = NOW + timedelta(minutes=5)
FIRST_MONDAY_SLOT = datetime(2026, 11, 9, 9, 0, tzinfo=ZoneInfo("Asia/Singapore"))
LANGGRAPH = {"name": "LangGraph", "repo": "langchain-ai/langgraph", "our_version": "1.2.14"}
REDIS = {"name": "Redis", "repo": "redis/redis"}
VALUES = {"GitHub repository": "langchain-ai/langgraph", "Jira project": "MOCK"}
WORK = N8nExecutionId("41")
DRAFT = {"step": 2, "content": {"intent": "Nudge owners of stale tickets", "days": 14}}
DRAFT_PATH = "/api/v1/drafts/{draft_id}"
OPERATORS_ONLY = {"detail": "Only an Operator can change workflows."}
CHANGES = ("Deleted “Ask an Approver”.",)


def test_pausing_keeps_who_paused_and_when_and_a_second_pause_changes_nothing():
    paused = Paused(NOW, ALICE_ID)
    assert pause(On(), NOW, ALICE_ID) == paused
    assert pause(paused, LATER, CAROL_ID) == paused


def test_resuming_turns_it_on_and_resuming_one_that_is_on_changes_nothing():
    assert resume(Paused(NOW, ALICE_ID)) == On()
    assert resume(On()) == On()


def test_a_deleted_use_case_cannot_be_paused_or_resumed():
    deleted = Deleted(NOW, ALICE_ID, On())
    assert pause(deleted, LATER, ALICE_ID) == AlreadyDeleted()
    assert resume(deleted) == AlreadyDeleted()


def test_deleting_twice_keeps_the_first_time():
    deleted = delete(On(), NOW, ALICE_ID)
    assert deleted == Deleted(NOW, ALICE_ID, On())
    assert delete(deleted, LATER, CAROL_ID) == deleted


def test_restoring_inside_the_day_puts_back_the_state_it_had():
    paused = Paused(NOW, CAROL_ID)
    deleted = delete(paused, LATER, ALICE_ID)
    assert restore(deleted, LATER + RESTORE_WINDOW) == paused
    assert restore(delete(On(), NOW, ALICE_ID), NOW + timedelta(hours=23)) == On()


def test_restoring_after_the_day_is_too_late():
    deleted = delete(On(), NOW, ALICE_ID)
    late = NOW + RESTORE_WINDOW + timedelta(seconds=1)
    assert restore(deleted, late) == TooLate(NOW + RESTORE_WINDOW)


def test_restoring_one_that_is_not_deleted_changes_nothing():
    assert restore(On(), NOW) == On()
    assert restore(Paused(NOW, ALICE_ID), LATER) == Paused(NOW, ALICE_ID)


def test_a_change_outside_keeps_an_earlier_pause_until_a_new_version_goes_live():
    paused = Paused(NOW, ALICE_ID)
    marked = ChangedOutside(LATER, CHANGES, paused)
    assert changed_outside(paused, LATER, CHANGES) == marked
    assert pause(marked, LATER, CAROL_ID) == marked
    assert resume(marked) == marked
    again = LATER + timedelta(minutes=1)
    assert changed_outside(marked, again, CHANGES) == ChangedOutside(again, CHANGES, paused)
    assert restore(delete(marked, again, CAROL_ID), again) == marked
    assert went_live(marked) == paused


def test_a_new_version_puts_a_workflow_changed_outside_back_on_and_leaves_any_other_as_it_was():
    marked = ChangedOutside(NOW, CHANGES)
    assert changed_outside(On(), NOW, CHANGES) == marked
    assert went_live(marked) == On()
    for state in (On(), Paused(NOW, ALICE_ID)):
        assert went_live(state) == state


@pytest.mark.parametrize(
    ("state", "running"),
    [
        (On(), True),
        (Paused(NOW, ALICE_ID), False),
        (ChangedOutside(NOW, CHANGES), False),
        (Deleted(NOW, ALICE_ID, On()), False),
    ],
)
def test_only_a_use_case_that_is_on_runs(state: Lifecycle, running: bool):
    assert is_on(state) is running


@pytest.mark.parametrize(
    "state",
    [
        On(),
        Paused(NOW, ALICE_ID),
        Deleted(LATER, CAROL_ID, On()),
        Deleted(LATER, CAROL_ID, Paused(NOW, ALICE_ID)),
        ChangedOutside(LATER, CHANGES),
        ChangedOutside(LATER, CHANGES, Paused(NOW, ALICE_ID)),
        Deleted(LATER, CAROL_ID, ChangedOutside(NOW, CHANGES, Paused(NOW, ALICE_ID))),
    ],
)
def test_every_state_round_trips_through_its_columns(state: Lifecycle):
    assert from_columns(to_columns(state)) == state


def test_the_columns_of_a_deleted_paused_use_case_keep_both_times():
    assert to_columns(Deleted(LATER, CAROL_ID, Paused(NOW, ALICE_ID))) == Columns(
        NOW, ALICE_ID, LATER, CAROL_ID
    )


def test_a_watchlist_still_on_the_shared_run_workflow_shows_no_next_check():
    """Nothing ticks schedules since E10: it starts no check until it moves to its own n8n
    workflow, whose Schedule Trigger runs it."""
    saved = SavedSchedule(
        UseCaseId("uc_w"),
        Schedule("monday", "09:00", TEAM_ZONE),
        CAROL_ID,
        "Carol",
        NOW,
        frozenset({Role.OPERATOR}),
    )

    on = schedule_view(saved, NOW, True, TEAM_ZONE)

    assert on is not None and on.next_at is None
    assert schedule_view(saved, NOW, False, TEAM_ZONE) == on


class ModelConnected:
    async def has_model(self) -> bool:
        return True

    async def choose(
        self, task: str, library: Sequence[LibraryCard]
    ) -> ChooseResult | NoModel | RuntimeDown:
        raise AssertionError("not asked")

    async def draft(self, task: str) -> DraftResult | NoModel | RuntimeDown:
        raise AssertionError("not asked")


@dataclass
class Lab:
    h: Harness
    app: FastAPI
    client: httpx.AsyncClient
    builder: Builder

    async def call(
        self, user: str | None, method: str, path: str, body: Any = None, template: str = ""
    ) -> httpx.Response:
        headers = {} if user is None else {"X-Dev-User": user}
        if path.endswith("/runs") and method == "POST":
            headers["Idempotency-Key"] = str(uuid.uuid4())
        response = await self.client.request(method, path, headers=headers, json=body)
        if template:
            declared_status(self.app, method, template, response)
        return response

    async def move(self, user: str, action: str, use_case_id: str) -> httpx.Response:
        if action == "delete":
            path, template, method = f"/api/v1/use-cases/{use_case_id}", "", "DELETE"
        else:
            path, template, method = f"/api/v1/use-cases/{use_case_id}/{action}", action, "POST"
        template = "/api/v1/use-cases/{use_case_id}" + (f"/{template}" if template else "")
        return await self.call(user, method, path, template=template)

    async def listed(self) -> list[dict[str, Any]]:
        return (await self.call("alice", "GET", "/api/v1/use-cases")).json()["use_cases"]

    async def runs(self) -> list[dict[str, Any]]:
        return (await self.call("alice", "GET", "/api/v1/runs")).json()["runs"]

    async def paused_columns(self, use_case_id: str) -> tuple[Any, ...]:
        async with self.h.db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT paused_at, paused_by, deleted_at, deleted_by FROM builder.use_cases"
                    " WHERE use_case_id = %s",
                    (use_case_id,),
                )
            ).fetchone()
        assert row is not None
        return (row["paused_at"], row["paused_by"], row["deleted_at"], row["deleted_by"])


@pytest.fixture
async def lab(postgres: PostgresUrls) -> AsyncIterator[Lab]:
    async with open_harness(postgres) as h:
        watchlist = Watchlist(h.db, NothingLearned(), ScheduleBook(h.db))
        app = create_app(LOCAL_ENV)
        builder = Builder(
            h.db, h.orchestrator, watchlist, "http://localhost:8000", ModelConnected()
        )
        people = People(h.db)
        assert await people.seed_dev(DEV_PEOPLE)
        app.state.people = people
        app.state.builder = builder
        app.state.watchlist = watchlist
        app.state.orchestrator = h.orchestrator
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield Lab(h, app, client, builder)


async def watchlist_workflow(lab: Lab, by: str = "alice") -> str:
    """The watchlist, with its first schedule owned by whoever added the first software."""
    r = await lab.call(by, "POST", "/api/v1/watchlist/software", LANGGRAPH)
    assert r.status_code == 201
    return r.json()["use_case_id"]


async def agent_workflow(lab: Lab, name: str = "Watch LangGraph") -> str:
    body = {
        "name": name,
        "instruction": "Check LangGraph for new releases.",
        "agents": [{"card_id": VERSION_CHECKER_ID, "values": VALUES}],
    }
    r = await lab.call("alice", "POST", "/api/v1/agent-use-cases", body)
    assert r.status_code == 201
    return await turned_on(lab, r.json()["use_case_id"], "alice")


async def turned_on(lab: Lab, use_case_id: str, user: str) -> str:
    """The lab has no n8n, so its workflows run on the shared run workflow, where a draft has
    nothing to deploy and Turn on puts it on (ADR 0044)."""
    r = await lab.call(user, "POST", f"/api/v1/use-cases/{use_case_id}/turn-on")
    assert r.status_code == 200, r.text
    return use_case_id


async def start_run(lab: Lab, use_case_id: str) -> RunId:
    r = await lab.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs")
    assert r.status_code == 201, r.text
    return RunId(r.json()["run_id"])


def at(text: str | None) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text)


async def test_alice_pauses_a_workflow_and_its_next_run_reads_paused(lab: Lab):
    use_case_id = await watchlist_workflow(lab)
    [before] = await lab.listed()
    assert before["state"] == "on"

    paused = await lab.move("alice", "pause", use_case_id)

    assert paused.status_code == 200
    assert (paused.json()["state"], paused.json()["next_run_at"]) == ("paused", None)
    [listed] = await lab.listed()
    assert (listed["state"], listed["next_run_at"]) == ("paused", None)
    assert await lab.paused_columns(use_case_id) == (NOW, "alice", None, None)


async def test_resuming_shows_the_next_run_again(lab: Lab):
    use_case_id = await watchlist_workflow(lab)
    await lab.move("alice", "pause", use_case_id)
    lab.h.advance(timedelta(days=7))

    resumed = await lab.move("carol", "resume", use_case_id)

    assert resumed.status_code == 200
    assert resumed.json()["state"] == "on"
    assert await lab.paused_columns(use_case_id) == (None, None, None, None)
    again = await lab.move("carol", "resume", use_case_id)
    assert (again.status_code, again.json()) == (200, resumed.json())


async def test_a_held_schedule_names_no_next_run_until_an_operator_saves_it_again(lab: Lab):
    use_case_id = await watchlist_workflow(lab)  # Alice owns its schedule
    lost = await lab.call("carol", "PUT", "/api/v1/people/alice/operator", {"operator": False})
    assert lost.status_code == 200

    [listed] = await lab.listed()
    read = (await lab.call("bob", "GET", f"/api/v1/use-cases/{use_case_id}")).json()

    watchlist = (await lab.call("bob", "GET", WATCHLIST)).json()["watchlist"]
    for view in (listed, read):
        assert (view["state"], view["next_run_at"]) == ("on", None)
        assert (view["schedule"]["held"], view["schedule"]["owner_name"]) == (
            "owner_not_an_operator",
            "Alice",
        )
    words = f"Not running: Alice can no longer run workflows. {HELD_WORDS}"
    assert [listed["schedule"]["held_words"], read["schedule"]["held_words"]] == [words, words]
    assert watchlist["schedule"]["held_words"] == words, "one source of the words, on every view"
    body = {"day": "monday", "at": "09:00", "expected_version": watchlist["version"]}
    assert (await lab.call("carol", "PUT", WATCHLIST_SCHEDULE, body)).status_code == 200
    [taken] = await lab.listed()
    assert (taken["schedule"]["held"], taken["schedule"]["owner_name"]) == (None, "Carol")
    assert taken["schedule"]["held_words"] is None


async def test_a_schedule_whose_owner_left_the_list_names_no_next_run_until_it_is_taken_over(
    lab: Lab,
):
    use_case_id = await watchlist_workflow(lab, by="carol")
    assert (await lab.call("alice", "DELETE", "/api/v1/people/carol")).status_code == 204

    [listed] = await lab.listed()
    read = (await lab.call("bob", "GET", f"/api/v1/use-cases/{use_case_id}")).json()

    for view in (listed, read):
        assert (view["state"], view["next_run_at"]) == ("on", None)
        assert (view["schedule"]["held"], view["schedule"]["owner_name"]) == (
            "owner_removed",
            "Carol",
        )
        assert view["schedule"]["held_words"] == (
            f"Not running: Carol is no longer on the People list. {HELD_WORDS}"
        )
    body = {"day": "monday", "at": "09:00", "expected_version": read["version"]}
    assert (await lab.call("alice", "PUT", WATCHLIST_SCHEDULE, body)).status_code == 200
    taken = (await lab.call("bob", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (taken["schedule"]["held"], taken["schedule"]["owner_name"]) == (None, "Alice")


WATCHLIST = "/api/v1/watchlist"
USE_CASES = "/api/v1/use-cases"
HELD_WORDS = "An Operator can take it over by saving the schedule."
CHANGED_SINCE_OPENED = {"detail": "Changed since you opened it. Nothing was saved."}
WATCHLIST_SCHEDULE = "/api/v1/watchlist/schedule"


async def test_every_schedule_change_names_the_version_it_was_made_from(lab: Lab):
    """A change that names no version could overwrite a teammate's later one unseen, so the
    routes refuse it before reading anything."""
    use_case_id = await watchlist_workflow(lab)
    workflow = await scheduled_workflow(lab, "alice")
    before = [
        (await lab.call("alice", "GET", p)).json() for p in (WATCHLIST, f"{USE_CASES}/{workflow}")
    ]
    friday = {"day": "friday", "at": "08:00"}

    for path in (WATCHLIST_SCHEDULE, f"{USE_CASES}/{workflow}/schedule"):
        refused = await lab.call("alice", "PUT", path, friday)
        assert (refused.status_code, refused.json()["detail"][0]["loc"]) == (
            422,
            ["body", "expected_version"],
        ), path
    off = await lab.call("alice", "DELETE", WATCHLIST_SCHEDULE)
    assert (off.status_code, off.json()["detail"][0]["loc"]) == (422, ["query", "expected_version"])

    after = [
        (await lab.call("alice", "GET", p)).json() for p in (WATCHLIST, f"{USE_CASES}/{workflow}")
    ]
    assert after == before
    assert use_case_id == after[0]["watchlist"]["use_case_id"]


async def test_turning_the_watchlist_schedule_off_from_an_old_read_changes_nothing(lab: Lab):
    """Carol added Redis after Alice's page read the watchlist, so Alice's Turn off from that
    read keeps the schedule. Turned off from the version in use, it goes."""
    await watchlist_workflow(lab)
    read = (await lab.call("alice", "GET", WATCHLIST)).json()["watchlist"]
    assert (await lab.call("carol", "POST", "/api/v1/watchlist/software", REDIS)).status_code == 201

    stale = await lab.call(
        "alice",
        "DELETE",
        f"{WATCHLIST_SCHEDULE}?expected_version={read['version']}",
        template=WATCHLIST_SCHEDULE,
    )

    assert (stale.status_code, stale.json()) == (409, CHANGED_SINCE_OPENED)
    now = (await lab.call("alice", "GET", WATCHLIST)).json()["watchlist"]
    assert now["schedule"] == read["schedule"]
    off = await lab.call(
        "alice", "DELETE", f"{WATCHLIST_SCHEDULE}?expected_version={now['version']}"
    )
    assert (off.status_code, off.json()["schedule"]) == (200, None)


async def test_a_watchlist_schedule_saved_from_an_old_read_saves_nothing(lab: Lab):
    """Alice's page read the watchlist before Carol added Redis. Her save from that read is
    refused, and the schedule stays as it was. Saved from the version in use, it goes."""
    await watchlist_workflow(lab)
    read = (await lab.call("alice", "GET", "/api/v1/watchlist")).json()["watchlist"]
    assert (await lab.call("carol", "POST", "/api/v1/watchlist/software", REDIS)).status_code == 201

    friday = {"day": "friday", "at": "08:00", "expected_version": read["version"]}
    stale = await lab.call("alice", "PUT", "/api/v1/watchlist/schedule", friday)

    assert (stale.status_code, stale.json()) == (409, CHANGED_SINCE_OPENED)
    now = (await lab.call("alice", "GET", "/api/v1/watchlist")).json()["watchlist"]
    assert now["schedule"] == read["schedule"]
    fresh = {**friday, "expected_version": now["version"]}
    saved = await lab.call("alice", "PUT", "/api/v1/watchlist/schedule", fresh)
    assert saved.status_code == 200, saved.text
    assert saved.json()["schedule"]["day"] == "friday"


@pytest.mark.parametrize(
    ("owner", "change", "held"),
    [
        pytest.param(
            "alice",
            ("carol", "PUT", "/api/v1/people/alice/operator", {"operator": False}),
            "owner_not_an_operator",
            id="not_an_operator",
        ),
        pytest.param(
            "carol",
            ("alice", "DELETE", "/api/v1/people/carol", None),
            "owner_removed",
            id="removed",
        ),
    ],
)
async def test_a_schedule_set_up_with_a_new_workflow_is_held_once_its_creator_cannot_run_it(
    lab: Lab, owner: str, change: tuple[str, str, str, Any], held: str
):
    body = {
        "name": "Watch LangGraph",
        "instruction": "Check LangGraph for new releases.",
        "agents": [{"card_id": VERSION_CHECKER_ID, "values": VALUES}],
        "schedule": {"day": "monday", "at": "09:00"},
    }
    made = await lab.call(owner, "POST", "/api/v1/agent-use-cases", body)
    assert made.status_code == 201, made.text
    use_case_id = await turned_on(lab, made.json()["use_case_id"], owner)
    name = owner.capitalize()

    async def shown() -> list[tuple[str | None, str]]:
        [listed] = (await lab.call("bob", "GET", "/api/v1/use-cases")).json()["use_cases"]
        read = (await lab.call("bob", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
        return [(v["schedule"]["held"], v["schedule"]["owner_name"]) for v in (listed, read)]

    assert await shown() == [(None, name)] * 2
    by, method, path, change_body = change
    assert (await lab.call(by, method, path, change_body)).status_code in (200, 204)
    assert await shown() == [(held, name)] * 2


async def test_a_workflow_with_no_schedule_has_no_next_run(lab: Lab):
    use_case_id = await agent_workflow(lab)
    [listed] = await lab.listed()
    assert (listed["use_case_id"], listed["state"], listed["next_run_at"]) == (
        use_case_id,
        "on",
        None,
    )


MONDAYS_AT_NINE = {
    "day": "monday",
    "at": "09:00",
    "time_zone": "Asia/Singapore",
    "owner_name": "Alice",
    "starts_as": "alice",
    "held": None,
    "held_words": None,
}


async def test_a_workflow_keeps_its_schedule_while_it_is_paused(lab: Lab):
    use_case_id = await watchlist_workflow(lab)
    [before] = await lab.listed()

    paused = await lab.move("alice", "pause", use_case_id)
    read = await lab.call(
        "alice",
        "GET",
        f"/api/v1/use-cases/{use_case_id}",
        template="/api/v1/use-cases/{use_case_id}",
    )

    assert before["schedule"] == MONDAYS_AT_NINE
    assert (paused.json()["schedule"], paused.json()["next_run_at"]) == (MONDAYS_AT_NINE, None)
    assert (read.json()["schedule"], read.json()["next_run_at"]) == (MONDAYS_AT_NINE, None)
    [listed] = await lab.listed()
    assert listed["schedule"] == MONDAYS_AT_NINE


async def test_a_workflow_with_no_schedule_says_so_while_on_and_while_paused(lab: Lab):
    use_case_id = await agent_workflow(lab)
    [on] = await lab.listed()
    paused = await lab.move("alice", "pause", use_case_id)
    assert (on["schedule"], paused.json()["schedule"]) == (None, None)


async def test_a_paused_workflow_cannot_be_started_by_hand(lab: Lab):
    use_case_id = await agent_workflow(lab)
    await lab.move("alice", "pause", use_case_id)

    r = await lab.call(
        "alice",
        "POST",
        f"/api/v1/use-cases/{use_case_id}/runs",
        template="/api/v1/use-cases/{use_case_id}/runs",
    )

    assert (r.status_code, r.json()) == (
        409,
        {"detail": "This workflow is paused. Resume it to start a run."},
    )
    assert await lab.runs() == []
    await lab.move("alice", "resume", use_case_id)
    await start_run(lab, use_case_id)


class HeldStart:
    """Starts the run for real, but only once the test lets it. The builder has read the
    workflow's state by then, so a pause can try to land before the run is inserted (#56)."""

    def __init__(self, runs: Any) -> None:
        self._runs = runs
        self.reached = asyncio.Event()
        self.go = asyncio.Event()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._runs, name)

    async def start_run(self, spec: Any, principal: Any, idempotency_key: str) -> Any:
        self.reached.set()
        await self.go.wait()
        return await self._runs.start_run(spec, principal, idempotency_key)


async def pause_waits_for(lab: Lab, held: HeldStart, starting: asyncio.Task[Any], uc: str) -> Any:
    await asyncio.wait_for(held.reached.wait(), 5)
    pausing = asyncio.create_task(lab.move("carol", "pause", uc))
    await asyncio.sleep(0.3)
    assert not pausing.done(), "the pause landed between the state read and the run insert"
    held.go.set()
    started = await asyncio.wait_for(starting, 5)
    paused = await asyncio.wait_for(pausing, 5)
    assert (paused.status_code, paused.json()["state"]) == (200, "paused")
    return started


async def test_a_pause_waits_for_a_start_that_has_read_the_state(lab: Lab):
    use_case_id = await agent_workflow(lab)
    held = HeldStart(lab.h.orchestrator)
    lab.app.state.builder = Builder(
        lab.h.db, held, lab.app.state.watchlist, "http://localhost:8000", ModelConnected()
    )
    starting = asyncio.create_task(
        lab.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs")
    )

    started = await pause_waits_for(lab, held, starting, use_case_id)

    assert started.status_code == 201, started.text
    [run] = await lab.runs()
    assert (run["run_id"], run["state"]) == (started.json()["run_id"], "pending")
    refused = await lab.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs")
    assert refused.status_code == 409


async def test_pausing_twice_keeps_the_first_pause(lab: Lab):
    use_case_id = await agent_workflow(lab)
    first = await lab.move("alice", "pause", use_case_id)
    lab.h.advance(timedelta(hours=1))

    second = await lab.move("carol", "pause", use_case_id)

    assert (second.status_code, second.json()) == (200, first.json())
    assert await lab.paused_columns(use_case_id) == (NOW, "alice", None, None)


async def test_two_pauses_at_the_same_moment_both_succeed_with_one_paused_state(lab: Lab):
    use_case_id = await agent_workflow(lab)

    one, two = await asyncio.gather(
        lab.move("alice", "pause", use_case_id), lab.move("carol", "pause", use_case_id)
    )

    assert (one.status_code, two.status_code) == (200, 200)
    assert one.json() == two.json()
    assert one.json()["state"] == "paused"
    paused_at, paused_by, deleted_at, _ = await lab.paused_columns(use_case_id)
    assert (paused_at, paused_by in {"alice", "carol"}, deleted_at) == (NOW, True, None)


async def test_delete_takes_a_workflow_out_of_the_list_and_keeps_its_past_runs(lab: Lab):
    use_case_id = await agent_workflow(lab)
    run_id = await start_run(lab, use_case_id)

    deleted = await lab.move("carol", "delete", use_case_id)

    assert deleted.status_code == 200
    assert deleted.json() == {
        "use_case_id": use_case_id,
        "deleted_at": NOW.isoformat().replace("+00:00", "Z"),
        "restore_until": (NOW + RESTORE_WINDOW).isoformat().replace("+00:00", "Z"),
    }
    assert await lab.listed() == []
    template = "/api/v1/use-cases/{use_case_id}"
    gone = await lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}", template=template)
    assert gone.status_code == 404
    started = await lab.call(
        "alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs", template=template + "/runs"
    )
    assert started.status_code == 404
    assert [r["run_id"] for r in await lab.runs()] == [run_id]
    run = await lab.call("alice", "GET", f"/api/v1/runs/{run_id}")
    assert (run.status_code, run.json()["use_case_id"]) == (200, use_case_id)
    for action in ("pause", "resume"):
        assert (await lab.move("alice", action, use_case_id)).status_code == 404
    lab.h.advance(timedelta(hours=1))
    again = await lab.move("alice", "delete", use_case_id)
    assert (again.status_code, again.json()) == (200, deleted.json())
    assert await lab.paused_columns(use_case_id) == (None, None, NOW, "carol")


async def test_restore_inside_the_day_brings_it_back_with_its_past_runs(lab: Lab):
    use_case_id = await agent_workflow(lab)
    run_id = await start_run(lab, use_case_id)
    await lab.move("alice", "delete", use_case_id)
    lab.h.advance(RESTORE_WINDOW)

    restored = await lab.move("alice", "restore", use_case_id)

    assert restored.status_code == 200
    assert (restored.json()["use_case_id"], restored.json()["state"]) == (use_case_id, "on")
    assert [u["use_case_id"] for u in await lab.listed()] == [use_case_id]
    assert [(r["run_id"], r["use_case_id"]) for r in await lab.runs()] == [(run_id, use_case_id)]
    assert await lab.paused_columns(use_case_id) == (None, None, None, None)
    await start_run(lab, use_case_id)


async def test_restore_brings_a_paused_workflow_back_paused(lab: Lab):
    use_case_id = await agent_workflow(lab)
    await lab.move("carol", "pause", use_case_id)
    await lab.move("alice", "delete", use_case_id)

    restored = await lab.move("alice", "restore", use_case_id)

    assert (restored.json()["state"], restored.json()["next_run_at"]) == ("paused", None)
    assert await lab.paused_columns(use_case_id) == (NOW, "carol", None, None)


async def test_restore_after_the_day_answers_410_and_it_stays_deleted(lab: Lab):
    use_case_id = await agent_workflow(lab)
    await lab.move("alice", "delete", use_case_id)
    lab.h.advance(RESTORE_WINDOW + timedelta(seconds=1))

    late = await lab.move("alice", "restore", use_case_id)

    assert (late.status_code, late.json()) == (
        410,
        {"detail": "This workflow was deleted more than a day ago, so it can’t be put back."},
    )
    assert await lab.listed() == []
    assert await lab.paused_columns(use_case_id) == (None, None, NOW, "alice")


async def test_restoring_a_workflow_that_is_not_deleted_changes_nothing(lab: Lab):
    use_case_id = await agent_workflow(lab)
    [before] = await lab.listed()
    restored = await lab.move("alice", "restore", use_case_id)
    assert (restored.status_code, restored.json()) == (200, before)


async def test_the_software_watchlist_can_be_paused_and_resumed_but_not_deleted(lab: Lab):
    use_case_id = await watchlist_workflow(lab)

    refused = await lab.move("alice", "delete", use_case_id)

    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": "The Software watchlist can’t be deleted. Remove its software instead."},
    )
    assert [u["use_case_id"] for u in await lab.listed()] == [use_case_id]
    assert (await lab.move("alice", "pause", use_case_id)).json()["state"] == "paused"
    assert (await lab.move("alice", "delete", use_case_id)).status_code == 409
    assert (await lab.move("alice", "resume", use_case_id)).json()["state"] == "on"
    assert await lab.paused_columns(use_case_id) == (None, None, None, None)


async def work_to_approval(lab: Lab, run_id: RunId) -> str:
    h = lab.h
    h.agent.output = output(ticket(VERSION_CHECKER_ID))
    await h.orchestrator.tick()
    await h.orchestrator.on_step(run_id, StepName.RUN_AGENTS, WORK)
    await h.orchestrator.on_step(run_id, StepName.ASK_APPROVAL, WORK)
    await h.orchestrator.tick()
    assert isinstance(await h.state(run_id), AwaitingApproval)
    run = (await lab.call("alice", "GET", f"/api/v1/runs/{run_id}")).json()
    return run["approval"]["approval_id"]


async def test_deleting_while_a_run_waits_for_a_yes_leaves_the_run_decidable(lab: Lab):
    use_case_id = await agent_workflow(lab)
    run_id = await start_run(lab, use_case_id)
    approval_id = await work_to_approval(lab, run_id)

    assert (await lab.move("alice", "delete", use_case_id)).status_code == 200

    seen = (await lab.call("bob", "GET", f"/api/v1/approvals/{approval_id}")).json()
    assert seen["you_can_decide"] is True
    decided = await lab.call(
        "bob",
        "POST",
        f"/api/v1/approvals/{approval_id}/decisions",
        {"step": 0, "verdict": "approve", "digest": seen["digest"]},
    )
    assert (decided.status_code, decided.json()["status"]) == (201, "approved")
    started = await lab.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs")
    assert started.status_code == 404
    assert [r["run_id"] for r in await lab.runs()] == [run_id]


@pytest.mark.parametrize("action", ["pause", "resume", "delete", "restore"])
async def test_an_approver_only_caller_gets_403(lab: Lab, action: str):
    use_case_id = await agent_workflow(lab)
    r = await lab.move("bob", action, use_case_id)
    assert (r.status_code, r.json()) == (403, OPERATORS_ONLY)
    assert await lab.paused_columns(use_case_id) == (None, None, None, None)


@pytest.mark.parametrize("action", ["pause", "resume", "delete", "restore"])
async def test_an_unknown_workflow_is_404(lab: Lab, action: str):
    r = await lab.move("alice", action, "uc_nope")
    assert (r.status_code, r.json()) == (404, {"detail": "No such workflow"})


@pytest.mark.parametrize("action", ["pause", "resume", "delete", "restore"])
async def test_every_lifecycle_route_needs_a_signed_in_user(lab: Lab, action: str):
    use_case_id = await agent_workflow(lab)
    method = "DELETE" if action == "delete" else "POST"
    suffix = "" if action == "delete" else f"/{action}"
    r = await lab.call(
        None,
        method,
        f"/api/v1/use-cases/{use_case_id}{suffix}",
        template="/api/v1/use-cases/{use_case_id}" + suffix,
    )
    assert r.status_code == 401


async def test_while_the_watchlist_is_paused_its_view_reads_paused_with_no_next_check(lab: Lab):
    use_case_id = await watchlist_workflow(lab)
    await lab.move("alice", "pause", use_case_id)

    paused = (await lab.call("alice", "GET", "/api/v1/watchlist")).json()["watchlist"]

    assert (paused["state"], paused["schedule"]["next_at"]) == ("paused", None)
    added = (await lab.call("alice", "POST", "/api/v1/watchlist/software", REDIS)).json()
    assert (added["state"], added["schedule"]["next_at"]) == ("paused", None)
    await lab.move("alice", "resume", use_case_id)
    resumed = (await lab.call("alice", "GET", "/api/v1/watchlist")).json()["watchlist"]
    assert resumed["state"] == "on"


def stamp(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


async def save_draft(lab: Lab, user: str, draft_id: str, body: Any = DRAFT) -> httpx.Response:
    return await lab.call(user, "PUT", f"/api/v1/drafts/{draft_id}", body, template=DRAFT_PATH)


async def drafts_of(lab: Lab, user: str) -> list[dict[str, Any]]:
    r = await lab.call(user, "GET", "/api/v1/drafts", template="/api/v1/drafts")
    assert r.status_code == 200
    return r.json()["drafts"]


async def test_a_draft_is_saved_for_its_author_and_listed_only_for_them(lab: Lab):
    saved = await save_draft(lab, "alice", "d1")

    assert (saved.status_code, saved.json()) == (
        200,
        {"draft_id": "d1", **DRAFT, "created_at": stamp(NOW), "saved_at": stamp(NOW)},
    )
    assert await drafts_of(lab, "alice") == [saved.json()]
    assert await drafts_of(lab, "carol") == []


async def test_saving_again_replaces_the_draft_and_keeps_when_it_was_started(lab: Lab):
    await save_draft(lab, "alice", "d1")
    lab.h.advance(timedelta(minutes=3))

    again = await save_draft(lab, "alice", "d1", {"step": 3, "content": {"intent": "Changed"}})

    assert again.json() == {
        "draft_id": "d1",
        "step": 3,
        "content": {"intent": "Changed"},
        "created_at": stamp(NOW),
        "saved_at": stamp(NOW + timedelta(minutes=3)),
    }
    assert await drafts_of(lab, "alice") == [again.json()]


async def test_a_draft_put_back_after_a_discard_keeps_its_times(lab: Lab):
    await save_draft(lab, "alice", "d1")
    lab.h.advance(timedelta(minutes=5))
    kept = (await drafts_of(lab, "alice"))[0]
    await lab.call("alice", "DELETE", "/api/v1/drafts/d1")
    lab.h.advance(timedelta(minutes=2))

    back = await save_draft(
        lab,
        "alice",
        "d1",
        {**DRAFT, "put_back": {"created_at": kept["created_at"], "saved_at": kept["saved_at"]}},
    )

    assert (back.json()["created_at"], back.json()["saved_at"]) == (
        kept["created_at"],
        kept["saved_at"],
    )


async def test_put_back_times_never_run_ahead_and_never_touch_a_draft_that_exists(lab: Lab):
    future = stamp(NOW + timedelta(days=1))
    first = await save_draft(
        lab, "alice", "d1", {**DRAFT, "put_back": {"created_at": future, "saved_at": future}}
    )
    assert (first.json()["created_at"], first.json()["saved_at"]) == (stamp(NOW), stamp(NOW))

    lab.h.advance(timedelta(minutes=3))
    old = stamp(NOW - timedelta(days=9))
    again = await save_draft(
        lab, "alice", "d1", {**DRAFT, "put_back": {"created_at": old, "saved_at": old}}
    )
    assert (again.json()["created_at"], again.json()["saved_at"]) == (
        stamp(NOW),
        stamp(NOW + timedelta(minutes=3)),
    )


async def test_put_back_saved_before_created_is_lifted_to_created(lab: Lab):
    created = stamp(NOW - timedelta(hours=2))
    earlier = stamp(NOW - timedelta(hours=3))
    back = await save_draft(
        lab, "alice", "d1", {**DRAFT, "put_back": {"created_at": created, "saved_at": earlier}}
    )
    assert (back.json()["created_at"], back.json()["saved_at"]) == (created, created)


async def test_put_back_times_without_a_time_zone_are_refused(lab: Lab):
    naive = "2026-11-04T06:00:00"
    refused = await save_draft(
        lab, "alice", "d1", {**DRAFT, "put_back": {"created_at": naive, "saved_at": naive}}
    )
    assert refused.status_code == 422
    assert await drafts_of(lab, "alice") == []


async def test_the_same_draft_id_is_separate_for_each_author(lab: Lab):
    await save_draft(lab, "alice", "d1")
    await save_draft(lab, "carol", "d1", {"step": 4, "content": {"intent": "Carol's"}})

    [alices] = await drafts_of(lab, "alice")
    [carols] = await drafts_of(lab, "carol")
    assert (alices["step"], alices["content"]) == (DRAFT["step"], DRAFT["content"])
    assert (carols["step"], carols["content"]) == (4, {"intent": "Carol's"})


async def test_deleting_someone_else_s_draft_is_404_and_leaves_it(lab: Lab):
    await save_draft(lab, "alice", "d1")

    theirs = await lab.call("carol", "DELETE", "/api/v1/drafts/d1", template=DRAFT_PATH)
    assert (theirs.status_code, theirs.json()) == (404, {"detail": "No such draft"})
    assert len(await drafts_of(lab, "alice")) == 1

    mine = await lab.call("alice", "DELETE", "/api/v1/drafts/d1")
    assert (mine.status_code, mine.content) == (204, b"")
    assert await drafts_of(lab, "alice") == []
    gone = await lab.call("alice", "DELETE", "/api/v1/drafts/d1", template=DRAFT_PATH)
    assert gone.status_code == 404


async def test_drafts_list_the_last_saved_first(lab: Lab):
    await save_draft(lab, "alice", "older")
    lab.h.advance(timedelta(minutes=1))
    await save_draft(lab, "alice", "newer")
    assert [d["draft_id"] for d in await drafts_of(lab, "alice")] == ["newer", "older"]
    lab.h.advance(timedelta(minutes=1))
    await save_draft(lab, "alice", "older")
    assert [d["draft_id"] for d in await drafts_of(lab, "alice")] == ["older", "newer"]


async def test_a_draft_over_32_kb_is_refused_and_nothing_is_saved(lab: Lab):
    big = {"step": 1, "content": {"intent": "a" * (32 * 1024)}}
    r = await save_draft(lab, "alice", "d1", big)
    [problem] = r.json()["detail"]
    assert (r.status_code, problem["loc"]) == (422, ["body", "content"])
    assert "under 32 KB" in problem["msg"]
    assert await drafts_of(lab, "alice") == []


@pytest.mark.parametrize(
    ("draft_id", "body", "where"),
    [
        ("d1", {"step": 0, "content": {}}, ["body", "step"]),
        ("d1", {"step": 5, "content": {}}, ["body", "step"]),
        ("d1", {"step": 1, "content": []}, ["body", "content"]),
        ("not ok", DRAFT, ["path", "draft_id"]),
        ("x" * 65, DRAFT, ["path", "draft_id"]),
    ],
)
async def test_a_bad_step_content_or_id_is_refused(
    lab: Lab, draft_id: str, body: Any, where: list[str]
):
    r = await save_draft(lab, "alice", draft_id, body)
    assert r.status_code == 422
    assert [p["loc"] for p in r.json()["detail"]] == [where]


async def test_an_operator_keeps_at_most_twenty_drafts(lab: Lab):
    for n in range(20):
        assert (await save_draft(lab, "alice", f"d{n}")).status_code == 200

    refused = await save_draft(lab, "alice", "d20")

    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": "You have 20 drafts. Delete one before you save another."},
    )
    assert (await save_draft(lab, "alice", "d3")).status_code == 200
    assert (await save_draft(lab, "carol", "d20")).status_code == 200


@pytest.mark.parametrize(
    ("method", "path", "template"),
    [
        ("PUT", "/api/v1/drafts/d1", DRAFT_PATH),
        ("GET", "/api/v1/drafts", "/api/v1/drafts"),
        ("DELETE", "/api/v1/drafts/d1", DRAFT_PATH),
    ],
)
async def test_drafts_are_for_operators_only(lab: Lab, method: str, path: str, template: str):
    body = DRAFT if method == "PUT" else None
    refused = await lab.call("bob", method, path, body, template=template)
    assert (refused.status_code, refused.json()) == (403, OPERATORS_ONLY)
    assert (await lab.call(None, method, path, body, template=template)).status_code == 401


SCHEDULE_PATH = "/api/v1/use-cases/{use_case_id}/schedule"
EVERY_MONDAY = {"day": "monday", "at": "09:00"}


async def version_now(lab: Lab, use_case_id: str) -> int:
    """The version a page that read the workflow just now holds, or 1 for one it can't read."""
    read = await lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")
    return int(read.json()["version"]) if read.status_code == 200 else 1


async def save_schedule(
    lab: Lab, user: str | None, use_case_id: str, body: Any = None
) -> httpx.Response:
    """A save made from the version in use now, as from a page that has just read it."""
    sent = {"expected_version": await version_now(lab, use_case_id)}
    sent |= EVERY_MONDAY if body is None else body
    return await lab.call(
        user, "PUT", f"/api/v1/use-cases/{use_case_id}/schedule", sent, template=SCHEDULE_PATH
    )


async def scheduled_workflow(lab: Lab, owner: str) -> str:
    body = {
        "name": "Watch LangGraph",
        "instruction": "Check LangGraph for new releases.",
        "agents": [{"card_id": VERSION_CHECKER_ID, "values": VALUES}],
        "schedule": EVERY_MONDAY,
    }
    made = await lab.call(owner, "POST", "/api/v1/agent-use-cases", body)
    assert made.status_code == 201, made.text
    return await turned_on(lab, made.json()["use_case_id"], owner)


async def test_an_operator_changes_a_workflows_schedule_and_becomes_its_owner(lab: Lab):
    use_case_id = await scheduled_workflow(lab, "alice")

    saved = await save_schedule(lab, "carol", use_case_id, {"day": "friday", "at": "17:30"})

    assert saved.status_code == 200, saved.text
    view = saved.json()
    assert view["use_case_id"] == use_case_id
    schedule = view["schedule"]
    assert (schedule["day"], schedule["at"], schedule["time_zone"]) == (
        "friday",
        "17:30",
        "Asia/Singapore",
    )
    assert (schedule["owner_name"], schedule["held"]) == ("Carol", None)
    assert view["next_run_at"] is None, "on the shared run workflow it starts no run"
    [listed] = await lab.listed()
    assert listed["schedule"] == schedule
    assert await lab.runs() == [], "saving a schedule starts no run and asks for no approval"


async def test_saving_a_schedule_takes_over_a_held_workflow_whose_owner_left_the_list(lab: Lab):
    use_case_id = await scheduled_workflow(lab, "carol")
    assert (await lab.call("alice", "DELETE", "/api/v1/people/carol")).status_code == 204
    [held] = await lab.listed()
    assert (held["schedule"]["held"], held["next_run_at"]) == ("owner_removed", None)

    taken = await save_schedule(lab, "alice", use_case_id)

    assert taken.status_code == 200
    assert (taken.json()["schedule"]["held"], taken.json()["schedule"]["owner_name"]) == (
        None,
        "Alice",
    )


async def test_a_workflow_held_for_a_former_operator_is_taken_over_only_by_an_operator(lab: Lab):
    use_case_id = await scheduled_workflow(lab, "alice")
    lost = await lab.call("carol", "PUT", "/api/v1/people/alice/operator", {"operator": False})
    assert lost.status_code == 200
    [held] = await lab.listed()
    assert held["schedule"]["held"] == "owner_not_an_operator"

    for user in ("alice", "bob"):
        refused = await save_schedule(lab, user, use_case_id)
        assert (refused.status_code, refused.json()) == (403, OPERATORS_ONLY), user
    assert (await save_schedule(lab, None, use_case_id)).status_code == 401
    [still] = await lab.listed()
    assert still["schedule"]["held"] == "owner_not_an_operator", "a refused save changes nothing"

    taken = await save_schedule(lab, "carol", use_case_id)
    assert (taken.status_code, taken.json()["schedule"]["held"]) == (200, None)
    assert taken.json()["schedule"]["owner_name"] == "Carol"


async def test_a_workflow_with_no_schedule_gets_one_and_a_paused_one_stays_paused(lab: Lab):
    use_case_id = await agent_workflow(lab)
    [none] = await lab.listed()
    assert (none["schedule"], none["next_run_at"]) == (None, None)
    assert (await lab.move("alice", "pause", use_case_id)).status_code == 200

    saved = await save_schedule(lab, "alice", use_case_id)

    assert saved.status_code == 200
    view = saved.json()
    assert (view["state"], view["next_run_at"]) == ("paused", None)
    assert (view["schedule"]["day"], view["schedule"]["owner_name"]) == ("monday", "Alice")
    resumed = await lab.move("alice", "resume", use_case_id)
    assert (resumed.status_code, resumed.json()["state"]) == (200, "on")


async def test_a_schedule_cannot_be_saved_for_a_workflow_that_is_gone_or_the_watchlist(lab: Lab):
    assert (await save_schedule(lab, "alice", "uc_nope")).status_code == 404
    use_case_id = await agent_workflow(lab)
    assert (await lab.move("alice", "delete", use_case_id)).status_code == 200
    gone = await save_schedule(lab, "alice", use_case_id)
    assert (gone.status_code, gone.json()) == (404, {"detail": "No such workflow"})

    watchlist_id = await watchlist_workflow(lab)
    refused = await save_schedule(lab, "alice", watchlist_id)
    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": "The Software watchlist’s schedule is saved on the Software page."},
    )


@pytest.mark.parametrize(
    "body", [{"day": "monday"}, {"day": "someday", "at": "09:00"}, {"day": "monday", "at": "09:03"}]
)
async def test_a_schedule_must_be_a_day_and_a_five_minute_time_in_singapore(lab: Lab, body: Any):
    use_case_id = await agent_workflow(lab)
    refused = await save_schedule(lab, "alice", use_case_id, body)
    assert refused.status_code == 422


class HeldSave:
    """Saves for real, but only once the test lets it. The builder has checked the workflow by
    then, so a delete can try to land before the schedule is stored."""

    def __init__(self, schedules: ScheduleBook) -> None:
        self._schedules = schedules
        self.reached = asyncio.Event()
        self.go = asyncio.Event()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._schedules, name)

    async def save(self, use_case_id: UseCaseId, schedule: Schedule, owner: Any) -> None:
        self.reached.set()
        await self.go.wait()
        await self._schedules.save(use_case_id, schedule, owner)


async def test_a_delete_waits_for_a_schedule_save_that_has_checked_the_workflow(lab: Lab):
    use_case_id = await agent_workflow(lab)
    held = HeldSave(ScheduleBook(lab.h.db))
    lab.app.state.builder = Builder(
        lab.h.db,
        lab.h.orchestrator,
        lab.app.state.watchlist,
        "http://localhost:8000",
        ModelConnected(),
        schedules=held,  # type: ignore[arg-type]
    )
    saving = asyncio.create_task(save_schedule(lab, "carol", use_case_id))
    await asyncio.wait_for(held.reached.wait(), 5)

    deleting = asyncio.create_task(lab.move("alice", "delete", use_case_id))
    await asyncio.sleep(0.3)
    assert not deleting.done(), "the delete landed between the check and the save"
    held.go.set()

    saved = await asyncio.wait_for(saving, 5)
    deleted = await asyncio.wait_for(deleting, 5)
    assert deleted.status_code == 200, deleted.text
    restored = await lab.move("alice", "restore", use_case_id)
    assert restored.json()["schedule"]["owner_name"] == "Carol", "the save landed first"
    # The save reads its answer once it has let go of the workflow, so the delete can land first.
    if saved.status_code == 404:
        assert saved.json() == {"detail": "No such workflow"}
    else:
        assert (saved.status_code, saved.json()["schedule"]["owner_name"]) == (200, "Carol")


async def test_many_saves_at_once_do_not_use_up_a_small_pool(lab: Lab, postgres: PostgresUrls):
    use_case_id = await agent_workflow(lab)
    small = Database(postgres.contexts, pool_size=2)
    await small.open()
    try:
        builder = Builder(
            small,
            lab.h.orchestrator,
            lab.app.state.watchlist,
            "http://localhost:8000",
            ModelConnected(),
        )
        body = UseCaseScheduleIn(day="monday", at="09:00", expected_version=1)
        saves = [builder.save_schedule(use_case_id, ALICE, body) for _ in range(6)]
        views = await asyncio.wait_for(asyncio.gather(*saves), 10)
    finally:
        await small.close()

    assert [getattr(view, "version", None) for view in views].count(2) == 1, (
        "the saves take turns, and only the first changes the schedule, so one version is made"
    )
    assert sum(isinstance(view, ChangedSince) for view in views) == 5, (
        "the others were made from version 1, so they change nothing"
    )


VERSIONS_PATH = "/api/v1/use-cases/{use_case_id}/versions"
UNDO_PATH = "/api/v1/use-cases/{use_case_id}/versions/{version}/undo"
EVERY_FRIDAY = {"day": "friday", "at": "17:30"}
CHANGED_SINCE = {
    "detail": "The workflow changed again since this version, so Undo would throw that change away."
}


def zoned(schedule: dict[str, str]) -> dict[str, str]:
    return {**schedule, "time_zone": "Asia/Singapore"}


async def versions(lab: Lab, use_case_id: str, user: str = "bob") -> httpx.Response:
    path = f"/api/v1/use-cases/{use_case_id}/versions"
    return await lab.call(user, "GET", path, template=VERSIONS_PATH)


async def undo(
    lab: Lab, user: str | None, use_case_id: str, version: int, body: Any = None
) -> httpx.Response:
    path = f"/api/v1/use-cases/{use_case_id}/versions/{version}/undo"
    return await lab.call(user, "POST", path, body, template=UNDO_PATH)


def changes(listed: httpx.Response) -> list[tuple[Any, ...]]:
    assert listed.status_code == 200, listed.text
    return [
        (v["version"], v["by"], v["via"], v["change"], v["undid"], v["running"])
        for v in listed.json()["versions"]
    ]


def moved(before: dict[str, str] | None, after: dict[str, str] | None) -> dict[str, Any]:
    return {
        "schedule": {
            "before": None if before is None else zoned(before),
            "after": None if after is None else zoned(after),
        }
    }


async def test_each_schedule_change_publishes_a_version_saying_who_where_and_what(lab: Lab):
    use_case_id = await agent_workflow(lab)
    [first] = await lab.listed()

    set_on_page = await save_schedule(lab, "carol", use_case_id)
    from_chat = await save_schedule(lab, "alice", use_case_id, {**EVERY_FRIDAY, "via": "chat"})

    assert (set_on_page.json()["version"], from_chat.json()["version"]) == (2, 3)
    assert changes(await versions(lab, use_case_id)) == [
        (3, "alice", "chat", moved(EVERY_MONDAY, EVERY_FRIDAY), None, True),
        (2, "carol", "page", moved(None, EVERY_MONDAY), None, False),
        (1, None, None, None, None, False),
    ]
    [listed] = await lab.listed()
    assert (listed["version"], listed["agents"], listed["plan"]) == (
        3,
        first["agents"],
        first["plan"],
    ), "a new version keeps the workflow's agents and steps"
    run_id = await start_run(lab, use_case_id)
    [run] = await lab.runs()
    assert (run["run_id"], run["use_case_version"]) == (run_id, 3)


async def test_saving_the_same_schedule_again_publishes_no_version_but_still_takes_it_over(
    lab: Lab,
):
    use_case_id = await scheduled_workflow(lab, "alice")

    again = await save_schedule(lab, "carol", use_case_id)

    assert (again.json()["version"], again.json()["schedule"]["owner_name"]) == (1, "Carol")
    assert changes(await versions(lab, use_case_id)) == [(1, None, None, None, None, True)]


async def test_undo_publishes_the_schedule_from_before_as_a_new_version_and_again_answers_the_same(
    lab: Lab,
):
    use_case_id = await scheduled_workflow(lab, "alice")
    await save_schedule(lab, "alice", use_case_id, {**EVERY_FRIDAY, "via": "chat"})

    undone = await undo(lab, "carol", use_case_id, 2, {"via": "chat"})

    assert undone.status_code == 200, undone.text
    view = undone.json()
    assert (view["version"], view["schedule"]["day"], view["schedule"]["at"]) == (
        3,
        "monday",
        "09:00",
    )
    assert view["schedule"]["owner_name"] == "Carol", "an Undo saves the schedule, as a save does"
    assert changes(await versions(lab, use_case_id))[:2] == [
        (3, "carol", "chat", moved(EVERY_FRIDAY, EVERY_MONDAY), 2, True),
        (2, "alice", "chat", moved(EVERY_MONDAY, EVERY_FRIDAY), None, False),
    ]
    again = await undo(lab, "alice", use_case_id, 2)
    assert (again.status_code, again.json()) == (200, view)
    assert len(changes(await versions(lab, use_case_id))) == 3, "asking again published nothing"
    assert await lab.runs() == [], "an Undo starts no run and asks for no approval"


async def test_undoing_a_first_schedule_leaves_the_workflow_with_none_again(lab: Lab):
    use_case_id = await agent_workflow(lab)
    await save_schedule(lab, "alice", use_case_id)

    undone = await undo(lab, "alice", use_case_id, 2)

    assert (undone.json()["schedule"], undone.json()["next_run_at"]) == (None, None)
    [newest, *_] = changes(await versions(lab, use_case_id))
    assert newest == (3, "alice", "page", moved(EVERY_MONDAY, None), 2, True)


async def test_undo_answers_409_once_a_later_version_exists_and_changes_nothing(lab: Lab):
    use_case_id = await scheduled_workflow(lab, "alice")
    await save_schedule(lab, "alice", use_case_id, EVERY_FRIDAY)
    await save_schedule(lab, "carol", use_case_id, {"day": "weekdays", "at": "08:00"})
    before = changes(await versions(lab, use_case_id))

    stale = await undo(lab, "alice", use_case_id, 2)

    assert (stale.status_code, stale.json()) == (409, CHANGED_SINCE)
    assert changes(await versions(lab, use_case_id)) == before
    [listed] = await lab.listed()
    assert (listed["schedule"]["day"], listed["schedule"]["owner_name"]) == ("weekdays", "Carol")
    undone = await undo(lab, "alice", use_case_id, 3)
    assert (undone.status_code, undone.json()["schedule"]["day"]) == (200, "friday")
    assert (await undo(lab, "alice", use_case_id, 3)).status_code == 200
    assert (await undo(lab, "alice", use_case_id, 2)).json() == CHANGED_SINCE


async def test_only_an_operator_undoes_and_anyone_signed_in_reads_the_versions(lab: Lab):
    use_case_id = await scheduled_workflow(lab, "alice")
    await save_schedule(lab, "alice", use_case_id, EVERY_FRIDAY)

    refused = await undo(lab, "bob", use_case_id, 2)
    assert (refused.status_code, refused.json()) == (403, OPERATORS_ONLY)
    assert (await undo(lab, None, use_case_id, 2)).status_code == 401
    assert (await versions(lab, use_case_id, "bob")).status_code == 200
    path = f"/api/v1/use-cases/{use_case_id}/versions"
    assert (await lab.call(None, "GET", path, template=VERSIONS_PATH)).status_code == 401
    [newest, *_] = changes(await versions(lab, use_case_id))
    assert newest[:2] == (2, "alice"), "a refused Undo publishes nothing"


async def test_undo_refuses_a_version_that_is_not_a_schedule_change_or_does_not_exist(lab: Lab):
    use_case_id = await scheduled_workflow(lab, "alice")
    first = await undo(lab, "alice", use_case_id, 1)
    assert (first.status_code, first.json()) == (
        409,
        {"detail": "Only a change of when the workflow runs can be undone."},
    )
    missing = await undo(lab, "alice", use_case_id, 7)
    assert (missing.status_code, missing.json()) == (404, {"detail": "No such version"})
    assert (await undo(lab, "alice", "uc_nope", 2)).status_code == 404
    assert (await versions(lab, "uc_nope")).status_code == 404

    await save_schedule(lab, "alice", use_case_id, EVERY_FRIDAY)
    assert (await lab.move("alice", "delete", use_case_id)).status_code == 200
    assert (await versions(lab, use_case_id)).status_code == 404
    gone = await undo(lab, "alice", use_case_id, 2)
    assert (gone.status_code, gone.json()) == (404, {"detail": "No such workflow"})


async def test_the_watchlist_keeps_its_own_versions_which_undo_leaves_alone(lab: Lab):
    use_case_id = await watchlist_workflow(lab)
    added = await lab.call("alice", "POST", "/api/v1/watchlist/software", REDIS)
    assert added.status_code == 201

    assert changes(await versions(lab, use_case_id)) == [
        (2, None, None, None, None, True),
        (1, None, None, None, None, False),
    ]
    refused = await undo(lab, "alice", use_case_id, 2)
    assert refused.status_code == 409
    [listed] = await lab.listed()
    assert listed["version"] == 2


class LostCommit:
    """Saves the schedule for real, then fails, as if the process died before the builder's
    transaction committed the version."""

    def __init__(self, schedules: ScheduleBook) -> None:
        self._schedules = schedules

    def __getattr__(self, name: str) -> Any:
        return getattr(self._schedules, name)

    async def save(self, use_case_id: UseCaseId, schedule: Schedule, owner: Any) -> None:
        await self._schedules.save(use_case_id, schedule, owner)
        raise ConnectionError("lost before the version committed")


async def test_a_retry_after_a_lost_version_commit_publishes_the_missing_version(lab: Lab):
    use_case_id = await scheduled_workflow(lab, "alice")
    await save_schedule(lab, "alice", use_case_id, EVERY_FRIDAY)
    losing = Builder(
        lab.h.db,
        lab.h.orchestrator,
        lab.app.state.watchlist,
        "http://localhost:8000",
        ModelConnected(),
        schedules=LostCommit(ScheduleBook(lab.h.db)),  # type: ignore[arg-type]
    )
    weekdays = {"day": "weekdays", "at": "08:00"}
    with pytest.raises(ConnectionError):
        await losing.save_schedule(
            use_case_id, CAROL, UseCaseScheduleIn(day="weekdays", at="08:00", expected_version=2)
        )
    [lost] = await lab.listed()
    assert (lost["version"], lost["schedule"]["day"]) == (2, "weekdays"), (
        "the schedule saved and the version did not"
    )

    retried = await save_schedule(lab, "carol", use_case_id, weekdays)

    assert retried.json()["version"] == 3
    assert changes(await versions(lab, use_case_id)) == [
        (3, "carol", "page", moved(EVERY_FRIDAY, weekdays), None, True),
        (2, "alice", "page", moved(EVERY_MONDAY, EVERY_FRIDAY), None, False),
        (1, None, None, None, None, False),
    ]
