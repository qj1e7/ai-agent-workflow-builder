"""Our own connection tests (issue #514, later step 3), for the systems n8n can't test: each makes
one GET that only reads, at the system's own address, and Settings, Systems says what came back as
for any other system. Every system in the catalogue has a test, n8n's or ours."""

import asyncio
import logging
import secrets
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, replace
from datetime import timedelta
from ipaddress import ip_address
from typing import Any, Final

import httpx
import pytest

from platform_api.orchestration import key_tests
from platform_api.orchestration.key_tests import OWN_TESTS
from platform_api.orchestration.platform_addresses import (
    IpAddress,
    PlatformAddresses,
    VettedTransport,
)
from platform_api.orchestration.system_catalogue import CATALOGUE, Form, SystemId
from tests.fake_n8n import FakeN8n
from tests.test_platform_addresses import Network
from tests.test_system_keys import ADDRESSES, Lab, platform_keys, resolve, sk

__all__ = ["sk"]

pytestmark = pytest.mark.anyio


@dataclass(frozen=True)
class Documented:
    """What a system's own API docs say of the call its test makes."""

    docs: tuple[str, ...]
    key_field: str
    asked: str
    headers: Mapping[str, str]
    """The headers the docs ask for, with the key where KEY stands."""
    works: dict[str, Any]
    """The docs' example of a 200."""
    narrower: dict[str, Any]
    """The docs' example of a 403, for a key the system knows but doesn't let read this."""


DOCUMENTED: Final[Mapping[SystemId, Documented]] = {
    "pagerduty": Documented(
        docs=(
            "https://docs.pagerduty.com/developer/api/reference/rest/abilities/list-abilities",
            "https://developer.pagerduty.com/docs/errors",
            "https://docs.pagerduty.com/account-admin/api-access-keys",
        ),
        key_field="apiToken",
        asked="https://api.pagerduty.com/abilities",
        headers={
            "Authorization": "Token token=KEY",
            "Accept": "application/vnd.pagerduty+json;version=2",
        },
        works={"abilities": ["teams", "read_only_users", "service_support_hours", "urgencies"]},
        narrower={"error": {"code": 2010, "message": "Access Denied", "errors": []}},
    ),
}
SYSTEMS = sorted(OWN_TESTS)


@dataclass
class Own:
    """One system with our own test, and a key for it."""

    sk: Lab
    system: SystemId
    key: str
    caplog: pytest.LogCaptureFixture

    @property
    def documented(self) -> Documented:
        return DOCUMENTED[self.system]

    @property
    def name(self) -> str:
        return CATALOGUE[self.system].name

    def answers(self, status: int, **how: Any) -> None:
        async def answer(_: httpx.Request) -> httpx.Response:
            return httpx.Response(status, **how)

        self.sk.outside.answer = answer

    async def save(self) -> httpx.Response:
        return await self.sk.put(self.system, {self.documented.key_field: self.key})

    async def saved(self) -> dict[str, Any]:
        added = await self.save()
        assert added.status_code == 200, added.text
        return added.json()

    async def check(self) -> httpx.Response:
        return await self.sk.call("alice", "POST", f"/api/v1/settings/systems/{self.system}/check")

    async def row(self) -> dict[str, Any] | None:
        return await self.sk.row(self.system)


@pytest.fixture(params=SYSTEMS)
async def own(
    sk: Lab, request: pytest.FixtureRequest, caplog: pytest.LogCaptureFixture
) -> AsyncIterator[Own]:
    caplog.set_level(logging.DEBUG)
    key = f"made-up-{secrets.token_hex(8)}"
    yield Own(sk, request.param, key, caplog)
    assert key not in caplog.text, "a key is never logged"


def test_every_system_with_a_key_has_one_test_n8n_s_or_ours():
    """A system added to the catalogue with no test fails here. `_tested` is n8n 2.42.6's own
    description of each key type: whether it, or a block that takes it, names a test."""
    n8n_tests = {t["name"] for t in FakeN8n().credential_types if t["_tested"]}
    connectable = {s.id: s.setup.kind for s in CATALOGUE.values() if isinstance(s.setup, Form)}

    tested_by_us = {id_ for id_, kind in connectable.items() if kind not in n8n_tests}

    assert tested_by_us == set(OWN_TESTS)
    assert set(DOCUMENTED) == set(OWN_TESTS), "each of ours names the docs it follows"


async def test_a_key_that_works_is_read_with_once_and_the_system_shows_working(own: Own):
    own.answers(200, json=own.documented.works)

    saved = await own.saved()

    assert saved["test"] == "passed"
    assert (saved["system"]["state"], saved["system"]["state_words"]) == (
        "working",
        OWN_TESTS[own.system].worked,
    )
    [asked] = own.sk.outside.seen
    assert (asked.method, str(asked.url), asked.content) == ("GET", own.documented.asked, b"")
    for header, value in own.documented.headers.items():
        assert asked.headers[header] == value.replace("KEY", own.key)
    assert not [c for c in own.sk.n8n.calls if c.endswith("/test")], "n8n has no test to run"


async def test_a_refused_key_saves_nothing_and_says_which_kind_is_needed(own: Own):
    own.answers(401)

    tried = await own.save()

    assert (tried.status_code, tried.json()["detail"]) == (422, OWN_TESTS[own.system].refused)
    assert await own.row() is None and own.sk.n8n.credentials == {}


async def test_a_key_revoked_later_shows_not_working_at_the_next_check(own: Own):
    await own.saved()
    own.answers(401)

    checked = await own.check()

    assert checked.status_code == 200, checked.text
    assert (checked.json()["state"], checked.json()["state_words"]) == (
        "not_working",
        OWN_TESTS[own.system].refused,
    )


async def test_a_valid_key_that_may_not_read_this_works_and_says_what_wasn_t_checked(own: Own):
    own.answers(403, json=own.documented.narrower)

    saved = await own.saved()

    assert (saved["test"], saved["system"]["state"]) == ("passed", "working")
    assert saved["system"]["state_words"] == OWN_TESTS[own.system].narrower


async def test_a_slow_system_says_nothing_of_the_key(own: Own, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(key_tests, "WAITS_SECONDS", 0.05)
    await own.saved()
    before = await own.row()

    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        raise AssertionError("the test waited past its limit")

    own.sk.outside.answer = slow
    checked = await own.check()

    assert (checked.status_code, checked.json()["detail"]) == (
        503,
        f"{own.name} didn’t answer just now. Try again in a minute.",
    )
    assert await own.row() == before, "the last real answer stays, with when it came"


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_a_system_too_busy_or_broken_to_answer_saves_nothing_and_blames_no_key(
    own: Own, status: int
):
    own.answers(status, text="busy")

    tried = await own.save()

    assert (tried.status_code, tried.json()["detail"]) == (
        503,
        f"{own.name} didn’t answer just now. Try again in a minute.",
    )
    assert await own.row() is None


async def test_a_redirect_is_not_followed_so_the_key_goes_to_no_other_host(own: Own):
    own.answers(302, headers={"Location": "https://elsewhere.example.test/abilities"})

    tried = await own.save()

    assert tried.status_code == 422, tried.text
    assert "Something other than" in tried.json()["detail"]
    assert [r.url.host for r in own.sk.outside.seen] == [
        httpx.URL(own.documented.asked).host,
    ], "the key went to the system's own host alone"


@pytest.mark.parametrize(
    "answer",
    [
        (200, {"text": "<html>Sign in to the network</html>"}),
        (200, {"json": {"ok": True}}),
        (200, {"json": ["abilities"]}),
        (200, {"content": b"\xff\xfe\x00"}),
        (403, {"text": "<html>Blocked by the proxy</html>"}),
        (404, {"json": {"error": {"message": "Not Found"}}}),
        (204, {}),
    ],
)
async def test_an_answer_that_is_not_the_system_s_never_counts_as_connected(
    own: Own, answer: tuple[int, dict[str, Any]]
):
    await own.saved()
    own.answers(answer[0], **answer[1])

    tried, checked = await own.save(), await own.check()

    assert tried.status_code == 422, tried.text
    assert checked.json()["state"] == "not_working"
    assert (
        tried.json()["detail"]
        == checked.json()["state_words"]
        == (
            f"Something other than {own.name} answered at "
            f"{own.documented.asked.rpartition('/')[0]}, so the key wasn’t checked."
        )
    )


async def test_a_key_no_header_can_carry_is_refused_before_any_call(own: Own):
    own_key = own.key
    for odd in (f"{own_key}…", f"{own_key}\r\nX-Other: 1"):
        tried = await own.sk.put(own.system, {own.documented.key_field: odd})
        assert (tried.status_code, tried.json()["detail"]) == (422, OWN_TESTS[own.system].refused)
    assert own.sk.outside.seen == []


async def test_a_host_that_now_leads_to_the_platform_is_never_called(own: Own):
    """The name is looked up again as the test connects, through the guard our live checks use."""
    await own.saved()
    host = httpx.URL(own.documented.asked).host

    async def moved(name: str) -> frozenset[IpAddress]:
        return frozenset({ip_address("172.18.0.4")}) if name == host else await resolve(name)

    network = Network()
    inside: PlatformAddresses = replace(ADDRESSES, resolve=moved)
    vetted = httpx.AsyncClient(transport=VettedTransport(inside, network))
    tested = await platform_keys(own.sk, {}, vetted).check(own.system)

    assert tested == key_tests.TryLater(
        f"{own.name} didn’t answer just now. Try again in a minute."
    )
    assert network.connected == []


async def test_a_system_kept_untested_before_gets_its_answer_within_a_day(own: Own):
    """PagerDuty keys saved before our test stand as Not tested until the sweep's daily test."""
    await own.saved()
    async with own.sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET state = 'not_tested', state_words = NULL,"
            " tested_at = %s",
            (uow.now - timedelta(days=2),),
        )

    await own.sk.keys.sweep()

    row = await own.row()
    assert row is not None and row["state"] == "working"
