"""When nobody answers (ADR 0076, sections 2 and 7): an Admin marks backup Approvers and sets when
the first reminder goes. The other Admins are told, and the settings history keeps it."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import httpx
import psycopg
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.db import Database
from platform_api.orchestration.nobody_answers import NobodyAnswers, OnlyAnAdmin
from platform_api.orchestration.people_store import People
from platform_api.shared import Role, SeedPerson, UserId
from tests.conftest import PostgresUrls, truncate_all
from tests.support import ALICE, BOB, CAROL, LOCAL_ENV

pytestmark = pytest.mark.anyio

SETTING = "/api/v1/settings/unanswered"
NOW = datetime(2026, 12, 14, 2, 0, tzinfo=UTC)
DAN = SeedPerson(UserId("dan"), "dan@example.test", "Dan", frozenset({Role.APPROVER, Role.ADMIN}))


@dataclass
class Lab:
    client: httpx.AsyncClient
    people: People
    settings: NobodyAnswers

    async def call(
        self, user: str, method: str, path: str, body: dict[str, Any] | None = None
    ) -> httpx.Response:
        return await self.client.request(method, path, json=body, headers={"X-Dev-User": user})

    async def view(self, user: str) -> dict[str, Any]:
        answer = await self.call(user, "GET", SETTING)
        assert answer.status_code == 200, answer.text
        return answer.json()

    async def mark(self, user: str, who: str, on: bool = True) -> httpx.Response:
        return await self.call(user, "PUT", f"{SETTING}/backups/{who}", {"backup": on})

    async def after(self, user: str, to: str) -> httpx.Response:
        return await self.call(user, "PUT", f"{SETTING}/remind-after", {"remind_after": to})

    async def history(self) -> list[dict[str, Any]]:
        answer = await self.call("carol", "GET", "/api/v1/settings/history")
        return [c for c in answer.json()["changes"] if c["area"] == "approval"]


@pytest.fixture
async def lab(postgres: PostgresUrls) -> AsyncIterator[Lab]:
    truncate_all(postgres.owner)
    db = Database(postgres.contexts, clock=lambda: NOW)
    await db.open()
    try:
        people = People(db)
        assert await people.seed_dev((*DEV_PEOPLE, DAN))
        app = create_app(LOCAL_ENV)
        app.state.people = people
        app.state.nobody_answers = settings = NobodyAnswers(db)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield Lab(client, people, settings)
    finally:
        await db.close()


def backups(view: dict[str, Any]) -> list[str]:
    return [a["display"] for a in view["approvers"] if a["backup"]]


async def test_it_starts_at_four_hours_with_no_backup_and_everyone_reads_it(lab: Lab):
    view = await lab.view("carol")
    assert view["remind_after"] == "4_hours"
    assert [a["display"] for a in view["approvers"]] == ["Alice", "Bob", "Dan"]
    assert backups(view) == []
    assert (view["you_can_change"], (await lab.view("bob"))["you_can_change"]) == (False, True)


async def test_only_an_admin_changes_them(lab: Lab):
    refused = [await lab.mark("carol", "dan"), await lab.after("carol", "1_day")]
    assert [r.status_code for r in refused] == [403, 403]
    view = await lab.view("alice")
    assert (view["remind_after"], backups(view), await lab.history()) == ("4_hours", [], [])


async def test_an_admin_whose_role_was_just_taken_away_changes_nothing(lab: Lab):
    """Their request was let in with the role they had. The People list no longer has it."""
    was_admin = replace(CAROL, roles=ALICE.roles)
    said = [
        await lab.settings.set_backup(was_admin, "dan", True),
        await lab.settings.set_remind_after(was_admin, "1_day"),
    ]
    assert said == [OnlyAnAdmin(), OnlyAnAdmin()]
    view = await lab.view("alice")
    assert (view["remind_after"], backups(view), await lab.history()) == ("4_hours", [], [])


async def test_each_change_is_kept_once_and_the_other_admins_are_told(lab: Lab):
    assert backups((await lab.mark("alice", "dan")).json()) == ["Dan"]
    assert (await lab.after("alice", "2_hours")).json()["remind_after"] == "2_hours"
    await lab.mark("alice", "dan")
    await lab.after("alice", "2_hours")

    said = [
        "Alice moved the first reminder to 2 working hours, from 4 working hours.",
        "Alice made Dan a backup Approver.",
    ]
    assert [c["summary"] for c in await lab.history()] == said, "a repeat changes nothing"
    assert [n.said for n in await lab.settings.news(BOB)] == said
    assert await lab.settings.news(ALICE) == [], "she made them"
    assert await lab.settings.news(CAROL) == [], "she is no Admin"

    newest, _ = await lab.settings.news(BOB)
    assert not await lab.settings.put_away(newest.id, ALICE), "it isn't hers"
    assert await lab.settings.put_away(newest.id, BOB)
    assert [n.said for n in await lab.settings.news(BOB)] == said[1:]
    dan = replace(BOB, user_id=UserId("dan"), display="Dan")
    assert len(await lab.settings.news(dan)) == 2, "each Admin puts away their own"


async def test_a_change_made_while_acting_names_who_was_really_acting_and_tells_them(lab: Lab):
    """On a test environment (ADR 0069, section 5)."""
    acting = replace(ALICE, real=BOB)
    await lab.settings.set_backup(acting, "dan", True)

    assert [c["by_real"] for c in await lab.history()] == ["bob"]
    assert [n.said for n in await lab.settings.news(ALICE)] == [
        "Alice made Dan a backup Approver. Bob was acting as Alice."
    ], "it was done in her name"
    assert await lab.settings.news(BOB) == []


async def test_a_backup_is_an_approver_and_the_mark_goes_with_the_role(lab: Lab):
    assert (await lab.mark("alice", "carol")).status_code == 409
    assert (await lab.mark("alice", "nobody")).status_code == 404
    await lab.mark("alice", "dan")

    await lab.people.remove_approver(ALICE, "dan")
    assert backups(await lab.view("alice")) == []
    with pytest.raises(psycopg.errors.CheckViolation):
        async with lab.settings.db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.people SET is_backup = true WHERE id = 'dan'"
            )


async def test_a_mark_gives_no_role_and_takes_none(lab: Lab):
    before = await lab.people.person(DAN.id)
    await lab.mark("alice", "dan")
    assert await lab.people.person(DAN.id) == before
    await lab.mark("bob", "dan", False)
    assert await lab.people.person(DAN.id) == before
    assert (await lab.history())[0]["summary"] == "Bob took Dan off the backup Approvers."
