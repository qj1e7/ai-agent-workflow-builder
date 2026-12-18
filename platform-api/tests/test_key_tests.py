"""Our own connection tests (issue #514, later step 3), for the systems n8n can't test or tests too
loosely: each only reads, at the system's own address, and Settings, Systems says what came back as
for any other system. Only an answer the system's docs give a refused key makes a key Not working,
and only one they give a good key makes it Working. Any other says nothing of the key."""

import asyncio
import gzip
import json
import logging
import secrets
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import timedelta
from ipaddress import ip_address
from typing import Any, Final

import httpx
import pytest

from platform_api.orchestration import key_tests
from platform_api.orchestration.key_tests import OWN_TESTS
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.platform_addresses import (
    IpAddress,
    PlatformAddresses,
    VettedTransport,
)
from platform_api.orchestration.system_catalogue import CATALOGUE, Form, OurForm, SystemId
from tests.fake_n8n import FakeN8n
from tests.test_platform_addresses import Network
from tests.test_system_keys import ADDRESSES, Lab, platform_keys, resolve, sk

__all__ = ["sk"]

pytestmark = pytest.mark.anyio


@dataclass(frozen=True)
class Call:
    """One call the test makes, as the system's own API docs describe it."""

    method: str
    url: str
    headers: Mapping[str, str]
    """The headers the docs ask for, with each field of the key in braces."""
    works: dict[str, Any]
    """The docs' 200 for a key that works."""
    body: dict[str, Any] | None = None


@dataclass(frozen=True)
class Answer:
    """What the last of `calls` answers, the ones before it as for a key that works."""

    calls: int
    status: int
    body: dict[str, Any] | None
    says: str


@dataclass(frozen=True)
class Documented:
    docs: tuple[str, ...]
    fields: tuple[str, ...]
    """The secret fields of the key."""
    calls: tuple[Call, ...]
    worked: str
    refused: tuple[Answer, ...]
    narrower: tuple[Answer, ...] = ()
    """For a key the system knows but doesn't let read this."""
    typed: Mapping[str, str] = field(default_factory=dict[str, str])
    """What else a person fills in."""


PAGERDUTY_REFUSED: Final = (
    "PagerDuty didn’t accept it. Workflows need a REST API key. It wasn’t tried as an Events API "
    "key, since that would send an event."
)
SLACK_REFUSED: Final = (
    "Slack didn’t accept this token. It is wrong, has expired or was turned off. Copy a new one "
    "from your app’s settings in Slack."
)
LINEAR_REFUSED: Final = (
    "Linear didn’t accept this key. Workflows need a personal API key, which a person makes under "
    "Security & access in Linear’s settings."
)
CONFLUENCE_REFUSED: Final = (
    "Confluence didn’t accept this token. It is wrong, has expired or was turned off. Make a new "
    "one in Confluence, in the account’s profile."
)
LINEAR_FORBIDDEN: Final = (
    "Linear didn’t let this key read whose it is, so this test can’t say if the key works, and "
    "nothing was changed. If the key’s permissions are limited in Linear, add a key that has Read."
)


def _linear_error(**extensions: object) -> dict[str, Any]:
    return {"errors": [{"message": "No.", "extensions": extensions}]}


DOCUMENTED: Final[Mapping[SystemId, Documented]] = {
    "confluence": Documented(
        docs=(
            "https://developer.atlassian.com/server/confluence/rest/v900/api-group-user/",
            "https://confluence.atlassian.com/enterprise/using-personal-access-tokens-1026032365.html",
        ),
        fields=("accessToken",),
        typed={"address": "https://wiki.codesparks.example", "tokenEnds": "never"},
        calls=(
            Call(
                "GET",
                "https://wiki.codesparks.example/rest/api/user/current",
                {"Authorization": "Bearer {accessToken}", "Accept": "application/json"},
                {
                    "type": "known",
                    "username": "wf-reader",
                    "userKey": "8a7f808a5c1d2e3f",
                    "displayName": "Workflow reader",
                },
            ),
        ),
        worked="Confluence knows this token. Which pages it can read wasn’t checked.",
        refused=(
            Answer(1, 401, None, CONFLUENCE_REFUSED),
            Answer(1, 200, {"type": "anonymous", "displayName": "Anonymous"}, CONFLUENCE_REFUSED),
            Answer(
                1,
                200,
                {"type": "known", "username": "wf-reader", "displayName": "Workflow reader"},
                "Confluence took the token but didn’t give its user’s id, so it can’t be connected "
                "here.",
            ),
            Answer(
                1,
                403,
                {"statusCode": 403, "message": "No permission to use Confluence"},
                "Confluence doesn’t let this token’s user in. Give the account access to "
                "Confluence, then test again.",
            ),
        ),
    ),
    "pagerduty": Documented(
        docs=(
            "https://docs.pagerduty.com/developer/api/reference/rest/abilities/list-abilities",
            "https://docs.pagerduty.com/developer/errors",
            "https://docs.pagerduty.com/account-admin/api-access-keys",
        ),
        fields=("apiToken",),
        calls=(
            Call(
                "GET",
                "https://api.pagerduty.com/abilities",
                {
                    "Authorization": "Token token={apiToken}",
                    "Accept": "application/vnd.pagerduty+json;version=2",
                },
                {"abilities": ["teams", "read_only_users", "service_support_hours", "urgencies"]},
            ),
        ),
        worked="The check only reads, so it can’t say if this key may also make changes.",
        refused=(Answer(1, 401, None, PAGERDUTY_REFUSED),),
        narrower=(
            Answer(
                1,
                403,
                {"error": {"message": "Access Denied", "code": 2010, "errors": []}},
                "PagerDuty knows this key but didn’t let it read the account’s features. What "
                "else it can do wasn’t checked.",
            ),
        ),
    ),
    "slack": Documented(
        docs=(
            "https://docs.slack.dev/reference/methods/auth.test",
            "https://docs.slack.dev/apis/web-api/",
        ),
        fields=("accessToken",),
        calls=(
            Call(
                "POST",
                "https://slack.com/api/auth.test",
                {"Authorization": "Bearer {accessToken}"},
                {"ok": True, "team": "Subarachnoid Workspace", "user": "bot", "bot_id": "B1"},
            ),
        ),
        worked="Slack knows this token. What it may do, such as post in a channel, wasn’t checked.",
        # Slack's docs don't say which status a failed call has, so the code alone decides.
        refused=tuple(
            Answer(1, status, {"ok": False, "error": code}, SLACK_REFUSED)
            for code in ("invalid_auth", "account_inactive", "token_revoked", "token_expired")
            for status in (200, 401)
        ),
    ),
    "datadog": Documented(
        docs=(
            "https://docs.datadoghq.com/api/latest/authentication/",
            "https://docs.datadoghq.com/api/latest/key-management/",
        ),
        fields=("apiKey", "appKey"),
        typed={"url": "https://api.datadoghq.eu"},
        calls=(
            Call(
                "GET",
                "https://api.datadoghq.eu/api/v1/validate",
                {"DD-API-KEY": "{apiKey}", "Accept": "application/json"},
                {"valid": True},
            ),
            Call(
                "GET",
                "https://api.datadoghq.eu/api/v2/validate_keys",
                {
                    "DD-API-KEY": "{apiKey}",
                    "DD-APPLICATION-KEY": "{appKey}",
                    "Accept": "application/json",
                },
                {"status": "ok"},
            ),
        ),
        worked="Datadog accepted both keys. What the APP Key may read wasn’t checked.",
        refused=(
            Answer(
                1,
                403,
                {"errors": ["Forbidden"]},
                "Datadog didn’t accept the API Key. Check it, and that the URL is the one for "
                "your Datadog site.",
            ),
            *(
                Answer(
                    2,
                    status,
                    {"errors": ["Forbidden"]},
                    "Datadog accepted the API Key but not the APP Key. Check the APP Key, and "
                    "that it comes from the same Datadog account.",
                )
                for status in (401, 403)
            ),
        ),
    ),
    "linear": Documented(
        docs=(
            "https://linear.app/developers/graphql",
            "https://linear.app/docs/api-and-webhooks",
            "https://github.com/linear/linear/blob/master/packages/sdk/src/error.ts",
        ),
        fields=("apiKey",),
        calls=(
            Call(
                "POST",
                "https://api.linear.app/graphql",
                {"Authorization": "{apiKey}", "Content-Type": "application/json"},
                {"data": {"viewer": {"id": "made-up-id"}}},
                body={"query": "query { viewer { id } }"},
            ),
        ),
        worked="Linear knows this key. What it may change and which teams it sees weren’t checked.",
        refused=(
            Answer(1, 401, _linear_error(type="authentication error"), LINEAR_REFUSED),
            Answer(1, 400, _linear_error(code="AUTHENTICATION_ERROR"), LINEAR_REFUSED),
            Answer(1, 200, _linear_error(code="AUTHENTICATION_ERROR"), LINEAR_REFUSED),
        ),
    ),
}
SYSTEMS = sorted(DOCUMENTED)
N8N_TESTS_WELL: Final[frozenset[SystemId]] = frozenset(
    {
        "jira",
        "gitlab",
        "servicenow",
        "zendesk",
        "notion",
        "airtable",
        "hubspot",
        "asana",
        "trello",
        "sentry",
        "postgres",
        "github",
        "sheets",
    }
)
"""The systems whose test in n8n 2.42.6 fails for any key the system refuses, read in n8n's own
code in the review of #572, and for Google Sheets with its form (ADR 0078): its test signs a
request with the key and passes only when Google gives a token. Slack's fails on one error code of
four, Datadog's never uses the APP Key, and Linear's passes on every error but one, so those three
are ours."""


@dataclass
class Own:
    """One system with our own test, and a key for it."""

    sk: Lab
    system: SystemId
    secrets: dict[str, str]
    caplog: pytest.LogCaptureFixture

    @property
    def documented(self) -> Documented:
        return DOCUMENTED[self.system]

    @property
    def name(self) -> str:
        return CATALOGUE[self.system].name

    @property
    def didnt_answer(self) -> str:
        return f"{self.name} didn’t answer just now. Try again in a minute."

    @property
    def didnt_say(self) -> str:
        address = self.documented.calls[0].url
        for path in (
            "/abilities",
            "/auth.test",
            "/api/v1/validate",
            "/graphql",
            "/rest/api/user/current",
        ):
            address = address.removesuffix(path)
        return (
            f"The answer from {address} didn’t say if the key works, so nothing was changed. Try "
            f"again in a few minutes. If it happens again, check that {self.name} is up and that "
            "the address is right."
        )

    def answers(self, status: int, *, calls: int = 1, **how: Any) -> None:
        """Every call before the last of `calls` answers as for a key that works."""
        urls = [call.url for call in self.documented.calls]

        async def answer(request: httpx.Request) -> httpx.Response | None:
            return (
                httpx.Response(status, **how) if urls.index(str(request.url)) >= calls - 1 else None
            )

        self.sk.outside.answer = answer

    def gives(self, answer: Answer) -> None:
        self.answers(
            answer.status,
            calls=answer.calls,
            **({} if answer.body is None else {"json": answer.body}),
        )

    async def save(self, **changed: str) -> httpx.Response:
        return await self.sk.put(self.system, {**self.documented.typed, **self.secrets, **changed})

    async def saved(self) -> dict[str, Any]:
        added = await self.save()
        assert added.status_code == 200, added.text
        return added.json()

    async def check(self) -> httpx.Response:
        return await self.sk.call("alice", "POST", f"/api/v1/settings/systems/{self.system}/check")

    async def row(self) -> dict[str, Any] | None:
        return await self.sk.row(self.system)

    async def aged(self, *, tested: timedelta, tried: timedelta) -> None:
        """Moves when the key was last found out about, and last tried, into the past."""
        async with self.sk.db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.system_keys SET tested_at = %s, checked_at = %s",
                (uow.now - tested, uow.now - tried),
            )


@pytest.fixture(params=SYSTEMS)
async def own(
    sk: Lab, request: pytest.FixtureRequest, caplog: pytest.LogCaptureFixture
) -> AsyncIterator[Own]:
    caplog.set_level(logging.DEBUG)
    key = {name: f"made-up-{secrets.token_hex(8)}" for name in DOCUMENTED[request.param].fields}
    yield Own(sk, request.param, key, caplog)
    for value in key.values():
        assert value not in caplog.text, "a key is never logged"


def test_every_system_with_a_key_has_a_test_someone_read_n8n_s_or_ours():
    """A system added to the catalogue fails here until it has a test of ours, or someone reads
    n8n's in its code and adds the system to N8N_TESTS_WELL. `_tested` is n8n 2.42.6's own
    description of each key type: whether it, or a block that takes it, names a test."""
    n8n_tests = {t["name"] for t in FakeN8n().credential_types if t["_tested"]}
    connectable = {
        s.id: s.setup.kind for s in CATALOGUE.values() if isinstance(s.setup, Form | OurForm)
    }

    assert set(connectable) == set(OWN_TESTS) | N8N_TESTS_WELL
    assert not set(OWN_TESTS) & N8N_TESTS_WELL, "each system has one test"
    assert {connectable[id_] for id_ in N8N_TESTS_WELL} <= n8n_tests
    assert set(DOCUMENTED) == set(OWN_TESTS), "each of ours names the docs it follows"


async def test_a_key_that_works_is_read_with_and_the_system_shows_working(own: Own):
    saved = await own.saved()

    assert saved["test"] == "passed"
    assert (saved["system"]["state"], saved["system"]["state_words"]) == (
        "working",
        own.documented.worked,
    )
    asked = own.sk.outside.seen
    assert [(r.method, str(r.url)) for r in asked] == [
        (call.method, call.url) for call in own.documented.calls
    ]
    for request, call in zip(asked, own.documented.calls, strict=True):
        assert (json.loads(request.content) if request.content else None) == call.body
        for header, value in call.headers.items():
            assert request.headers[header] == value.format_map(own.secrets)
    assert not [c for c in own.sk.n8n.calls if c.endswith("/test")], "n8n's test is not used"


async def test_the_first_call_for_datadog_never_carries_the_application_key(sk: Lab):
    """So a refusal there is of the API key, and one at the second call of the application key."""
    await sk.put(
        "datadog", {"url": "https://api.datadoghq.eu", "apiKey": "api-1", "appKey": "app-1"}
    )
    first, second = sk.outside.seen
    assert "app-1" not in str(first.headers) and second.headers["DD-APPLICATION-KEY"] == "app-1"


async def test_a_refused_key_saves_nothing_and_says_what_to_give_instead(own: Own):
    for answer in own.documented.refused:
        own.gives(answer)

        tried = await own.save()

        assert (tried.status_code, tried.json()["detail"]) == (422, answer.says), answer
        assert await own.row() is None and own.sk.n8n.credentials == {}


async def test_a_key_refused_later_shows_not_working_at_the_next_check(own: Own):
    for answer in own.documented.refused:
        own.sk.outside.answer = None
        await own.saved()
        own.gives(answer)

        checked = await own.check()

        assert checked.status_code == 200, checked.text
        assert (checked.json()["state"], checked.json()["state_words"]) == (
            "not_working",
            answer.says,
        ), answer


async def test_a_valid_key_that_may_not_read_this_works_and_says_what_wasn_t_checked(own: Own):
    for answer in own.documented.narrower:
        own.gives(answer)

        saved = await own.saved()

        assert (saved["test"], saved["system"]["state"]) == ("passed", "working")
        assert saved["system"]["state_words"] == answer.says


async def nothing_found_out(own: Own, words: str) -> None:
    """Connects nothing new, and leaves a key that worked exactly as it was."""
    answer, own.sk.outside.answer = own.sk.outside.answer, None
    await own.saved()
    before = await own.row()
    own.sk.outside.answer = answer

    checked, tried = await own.check(), await own.save(**{own.documented.fields[0]: "another-key"})

    for asked in (checked, tried):
        assert (asked.status_code, asked.json()["detail"]) == (503, words)
    assert before is not None and before["state"] == "working"
    assert await own.row() == before, "the last real answer stays, with when it came"


async def test_a_slow_system_says_nothing_of_the_key(own: Own, monkeypatch: pytest.MonkeyPatch):
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        raise AssertionError("the test waited past its limit")

    await own.saved()
    before = await own.row()
    monkeypatch.setattr(key_tests, "WAITS_SECONDS", 0.05)
    own.sk.outside.answer = slow

    checked = await own.check()

    assert (checked.status_code, checked.json()["detail"]) == (503, own.didnt_answer)
    assert await own.row() == before


@pytest.mark.parametrize("status", [408, 429, 500, 503])
async def test_a_system_too_busy_or_broken_to_answer_blames_no_key(own: Own, status: int):
    for calls in range(1, len(own.documented.calls) + 1):
        own.answers(status, calls=calls, text="busy")
        await nothing_found_out(own, own.didnt_answer)


async def test_a_redirect_is_not_followed_so_the_key_goes_to_no_other_host(own: Own):
    own.answers(302, headers={"Location": "https://elsewhere.example.test/abilities"})

    await nothing_found_out(own, own.didnt_say)

    assert {r.url.host for r in own.sk.outside.seen} == {
        httpx.URL(own.documented.calls[0].url).host
    }, "the key went to the system's own host alone"


UNCLEAR: Final[Mapping[str, tuple[int, dict[str, Any]]]] = {
    "a-sign-in-page": (200, {"text": "<html>Sign in to the network</html>"}),
    "other-json": (200, {"json": {"hello": True}}),
    "a-list": (200, {"json": ["abilities", "ok", "valid", "status", "data"]}),
    "the-wrong-kind": (
        200,
        {"json": {"abilities": "all", "ok": "true", "valid": "true", "status": ["ok"], "data": []}},
    ),
    "not-text": (200, {"content": b"\xff\xfe\x00"}),
    "nothing": (204, {}),
    "bad-request": (400, {"json": {"error": {"message": "Bad Request"}}}),
    "payment-required": (402, {"json": {"error": {"message": "Expired", "code": 2012}}}),
    "a-proxy-page": (403, {"text": "<html>Blocked by the proxy</html>"}),
    "a-proxy-s-json": (403, {"json": {"error": "blocked by the gateway"}}),
    "a-proxy-s-object": (403, {"json": {"error": {"message": "blocked"}}}),
    "another-code": (403, {"json": {"error": {"message": "Account Locked", "code": 2008}}}),
    "not-found": (404, {"json": {"error": {"message": "Not Found", "code": 2100}}}),
}


@pytest.mark.parametrize("answer", UNCLEAR.values(), ids=UNCLEAR.keys())
async def test_any_other_answer_says_nothing_of_the_key(
    own: Own, answer: tuple[int, dict[str, Any]]
):
    """The Fable review of #572: 400, 402, 403, 404 and a redirect once turned a key that was fine
    to Not working, which stopped Deploy to live for every workflow that used it."""
    for calls in range(1, len(own.documented.calls) + 1):
        own.answers(answer[0], calls=calls, **answer[1])
        await nothing_found_out(own, own.didnt_say)


SLACK_SAYS_NOTHING_OF_THE_TOKEN: Final = (
    "access_denied",
    "accesslimited",
    "fatal_error",
    "internal_error",
    "missing_scope",
    "not_allowed_token_type",
    "org_login_required",
    "ratelimited",
    "service_unavailable",
    "team_added_to_org",
    "a_code_slack_adds_later",
)


@pytest.mark.parametrize("own", ["slack"], indirect=True)
async def test_a_slack_error_that_is_not_about_a_dead_token_says_nothing_of_it(own: Own):
    for code in SLACK_SAYS_NOTHING_OF_THE_TOKEN:
        own.answers(200, json={"ok": False, "error": code})
        await nothing_found_out(own, own.didnt_say)


@pytest.mark.parametrize("own", ["linear"], indirect=True)
async def test_a_linear_error_that_is_not_about_the_key_never_counts_as_connected(own: Own):
    """n8n's test passes on each of these types, which Linear's own SDK lists."""
    for kind in ("internal error", "invalid input", "usage limit exceeded", "other"):
        own.answers(200, json={**_linear_error(type=kind, code="OTHER"), "data": None})
        await nothing_found_out(own, own.didnt_say)


@pytest.mark.parametrize("own", ["linear"], indirect=True)
async def test_a_key_linear_forbids_to_read_whose_it_is_says_so_and_changes_nothing(own: Own):
    for status in (200, 400, 403):
        own.answers(status, json={**_linear_error(type="forbidden"), "data": None})
        await nothing_found_out(own, LINEAR_FORBIDDEN)


@pytest.mark.parametrize("own", ["linear"], indirect=True)
async def test_no_answer_but_a_read_viewer_id_shows_linear_working(own: Own):
    """Linear's docs describe no other answer to a key that works."""
    kinds = ("forbidden", "authentication error", "feature not accessible", "ratelimited", "other")
    viewers = (None, {}, {"id": None}, {"id": 7}, {"name": "A person"})
    for status in (200, 400, 401, 403, 500):
        for said in (
            *({**_linear_error(type=kind), "data": None} for kind in kinds),
            *({"data": {"viewer": viewer}} for viewer in viewers),
        ):
            own.answers(status, json=said)
            assert (await own.save()).status_code in (422, 503), (status, said)
            assert await own.row() is None

    own.answers(200, json={"data": {"viewer": {"id": "made-up-id"}}})
    assert (await own.saved())["system"]["state"] == "working"


async def test_only_the_start_of_a_long_answer_is_read(own: Own):
    sent = 0

    async def endless() -> AsyncIterator[bytes]:
        nonlocal sent
        while True:
            sent += 1
            assert sent < 1000, "the test reads an answer with no end"
            yield b" " * 1024

    async def answer(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=endless())

    own.sk.outside.answer = answer
    await nothing_found_out(own, own.didnt_say)


async def test_an_answer_nested_too_deep_to_read_says_nothing_of_the_key(
    own: Own, monkeypatch: pytest.MonkeyPatch
):
    """How deep Python reads depends on the machine, so this goes past the size it stops at."""
    monkeypatch.setattr(key_tests, "LONGEST_ANSWER", 10_000_000)
    own.answers(200, content=b"[" * 5_000_000)

    await nothing_found_out(own, own.didnt_say)


async def test_a_packed_answer_is_never_unpacked(own: Own):
    """A few packed bytes can unpack to more than the platform can hold, so none is asked for."""
    packed = gzip.compress(json.dumps(own.documented.calls[0].works).encode())
    own.answers(200, content=packed, headers={"Content-Encoding": "gzip"})

    await nothing_found_out(own, own.didnt_say)

    assert {r.headers["Accept-Encoding"] for r in own.sk.outside.seen} == {"identity"}


async def test_a_key_no_header_can_carry_is_refused_before_it_is_sent(own: Own):
    for part, value in own.secrets.items():
        for odd in (f"{value}…", f"{value}\r\nX-Other: 1"):
            tried = await own.save(**{part: odd})
            assert (tried.status_code, tried.json()["detail"]) == (
                422,
                f"{own.name}’s key holds a character no key has, such as a line break. Copy it "
                "again.",
            )
            assert odd not in str([r.headers for r in own.sk.outside.seen])
    assert await own.row() is None


async def test_a_kept_key_that_lacks_a_part_says_nothing_and_asks_for_it_again(own: Own):
    """A field n8n adds to a key type later is in no key saved before."""
    await own.saved()
    before = await own.row()
    async with own.sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET sealed = %s",
            (KeyBox("a-test-sealing-secret").seal(json.dumps({"other": "x"})),),
        )

    checked = await own.check()

    assert (checked.status_code, checked.json()["detail"]) == (
        503,
        f"The key kept for {own.name} lacks a part, so it can’t be tested. Add it again.",
    )
    assert await own.row() == before


async def test_a_host_that_now_leads_to_the_platform_is_never_called(own: Own):
    """The name is looked up again as the test connects, through the guard our live checks use."""
    await own.saved()
    host = httpx.URL(own.documented.calls[0].url).host

    async def moved(name: str) -> frozenset[IpAddress]:
        return frozenset({ip_address("172.18.0.4")}) if name == host else await resolve(name)

    network = Network()
    inside: PlatformAddresses = replace(ADDRESSES, resolve=moved)
    vetted = httpx.AsyncClient(transport=VettedTransport(inside, network))
    tested = await platform_keys(own.sk, {}, vetted).check(own.system)

    assert tested == key_tests.TryLater(own.didnt_answer)
    assert network.connected == []


async def test_a_key_kept_from_before_our_test_gets_its_answer_within_a_day(own: Own):
    """PagerDuty keys stood as Not tested, and n8n's test passed a dead Slack, Datadog or Linear
    key. Each changes at the sweep's usual daily test and not before."""
    await own.saved()
    own.gives(refused := own.documented.refused[-1])

    await own.sk.keys.sweep()
    row = await own.row()
    assert row is not None and row["state"] == "working"

    await own.aged(tested=timedelta(days=2), tried=timedelta(days=2))
    await own.sk.keys.sweep()
    row = await own.row()
    assert row is not None
    assert (row["state"], row["state_words"]) == ("not_working", refused.says)


async def test_a_daily_test_that_finds_nothing_out_is_tried_again_in_an_hour_not_each_minute(
    own: Own,
):
    """The key keeps its last real answer, so nothing that uses it waits or stops."""
    await own.saved()
    await own.aged(tested=timedelta(days=2), tried=timedelta(days=2))
    before = await own.row()
    own.answers(404)
    own.sk.outside.seen.clear()

    for _ in range(3):
        await own.sk.keys.sweep()
    assert len(own.sk.outside.seen) == 1
    assert await own.row() == before and before is not None and before["state"] == "working"

    await own.aged(tested=timedelta(days=2), tried=timedelta(minutes=61))
    own.sk.outside.answer = None
    before = await own.row()
    await own.sk.keys.sweep()
    row = await own.row()
    assert row is not None and before is not None and row["tested_at"] > before["tested_at"]


async def test_the_slack_key_from_the_settings_is_tested_where_they_say_slack_is(sk: Lab):
    """The end-to-end stack's practice Slack is at SLACK_API_URL."""
    await sk.keys.adopt()
    await sk.keys.sweep()

    row = await sk.row("slack")
    assert row is not None and row["state"] == "working"
    assert [str(r.url) for r in sk.outside.seen] == ["http://slack/api/auth.test"]


async def time_passes(sk: Lab, by: timedelta) -> None:
    async with sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET tested_at = tested_at - %s,"
            " checked_at = checked_at - %s",
            (by, by),
        )


async def test_a_key_never_tested_is_tried_each_hour_while_the_answer_is_unclear(sk: Lab):
    """Slack's key from Key Vault has no result yet, as nobody saved it here."""

    async def unclear(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    async def after(minutes: int) -> tuple[int, str, str | None]:
        """How often Slack was asked in all, and what its card says."""
        await time_passes(sk, timedelta(minutes=minutes))
        await sk.keys.sweep()
        row = await sk.row("slack")
        assert row is not None
        return len(sk.outside.seen), row["state"], row["state_words"]

    sk.outside.answer = unclear
    await sk.keys.adopt()
    assert await after(0) == (1, "not_tested", None)
    assert await after(1) == (1, "not_tested", None)
    assert await after(58) == (1, "not_tested", None)
    assert await after(1) == (2, "not_tested", None)

    sk.outside.answer = None
    assert await after(59) == (2, "not_tested", None)
    assert await after(1) == (3, "working", DOCUMENTED["slack"].worked)
    assert await after(60) == (3, "working", DOCUMENTED["slack"].worked)


async def test_a_new_key_whose_first_test_never_ended_is_tried_at_the_next_sweep(sk: Lab):
    """The platform stopped after it made the key and before Slack answered."""

    async def stopped(_: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError

    sk.outside.answer = stopped
    await sk.keys.adopt()
    with pytest.raises(asyncio.CancelledError):
        await sk.keys.sweep()
    made = sk.creates()

    sk.outside.answer = None
    await sk.keys.sweep()

    row = await sk.row("slack")
    assert row is not None and row["state"] == "working"
    assert len(sk.outside.seen) == 2
    assert sk.creates() == made, "the key was tried, not made again"
