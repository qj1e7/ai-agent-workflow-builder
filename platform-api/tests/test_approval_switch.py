"""The approval switch (ADR 0061, section 2, as ADR 0069, section 4, narrows it). On by default.
An Admin changes it. Turning approval on happens at once. Turning it off waits until a second
Admin, never the asker, confirms. A request to turn it off ends after 24 hours, when its asker
stops being an Admin, or when anyone turns approval on. Each change is in the settings history,
and GET /api/v1/me tells everyone who turned it off, who confirmed it, and when."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import psycopg
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.db import Database
from platform_api.orchestration.approval_switch import ApprovalSwitch, OnlyAnAdmin
from platform_api.orchestration.people_store import People
from platform_api.shared import Principal
from tests.conftest import PostgresUrls, truncate_all
from tests.declared import declared_status
from tests.support import LOCAL_ENV
from tests.test_people_http import model_settings_for

pytestmark = pytest.mark.anyio

APPROVAL = "/api/v1/settings/approval"
OFF = {"on": False, "confirmed": True}
ON = {"on": True}
NOW = datetime(2026, 12, 15, 2, 0, tzinfo=UTC)
DECISIONS = "/api/v1/confirmations/{confirmation_id}/decisions"


class Lab:
    def __init__(
        self, client: httpx.AsyncClient, app: Any, db: Database, clock: dict[str, datetime]
    ) -> None:
        self.client = client
        self.app = app
        self.db = db
        self.clock = clock

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.client.request(method, path, headers={"X-Dev-User": user}, json=body)

    async def view(self, user: str) -> dict[str, Any]:
        seen = await self.call(user, "GET", APPROVAL)
        assert seen.status_code == 200, seen.text
        return seen.json()

    async def ask_off(self, user: str) -> dict[str, Any]:
        asked = await self.call(user, "PUT", APPROVAL, OFF)
        assert asked.status_code == 200, asked.text
        waiting = asked.json()["waiting"]
        assert waiting is not None
        return waiting

    async def decide(self, user: str, waiting: dict[str, Any], verdict: str) -> httpx.Response:
        return await self.call(
            user,
            "POST",
            f"/api/v1/confirmations/{waiting['confirmation_id']}/decisions",
            {"verdict": verdict, "digest": waiting["digest"]},
        )

    async def turned_off(self, asker: str = "bob", confirmer: str = "alice") -> None:
        waiting = await self.ask_off(asker)
        confirmed = await self.decide(confirmer, waiting, "confirm")
        assert confirmed.status_code == 201, confirmed.text

    async def history(self) -> list[dict[str, Any]]:
        answer = await self.call("carol", "GET", "/api/v1/settings/history")
        assert answer.status_code == 200, answer.text
        return [c for c in answer.json()["changes"] if c["area"] == "approval"]

    async def needs_you(self, user: str) -> list[dict[str, Any]]:
        answer = await self.call(user, "GET", "/api/v1/confirmations")
        assert answer.status_code == 200, answer.text
        return answer.json()["confirmations"]


@pytest.fixture
async def lab(postgres: PostgresUrls) -> AsyncIterator[Lab]:
    truncate_all(postgres.owner)
    clock = {"now": NOW}
    db = Database(postgres.contexts, clock=lambda: clock["now"])
    await db.open()
    try:
        people = People(db)
        assert await people.seed_dev(DEV_PEOPLE)
        app = create_app(LOCAL_ENV)
        app.state.people = people
        app.state.approval_switch = ApprovalSwitch(db, people)
        app.state.model_settings = model_settings_for(db, people)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield Lab(client, app, db, clock)
    finally:
        await db.close()


async def test_it_is_on_by_default_for_everyone_and_only_an_admin_is_offered_it(lab: Lab):
    for user, can in (("alice", True), ("bob", True), ("carol", False)):
        assert await lab.view(user) == {
            "on": True,
            "last_change": None,
            "you_can_change": can,
            "waiting": None,
        }
    me = await lab.call("carol", "GET", "/api/v1/me")
    assert me.json()["approval_off"] is None


async def test_turning_it_off_waits_for_a_second_admin(lab: Lab):
    asked = await lab.call("bob", "PUT", APPROVAL, OFF)
    assert asked.status_code == 200, asked.text
    declared_status(lab.app, "PUT", APPROVAL, asked)
    view = asked.json()
    assert (view["on"], view["last_change"]) == (True, None)
    waiting = view["waiting"]
    assert (waiting["asked_by"], waiting["asked_by_name"], waiting["why_not"]) == (
        "bob",
        "Bob",
        "you_asked",
    )
    assert datetime.fromisoformat(waiting["ends_at"]) == NOW + timedelta(hours=24)
    assert (await lab.call("carol", "GET", "/api/v1/me")).json()["approval_off"] is None
    as_alice = (await lab.view("alice"))["waiting"]
    assert (as_alice["you_can_decide"], as_alice["why_not"]) == (True, None)
    as_carol = (await lab.view("carol"))["waiting"]
    assert (as_carol["you_can_decide"], as_carol["why_not"]) == (False, "not_an_admin")
    assert [(c["by"], c["summary"]) for c in await lab.history()] == [
        ("bob", "Bob asked to turn approval off. Another Admin must confirm within 24 hours.")
    ]


async def test_the_request_goes_to_the_admins_needs_you(lab: Lab):
    waiting = await lab.ask_off("bob")
    [listed] = await lab.needs_you("alice")
    assert (listed["kind"], listed["summary"], listed["confirmation_id"]) == (
        "approval_off",
        "Turn approval off",
        waiting["confirmation_id"],
    )
    assert (listed["you_can_decide"], listed["ends_at"] is not None) == (True, True)
    [as_bob] = await lab.needs_you("bob")
    assert as_bob["why_not"] == "you_asked"


async def test_the_asker_never_confirms_it(lab: Lab):
    waiting = await lab.ask_off("bob")
    mine = await lab.decide("bob", waiting, "confirm")
    assert (mine.status_code, mine.json()["refusal"]) == (403, "you_asked")
    declared_status(lab.app, "POST", DECISIONS, mine)
    asking_again = await lab.call("bob", "PUT", APPROVAL, OFF)
    assert asking_again.json()["waiting"]["confirmation_id"] == waiting["confirmation_id"]
    other = await lab.call("alice", "PUT", APPROVAL, OFF)
    assert (other.status_code, other.json()["detail"]) == (
        409,
        "Another Admin already asked to turn approval off. Confirm their request, or keep "
        "approval on.",
    )
    declared_status(lab.app, "PUT", APPROVAL, other)
    assert (await lab.view("carol"))["on"] is True


async def test_an_operator_or_approver_who_is_no_admin_cannot_confirm_it(lab: Lab):
    waiting = await lab.ask_off("bob")
    refused = await lab.decide("carol", waiting, "confirm")
    assert (refused.status_code, refused.json()["refusal"]) == (403, "not_an_admin")
    assert (await lab.view("carol"))["on"] is True


async def test_a_second_admin_confirms_and_the_banner_and_history_name_both(lab: Lab):
    waiting = await lab.ask_off("bob")
    confirmed = await lab.decide("alice", waiting, "confirm")
    assert confirmed.status_code == 201, confirmed.text
    assert (confirmed.json()["kind"], confirmed.json()["decided_by"]) == ("approval_off", "alice")
    declared_status(lab.app, "POST", DECISIONS, confirmed)
    view = await lab.view("carol")
    assert (view["on"], view["waiting"]) == (False, None)
    last = view["last_change"]
    assert (last["by"], last["by_name"], last["confirmed_by"], last["confirmed_by_name"]) == (
        "bob",
        "Bob",
        "alice",
        "Alice",
    )
    for user in ("alice", "bob", "carol"):
        me = (await lab.call(user, "GET", "/api/v1/me")).json()
        assert me["approval_off"] == last, user
    newest = (await lab.history())[0]
    assert (newest["by"], newest["confirmed_by"], newest["confirmation_id"]) == (
        "bob",
        "alice",
        waiting["confirmation_id"],
    )
    assert newest["summary"] == (
        "Alice confirmed turning approval off, as Bob asked. Deploy to live no longer waits for "
        "an Approver."
    )
    twice = await lab.decide("alice", waiting, "confirm")
    assert (twice.status_code, twice.json()["refusal"]) == (409, "already_decided")


async def test_not_now_keeps_approval_on(lab: Lab):
    waiting = await lab.ask_off("bob")
    declined = await lab.decide("alice", waiting, "not_now")
    assert declined.status_code == 201, declined.text
    assert await lab.view("carol") == {
        "on": True,
        "last_change": None,
        "you_can_change": False,
        "waiting": None,
    }
    assert (await lab.history())[0]["summary"] == (
        "Alice said not now to turning approval off, as Bob asked."
    )
    assert (await lab.ask_off("alice"))["asked_by"] == "alice"


async def test_turning_it_off_without_the_confirm_is_refused_and_logs_nothing(lab: Lab):
    for body in ({"on": False}, {"on": False, "confirmed": False}):
        refused = await lab.call("bob", "PUT", APPROVAL, body)
        assert refused.status_code == 409, refused.text
        declared_status(lab.app, "PUT", APPROVAL, refused)
    assert (await lab.view("bob"))["waiting"] is None
    assert await lab.history() == []


async def test_an_operator_or_approver_who_is_no_admin_is_refused_either_way(lab: Lab):
    refused = await lab.call("carol", "PUT", APPROVAL, OFF)
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"] == "Only an Admin can change Settings."
    declared_status(lab.app, "PUT", APPROVAL, refused)
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "INSERT INTO orchestration.people (id, email, display, is_operator, is_approver, "
            "added_by, added_at) VALUES ('erin', 'erin@example.test', 'Erin', false, true, "
            "'deploy', %s)",
            (NOW,),
        )
    assert (await lab.call("erin", "PUT", APPROVAL, OFF)).status_code == 403
    await lab.turned_off()
    assert (await lab.call("carol", "PUT", APPROVAL, ON)).status_code == 403
    assert (await lab.call("erin", "PUT", APPROVAL, ON)).status_code == 403
    assert (await lab.view("carol"))["on"] is False


async def test_turning_it_on_happens_at_once_with_no_confirm(lab: Lab):
    await lab.turned_off()
    on = await lab.call("bob", "PUT", APPROVAL, ON)
    assert on.status_code == 200, on.text
    assert (on.json()["on"], on.json()["last_change"]["by"]) == (True, "bob")
    assert on.json()["last_change"]["confirmed_by"] is None
    assert (await lab.call("carol", "GET", "/api/v1/me")).json()["approval_off"] is None
    assert (await lab.history())[0]["summary"] == "Bob turned approval on."


async def test_turning_it_on_ends_a_waiting_request(lab: Lab):
    waiting = await lab.ask_off("bob")
    on = await lab.call("alice", "PUT", APPROVAL, ON)
    assert (on.json()["on"], on.json()["waiting"]) == (True, None)
    late = await lab.decide("alice", waiting, "confirm")
    assert (late.status_code, late.json()["refusal"]) == (409, "already_decided")
    assert (await lab.view("carol"))["on"] is True
    assert [c["summary"] for c in await lab.history()] == [
        "Alice kept approval on, so Bob’s request to turn it off ended.",
        "Bob asked to turn approval off. Another Admin must confirm within 24 hours.",
    ]
    assert await lab.needs_you("alice") == []


async def test_a_request_ends_after_24_hours(lab: Lab):
    waiting = await lab.ask_off("bob")
    lab.clock["now"] = NOW + timedelta(hours=23, minutes=59)
    assert (await lab.view("alice"))["waiting"] is not None
    lab.clock["now"] = NOW + timedelta(hours=24)
    assert (await lab.view("alice"))["waiting"] is None
    assert await lab.needs_you("alice") == []
    late = await lab.decide("alice", waiting, "confirm")
    assert (late.status_code, late.json()["refusal"]) == (409, "ended")
    assert late.json()["message"] == (
        "This request ended, because nobody confirmed it within 24 hours. An Admin can ask again."
    )
    declared_status(lab.app, "POST", DECISIONS, late)
    assert (await lab.view("carol"))["on"] is True
    assert (await lab.history())[0]["summary"] == (
        "Bob’s request to turn approval off ended, because nobody confirmed it within 24 hours."
    )
    again = await lab.ask_off("alice")
    assert again["confirmation_id"] != waiting["confirmation_id"]


async def test_an_ended_request_does_not_block_a_new_one(lab: Lab):
    await lab.ask_off("bob")
    lab.clock["now"] = NOW + timedelta(hours=25)
    fresh = await lab.ask_off("alice")
    assert fresh["asked_by"] == "alice"
    assert [c["summary"] for c in await lab.history()][:2] == [
        "Alice asked to turn approval off. Another Admin must confirm within 24 hours.",
        "Bob’s request to turn approval off ended, because nobody confirmed it within 24 hours.",
    ]


async def add_third_admin(lab: Lab) -> None:
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "INSERT INTO orchestration.people (id, email, display, is_operator, is_approver, "
            "is_admin, added_by, added_at) VALUES ('hal', 'hal@example.test', 'Hal', true, false, "
            "true, 'deploy', %s)",
            (NOW,),
        )


async def test_a_request_ends_when_its_asker_stops_being_an_admin(lab: Lab):
    await add_third_admin(lab)
    waiting = await lab.ask_off("bob")
    lost = await lab.call("alice", "DELETE", "/api/v1/people/bob/admin")
    assert lost.status_code == 200, lost.text
    assert (await lab.view("hal"))["waiting"] is None
    late = await lab.decide("hal", waiting, "confirm")
    assert (late.status_code, late.json()["refusal"]) == (409, "already_decided")
    assert (await lab.view("carol"))["on"] is True
    assert (await lab.history())[0]["summary"] == (
        "Bob’s request to turn approval off was closed, because Bob is no longer an Admin."
    )


async def test_a_request_ends_when_its_asker_leaves_the_list(lab: Lab):
    await add_third_admin(lab)
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "INSERT INTO orchestration.people (id, email, display, is_operator, is_approver, "
            "added_by, added_at) VALUES ('erin', 'erin@example.test', 'Erin', false, true, "
            "'deploy', %s)",
            (NOW,),
        )
    waiting = await lab.ask_off("bob")
    assert (await lab.call("alice", "DELETE", "/api/v1/people/bob")).status_code == 204
    late = await lab.decide("hal", waiting, "confirm")
    assert (late.status_code, late.json()["refusal"]) == (409, "already_decided")
    assert (await lab.history())[0]["summary"] == (
        "Bob’s request to turn approval off was closed, because Bob left the list."
    )


async def test_an_asker_who_lost_admin_some_other_way_cannot_have_it_confirmed(lab: Lab):
    waiting = await lab.ask_off("bob")
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute("UPDATE orchestration.people SET is_admin = false WHERE id = 'bob'")
    refused = await lab.decide("alice", waiting, "confirm")
    assert (refused.status_code, refused.json()["refusal"]) == (403, "asker_gone")
    assert (await lab.view("carol"))["on"] is True
    assert (await lab.decide("alice", waiting, "not_now")).status_code == 201


async def test_each_change_is_in_the_history_newest_first_and_a_repeat_logs_nothing(lab: Lab):
    await lab.turned_off("bob", "alice")
    again = await lab.call("alice", "PUT", APPROVAL, OFF)
    assert (again.json()["last_change"]["by"], again.json()["waiting"]) == ("bob", None)
    assert (await lab.call("alice", "PUT", APPROVAL, ON)).status_code == 200
    assert (await lab.call("alice", "PUT", APPROVAL, ON)).status_code == 200
    assert [(c["by"], c["confirmed_by"]) for c in await lab.history()] == [
        ("alice", None),
        ("bob", "alice"),
        ("bob", None),
    ]


async def test_an_admin_whose_role_ended_since_sign_in_is_refused(lab: Lab):
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute("UPDATE orchestration.people SET is_admin = false WHERE id = 'bob'")
    switch = ApprovalSwitch(lab.db, People(lab.db))
    bob = next(p for p in DEV_PEOPLE if p.id == "bob")
    signed_in = Principal(bob.id, bob.roles, bob.display)
    assert isinstance(await switch.turn_off(signed_in, confirmed=True), OnlyAnAdmin)
    assert isinstance(await switch.turn_on(signed_in), OnlyAnAdmin)


async def test_a_switch_an_approver_turned_off_alone_before_admins_stays_off(
    postgres: PostgresUrls, lab: Lab
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO orchestration.approval_switch (id, is_on, changed_by, changed_at) "
            "VALUES (true, false, 'bob', %s) ON CONFLICT (id) DO UPDATE SET is_on = false, "
            "changed_by = 'bob', changed_at = excluded.changed_at",
            (NOW,),
        )
    last = (await lab.view("carol"))["last_change"]
    assert (last["by"], last["confirmed_by"], last["confirmed_by_name"]) == ("bob", None, None)
    assert (await lab.call("alice", "PUT", APPROVAL, ON)).json()["on"] is True


async def test_a_missing_row_reads_as_on_and_the_first_change_puts_it_back(
    postgres: PostgresUrls, lab: Lab
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.approval_switch")
    assert (await lab.view("alice"))["on"] is True
    await lab.turned_off()
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        assert conn.execute(
            "SELECT is_on, changed_by, confirmed_by FROM orchestration.approval_switch"
        ).fetchall() == [(False, "bob", "alice")]


async def test_without_a_switch_wired_me_says_approval_is_on():
    app = create_app(LOCAL_ENV)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        me = await client.get("/api/v1/me", headers={"X-Dev-User": "alice"})
    assert me.status_code == 200, me.text
    assert me.json()["approval_off"] is None
