"""A person's sign-in renews itself (ADR 0071, build step 9). Atlassian changes the refresh token at
each use, and the old one works for 10 more minutes. A stand-in answers for Atlassian."""

import asyncio
import logging
from datetime import timedelta
from typing import Any

import httpx
import pytest

from platform_api.db import Database
from platform_api.orchestration import sign_in_atlassian
from platform_api.orchestration.key_tests import NotPassed, TryLater
from platform_api.orchestration.keys_in_use import KeyRefusal
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n_credentials import TEST_AGAIN
from platform_api.orchestration.sign_in_provider import SIGN_IN_AGAIN, Token
from platform_api.orchestration.sign_ins import SignIns
from tests.fake_atlassian import ACCOUNT, API, SIGN_IN
from tests.test_lent_tokens import lent, time_passes
from tests.test_signing_in import OTHER, Signing, si
from tests.test_system_keys import sk

__all__ = ["si", "sk"]

pytestmark = pytest.mark.anyio

HALF_GONE = timedelta(minutes=31)


def copy_of(si: Signing) -> SignIns:
    """The sign-ins as another copy of platform-api reads them."""
    return SignIns(si.sk.db, KeyBox("a-test-sealing-secret"), si.sk.outside.client())


async def key_of(si: Signing) -> str:
    [row] = await si.rows("system_sign_ins")
    return row["key_id"]


async def refresh_kept(si: Signing) -> str:
    [row] = await si.rows("system_sign_ins")
    opened = KeyBox("a-test-sealing-secret").open(row["sealed"])
    assert opened is not None
    return opened


async def state(si: Signing) -> tuple[str, str]:
    row = await si.sk.row("confluence")
    assert row is not None
    return row["state"], row["state_words"]


async def check(si: Signing) -> httpx.Response:
    return await si.sk.call("alice", "POST", "/api/v1/settings/systems/confluence/check")


def asked(si: Signing) -> int:
    return len([r for r in si.atlassian.seen if b'"refresh_token"' in r.content])


def loses_the_next_answer(si: Signing) -> None:
    """Atlassian takes the refresh token, and its answer never arrives."""

    async def answer(request: httpx.Request) -> httpx.Response:
        answered = await si.atlassian.answer(request)
        if str(request.url) != SIGN_IN:
            return answered
        si.sk.outside.answer = si.atlassian.answer
        raise httpx.ReadTimeout("the answer was lost")

    si.sk.outside.answer = answer


async def test_it_renews_itself_each_half_hour_and_n8n_is_lent_the_new_token(si: Signing):
    await si.connected()
    [at] = si.sk.n8n.credentials
    for turn in range(3):
        await time_passes(si.sk.db, HALF_GONE)
        si.atlassian.ten_minutes_pass()
        await si.sk.keys.sweep()
        await si.sk.keys.sweep()
        assert asked(si) == turn + 1
        assert si.atlassian.refresh_tokens[-1] in await refresh_kept(si), "the newest one is kept"
        assert lent(si.sk.n8n.credentials) == si.atlassian.tokens[-1]
    assert [*si.sk.n8n.credentials] == [at], "the same key in n8n"
    assert (await state(si))[0] == "working"
    assert [words for _, words in await si.sk.history() if "renewed" in words] == []


async def test_check_now_asks_atlassian_and_finds_a_sign_in_someone_withdrew(si: Signing):
    await si.connected()
    assert (await check(si)).json()["state"] == "working"
    assert asked(si) == 1
    si.atlassian.withdrawn()
    assert (await check(si)).json()["state"] == "not_working"
    assert await state(si) == ("not_working", SIGN_IN_AGAIN)


async def test_two_copies_that_need_a_new_token_at_once_ask_for_one(si: Signing):
    await si.connected()
    await time_passes(si.sk.db, HALF_GONE)
    key = await key_of(si)
    found = await asyncio.gather(*(copy_of(si).token(key) for _ in range(3)))
    assert asked(si) == 1
    assert {f.access for f in found if isinstance(f, Token)} == {si.atlassian.tokens[-1]}
    assert si.atlassian.refresh_tokens[-1] in await refresh_kept(si)


async def test_checks_at_once_in_several_copies_all_get_an_answer(si: Signing):
    await si.connected()
    key = await key_of(si)
    found = await asyncio.gather(*(copy_of(si).token(key, anew=True) for _ in range(4)))
    assert all(isinstance(f, Token) for f in found)
    assert si.atlassian.refresh_tokens[-1] in await refresh_kept(si)


@pytest.mark.parametrize("fresh", [False, True], ids=["half gone", "a check of a fresh one"])
async def test_an_answer_that_was_lost_is_asked_for_again_while_the_old_token_works(
    si: Signing, fresh: bool
):
    await si.connected()
    if not fresh:
        await time_passes(si.sk.db, HALF_GONE)
    before = await refresh_kept(si)
    loses_the_next_answer(si)
    if fresh:
        assert (await check(si)).status_code == 503
    else:
        await si.sk.keys.sweep()
    assert await refresh_kept(si) == before, "the old one is kept until the new one is saved"
    assert (await state(si))[0] == "working"

    await si.sk.keys.sweep()
    si.atlassian.ten_minutes_pass()
    await time_passes(si.sk.db, HALF_GONE)
    await si.sk.keys.sweep()
    assert (await state(si))[0] == "working"


async def test_a_copy_that_stops_before_it_saves_the_answer_loses_nothing_within_ten_minutes(
    si: Signing, monkeypatch: pytest.MonkeyPatch
):
    await si.connected()
    key, before = await key_of(si), await refresh_kept(si)
    stopping = copy_of(si)

    async def stops(*_: Any) -> None:
        raise RuntimeError("the copy stopped")

    monkeypatch.setattr(stopping, "_renewed", stops)
    with pytest.raises(RuntimeError):
        await stopping.token(key, anew=True)
    assert await refresh_kept(si) == before
    assert len(si.atlassian.spent) == 1, "Atlassian has used it up"

    found = await copy_of(si).token(key)
    assert isinstance(found, Token) and found.access == si.atlassian.tokens[-1]
    assert si.atlassian.refresh_tokens[-1] in await refresh_kept(si)


@pytest.mark.parametrize("odd", [{"expires_in": "3600"}, {"token_type": "mac"}])
async def test_an_answer_whose_token_can_t_be_used_still_hands_on_the_next_refresh_token(
    si: Signing, odd: dict[str, Any]
):
    await si.connected()
    await time_passes(si.sk.db, HALF_GONE)
    si.atlassian.odd = odd
    for _ in range(3):
        await si.sk.keys.sweep()
        si.atlassian.ten_minutes_pass()
        assert si.atlassian.refresh_tokens[-1] in await refresh_kept(si)
    assert (await state(si))[0] == "working"
    assert await si.sk.keys.over(["Confluence"]) is None, "the lent token still serves"

    si.atlassian.odd = {}
    await si.sk.keys.sweep()
    await si.sk.keys.sweep()
    assert lent(si.sk.n8n.credentials) == si.atlassian.tokens[-1]


async def test_a_stop_longer_than_ten_minutes_loses_the_sign_in_and_an_admin_reads_what_to_do(
    si: Signing,
):
    await si.connected()
    await time_passes(si.sk.db, HALF_GONE)
    loses_the_next_answer(si)
    await si.sk.keys.sweep()
    si.atlassian.ten_minutes_pass()
    await si.sk.keys.sweep()

    assert await state(si) == ("not_working", "The sign-in has ended. Sign in again.")
    assert await si.sk.keys.over(["Confluence"]) == ("Confluence", "refused")
    await si.connected()
    assert (await state(si))[0] == "working"
    assert await si.sk.keys.over(["Confluence"]) is None


@pytest.mark.parametrize(
    ("status", "text"),
    [(code, "<html>no</html>") for code in (400, 403, 429, 500, 502)]
    + [(503, '{"error": "invalid_grant"}'), (403, '{"error": "something_new"}')],
)
async def test_only_a_clear_refusal_ends_it(si: Signing, status: int, text: str):
    await si.connected()
    si.atlassian.instead[SIGN_IN] = httpx.Response(status, text=text)
    await time_passes(si.sk.db, HALF_GONE)
    await si.sk.keys.sweep()
    assert (await state(si))[0] == "working"
    assert await si.sk.keys.over(["Confluence"]) is None, "the lent token still serves"
    await time_passes(si.sk.db, HALF_GONE)
    await si.sk.keys.sweep()
    assert await si.sk.keys.over(["Confluence"]) == ("Confluence", "no_answer")

    si.atlassian.instead.clear()
    await si.sk.keys.sweep()
    await si.sk.keys.sweep()
    assert (await state(si))[0] == "working"
    assert await si.sk.keys.over(["Confluence"]) is None, "it works again by itself"


async def test_an_ended_one_stops_runs_is_told_once_and_is_not_asked_about_each_minute(
    si: Signing,
):
    await si.connected()
    await time_passes(si.sk.db, HALF_GONE)
    si.atlassian.withdrawn()
    await asyncio.gather(si.sk.keys.sweep(), si.sk.keys.sweep())
    for _ in range(3):
        await si.sk.keys.sweep()

    assert await si.sk.keys.over(["Confluence"]) == ("Confluence", "refused")
    assert await copy_of(si).token(await key_of(si)) == NotPassed(SIGN_IN_AGAIN)
    assert asked(si) == 1
    await time_passes(si.sk.db, TEST_AGAIN)
    await si.sk.keys.sweep()
    assert asked(si) == 2, "an hour later"
    ended = [words for _, words in await si.sk.history() if "no longer accepts" in words]
    assert len(ended) == 1 and ended[0].endswith("with a person’s sign-in.")


async def test_a_new_app_secret_brings_the_sign_in_back_with_nobody_signing_in(si: Signing):
    await si.connected()
    si.atlassian.client_secret = "another-made-up-secret"
    await time_passes(si.sk.db, HALF_GONE)
    await si.sk.keys.sweep()
    assert await state(si) == ("not_working", sign_in_atlassian.APP_REFUSED)

    await si.set_app()
    await si.sk.keys.sweep()
    assert (await state(si))[0] == "working"


async def test_a_sign_in_saved_while_the_old_one_renews_is_the_one_kept(si: Signing):
    await si.connected()
    si.atlassian.account = OTHER
    body = await si.agreed()
    assert (await si.post("finish", body)).json()["moves"]
    si.atlassian.account = ACCOUNT
    moving: list[asyncio.Task[httpx.Response]] = []

    async def moved_meanwhile(request: httpx.Request) -> httpx.Response:
        if str(request.url) == SIGN_IN and not moving:
            moving.append(asyncio.create_task(si.post("move", {"state": body["state"]})))
            await asyncio.sleep(0.1)
            assert not moving[0].done(), "the save waits for the row"
        if str(request.url).startswith(f"{API}/oauth"):
            await moving[0]
        return await si.atlassian.answer(request)

    si.sk.outside.answer = moved_meanwhile
    assert (await check(si)).status_code == 503, "it says nothing of the new one"
    assert (await moving[0]).json()["system"]["account"] == "Support bot"
    [row] = await si.rows("system_keys")
    assert (row["state"], row["account"]) == ("working", OTHER["accountId"])


async def test_a_service_account_and_a_person_take_turns_and_each_renews_its_own_way(si: Signing):
    await si.sk.put("confluence", si.atlassian.fields)
    si.atlassian.account = OTHER
    body = await si.agreed()
    assert (await si.post("finish", body)).json()["moves"]["was_account"] == "Workflow builder"
    assert (await si.post("move", {"state": body["state"]})).status_code == 200
    await time_passes(si.sk.db, HALF_GONE)
    await si.sk.keys.sweep()
    await si.sk.keys.sweep()
    assert (asked(si), lent(si.sk.n8n.credentials)) == (1, si.atlassian.tokens[-1])

    si.atlassian.account = ACCOUNT
    await si.sk.put("confluence", si.atlassian.fields)
    await time_passes(si.sk.db, HALF_GONE)
    await si.sk.keys.sweep()
    await si.sk.keys.sweep()
    assert (asked(si), lent(si.sk.n8n.credentials)) == (1, si.atlassian.tokens[-1])
    assert (await state(si))[0] == "working"


async def test_a_renewal_tells_no_secret(si: Signing, caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)
    await si.connected()
    await time_passes(si.sk.db, HALF_GONE)
    await si.sk.keys.sweep()
    await si.sk.keys.sweep()
    answer = await check(si)
    sealed = str([await si.rows(t) for t in ("system_sign_ins", "system_keys", "settings_changes")])
    in_n8n = "\n".join(si.sk.n8n.sent)
    for hidden in (*si.atlassian.refresh_tokens, si.atlassian.client_secret):
        assert hidden not in answer.text + caplog.text + sealed + in_n8n
    for hidden in si.atlassian.tokens:
        assert hidden not in answer.text + caplog.text + sealed


async def test_a_lost_database_after_atlassian_answered_keeps_the_old_token(
    si: Signing, db: Database, monkeypatch: pytest.MonkeyPatch
):
    """The connection that holds the row drops between Atlassian's answer and our save."""
    await si.connected()
    key, before = await key_of(si), await refresh_kept(si)
    stopping = copy_of(si)
    saving = stopping._renewed  # pyright: ignore[reportPrivateUsage]

    async def dropped(uow: Any, *rest: Any) -> None:
        async with db.connection("orchestration") as conn:
            await conn.execute("SELECT pg_terminate_backend(%s)", (uow.conn.info.backend_pid,))
        await saving(uow, *rest)

    monkeypatch.setattr(stopping, "_renewed", dropped)
    with pytest.raises(Exception, match=r"terminat|closed|lost"):
        await stopping.token(key, anew=True)
    assert await refresh_kept(si) == before
    assert not isinstance(await copy_of(si).token(key), TryLater | NotPassed | None)


async def test_a_run_that_stopped_hears_whether_a_person_s_sign_in_is_over(si: Signing):
    await si.connected()
    key = await key_of(si)
    assert await si.sk.keys.why_refused([key]) == KeyRefusal(
        "Confluence", "works", may_change=False
    )
    si.atlassian.withdrawn()
    assert await si.sk.keys.why_refused([key]) == KeyRefusal("Confluence", "over")
