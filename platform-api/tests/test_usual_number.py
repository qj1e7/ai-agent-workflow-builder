"""The usual number of records above which an Ask an Approver step asks (ADR 0070, section 5):
Admins set it under Team defaults, it starts at 20, and each change is kept with who made it and
the old and the new number."""

import asyncio
from dataclasses import replace
from typing import Any

import pytest

from platform_api.builder.team_defaults import NotAnAdmin
from platform_api.db import Database
from tests.support import ALICE, BOB, CAROL
from tests.test_checks_before_deploy import PlacesLab, places_lab

pytestmark = pytest.mark.anyio

__all__ = ["places_lab"]

URL = "/api/v1/settings/team-defaults"
ONLY_1_TO_100 = "Use a whole number from 1 to 100."


async def put(places_lab: PlacesLab, user: str, value: str | None) -> Any:
    return await places_lab.lab.call(user, "PUT", f"{URL}/ask_above", {"value": value})


async def read(places_lab: PlacesLab, user: str = "alice") -> dict[str, Any]:
    return (await places_lab.lab.call(user, "GET", URL)).json()


def row(view: dict[str, Any]) -> dict[str, Any]:
    return next(r for r in view["rows"] if r["key"] == "ask_above")


async def test_it_starts_at_20_and_everyone_signed_in_reads_it(places_lab: PlacesLab):
    shown = row(await read(places_lab, "carol"))

    assert (shown["label"], shown["value"], shown["words"]) == (
        "Records before an Approver is asked",
        "20",
        "The usual number for a new Ask an Approver step. A step can use another.",
    )
    assert (shown["choices"], shown["first_value"], shown["can_change"]) == ([], "20", False)
    assert row(await read(places_lab, "alice"))["can_change"] is True


async def test_a_change_keeps_who_made_it_and_the_old_and_the_new_number(places_lab: PlacesLab):
    """One list for every team default, newest first."""
    await places_lab.lab.call("alice", "PUT", f"{URL}/jira_project", {"value": "SUP"})
    changed = await put(places_lab, "bob", " 35 ")

    assert changed.status_code == 200, changed.text
    assert row(changed.json())["value"] == "35"
    number, project = changed.json()["changes"]
    assert (number["key"], number["label"]) == ("ask_above", "Records before an Approver is asked")
    assert (number["was"], number["value"], number["by"]) == ("20", "35", "Bob")
    assert number["summary"] == "Bob moved the records before an Approver is asked from 20 to 35."
    assert (project["key"], project["was"], project["value"], project["by"]) == (
        "jira_project",
        "MOCK",
        "SUP",
        "Alice",
    )


async def test_safety_two_changes_at_once_each_name_the_number_they_replaced(
    places_lab: PlacesLab,
):
    await asyncio.gather(put(places_lab, "alice", "30"), put(places_lab, "bob", "50"))

    changes = [(c["was"], c["value"]) for c in (await read(places_lab))["changes"]]
    assert changes in ([("30", "50"), ("20", "30")], [("50", "30"), ("20", "50")])


async def test_the_same_number_saved_twice_at_once_is_one_change(places_lab: PlacesLab):
    await asyncio.gather(*(put(places_lab, who, "60") for who in ("alice", "bob")))

    assert len((await read(places_lab))["changes"]) == 1


async def test_saving_the_number_it_has_keeps_no_change(places_lab: PlacesLab):
    assert (await put(places_lab, "alice", "20")).json()["changes"] == []


@pytest.mark.parametrize(
    "typed", ["0", "101", "150", "-5", "12.5", "twenty", "", "٢٠", "1e1", None]
)
async def test_anything_but_a_whole_number_from_1_to_100_is_refused_and_nothing_changes(
    places_lab: PlacesLab, typed: str | None
):
    refused = await put(places_lab, "alice", typed)

    assert (refused.status_code, refused.json()["detail"]) == (409, ONLY_1_TO_100)
    after = await read(places_lab)
    assert (row(after)["value"], after["changes"]) == ("20", [])


@pytest.mark.parametrize("edge", ["1", "100"])
async def test_both_ends_are_taken(places_lab: PlacesLab, edge: str):
    assert row((await put(places_lab, "alice", edge)).json())["value"] == edge


async def test_safety_only_an_admin_changes_the_usual_number(places_lab: PlacesLab, db: Database):
    refused = await put(places_lab, "carol", "100")
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        "Only an Admin can change Settings.",
    )
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_admin = false WHERE id = 'alice'"
        )
    # Alice's request read her as an Admin, and her role ended before the write.
    assert await places_lab.defaults.change("ask_above", "100", ALICE) == NotAnAdmin()

    after = await read(places_lab)
    assert (row(after)["value"], after["changes"]) == ("20", [])


async def test_safety_acting_as_an_operator_an_admin_can_t_change_it(places_lab: PlacesLab):
    """Act as (ADR 0069, section 5): the rules read the chosen person's roles."""
    acting = replace(CAROL, real=ALICE)
    assert await places_lab.defaults.change("ask_above", "100", acting) == NotAnAdmin()
    assert row(await read(places_lab))["value"] == "20"


async def test_a_change_made_while_acting_names_who_was_really_acting(
    places_lab: PlacesLab, db: Database
):
    await places_lab.defaults.change("ask_above", "35", replace(BOB, real=ALICE))

    [kept] = (await read(places_lab))["changes"]
    assert kept["by"] == "Alice, acting as Bob"
    assert kept["summary"].startswith("Alice, acting as Bob, moved the records")
    async with db.connection("builder") as conn:
        [stored] = await (
            await conn.execute(
                "SELECT changed_by, changed_by_real FROM builder.team_default_changes"
            )
        ).fetchall()
    assert (stored["changed_by"], stored["changed_by_real"]) == ("bob", "alice")


async def test_a_platform_from_before_gets_20_at_its_next_start(
    places_lab: PlacesLab, db: Database
):
    async with db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.team_defaults SET value = NULL WHERE key = 'ask_above'"
        )
    assert row(await read(places_lab))["value"] == "20"
    await put(places_lab, "alice", "35")

    await places_lab.defaults.seed("MOCK")

    assert row(await read(places_lab))["value"] == "35", "a start never puts it back"
