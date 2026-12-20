"""Act as, the server side (ADR 0069, section 5). On a test environment an Admin sends X-Act-As
with a person's id, and every request works as that person. Any failed check answers 403 and
never answers as the person really signed in."""

import logging
from typing import Any

import pytest
from fastapi import FastAPI

from platform_api.app import create_app
from platform_api.auth import NOT_ON_THE_LIST, ConfigError, InMemoryPeople, PeopleDirectory
from platform_api.builder.http import SET_UP_OR_RUN
from platform_api.builder.watchlist import NoWatchlist
from platform_api.shared import ExternalIdentity, Identity, Principal, Role, UserId
from tests.declared import FakeWatchlist, app_with
from tests.oidc_support import NOBODY_CLAIMS, OIDC_ENV, Clock, FakeIssuer, bearer, oidc_app, token
from tests.support import LOCAL_ENV, TestClient

ON = {"ACT_AS": "on"}
ALICE = {"X-Dev-User": "alice"}
"""An Operator, an Approver and an Admin."""
BOB = {"X-Dev-User": "bob"}
"""An Approver and an Admin, no Operator."""
CAROL = {"X-Dev-User": "carol"}
"""An Operator, no Admin."""

ACT_AS_OFF = "Act as is off here."
ONE_ACT_AS = "Send one X-Act-As header, with a person’s id."
ONLY_ADMINS = "Only an Admin can act as someone."
NOT_LISTED = "That person isn’t on the People list."
RUNS = "/api/v1/runs"
ME = "/api/v1/me"
SCHEDULE = "/api/v1/watchlist/schedule?expected_version=1"


def acting(who: dict[str, str], chosen: str) -> dict[str, str]:
    return {**who, "X-Act-As": chosen}


class SeenWatchlist(FakeWatchlist):
    """Records who each Operator-only schedule change reached the watchlist as."""

    def __init__(self) -> None:
        self.seen: list[Principal] = []

    async def turn_off_schedule(self, principal: object, expected: int) -> object:
        assert isinstance(principal, Principal)
        self.seen.append(principal)
        return NoWatchlist()


class AskedPeople:
    """A People list that records each person asked for by id."""

    def __init__(self, people: PeopleDirectory) -> None:
        self._people = people
        self.asked: list[UserId] = []

    async def resolve(self, identity: Identity) -> Principal | None:
        return await self._people.resolve(identity)

    async def person(self, person_id: UserId) -> Principal | None:
        self.asked.append(person_id)
        return await self._people.person(person_id)

    async def listed(self) -> list[Principal]:
        return await self._people.listed()


def client_for(env: dict[str, str] | None = None) -> tuple[FastAPI, TestClient]:
    app = app_with(env=ON if env is None else env)
    return app, TestClient(app)


def people_of(app: FastAPI) -> InMemoryPeople:
    people: InMemoryPeople = app.state.people
    return people


def test_act_as_on_starts_on_localhost_and_refuses_another_host():
    create_app({**LOCAL_ENV, **ON})
    with pytest.raises(ConfigError, match="ACT_AS=on"):
        create_app({**OIDC_ENV, **ON, "PUBLIC_BASE_URL": "https://portal.example.test"})


@pytest.mark.parametrize("headers", [ALICE, acting(ALICE, "alice")], ids=["none", "yourself"])
def test_no_header_or_naming_yourself_changes_nothing(headers: dict[str, str]):
    _, client = client_for()
    me = client.get(ME, headers=headers).json()
    assert (me["id"], me["real_person"]) == ("alice", None)


def test_naming_yourself_changes_nothing_even_where_act_as_is_off():
    _, client = client_for(env={})
    assert client.get(RUNS, headers=acting(ALICE, "alice")).status_code == 200


@pytest.mark.parametrize(
    ("env", "headers", "words"),
    [
        pytest.param({}, acting(ALICE, "carol"), ACT_AS_OFF, id="act as is off"),
        pytest.param(ON, acting(CAROL, "bob"), ONLY_ADMINS, id="an Operator who is no Admin"),
        pytest.param(ON, acting(ALICE, "mallory"), NOT_LISTED, id="nobody of that id"),
    ],
)
def test_a_refused_act_as_answers_403_and_never_as_the_real_person(
    env: dict[str, str], headers: dict[str, str], words: str
):
    _, client = client_for(env)
    for path in (RUNS, ME):
        response = client.get(path, headers=headers)
        assert (response.status_code, response.json()) == (403, {"detail": words}), path


@pytest.mark.parametrize(
    ("env", "sent"),
    [
        pytest.param(ON, [("X-Act-As", "")], id="blank"),
        pytest.param(ON, [("X-Act-As", "  ")], id="spaces"),
        pytest.param({}, [("X-Act-As", "")], id="blank where act as is off"),
        pytest.param(ON, [("X-Act-As", "carol"), ("X-Act-As", "bob")], id="two people"),
        pytest.param(ON, [("X-Act-As", "alice"), ("X-Act-As", "bob")], id="yourself, then bob"),
        pytest.param(ON, [("X-Act-As", ""), ("X-Act-As", "bob")], id="blank, then bob"),
    ],
)
def test_a_blank_or_repeated_header_is_refused_never_answered_as_the_real_person(
    env: dict[str, str], sent: list[tuple[str, str]]
):
    _, client = client_for(env)
    for path in (RUNS, ME):
        response = client.get(path, headers=[*ALICE.items(), *sent])
        assert (response.status_code, response.json()) == (403, {"detail": ONE_ACT_AS}), path


@pytest.mark.parametrize(
    "chosen",
    ["carol/../bob", "carol bob", "carol;", "carol.bob", "c" * 65, "%63arol"],
)
def test_a_person_id_of_the_wrong_shape_is_refused_before_any_lookup(chosen: str):
    app, client = client_for()
    asked = AskedPeople(people_of(app))
    app.state.people = asked
    response = client.get(RUNS, headers=acting(ALICE, chosen))
    assert (response.status_code, response.json()) == (403, {"detail": NOT_LISTED})
    assert asked.asked == []


def test_someone_not_on_the_list_is_refused_rather_than_shown_as_not_listed():
    app, client = client_for()

    async def stranger(request: object) -> ExternalIdentity:
        return ExternalIdentity(subject="oid-zed", user_name="zed@example.test", name="Zed")

    app.state.authenticator = stranger
    assert client.get(ME).json()["on_list"] is False
    response = client.get(ME, headers={"X-Act-As": "carol"})
    assert (response.status_code, response.json()) == (403, {"detail": NOT_ON_THE_LIST})


def test_a_missing_dev_sign_in_is_still_401():
    _, client = client_for()
    assert client.get(RUNS, headers={"X-Act-As": "carol"}).status_code == 401


def test_the_rules_see_the_chosen_person():
    app, client = client_for()
    watchlist = SeenWatchlist()
    app.state.watchlist = watchlist

    as_carol = client.delete(SCHEDULE, headers=acting(BOB, "carol"))
    as_bob = client.delete(SCHEDULE, headers=acting(ALICE, "bob"))

    assert as_carol.status_code == 404, "past the Operator check, to the watchlist"
    [seen] = watchlist.seen
    assert (seen.user_id, seen.roles) == ("carol", frozenset({Role.OPERATOR}))
    assert seen.real is not None and seen.real.user_id == "bob"
    assert (as_bob.status_code, as_bob.json()) == (403, {"detail": SET_UP_OR_RUN})


def test_the_next_request_is_refused_once_the_chosen_person_leaves_the_list():
    app, client = client_for()
    assert client.get(RUNS, headers=acting(ALICE, "carol")).status_code == 200
    people_of(app).remove(UserId("carol"))
    response = client.get(RUNS, headers=acting(ALICE, "carol"))
    assert (response.status_code, response.json()) == (403, {"detail": NOT_LISTED})


def test_the_next_request_is_refused_once_the_real_person_is_no_admin():
    app, client = client_for()
    assert client.get(RUNS, headers=acting(ALICE, "carol")).status_code == 200
    people_of(app).put(
        Principal(UserId("alice"), frozenset({Role.OPERATOR, Role.APPROVER}), "Alice")
    )
    response = client.get(RUNS, headers=acting(ALICE, "carol"))
    assert (response.status_code, response.json()) == (403, {"detail": ONLY_ADMINS})


def test_me_describes_the_chosen_person_and_names_the_real_one():
    _, client = client_for()
    assert client.get(ME, headers=acting(ALICE, "carol")).json() == {
        "id": "carol",
        "display": "Carol",
        "roles": ["operator"],
        "on_list": True,
        "n8n_access": False,
        "time_zone": "Asia/Singapore",
        "approval_off": None,
        "real_person": {"id": "alice", "display": "Alice"},
        "can_act_as": True,
        "practice_jira": True,
    }


@pytest.mark.parametrize(
    ("env", "headers", "can"),
    [
        pytest.param(ON, ALICE, True, id="an Admin where it is on"),
        pytest.param(ON, CAROL, False, id="no Admin"),
        pytest.param({}, ALICE, False, id="an Admin where it is off"),
        pytest.param(ON, acting(BOB, "carol"), True, id="an Admin acting as no Admin"),
    ],
)
def test_me_says_whether_the_real_person_may_act_as_someone(
    env: dict[str, str], headers: dict[str, str], can: bool
):
    _, client = client_for(env)
    assert client.get(ME, headers=headers).json()["can_act_as"] is can


def test_act_as_works_on_top_of_real_sign_in():
    app = oidc_app(FakeIssuer(), Clock(), {**OIDC_ENV, **ON})
    client = TestClient(app)
    me: dict[str, Any] = client.get(ME, headers={**bearer(token()), "X-Act-As": "carol"}).json()
    assert (me["id"], me["real_person"]) == ("carol", {"id": "alice", "display": "Alice"})
    nobody = client.get(ME, headers={**bearer(token(claims=NOBODY_CLAIMS)), "X-Act-As": "carol"})
    assert (nobody.status_code, nobody.json()) == (403, {"detail": NOT_ON_THE_LIST})


def test_the_contract_declares_the_header_whether_act_as_is_on_or_off():
    schema = create_app({**LOCAL_ENV, **ON}).openapi()
    scheme = schema["components"]["securitySchemes"]["ActAs"]
    assert (scheme["type"], scheme["in"], scheme["name"]) == ("apiKey", "header", "X-Act-As")
    assert schema == create_app(LOCAL_ENV).openapi()


RESTORE = "/api/v1/watchlist/software/sw_gone/restore"


def test_a_change_while_acting_logs_both_people_the_method_and_the_route(
    caplog: pytest.LogCaptureFixture,
):
    _, client = client_for()
    with caplog.at_level(logging.INFO, logger="platform_api.auth"):
        client.post(RESTORE, headers=acting(BOB, "carol"))
        client.get(RUNS, headers=acting(BOB, "carol"))
        client.post(RESTORE, headers=CAROL)
        client.post(RESTORE, headers=acting(CAROL, "carol"))
    lines = [r.getMessage() for r in caplog.records if r.name == "platform_api.auth"]
    assert lines == [
        "Act as: bob, acting as carol, sent POST /api/v1/watchlist/software/{software_id}/restore"
    ]
