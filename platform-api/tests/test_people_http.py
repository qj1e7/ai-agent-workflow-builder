import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import httpx
import psycopg
import pytest
from fastapi import FastAPI

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.db import Database
from platform_api.orchestration.approval_control import ApprovalControl
from platform_api.orchestration.approvals import Refusal, Verdict
from platform_api.orchestration.confirmations import ConfirmationDecision
from platform_api.orchestration.model_settings import (
    AskerGone,
    KeyBox,
    ModelSettings,
    NoLongerAnAdmin,
    NotAnAdmin,
    Saved,
)
from platform_api.orchestration.people import Person, Refused
from platform_api.orchestration.people_store import People
from platform_api.orchestration.service import DecisionRefused
from platform_api.settings import FirstPeople
from platform_api.shared import DevIdentity, ExternalIdentity, Principal, Role, UserId
from tests.conftest import PostgresUrls
from tests.declared import declared_status
from tests.support import ALICE as ALICE_AS_SHE_WAS
from tests.support import LOCAL_ENV
from tests.test_model_settings import FakeChecks
from tests.test_orchestrator import open_harness, work_leg_to_approval

pytestmark = pytest.mark.anyio

ALICE = {"X-Dev-User": "alice"}
BOB = {"X-Dev-User": "bob"}
CAROL = {"X-Dev-User": "carol"}
STALE = "sha256:" + "0" * 64
NCS = "https://ai-gateway.ncs.example/v1"


@pytest.fixture
async def people(db: Database) -> People:
    service = People(db)
    assert await service.seed_dev(DEV_PEOPLE)
    return service


@pytest.fixture
def app(db: Database, people: People) -> FastAPI:
    application = create_app(LOCAL_ENV)
    application.state.people = people
    application.state.model_settings = model_settings_for(db, people)
    application.state.approval_control = ApprovalControl(db, people)
    return application


def model_settings_for(db: Database, people: People) -> ModelSettings:
    return ModelSettings(
        db,
        FakeChecks(),  # type: ignore[arg-type]
        KeyBox("test-settings-secret-not-real"),
        people=people,
    )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def me(client: httpx.AsyncClient, who: dict[str, str]) -> dict[str, Any]:
    response = await client.get("/api/v1/me", headers=who)
    assert response.status_code == 200, response.text
    return response.json()


async def roster(client: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
    response = await client.get("/api/v1/people", headers=BOB)
    assert response.status_code == 200
    return {p["id"]: p for p in response.json()["people"]}


async def add(
    client: httpx.AsyncClient,
    who: dict[str, str],
    email: str,
    display: str,
    operator: bool = False,
    approver: bool = False,
    admin: bool = False,
) -> httpx.Response:
    return await client.post(
        "/api/v1/people",
        headers=who,
        json={
            "email": email,
            "display": display,
            "operator": operator,
            "approver": approver,
            "admin": admin,
        },
    )


async def pending_for(client: httpx.AsyncClient, who: dict[str, str]) -> list[dict[str, Any]]:
    response = await client.get("/api/v1/confirmations", headers=who)
    assert response.status_code == 200
    return response.json()["confirmations"]


async def decide(
    client: httpx.AsyncClient, who: dict[str, str], confirmation: dict[str, Any], verdict: str
) -> httpx.Response:
    return await client.post(
        f"/api/v1/confirmations/{confirmation['confirmation_id']}/decisions",
        headers=who,
        json={"verdict": verdict, "digest": confirmation["digest"]},
    )


async def history(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    response = await client.get("/api/v1/settings/history", headers=CAROL)
    assert response.status_code == 200
    return response.json()["changes"]


async def test_the_dev_seed_lists_alice_bob_and_carol_with_roles(client: httpx.AsyncClient):
    people = await roster(client)
    flags = {
        k: (p["operator"], p["approver"], p["admin"], p["signed_in"]) for k, p in people.items()
    }
    assert flags == {
        "alice": (True, True, True, False),
        "bob": (False, True, True, True),
        "carol": (True, False, False, False),
    }
    assert people["alice"]["email"] == "alice@example.test"
    assert people["alice"]["added_by"] == "deploy"
    assert (await me(client, ALICE))["roles"] == ["operator", "approver", "admin"]
    assert (await roster(client))["alice"]["signed_in"] is True
    [seeded] = await history(client)
    assert (seeded["area"], seeded["by"], seeded["by_name"]) == ("people", "deploy", None)
    assert seeded["summary"].startswith("The deploy put Alice (alice@example.test")


async def test_seeding_happens_once(db: Database, people: People, client: httpx.AsyncClient):
    assert await people.seed_dev(DEV_PEOPLE) is False
    assert (
        await people.seed_first(FirstPeople("x@ncs.example", ("y@ncs.example", "z@ncs.example")))
        is False
    )
    assert set(await roster(client)) == {"alice", "bob", "carol"}
    assert len(await history(client)) == 1


async def test_the_first_deploy_names_the_first_people(
    db: Database, caplog: pytest.LogCaptureFixture
):
    fresh = People(db)
    with caplog.at_level(logging.WARNING, logger="platform_api.orchestration.people_store"):
        assert await fresh.seed_first(None) is False
    assert "FIRST_OPERATOR and FIRST_APPROVERS are not set" in caplog.text
    first = FirstPeople("jo.tan@ncs.example", ("Jo.Tan@ncs.example", "mei@ncs.example"))
    assert await fresh.seed_first(first) is True
    listed = {p.display: p.roles for p in await fresh.listed()}
    assert listed == {
        "Jo Tan": frozenset({Role.OPERATOR, Role.APPROVER}),
        "Mei": frozenset({Role.APPROVER}),
    }
    again = FirstPeople("other@ncs.example", ("a@ncs.example", "b@ncs.example"))
    assert await fresh.seed_first(again) is False
    assert {p.display for p in await fresh.listed()} == {"Jo Tan", "Mei"}
    jo = await fresh.resolve(ExternalIdentity("oid-jo", "JO.TAN@ncs.example", "Jo Tan Wei"))
    assert jo is not None and (jo.display, jo.roles) == ("Jo Tan", listed["Jo Tan"])
    assert await fresh.resolve(ExternalIdentity("oid-jo", None, None)) == jo
    assert await fresh.resolve(ExternalIdentity("oid-other", "jo.tan@ncs.example", "Imp")) is None


async def deploy_lines(people: People) -> list[str]:
    """The settings history's lines set by the deploy, the newest first."""
    lines = await people.history(50)
    return [line.change.summary for line in lines if line.change.changed_by == "deploy"]


async def test_first_admins_apply_once_while_nobody_is_an_admin(db: Database):
    fresh = People(db)
    first = FirstPeople("jo.tan@ncs.example", ("jo.tan@ncs.example", "mei@ncs.example"))
    assert await fresh.seed_first(first) is True
    assert await fresh.has_admin() is False
    assert await fresh.seed_admins(None) is False
    assert await fresh.seed_admins(("JO.TAN@ncs.example", "sam.lee@ncs.example")) is True
    assert await fresh.has_admin() is True
    listed = {p.display: p.roles for p in await fresh.listed()}
    assert listed == {
        "Jo Tan": frozenset({Role.OPERATOR, Role.APPROVER, Role.ADMIN}),
        "Mei": frozenset({Role.APPROVER}),
        "Sam Lee": frozenset({Role.ADMIN}),
    }
    made = (
        "The deploy made Jo Tan (jo.tan@ncs.example) and Sam Lee (sam.lee@ncs.example) Admins, "
        "and added Sam Lee to the list."
    )
    assert (await deploy_lines(fresh))[0] == made
    assert await fresh.seed_admins(("mei@ncs.example", "other@ncs.example")) is False
    assert {p.display: p.roles for p in await fresh.listed()} == listed
    assert (await deploy_lines(fresh))[0] == made
    sam = await fresh.resolve(ExternalIdentity("oid-sam", "sam.lee@ncs.example", "Sam"))
    assert sam is not None and sam.roles == frozenset({Role.ADMIN})


async def test_first_admins_bring_a_removed_person_back_under_their_old_id(
    db: Database, people: People
):
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    added = await people.add(alice, "dave@example.test", "Dave", True, False)
    assert not isinstance(added, Refused)
    dave = added.person.id
    assert isinstance(await people.remove(alice, dave), Person)
    async with db.connection("orchestration") as conn:
        await conn.execute("UPDATE orchestration.people SET is_admin = false")
    assert await people.seed_admins(("DAVE@example.test", "carol@example.test")) is True
    back = await people.person(dave)
    assert back is not None and back.roles == frozenset({Role.ADMIN})


async def test_the_dev_seed_makes_alice_and_bob_admins_on_a_list_from_before_the_role(
    db: Database,
):
    before = tuple(replace(p, roles=p.roles - {Role.ADMIN}) for p in DEV_PEOPLE)
    fresh = People(db)
    assert await fresh.seed_dev(before) is True
    assert await fresh.has_admin() is False
    assert await fresh.seed_dev(DEV_PEOPLE) is False
    roles = {p.user_id: p.roles for p in await fresh.listed()}
    assert roles == {p.id: p.roles for p in DEV_PEOPLE}
    assert (await deploy_lines(fresh))[0] == (
        "The deploy made Alice (alice@example.test) and Bob (bob@example.test) Admins."
    )
    assert await fresh.seed_dev(DEV_PEOPLE) is False
    assert len(await deploy_lines(fresh)) == 2


async def test_an_unknown_or_removed_dev_user_gets_401(client: httpx.AsyncClient, app: FastAPI):
    response = await client.get("/api/v1/use-cases", headers={"X-Dev-User": "mallory"})
    assert response.status_code == 401
    assert response.json() == {"detail": "Unknown or missing X-Dev-User"}
    users = (await client.get("/api/v1/dev/users")).json()["users"]
    assert [u["id"] for u in users] == ["alice", "bob", "carol"]


def waiting_roles(person: dict[str, Any]) -> list[tuple[str, bool, str]]:
    return [(w["role"], w["on"], w["asked_by"]) for w in person["pending_roles"]]


async def about(
    client: httpx.AsyncClient, who: dict[str, str], person_id: str, kind: str
) -> dict[str, Any]:
    [waiting] = [
        c
        for c in await pending_for(client, who)
        if c["about"] is not None and c["about"]["id"] == person_id and c["kind"] == kind
    ]
    return waiting


async def confirmed_approver(client: httpx.AsyncClient, email: str, display: str) -> str:
    person = (await add(client, ALICE, email, display, operator=True, approver=True)).json()
    waiting = await about(client, BOB, person["id"], "approver")
    assert (await decide(client, BOB, waiting, "confirm")).status_code == 201
    return str(person["id"])


async def confirmed_admin(client: httpx.AsyncClient, email: str, display: str) -> str:
    """A third Admin, Alice asking and Bob confirming, so one of them may lose the role."""
    person = (await add(client, ALICE, email, display, operator=True, admin=True)).json()
    waiting = await about(client, BOB, person["id"], "admin")
    assert (await decide(client, BOB, waiting, "confirm")).status_code == 201
    return str(person["id"])


async def test_an_admin_adds_people_and_the_list_grows(client: httpx.AsyncClient, app: FastAPI):
    added = await add(client, ALICE, "dave@example.test", "Dave", operator=True)
    assert added.status_code == 201, added.text
    dave = added.json()
    assert (dave["operator"], dave["approver"], dave["pending_roles"], dave["signed_in"]) == (
        True,
        False,
        [],
        False,
    )
    assert dave["id"].startswith("per_")
    assert (await me(client, {"X-Dev-User": dave["id"]})) == {
        "id": dave["id"],
        "display": "Dave",
        "roles": ["operator"],
        "on_list": True,
        "n8n_access": False,
        "time_zone": "Asia/Singapore",
        "approval_off": None,
        "real_person": None,
        "can_act_as": False,
        "practice_jira": True,
    }
    users = (await client.get("/api/v1/dev/users")).json()["users"]
    assert [u["display"] for u in users] == ["Alice", "Bob", "Carol", "Dave"]
    twice = await add(client, ALICE, "DAVE@example.test", "Dave again", operator=True)
    assert twice.status_code == 409
    assert twice.json() == {
        "refusal": "already_on_the_list",
        "message": "Someone with this email is already on the list.",
    }
    declared_status(app, "POST", "/api/v1/people", twice)
    no_role = await add(client, ALICE, "erin@example.test", "Erin")
    assert (no_role.status_code, no_role.json()["refusal"]) == (409, "no_role")
    bad = await add(client, ALICE, "erin", "Erin", operator=True)
    assert (bad.status_code, bad.json()["refusal"]) == (409, "bad_email")


@pytest.mark.parametrize("approver_only", [False, True])
async def test_an_operator_or_an_approver_who_is_no_admin_is_refused_every_people_change(
    client: httpx.AsyncClient, app: FastAPI, approver_only: bool
):
    who = CAROL
    if approver_only:
        erin = await confirmed_approver(client, "erin@example.test", "Erin")
        who = {"X-Dev-User": erin}
    changes = [
        ("POST", "/api/v1/people", {"email": "x@example.test", "display": "X", "operator": True}),
        ("PUT", "/api/v1/people/carol/operator", {"operator": False}),
        ("PUT", "/api/v1/people/carol/n8n-access", {"n8n_access": True}),
        ("POST", "/api/v1/people/carol/approver", None),
        ("DELETE", "/api/v1/people/alice/approver", None),
        ("POST", "/api/v1/people/carol/admin", None),
        ("DELETE", "/api/v1/people/alice/admin", None),
        ("DELETE", "/api/v1/people/alice", None),
    ]
    for method, path, body in changes:
        refused = await client.request(method, path, headers=who, json=body)
        assert (refused.status_code, refused.json()["detail"]) == (
            403,
            "Only an Admin can change Settings.",
        ), path
    assert (await roster(client))["carol"]["operator"] is True


async def test_a_new_approver_waits_for_a_second_admin(client: httpx.AsyncClient, app: FastAPI):
    dave = (await add(client, ALICE, "dave@example.test", "Dave", operator=True)).json()
    asked = await client.post(f"/api/v1/people/{dave['id']}/approver", headers=ALICE)
    assert asked.status_code == 202, asked.text
    assert waiting_roles(asked.json()) == [("approver", True, "alice")]
    assert asked.json()["approver"] is False
    assert (await me(client, {"X-Dev-User": dave["id"]}))["roles"] == ["operator"]

    again = await client.post(f"/api/v1/people/{dave['id']}/approver", headers=BOB)
    assert (again.status_code, again.json()["refusal"]) == (409, "already_asked")
    declared_status(app, "POST", "/api/v1/people/{person_id}/approver", again)

    [waiting] = await pending_for(client, ALICE)
    assert (waiting["kind"], waiting["summary"], waiting["about"]["id"]) == (
        "approver",
        "Make Dave an Approver",
        dave["id"],
    )
    assert (waiting["role"], waiting["on"], waiting["ends_at"]) == ("approver", True, None)
    assert (waiting["you_can_decide"], waiting["why_not"]) == (False, "you_asked")
    [as_bob] = await pending_for(client, BOB)
    assert (as_bob["you_can_decide"], as_bob["why_not"]) == (True, None)
    [as_carol] = await pending_for(client, CAROL)
    assert as_carol["why_not"] == "not_an_admin"

    self_confirm = await decide(client, ALICE, waiting, "confirm")
    assert self_confirm.status_code == 403
    assert self_confirm.json()["refusal"] == "you_asked"
    declared_status(app, "POST", "/api/v1/confirmations/{confirmation_id}/decisions", self_confirm)
    not_admin = await decide(client, CAROL, waiting, "confirm")
    assert (not_admin.status_code, not_admin.json()["refusal"]) == (403, "not_an_admin")
    stale = await decide(client, BOB, {**waiting, "digest": STALE}, "confirm")
    assert (stale.status_code, stale.json()["refusal"]) == (409, "digest_changed")
    declared_status(app, "POST", "/api/v1/confirmations/{confirmation_id}/decisions", stale)
    assert (await me(client, {"X-Dev-User": dave["id"]}))["roles"] == ["operator"]

    confirmed = await decide(client, BOB, waiting, "confirm")
    assert confirmed.status_code == 201, confirmed.text
    assert (confirmed.json()["decision"], confirmed.json()["decided_by"]) == ("confirmed", "bob")
    declared_status(app, "POST", "/api/v1/confirmations/{confirmation_id}/decisions", confirmed)
    assert (await me(client, {"X-Dev-User": dave["id"]}))["roles"] == ["operator", "approver"]
    assert (await roster(client))[dave["id"]]["pending_roles"] == []
    assert await pending_for(client, BOB) == []
    twice = await decide(client, BOB, waiting, "confirm")
    assert (twice.status_code, twice.json()["refusal"]) == (409, "already_decided")

    lines = await history(client)
    assert [(line["by"], line["confirmed_by"]) for line in lines[:2]] == [
        ("alice", "bob"),
        ("alice", None),
    ]
    assert lines[0]["summary"] == "Bob confirmed Dave as an Approver, as Alice asked."
    assert (
        lines[1]["summary"] == "Alice asked to make Dave an Approver. Another Admin must confirm."
    )
    assert lines[0]["confirmation_id"] == waiting["confirmation_id"]
    assert (lines[0]["by_name"], lines[0]["confirmed_by_name"]) == ("Alice", "Bob")


async def test_a_new_admin_waits_for_a_second_admin_and_the_person_may_not_confirm_it(
    client: httpx.AsyncClient, app: FastAPI
):
    asked = await client.post("/api/v1/people/carol/admin", headers=ALICE)
    assert asked.status_code == 202, asked.text
    declared_status(app, "POST", "/api/v1/people/{person_id}/admin", asked)
    assert (asked.json()["admin"], waiting_roles(asked.json())) == (
        False,
        [("admin", True, "alice")],
    )
    assert (await me(client, CAROL))["roles"] == ["operator"]
    waiting = await about(client, BOB, "carol", "admin")
    assert waiting["summary"] == "Make Carol an Admin"
    carol = await decide(client, CAROL, waiting, "confirm")
    assert (carol.status_code, carol.json()["refusal"]) == (403, "not_an_admin")
    assert (await decide(client, BOB, waiting, "confirm")).status_code == 201
    assert (await me(client, CAROL))["roles"] == ["operator", "admin"]
    assert (await history(client))[0]["summary"] == (
        "Bob confirmed Carol as an Admin, as Alice asked."
    )
    already = await client.post("/api/v1/people/carol/admin", headers=ALICE)
    assert (already.status_code, already.json()["refusal"]) == (409, "already_an_admin")


async def test_the_person_it_is_about_may_confirm_when_another_admin_asked(
    client: httpx.AsyncClient,
):
    await confirmed_approver(client, "dave@example.test", "Dave")
    assert (await client.delete("/api/v1/people/bob/approver", headers=ALICE)).status_code == 200
    assert (await me(client, BOB))["roles"] == ["admin"]
    assert (await client.post("/api/v1/people/bob/approver", headers=ALICE)).status_code == 202
    waiting = await about(client, BOB, "bob", "approver")
    assert (waiting["you_can_decide"], waiting["why_not"]) == (True, None)
    assert (await decide(client, BOB, waiting, "confirm")).status_code == 201
    assert (await me(client, BOB))["roles"] == ["approver", "admin"]
    assert (await history(client))[0]["summary"] == (
        "Bob confirmed Bob as an Approver, as Alice asked."
    )


async def test_a_change_to_your_own_roles_waits_for_a_second_admin(
    client: httpx.AsyncClient, app: FastAPI
):
    own = await client.put("/api/v1/people/alice/operator", headers=ALICE, json={"operator": False})
    assert own.status_code == 200, own.text
    declared_status(app, "PUT", "/api/v1/people/{person_id}/operator", own)
    assert (own.json()["operator"], waiting_roles(own.json())) == (
        True,
        [("operator", False, "alice")],
    )
    assert (await me(client, ALICE))["roles"] == ["operator", "approver", "admin"]
    again = await client.put(
        "/api/v1/people/alice/operator", headers=ALICE, json={"operator": False}
    )
    assert (again.status_code, again.json()["refusal"]) == (409, "already_asked")
    by_bob = await client.put(
        "/api/v1/people/alice/operator", headers=BOB, json={"operator": False}
    )
    assert (by_bob.status_code, by_bob.json()["refusal"]) == (409, "confirmation_waiting")
    waiting = await about(client, BOB, "alice", "operator")
    assert (waiting["summary"], waiting["on"]) == ("End Alice’s Operator role", False)
    assert (await decide(client, ALICE, waiting, "confirm")).json()["refusal"] == "you_asked"
    assert (await decide(client, BOB, waiting, "confirm")).status_code == 201
    assert (await me(client, ALICE))["roles"] == ["approver", "admin"]
    lines = await history(client)
    assert [line["summary"] for line in lines[:2]] == [
        "Bob confirmed the end of Alice’s Operator role, as Alice asked.",
        "Alice asked to give up the Operator role. Another Admin must confirm.",
    ]
    become = await client.put(
        "/api/v1/people/alice/operator", headers=ALICE, json={"operator": True}
    )
    assert waiting_roles(become.json()) == [("operator", True, "alice")]
    not_now = await decide(client, BOB, await about(client, BOB, "alice", "operator"), "not_now")
    assert not_now.status_code == 201
    assert (await me(client, ALICE))["roles"] == ["approver", "admin"]
    assert (await history(client))[0]["summary"] == (
        "Bob said not now to making Alice an Operator, as Alice asked."
    )


async def test_ending_your_own_admin_or_approver_role_waits_and_the_minimums_hold_at_confirm(
    client: httpx.AsyncClient, app: FastAPI
):
    floor = await client.delete("/api/v1/people/alice/admin", headers=ALICE)
    assert (floor.status_code, floor.json()["refusal"]) == (409, "two_admins")
    declared_status(app, "DELETE", "/api/v1/people/{person_id}/admin", floor)
    erin = await confirmed_admin(client, "erin@example.test", "Erin")
    own = await client.delete("/api/v1/people/alice/admin", headers=ALICE)
    assert waiting_roles(own.json()) == [("admin", False, "alice")]
    waiting = await about(client, BOB, "alice", "admin")
    # Meanwhile Bob ends Erin's Admin role, so confirming Alice's would leave one Admin.
    assert (await client.delete(f"/api/v1/people/{erin}/admin", headers=BOB)).status_code == 200
    broken = await decide(client, BOB, waiting, "confirm")
    assert (broken.status_code, broken.json()) == (
        409,
        {
            "refusal": "breaks_a_rule",
            "message": "At least two people must stay Admins.",
            "rule": "two_admins",
        },
    )
    declared_status(app, "POST", "/api/v1/confirmations/{confirmation_id}/decisions", broken)
    assert (await me(client, ALICE))["roles"] == ["operator", "approver", "admin"]
    assert (await decide(client, BOB, waiting, "not_now")).status_code == 201

    own_approver = await client.delete("/api/v1/people/alice/approver", headers=ALICE)
    assert (own_approver.status_code, own_approver.json()["refusal"]) == (409, "two_approvers")
    await confirmed_approver(client, "fay@example.test", "Fay")
    own_approver = await client.delete("/api/v1/people/alice/approver", headers=ALICE)
    assert waiting_roles(own_approver.json()) == [("approver", False, "alice")]
    assert (
        await decide(client, BOB, await about(client, BOB, "alice", "approver"), "confirm")
    ).status_code == 201
    assert (await me(client, ALICE))["roles"] == ["operator", "admin"]


async def test_ending_someone_elses_role_happens_at_once(client: httpx.AsyncClient, app: FastAPI):
    erin = await confirmed_admin(client, "erin@example.test", "Erin")
    ended = await client.delete(f"/api/v1/people/{erin}/admin", headers=ALICE)
    assert ended.status_code == 200, ended.text
    declared_status(app, "DELETE", "/api/v1/people/{person_id}/admin", ended)
    assert (ended.json()["admin"], ended.json()["pending_roles"]) == (False, [])
    assert (await history(client))[0]["summary"] == "Alice removed Erin’s Admin role."
    operator = await client.put(
        "/api/v1/people/carol/operator", headers=BOB, json={"operator": True}
    )
    assert operator.json()["pending_roles"] == []
    missing = await client.put(
        "/api/v1/people/nobody/operator", headers=BOB, json={"operator": True}
    )
    assert missing.status_code == 404
    declared_status(app, "PUT", "/api/v1/people/{person_id}/operator", missing)


async def test_not_now_leaves_the_role_off(client: httpx.AsyncClient):
    dave = (
        await add(client, ALICE, "dave@example.test", "Dave", operator=True, approver=True)
    ).json()
    assert waiting_roles(dave) == [("approver", True, "alice")]
    [waiting] = await pending_for(client, BOB)
    declined = await decide(client, BOB, waiting, "not_now")
    assert (declined.status_code, declined.json()["decision"]) == (201, "not_now")
    assert (await roster(client))[dave["id"]]["approver"] is False
    assert (await history(client))[0]["summary"] == (
        "Bob said not now to making Dave an Approver, as Alice asked."
    )
    asked_again = await client.post(f"/api/v1/people/{dave['id']}/approver", headers=BOB)
    assert asked_again.status_code == 202


async def test_adding_with_approver_and_admin_asks_for_each_on_its_own_line(
    client: httpx.AsyncClient,
):
    dave = (await add(client, ALICE, "dave@example.test", "Dave", approver=True, admin=True)).json()
    assert (dave["operator"], dave["approver"], dave["admin"]) == (False, False, False)
    assert waiting_roles(dave) == [("approver", True, "alice"), ("admin", True, "alice")]
    assert [line["summary"] for line in (await history(client))[:3]] == [
        "Alice asked to make Dave an Admin. Another Admin must confirm.",
        "Alice asked to make Dave an Approver. Another Admin must confirm.",
        "Alice added Dave (dave@example.test).",
    ]
    assert (
        await decide(client, BOB, await about(client, BOB, dave["id"], "admin"), "not_now")
    ).status_code == 201
    assert dave["id"] in await roster(client), "the Approver request still waits for Dave"
    assert (
        await decide(client, BOB, await about(client, BOB, dave["id"], "approver"), "not_now")
    ).status_code == 201
    assert dave["id"] not in await roster(client)


async def test_not_now_to_someone_with_no_other_role_takes_them_off_the_list(
    client: httpx.AsyncClient,
):
    dave = (await add(client, ALICE, "dave@example.test", "Dave", approver=True)).json()
    assert (await me(client, {"X-Dev-User": dave["id"]}))["roles"] == []
    [waiting] = await pending_for(client, BOB)
    assert (await decide(client, BOB, waiting, "not_now")).status_code == 201
    assert dave["id"] not in await roster(client)
    gone = await client.get("/api/v1/me", headers={"X-Dev-User": dave["id"]})
    assert gone.status_code == 401
    lines = await history(client)
    assert [line["summary"] for line in lines[:2]] == [
        "Dave was removed from the list, because Dave has no other role.",
        "Bob said not now to making Dave an Approver, as Alice asked.",
    ]
    assert (lines[0]["by"], lines[0]["confirmed_by"]) == ("bob", None)
    back = await add(client, BOB, "dave@example.test", "Dave", operator=True)
    assert (back.status_code, back.json()["id"]) == (201, dave["id"])


async def test_a_closed_request_takes_off_someone_left_with_no_role(client: httpx.AsyncClient):
    gina = await confirmed_admin(client, "gina@example.test", "Gina")
    hal = (await add(client, {"X-Dev-User": gina}, "hal@example.test", "Hal", approver=True)).json()
    assert waiting_roles(hal) == [("approver", True, gina)]
    assert (await client.delete(f"/api/v1/people/{gina}", headers=ALICE)).status_code == 204
    assert hal["id"] not in await roster(client)
    assert await pending_for(client, BOB) == []
    assert [line["summary"] for line in (await history(client))[:3]] == [
        "Alice removed Gina from the list.",
        "Hal was removed from the list, because Hal has no other role.",
        "Gina’s request to make Hal an Approver was closed, because Gina left the list.",
    ]


async def test_two_approvers_always_stay(client: httpx.AsyncClient, app: FastAPI):
    floor = await client.delete("/api/v1/people/bob/approver", headers=ALICE)
    assert (floor.status_code, floor.json()["refusal"]) == (409, "two_approvers")
    declared_status(app, "DELETE", "/api/v1/people/{person_id}/approver", floor)
    gone = await client.delete("/api/v1/people/bob", headers=ALICE)
    assert (gone.status_code, gone.json()["refusal"]) == (409, "two_approvers")
    declared_status(app, "DELETE", "/api/v1/people/{person_id}", gone)
    assert (await me(client, BOB))["roles"] == ["approver", "admin"]


async def test_two_admins_always_stay(client: httpx.AsyncClient, app: FastAPI):
    await confirmed_approver(client, "erin@example.test", "Erin")
    gone = await client.delete("/api/v1/people/bob", headers=ALICE)
    assert (gone.status_code, gone.json()) == (
        409,
        {"refusal": "two_admins", "message": "At least two people must stay Admins."},
    )
    declared_status(app, "DELETE", "/api/v1/people/{person_id}", gone)
    admin_gone = await client.delete("/api/v1/people/bob/admin", headers=ALICE)
    assert (admin_gone.status_code, admin_gone.json()["refusal"]) == (409, "two_admins")
    assert (await roster(client))["bob"]["admin"] is True
    approver_gone = await client.delete("/api/v1/people/bob/approver", headers=ALICE)
    assert approver_gone.status_code == 200
    assert (await me(client, BOB))["roles"] == ["admin"]


async def test_two_removals_at_the_same_moment_leave_two_approvers(client: httpx.AsyncClient):
    dave = await confirmed_approver(client, "dave@example.test", "Dave")
    assert sum(p["approver"] for p in (await roster(client)).values()) == 3
    first, second = await asyncio.gather(
        client.delete(f"/api/v1/people/{dave}/approver", headers=ALICE),
        client.delete("/api/v1/people/alice/approver", headers=BOB),
    )
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    refused = first if first.status_code == 409 else second
    assert refused.json()["refusal"] == "two_approvers"
    assert sum(p["approver"] for p in (await roster(client)).values()) == 2


async def test_removing_a_person_takes_effect_at_once(client: httpx.AsyncClient, app: FastAPI):
    dave = (await add(client, ALICE, "dave@example.test", "Dave", operator=True)).json()
    assert (await me(client, {"X-Dev-User": dave["id"]}))["on_list"] is True
    yourself = await client.delete("/api/v1/people/alice", headers=ALICE)
    assert (yourself.status_code, yourself.json()["refusal"]) == (409, "yourself")
    removed = await client.delete(f"/api/v1/people/{dave['id']}", headers=ALICE)
    assert removed.status_code == 204
    assert (await client.get("/api/v1/me", headers={"X-Dev-User": dave["id"]})).status_code == 401
    assert dave["id"] not in await roster(client)
    assert (await history(client))[0]["summary"] == "Alice removed Dave from the list."
    missing = await client.delete(f"/api/v1/people/{dave['id']}", headers=ALICE)
    assert missing.status_code == 404
    back = await add(client, BOB, "Dave@example.test", "Dave T", operator=True)
    assert (back.status_code, back.json()["id"], back.json()["display"]) == (
        201,
        dave["id"],
        "Dave T",
    )


async def test_a_removed_approver_cannot_decide_a_run_in_the_same_minute(
    postgres: PostgresUrls, client: httpx.AsyncClient, people: People
):
    dave_id = await confirmed_approver(client, "dave@example.test", "Dave")
    dave = Principal(UserId(dave_id), frozenset({Role.APPROVER, Role.OPERATOR}), "Dave")
    async with open_harness(postgres, people=people, keep_data=True) as h:
        alice = Principal(UserId("alice"), frozenset({Role.OPERATOR, Role.APPROVER}), "Alice")
        _, _, approval_id = await work_leg_to_approval(h, by=alice)
        detail = await h.orchestrator.get_approval(approval_id, dave)
        assert detail is not None and detail.why_not is None
        assert (
            await client.delete(f"/api/v1/people/{dave_id}/approver", headers=BOB)
        ).status_code == 200
        outcome = await h.orchestrator.decide(
            approval_id, dave, 0, Verdict.APPROVE, detail.request.digest
        )
        assert outcome == DecisionRefused(Refusal.NOT_AN_APPROVER)
        bob = Principal(UserId("bob"), frozenset({Role.APPROVER}), "Bob")
        assert (await client.delete("/api/v1/people/bob", headers=ALICE)).status_code == 409
        decided = await h.orchestrator.decide(
            approval_id, bob, 0, Verdict.APPROVE, detail.request.digest
        )
        assert not isinstance(decided, DecisionRefused)


async def test_the_model_address_is_a_confirmation_for_a_second_admin(
    client: httpx.AsyncClient, app: FastAPI
):
    waiting = await save_waiting_address(client, ALICE)
    assert (waiting["kind"], waiting["summary"], waiting["about"]) == (
        "model_address",
        "Use ncs-llm-small at ai-gateway.ncs.example",
        None,
    )
    view = (await client.get("/api/v1/settings/model", headers=BOB)).json()
    assert view["pending"]["digest"] == waiting["digest"]
    assert (view["pending"]["you_can_decide"], view["you_can_change"]) == (True, True)
    approver_only = await confirmed_approver(client, "erin@example.test", "Erin")
    erin = {"X-Dev-User": approver_only}
    erin_view = (await client.get("/api/v1/settings/model", headers=erin)).json()
    assert (erin_view["pending"]["why_not"], erin_view["you_can_change"]) == (
        "Only an Admin can confirm an address.",
        False,
    )
    assert (await decide(client, erin, waiting, "confirm")).json()["refusal"] == "not_an_admin"
    direct = await client.post(
        "/api/v1/settings/model/address-decision",
        headers=erin,
        json={"verdict": "confirm", "digest": waiting["digest"]},
    )
    assert (direct.status_code, direct.json()["detail"]) == (
        403,
        "Only an Admin can change Settings.",
    )
    declared_status(app, "POST", "/api/v1/settings/model/address-decision", direct)
    assert (await decide(client, ALICE, waiting, "confirm")).status_code == 403
    confirmed = await decide(client, BOB, waiting, "confirm")
    assert (confirmed.status_code, confirmed.json()["kind"]) == (201, "model_address")
    view = (await client.get("/api/v1/settings/model", headers=BOB)).json()
    assert (view["pending"], view["active"]["model"]) == (None, "ncs-llm-small")
    assert (view["changes"][0]["by"], view["changes"][0]["confirmed_by"]) == ("alice", "bob")
    assert view["changes"][1]["summary"] == (
        "Alice asked to use ncs-llm-small at ai-gateway.ncs.example. Another Admin must confirm "
        "the new address."
    )
    assert await pending_for(client, BOB) == []


async def test_the_dev_identity_resolves_only_people_on_the_list(people: People):
    assert await people.resolve(DevIdentity(UserId("alice"))) == Principal(
        UserId("alice"), frozenset({Role.OPERATOR, Role.APPROVER, Role.ADMIN}), "Alice"
    )
    assert await people.resolve(DevIdentity(UserId("mallory"))) is None
    assert await people.person(UserId("bob")) is not None
    assert await people.person(UserId("mallory")) is None


async def test_removing_a_person_closes_the_request_about_them(
    client: httpx.AsyncClient, app: FastAPI, people: People
):
    dave = (
        await add(client, ALICE, "dave@example.test", "Dave", operator=True, approver=True)
    ).json()
    [waiting] = await pending_for(client, BOB)
    assert (await client.delete(f"/api/v1/people/{dave['id']}", headers=ALICE)).status_code == 204
    assert await pending_for(client, BOB) == []
    lines = await history(client)
    assert lines[0]["summary"] == "Alice removed Dave from the list."
    assert lines[1]["summary"] == (
        "The request to make Dave an Approver was closed, because Dave left the list."
    )
    assert (lines[1]["by"], lines[1]["confirmed_by"], lines[1]["confirmation_id"]) == (
        "alice",
        None,
        waiting["confirmation_id"],
    )
    closed = await people.confirmation(waiting["confirmation_id"])
    assert closed is not None
    assert (closed.decision, closed.decided_by) == (ConfirmationDecision.CLOSED, "alice")
    back = await add(client, BOB, "dave@example.test", "Dave", operator=True)
    assert back.status_code == 201
    stale = await decide(client, BOB, waiting, "confirm")
    assert (stale.status_code, stale.json()["refusal"]) == (409, "already_decided")
    declared_status(app, "POST", "/api/v1/confirmations/{confirmation_id}/decisions", stale)
    assert (await roster(client))[dave["id"]]["approver"] is False
    asked = await client.post(f"/api/v1/people/{dave['id']}/approver", headers=BOB)
    assert asked.status_code == 202
    [fresh] = await pending_for(client, ALICE)
    assert fresh["digest"] != waiting["digest"]


async def test_a_request_whose_asker_left_the_list_is_closed_and_can_be_asked_again(
    client: httpx.AsyncClient, people: People
):
    dave = await confirmed_admin(client, "dave@example.test", "Dave")
    erin = (await add(client, ALICE, "erin@example.test", "Erin", operator=True)).json()
    asked = await client.post(f"/api/v1/people/{erin['id']}/approver", headers={"X-Dev-User": dave})
    assert asked.status_code == 202
    [waiting] = asked.json()["pending_roles"]
    assert (await client.delete(f"/api/v1/people/{dave}", headers=ALICE)).status_code == 204
    assert await pending_for(client, BOB) == []
    assert (await roster(client))[erin["id"]]["pending_roles"] == []
    lines = await history(client)
    assert [line["summary"] for line in lines[:2]] == [
        "Alice removed Dave from the list.",
        "Dave’s request to make Erin an Approver was closed, because Dave left the list.",
    ]
    assert (lines[1]["by"], lines[1]["confirmed_by"]) == ("alice", None)
    closed = await people.confirmation(waiting["confirmation_id"])
    assert closed is not None and closed.decision is ConfirmationDecision.CLOSED
    again = await client.post(f"/api/v1/people/{erin['id']}/approver", headers=ALICE)
    assert again.status_code == 202, again.text
    [fresh] = await pending_for(client, BOB)
    assert (await decide(client, BOB, fresh, "confirm")).status_code == 201
    assert (await roster(client))[erin["id"]]["approver"] is True


async def test_a_request_whose_asker_lost_the_admin_role_is_closed(client: httpx.AsyncClient):
    erin = await confirmed_admin(client, "erin@example.test", "Erin")
    dave = (await add(client, ALICE, "dave@example.test", "Dave", operator=True)).json()
    assert (
        await client.post(f"/api/v1/people/{dave['id']}/admin", headers={"X-Dev-User": erin})
    ).status_code == 202
    lost = await client.delete(f"/api/v1/people/{erin}/admin", headers=BOB)
    assert lost.status_code == 200
    assert await pending_for(client, ALICE) == []
    lines = await history(client)
    assert [line["summary"] for line in lines[:2]] == [
        "Bob removed Erin’s Admin role.",
        "Erin’s request to make Dave an Admin was closed, because Erin is no longer an Admin.",
    ]
    assert (lines[1]["by"], lines[1]["confirmed_by"]) == ("bob", None)
    again = await client.post(f"/api/v1/people/{dave['id']}/admin", headers=BOB)
    assert again.status_code == 202, again.text


async def test_an_asker_who_lost_the_admin_role_cannot_have_it_confirmed(
    db: Database, client: httpx.AsyncClient, app: FastAPI
):
    """The request is closed when the role ends through the People list. Should the role end any
    other way, such as the runbook's change in the database, a second Admin still can't confirm
    it, though anyone may say not now."""
    erin = await confirmed_admin(client, "erin@example.test", "Erin")
    asked = await client.post("/api/v1/people/carol/admin", headers={"X-Dev-User": erin})
    assert asked.status_code == 202
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_admin = false WHERE id = %s", (erin,)
        )
    waiting = await about(client, BOB, "carol", "admin")
    assert waiting["why_not"] == "asker_gone"
    refused = await decide(client, BOB, waiting, "confirm")
    assert (refused.status_code, refused.json()["refusal"]) == (403, "asker_gone")
    declared_status(app, "POST", "/api/v1/confirmations/{confirmation_id}/decisions", refused)
    assert (await me(client, CAROL))["roles"] == ["operator"]
    assert (await decide(client, BOB, waiting, "not_now")).status_code == 201


async def save_waiting_address(client: httpx.AsyncClient, who: dict[str, str]) -> dict[str, Any]:
    saved = await client.put(
        "/api/v1/settings/model",
        headers=who,
        json={"style": "openai", "base_url": NCS, "model": "ncs-llm-small", "api_key": "k-x"},
    )
    assert saved.json()["status"] == "awaiting_confirmation", saved.text
    [waiting] = [c for c in await pending_for(client, BOB) if c["kind"] == "model_address"]
    return waiting


async def no_admin_can_confirm(
    client: httpx.AsyncClient, people: People, waiting: dict[str, Any], closed_by: str
) -> None:
    assert [c for c in await pending_for(client, BOB) if c["kind"] == "model_address"] == []
    stale = await decide(client, BOB, waiting, "confirm")
    assert (stale.status_code, stale.json()["refusal"]) == (409, "already_decided")
    direct = await client.post(
        "/api/v1/settings/model/address-decision",
        headers=BOB,
        json={"verdict": "confirm", "digest": waiting["digest"]},
    )
    assert direct.status_code == 404, direct.text
    view = (await client.get("/api/v1/settings/model", headers=BOB)).json()
    assert (view["pending"], view["active"]) == (None, None)
    closed = await people.confirmation(waiting["confirmation_id"])
    assert closed is not None
    assert (closed.decision, closed.decided_by) == (ConfirmationDecision.CLOSED, closed_by)


async def test_a_waiting_model_address_is_closed_when_its_asker_leaves_the_list(
    client: httpx.AsyncClient, people: People
):
    dave = await confirmed_admin(client, "dave@example.test", "Dave")
    waiting = await save_waiting_address(client, {"X-Dev-User": dave})
    assert (await client.delete(f"/api/v1/people/{dave}", headers=ALICE)).status_code == 204
    await no_admin_can_confirm(client, people, waiting, closed_by="alice")
    lines = await history(client)
    assert [line["summary"] for line in lines[:2]] == [
        "Alice removed Dave from the list.",
        "Dave’s request to use ncs-llm-small at ai-gateway.ncs.example was closed, because Dave "
        "left the list. Its key was deleted.",
    ]
    assert (lines[1]["area"], lines[1]["by"], lines[1]["confirmed_by"]) == ("model", "alice", None)
    assert lines[1]["confirmation_id"] == waiting["confirmation_id"]


async def test_a_waiting_model_address_is_closed_when_its_asker_loses_the_admin_role(
    client: httpx.AsyncClient, people: People
):
    await confirmed_admin(client, "erin@example.test", "Erin")
    waiting = await save_waiting_address(client, ALICE)
    lost = await client.delete("/api/v1/people/alice/admin", headers=BOB)
    assert lost.status_code == 200, lost.text
    await no_admin_can_confirm(client, people, waiting, closed_by="bob")
    lines = await history(client)
    assert [line["summary"] for line in lines[:2]] == [
        "Bob removed Alice’s Admin role.",
        "Alice’s request to use ncs-llm-small at ai-gateway.ncs.example was closed, because "
        "Alice is no longer an Admin. Its key was deleted.",
    ]
    assert (lines[1]["area"], lines[1]["by"], lines[1]["confirmed_by"]) == ("model", "bob", None)
    assert lines[1]["confirmation_id"] == waiting["confirmation_id"]


async def test_a_waiting_model_address_stays_when_someone_else_leaves(
    client: httpx.AsyncClient,
):
    dave = (await add(client, ALICE, "dave@example.test", "Dave", operator=True)).json()
    waiting = await save_waiting_address(client, ALICE)
    assert (await client.delete(f"/api/v1/people/{dave['id']}", headers=BOB)).status_code == 204
    assert [c["confirmation_id"] for c in await pending_for(client, BOB)] == [
        waiting["confirmation_id"]
    ]
    assert (await decide(client, BOB, waiting, "confirm")).status_code == 201


class LosesRoleDuringTheTest(FakeChecks):
    """Bob removes Alice's Admin role while Alice's new address is being tested."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        super().__init__()
        self._client = client

    async def test_model(self, access: Any) -> object:
        lost = await self._client.delete("/api/v1/people/alice/admin", headers=BOB)
        assert lost.status_code == 200, lost.text
        return await super().test_model(access)


async def test_a_new_address_is_not_left_waiting_once_its_asker_is_no_longer_an_admin(
    db: Database, client: httpx.AsyncClient, app: FastAPI, people: People
):
    await confirmed_admin(client, "erin@example.test", "Erin")
    app.state.model_settings = ModelSettings(
        db,
        LosesRoleDuringTheTest(client),  # type: ignore[arg-type]
        KeyBox("test-settings-secret-not-real"),
        people=people,
    )
    saved = await client.put(
        "/api/v1/settings/model",
        headers=ALICE,
        json={"style": "openai", "base_url": NCS, "model": "ncs-llm-small", "api_key": "k-x"},
    )
    assert (saved.status_code, saved.json()) == (409, {"detail": NoLongerAnAdmin().message})
    declared_status(app, "PUT", "/api/v1/settings/model", saved)
    assert await pending_for(client, BOB) == []
    view = (await client.get("/api/v1/settings/model", headers=BOB)).json()
    assert view["pending"] is None
    assert [line for line in await history(client) if line["area"] == "model"] == []


OPENAI = "https://api.openai.com/v1"


async def test_an_admin_whose_role_ended_before_the_write_cannot_replace_the_model(
    db: Database, client: httpx.AsyncClient, app: FastAPI, people: People
):
    """A known address needs no second Admin, so the save writes the active model at once. The
    role is read again at that moment, not as the request came in (ADR 0069)."""
    await confirmed_admin(client, "erin@example.test", "Erin")
    app.state.model_settings = ModelSettings(
        db,
        LosesRoleDuringTheTest(client),  # type: ignore[arg-type]
        KeyBox("test-settings-secret-not-real"),
        people=people,
    )
    saved = await client.put(
        "/api/v1/settings/model",
        headers=ALICE,
        json={"style": "openai", "base_url": OPENAI, "model": "gpt-x", "api_key": "k-x"},
    )
    assert (saved.status_code, saved.json()) == (409, {"detail": NoLongerAnAdmin().message})
    view = (await client.get("/api/v1/settings/model", headers=BOB)).json()
    assert view["active"] is None
    assert [line for line in await history(client) if line["area"] == "model"] == []


async def test_an_admin_whose_role_ended_before_the_write_cannot_turn_the_model_off(
    client: httpx.AsyncClient, app: FastAPI
):
    saved = await client.put(
        "/api/v1/settings/model",
        headers=ALICE,
        json={"style": "openai", "base_url": OPENAI, "model": "gpt-x", "api_key": "k-x"},
    )
    assert saved.json()["status"] == "saved", saved.text
    await confirmed_admin(client, "erin@example.test", "Erin")
    lost = await client.delete("/api/v1/people/alice/admin", headers=BOB)
    assert lost.status_code == 200, lost.text
    settings: ModelSettings = app.state.model_settings
    # Alice as the request read her, an Admin, with the role already ended in the People list.
    assert await settings.turn_off(ALICE_AS_SHE_WAS) == NoLongerAnAdmin()
    view = (await client.get("/api/v1/settings/model", headers=BOB)).json()
    assert view["active"]["model"] == "gpt-x"
    assert await settings.turn_off(replace(ALICE_AS_SHE_WAS, user_id=UserId("bob"))) is None


async def test_a_re_added_person_signs_in_afresh(client: httpx.AsyncClient, people: People):
    dave = (await add(client, ALICE, "dave@example.test", "Dave", operator=True)).json()
    first = await people.resolve(ExternalIdentity("oid-dave", "dave@example.test", "Dave T"))
    assert first is not None and first.user_id == dave["id"]
    assert first.display == "Dave"
    assert (await roster(client))[dave["id"]]["signed_in"] is True
    assert (await client.delete(f"/api/v1/people/{dave['id']}", headers=ALICE)).status_code == 204
    back = await add(client, ALICE, "Dave@example.test", "Dave T", operator=True)
    assert (back.status_code, back.json()["id"], back.json()["signed_in"]) == (
        201,
        dave["id"],
        False,
    )
    assert await people.resolve(ExternalIdentity("oid-dave", None, None)) is None
    again = await people.resolve(ExternalIdentity("oid-dave-2", "dave@example.test", "Dave T"))
    assert again is not None and (again.user_id, again.display) == (dave["id"], "Dave T")
    assert (await roster(client))[dave["id"]]["signed_in"] is True
    assert (await client.delete(f"/api/v1/people/{dave['id']}", headers=ALICE)).status_code == 204
    other = (await add(client, ALICE, "dave.t@example.test", "Dave T", operator=True)).json()
    assert other["id"] != dave["id"]
    assert await people.resolve(ExternalIdentity("oid-dave-2", None, None)) is None


async def test_two_first_sign_ins_at_the_same_moment_both_find_the_person(
    postgres: PostgresUrls, client: httpx.AsyncClient, people: People
):
    dave = (await add(client, ALICE, "dave@example.test", "Dave", operator=True)).json()
    identity = ExternalIdentity("oid-dave", "dave@example.test", "Dave")
    async with await psycopg.AsyncConnection.connect(postgres.owner) as holder:
        await holder.execute(
            "SELECT 1 FROM orchestration.people WHERE id = %s FOR UPDATE", (dave["id"],)
        )
        first = asyncio.create_task(people.resolve(identity))
        second = asyncio.create_task(people.resolve(identity))
        await asyncio.sleep(0.5)
        await holder.rollback()
    resolved = await asyncio.gather(first, second)
    assert [p.user_id if p is not None else None for p in resolved] == [dave["id"], dave["id"]]


async def test_the_model_address_decision_reads_roles_as_they_are_now(
    db: Database, client: httpx.AsyncClient, people: People
):
    settings = model_settings_for(db, people)
    erin = await confirmed_admin(client, "erin@example.test", "Erin")
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR, Role.ADMIN}), "Alice")
    saved = await settings.save(alice, "openai", NCS, "ncs-llm-small", "k-not-real", False)
    assert isinstance(saved, Saved) and saved.awaiting_confirmation
    pending = (await settings.view()).pending
    assert pending is not None
    signed_in_before = Principal(UserId(erin), frozenset({Role.OPERATOR, Role.ADMIN}), "Erin")
    assert (await client.delete(f"/api/v1/people/{erin}/admin", headers=BOB)).status_code == 200
    decided = await settings.decide(signed_in_before, True, pending.digest)
    assert isinstance(decided, NotAnAdmin)
    assert (await settings.view()).pending is not None
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_admin = false WHERE id = 'alice'"
        )
    bob = Principal(UserId("bob"), frozenset({Role.APPROVER, Role.ADMIN}), "Bob")
    assert isinstance(await settings.decide(bob, True, pending.digest), AskerGone)


async def test_a_decision_applies_only_to_the_address_confirmation_it_names(
    client: httpx.AsyncClient, app: FastAPI
):
    async def ask_for(base_url: str, model: str) -> dict[str, Any]:
        saved = await client.put(
            "/api/v1/settings/model",
            headers=ALICE,
            json={"style": "openai", "base_url": base_url, "model": model, "api_key": "k-x"},
        )
        assert saved.json()["status"] == "awaiting_confirmation", saved.text
        [waiting] = await pending_for(client, BOB)
        return waiting

    first = await ask_for(NCS, "ncs-llm-small")
    assert (await decide(client, BOB, first, "confirm")).status_code == 201
    second = await ask_for("https://elsewhere.example/v1", "other")
    assert second["confirmation_id"] != first["confirmation_id"]
    stale = await decide(client, BOB, {**first, "digest": second["digest"]}, "confirm")
    assert (stale.status_code, stale.json()["refusal"]) == (409, "already_decided")
    declared_status(app, "POST", "/api/v1/confirmations/{confirmation_id}/decisions", stale)
    assert [c["confirmation_id"] for c in await pending_for(client, BOB)] == [
        second["confirmation_id"]
    ]
    named = await decide(client, BOB, second, "not_now")
    assert (named.status_code, named.json()["confirmation_id"]) == (201, second["confirmation_id"])


async def test_someone_re_added_under_a_new_email_signs_in_to_the_new_record(
    client: httpx.AsyncClient, people: People
):
    dave = (await add(client, ALICE, "dave@example.test", "Dave", operator=True)).json()
    first = await people.resolve(ExternalIdentity("oid-dave", "dave@example.test", "Dave"))
    assert first is not None and first.user_id == dave["id"]
    assert (await client.delete(f"/api/v1/people/{dave['id']}", headers=ALICE)).status_code == 204
    assert await people.resolve(ExternalIdentity("oid-dave", None, None)) is None
    moved = (await add(client, ALICE, "dave.tan@example.test", "Dave Tan", operator=True)).json()
    assert moved["id"] != dave["id"]
    again = await people.resolve(ExternalIdentity("oid-dave", "dave.tan@example.test", "Dave"))
    assert again is not None and (again.user_id, again.display) == (moved["id"], "Dave Tan")
    assert await people.resolve(ExternalIdentity("oid-dave", None, None)) == again
