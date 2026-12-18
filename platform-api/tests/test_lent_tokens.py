"""n8n is lent a token for a system that signs in (ADR 0071, build step 3), and that key alone is
ever changed in place. A stand-in answers for Atlassian, and a fake for n8n. The same was run
against n8n 2.42.6 on 17 Dec 2026, as the pull request says."""

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import replace
from datetime import timedelta
from typing import Any

import httpx
import pytest

from platform_api.db import Database
from platform_api.orchestration import n8n_credentials, sign_in_atlassian
from platform_api.orchestration.key_tests import NotPassed, TryLater
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n import LentToken, N8nCredential
from platform_api.orchestration.n8n_credentials import (
    NOTHING_CHANGED,
    TEST_AGAIN,
    LockLost,
    PlatformKeys,
    Putting,
    SigningIn,
)
from platform_api.orchestration.sign_in_atlassian import ATLASSIAN, CHANGES
from platform_api.orchestration.sign_in_provider import ServiceAccount, Token
from platform_api.orchestration.sign_ins import SignIns
from platform_api.orchestration.system_catalogue import CATALOGUE, Form, SystemId
from platform_api.settings import KeySystem, N8nKey
from tests.conftest import PostgresUrls
from tests.fake_atlassian import READ, SIGN_IN, FakeAtlassian, a_site
from tests.test_confluence_cloud import SITE, atlassian, check, saved, stored
from tests.test_key_lock import Copies
from tests.test_n8n_access import PLATFORM_PROJECT
from tests.test_own_confluence import USER, a_token, filled
from tests.test_system_keys import Lab, sk

__all__ = ["atlassian", "sk"]

pytestmark = pytest.mark.anyio

KIND = "confluenceCloudOAuth2Api"


async def time_passes(db: Database, by: timedelta) -> None:
    """As if every sign-in had been made and checked that much earlier."""
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_sign_ins SET token_got_at = token_got_at - %(by)s,"
            " token_ends_at = token_ends_at - %(by)s",
            {"by": by},
        )
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET checked_at = checked_at - %(by)s,"
            " tested_at = tested_at - %(by)s, lent_ends_at = lent_ends_at - %(by)s",
            {"by": by},
        )


def lent(credentials: Mapping[str, dict[str, Any]]) -> str:
    [key] = [c for c in credentials.values() if c["type"] == KIND]
    return key["data"]["oauthTokenData"]["access_token"]


def changes(calls: list[str]) -> list[str]:
    return [c.partition(" ")[0] for c in calls if "/credentials/" in c and "schema" not in c]


async def test_n8n_s_key_holds_a_token_its_one_host_and_its_end_and_nothing_else(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)

    [key] = sk.n8n.credentials.values()
    [signs_in] = await stored(sk, "system_sign_ins")
    assert (key["name"], key["type"], key["projectId"]) == ("Confluence", KIND, PLATFORM_PROJECT)
    assert key["data"] == {
        "oauthTokenData": {
            "access_token": atlassian.tokens[-1],
            "token_type": "Bearer",
            "n8n_expires_at": str(int(signs_in["token_ends_at"].timestamp() * 1000)),
        },
        "allowedHttpRequestDomains": "domains",
        "allowedDomains": "api.atlassian.com",
    }
    [made] = (await sk.keys.made()).values()
    assert (made.kind, made.bound) == (KIND, True)
    assert made.goes_to("n8n-nodes-base.confluence")


async def test_a_run_reads_across_two_lent_tokens_and_never_finds_the_key_missing(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    first, at = lent(sk.n8n.credentials), set(sk.n8n.credentials)
    sk.n8n.calls.clear()
    await sk.keys.sweep()
    assert changes(sk.n8n.calls) == [], "nothing to lend while it has half its time left"

    await time_passes(sk.db, timedelta(minutes=31))
    await sk.keys.sweep()
    await sk.keys.sweep()

    assert lent(sk.n8n.credentials) == atlassian.tokens[-1] != first
    assert set(sk.n8n.credentials) == at == set(await sk.keys.made()), "the same key"
    assert set(changes(sk.n8n.calls)) == {"PATCH"}, "never deleted, so no step finds it gone"
    sk.n8n.calls.clear()
    assert await sk.keys.sweep() == [] and changes(sk.n8n.calls) == []


async def test_a_key_somebody_changed_in_n8n_is_still_deleted_and_made_again(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    [key] = sk.n8n.credentials
    sk.n8n.edit_credential(key, allowedDomains="elsewhere.example")
    await time_passes(sk.db, timedelta(minutes=31))
    sk.n8n.calls.clear()
    [removed] = await sk.keys.sweep()

    assert (removed.id, removed.changed) == (key, True)
    assert changes(sk.n8n.calls) == ["DELETE"], "and not changed back in place"
    assert sk.n8n.credentials[key]["data"]["allowedDomains"] == "api.atlassian.com"


# Two copies of platform-api


@pytest.fixture
async def copies(postgres: PostgresUrls, db: Database) -> AsyncIterator[Copies]:
    found = Copies(postgres)
    yield found
    for opened, keys in found.opened:
        await keys.close()
        await opened.close()


def signing(stand_in: FakeAtlassian) -> tuple[SigningIn, ServiceAccount]:
    who = ServiceAccount(stand_in.client_id, stand_in.client_secret)
    return SigningIn("confluence", "Confluence", KIND, SITE, "alice"), who


def after_replace(
    keys: PlatformKeys, then: Callable[[], Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runs `then` once n8n has the new token, before the copy that lent it records that."""
    api = keys._api  # pyright: ignore[reportPrivateUsage]
    assert api is not None
    replaced = api.replace_lent_token

    async def and_then(key: str, token: LentToken) -> N8nCredential:
        found = await replaced(key, token)
        await then()
        return found

    monkeypatch.setattr(api, "replace_lent_token", and_then)


async def test_the_other_copy_s_sweep_waits_while_one_lends(
    copies: Copies, db: Database, monkeypatch: pytest.MonkeyPatch
):
    stand_in = FakeAtlassian()
    copies.outside.answer = stand_in.answer
    lending, sweeping = await copies.another(), await copies.another()
    await lending.sign_in(*signing(stand_in))
    await time_passes(db, timedelta(minutes=31))
    await lending.sweep()
    sweeps: list[asyncio.Task[Any]] = []

    async def the_other_sweeps() -> None:
        sweeps.append(asyncio.create_task(sweeping.sweep()))
        await copies.waits_or_ends(sweeps[0])

    after_replace(lending, the_other_sweeps, monkeypatch)
    copies.n8n.calls.clear()
    await lending.sweep()

    assert await asyncio.gather(*sweeps) == [[]]
    assert changes(copies.n8n.calls) == ["PATCH"]
    assert lent(copies.n8n.credentials) == stand_in.tokens[-1]


async def test_a_lend_never_waits_for_a_copy_that_asks_atlassian(copies: Copies, db: Database):
    stand_in = FakeAtlassian()
    copies.outside.answer = stand_in.answer
    asking, lending = await copies.another(), await copies.another()
    await asking.sign_in(*signing(stand_in))
    await time_passes(db, timedelta(minutes=31))

    async def the_other_lends_meanwhile(request: httpx.Request) -> httpx.Response:
        copies.outside.answer = stand_in.answer
        held = lending._holding()  # pyright: ignore[reportPrivateUsage]
        async with asyncio.timeout(5), held as key_lock:
            [key] = copies.n8n.credentials
            copies.n8n.calls.clear()
            await lending._lend_now(key_lock, key)  # pyright: ignore[reportPrivateUsage]
        return await stand_in.answer(request)

    await asking.sweep()
    await time_passes(db, timedelta(minutes=31))
    copies.outside.answer = the_other_lends_meanwhile
    await asking._refresh_sign_ins()  # pyright: ignore[reportPrivateUsage]
    assert changes(copies.n8n.calls) == ["PATCH"]


async def test_a_copy_that_stops_before_it_records_the_token_is_put_right_by_the_other_s_sweep(
    copies: Copies, db: Database, monkeypatch: pytest.MonkeyPatch
):
    stand_in = FakeAtlassian()
    copies.outside.answer = stand_in.answer
    stopping, sweeping = await copies.another(), await copies.another()
    await stopping.sign_in(*signing(stand_in))
    [key] = copies.n8n.credentials
    await time_passes(db, timedelta(minutes=31))
    await stopping.sweep()
    sweeps: list[asyncio.Task[Any]] = []

    async def stopped() -> None:
        sweeps.append(asyncio.create_task(sweeping.sweep()))
        await copies.waits_or_ends(sweeps[0])
        await copies.drop_the_holder()

    after_replace(stopping, stopped, monkeypatch)
    with pytest.raises(LockLost):
        await stopping.sweep()
    [[removed]] = await asyncio.gather(*sweeps)

    assert (removed.id, removed.changed) == (key, True), "the sweep's rule is as strict as it was"
    assert lent(copies.n8n.credentials) == stand_in.tokens[-1]
    assert set(await sweeping.made()) == {key}
    copies.n8n.calls.clear()
    assert await sweeping.sweep() == [] and changes(copies.n8n.calls) == []


# Every other key keeps the rule whole


def every_key() -> list[SystemId]:
    return [s.id for s in CATALOGUE.values() if isinstance(s.setup, Form)]


@pytest.mark.parametrize("system_id", every_key())
async def test_no_other_key_is_ever_changed_in_place(
    sk: Lab, system_id: SystemId, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(n8n_credentials, "OWN_TESTS", {})
    system = CATALOGUE[system_id]
    assert isinstance(system.setup, Form)
    described = next(t for t in sk.n8n.credential_types if t["name"] == system.setup.kind)
    secret = next(
        p["name"] for p in described["properties"] if (p.get("typeOptions") or {}).get("password")
    )
    first = Putting(
        system_id, system.name, system.setup.kind, {secret: "the-first"}, SITE, "ops", "alice"
    )
    await sk.keys.put(first)
    await sk.keys.put(replace(first, data={secret: "the-second"}))
    [key] = [k for k, c in sk.n8n.credentials.items() if c["type"] == system.setup.kind]
    sk.n8n.edit_credential(key, **{secret: "somebody-else-s"})
    await sk.keys.sweep()

    assert sk.n8n.credentials[key]["data"][secret] == "the-second"
    assert "PATCH" not in changes(sk.n8n.calls)
    [row] = [r for r in await stored(sk, "system_keys") if r["id"] == key]
    async with sk.keys._holding() as held:  # pyright: ignore[reportPrivateUsage]
        token = LentToken(a_token(), sk.db.clock(), "api.atlassian.com")
        with pytest.raises(ValueError, match="only a key that holds a lent token"):
            await held.replace_lent_token(row, token)
    assert "PATCH" not in changes(sk.n8n.calls)


async def test_a_key_the_settings_renew_is_deleted_and_made_again(sk: Lab):
    await sk.keys.adopt()
    await sk.keys.sweep()
    given: dict[KeySystem, N8nKey] = {
        "slack": N8nKey("slackApi", {"accessToken": a_token()}, "http://slack/api")
    }
    sk.keys._keys.update(given)  # pyright: ignore[reportPrivateUsage]
    sk.n8n.calls.clear()
    await sk.keys.sweep()
    assert "DELETE" in changes(sk.n8n.calls) and "PATCH" not in changes(sk.n8n.calls)


# Saved again


async def test_the_same_account_again_swaps_the_token_and_another_account_gets_a_new_key(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    sk.n8n.calls.clear()
    await saved(sk, atlassian.fields)
    assert changes(sk.n8n.calls) == ["PATCH"]
    assert lent(sk.n8n.credentials) == atlassian.tokens[-1]

    atlassian.account["accountId"] = "712020:another-account"
    sk.n8n.calls.clear()
    await saved(sk, atlassian.fields)
    assert changes(sk.n8n.calls) == ["DELETE"]
    assert lent(sk.n8n.credentials) == atlassian.tokens[-1]


async def test_a_confluence_the_company_hosts_takes_the_lent_token_out_of_n8n_at_once(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)

    async def own_server(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=USER)

    sk.outside.answer = own_server
    await saved(sk, filled(a_token()))
    assert sk.n8n.credentials == {}


@pytest.mark.parametrize("stops", ["delete_credential", "create_credential"])
async def test_going_down_to_read_never_says_done_while_n8n_holds_the_token_that_changes(
    sk: Lab, atlassian: FakeAtlassian, monkeypatch: pytest.MonkeyPatch, stops: str
):
    """The old token goes first. When n8n won't let it go, nothing is saved. When n8n takes it out
    and not the new one, n8n holds none until the next sweep."""
    atlassian.scopes = f"{READ} {CHANGES}"
    await saved(sk, atlassian.fields)
    old = lent(sk.n8n.credentials)
    api = sk.keys._api  # pyright: ignore[reportPrivateUsage]
    atlassian.scopes = READ
    with monkeypatch.context() as outage:

        async def down(*_: Any) -> N8nCredential:
            raise httpx.ConnectError("down")

        outage.setattr(api, stops, down)
        fields = {"fields": atlassian.fields}
        answer = await sk.call("alice", "PUT", "/api/v1/settings/systems/confluence", fields)

    [row] = (await sk.systems.view()).added
    assert row.gives is not None
    if stops == "delete_credential":
        assert (answer.status_code, answer.json()["detail"]) == (503, NOTHING_CHANGED)
        assert CHANGES in row.gives and lent(sk.n8n.credentials) == old
    else:
        assert answer.status_code == 200, answer.text
        assert CHANGES not in row.gives and sk.n8n.credentials == {}
    await sk.keys.sweep()
    assert (lent(sk.n8n.credentials) == old) == (stops == "delete_credential")


async def test_an_n8n_that_is_down_as_it_is_saved_gets_the_token_at_the_next_sweep(
    sk: Lab, atlassian: FakeAtlassian, monkeypatch: pytest.MonkeyPatch
):
    api = sk.keys._api  # pyright: ignore[reportPrivateUsage]
    assert api is not None
    with monkeypatch.context() as outage:

        async def down(*_: Any) -> N8nCredential:
            raise httpx.ConnectError("down")

        outage.setattr(api, "create_credential", down)
        assert (await saved(sk, atlassian.fields))["state"] == "working"
        assert await sk.keys.made() == {}
        assert len(await sk.keys.ours()) == 1, "no live workflow goes off for want of it"
    await sk.keys.sweep()
    assert set(await sk.keys.made()) == set(sk.n8n.credentials)


# When the sign-in is over


async def test_a_withdrawn_sign_in_shows_within_the_hour_and_its_kept_token_goes_nowhere(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    good, atlassian.client_secret = atlassian.client_secret, a_token()
    await time_passes(sk.db, timedelta(minutes=31))
    await sk.keys.sweep()
    await sk.keys.sweep()

    row = await sk.row("confluence")
    assert row is not None
    assert (row["state"], row["state_words"]) == ("not_working", sign_in_atlassian.PAIR_REFUSED)
    ended = [words for _, words in await sk.history() if "no longer accepts" in words]
    assert len(ended) == 1
    [held] = await stored(sk, "system_sign_ins")
    ins = SignIns(sk.db, KeyBox("a-test-sealing-secret"), sk.outside.client())
    assert await ins.token(held["key_id"]) == NotPassed(sign_in_atlassian.PAIR_REFUSED)
    assert atlassian.signed_in() == 2, "a refusal isn't asked about again each minute"

    atlassian.client_secret = good
    await time_passes(sk.db, TEST_AGAIN)
    await sk.keys.sweep()
    await sk.keys.sweep()
    row = await sk.row("confluence")
    assert row is not None and row["state"] == "working"
    assert lent(sk.n8n.credentials) == atlassian.tokens[-1]


async def test_while_atlassian_doesn_t_answer_the_kept_token_serves_until_it_ends(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    atlassian.instead[SIGN_IN] = httpx.Response(502)
    await time_passes(sk.db, timedelta(minutes=31))
    await sk.keys.sweep()
    [held] = await stored(sk, "system_sign_ins")
    ins = SignIns(sk.db, KeyBox("a-test-sealing-secret"), sk.outside.client())
    kept = await ins.token(held["key_id"])
    assert isinstance(kept, Token) and kept.access == atlassian.tokens[0]
    assert await ins.token(held["key_id"], anew=True) == TryLater(ATLASSIAN.no_answer)
    row = await sk.row("confluence")
    assert row is not None and row["state"] == "working"

    await time_passes(sk.db, timedelta(minutes=30))
    assert await ins.token(held["key_id"]) == TryLater(ATLASSIAN.no_answer)


async def test_check_now_keeps_the_state_when_the_site_is_lost_and_n8n_keeps_its_key(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    atlassian.sites = [a_site("another", "cloud-2")]
    assert (await check(sk)).json()["state"] == "not_working"
    assert len(sk.n8n.credentials) == 1, "nothing is paused, and each run stops by itself"


async def test_what_holds_a_token_or_a_secret_never_prints_it(sk: Lab):
    secret, now = a_token(), sk.db.clock()
    held = [
        ServiceAccount("id", secret),
        Token(secret, frozenset(), now, now),
        LentToken(secret, now, "api.atlassian.com"),
    ]
    assert secret not in repr(held)
