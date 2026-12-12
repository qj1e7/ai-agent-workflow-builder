"""The approval switch (ADR 0061, section 2). On by default. Only an Approver flips it, alone.
Turning it off needs a confirm, turning it on doesn't, and each flip is in the settings history
with who made it. GET /api/v1/me tells everyone who turned it off and when."""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import psycopg
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.db import Database
from platform_api.orchestration.approval_switch import ApprovalSwitch, OnlyAnApprover
from platform_api.orchestration.people_store import People
from platform_api.shared import Principal
from tests.conftest import PostgresUrls
from tests.declared import declared_status
from tests.support import LOCAL_ENV

pytestmark = pytest.mark.anyio

APPROVAL = "/api/v1/settings/approval"
OFF = {"on": False, "confirmed": True}


class Lab:
    def __init__(self, client: httpx.AsyncClient, app: Any) -> None:
        self.client = client
        self.app = app

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.client.request(method, path, headers={"X-Dev-User": user}, json=body)

    async def history(self) -> list[dict[str, Any]]:
        answer = await self.call("carol", "GET", "/api/v1/settings/history")
        assert answer.status_code == 200, answer.text
        return [c for c in answer.json()["changes"] if c["area"] == "approval"]


@pytest.fixture
async def lab(db: Database) -> AsyncIterator[Lab]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    app = create_app(LOCAL_ENV)
    app.state.people = people
    app.state.approval_switch = ApprovalSwitch(db, people)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Lab(client, app)


async def test_it_is_on_by_default_for_everyone_and_only_an_approver_is_offered_it(lab: Lab):
    for user, can in (("alice", True), ("bob", True), ("carol", False)):
        seen = await lab.call(user, "GET", APPROVAL)
        assert seen.status_code == 200, seen.text
        assert seen.json() == {"on": True, "last_change": None, "you_can_change": can}
    me = await lab.call("carol", "GET", "/api/v1/me")
    assert me.json()["approval_off"] is None


async def test_bob_turns_it_off_with_the_confirm_and_everyone_sees_who_and_when(lab: Lab):
    off = await lab.call("bob", "PUT", APPROVAL, OFF)
    assert off.status_code == 200, off.text
    declared_status(lab.app, "PUT", APPROVAL, off)
    view = off.json()
    assert (view["on"], view["last_change"]["by"], view["last_change"]["by_name"]) == (
        False,
        "bob",
        "Bob",
    )
    for user in ("alice", "bob", "carol"):
        me = (await lab.call(user, "GET", "/api/v1/me")).json()
        assert me["approval_off"] == view["last_change"], user
    assert [(c["by"], c["by_name"], c["summary"]) for c in await lab.history()] == [
        ("bob", "Bob", "Bob turned approval off.")
    ]


async def test_turning_it_off_without_the_confirm_is_refused_and_logs_nothing(lab: Lab):
    for body in ({"on": False}, {"on": False, "confirmed": False}):
        refused = await lab.call("bob", "PUT", APPROVAL, body)
        assert refused.status_code == 409, refused.text
        declared_status(lab.app, "PUT", APPROVAL, refused)
    assert (await lab.call("bob", "GET", APPROVAL)).json()["on"] is True
    assert await lab.history() == []


async def test_an_operator_who_is_not_an_approver_is_refused_either_way(lab: Lab):
    refused = await lab.call("carol", "PUT", APPROVAL, OFF)
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"] == "Only an Approver can change this."
    declared_status(lab.app, "PUT", APPROVAL, refused)
    assert (await lab.call("bob", "PUT", APPROVAL, OFF)).status_code == 200
    assert (await lab.call("carol", "PUT", APPROVAL, {"on": True})).status_code == 403
    assert (await lab.call("carol", "GET", APPROVAL)).json()["on"] is False
    assert [c["by"] for c in await lab.history()] == ["bob"]


async def test_turning_it_on_happens_at_once_with_no_confirm(lab: Lab):
    assert (await lab.call("bob", "PUT", APPROVAL, OFF)).status_code == 200
    on = await lab.call("alice", "PUT", APPROVAL, {"on": True})
    assert on.status_code == 200, on.text
    assert (on.json()["on"], on.json()["last_change"]["by"]) == (True, "alice")
    assert (await lab.call("bob", "GET", "/api/v1/me")).json()["approval_off"] is None


async def test_each_flip_is_in_the_history_newest_first_and_a_repeat_logs_nothing(lab: Lab):
    for user, body in (("bob", OFF), ("bob", OFF), ("alice", {"on": True}), ("bob", OFF)):
        assert (await lab.call(user, "PUT", APPROVAL, body)).status_code == 200
    assert (await lab.call("alice", "PUT", APPROVAL, {"on": False, "confirmed": True})).json()[
        "last_change"
    ]["by"] == "bob", "already off, so Alice changed nothing"
    assert [(c["by"], c["summary"]) for c in await lab.history()] == [
        ("bob", "Bob turned approval off."),
        ("alice", "Alice turned approval on."),
        ("bob", "Bob turned approval off."),
    ]


async def test_an_approver_whose_role_ended_since_sign_in_is_refused(db: Database, lab: Lab):
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_approver = false WHERE id = 'bob'"
        )
    switch = ApprovalSwitch(db, People(db))
    bob = next(p for p in DEV_PEOPLE if p.id == "bob")
    refused = await switch.turn_off(Principal(bob.id, bob.roles, bob.display), confirmed=True)
    assert isinstance(refused, OnlyAnApprover)


async def test_a_missing_row_reads_as_on_and_the_first_flip_puts_it_back(
    postgres: PostgresUrls, lab: Lab
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.approval_switch")
    assert (await lab.call("alice", "GET", APPROVAL)).json()["on"] is True
    assert (await lab.call("bob", "PUT", APPROVAL, OFF)).json()["on"] is False
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        assert conn.execute(
            "SELECT is_on, changed_by FROM orchestration.approval_switch"
        ).fetchall() == [(False, "bob")]


async def test_without_a_switch_wired_me_says_approval_is_on():
    app = create_app(LOCAL_ENV)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        me = await client.get("/api/v1/me", headers={"X-Dev-User": "alice"})
    assert me.status_code == 200, me.text
    assert me.json()["approval_off"] is None
