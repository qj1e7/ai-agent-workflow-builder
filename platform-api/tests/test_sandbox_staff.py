"""Operators' accounts in the sandbox n8n (ADR 0058, decision 3 and point 7): made through the
gateway when the person looks at their n8n access, keyed by email, the password link sealed at rest
and shown at the sandbox editor's own address, ended once access goes. Where there is no sandbox,
nothing is asked and the words say so. Nothing here reaches the platform's own n8n."""

import asyncio
import secrets
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder.drafted_workflows import Refused, cant_edit
from platform_api.db import Database, utcnow
from platform_api.orchestration import sandbox_staff
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.people_store import People
from platform_api.orchestration.sandbox_staff import (
    DIDNT_ANSWER,
    NO_SANDBOX,
    NOT_MADE,
    SET_PASSWORD,
    CanEdit,
    NoN8nAccess,
    NotYet,
    SandboxDown,
    SandboxStaff,
    StaffClosed,
)
from platform_api.orchestration.simulation_driver import NoSandboxAccount, SandboxDidntAnswer
from platform_api.orchestration.simulation_gateway import AccountOut
from platform_api.settings import settings_from_env
from platform_api.shared import Principal, Role, UserId
from platform_api.wiring import n8n_editing_of
from tests.conftest import PostgresUrls, truncate_all
from tests.support import LOCAL_ENV

pytestmark = pytest.mark.anyio

EDITOR = "http://sandbox.localhost:5690"
CAROL = UserId("carol")


@dataclass
class Clock:
    ahead: timedelta = timedelta()

    def __call__(self) -> datetime:
        return utcnow() + self.ahead


@dataclass
class Gateway:
    """The gateway's account routes, faked: one account per email, invited until accepted, with a
    new link each time it is asked, as n8n gives. Its link holds n8n's own address."""

    users: dict[str, str] = field(default_factory=dict[str, str])
    ready: set[str] = field(default_factory=set[str])
    asked: list[str] = field(default_factory=list[str])
    ended: list[str] = field(default_factory=list[str])
    down: bool = False
    refuses: bool = False
    hangs: bool = False

    async def sandbox_account(
        self, email: str
    ) -> AccountOut | NoSandboxAccount | SandboxDidntAnswer:
        self.asked.append(email)
        if self.hangs:
            await asyncio.sleep(30)
        if self.down:
            return SandboxDidntAnswer()
        if self.refuses:
            return NoSandboxAccount()
        user_id = self.users.setdefault(email, secrets.token_hex(4))
        if email in self.ready:
            return AccountOut(
                email=email, n8n_user_id=user_id, state="ready", set_password_url=None
            )
        link = f"http://n8n:5678/signup?token={secrets.token_hex(8)}"
        return AccountOut(email=email, n8n_user_id=user_id, state="invited", set_password_url=link)

    async def end_sandbox_account(self, email: str) -> SandboxDidntAnswer | None:
        if self.down:
            return SandboxDidntAnswer()
        self.ended.append(email)
        self.users.pop(email, None)
        return None

    def accept(self, email: str) -> None:
        self.ready.add(email)


@dataclass
class Lab:
    db: Database
    clock: Clock
    people: People
    gateway: Gateway
    box: KeyBox
    staff: SandboxStaff

    async def give(self, person: UserId, on: bool = True) -> None:
        async with self.db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.people SET n8n_access = %s WHERE id = %s", (on, person)
            )

    async def stored(self, person: UserId = CAROL) -> dict[str, object] | None:
        async with self.db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT email, n8n_user_id, sealed_link FROM orchestration.sandbox_accounts"
                    " WHERE person_id = %s",
                    (person,),
                )
            ).fetchone()
        return None if row is None else dict(row)


async def lab_of(postgres: PostgresUrls, sandbox: bool) -> AsyncIterator[Lab]:
    truncate_all(postgres.owner)
    clock = Clock()
    db = Database(postgres.contexts, clock=clock)
    await db.open()
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    gateway = Gateway()
    box = KeyBox("test-secret-not-real")
    staff = SandboxStaff(db, gateway if sandbox else None, box, EDITOR if sandbox else None)
    try:
        yield Lab(db, clock, people, gateway, box, staff)
    finally:
        await db.close()


@pytest.fixture
async def lab(postgres: PostgresUrls) -> AsyncIterator[Lab]:
    async for made in lab_of(postgres, sandbox=True):
        yield made


@pytest.fixture
async def bare(postgres: PostgresUrls) -> AsyncIterator[Lab]:
    async for made in lab_of(postgres, sandbox=False):
        yield made


async def test_an_operator_gets_a_sandbox_account_with_a_sealed_link_at_the_editor(lab: Lab):
    await lab.give(CAROL)
    mine = await lab.staff.mine(CAROL)
    assert (mine.access, mine.account, mine.can_open, mine.why_not, mine.editor_url) == (
        True,
        "invited",
        False,
        SET_PASSWORD,
        None,
    )
    assert lab.gateway.asked == ["carol@example.test"]
    link = mine.set_password_url
    assert link is not None and link.startswith(f"{EDITOR}/signup?token=")
    token = parse_qs(urlsplit(link).query)["token"][0]
    stored = await lab.stored()
    assert stored is not None
    sealed = str(stored["sealed_link"])
    assert token not in sealed, "the link is sealed at rest"
    assert lab.box.open(sealed) == f"http://n8n:5678/signup?token={token}"
    assert await lab.staff.login_of(CAROL) == "carol@example.test"


async def test_asking_again_is_harmless_and_a_ready_account_is_asked_once_a_minute(lab: Lab):
    await lab.give(CAROL)
    await lab.staff.mine(CAROL)
    await lab.staff.mine(CAROL)
    assert lab.gateway.asked == ["carol@example.test"] * 2, "waiting for a password: every look"
    lab.gateway.accept("carol@example.test")
    await lab.staff.mine(CAROL)
    await lab.staff.mine(CAROL)
    assert lab.gateway.asked == ["carol@example.test"] * 3
    lab.clock.ahead = timedelta(minutes=2)
    await lab.staff.mine(CAROL)
    assert lab.gateway.asked == ["carol@example.test"] * 4
    assert len(lab.gateway.users) == 1, "one account for the email, however often asked"


async def test_a_password_just_set_shows_on_the_next_load(lab: Lab):
    """Walkthrough 3, A-03: Carol set her password, and a reload within the minute still showed
    the used link and "waiting for them to set a password". Only the sandbox knows when a
    password is set, so an account waiting for one is asked again on every load."""
    await lab.give(CAROL)
    assert (await lab.staff.mine(CAROL)).account == "invited"
    lab.gateway.accept("carol@example.test")

    mine = await lab.staff.mine(CAROL)

    assert (mine.account, mine.set_password_url, mine.can_open) == ("ready", None, True)
    assert (await lab.staff.accounts(UserId("alice")))[CAROL] == "ready"


async def test_another_person_s_row_never_claims_ready_from_an_answer_older_than_the_sandbox(
    lab: Lab,
):
    """Walkthrough 3, A-01: the sandbox n8n was made again, its database empty, and Alice still
    saw Carol as ready. Another person's row is asked again once its answer is a minute old."""
    await lab.give(CAROL)
    lab.gateway.accept("carol@example.test")
    assert (await lab.staff.mine(CAROL)).account == "ready"
    assert (await lab.staff.accounts(UserId("alice")))[CAROL] == "ready"
    assert lab.gateway.asked == ["carol@example.test"], "a ready answer holds for a minute"

    lab.gateway.users.clear()
    lab.gateway.ready.clear()
    lab.clock.ahead = timedelta(minutes=2)

    assert (await lab.staff.accounts(UserId("alice")))[CAROL] == "invited"
    assert lab.gateway.asked == ["carol@example.test"] * 2


async def test_a_row_the_sandbox_does_not_answer_for_in_time_claims_no_account(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    await lab.give(CAROL)
    lab.gateway.accept("carol@example.test")
    await lab.staff.mine(CAROL)
    lab.clock.ahead = timedelta(minutes=2)
    lab.gateway.down = True
    assert (await lab.staff.accounts(UserId("alice"))).get(CAROL, "none") == "none"

    lab.gateway.down = False
    lab.gateway.hangs = True
    monkeypatch.setattr(sandbox_staff, "OTHERS_WAIT", timedelta(milliseconds=50))
    started = time.monotonic()
    listed = await lab.staff.accounts(UserId("alice"))
    assert time.monotonic() - started < 5, "the list waits for the gateway only a short time"
    assert listed.get(CAROL, "none") == "none"


async def test_once_the_password_is_set_the_editor_opens_and_the_link_is_dropped(lab: Lab):
    await lab.give(CAROL)
    await lab.staff.mine(CAROL)
    lab.gateway.accept("carol@example.test")
    lab.clock.ahead = timedelta(minutes=2)
    mine = await lab.staff.mine(CAROL)
    assert (mine.account, mine.can_open, mine.why_not, mine.editor_url) == (
        "ready",
        True,
        None,
        EDITOR,
    )
    assert mine.set_password_url is None
    stored = await lab.stored()
    assert stored is not None and stored["sealed_link"] is None


@pytest.mark.parametrize("person", ["bob", "alice"])
async def test_an_approver_gets_no_sandbox_account(lab: Lab, person: str):
    mine = await lab.staff.mine(UserId(person))
    assert (mine.access, mine.can_open, mine.set_password_url) == (False, False, None)
    assert mine.why_not is not None and "Approvers" in mine.why_not
    assert lab.gateway.asked == []


async def test_an_operator_without_n8n_access_gets_none(lab: Lab):
    mine = await lab.staff.mine(CAROL)
    assert (mine.access, mine.can_open) == (False, False)
    assert lab.gateway.asked == [] and await lab.stored() is None
    assert await lab.staff.login_of(CAROL) is None


async def test_a_gateway_that_does_not_answer_or_makes_nothing_is_said(lab: Lab):
    await lab.give(CAROL)
    lab.gateway.down = True
    mine = await lab.staff.mine(CAROL)
    assert (mine.can_open, mine.why_not, mine.set_password_url) == (False, DIDNT_ANSWER, None)
    lab.gateway.down, lab.gateway.refuses = False, True
    mine = await lab.staff.mine(CAROL)
    assert (mine.can_open, mine.why_not) == (False, NOT_MADE)
    assert await lab.stored() is None


async def test_an_invited_account_with_no_link_is_never_shown_as_ready(lab: Lab):
    await lab.give(CAROL)

    async def no_link(email: str) -> AccountOut:
        return AccountOut(email=email, n8n_user_id="u1", state="invited", set_password_url=None)

    lab.gateway.sandbox_account = no_link  # type: ignore[method-assign]
    mine = await lab.staff.mine(CAROL)
    assert (mine.can_open, mine.why_not, mine.account) == (False, DIDNT_ANSWER, "none")
    assert await lab.stored() is None


async def test_an_account_whose_person_lost_access_is_ended_through_the_gateway(lab: Lab):
    await lab.give(CAROL)
    await lab.staff.mine(CAROL)
    assert await lab.staff.settle() == []
    await lab.give(CAROL, on=False)
    lab.gateway.down = True
    assert await lab.staff.settle() == [], "a gateway that can't end it now leaves it on record"
    assert await lab.stored() is not None
    lab.gateway.down = False
    assert await lab.staff.settle() == [CAROL]
    assert lab.gateway.ended == ["carol@example.test"]
    assert await lab.stored() is None


async def test_a_changed_email_ends_the_account_under_the_old_one(lab: Lab):
    await lab.give(CAROL)
    await lab.staff.mine(CAROL)
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET email = 'carol.new@example.test' WHERE id = 'carol'"
        )
    await lab.staff.mine(CAROL)
    assert lab.gateway.ended == ["carol@example.test"]
    assert lab.gateway.asked[-1] == "carol.new@example.test"
    stored = await lab.stored()
    assert stored is not None and stored["email"] == "carol.new@example.test"


async def test_a_changed_email_makes_no_new_account_until_the_old_one_is_ended(lab: Lab):
    await lab.give(CAROL)
    await lab.staff.mine(CAROL)
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET email = 'carol.new@example.test' WHERE id = 'carol'"
        )
    lab.gateway.down = True
    await lab.staff.mine(CAROL)
    assert "carol.new@example.test" not in lab.gateway.asked
    stored = await lab.stored()
    assert stored is not None and stored["email"] == "carol@example.test", "the old one stays"
    lab.gateway.down = False
    await lab.staff.mine(CAROL)
    assert lab.gateway.ended == ["carol@example.test"]
    stored = await lab.stored()
    assert stored is not None and stored["email"] == "carol.new@example.test"


async def test_with_no_sandbox_nothing_is_asked_and_editing_is_unavailable(bare: Lab):
    await bare.give(CAROL)
    assert bare.staff.offered is False
    mine = await bare.staff.mine(CAROL)
    assert (mine.access, mine.account, mine.can_open, mine.why_not, mine.editor_url) == (
        True,
        "none",
        False,
        NO_SANDBOX,
        None,
    )
    assert await bare.staff.login_of(CAROL) is None
    assert await bare.staff.settle() == []
    assert bare.gateway.asked == []


async def test_editing_needs_a_ready_account_and_says_why_not_in_settings_words(lab: Lab):
    """Edit in n8n on a draft asks this first (ADR 0058, decision 3)."""
    assert await lab.staff.may_edit(CAROL) is False
    assert isinstance(await lab.staff.editing(CAROL), NoN8nAccess)
    refused = await lab.staff.editing(UserId("bob"))
    assert isinstance(refused, NoN8nAccess) and "Approvers" in refused.words
    await lab.give(CAROL)
    assert await lab.staff.may_edit(CAROL) is True
    assert lab.gateway.asked == [], "may_edit asks nothing of the gateway"
    assert await lab.staff.editing(CAROL) == NotYet(SET_PASSWORD)
    lab.gateway.accept("carol@example.test")
    lab.clock.ahead = timedelta(minutes=2)
    assert await lab.staff.editing(CAROL) == CanEdit(CAROL, "carol@example.test")
    lab.gateway.down = True
    lab.clock.ahead = timedelta(minutes=4)
    assert await lab.staff.editing(CAROL) == SandboxDown()
    lab.gateway.down, lab.gateway.refuses = False, True
    assert await lab.staff.editing(CAROL) == NotYet(NOT_MADE)


async def test_with_no_sandbox_nobody_may_edit(bare: Lab):
    await bare.give(CAROL)
    assert await bare.staff.may_edit(CAROL) is False
    assert await bare.staff.editing(CAROL) == StaffClosed(NO_SANDBOX)
    assert bare.gateway.asked == []


async def client_for(lab: Lab, env: dict[str, str] | None = None) -> httpx.AsyncClient:
    app = create_app({**LOCAL_ENV, **(env or {})})
    app.state.people = lab.people
    app.state.n8n_editing = lab.staff
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_me_and_my_n8n_describe_sandbox_access(lab: Lab):
    await lab.give(CAROL)
    async with await client_for(lab) as client:
        me = (await client.get("/api/v1/me", headers={"X-Dev-User": "carol"})).json()
        mine = await client.get("/api/v1/me/n8n", headers={"X-Dev-User": "carol"})
        theirs = (await client.get("/api/v1/me/n8n", headers={"X-Dev-User": "alice"})).json()
    assert me["n8n_access"] is True
    assert mine.headers["Cache-Control"] == "no-store"
    body = mine.json()
    assert body["set_password_url"].startswith(f"{EDITOR}/signup?token=")
    assert (body["account"], body["can_open"], body["login"]) == (
        "invited",
        False,
        "carol@example.test",
    )
    assert theirs["set_password_url"] is None and theirs["access"] is False


async def test_acting_as_someone_never_opens_their_n8n_sign_in(lab: Lab):
    """n8n's own editor has its own sign-in, which stays the real person's (ADR 0069, section 5).
    Bob, an Approver and an Admin, acting as Carol, sees the Portal as Carol, and her account in
    the sandbox n8n is neither made nor handed to him."""
    await lab.give(CAROL)
    bob_as_carol = {"X-Dev-User": "bob", "X-Act-As": "carol"}
    async with await client_for(lab, {"ACT_AS": "on"}) as client:
        me = (await client.get("/api/v1/me", headers=bob_as_carol)).json()
        mine = (await client.get("/api/v1/me/n8n", headers=bob_as_carol)).json()
    assert (me["id"], me["n8n_access"]) == ("carol", True)
    assert (mine["access"], mine["set_password_url"], mine["login"]) == (False, None, None)
    assert lab.gateway.asked == []


async def test_acting_as_someone_opens_your_own_n8n_sign_in(lab: Lab):
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_approver = false WHERE id = 'alice'"
        )
    await lab.give(UserId("alice"))
    await lab.give(CAROL)
    async with await client_for(lab, {"ACT_AS": "on"}) as client:
        mine = await client.get(
            "/api/v1/me/n8n", headers={"X-Dev-User": "alice", "X-Act-As": "carol"}
        )
    assert mine.status_code == 200, mine.text
    assert (mine.json()["account"], mine.json()["login"]) == ("invited", "alice@example.test")
    assert lab.gateway.asked == ["alice@example.test"]


async def test_the_people_list_says_the_sandbox_account_its_person_sees(lab: Lab):
    """One source per fact: Carol's row on the People list and her own n8n line read the same
    sandbox account, never an old staff account in the platform's n8n (ADR 0058)."""
    await lab.give(CAROL)
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET n8n_user_id = 'old-staff-account' WHERE id = 'carol'"
        )

    async def row(client: httpx.AsyncClient, person: str = "carol") -> str:
        listed = (await client.get("/api/v1/people", headers={"X-Dev-User": "alice"})).json()
        return next(p["n8n_account"] for p in listed["people"] if p["id"] == person)

    async def mine(client: httpx.AsyncClient) -> str:
        return (await client.get("/api/v1/me/n8n", headers={"X-Dev-User": "carol"})).json()[
            "account"
        ]

    async def give(client: httpx.AsyncClient, on: bool) -> str:
        given = await client.put(
            "/api/v1/people/carol/n8n-access",
            json={"n8n_access": on},
            headers={"X-Dev-User": "alice"},
        )
        assert given.status_code == 200, given.text
        return given.json()["n8n_account"]

    async with await client_for(lab) as client:
        assert await row(client) == "none", "the old staff account is not her sandbox account"
        assert (await mine(client), await row(client)) == ("invited", "invited")
        lab.gateway.accept("carol@example.test")
        lab.clock.ahead = timedelta(minutes=2)
        assert (await mine(client), await row(client)) == ("ready", "ready")
        assert await give(client, True) == "ready"
        assert [await row(client, p) for p in ("alice", "bob")] == ["none", "none"]
        assert await give(client, False) == "none", "she may no longer hold it"


async def test_on_one_load_her_row_and_her_own_line_agree_whichever_answers_first(lab: Lab):
    """Walkthrough 2, A-05: the page asks for the People list and for her own n8n line at once.
    The list read the account as the gateway last answered, a minute ago, while her own line
    asked the gateway again, so one reload showed "waiting for them to set a password" beside
    her own line saying she could open n8n."""
    await lab.give(CAROL)
    carol = {"X-Dev-User": "carol"}
    async with await client_for(lab) as client:
        assert (await client.get("/api/v1/me/n8n", headers=carol)).json()["account"] == "invited"
        lab.gateway.accept("carol@example.test")
        lab.clock.ahead = timedelta(minutes=2)

        listed = (await client.get("/api/v1/people", headers=carol)).json()
        mine = (await client.get("/api/v1/me/n8n", headers=carol)).json()

    row = next(p["n8n_account"] for p in listed["people"] if p["id"] == "carol")
    assert (row, mine["account"]) == ("ready", "ready")


async def test_without_a_sandbox_the_portal_is_told_editing_is_unavailable(bare: Lab):
    await bare.give(CAROL)
    async with await client_for(bare) as client:
        me = (await client.get("/api/v1/me", headers={"X-Dev-User": "carol"})).json()
        mine = (await client.get("/api/v1/me/n8n", headers={"X-Dev-User": "carol"})).json()
    assert me["n8n_access"] is False, "so the Portal shows no n8n button (decision 6)"
    assert (mine["can_open"], mine["why_not"], mine["editor_url"]) == (False, NO_SANDBOX, None)


SANDBOX_ENV = {
    "SIMULATION_URL": "http://simulation-gateway:8600",
    "SIMULATION_START_SECRET": "s" * 40,
    "SANDBOX_ROUTES_SECRET": "r" * 40,
    "SANDBOX_EDITOR_URL": EDITOR,
    "SETTINGS_ENCRYPTION_KEY": "k" * 40,
}


@pytest.mark.parametrize(
    ("env", "mode"),
    [
        pytest.param({}, "none", id="nothing"),
        pytest.param({"N8N_STAFF_ACCESS": "on"}, "none", id="the old staff access is gone"),
        pytest.param(SANDBOX_ENV, "sandbox", id="a sandbox"),
        pytest.param({**SANDBOX_ENV, "N8N_STAFF_ACCESS": "on"}, "sandbox", id="both"),
        pytest.param(
            {k: v for k, v in SANDBOX_ENV.items() if k != "SANDBOX_EDITOR_URL"},
            "none",
            id="a sandbox with no editor",
        ),
    ],
)
def test_people_edit_in_the_sandbox_and_then_never_in_the_platforms_n8n(
    env: dict[str, str], mode: str
):
    owner = {"N8N_OWNER_EMAIL": "owner@example.test", "N8N_OWNER_PASSWORD": "x" * 12}
    settings = settings_from_env({**LOCAL_ENV, **owner, "SETTINGS_ENCRYPTION_KEY": "k" * 40, **env})
    assert n8n_editing_of(settings) == mode


def test_the_password_words_name_the_tab_and_under_act_as_whose_link_it_is():
    """Walk Z1, B1: the tab is People, and the link shows only on its own person's row. Under Act
    as, n8n's sign-in stays the chosen person's (ADR 0069, section 5), so the refusal says the
    link is theirs and never sends the Admin to look for it."""
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR, Role.ADMIN}), "Alice")
    carol = Principal(UserId("carol"), frozenset({Role.OPERATOR}), "Carol")

    assert SET_PASSWORD == (
        "Set your password for n8n first. The link is on your row in Settings, People."
    )
    assert cant_edit(NotYet(SET_PASSWORD), carol) == Refused(SET_PASSWORD)
    assert cant_edit(NotYet(SET_PASSWORD), replace(carol, real=alice)) == Refused(
        "Carol hasn’t set a password for n8n yet. Only Carol sees the link, on their own row in "
        "Settings, People."
    )
    assert cant_edit(NotYet(NOT_MADE), replace(carol, real=alice)) == Refused(NOT_MADE)
