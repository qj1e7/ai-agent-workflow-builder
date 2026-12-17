"""The day a self-hosted Confluence's token ends (ADR 0071, build step 6): an Admin says it, nobody
guesses it, and Home and the card warn 14 days before, until a new token is saved."""

from datetime import date, timedelta
from typing import Any

import httpx
import pytest

from platform_api import wiring
from platform_api.orchestration.connections import ConnectionCheck, Connections
from platform_api.settings import settings_from_env
from platform_api.shared import TEAM_TIME_ZONE
from tests.support import LOCAL_ENV
from tests.test_own_confluence import USER, WIKI, a_token, pages_of
from tests.test_system_keys import Lab, sk

__all__ = ["sk"]

pytestmark = pytest.mark.anyio


async def save(sk: Lab, token: str | None = None, **ends: str) -> httpx.Response:
    async def answer(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=USER)

    sk.outside.answer = answer
    return await sk.put("confluence", {"address": WIKI, "accessToken": token or a_token(), **ends})


def in_days(sk: Lab, days: int) -> str:
    return (sk.db.clock().astimezone(TEAM_TIME_ZONE).date() + timedelta(days=days)).isoformat()


async def ends_in(sk: Lab, days: int, token: str | None = None) -> dict[str, Any]:
    saved = await save(sk, token, tokenEnds="day", tokenEndsOn=in_days(sk, days))
    assert saved.status_code == 200, saved.text
    return saved.json()["system"]


async def home(sk: Lab) -> list[ConnectionCheck]:
    """What Home lists for an Admin, once the platform has looked at Confluence."""
    entry = wiring.confluence_entry(settings_from_env(LOCAL_ENV), pages_of(sk))
    connections = Connections(sk.db, [entry])
    await connections.view()
    return await connections.needing_attention()


async def test_a_save_that_doesn_t_say_when_the_token_ends_is_asked(sk: Lab):
    unsaid = await save(sk)
    no_day = await save(sk, tokenEnds="day")

    assert (unsaid.status_code, unsaid.json()["detail"]) == (
        422,
        "Fill in Token end date first.",
    )
    assert (no_day.status_code, no_day.json()["detail"]) == (422, "Fill in Day it ends first.")
    assert await sk.row("confluence") is None


@pytest.mark.parametrize(
    ("day", "words"),
    [
        ("2020-01-31", "That day has passed. Give the day this token ends."),
        ("31 January", "Day it ends isn’t a day."),
        ("2027-02-30", "Day it ends isn’t a day."),
        ("20270131", "Day it ends isn’t a day."),
    ],
)
async def test_a_day_that_passed_or_is_none_saves_nothing(sk: Lab, day: str, words: str):
    refused = await save(sk, tokenEnds="day", tokenEndsOn=day)

    assert (refused.status_code, refused.json()["detail"]) == (422, words)
    assert sk.outside.seen == []


@pytest.mark.parametrize("said", ["never", "unknown"])
async def test_never_and_not_known_are_kept_as_said_and_warn_of_nothing(sk: Lab, said: str):
    saved = await save(sk, tokenEnds=said, tokenEndsOn=in_days(sk, 3))

    row = saved.json()["system"]
    assert (row["key_ends"], row["key_ends_on"], row["key_ends_soon"]) == (said, None, False)
    assert await home(sk) == []


async def test_the_form_never_fills_in_the_end_of_the_token_before(sk: Lab):
    await ends_in(sk, 40)

    form = (await sk.call("alice", "GET", "/api/v1/settings/systems/confluence/form")).json()
    asked = {f["name"]: f["default"] for f in form["ways"][1]["fields"]}
    assert asked == {"accessToken": None, "tokenEnds": None, "tokenEndsOn": None}


@pytest.mark.parametrize(("days", "soon"), [(0, True), (13, True), (15, False)])
async def test_the_warning_starts_14_days_before(sk: Lab, days: int, soon: bool):
    row = await ends_in(sk, days)

    assert (row["key_ends_on"], row["key_ends_soon"]) == (in_days(sk, days), soon)
    listed = await home(sk)
    assert [c.id for c in listed] == (["confluence"] if soon else [])
    if soon:
        [warned] = listed
        assert warned.expires_at is not None
        assert warned.expires_at.astimezone(TEAM_TIME_ZONE).date() == date.fromisoformat(
            in_days(sk, days)
        )
        assert (warned.state, warned.problem, warned.fix) == (
            "working",
            "The key runs out soon.",
            "An Admin can add a new one under Settings, Systems.",
        )


async def test_a_day_that_passed_is_said_as_past_while_the_token_still_works(sk: Lab):
    await ends_in(sk, 0)
    async with sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET token_ends_on = %s", (in_days(sk, -2),)
        )

    [warned] = await home(sk)
    assert (warned.state, warned.problem) == ("working", "The key’s end date has passed.")


async def test_a_new_token_or_a_corrected_day_ends_the_warning(sk: Lab):
    token = a_token()
    await ends_in(sk, 5, token)
    assert len(await home(sk)) == 1
    assert (await ends_in(sk, 200, token))["key_ends_soon"] is False
    assert await home(sk) == []

    await ends_in(sk, 5)
    assert len(await home(sk)) == 1
    await ends_in(sk, 200)
    assert await home(sk) == []


async def test_the_end_of_the_token_is_no_part_of_the_key(sk: Lab):
    token = a_token()
    await ends_in(sk, 40, token)

    key = await sk.keys.in_use("confluence")
    assert key is not None
    assert key.data == {"address": WIKI, "accessToken": token}
