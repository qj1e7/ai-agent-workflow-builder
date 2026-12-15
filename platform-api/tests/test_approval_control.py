"""The approval control (ADR 0070, section 1). Always ask by default. An Admin chooses. Moving to
Always ask happens at once. Moving to Ask by risk or Off waits until a second Admin, never the
asker, confirms, from Off to Ask by risk too. A request ends after 24 hours, when its asker stops
being an Admin, or when anyone moves to Always ask. Each change is in the settings history, and
GET /api/v1/me tells everyone who turned approval off, who confirmed it, and when."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import psycopg
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.db import Database
from platform_api.orchestration.approval_control import ApprovalControl, OnlyAnAdmin
from platform_api.orchestration.people_store import People
from platform_api.shared import Principal
from tests.conftest import PostgresUrls, truncate_all
from tests.declared import declared_status
from tests.support import LOCAL_ENV
from tests.test_people_http import model_settings_for

pytestmark = pytest.mark.anyio

APPROVAL = "/api/v1/settings/approval"
OFF = {"choice": "off", "confirmed": True}
BY_RISK = {"choice": "ask_by_risk", "confirmed": True}
ALWAYS = {"choice": "always_ask"}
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
        return await self.ask(user, OFF)

    async def ask(self, user: str, body: dict[str, Any]) -> dict[str, Any]:
        asked = await self.call(user, "PUT", APPROVAL, body)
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
        await self.moved(OFF, asker, confirmer)

    async def moved(self, to: dict[str, Any], asker: str = "bob", confirmer: str = "alice") -> None:
        waiting = await self.ask(asker, to)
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
        app.state.approval_control = ApprovalControl(db, people)
        app.state.model_settings = model_settings_for(db, people)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield Lab(client, app, db, clock)
    finally:
        await db.close()


async def test_it_is_always_ask_by_default_for_everyone_and_only_an_admin_is_offered_it(lab: Lab):
    for user, can in (("alice", True), ("bob", True), ("carol", False)):
        assert await lab.view(user) == {
            "choice": "always_ask",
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
    assert (view["choice"], view["last_change"], view["waiting"]["to"]) == (
        "always_ask",
        None,
        "off",
    )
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
        "approval",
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
        "A request to turn approval off already waits for a second Admin. Confirm it, or use "
        "Always ask.",
    )
    declared_status(lab.app, "PUT", APPROVAL, other)
    assert (await lab.view("carol"))["choice"] == "always_ask"


async def test_an_operator_or_approver_who_is_no_admin_cannot_confirm_it(lab: Lab):
    waiting = await lab.ask_off("bob")
    refused = await lab.decide("carol", waiting, "confirm")
    assert (refused.status_code, refused.json()["refusal"]) == (403, "not_an_admin")
    assert (await lab.view("carol"))["choice"] == "always_ask"


async def test_a_second_admin_confirms_and_the_banner_and_history_name_both(lab: Lab):
    waiting = await lab.ask_off("bob")
    confirmed = await lab.decide("alice", waiting, "confirm")
    assert confirmed.status_code == 201, confirmed.text
    assert (confirmed.json()["kind"], confirmed.json()["decided_by"]) == ("approval", "alice")
    declared_status(lab.app, "POST", DECISIONS, confirmed)
    view = await lab.view("carol")
    assert (view["choice"], view["waiting"]) == ("off", None)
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
        "choice": "always_ask",
        "last_change": None,
        "you_can_change": False,
        "waiting": None,
    }
    assert (await lab.history())[0]["summary"] == (
        "Alice said not now to turning approval off, as Bob asked."
    )
    assert (await lab.ask_off("alice"))["asked_by"] == "alice"


async def test_turning_it_off_without_the_confirm_is_refused_and_logs_nothing(lab: Lab):
    for body in ({"choice": "off"}, {"choice": "ask_by_risk", "confirmed": False}):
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
    assert (await lab.call("carol", "PUT", APPROVAL, ALWAYS)).status_code == 403
    assert (await lab.call("erin", "PUT", APPROVAL, ALWAYS)).status_code == 403
    assert (await lab.view("carol"))["choice"] == "off"


async def test_turning_it_on_happens_at_once_with_no_confirm(lab: Lab):
    await lab.turned_off()
    on = await lab.call("bob", "PUT", APPROVAL, ALWAYS)
    assert on.status_code == 200, on.text
    assert (on.json()["choice"], on.json()["last_change"]["by"]) == ("always_ask", "bob")
    assert on.json()["last_change"]["confirmed_by"] is None
    assert (await lab.call("carol", "GET", "/api/v1/me")).json()["approval_off"] is None
    assert (await lab.history())[0]["summary"] == "Bob moved to Always ask."


async def test_turning_it_on_ends_a_waiting_request(lab: Lab):
    waiting = await lab.ask_off("bob")
    on = await lab.call("alice", "PUT", APPROVAL, ALWAYS)
    assert (on.json()["choice"], on.json()["waiting"]) == ("always_ask", None)
    late = await lab.decide("alice", waiting, "confirm")
    assert (late.status_code, late.json()["refusal"]) == (409, "already_decided")
    assert (await lab.view("carol"))["choice"] == "always_ask"
    assert [c["summary"] for c in await lab.history()] == [
        "Bob’s request to turn approval off ended, because Alice chose Always ask.",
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
    assert (await lab.view("carol"))["choice"] == "always_ask"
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
    assert (await lab.view("carol"))["choice"] == "always_ask"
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
    assert (await lab.view("carol"))["choice"] == "always_ask"
    assert (await lab.decide("alice", waiting, "not_now")).status_code == 201


async def test_each_change_is_in_the_history_newest_first_and_a_repeat_logs_nothing(lab: Lab):
    await lab.turned_off("bob", "alice")
    again = await lab.call("alice", "PUT", APPROVAL, OFF)
    assert (again.json()["last_change"]["by"], again.json()["waiting"]) == ("bob", None)
    assert (await lab.call("alice", "PUT", APPROVAL, ALWAYS)).status_code == 200
    assert (await lab.call("alice", "PUT", APPROVAL, ALWAYS)).status_code == 200
    assert [(c["by"], c["confirmed_by"]) for c in await lab.history()] == [
        ("alice", None),
        ("bob", "alice"),
        ("bob", None),
    ]


async def test_an_admin_whose_role_ended_since_sign_in_is_refused(lab: Lab):
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute("UPDATE orchestration.people SET is_admin = false WHERE id = 'bob'")
    control = ApprovalControl(lab.db, People(lab.db))
    bob = next(p for p in DEV_PEOPLE if p.id == "bob")
    signed_in = Principal(bob.id, bob.roles, bob.display)
    assert isinstance(await control.ask_for(signed_in, "off", confirmed=True), OnlyAnAdmin)
    assert isinstance(await control.always_ask(signed_in), OnlyAnAdmin)


async def test_ask_by_risk_takes_two_admins_and_shows_no_banner(lab: Lab):
    waiting = await lab.ask("bob", BY_RISK)
    assert waiting["to"] == "ask_by_risk"
    assert (await lab.view("carol"))["choice"] == "always_ask"
    [listed] = await lab.needs_you("alice")
    assert (listed["kind"], listed["summary"]) == ("approval", "Move to Ask by risk")
    assert listed["ends_at"] is not None
    mine = await lab.decide("bob", waiting, "confirm")
    assert (mine.status_code, mine.json()["refusal"]) == (403, "you_asked")
    assert (await lab.decide("alice", waiting, "confirm")).status_code == 201
    view = await lab.view("carol")
    last = view["last_change"]
    assert (view["choice"], last["by"], last["confirmed_by"]) == ("ask_by_risk", "bob", "alice")
    assert (await lab.call("carol", "GET", "/api/v1/me")).json()["approval_off"] is None
    assert [c["summary"] for c in await lab.history()] == [
        "Alice confirmed moving to Ask by risk, as Bob asked. A workflow that only reads and "
        "reports can go live without an Approver.",
        "Bob asked to move to Ask by risk. Another Admin must confirm within 24 hours.",
    ]


async def test_from_off_to_ask_by_risk_waits_too_and_always_ask_does_not(lab: Lab):
    """ADR 0070, section 1: an Admin who wants a check now picks Always ask."""
    await lab.turned_off()
    waiting = await lab.ask("bob", BY_RISK)
    assert (await lab.view("carol"))["choice"] == "off"
    assert (await lab.decide("alice", waiting, "confirm")).status_code == 201
    assert (await lab.view("carol"))["choice"] == "ask_by_risk"
    back = await lab.call("alice", "PUT", APPROVAL, ALWAYS)
    assert (back.json()["choice"], back.json()["last_change"]["by"]) == ("always_ask", "alice")


async def test_one_request_waits_at_a_time_whatever_it_asks_for(lab: Lab):
    waiting = await lab.ask("bob", BY_RISK)
    for user in ("bob", "alice"):
        other = await lab.call(user, "PUT", APPROVAL, OFF)
        assert (other.status_code, other.json()["detail"]) == (
            409,
            "A request to move to Ask by risk already waits for a second Admin. Confirm it, or "
            "use Always ask.",
        )
    same = await lab.call("bob", "PUT", APPROVAL, BY_RISK)
    assert same.json()["waiting"]["confirmation_id"] == waiting["confirmation_id"]


async def test_an_admin_cannot_confirm_ask_by_risk_by_asking_for_it_too(lab: Lab):
    """Two requests never add up to a confirm: only the decision route has one."""
    await lab.ask("bob", BY_RISK)
    asked = await lab.call("alice", "PUT", APPROVAL, BY_RISK)
    assert asked.status_code == 409, asked.text
    assert (await lab.view("carol"))["choice"] == "always_ask"


async def test_the_database_keeps_no_lower_choice_that_names_fewer_than_two(
    postgres: PostgresUrls, lab: Lab
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO orchestration.approval_control (id, choice) VALUES (true, 'always_ask')"
            " ON CONFLICT (id) DO NOTHING"
        )
        for choice in ("ask_by_risk", "off"):
            for names in ("NULL", "'bob'"):
                with pytest.raises(psycopg.errors.CheckViolation):
                    conn.execute(
                        "UPDATE orchestration.approval_control SET choice = %s,"
                        f" changed_by = 'bob', changed_at = now(), confirmed_by = {names}",
                        (choice,),
                    )


async def test_a_missing_row_reads_as_always_ask_and_the_first_change_puts_it_back(
    postgres: PostgresUrls, lab: Lab
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.approval_control")
    assert (await lab.view("alice"))["choice"] == "always_ask"
    await lab.turned_off()
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        assert conn.execute(
            "SELECT choice, changed_by, confirmed_by FROM orchestration.approval_control"
        ).fetchall() == [("off", "bob", "alice")]


async def test_without_a_control_wired_me_says_approval_is_on():
    app = create_app(LOCAL_ENV)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        me = await client.get("/api/v1/me", headers={"X-Dev-User": "alice"})
    assert me.status_code == 200, me.text
    assert me.json()["approval_off"] is None
