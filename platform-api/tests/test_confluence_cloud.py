"""Confluence Cloud by service account (ADR 0071, build step 2): the form, the sign-in platform-api
keeps, and its test. A stand-in answers for Atlassian. Nobody is offered it until step 4."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from platform_api.builder.deploys import Described, moved_places
from platform_api.orchestration import sign_ins
from platform_api.orchestration.confluence_rest import ConfluencePages, ConfluenceRefused
from platform_api.orchestration.keys_in_use import KeyUnusable
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.sign_ins import SignIns, Token
from platform_api.orchestration.system_catalogue import NOT_AT_ATLASSIAN
from platform_api.orchestration.systems_history import read_systems_line
from platform_api.wiring import SystemsHeld
from tests.fake_atlassian import ACCOUNT, API, CLOUD_ID, READ, SIGN_IN, FakeAtlassian, a_site
from tests.support import offer_confluence_cloud
from tests.test_own_confluence import USER, WIKI, a_day_passes, a_token
from tests.test_system_keys import Lab, sk

__all__ = ["sk"]

pytestmark = pytest.mark.anyio

SITE = "https://codesparks.atlassian.net"
SITES = f"{API}/oauth/token/accessible-resources"
WIKI_API = f"{API}/ex/confluence/{CLOUD_ID}/wiki"
ONLY_READS = "Can read pages and spaces. Can’t change anything."


@pytest.fixture
def offered(monkeypatch: pytest.MonkeyPatch) -> None:
    offer_confluence_cloud(monkeypatch)


@pytest.fixture
def atlassian(sk: Lab, offered: None) -> FakeAtlassian:
    stand_in = FakeAtlassian()
    sk.outside.answer = stand_in.answer
    return stand_in


async def saved(sk: Lab, fields: dict[str, str]) -> dict[str, Any]:
    answer = await sk.put("confluence", fields)
    assert answer.status_code == 200, answer.text
    return answer.json()["system"]


async def refused(sk: Lab, fields: dict[str, str], status: int = 422) -> str:
    answer = await sk.put("confluence", fields)
    assert answer.status_code == status, answer.text
    return answer.json()["detail"]


async def check(sk: Lab) -> httpx.Response:
    return await sk.call("alice", "POST", "/api/v1/settings/systems/confluence/check")


async def stored(sk: Lab, table: str) -> list[dict[str, Any]]:
    async with sk.db.connection("orchestration") as conn:
        return await (await conn.execute(f"SELECT * FROM orchestration.{table}")).fetchall()  # pyright: ignore


# Hidden until step 4


async def test_nobody_is_offered_it_and_an_atlassian_address_is_refused_before_anything_is_asked(
    sk: Lab,
):
    stand_in = FakeAtlassian()
    sk.outside.answer = stand_in.answer
    form = await sk.call("alice", "GET", "/api/v1/settings/systems/confluence/form")
    listed = await sk.call("alice", "GET", "/api/v1/settings/systems")

    assert form.json()["ways"] == []
    assert "service account" not in form.text + listed.text
    assert await refused(sk, {"address": SITE, "accessToken": a_token()}) == NOT_AT_ATLASSIAN
    await refused(sk, stand_in.fields)
    assert stand_in.seen == []
    assert await sk.row("confluence") is None


# The form


async def test_the_address_decides_what_the_form_asks(sk: Lab, offered: None):
    form = (await sk.call("bob", "GET", "/api/v1/settings/systems/confluence/form")).json()

    assert [f["label"] for f in form["fields"]] == ["Web address"]
    cloud, own = form["ways"]
    assert (cloud["at"], cloud["label"]) == ("atlassian.net", "With a service account")
    assert [(f["label"], f["kind"], f["required"]) for f in cloud["fields"]] == [
        ("Client ID", "text", True),
        ("Client secret", "secret", True),
    ]
    assert cloud["notes"][-1] == "Tested against a stand-in, not yet a real Atlassian site."
    assert own["at"] is None
    assert [f["label"] for f in own["fields"]] == ["Access token"]
    assert "n8n’s Confluence block can’t reach this server." in own["notes"][0]


async def test_a_field_of_the_other_way_is_refused(sk: Lab, atlassian: FakeAtlassian):
    await refused(sk, {"address": SITE, "accessToken": a_token()})
    await refused(sk, {**atlassian.fields, "address": WIKI})
    assert atlassian.seen == []


async def test_the_card_names_the_site_the_account_and_what_the_sign_in_may_do(
    sk: Lab, atlassian: FakeAtlassian
):
    row = await saved(sk, atlassian.fields)

    assert (row["address"], row["account"], row["state"]) == (SITE, "Workflow builder", "working")
    assert row["state_words"] == ONLY_READS
    assert (row["reads"], row["changes"], row["ours_only"]) == ([], [], False), (
        "no workflow can use it yet, and the card doesn't say one can"
    )
    assert row["notes"] == [
        "Workflows read whatever this key can read, for anyone who builds them. Use a key that "
        "sees only what the team should read.",
        "Tested against a stand-in, not yet a real Atlassian site.",
    ]


@pytest.mark.parametrize(
    "typed",
    [
        "codesparks.atlassian.net",
        "https://codesparks.atlassian.net/wiki",
        "https://CODESPARKS.Atlassian.net/wiki/spaces/SUP",
        "http://codesparks.atlassian.net",
    ],
)
async def test_one_site_is_one_address_however_it_is_typed(
    sk: Lab, atlassian: FakeAtlassian, typed: str
):
    row = await saved(sk, {**atlassian.fields, "address": typed})
    assert row["address"] == SITE


@pytest.mark.parametrize("typed", ["atlassian.net", "https://a.b.atlassian.net", f"{SITE}:8443"])
async def test_an_address_that_is_no_one_site_is_refused(
    sk: Lab, atlassian: FakeAtlassian, typed: str
):
    said = await refused(sk, {**atlassian.fields, "address": typed})
    assert said == (
        "Web address isn’t one Atlassian site. Use your site’s own address, such as "
        "codesparks.atlassian.net."
    )
    assert atlassian.seen == []


async def test_only_an_admin_connects_or_checks_it(sk: Lab, atlassian: FakeAtlassian):
    assert (await sk.put("confluence", atlassian.fields, user="carol")).status_code == 403
    assert atlassian.seen == []


# The secret and the token


async def test_the_secret_goes_only_to_the_token_address_and_the_token_only_to_the_api(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    assert (await check(sk)).status_code == 200

    for request in atlassian.seen:
        everything = f"{request.url} {request.headers} {request.content.decode()}"
        if str(request.url) == SIGN_IN:
            assert atlassian.client_secret not in f"{request.url} {request.headers}"
        else:
            assert request.method == "GET" and request.url.host == "api.atlassian.com"
            assert atlassian.client_secret not in everything
            assert atlassian.client_id not in everything
            assert not any(t in str(request.url) for t in atlassian.tokens)


async def test_n8n_gets_only_the_token_and_nothing_else_tells_the_secret_or_a_token(
    sk: Lab, atlassian: FakeAtlassian, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)
    answers = [await sk.put("confluence", atlassian.fields)]
    answers.append(await check(sk))
    await sk.keys.sweep()
    await a_day_passes(sk)
    await sk.keys.sweep()
    other = FakeAtlassian().client_secret
    answers.append(await sk.put("confluence", {**atlassian.fields, "clientSecret": other}))
    answers.append(await sk.call("bob", "GET", "/api/v1/settings/systems"))
    answers.append(await sk.call("bob", "GET", "/api/v1/settings/history"))
    tables = [await stored(sk, t) for t in ("system_keys", "system_sign_ins", "settings_changes")]

    in_n8n = "\n".join(sk.n8n.sent)
    assert atlassian.tokens[0] in in_n8n
    for never in (atlassian.client_secret, other, atlassian.client_id):
        assert never not in in_n8n
    places = {
        "an answer": "\n".join(a.text for a in answers),
        "a log": caplog.text,
        "the database": str(tables),
    }
    for hidden in (atlassian.client_secret, other, *atlassian.tokens):
        assert [place for place, held in places.items() if hidden in held] == []
    assert atlassian.client_id not in caplog.text + places["an answer"]


async def test_what_platform_api_holds_never_prints_itself():
    now = datetime.now(UTC)
    token = Token("a-token", frozenset(), now, now)
    assert "a-token" not in repr(token)


@pytest.mark.parametrize("asked", [SIGN_IN, SITES, f"{WIKI_API}/api/v2/spaces"])
async def test_a_redirect_carries_nothing_on_and_connects_nothing(
    sk: Lab, atlassian: FakeAtlassian, asked: str
):
    away = httpx.Response(307, headers={"Location": "https://elsewhere.example/oauth/token"})
    atlassian.instead[asked] = away
    sk.keys._outside.follow_redirects = True  # pyright: ignore[reportPrivateUsage]

    assert await refused(sk, atlassian.fields, 503) == sign_ins.UNCLEAR
    assert {r.url.host for r in atlassian.seen} <= {"auth.atlassian.com", "api.atlassian.com"}
    assert await sk.row("confluence") is None


# Which thing is wrong


async def test_a_wrong_secret_or_client_id_is_said_and_nothing_is_saved(
    sk: Lab, atlassian: FakeAtlassian
):
    for wrong in ({"clientSecret": a_token()}, {"clientId": a_token()}):
        said = await refused(sk, {**atlassian.fields, **wrong})
        assert said == (
            "Atlassian didn’t accept this client ID with this client secret, and it doesn’t say "
            "which is wrong. Copy both again from the service account’s OAuth 2.0 credentials."
        )
    assert await sk.row("confluence") is None
    assert await stored(sk, "system_sign_ins") == []


@pytest.mark.parametrize(
    ("status", "error", "says"),
    [
        (401, "invalid_client", sign_ins.PAIR_REFUSED),
        (400, "unauthorized_client", sign_ins.NOT_A_SERVICE_ACCOUNT),
        (400, "invalid_scope", sign_ins.NO_ACCESS_GIVEN),
    ],
)
async def test_each_refusal_the_standard_names_says_which_thing_is_wrong(
    sk: Lab, atlassian: FakeAtlassian, status: int, error: str, says: str
):
    atlassian.instead[SIGN_IN] = httpx.Response(status, json={"error": error})
    assert await refused(sk, atlassian.fields) == says


async def test_a_site_the_account_can_t_reach_is_said_with_the_ones_it_can(
    sk: Lab, atlassian: FakeAtlassian
):
    atlassian.sites = [a_site("other")]
    assert await refused(sk, atlassian.fields) == (
        "The service account can’t reach codesparks.atlassian.net. It can reach "
        "other.atlassian.net. Check the address, or give the account access to this site."
    )
    atlassian.sites = []
    assert await refused(sk, atlassian.fields) == (
        "The service account can’t reach codesparks.atlassian.net or any other site. Check the "
        "address, or give the account access to this site."
    )


async def test_missing_access_is_named(sk: Lab, atlassian: FakeAtlassian):
    atlassian.scopes = "read:page:confluence"
    assert await refused(sk, atlassian.fields) == (
        "The service account’s credentials lack read:content-details:confluence and "
        "read:space:confluence. Make new ones at Atlassian with that access too."
    )


async def test_an_account_confluence_doesn_t_let_in_is_said(sk: Lab, atlassian: FakeAtlassian):
    no = httpx.Response(403, json={"statusCode": 403, "message": "not permitted"})
    atlassian.instead[f"{WIKI_API}/rest/api/user/current"] = no
    atlassian.instead[f"{WIKI_API}/api/v2/spaces"] = no
    assert await refused(sk, atlassian.fields) == (
        "Confluence at codesparks.atlassian.net doesn’t let the service account in. Give the "
        "account access to Confluence there, then test again."
    )


async def test_an_account_that_sees_no_space_is_said(sk: Lab, atlassian: FakeAtlassian):
    atlassian.spaces = []
    assert await refused(sk, atlassian.fields) == (
        "The service account sees no space at codesparks.atlassian.net. Give it the spaces "
        "workflows need, then test again."
    )


@pytest.mark.parametrize("asked", [SIGN_IN, SITES, f"{WIKI_API}/rest/api/user/current"])
async def test_no_answer_is_never_said_as_a_refusal(sk: Lab, atlassian: FakeAtlassian, asked: str):
    atlassian.instead[asked] = httpx.Response(503)
    assert await refused(sk, atlassian.fields, 503) == sign_ins.NO_ANSWER
    assert await sk.row("confluence") is None


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"access_token": "", "expires_in": 3600, "token_type": "Bearer"},
        {"access_token": "two\nlines", "expires_in": 3600, "token_type": "Bearer"},
        {"access_token": "t", "expires_in": True, "token_type": "Bearer"},
        {"access_token": "t", "expires_in": 0, "token_type": "Bearer"},
        {"access_token": "t", "expires_in": 3600, "token_type": "mac"},
    ],
)
async def test_an_answer_that_holds_no_token_connects_nothing(
    sk: Lab, atlassian: FakeAtlassian, answer: dict[str, Any]
):
    atlassian.instead[SIGN_IN] = httpx.Response(200, json=answer)
    assert await refused(sk, atlassian.fields, 503) == sign_ins.UNCLEAR


async def test_a_site_id_that_is_no_id_never_goes_into_an_address(
    sk: Lab, atlassian: FakeAtlassian
):
    atlassian.sites = [a_site(cloud_id="../../elsewhere")]
    assert await refused(sk, atlassian.fields, 503) == sign_ins.UNCLEAR
    assert [r.url.path for r in atlassian.seen][1:] == ["/oauth/token/accessible-resources"]


# What the sign-in may do, and whose it is


@pytest.mark.parametrize(
    ("more", "says"),
    [
        ("write:page:confluence", "Can read pages and spaces, and add or edit a page."),
        (
            "delete:page:confluence",
            "Can read pages and spaces. Atlassian also gave it delete:page:confluence, which no "
            "workflow needs.",
        ),
    ],
)
async def test_the_card_says_what_atlassian_gave_it_and_never_less(
    sk: Lab, atlassian: FakeAtlassian, more: str, says: str
):
    atlassian.scopes = f"{READ} {more}"
    assert (await saved(sk, atlassian.fields))["state_words"] == says


async def test_the_card_says_when_the_sign_in_reaches_other_sites(
    sk: Lab, atlassian: FakeAtlassian
):
    atlassian.sites.append(a_site("other", "99999999-a1b2-3b33-c444-def123456789"))
    row = await saved(sk, atlassian.fields)
    assert row["state_words"] == f"{ONLY_READS} It also reaches other.atlassian.net."


async def test_an_account_atlassian_gives_no_id_for_goes_by_its_client_id(
    sk: Lab, atlassian: FakeAtlassian
):
    atlassian.instead[f"{WIKI_API}/rest/api/user/current"] = httpx.Response(403, json={})
    await saved(sk, atlassian.fields)
    [row] = await stored(sk, "system_keys")
    assert (row["account"], row["account_name"]) == (atlassian.client_id, None)


async def test_the_same_account_again_pauses_nothing_and_another_account_or_site_does(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    held = SystemsHeld(sk.systems, {})
    deployed = Described(((await held.held())["Confluence"],), ())

    atlassian.client_secret = a_token()
    atlassian.account["displayName"] = "Another name"
    await saved(sk, atlassian.fields)
    assert moved_places(deployed, await held.held()) == []

    atlassian.account["accountId"] = "712020:another-account"
    await saved(sk, atlassian.fields)
    [(was, now)] = moved_places(deployed, await held.held())
    assert (was.account, now.account) == (ACCOUNT["accountId"], "712020:another-account")


async def test_a_check_atlassian_gives_no_id_at_keeps_the_account_there_was(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    atlassian.instead[f"{WIKI_API}/rest/api/user/current"] = httpx.Response(403, json={})
    assert (await check(sk)).json()["account"] == "Workflow builder"
    [row] = await stored(sk, "system_keys")
    assert row["account"] == ACCOUNT["accountId"]


# The history


async def test_the_history_names_the_person_the_place_the_way_and_the_access(
    sk: Lab, atlassian: FakeAtlassian
):
    await refused(sk, {**atlassian.fields, "clientSecret": a_token()})
    await saved(sk, atlassian.fields)
    atlassian.scopes += " write:page:confluence"
    await sk.put("confluence", atlassian.fields, user="bob")
    atlassian.client_secret = a_token()
    await check(sk)
    await check(sk)

    who = f"{SITE}, as Workflow builder (account ID {ACCOUNT['accountId']})"
    can = "with a service account that can read pages and spaces"
    lines = await sk.history()
    assert lines == [
        (
            "alice",
            f"Confluence’s sign-in at {SITE}, with a service account, wasn’t accepted. Nothing "
            "changed.",
        ),
        ("alice", f"Confluence was connected at {who}, {can}."),
        (
            "bob",
            f"Confluence’s sign-in was renewed. Before: {who}, {can}. Now: {who}, {can}, and add "
            "or edit a page.",
        ),
        ("deploy", f"Confluence no longer accepts the sign-in at {who}, with a service account."),
    ], "and an ended sign-in is said once"
    assert all(read_systems_line(words) is not None for _, words in lines)


# When it ends


async def test_a_withdrawn_secret_shows_at_the_daily_test_and_a_new_one_works_again(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    atlassian.client_secret = a_token()
    await sk.keys.sweep()
    assert atlassian.signed_in() == 1, "not due yet"
    await a_day_passes(sk)
    await sk.keys.sweep()
    await sk.keys.sweep()

    row = await sk.row("confluence")
    assert row is not None
    assert (row["state"], row["state_words"]) == ("not_working", sign_ins.PAIR_REFUSED)
    assert atlassian.signed_in() == 2, "once a day, not at each sweep"
    assert (await saved(sk, atlassian.fields))["state"] == "working"


async def test_an_atlassian_that_is_down_leaves_a_working_sign_in_as_it_was(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    atlassian.instead[SIGN_IN] = httpx.Response(502)
    answer = await check(sk)
    assert (answer.status_code, answer.json()["detail"]) == (503, sign_ins.NO_ANSWER)
    row = await sk.row("confluence")
    assert row is not None and row["state"] == "working"


async def test_a_refused_save_leaves_the_sign_in_in_use_as_it_was(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    before = [await stored(sk, t) for t in ("system_keys", "system_sign_ins")]
    await refused(sk, {**atlassian.fields, "clientSecret": a_token()})
    assert [await stored(sk, t) for t in ("system_keys", "system_sign_ins")] == before


async def test_a_check_of_the_old_sign_in_says_nothing_of_the_one_saved_meanwhile(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    newer = FakeAtlassian(account={**ACCOUNT, "accountId": "712020:newer"})

    async def replaced_meanwhile(request: httpx.Request) -> httpx.Response:
        if str(request.url) == SITES:
            sk.outside.answer = newer.answer
            await saved(sk, newer.fields)
            return httpx.Response(200, json=[])
        return await atlassian.answer(request)

    sk.outside.answer = replaced_meanwhile
    assert (await check(sk)).status_code == 503
    [row] = await stored(sk, "system_keys")
    assert (row["state"], row["account"]) == ("working", "712020:newer")


# Beside a Confluence the company hosts


async def test_one_confluence_is_connected_at_a_time_either_way(sk: Lab, atlassian: FakeAtlassian):
    await saved(sk, atlassian.fields)

    async def own_server(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=USER)

    sk.outside.answer = own_server
    row = await saved(sk, {"address": WIKI, "accessToken": a_token()})
    assert (row["address"], row["ours_only"]) == (WIKI, True)
    assert await stored(sk, "system_sign_ins") == [], "the old secret is gone"

    sk.outside.answer = atlassian.answer
    row = await saved(sk, atlassian.fields)
    [key] = await stored(sk, "system_keys")
    assert (row["address"], key["sealed"]) == (SITE, None), "and so is the old token"


async def test_a_check_that_first_learns_the_account_s_id_keeps_the_one_saved(
    sk: Lab, atlassian: FakeAtlassian
):
    whose = f"{WIKI_API}/rest/api/user/current"
    atlassian.instead[whose] = httpx.Response(403, json={})
    await saved(sk, atlassian.fields)
    deployed = Described(((await SystemsHeld(sk.systems, {}).held())["Confluence"],), ())
    del atlassian.instead[whose]
    assert (await check(sk)).json()["account"] == "Workflow builder"
    atlassian.client_secret = a_token()
    await saved(sk, atlassian.fields)

    [row] = await stored(sk, "system_keys")
    assert row["account"] == atlassian.client_id
    assert moved_places(deployed, await SystemsHeld(sk.systems, {}).held()) == []


async def test_a_renewal_atlassian_gives_no_id_at_keeps_the_account_there_was(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    atlassian.instead[f"{WIKI_API}/rest/api/user/current"] = httpx.Response(403, json={})
    atlassian.client_secret = a_token()
    await saved(sk, atlassian.fields)
    [row] = await stored(sk, "system_keys")
    assert row["account"] == ACCOUNT["accountId"]


async def test_a_secret_sent_as_a_list_is_refused_and_never_sent_back(sk: Lab, offered: None):
    secret = a_token()
    answer = await sk.put(
        "confluence", {"address": SITE, "clientId": "a", "clientSecret": [secret]}
    )
    assert answer.status_code == 422
    assert secret not in answer.text


async def test_our_read_block_sends_nothing_with_it_before_step_7(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    assert isinstance(await sk.keys.key_now("confluence"), KeyUnusable)
    asked = len(atlassian.seen)
    pages = ConfluencePages((), None, keys=sk.keys, vetted=sk.outside.client())
    with pytest.raises(ConfluenceRefused):
        await pages.read_page("4821")
    assert len(atlassian.seen) == asked


# The one getter of a token, which step 3 lends from


async def the_key(sk: Lab) -> str:
    [row] = await stored(sk, "system_sign_ins")
    return row["key_id"]


def another_copy(sk: Lab) -> SignIns:
    return SignIns(sk.db, KeyBox("a-test-sealing-secret"), sk.outside.client())


async def test_the_token_is_used_again_until_half_its_time_has_passed(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    key, ins = await the_key(sk), another_copy(sk)
    first = await ins.token(key)
    assert isinstance(first, Token) and first.access == atlassian.tokens[0]
    assert first.ends_at - first.got_at == timedelta(hours=1)
    assert atlassian.signed_in() == 1

    async with sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_sign_ins SET token_got_at = token_got_at - %s,"
            " token_ends_at = token_ends_at - %s",
            (timedelta(minutes=31), timedelta(minutes=31)),
        )
    second = await ins.token(key)
    assert isinstance(second, Token) and second.access == atlassian.tokens[1]
    assert await ins.token(key) == second


async def test_two_copies_that_need_a_new_token_at_once_ask_for_one(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    key = await the_key(sk)
    async with sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_sign_ins SET token_ends_at = token_got_at"
        )
    one, other = await asyncio.gather(another_copy(sk).token(key), another_copy(sk).token(key))
    assert one == other and isinstance(one, Token)
    assert atlassian.signed_in() == 2, "the save's, and one more"


async def test_a_sign_in_that_is_gone_or_can_t_be_opened_gives_no_token(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    assert await another_copy(sk).token("wab-s-none") is None
    elsewhere = SignIns(sk.db, KeyBox("another-sealing-secret"), sk.outside.client())
    assert await elsewhere.token(await the_key(sk), anew=True) == sign_ins.CANT_OPEN
