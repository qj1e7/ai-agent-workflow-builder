"""An Admin signs in to Confluence (ADR 0071, build step 8): the app, one attempt, and what each
guard refuses. A stand-in answers for Atlassian."""

import asyncio
import logging
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from platform_api.auth import DEV_PEOPLE
from platform_api.db import Database
from platform_api.orchestration import sign_in_attempts, sign_in_http, sign_ins
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.people_store import People
from platform_api.orchestration.sign_in_attempts import CANT_USE, SignInAttempts
from platform_api.orchestration.systems_history import read_systems_line
from platform_api.shared import Role
from tests.fake_atlassian import ACCOUNT, API, CLOUD_ID, SIGN_IN, FakeAtlassian
from tests.test_system_keys import Lab, sk

__all__ = ["sk"]

pytestmark = pytest.mark.anyio

SITE = "https://codesparks.atlassian.net"
BASE = "/api/v1/settings/sign-in/atlassian"
OURS = "http://localhost:8080"
OTHER = {**ACCOUNT, "accountId": "712020:another-account", "displayName": "Support bot"}


@dataclass
class Signing:
    sk: Lab
    atlassian: FakeAtlassian
    attempts: SignInAttempts
    asked_pauses: list[tuple[str, str, str]]
    answers: list[httpx.Response] = field(default_factory=list[httpx.Response])

    async def post(
        self, what: str, body: Any, user: str = "alice", acting: str | None = None
    ) -> httpx.Response:
        headers = {"X-Dev-User": user} | ({} if acting is None else {"X-Act-As": acting})
        method = "PUT" if what == "app" else "POST"
        answer = await self.sk.client.request(method, f"{BASE}/{what}", headers=headers, json=body)
        self.answers.append(answer)
        return answer

    async def set_app(self, **other: str) -> httpx.Response:
        pair = {
            "client_id": self.atlassian.client_id,
            "client_secret": self.atlassian.client_secret,
        }
        return await self.post("app", {**pair, **other})

    async def start(self, address: str = SITE, **who: Any) -> str:
        answer = await self.post("start", {"address": address}, **who)
        assert answer.status_code == 200, answer.text
        return answer.json()["address"]

    async def agreed(self, **who: Any) -> dict[str, str]:
        """What the browser brings back once the person agreed."""
        state, code = self.atlassian.agreed(await self.start(**who))
        return {"state": state, "code": code}

    async def connected(self) -> None:
        answer = await self.post("finish", await self.agreed())
        assert answer.status_code == 200, answer.text

    async def rows(self, table: str) -> list[dict[str, Any]]:
        async with self.sk.db.connection("orchestration") as conn:
            found = await conn.execute(f"SELECT * FROM orchestration.{table}")  # pyright: ignore
            return await found.fetchall()

    async def set_row(self, setting: str) -> None:
        async with self.sk.db.transaction("orchestration") as uow:
            await uow.conn.execute(f"UPDATE orchestration.sign_in_attempts SET {setting}")  # pyright: ignore

    def in_n8n(self) -> Any:
        [key] = self.sk.n8n.credentials.values()
        return key["data"]["oauthTokenData"]["access_token"]


def attempts_for(sk: Lab, *, offered: bool = True) -> tuple[SignInAttempts, list[Any]]:
    asked: list[tuple[str, str, str]] = []

    async def would_pause(said: str, address: str, account: str) -> int:
        asked.append((said, address, account))
        return 2

    box = KeyBox("a-test-sealing-secret")
    people = People(sk.db)
    made = SignInAttempts(sk.db, sk.keys, box, people, f"{OURS}/", would_pause, offered=offered)
    return made, asked


@pytest.fixture
async def si(sk: Lab) -> Signing:
    atlassian = FakeAtlassian()
    sk.outside.answer = atlassian.answer
    attempts, asked = attempts_for(sk)
    sk.app.state.sign_in_attempts = attempts
    sk.app.state.settings = replace(sk.app.state.settings, act_as=True)
    signing = Signing(sk, atlassian, attempts, asked)
    assert (await signing.set_app()).status_code == 200
    return signing


def refused(answer: httpx.Response) -> bool:
    return (answer.status_code, answer.json()["detail"]) == (422, CANT_USE)


# Hidden


async def test_while_it_is_not_offered_every_route_refuses_and_the_form_is_silent(si: Signing):
    body = await si.agreed()
    platform_s, _ = attempts_for(si.sk, offered=False)
    si.sk.app.state.sign_in_attempts = platform_s
    calls = len(si.atlassian.seen)

    sent = {"app": {"client_id": "x", "client_secret": "y"}, "start": {"address": SITE}}
    for route in sign_in_http.router.routes:
        what = route.path.rsplit("/", 1)[1]  # pyright: ignore
        answer = await si.post(what, sent.get(what, body if what == "finish" else {}))
        assert (answer.status_code, answer.json()) == (404, {"detail": "No such sign-in"}), what
    form = await si.sk.call("alice", "GET", "/api/v1/settings/systems/confluence/form")

    assert len(sign_in_http.router.routes) == 5
    assert [way["signs_in"] for way in form.json()["ways"]] == [None, None]
    assert len(si.atlassian.seen) == calls
    assert [row["state"] for row in await si.rows("sign_in_attempts")] == ["open"]


async def test_the_platform_offers_it_after_the_service_account_and_says_what_was_not_tried(
    si: Signing,
):
    box, people = KeyBox("a-test-sealing-secret"), People(si.sk.db)

    async def would_pause(*_: str) -> int:
        return 0

    as_wired = SignInAttempts(si.sk.db, si.sk.keys, box, people, OURS, would_pause)
    si.sk.app.state.sign_in_attempts = as_wired
    form = await si.sk.call("alice", "GET", "/api/v1/settings/systems/confluence/form")
    account, person, _ = form.json()["ways"]
    assert (account["label"], person["label"]) == ("With a service account", "By signing in")
    assert "Tested against a stand-in, not yet a real Atlassian site." in person["notes"]


async def test_once_offered_the_form_names_the_redirect_address_and_who_set_the_app(si: Signing):
    form = await si.sk.call("carol", "GET", "/api/v1/settings/systems/confluence/form")
    account, person, own = form.json()["ways"]
    assert (account["signs_in"], own["signs_in"], person["at"]) == (None, None, "atlassian.net")
    assert person["signs_in"]["returns_to"] == f"{OURS}/connect/atlassian"
    assert person["signs_in"]["app_set_by"] == "Alice"
    assert si.atlassian.client_id not in form.text


# The way through


async def test_an_admin_signs_in_and_the_system_works(si: Signing):
    answer = await si.post("finish", await si.agreed())

    assert answer.status_code == 200, answer.text
    system = answer.json()["system"]
    assert (system["address"], system["account"], system["state"]) == (
        SITE,
        "Workflow builder",
        "working",
    )
    assert system["state_words"] == "Can read pages and spaces. Can’t change anything."
    assert si.in_n8n() == si.atlassian.tokens[-1]
    assert await si.rows("sign_in_attempts") == []


async def test_the_provider_s_address_is_ours_and_carries_s256_and_no_verifier(si: Signing):
    address = await si.start("codesparks.atlassian.net")
    parts, asked = urlsplit(address), parse_qs(urlsplit(address).query)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://auth.atlassian.com/authorize"
    assert asked["redirect_uri"] == [f"{OURS}/connect/atlassian"]
    assert asked["code_challenge_method"] == ["S256"]
    assert set(asked["scope"][0].split()) == {*sign_ins.READS, "offline_access"}
    [row] = await si.rows("sign_in_attempts")
    verifier = KeyBox("a-test-sealing-secret").open(row["sealed"])
    assert verifier is not None and len(verifier) >= 43
    assert verifier not in address + str(row)


async def test_nothing_in_the_request_changes_where_it_goes(si: Signing):
    for more in ("redirect_uri", "returns_to", "authorize", "provider"):
        answer = await si.post("start", {"address": SITE, more: "https://elsewhere.example"})
        assert answer.status_code == 422
        assert "elsewhere" not in answer.text
    for address in ("https://elsewhere.example", "https://atlassian.net.elsewhere.example"):
        assert (await si.post("start", {"address": address})).status_code == 422
    elsewhere = BASE.replace("atlassian", "elsewhere")
    answer = await si.sk.call("alice", "POST", f"{elsewhere}/start", {"address": SITE})
    assert answer.status_code == 404
    assert await si.rows("sign_in_attempts") == []


async def test_a_wrong_verifier_gets_no_token(si: Signing):
    body = await si.agreed()
    box = KeyBox("a-test-sealing-secret")
    await si.set_row(f"sealed = '{box.seal('another-verifier' * 4)}'")
    answer = await si.post("finish", body)
    assert (answer.status_code, answer.json()["detail"]) == (422, sign_ins.CODE_REFUSED)
    assert si.atlassian.tokens == []


# Who may finish


async def test_the_state_is_random_and_kept_only_as_a_hash(si: Signing):
    one, two = [parse_qs(urlsplit(await si.start()).query)["state"][0] for _ in range(2)]
    assert one != two and min(len(one), len(two)) >= 43
    rows = str(await si.rows("sign_in_attempts"))
    assert one not in rows and two not in rows


async def test_an_answer_is_used_once(si: Signing):
    body = await si.agreed()
    assert (await si.post("finish", body)).status_code == 200
    assert refused(await si.post("finish", body))


async def test_of_two_finishes_at_once_one_wins(si: Signing):
    body = await si.agreed()
    answers = await asyncio.gather(*(si.post("finish", body) for _ in range(4)))
    assert sorted(a.status_code for a in answers) == [200, 422, 422, 422]
    assert len([r for r in si.atlassian.seen if str(r.url) == SIGN_IN]) == 1


async def test_a_state_nobody_started_is_refused(si: Signing):
    body = await si.agreed()
    assert refused(await si.post("finish", {**body, "state": "a-state-nobody-started"}))
    assert si.atlassian.tokens == []


async def test_an_attempt_ends_after_ten_minutes(si: Signing):
    body = await si.agreed()
    await si.set_row("ends_at = ends_at - interval '10 minutes'")
    assert refused(await si.post("finish", body))
    assert si.atlassian.tokens == []


async def test_another_provider_s_answer_is_refused(si: Signing):
    body = await si.agreed()
    await si.set_row("provider = 'another'")
    assert refused(await si.post("finish", body))


@pytest.mark.parametrize(
    ("started", "finished"),
    [
        pytest.param({"user": "alice"}, {"user": "bob"}, id="another Admin"),
        pytest.param({"user": "alice"}, {"user": "bob", "acting": "alice"}, id="acting as them"),
        pytest.param({"user": "bob", "acting": "alice"}, {"user": "alice"}, id="acted for them"),
        pytest.param({"user": "alice"}, {"user": "alice", "acting": "bob"}, id="switched person"),
    ],
)
async def test_only_the_same_person_really_acting_finishes_it(
    si: Signing,
    started: dict[str, str],
    finished: dict[str, str],
    caplog: pytest.LogCaptureFixture,
):
    body = await si.agreed(**started)
    assert refused(await si.post("finish", body, **finished))
    assert (await si.post("cancel", {"state": body["state"]}, **finished)).status_code == 204
    assert si.atlassian.tokens == []
    assert "started it" in caplog.text
    assert (await si.post("finish", body, **started)).status_code == 200, "still the first one's"


async def test_someone_acting_as_an_admin_finishes_what_they_started_and_the_history_says_both(
    si: Signing,
):
    body = await si.agreed(user="bob", acting="alice")
    assert (await si.post("finish", body, user="bob", acting="alice")).status_code == 200
    [change] = [c for c in await si.rows("settings_changes") if "was connected" in c["summary"]]
    assert (change["changed_by"], change["changed_by_real"]) == ("alice", "bob")


async def test_an_operator_may_do_none_of_it(si: Signing):
    body = await si.agreed()
    for what, sent in (("start", {"address": SITE}), ("finish", body), ("app", {})):
        assert (await si.post(what, sent, user="carol")).status_code == 403


async def test_an_admin_who_lost_the_role_can_t_finish(si: Signing, db: Database):
    """The route reads a role held in memory here, so this is the check in the transaction."""
    body = await si.agreed()
    alice = next(p for p in DEV_PEOPLE if p.id == "alice")
    assert Role.ADMIN in alice.roles
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute("UPDATE orchestration.people SET is_admin = false")
    person = await si.sk.app.state.people.person("alice")
    admin = replace(person, roles=alice.roles)
    provider = sign_in_attempts.PROVIDERS["atlassian"]
    answer = await si.attempts.finish(provider, body["state"], body["code"], admin)
    assert isinstance(answer, sign_in_attempts.NotAnAdmin)
    assert si.atlassian.tokens == []


async def test_a_new_start_ends_the_one_before_even_one_that_is_finishing(si: Signing):
    first = await si.agreed()
    second = await si.agreed()
    assert refused(await si.post("finish", first))

    async def started_again_meanwhile(request: httpx.Request) -> httpx.Response:
        if str(request.url) == SIGN_IN:
            await si.start()
        return await si.atlassian.answer(request)

    si.sk.outside.answer = started_again_meanwhile
    assert refused(await si.post("finish", second))
    assert await si.sk.row("confluence") is None
    [row] = await si.rows("sign_in_attempts")
    assert row["state"] == "open"


async def test_a_new_app_ends_what_the_old_one_started(si: Signing):
    body = await si.agreed()
    await si.set_app()
    assert refused(await si.post("finish", body))


# Nothing changes until it passes


async def test_the_key_in_use_stays_until_the_test_passes(si: Signing):
    await si.sk.put("confluence", si.atlassian.fields)
    before = (await si.rows("system_sign_ins"), si.in_n8n())

    si.atlassian.spaces = []
    answer = await si.post("finish", await si.agreed())
    assert answer.status_code == 422
    assert "sees no space" in answer.json()["detail"]
    si.atlassian.spaces = [{"id": "1"}]
    si.atlassian.instead[f"{API}/ex/confluence/{CLOUD_ID}/wiki/rest/api/user/current"] = (
        httpx.Response(403, json={})
    )
    answer = await si.post("finish", await si.agreed())
    assert (answer.status_code, answer.json()["detail"]) == (503, sign_ins.WHOSE)

    assert (await si.rows("system_sign_ins"), si.in_n8n()) == before
    assert await si.rows("sign_in_attempts") == []


async def test_the_same_account_again_is_a_renewal_and_asks_nothing(si: Signing):
    await si.connected()
    await si.connected()
    assert si.asked_pauses == []
    last = (await si.sk.history())[-1][1]
    assert last.startswith("Confluence’s sign-in was renewed. Before: ")
    assert last.count("with a person’s sign-in that can read pages and spaces") == 2


async def test_another_account_asks_first_and_only_a_yes_moves_it(si: Signing):
    await si.connected()
    held = si.in_n8n()
    si.atlassian.account = OTHER
    body = await si.agreed()
    answer = await si.post("finish", body)

    assert answer.json() == {
        "system": None,
        "moves": {
            "address": SITE,
            "account": "Support bot",
            "was_address": SITE,
            "was_account": "Workflow builder",
            "pauses": 2,
        },
    }
    assert si.asked_pauses == [("Confluence", SITE, OTHER["accountId"])]
    row = await si.sk.row("confluence")
    assert row is not None and row["account"] == "Workflow builder"
    assert si.in_n8n() == held
    assert refused(await si.post("finish", body))

    state = {"state": body["state"]}
    assert refused(await si.post("move", state, user="bob"))
    assert refused(await si.post("move", state, user="bob", acting="alice"))
    moved = await si.post("move", state)
    assert moved.json()["system"]["account"] == "Support bot"
    assert si.in_n8n() == si.atlassian.tokens[-1]
    assert refused(await si.post("move", state))


async def test_a_yes_to_one_move_is_no_yes_to_another(si: Signing):
    await si.connected()
    si.atlassian.account = OTHER
    body = await si.agreed()
    assert (await si.post("finish", body)).json()["moves"]["was_account"] == "Workflow builder"
    async with si.sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET account = 'a-third', account_name = 'Third'"
        )
    again = (await si.post("move", {"state": body["state"]})).json()
    assert (again["system"], again["moves"]["was_account"]) == (None, "Third")
    assert (await si.post("move", {"state": body["state"]})).json()["moves"] is None


async def test_an_attempt_left_behind_ends_with_its_tokens_whichever_copy_it_was(si: Signing):
    await si.connected()
    si.atlassian.account = OTHER
    body = await si.agreed()
    await si.post("finish", body)
    after_a_crash, _ = attempts_for(si.sk)
    assert await after_a_crash.end_old() == 0
    await si.set_row("ends_at = ends_at - interval '10 minutes'")
    assert refused(await si.post("move", {"state": body["state"]}))
    stop = asyncio.Event()
    sweeping = asyncio.create_task(after_a_crash.sweep_forever(stop, timedelta(milliseconds=10)))
    async with asyncio.timeout(5):
        while await si.rows("sign_in_attempts"):
            await asyncio.sleep(0.01)
    stop.set()
    await sweeping


async def test_a_copy_that_stops_while_it_finishes_leaves_no_secret(si: Signing):
    body = await si.agreed()

    async def stops(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("the copy stopped")

    si.sk.outside.answer = stops
    with pytest.raises(RuntimeError):
        await si.post("finish", body)
    [row] = await si.rows("sign_in_attempts")
    assert (row["state"], row["sealed"]) == ("finishing", None)


async def test_a_cancelled_sign_in_is_over(si: Signing):
    body = await si.agreed()
    assert (await si.post("cancel", {"state": body["state"]})).status_code == 204
    assert refused(await si.post("finish", body))


# Secrets and the log


async def test_no_answer_log_or_row_tells_a_secret(si: Signing, caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)
    await si.set_app()
    body = await si.agreed()
    await si.post("finish", body)
    si.atlassian.account = OTHER
    waits = await si.agreed()
    await si.post("finish", waits)
    tables = ("sign_in_apps", "sign_in_attempts", "system_sign_ins", "settings_changes")
    rows = str([await si.rows(t) for t in tables])
    await si.post("finish", {**waits, "extra": "x"})
    await si.post("finish", {"state": ["x"], "code": body["code"]})
    await si.post("app", {"client_id": 1, "client_secret": si.atlassian.client_secret})
    si.atlassian.client_secret, old = "another", si.atlassian.client_secret
    spent = await si.agreed()
    failed = await si.post("finish", spent)
    assert failed.json()["detail"] == sign_ins.APP_REFUSED

    secret = [old, *si.atlassian.tokens, *si.atlassian.refresh_tokens]
    secret += [body["code"], waits["code"], spent["code"]]
    states = [body["state"], waits["state"], spent["state"]]
    starts = "\n".join(a.text for a in si.answers if "auth.atlassian.com/authorize" in a.text)
    others = "\n".join(a.text for a in si.answers if "auth.atlassian.com/authorize" not in a.text)
    in_n8n = "\n".join(si.sk.n8n.sent)
    for hidden in secret:
        assert hidden not in starts + others + caplog.text + rows
    for hidden in states:
        assert hidden not in others + caplog.text + rows
    for hidden in (old, *si.atlassian.refresh_tokens):
        assert hidden not in in_n8n


async def test_the_history_names_who_the_site_the_account_and_the_way(si: Signing):
    await si.connected()
    await si.set_app()
    si.atlassian.spaces = []
    await si.post("finish", await si.agreed())

    lines = await si.sk.history()
    assert lines == [
        ("alice", "Confluence’s sign-in app was set up."),
        (
            "alice",
            f"Confluence was connected at {SITE}, as Workflow builder (account ID "
            "712020:made-up-account), with a person’s sign-in that can read pages and spaces.",
        ),
        ("alice", "Confluence’s sign-in app was changed."),
        (
            "alice",
            f"Confluence’s sign-in at {SITE}, with a person’s sign-in, wasn’t accepted. "
            "Nothing changed.",
        ),
    ]
    assert all(read_systems_line(words) is not None for _, words in lines)


async def test_the_history_says_who_really_set_the_app_and_whose_sign_in_failed(si: Signing):
    si.atlassian.spaces = []
    app = {"client_id": si.atlassian.client_id, "client_secret": si.atlassian.client_secret}
    await si.post("app", app, user="bob", acting="alice")
    body = await si.agreed(user="bob", acting="alice")
    assert (await si.post("finish", body, user="bob", acting="alice")).status_code == 422
    changes = await si.rows("settings_changes")
    ours = [c for c in changes if "sign-in" in c["summary"]]
    assert [(c["changed_by"], c["changed_by_real"]) for c in ours] == [
        ("alice", None),
        ("alice", "bob"),
        ("alice", "bob"),
    ]


async def test_the_app_comes_first(si: Signing):
    async with si.sk.db.transaction("orchestration") as uow:
        await uow.conn.execute("DELETE FROM orchestration.sign_in_apps")
    answer = await si.post("start", {"address": SITE})
    assert answer.json()["detail"] == "Set up the app at Atlassian first."
    for pair in ({"client_id": " "}, {"client_secret": "two\nlines"}):
        assert (await si.set_app(**pair)).status_code == 422


# Less access


async def test_a_sign_in_that_can_do_less_never_takes_the_place_of_one_that_changes_pages(
    si: Signing,
):
    si.atlassian.scopes += f" {sign_ins.CHANGES}"
    await si.connected()
    held = si.in_n8n()
    si.atlassian.scopes = si.atlassian.scopes.removesuffix(f" {sign_ins.CHANGES}")
    answer = await si.post("finish", await si.agreed())
    assert (answer.status_code, answer.json()["detail"]) == (422, sign_ins.LESS_ACCESS)
    assert si.in_n8n() == held
    assert await si.rows("sign_in_attempts") == []
