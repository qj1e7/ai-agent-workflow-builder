from collections.abc import AsyncIterator, Mapping
from datetime import timedelta
from typing import Any

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder import Watchlist
from platform_api.builder.lifecycle import RESTORE_WINDOW
from platform_api.db import Database
from platform_api.orchestration import (
    Checked,
    CouldNotCheck,
    Given,
    ScheduleBook,
    SoftwareFacts,
    Standing,
    WatchlistStanding,
)
from platform_api.orchestration.people_store import People
from platform_api.shared import RunId, SoftwareId, UseCaseId
from tests.conftest import PostgresUrls, truncate_all
from tests.declared import FakeConnections
from tests.support import LOCAL_ENV, NOW, MovingClock

pytestmark = pytest.mark.anyio

ALICE = {"X-Dev-User": "alice"}
BOB = {"X-Dev-User": "bob"}
CAROL = {"X-Dev-User": "carol"}
STEP_KEY = {"X-Step-Key": LOCAL_ENV["STEP_KEY"]}
LANGGRAPH = {"name": "LangGraph", "repo": "langchain-ai/langgraph", "our_version": "1.2.14"}
REDIS = {"name": "Redis", "repo": "redis/redis"}


class NothingLearned:
    async def standings(
        self, use_case_id: UseCaseId, given: Mapping[SoftwareId, Given | None]
    ) -> WatchlistStanding:
        return WatchlistStanding(
            {
                software_id: Standing(SoftwareFacts(typed, None, None, None), "not_checked")
                for software_id, typed in given.items()
            },
            None,
        )


async def people_in(db: Database) -> People:
    """The People list in the database, as the platform runs it: sign-in reads it, and so does
    each schedule's view of its owner."""
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    return people


class Renamed:
    """The latest check read each software, and GitHub answered with another name for FastAPI."""

    def __init__(self, name: str | None = "fastapi/fastapi", not_found: bool = False) -> None:
        self.name = name
        self.not_found = not_found

    async def standings(
        self, use_case_id: UseCaseId, given: Mapping[SoftwareId, Given | None]
    ) -> WatchlistStanding:
        run = RunId("run_1")
        check = (
            CouldNotCheck(
                run,
                NOW,
                "GitHub couldn’t find that repository, or its key can’t see it.",
                None,
                None,
                True,
            )
            if self.not_found
            else Checked(run, NOW, "0.115.1", self.name)
        )
        return WatchlistStanding(
            {
                software_id: Standing(
                    SoftwareFacts(typed, check, None, None),
                    "cant_check" if self.not_found else "behind",
                )
                for software_id, typed in given.items()
            },
            None,
        )


@pytest.fixture
async def client(db: Database) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(LOCAL_ENV)
    app.state.people = await people_in(db)
    app.state.watchlist = Watchlist(db, NothingLearned(), ScheduleBook(db))
    app.state.connections = FakeConnections()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


OLD_FASTAPI = {"name": "FastAPI", "repo": "tiangolo/fastapi", "our_version": "0.114.0"}


@pytest.fixture
async def renamed_client(
    postgres: PostgresUrls, clock: MovingClock
) -> AsyncIterator[tuple[httpx.AsyncClient, Renamed]]:
    truncate_all(postgres.owner)
    database = Database(postgres.contexts, clock=clock)
    await database.open()
    app = create_app(LOCAL_ENV)
    app.state.people = await people_in(database)
    facts = Renamed()
    app.state.watchlist = Watchlist(database, facts, ScheduleBook(database))
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c, facts
    finally:
        await database.close()


@pytest.fixture
def clock() -> MovingClock:
    return MovingClock()


@pytest.fixture
async def timed_client(
    postgres: PostgresUrls, clock: MovingClock
) -> AsyncIterator[httpx.AsyncClient]:
    truncate_all(postgres.owner)
    database = Database(postgres.contexts, clock=clock)
    await database.open()
    app = create_app(LOCAL_ENV)
    app.state.people = await people_in(database)
    app.state.watchlist = Watchlist(database, NothingLearned(), ScheduleBook(database))
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        await database.close()


async def test_the_watchlist_is_null_until_software_is_added_then_lists_it(
    client: httpx.AsyncClient,
):
    empty = await client.get("/api/v1/watchlist", headers=BOB)
    assert (empty.status_code, empty.json()) == (200, {"watchlist": None})

    added = await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    assert added.status_code == 201
    view = added.json()
    assert view["version"] == 1 and view["ticket_project"] == "MOCK"
    [row] = view["software"]
    assert (row["name"], row["our_version"], row["status"], row["added_by"]) == (
        "LangGraph",
        "1.2.14",
        "not_checked",
        "alice",
    )
    assert row["our_version_source"]["kind"] == "given"
    assert view["last_check"] is None
    assert (view["schedule"]["day"], view["schedule"]["at"], view["schedule"]["owner"]) == (
        "monday",
        "09:00",
        "alice",
    )

    again = await client.get("/api/v1/watchlist", headers=BOB)
    assert again.json() == {"watchlist": view}


async def test_our_version_may_start_with_v_as_release_tags_often_do(client: httpx.AsyncClient):
    pydantic = {"name": "Pydantic", "repo": "pydantic/pydantic", "our_version": "v2.0.0"}
    added = await client.post("/api/v1/watchlist/software", json=pydantic, headers=ALICE)
    assert added.status_code == 201
    [row] = added.json()["software"]
    assert (row["our_version"], row["our_version_source"]["kind"]) == ("v2.0.0", "given")


async def test_a_repository_watched_twice_is_a_409(client: httpx.AsyncClient):
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    r = await client.post(
        "/api/v1/watchlist/software", json={**LANGGRAPH, "name": "Again"}, headers=ALICE
    )
    assert r.status_code == 409
    assert r.json() == {"detail": "langchain-ai/langgraph is already watched"}


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({**LANGGRAPH, "name": "  "}, "name"),
        ({**LANGGRAPH, "name": "x" * 81}, "name"),
        ({**LANGGRAPH, "repo": "langgraph"}, "repo"),
        ({**LANGGRAPH, "repo": "owner/.."}, "repo"),
        ({**LANGGRAPH, "our_version": "vv1.2.14"}, "our_version"),
        ({**LANGGRAPH, "our_version": "v1.2.14b2"}, "our_version"),
        ({**LANGGRAPH, "our_version": "1.2"}, "our_version"),
        ({**LANGGRAPH, "colour": "red"}, "colour"),
        ({"repo": "redis/redis"}, "name"),
    ],
)
async def test_a_field_problem_is_a_422_naming_the_field(
    client: httpx.AsyncClient, body: dict[str, str], field: str
):
    r = await client.post("/api/v1/watchlist/software", json=body, headers=ALICE)
    assert r.status_code == 422
    assert [problem["loc"][-1] for problem in r.json()["detail"]] == [field]
    assert (await client.get("/api/v1/watchlist", headers=ALICE)).json() == {"watchlist": None}


async def test_removing_software_answers_the_list_that_is_left(client: httpx.AsyncClient):
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    both = (await client.post("/api/v1/watchlist/software", json=REDIS, headers=ALICE)).json()
    langgraph = next(row["id"] for row in both["software"] if row["name"] == "LangGraph")
    left = await client.delete(f"/api/v1/watchlist/software/{langgraph}", headers=ALICE)
    assert left.status_code == 200
    assert left.json()["version"] == 3
    assert [row["name"] for row in left.json()["software"]] == ["Redis"]
    gone = await client.delete(f"/api/v1/watchlist/software/{langgraph}", headers=ALICE)
    assert (gone.status_code, gone.json()) == (404, {"detail": "No such watched software"})


async def test_restoring_puts_removed_software_back_with_the_same_id_once(
    client: httpx.AsyncClient,
):
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    both = (await client.post("/api/v1/watchlist/software", json=REDIS, headers=ALICE)).json()
    langgraph = next(row for row in both["software"] if row["name"] == "LangGraph")
    await client.delete(f"/api/v1/watchlist/software/{langgraph['id']}", headers=ALICE)

    back = await client.post(f"/api/v1/watchlist/software/{langgraph['id']}/restore", headers=CAROL)
    assert back.status_code == 200
    assert back.json()["version"] == 4
    assert next(row for row in back.json()["software"] if row["id"] == langgraph["id"]) == langgraph
    again = await client.post(
        f"/api/v1/watchlist/software/{langgraph['id']}/restore", headers=ALICE
    )
    assert (again.status_code, again.json()) == (200, back.json())


async def test_restoring_is_allowed_for_a_day_after_the_removal_then_a_410_in_plain_words(
    timed_client: httpx.AsyncClient, clock: MovingClock
):
    first = await timed_client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    old = first.json()["software"][0]["id"]
    await timed_client.delete(f"/api/v1/watchlist/software/{old}", headers=ALICE)
    clock.now += RESTORE_WINDOW
    inside = await timed_client.post(f"/api/v1/watchlist/software/{old}/restore", headers=ALICE)
    assert inside.status_code == 200
    assert [row["id"] for row in inside.json()["software"]] == [old]

    await timed_client.delete(f"/api/v1/watchlist/software/{old}", headers=ALICE)
    clock.now += RESTORE_WINDOW + timedelta(seconds=1)
    late = await timed_client.post(f"/api/v1/watchlist/software/{old}/restore", headers=CAROL)
    assert (late.status_code, late.json()) == (
        410,
        {"detail": "This software was removed more than a day ago, so it can’t be put back."},
    )
    view = (await timed_client.get("/api/v1/watchlist", headers=ALICE)).json()["watchlist"]
    assert view["software"] == []


async def test_restoring_unknown_software_is_a_404_and_a_repository_added_again_a_409(
    client: httpx.AsyncClient,
):
    never = await client.post("/api/v1/watchlist/software/sw_nope/restore", headers=ALICE)
    assert (never.status_code, never.json()) == (
        404,
        {"detail": "This software was never on the watchlist"},
    )
    first = (await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)).json()
    old = first["software"][0]["id"]
    await client.delete(f"/api/v1/watchlist/software/{old}", headers=ALICE)
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    clash = await client.post(f"/api/v1/watchlist/software/{old}/restore", headers=ALICE)
    assert clash.status_code == 409
    assert clash.json() == {
        "detail": "langchain-ai/langgraph was added again after it was removed, "
        "so the removed entry cannot come back"
    }


async def test_only_an_operator_changes_the_list_and_anyone_signed_in_reads_it(
    client: httpx.AsyncClient,
):
    assert (await client.get("/api/v1/watchlist")).status_code == 401
    refused = await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=BOB)
    assert refused.status_code == 403
    assert (await client.delete("/api/v1/watchlist/software/sw_x", headers=BOB)).status_code == 403
    restore = await client.post("/api/v1/watchlist/software/sw_x/restore", headers=BOB)
    assert restore.status_code == 403
    assert (await client.get("/api/v1/watchlist", headers=BOB)).json() == {"watchlist": None}


async def test_the_first_add_saves_the_default_schedule_for_the_person_who_added(
    client: httpx.AsyncClient,
):
    created = await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=CAROL)
    schedule = created.json()["schedule"]
    assert schedule["owner"] == "carol" and schedule["owner_name"] == "Carol"
    assert (schedule["day"], schedule["at"], schedule["time_zone"]) == (
        "monday",
        "09:00",
        "Asia/Singapore",
    )
    assert schedule["next_at"] is None, "on the shared run workflow it starts no check"

    second = await client.post("/api/v1/watchlist/software", json=REDIS, headers=ALICE)
    assert second.json()["schedule"] == schedule, "a later add leaves the schedule and its owner"


async def version_now(client: httpx.AsyncClient) -> dict[str, int]:
    """The watchlist's version as a page that has just read it holds it."""
    found = (await client.get("/api/v1/watchlist", headers=ALICE)).json()["watchlist"]
    return {"expected_version": found["version"]}


async def from_version_now(client: httpx.AsyncClient, body: dict[str, str]) -> dict[str, Any]:
    return {**body, **await version_now(client)}


async def test_saving_a_schedule_makes_the_caller_its_owner_and_answers_the_watchlist(
    client: httpx.AsyncClient,
):
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=CAROL)
    saved = await client.put(
        "/api/v1/watchlist/schedule",
        json=await from_version_now(client, {"day": "every_day", "at": "06:30"}),
        headers=ALICE,
    )
    assert saved.status_code == 200
    view = saved.json()
    assert [row["name"] for row in view["software"]] == ["LangGraph"]
    schedule = view["schedule"]
    assert (schedule["day"], schedule["at"], schedule["owner"]) == ("every_day", "06:30", "alice")
    assert schedule["next_at"] is None, "on the shared run workflow it starts no check"
    got = await client.get("/api/v1/watchlist", headers=BOB)
    assert got.json() == {"watchlist": view}


async def test_a_schedule_whose_owner_left_the_list_is_held_until_an_operator_saves_it_again(
    client: httpx.AsyncClient,
):
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=CAROL)
    assert (await client.delete("/api/v1/people/carol", headers=ALICE)).status_code == 204

    held = (await client.get("/api/v1/watchlist", headers=BOB)).json()["watchlist"]["schedule"]

    assert (held["owner"], held.get("held"), held["next_at"]) == ("carol", "owner_removed", None)
    taken = await client.put(
        "/api/v1/watchlist/schedule",
        json=await from_version_now(client, {"day": "monday", "at": "09:00"}),
        headers=ALICE,
    )
    assert taken.status_code == 200
    schedule = taken.json()["schedule"]
    assert (schedule["owner"], schedule["owner_name"], schedule["held"]) == ("alice", "Alice", None)
    assert schedule["next_at"] is None, "on the shared run workflow it starts no check"


async def test_a_schedule_whose_owner_is_now_only_an_approver_is_held_and_they_cannot_take_it_back(
    client: httpx.AsyncClient,
):
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    lost = await client.put(
        "/api/v1/people/alice/operator", json={"operator": False}, headers=CAROL
    )
    assert lost.status_code == 200

    held = (await client.get("/api/v1/watchlist", headers=BOB)).json()["watchlist"]["schedule"]

    assert (held["owner"], held.get("held"), held["next_at"]) == (
        "alice",
        "owner_not_an_operator",
        None,
    )
    body = await from_version_now(client, {"day": "friday", "at": "17:00"})
    assert (
        await client.put("/api/v1/watchlist/schedule", json=body, headers=ALICE)
    ).status_code == 403
    taken = (await client.put("/api/v1/watchlist/schedule", json=body, headers=CAROL)).json()
    assert (taken["schedule"]["owner"], taken["schedule"]["held"]) == ("carol", None)
    assert taken["schedule"]["next_at"] is None, "on the shared run workflow it starts no check"


async def test_turning_the_schedule_off_leaves_null_and_saving_again_turns_it_on(
    client: httpx.AsyncClient,
):
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    known = await version_now(client)
    off = await client.delete("/api/v1/watchlist/schedule", params=known, headers=CAROL)
    assert (off.status_code, off.json()["schedule"]) == (200, None)
    again = await client.delete("/api/v1/watchlist/schedule", params=known, headers=CAROL)
    assert (again.status_code, again.json()["schedule"]) == (200, None)
    await client.post("/api/v1/watchlist/software", json=REDIS, headers=ALICE)
    assert (await client.get("/api/v1/watchlist", headers=ALICE)).json()["watchlist"][
        "schedule"
    ] is None, "adding more software does not bring a turned off schedule back"
    on = await client.put(
        "/api/v1/watchlist/schedule",
        json=await from_version_now(client, {"day": "friday", "at": "17:00"}),
        headers=CAROL,
    )
    assert on.json()["schedule"]["owner"] == "carol"


async def test_a_schedule_needs_a_watchlist_and_an_operator(client: httpx.AsyncClient):
    body = {"day": "monday", "at": "09:00", "expected_version": 1}
    known = {"expected_version": 1}
    assert (
        await client.put("/api/v1/watchlist/schedule", json=body, headers=ALICE)
    ).status_code == 404
    off = await client.delete("/api/v1/watchlist/schedule", params=known, headers=ALICE)
    assert off.status_code == 404
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    assert (
        await client.put("/api/v1/watchlist/schedule", json=body, headers=BOB)
    ).status_code == 403
    off = await client.delete("/api/v1/watchlist/schedule", params=known, headers=BOB)
    assert off.status_code == 403
    assert (await client.put("/api/v1/watchlist/schedule", json=body)).status_code == 401


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"day": "monday", "at": "09:03"}, "at"),
        ({"day": "monday", "at": "9:00"}, "at"),
        ({"day": "monday", "at": "24:00"}, "at"),
        ({"day": "monday", "at": "09:60"}, "at"),
        ({"day": "monday", "at": "09:00:00"}, "at"),
        ({"day": "someday", "at": "09:00"}, "day"),
        ({"day": "Monday", "at": "09:00"}, "day"),
        ({"at": "09:00"}, "day"),
        ({"day": "monday"}, "at"),
    ],
)
async def test_a_bad_day_or_time_is_a_422_naming_the_field(
    client: httpx.AsyncClient, body: dict[str, str], field: str
):
    await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    r = await client.put(
        "/api/v1/watchlist/schedule", json=await from_version_now(client, body), headers=ALICE
    )
    assert r.status_code == 422
    assert [problem["loc"][-1] for problem in r.json()["detail"]] == [field]


async def test_the_row_carries_the_name_github_gave_and_the_new_address_replaces_the_saved_one(
    renamed_client: tuple[httpx.AsyncClient, Renamed],
):
    client, _ = renamed_client
    added = await client.post("/api/v1/watchlist/software", json=OLD_FASTAPI, headers=ALICE)
    row = added.json()["software"][0]
    assert (row["source"]["ref"], row["moved_to"], row["not_found"]) == (
        "tiangolo/fastapi",
        "fastapi/fastapi",
        False,
    )
    url = f"/api/v1/watchlist/software/{row['id']}/address"
    asked = {"repo": "fastapi/fastapi"}
    wrong = await client.post(url, json={"repo": "evil/repo"}, headers=ALICE)
    assert wrong.status_code == 409

    done = await client.post(url, json=asked, headers=CAROL)
    assert done.status_code == 200
    view = done.json()
    assert view["version"] == 2
    [switched] = view["software"]
    assert (switched["id"], switched["source"]["ref"], switched["moved_to"]) == (
        row["id"],
        "fastapi/fastapi",
        None,
    )
    assert switched["our_version"] == "0.114.0"
    assert (await client.post(url, json=asked, headers=ALICE)).json() == view

    back = await client.post(url + "/undo", json={"repo": "tiangolo/fastapi"}, headers=CAROL)
    assert back.status_code == 200
    [undone] = back.json()["software"]
    assert (undone["source"]["ref"], undone["moved_to"]) == ("tiangolo/fastapi", "fastapi/fastapi")


async def test_only_an_operator_may_use_the_new_address_or_put_it_back(
    renamed_client: tuple[httpx.AsyncClient, Renamed],
):
    client, _ = renamed_client
    row = (await client.post("/api/v1/watchlist/software", json=OLD_FASTAPI, headers=ALICE)).json()[
        "software"
    ][0]
    url = f"/api/v1/watchlist/software/{row['id']}/address"
    body = {"repo": "fastapi/fastapi"}
    assert (await client.post(url, json=body)).status_code == 401
    assert (await client.post(url, json=body, headers=BOB)).status_code == 403
    assert (await client.post(url + "/undo", json=body, headers=BOB)).status_code == 403
    view = (await client.get("/api/v1/watchlist", headers=BOB)).json()["watchlist"]
    assert view["version"] == 1 and view["software"][0]["source"]["ref"] == "tiangolo/fastapi"


async def test_a_repository_github_cannot_find_offers_no_new_address(
    renamed_client: tuple[httpx.AsyncClient, Renamed],
):
    client, facts = renamed_client
    facts.not_found = True
    row = (await client.post("/api/v1/watchlist/software", json=OLD_FASTAPI, headers=ALICE)).json()[
        "software"
    ][0]
    assert (row["not_found"], row["moved_to"], row["status"]) == (True, None, "cant_check")
    url = f"/api/v1/watchlist/software/{row['id']}/address"
    refused = await client.post(url, json={"repo": "fastapi/fastapi"}, headers=ALICE)
    assert refused.status_code == 409


async def test_putting_back_an_address_more_than_a_day_after_the_switch_is_a_410(
    renamed_client: tuple[httpx.AsyncClient, Renamed], clock: MovingClock
):
    client, _ = renamed_client
    row = (await client.post("/api/v1/watchlist/software", json=OLD_FASTAPI, headers=ALICE)).json()[
        "software"
    ][0]
    url = f"/api/v1/watchlist/software/{row['id']}/address"
    await client.post(url, json={"repo": "fastapi/fastapi"}, headers=ALICE)
    clock.now += RESTORE_WINDOW + timedelta(seconds=1)
    late = await client.post(url + "/undo", json={"repo": "tiangolo/fastapi"}, headers=ALICE)
    assert late.status_code == 410
    never = await client.post(url + "/undo", json={"repo": "evil/repo"}, headers=ALICE)
    assert never.status_code == 409
