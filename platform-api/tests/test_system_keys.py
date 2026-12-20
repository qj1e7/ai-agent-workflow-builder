"""Settings, Systems (ADR 0061, section 4, DG9), on a fake n8n that describes credential types as
n8n 2.42.6 did in spike DG-S1: any Admin (ADR 0069) adds or renews a system with no approval,
n8n's test decides, the platform's own addresses are refused before n8n is asked, every key
reaches only its own host, and the sweep keeps System keys and deletes every other."""

import base64
import hashlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from ipaddress import ip_address
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from fastapi import FastAPI

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder.deploys import APPROVED_JIRA, Renewal, SystemPlace
from platform_api.company_certificates import CompanyCertificate
from platform_api.db import Database
from platform_api.orchestration import n8n_credentials
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n_credentials import (
    CANT_TEST_NOW,
    DATABASE_DIDNT_CONNECT,
    PlatformKeys,
    Putting,
    secrets_in,
)
from platform_api.orchestration.people_store import People
from platform_api.orchestration.platform_addresses import (
    NEEDS_HTTPS,
    PRIVATE_ADDRESS,
    IpAddress,
    PlatformAddresses,
)
from platform_api.orchestration.system_catalogue import CATALOGUE, Form
from platform_api.orchestration.system_github import SystemGitHub
from platform_api.orchestration.system_keys import (
    NOT_FOUND,
    OWN_ADDRESS,
    UNTESTED,
    WRITER_TOKEN,
    ApprovedChanges,
    SystemKeys,
)
from platform_api.practice_jira import practice_token
from platform_api.settings import KeySystem, N8nKey, settings_from_env
from platform_api.wiring import SystemsHeld, jira_writer_token
from tests.fake_n8n import FakeN8n
from tests.support import LOCAL_ENV
from tests.test_n8n_access import PLATFORM_PROJECT
from tests.test_n8n_api import api_for

pytestmark = pytest.mark.anyio

NAMES: Mapping[str, str] = {
    "platform-api": "172.18.0.2",
    "n8n": "172.18.0.3",
    "postgres": "172.18.0.4",
    "acme.zendesk.com": "93.184.216.10",
    "acme.atlassian.net": "93.184.216.11",
    "slack.com": "93.184.216.12",
    "api.pagerduty.com": "93.184.216.13",
    "api.datadoghq.eu": "93.184.216.17",
    "api.linear.app": "93.184.216.18",
    "sheets.googleapis.com": "93.184.216.19",
    "gitlab.example.test": "93.184.216.14",
    "db.devnet.example": "10.20.0.8",
    "git.devnet.example": "10.20.0.5",
    "git.inside.example": "10.20.0.7",
    "moved.example.test": "10.20.0.7",
    "mock-gitlab": "93.184.216.21",
    "sneaky.example.test": "172.18.0.4",
    "acme-b.atlassian.net": "93.184.216.15",
    "db.inside.example": "10.20.0.9",
    "db.reserved.example": "240.0.0.5",
    "db.bench.example": "198.18.0.5",
    "db.public.example": "93.184.216.34",
    "ghe.example.test": "93.184.216.16",
    "api.github.com": "140.82.112.5",
    "jira.codesparks.example": "140.82.112.21",
    "jira-b.codesparks.example": "140.82.112.22",
    "jira.unnamed.example": "10.20.0.12",
    "wiki.codesparks.example": "140.82.112.19",
    "wiki-b.codesparks.example": "140.82.112.20",
    "wiki.devnet.example": "10.20.0.10",
    "wiki.unnamed.example": "10.20.0.11",
}
"""What each name resolves to. sneaky.example.test answers with the database's address."""
GIVEN: dict[KeySystem, N8nKey] = {
    "slack": N8nKey("slackApi", {"accessToken": "slack-token-for-tests"}, "http://slack/api"),
    "github": N8nKey(
        "githubApi",
        {"server": "http://github", "accessToken": "github-token-for-tests"},
        "http://github",
    ),
}
ZENDESK = {"subdomain": "acme", "email": "ops@example.test", "apiToken": "zen-token-1234"}


async def resolve(host: str) -> frozenset[IpAddress]:
    try:
        return frozenset({ip_address(host)})
    except ValueError:
        found = NAMES.get(host)
        return frozenset() if found is None else frozenset({ip_address(found)})


ADDRESSES = PlatformAddresses(
    frozenset({"platform-api", "n8n", "postgres"}),
    resolve=resolve,
    private_hosts=frozenset({"db.devnet.example", "git.devnet.example", "wiki.devnet.example"}),
)
"""The platform's own hosts, and the private hosts the team named (PRIVATE_SYSTEM_HOSTS)."""


WORKS: Mapping[str, dict[str, Any]] = {
    "/abilities": {"abilities": ["teams"]},
    "/api/auth.test": {"ok": True, "team": "Acme", "user": "bot"},
    "/api/v1/validate": {"valid": True},
    "/api/v2/validate_keys": {"status": "ok"},
    "/graphql": {"data": {"viewer": {"id": "made-up-id"}}},
    "/rest/api/user/current": {
        "type": "known",
        "username": "wf-reader",
        "userKey": "8a7f808a5c1d2e3f",
        "displayName": "Workflow reader",
    },
    "/rest/api/2/myself": {
        "key": "JIRAUSER10100",
        "name": "wf-reader",
        "displayName": "Workflow reader",
    },
}
"""What each read of our own connection tests answers for a key that works."""


@dataclass
class Outside:
    """The systems the platform tests itself, at the far end of its own calls. Each answers as
    for a key that works, unless a test says otherwise."""

    answer: Callable[[httpx.Request], Awaitable[httpx.Response | None]] | None = None
    """What a test makes of a call, or None to let it work."""
    seen: list[httpx.Request] = field(default_factory=list[httpx.Request])

    async def _answered(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        said = None if self.answer is None else await self.answer(request)
        return said or httpx.Response(200, json=WORKS[request.url.path])

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._answered))


def asked(form: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every field a form asks, with its first way's when the address picks one."""
    return [*form["fields"], *(form["ways"][0]["fields"] if form["ways"] else ())]


@dataclass
class Lab:
    db: Database
    n8n: FakeN8n
    keys: PlatformKeys
    systems: SystemKeys
    client: httpx.AsyncClient
    app: FastAPI
    outside: Outside

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.client.request(method, path, headers={"X-Dev-User": user}, json=body)

    async def put(
        self, system: str, fields: Mapping[str, Any], user: str = "alice"
    ) -> httpx.Response:
        return await self.call(
            user, "PUT", f"/api/v1/settings/systems/{system}", {"fields": dict(fields)}
        )

    async def row(self, system: str) -> dict[str, Any] | None:
        listed = (await self.call("bob", "GET", "/api/v1/settings/systems")).json()
        return next((r for r in listed["added"] if r["system"] == system), None)

    def creates(self) -> list[str]:
        return [c for c in self.n8n.calls if c == "POST /api/v1/credentials"]

    async def history(self) -> list[tuple[str, str]]:
        """Settings history's Systems lines, oldest first, with who made each change."""
        changes = (await self.call("bob", "GET", "/api/v1/settings/history")).json()["changes"]
        return [(c["by"], c["summary"]) for c in reversed(changes) if c["area"] == "systems"]


def system_keys_lab(
    db: Database, people: People, outside: Outside | None = None
) -> tuple[SystemKeys, PlatformKeys, FakeN8n]:
    n8n = FakeN8n()
    api = api_for(n8n)

    async def home() -> str:
        return PLATFORM_PROJECT

    async def pin() -> str:
        return "2.42.6"

    keys = PlatformKeys(
        db,
        api,
        GIVEN,
        KeyBox("a-test-sealing-secret"),
        home,
        outside=(outside or Outside()).client(),
        addresses=ADDRESSES,
    )
    return SystemKeys(db, keys, api, ADDRESSES, people, pin), keys, n8n


@pytest.fixture
async def sk(db: Database) -> AsyncIterator[Lab]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    outside = Outside()
    systems, keys, n8n = system_keys_lab(db, people, outside)
    app = create_app(LOCAL_ENV)
    app.state.people = people
    app.state.system_keys = systems
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Lab(db, n8n, keys, systems, client, app, outside)


async def test_any_operator_adds_a_system_whose_test_passes_and_the_row_names_who(sk: Lab):
    added = await sk.put("zendesk", ZENDESK)

    assert added.status_code == 200, added.text
    assert added.json()["test"] == "passed"
    row = await sk.row("zendesk")
    assert row is not None
    assert (row["address"], row["account"], row["added_by_name"], row["state"]) == (
        "https://acme.zendesk.com",
        "ops@example.test",
        "Alice",
        "working",
    )
    assert "zen-token-1234" not in added.text, "a key is never sent back"
    [key] = [k for k in sk.n8n.credentials.values() if k["type"] == "zendeskApi"]
    assert key["id"].startswith("wab-s-") and len(key["id"]) <= 16
    assert key["projectId"] == PLATFORM_PROJECT
    assert key["data"] == {
        **ZENDESK,
        "allowedHttpRequestDomains": "domains",
        "allowedDomains": "acme.zendesk.com",
    }, "the key may reach only Zendesk's own host"
    assert not [k for k in sk.n8n.credentials if k.startswith("wab-t-")], "the tried key is gone"
    assert await sk.history() == [
        ("alice", "Zendesk was added at https://acme.zendesk.com, as ops@example.test.")
    ]


async def test_the_history_says_where_each_key_pointed_before_a_renewal_and_where_it_points_now(
    sk: Lab,
):
    """The Fable review of DG9, minor 9: a renewal pauses nothing, so the history keeps the old
    and the new address and account, which is how a key now in another account is found."""
    await sk.keys.adopt()
    await sk.keys.sweep()
    await sk.put("zendesk", ZENDESK)
    await sk.put("zendesk", {**ZENDESK, "email": "carol@example.test"}, user="bob")
    await sk.put("slack", {"accessToken": "xoxb-new-1234"}, user="bob")
    await sk.put("pagerduty", {"apiToken": "pd-token-1234"})

    assert await sk.history() == [
        ("deploy", "Slack’s key was added in the platform’s settings."),
        ("deploy", "GitHub’s key was added in the platform’s settings."),
        ("alice", "Zendesk was added at https://acme.zendesk.com, as ops@example.test."),
        (
            "bob",
            "Zendesk’s key was renewed. Before: https://acme.zendesk.com, as ops@example.test."
            " Now: https://acme.zendesk.com, as carol@example.test.",
        ),
        ("bob", "Slack’s key was renewed. Before: http://slack/api. Now: https://slack.com/api."),
        ("alice", "PagerDuty was added at https://api.pagerduty.com."),
    ]


class LiveUse:
    """One live workflow uses Zendesk, deployed at this address and account."""

    def __init__(self, address: str, account: str) -> None:
        self.at = (address, account)
        self.names = ["Ticket summary"]

    async def using(self, said: str) -> list[str]:
        return self.names if said == "Zendesk" else []

    async def would_pause(
        self, said: str, address: str | None, account: str | None, gives: frozenset[str] | None
    ) -> list[str]:
        return [] if said != "Zendesk" or (address, account) == self.at else self.names


async def test_a_key_that_would_pause_a_live_workflow_is_saved_only_after_a_yes_to_that(sk: Lab):
    path = "/api/v1/settings/systems/zendesk"
    uses = LiveUse("https://acme.zendesk.com", "ops@example.test")
    sk.systems._uses = uses  # pyright: ignore[reportPrivateUsage]

    async def put(email: str, yes: str | None = None) -> dict[str, Any]:
        fields = {**ZENDESK, "email": email}
        answer = await sk.call("alice", "PUT", path, {"fields": fields, "yes": yes})
        assert answer.status_code == 200, answer.text
        return answer.json()

    form = (await sk.call("alice", "GET", f"{path}/form")).json()
    assert form["used_by"] == ["Ticket summary"]
    slack = (await sk.call("alice", "GET", "/api/v1/settings/systems/slack/form")).json()
    assert slack["used_by"] == []

    assert (await put("ops@example.test"))["moves"] is None, "the same place pauses nothing"
    assert (await put("ops@example.test"))["moves"] is None, "nor does a new key for it"
    was, held, history = await sk.row("zendesk"), dict(sk.n8n.credentials), await sk.history()

    asks = await put("new@example.test")
    assert (asks["system"], asks["test"]) == (None, None)
    assert asks["moves"]["pauses"] == ["Ticket summary"]
    assert asks["moves"]["account"] == "new@example.test"
    assert asks["moves"]["was_account"] == "ops@example.test"
    again = await put("another@example.test", asks["yes"])
    assert again["moves"] is not None, "a yes to one account is no yes to another"
    uses.names = ["Ticket summary", "Went live meanwhile"]
    assert (await put("new@example.test", asks["yes"]))["moves"]["pauses"] == uses.names
    uses.names = ["Ticket summary"]
    assert await sk.row("zendesk") == was
    assert sk.n8n.credentials == held and await sk.history() == history

    assert (await put("new@example.test", asks["yes"]))["system"]["account"] == "new@example.test"


async def test_the_systems_port_names_each_renewed_key_with_who_renewed_it_last_and_when(
    sk: Lab,
):
    """ADR 0061, section 4, as the lead kept it on 4 Dec: a renewal pauses nothing, so the deploy
    card, the workflow and the run log say who renewed the key and when, from this."""
    await sk.keys.adopt()
    await sk.keys.sweep()
    await sk.put("zendesk", ZENDESK)
    held = SystemsHeld(sk.systems, {})
    assert await held.renewals() == {}, "an add is no renewal, nor is a key the settings gave"

    await sk.put("zendesk", {**ZENDESK, "apiToken": "zen-token-5678"}, user="bob")
    await sk.put("slack", {"accessToken": "xoxb-new-1234"}, user="bob")
    await sk.put("zendesk", {**ZENDESK, "apiToken": "zen-token-9012"}, user="alice")

    rows = {
        r["system"]: r
        for r in (await sk.call("carol", "GET", "/api/v1/settings/systems")).json()["added"]
    }
    assert await held.renewals() == {
        "Zendesk": Renewal("Alice", datetime.fromisoformat(rows["zendesk"]["updated_at"])),
        "Slack": Renewal("Bob", datetime.fromisoformat(rows["slack"]["updated_at"])),
    }


async def test_the_systems_port_names_who_last_saved_each_key(sk: Lab):
    """The final review of the deploy gate, minor 2: whoever last saved a system's key is a
    party to its Deploy to live again. A key the settings gave has nobody."""
    await sk.keys.adopt()
    await sk.keys.sweep()
    held = SystemsHeld(sk.systems, {})
    assert await held.key_savers() == {}

    await sk.put("zendesk", ZENDESK)
    assert await held.key_savers() == {"Zendesk": "alice"}
    await sk.put("zendesk", {**ZENDESK, "apiToken": "zen-token-5678"}, user="bob")
    assert await held.key_savers() == {"Zendesk": "bob"}


async def test_the_systems_port_says_github_has_no_key_only_while_none_is_added(sk: Lab):
    held = SystemsHeld(sk.systems, {})
    assert await held.without_key() == {"GitHub"}
    await sk.put("github", {"server": "https://api.github.com", "accessToken": "gh" + "-made-up"})
    assert await held.without_key() == frozenset(), "its key may name no account"


async def test_the_systems_port_names_each_key_only_the_platform_s_settings_hold(sk: Lab):
    """Nothing notes a new one of those. A System key is noted, the settings' own by the sweep and
    an Operator's by the save. GitHub with no key is read with none."""
    places = {
        said: SystemPlace(said, "https://a.example.test", None)
        for said in (APPROVED_JIRA, "Jira", "Confluence", "GitHub")
    }
    unnoted = frozenset({APPROVED_JIRA, "Confluence"})
    given: dict[KeySystem, N8nKey] = {
        "jira": N8nKey(
            "jiraSoftwareServerPatApi",
            {"domain": "https://acme.atlassian.net", "personalAccessToken": "a-test-token"},
            "https://acme.atlassian.net",
        )
    }

    bare = platform_keys(sk, {})
    await bare.adopt()
    assert await SystemsHeld(wired(sk, bare), places).settings_only() == unnoted | {"Jira"}

    keyed = platform_keys(sk, given)
    await keyed.adopt()
    assert await SystemsHeld(wired(sk, keyed), places).settings_only() == unnoted


async def test_a_jira_key_an_operator_saved_is_not_one_only_the_settings_hold(sk: Lab):
    places = {"Jira": SystemPlace("Jira", "https://a.example.test", None)}
    held = SystemsHeld(sk.systems, places)
    assert await held.settings_only() == {"Jira"}
    saved = await sk.put(
        "jira",
        {"domain": "https://acme.atlassian.net", "email": "a@example.test", "apiToken": "t-1"},
    )
    assert saved.status_code == 200, saved.text
    assert await held.settings_only() == frozenset()


async def test_a_renewal_by_someone_else_never_hides_who_chose_the_place(sk: Lab):
    """ADR 0070, section 2: everyone who saved the key since its place last changed counts as
    connecting the system. Only a new address or account starts the list again."""
    await sk.keys.adopt()
    await sk.keys.sweep()
    held = SystemsHeld(sk.systems, {})
    assert await held.connectors() == {}

    await sk.put("zendesk", ZENDESK)
    assert await held.connectors() == {"Zendesk": {"alice"}}
    for token in ("zen-token-5678", "zen-token-9012"):
        await sk.put("zendesk", {**ZENDESK, "apiToken": token}, user="bob")
    assert await held.connectors() == {"Zendesk": {"alice", "bob"}}
    assert await held.key_savers() == {"Zendesk": "bob"}

    moved = {**ZENDESK, "email": "bob@example.test"}
    await sk.put("zendesk", moved, user="bob")
    assert await held.connectors() == {"Zendesk": {"bob"}}
    await sk.put("zendesk", {**moved, "apiToken": "zen-token-3456"})
    assert await held.connectors() == {"Zendesk": {"alice", "bob"}}, "bob moved it, alice renewed"


async def test_a_key_saved_before_the_connector_was_kept_names_who_added_it(sk: Lab):
    await sk.keys.adopt()
    await sk.keys.sweep()
    await sk.put("zendesk", ZENDESK)
    async with sk.db.transaction("orchestration") as uow:
        await uow.conn.execute("UPDATE orchestration.system_keys SET connected_by = NULL")
    await sk.put("zendesk", {**ZENDESK, "apiToken": "zen-token-5678"}, user="bob")
    assert await SystemsHeld(sk.systems, {}).connectors() == {"Zendesk": {"alice", "bob"}}


async def test_a_key_n8n_s_test_fails_saves_nothing_and_says_n8n_s_reason(sk: Lab):
    def answer(data: dict[str, Any]) -> tuple[str, str]:
        if data.get("apiToken") == "wrong-token":
            return "Error", "Authorization failed - please check your credentials"
        return "OK", "Connection successful!"

    sk.n8n.test_answer = answer

    failed = await sk.put("zendesk", {**ZENDESK, "apiToken": "wrong-token"})

    assert failed.status_code == 422, failed.text
    assert failed.json()["detail"] == (
        "Zendesk didn’t accept it. n8n said: Authorization failed - please check your credentials"
    )
    assert await sk.row("zendesk") is None
    assert sk.n8n.credentials == {}, "nothing is left in n8n"


@pytest.mark.parametrize(
    "trouble",
    [500, ("Error", "Expression timed out after 5000ms"), ("Error", "getaddrinfo EAI_AGAIN x")],
    ids=["http-500", "expression-timed-out", "eai-again"],
)
async def test_n8n_s_own_trouble_is_try_again_and_saves_nothing(
    sk: Lab, trouble: int | tuple[str, str]
):
    sk.n8n.test_answer = lambda _: trouble

    tried = await sk.put("zendesk", ZENDESK)

    assert (tried.status_code, tried.json()["detail"]) == (503, CANT_TEST_NOW)
    assert await sk.row("zendesk") is None and sk.n8n.credentials == {}


@pytest.mark.parametrize(
    ("code", "words"),
    [
        ("UNABLE_TO_VERIFY_LEAF_SIGNATURE", "a certificate the platform doesn’t trust"),
        ("ERR_TLS_CERT_ALTNAME_INVALID", "a certificate the platform doesn’t trust"),
        ("CERT_HAS_EXPIRED", "has ended"),
    ],
)
async def test_a_certificate_n8n_refuses_says_nothing_of_the_key(sk: Lab, code: str, words: str):
    """A certificate that runs out must not turn a key that works into one that is Not working."""
    await sk.put("zendesk", ZENDESK)
    sk.n8n.test_answer = lambda _: ("Error", code)

    tried = await sk.put("zendesk", {**ZENDESK, "apiToken": "another-token"})
    await sk.call("alice", "POST", "/api/v1/settings/systems/zendesk/check")

    assert tried.status_code == 503
    assert words in tried.json()["detail"]
    row = await sk.row("zendesk")
    assert row is not None and row["state"] == "working"


async def test_an_operator_who_is_no_admin_only_reads(sk: Lab):
    refused = await sk.put("zendesk", ZENDESK, user="carol")
    listed = await sk.call("carol", "GET", "/api/v1/settings/systems")

    assert refused.status_code == 403, refused.text
    assert listed.status_code == 200 and listed.json()["you_can_change"] is False
    assert sk.n8n.credentials == {}


@pytest.mark.parametrize(
    ("server", "says"),
    [
        ("http://postgres:5432", OWN_ADDRESS),
        ("http://169.254.169.254", OWN_ADDRESS),
        ("http://localhost:8080", OWN_ADDRESS),
        ("http://sneaky.example.test", NOT_FOUND.format(host="sneaky.example.test")),
        ("https://nowhere.example.test", NOT_FOUND.format(host="nowhere.example.test")),
    ],
    ids=["database", "metadata", "loopback", "resolves-to-the-database", "resolves-to-nothing"],
)
async def test_an_address_of_the_platform_s_own_is_refused_before_n8n_is_asked(
    sk: Lab, server: str, says: str
):
    refused = await sk.put("gitlab", {"server": server, "accessToken": "glpat-1234"})

    assert (refused.status_code, refused.json()["detail"]) == (422, says)
    assert sk.creates() == [], "n8n was never asked to test it"


@pytest.mark.parametrize(
    "host",
    ["git.inside.example", "10.20.0.7", "[fd00::7]", "[::ffff:10.20.0.7]"],
    ids=["by-name", "ipv4", "ipv6", "mapped"],
)
async def test_a_system_on_a_private_address_no_setting_names_is_refused_before_n8n_is_asked(
    sk: Lab, host: str
):
    """Our own calls send a key to a typed address too, so the rule n8n holds its calls to holds
    for every system."""
    refused = await sk.put("gitlab", {"server": f"https://{host}", "accessToken": "glpat-1234"})

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == PRIVATE_ADDRESS.format(host=host.strip("[]"))
    assert sk.creates() == [], "n8n was never asked"


async def test_a_devnet_system_the_setting_names_is_added(sk: Lab):
    added = await sk.put(
        "gitlab", {"server": "https://git.devnet.example", "accessToken": "glpat-1234"}
    )

    assert added.status_code == 200, added.text
    row = await sk.row("gitlab")
    assert row is not None and row["address"] == "https://git.devnet.example"


async def test_a_key_goes_over_plain_http_only_to_a_test_stack_s_own_service(sk: Lab):
    """ADR 0078, section 1."""

    async def typed(server: str) -> tuple[int, str | None]:
        answer = await sk.put("gitlab", {"server": server, "accessToken": "glpat-1234"})
        return answer.status_code, answer.json().get("detail")

    assert await typed("http://mock-gitlab:8080") == (422, NEEDS_HTTPS)
    assert await typed("http://gitlab.example.test") == (422, NEEDS_HTTPS)
    assert sk.creates() == [], "n8n was never asked"

    wired(sk, sk.keys, replace(ADDRESSES, test_environment=True))
    assert await typed("http://gitlab.example.test") == (422, NEEDS_HTTPS)
    assert await typed("http://mock-gitlab:8080") == (200, None)


@pytest.mark.parametrize("typed", ["?", "?site=1", "#", "#top"])
async def test_an_address_with_a_query_or_a_fragment_is_refused(sk: Lab, typed: str):
    """Our tests add their path to the address, and a ? or a # would swallow it."""
    refused = await sk.put(
        "datadog",
        {"url": f"https://api.datadoghq.eu/x{typed}", "apiKey": "k-1", "appKey": "k-2"},
    )

    assert refused.status_code == 422, refused.text
    assert "has a ? or a # in it" in refused.json()["detail"]
    assert sk.outside.seen == [] and sk.creates() == []


@pytest.mark.parametrize("kept", ["https://moved.example.test", "http://gitlab.example.test"])
async def test_a_system_saved_before_at_an_address_now_refused_says_what_to_do(sk: Lab, kept: str):
    """A name that went private since the save, or a key saved over plain http before the rule.
    Its next daily test says it on Settings, Systems, and neither n8n nor we send the key."""
    await sk.put("gitlab", {"server": "https://gitlab.example.test", "accessToken": "glpat-1234"})
    async with sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET address = %s,"
            " tested_at = tested_at - interval '2 days',"
            " checked_at = checked_at - interval '2 days'",
            (kept,),
        )
    sk.n8n.calls.clear()

    await sk.keys.sweep()

    row = await sk.row("gitlab")
    assert row is not None
    says = NEEDS_HTTPS
    if kept.startswith("https"):
        says = PRIVATE_ADDRESS.format(host="moved.example.test")
    assert (row["state"], row["state_words"]) == ("not_working", says)
    assert not [c for c in sk.n8n.calls if c.endswith("/test")]


async def test_a_key_at_the_private_address_the_settings_give_is_still_tested(sk: Lab):
    """The end-to-end stack's mock GitHub, whose key an Admin renews at the same address."""
    inside = replace(ADDRESSES, resolve=lambda _: _private())
    keys = platform_keys(sk, GIVEN, addresses=inside)
    await keys.adopt()
    await keys.sweep()
    wired(sk, keys, inside)
    renewed = await sk.put("github", {"server": "http://github", "accessToken": "renewed-1234"})
    assert renewed.status_code == 200, renewed.text

    checked = await sk.call("alice", "POST", "/api/v1/settings/systems/github/check")

    assert checked.status_code == 200, checked.text
    row = await sk.row("github")
    assert row is not None and row["state"] == "working"


async def _private() -> frozenset[IpAddress]:
    return frozenset({ip_address("10.20.0.6")})


async def test_a_renewal_keeps_the_key_s_id_and_makes_it_anew(sk: Lab):
    await sk.put("zendesk", ZENDESK)
    [first] = list(sk.n8n.credentials.values())

    renewed = await sk.put("zendesk", {**ZENDESK, "apiToken": "zen-token-5678"}, user="bob")

    assert renewed.status_code == 200, renewed.text
    [again] = list(sk.n8n.credentials.values())
    assert again["id"] == first["id"], "every workflow that names it keeps working"
    assert again["createdAt"] != first["createdAt"], "made anew, never changed in place"
    assert again["data"]["apiToken"] == "zen-token-5678"
    row = await sk.row("zendesk")
    assert row is not None
    assert (row["added_by_name"], row["updated_by_name"], row["address"]) == (
        "Alice",
        "Bob",
        "https://acme.zendesk.com",
    )


async def test_sign_in_systems_need_setup_and_draw_no_form(sk: Lab):
    form = await sk.call("alice", "GET", "/api/v1/settings/systems/salesforce/form")
    put = await sk.put("salesforce", {})
    listed = (await sk.call("alice", "GET", "/api/v1/settings/systems")).json()

    why = "Signing in to Salesforce needs an app the platform doesn’t have yet."
    assert (form.status_code, form.json()["detail"]) == (409, why)
    assert (put.status_code, put.json()["detail"]) == (422, why)
    needs = {o["system"]: o["needs_setup"] for o in listed["offered"] if o["needs_setup"]}
    assert set(needs) == {"outlook", "salesforce"}
    assert [o["system"] for o in listed["offered"]] == list(CATALOGUE), "in the sketch's order"


async def test_a_system_whose_test_n8n_lost_is_kept_only_when_asked_and_never_said_to_work(
    sk: Lab,
):
    """An upgrade of n8n can drop a test the platform counts on. Such a key is kept only once the
    Admin says so, as testing a key also saves it (F13)."""
    sk.n8n.test_answer = lambda _: ("Error", "No testing function found for this credential.")

    asked = await sk.put("zendesk", ZENDESK)

    assert (asked.status_code, asked.json()["detail"]) == (409, UNTESTED)
    assert await sk.row("zendesk") is None

    added = await sk.call(
        "alice",
        "PUT",
        "/api/v1/settings/systems/zendesk",
        {"fields": ZENDESK, "keep_untested": True},
    )

    assert added.status_code == 200, added.text
    assert added.json()["test"] == "not_available"
    assert added.json()["system"]["state"] == "not_tested"


async def test_the_form_is_drawn_from_n8n_with_every_field_it_shows_with_no_default_required(
    sk: Lab,
):
    async def form(system: str) -> dict[str, dict[str, Any]]:
        drawn = await sk.call("bob", "GET", f"/api/v1/settings/systems/{system}/form")
        assert drawn.status_code == 200, drawn.text
        return {f["name"]: f for f in asked(drawn.json())}

    jira, slack, postgres, github = (
        await form("jira"),
        await form("slack"),
        await form("postgres"),
        await form("github"),
    )

    assert {n: (f["kind"], f["required"]) for n, f in jira.items()} == {
        "email": ("text", True),
        "apiToken": ("secret", True),
        "domain": ("text", True),
    }
    assert (slack["accessToken"]["required"], slack["signatureSecret"]["required"]) == (True, False)
    assert set(postgres) == {
        "host",
        "database",
        "user",
        "password",
        "maxConnections",
        "ssl",
        "port",
    }
    assert postgres["ssl"]["kind"] == "choice" and postgres["ssl"]["shown_when"] == []
    assert (postgres["host"]["required"], postgres["host"]["default"]) == (True, None), (
        "n8n's localhost is the platform's own machine, never the team's database"
    )
    assert (github["server"]["required"], github["server"]["default"]) == (
        False,
        "https://api.github.com",
    )
    assert github["user"]["required"] is False, (
        "n8n's GitHub key signs in with its token alone, and a key set up from the environment "
        "names no user, so a renewal need not name one (I17)"
    )


async def test_github_s_server_field_says_github_as_the_product_writes_it(sk: Lab):
    """Walk 4, minor 9: n8n labels the field "Github Server"."""
    drawn = (await sk.call("alice", "GET", "/api/v1/settings/systems/github/form")).json()
    refused = await sk.put("github", {"server": "ftp://x", "user": "c", "accessToken": "ghp-1"})

    assert [f["label"] for f in drawn["fields"]] == ["GitHub server", "User", "Access Token"]
    assert refused.json()["detail"] == "GitHub server isn’t a web address n8n can use."


async def test_an_address_typed_with_no_scheme_is_kept_as_n8n_reads_it(sk: Lab):
    fields = {"domain": "acme.atlassian.net", "email": "bot@example.test", "apiToken": "jt-1234"}

    added = await sk.put("jira", fields)

    assert added.status_code == 200, added.text
    [key] = list(sk.n8n.credentials.values())
    assert (key["data"]["domain"], key["data"]["allowedDomains"]) == (
        "https://acme.atlassian.net",
        "acme.atlassian.net",
    )
    assert added.json()["system"]["address"] == "https://acme.atlassian.net"


async def test_a_required_field_left_empty_or_one_n8n_doesn_t_name_is_refused(sk: Lab):
    empty = await sk.put("jira", {"domain": "acme.atlassian.net", "apiToken": "jira-token-1"})
    unknown = await sk.put("slack", {"accessToken": "xoxb-1", "allowedDomains": "*"})

    assert (empty.status_code, empty.json()["detail"]) == (422, "Fill in Email first.")
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == "The form for Slack doesn’t ask for a field you sent."


async def test_a_subdomain_holds_one_label_so_the_key_can_t_be_sent_elsewhere(sk: Lab):
    refused = await sk.put("zendesk", {**ZENDESK, "subdomain": "x@evil.example/"})

    assert refused.status_code == 422, refused.text
    assert sk.creates() == []


async def test_a_postgres_key_with_no_host_is_refused_rather_than_point_at_localhost(sk: Lab):
    refused = await sk.put("postgres", {"database": "support", "user": "wf", "password": "pw-1"})

    assert (refused.status_code, refused.json()["detail"]) == (422, "Fill in Host first.")
    assert sk.creates() == []


async def test_a_postgres_key_holds_the_address_the_platform_checked(sk: Lab):
    fields = {
        "host": "db.devnet.example",
        "database": "support",
        "user": "wf",
        "password": "pw-1234",
        "port": 5432,
    }

    added = await sk.put("postgres", fields)

    assert added.status_code == 200, added.text
    row = await sk.row("postgres")
    assert row is not None
    assert (row["address"], row["account"]) == ("postgres://db.devnet.example:5432/support", "wf")
    [key] = list(sk.n8n.credentials.values())
    assert key["data"]["host"] == "10.20.0.8", "n8n doesn't look the name up again"
    assert key["data"]["allowUnauthorizedCerts"] is False and key["data"]["sshTunnel"] is False


async def test_the_seed_keeps_today_s_credential_ids_and_the_sweep_limits_their_hosts(sk: Lab):
    await sk.keys.adopt()

    await sk.keys.sweep()

    assert {k: c["type"] for k, c in sk.n8n.credentials.items()} == {
        "wab-github-read": "githubApi",
        "wab-slack-send": "slackApi",
    }
    assert sk.n8n.credentials["wab-slack-send"]["data"]["allowedDomains"] == "slack.com"
    assert sk.n8n.credentials["wab-github-read"]["data"]["allowedDomains"] == "github"
    places = await sk.systems.places()
    assert places == {"GitHub": ("http://github", None), "Slack": ("http://slack/api", None)}
    listed = (await sk.call("bob", "GET", "/api/v1/settings/systems")).json()
    assert {r["system"]: r["from_settings"] for r in listed["added"]} == {
        "github": True,
        "slack": True,
    }


async def test_an_operator_s_renewal_of_a_seeded_key_takes_its_place(sk: Lab):
    await sk.keys.adopt()
    await sk.keys.sweep()

    renewed = await sk.put("slack", {"accessToken": "xoxb-new-1234"})
    await sk.keys.adopt()
    await sk.keys.sweep()

    assert renewed.status_code == 200, renewed.text
    assert sk.n8n.credentials["wab-slack-send"]["data"]["accessToken"] == "xoxb-new-1234"
    row = await sk.row("slack")
    assert row is not None
    assert (row["from_settings"], row["address"]) == (False, "https://slack.com/api")


async def test_the_sweep_keeps_a_system_key_and_deletes_a_stranger(sk: Lab):
    await sk.put("zendesk", ZENDESK)
    [ours] = list(sk.n8n.credentials)
    stranger = sk.n8n.add_credential(PLATFORM_PROJECT, "zendeskApi")

    removed = await sk.keys.sweep()

    assert [r.id for r in removed] == [stranger]
    assert ours in sk.n8n.credentials


async def test_a_system_key_changed_in_n8n_is_made_again_from_what_the_platform_kept(sk: Lab):
    await sk.put("zendesk", ZENDESK)
    [ours] = list(sk.n8n.credentials)
    sk.n8n.edit_credential(ours, allowedDomains="*")

    removed = await sk.keys.sweep()

    assert [(r.id, r.changed) for r in removed] == [(ours, True)]
    assert sk.n8n.credentials[ours]["data"]["allowedDomains"] == "acme.zendesk.com"
    assert sk.n8n.credentials[ours]["data"]["apiToken"] == "zen-token-1234"


async def test_check_now_keeps_what_n8n_s_test_says(sk: Lab):
    await sk.put("zendesk", ZENDESK)
    [ours] = list(sk.n8n.credentials)
    sk.n8n.credential_tests[ours] = ("Error", "Forbidden")

    checked = await sk.call("alice", "POST", "/api/v1/settings/systems/zendesk/check")

    assert checked.status_code == 200, checked.text
    assert (checked.json()["state"], checked.json()["state_words"]) == (
        "not_working",
        "Zendesk didn’t accept it. n8n said: Forbidden",
    )


async def test_reads_and_changes_say_only_what_the_checker_lets_run(sk: Lab):
    await sk.keys.adopt()
    await sk.put("zendesk", ZENDESK)

    rows = {
        r["system"]: r
        for r in (await sk.call("carol", "GET", "/api/v1/settings/systems")).json()["added"]
    }

    assert (rows["github"]["reads"], rows["github"]["changes"]) == (["Reads GitHub"], [])
    assert (rows["slack"]["reads"], rows["slack"]["changes"]) == ([], ["Posts a message in Slack"])
    assert (rows["zendesk"]["reads"], rows["zendesk"]["changes"]) == ([], []), "not classed yet"


async def test_the_key_is_kept_sealed(sk: Lab):
    await sk.put("zendesk", ZENDESK)

    async with sk.db.connection("orchestration") as conn:
        row = await (
            await conn.execute(
                "SELECT sealed FROM orchestration.system_keys WHERE system = 'zendesk'"
            )
        ).fetchone()

    assert row is not None and "zen-token-1234" not in row["sealed"]
    opened = KeyBox("a-test-sealing-secret").open(row["sealed"])
    assert opened is not None and json.loads(opened)["apiToken"] == "zen-token-1234"


@dataclass
class Connections:
    """The platform's own connection checks, which Home's Needs you reads."""

    checked: list[str]

    async def check_now(self, id: str) -> None:
        self.checked.append(id)


def connections_of(sk: Lab) -> Connections:
    connections = Connections([])
    sk.app.state.connections = connections
    return connections


async def test_check_now_on_a_system_checks_the_connection_of_the_same_name_too(sk: Lab):
    """Home's Needs you reads the platform's own connection checks. Check now on Systems runs
    that check too, once the key check found the system added, so the two never disagree for
    long about Jira or GitHub."""
    await sk.keys.adopt()
    await sk.keys.sweep()
    connections = connections_of(sk)

    answer = await sk.call("alice", "POST", "/api/v1/settings/systems/github/check")

    assert answer.status_code == 200, answer.text
    assert connections.checked == ["github"]


async def test_check_now_is_an_admin_s_and_an_operator_calls_out_nowhere(sk: Lab):
    """The lead's security review of DG9: a check makes the platform call out to the system, so
    it is gated as adding, updating and fixing are."""
    await sk.keys.adopt()
    await sk.keys.sweep()
    connections = connections_of(sk)
    sk.n8n.calls.clear()

    refused = await sk.call("carol", "POST", "/api/v1/settings/systems/github/check")

    assert refused.status_code == 403, refused.text
    assert connections.checked == []
    assert not [c for c in sk.n8n.calls if c.endswith("/test")], "n8n tested nothing"


SETTINGS_JIRA = N8nKey(
    "jiraSoftwareCloudApi",
    {"domain": "https://acme.atlassian.net", "email": "bot@a", "apiToken": "settings-jira-token"},
    "https://acme.atlassian.net",
)
JIRA_PLACE = ("https://acme.atlassian.net", "bot@a")


def wired(
    sk: Lab,
    keys: PlatformKeys,
    addresses: PlatformAddresses = ADDRESSES,
    approved_changes: ApprovedChanges | None = None,
    jira_writer_token: str | None = None,
    company_certificates: tuple[CompanyCertificate, ...] = (),
) -> SystemKeys:
    """Settings, Systems as wiring builds it, over these keys."""

    async def pin() -> str:
        return "2.42.6"

    systems = SystemKeys(
        sk.db,
        keys,
        api_for(sk.n8n),
        addresses,
        People(sk.db),
        pin,
        approved_changes=approved_changes,
        jira_writer_token=jira_writer_token,
        company_certificates=company_certificates,
    )
    sk.app.state.system_keys = systems
    return systems


def platform_keys(
    sk: Lab,
    given: Mapping[KeySystem, N8nKey],
    outside: httpx.AsyncClient | None = None,
    addresses: PlatformAddresses = ADDRESSES,
) -> PlatformKeys:
    """platform-api's keys after a restart, with what the settings give then."""

    async def home() -> str:
        return PLATFORM_PROJECT

    return PlatformKeys(
        sk.db,
        api_for(sk.n8n),
        given,
        KeyBox("a-test-sealing-secret"),
        home,
        outside=outside or sk.outside.client(),
        addresses=addresses,
    )


async def test_github_is_added_on_systems_and_the_next_read_goes_to_the_operator_s_place(sk: Lab):
    """DG13 lifts DG9's refusal (the Fable review of DG9, M1): our Read block and the agents read
    GitHub with GitHub's System key, so an Operator adds GitHub like any system, and from the next
    read on, it reads at the Operator's address, as the Operator's key, through the vetted
    client."""
    await sk.keys.adopt()
    await sk.keys.sweep()
    wired(sk, sk.keys)
    settings_reads, operator_reads = GitHubCalls(), GitHubCalls()
    github = SystemGitHub(sk.keys, settings_reads.client(), operator_reads.client())
    await github.releases("langchain-ai/langgraph")

    form = await sk.call("alice", "GET", "/api/v1/settings/systems/github/form")
    put = await sk.put(
        "github", {"server": "ghe.example.test/api/v3", "user": "carol", "accessToken": "ghp-9876"}
    )
    offered = (await sk.call("alice", "GET", "/api/v1/settings/systems")).json()["offered"]
    await github.releases("langchain-ai/langgraph")

    assert (form.status_code, put.status_code) == (200, 200), put.text
    assert next(o for o in offered if o["system"] == "github")["needs_setup"] is None
    assert settings_reads.seen == [
        ("http://github/repos/langchain-ai/langgraph/releases", "Bearer github-token-for-tests")
    ]
    assert operator_reads.seen == [
        (
            "https://ghe.example.test/api/v3/repos/langchain-ai/langgraph/releases",
            "Bearer " + "ghp-9876",
        )
    ]
    assert (await sk.systems.places())["GitHub"] == ("https://ghe.example.test/api/v3", "carol")


async def test_a_github_key_renewed_with_no_user_keeps_github_s_account(sk: Lab):
    """A key set up from the environment names no user. Renewing its token on Settings, also with
    no user, keeps GitHub's address and account, so no workflow that reads GitHub goes off as
    moved (I17)."""
    await sk.keys.adopt()
    await sk.keys.sweep()
    put = await sk.put("github", {"server": "ghe.example.test/api/v3", "accessToken": "ghp-9876"})

    assert put.status_code == 200, put.text
    assert (await sk.systems.places())["GitHub"] == ("https://ghe.example.test/api/v3", None)


@dataclass
class GitHubCalls:
    seen: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])

    def client(self) -> httpx.AsyncClient:
        def answer(request: httpx.Request) -> httpx.Response:
            url = str(request.url.copy_with(query=None))
            self.seen.append((url, request.headers.get("authorization")))
            return httpx.Response(200, json=[])

        return httpx.AsyncClient(transport=httpx.MockTransport(answer))


async def test_jira_and_github_say_their_key_reads_for_anyone_who_builds_a_workflow(sk: Lab):
    """DG13: our blocks read with Jira's and GitHub's System key, so each is added and renewed
    like any system, and its card and form say, before anyone gives a key, that workflows read
    whatever the key can read (the lead's security review of DG13, the confused deputy)."""
    keys = platform_keys(sk, {**GIVEN, "jira": SETTINGS_JIRA})
    await keys.adopt()
    await keys.sweep()
    wired(sk, keys)
    await sk.put("zendesk", ZENDESK)

    renewed = await sk.put(
        "jira", {"domain": "acme-b.atlassian.net", "email": "c@b", "apiToken": "jt-1234"}
    )
    listed = (await sk.call("bob", "GET", "/api/v1/settings/systems")).json()["added"]
    forms = {
        system: (await sk.call("alice", "GET", f"/api/v1/settings/systems/{system}/form")).json()
        for system in ("jira", "github", "zendesk")
    }

    assert renewed.status_code == 200, renewed.text
    said = (
        "Workflows read whatever this key can read, for anyone who builds them. Use a key that "
        "sees only what the team should read."
    )
    assert {r["system"]: r["notes"] for r in listed} == {
        "jira": [said],
        "github": [said],
        "slack": [],
        "zendesk": [],
    }
    assert [way["notes"] for way in forms["jira"]["ways"] if way["at"]] == [[said]] * 3
    assert {system: form["notes"] for system, form in forms.items()} == {
        "jira": [],
        "github": [said],
        "zendesk": [],
    }
    assert all("set_in_settings" not in r for r in listed)


async def test_an_operator_s_jira_key_stays_at_restart_and_its_place_is_the_one_held(sk: Lab):
    """DG13: the settings' Jira key seeds Jira's System key, and an Operator's key replaces it for
    good. A restart, its seed and its key sweep keep the Operator's, and the Systems port names
    the place n8n's key reaches."""
    given: dict[KeySystem, N8nKey] = {**GIVEN, "jira": SETTINGS_JIRA}
    first = platform_keys(sk, given)
    await first.adopt()
    await first.sweep()
    renewed = {"domain": "acme-b.atlassian.net", "email": "carol@b", "apiToken": "operator-jira"}
    assert (await sk.put("jira", renewed)).status_code == 200

    restarted = platform_keys(sk, given)
    await restarted.adopt()
    await restarted.sweep()
    systems = wired(sk, restarted)

    key = sk.n8n.credentials["wab-jira-read"]
    assert (key["data"]["apiToken"], key["data"]["allowedDomains"]) == (
        "operator-jira",
        "acme-b.atlassian.net",
    )
    assert (await systems.places())["Jira"] == ("https://acme-b.atlassian.net", "carol@b")
    in_use = await restarted.in_use("jira")
    assert in_use is not None and not in_use.from_settings
    assert (in_use.address, in_use.account) == ("https://acme-b.atlassian.net", "carol@b")
    row = await sk.row("jira")
    assert row is not None and row["from_settings"] is False


WRITER = "-".join(("writer", "token", "for", "tests"))
"""The token of the Jira account that makes approved changes, built at run time."""


async def test_a_jira_key_with_the_writer_s_token_is_refused_and_the_token_never_said(sk: Lab):
    """The Fable review of walk 4's fixes, minor 2: the settings refuse N8N_KEY_JIRA_TOKEN equal
    to JIRA_API_TOKEN, as every Jira block in n8n can use n8n's key, so an Operator's Jira key
    with the writer's token is refused too, before n8n is asked."""
    await sk.keys.adopt()
    await sk.keys.sweep()
    wired(sk, sk.keys, jira_writer_token=WRITER)
    fields = {"domain": "acme.atlassian.net", "email": "bot@example.test"}

    refused = await sk.put("jira", {**fields, "apiToken": WRITER})
    reader = await sk.put("jira", {**fields, "apiToken": "reader-token-1234"})

    assert (refused.status_code, refused.json()["detail"]) == (422, WRITER_TOKEN)
    assert WRITER not in refused.text
    assert WRITER not in str(sk.n8n.credentials), "n8n was never asked to try it"
    assert reader.status_code == 200, reader.text


@pytest.mark.parametrize(
    ("env", "writer"),
    [
        pytest.param(LOCAL_ENV, practice_token(LOCAL_ENV["CALLBACK_SIGNING_KEY"]), id="practice"),
        pytest.param(
            {
                **LOCAL_ENV,
                "JIRA_BASE_URL": "https://acme.atlassian.net",
                "JIRA_API_TOKEN": WRITER,
            },
            WRITER,
            id="real Jira",
        ),
    ],
)
def test_the_writer_s_token_is_the_one_the_write_connector_signs_in_with(
    env: Mapping[str, str], writer: str
):
    assert jira_writer_token(settings_from_env(env)) == writer


LOCAL_STACK = PlatformAddresses(
    frozenset({"platform-api", "n8n", "postgres", "sandbox.localhost"}),
    resolve=resolve,
    browser_only_hosts=frozenset({"sandbox.localhost"}),
)
"""The local stack's own hosts as walk 4 found them: sandbox.localhost, the sandbox editor's name
for people's browsers, resolves to nothing inside platform-api."""


async def test_a_browser_only_host_that_resolves_to_nothing_stops_only_an_address_naming_it(
    sk: Lab,
):
    """Walk 4, major 2: the sandbox editor's host resolved to nothing and refused every save. Now
    GitHub is added and Jira moves, and an address naming that host, or resolving to a platform
    address, is still refused before n8n is asked."""
    keys = platform_keys(sk, {**GIVEN, "jira": SETTINGS_JIRA})
    await keys.adopt()
    await keys.sweep()
    systems = wired(sk, keys, LOCAL_STACK)

    github = await sk.put(
        "github", {"server": "https://api.github.com", "user": "carol", "accessToken": "ghp-1234"}
    )
    moved = await sk.put(
        "jira", {"domain": "acme-b.atlassian.net", "email": "c@b", "apiToken": "jt-1234"}
    )
    tried = len(sk.creates())
    named = await sk.put("gitlab", {"server": "http://sandbox.localhost:5690", "accessToken": "g"})
    rebound = await sk.put(
        "gitlab", {"server": "http://sneaky.example.test", "accessToken": "glpat-1234"}
    )

    assert (github.status_code, moved.status_code) == (200, 200), (github.text, moved.text)
    places = await systems.places()
    assert places["GitHub"] == ("https://api.github.com", "carol")
    assert places["Jira"] == ("https://acme-b.atlassian.net", "c@b")
    assert (named.status_code, named.json()["detail"]) == (422, OWN_ADDRESS)
    assert (rebound.status_code, rebound.json()["detail"]) == (
        422,
        NOT_FOUND.format(host="sneaky.example.test"),
    )
    assert len(sk.creates()) == tried, "n8n was never asked to test either"


async def test_an_admin_alone_is_warned_of_a_company_certificate_that_ends(sk: Lab):
    ended = CompanyCertificate("CN=NCS Root", datetime(2026, 1, 5, tzinfo=UTC))
    wired(sk, sk.keys, company_certificates=(ended,))

    admin = (await sk.call("alice", "GET", "/api/v1/settings/systems")).json()
    other = (await sk.call("carol", "GET", "/api/v1/settings/systems")).json()

    [warning] = admin["certificate_warnings"]
    assert "CN=NCS Root ended on 5 Jan 2026" in warning
    assert other["certificate_warnings"] == []


async def test_everyone_sees_where_approved_changes_go_and_nobody_changes_it_here(sk: Lab):
    """Walk 4, minor 9: deploy records name "Jira, for approved changes", the account our Make
    the approved changes block writes with, and Systems had no card for it. It is set in the
    platform's settings, so everyone sees it and nobody changes it there."""
    await sk.keys.adopt()
    writer = ApprovedChanges(
        "Jira, for approved changes", "http://platform-api:8000/practice-jira", "p@x"
    )
    wired(sk, sk.keys, approved_changes=writer)
    views = [(await sk.call(u, "GET", "/api/v1/settings/systems")).json() for u in ("alice", "bob")]

    for view in views:
        assert view["approved_changes"] == {
            "system": "jira",
            "name": "Jira, for approved changes",
            "address": "http://platform-api:8000/practice-jira",
            "account": "p@x",
            "changes": ["Create a Jira ticket"],
        }
    wired(sk, sk.keys)
    plain = (await sk.call("alice", "GET", "/api/v1/settings/systems")).json()
    assert plain["approved_changes"] is None


async def test_update_starts_from_the_address_and_account_the_key_has_and_never_its_secret(
    sk: Lab,
):
    """Walk 4, minor 9: Update Jira drew an empty Domain."""
    keys = platform_keys(sk, {**GIVEN, "jira": SETTINGS_JIRA})
    await keys.adopt()
    await keys.sweep()
    wired(sk, keys)

    async def defaults(system: str) -> dict[str, Any]:
        drawn = await sk.call("alice", "GET", f"/api/v1/settings/systems/{system}/form")
        return {f["name"]: f["default"] for f in asked(drawn.json())}

    assert await defaults("jira") == {
        "email": "bot@a",
        "apiToken": None,
        "domain": "https://acme.atlassian.net",
    }
    assert (await defaults("github"))["server"] == "http://github"
    assert await defaults("zendesk") == {"subdomain": None, "email": None, "apiToken": None}


PRACTICE_JIRA = "http://platform-api:8000/practice-jira"
PRACTICE_KEY = N8nKey(
    "jiraSoftwareServerPatApi",
    {"domain": "http://blocks-api:8001/practice-jira", "personalAccessToken": "practice-reader"},
    PRACTICE_JIRA,
)
"""The practice Jira's browse-only key the settings give n8n: platform-api reads it at its own
address, and n8n at its door (wiring.n8n_keys)."""


async def test_an_operator_keeps_the_address_the_settings_gave_and_n8n_reaches_it_at_its_door(
    sk: Lab,
):
    """Walk 4, minor 9: keeping the practice Jira's address, as the seeded key has it, was refused
    as one of the platform's own. An Operator may keep the address the settings gave that system,
    and only that one, and n8n's key reaches it as the settings' key does."""
    keys = platform_keys(sk, {**GIVEN, "jira": PRACTICE_KEY})
    await keys.adopt()
    await keys.sweep()
    systems = wired(sk, keys)
    form = await sk.call("alice", "GET", "/api/v1/settings/systems/jira/form")
    domain = next(f for f in form.json()["fields"] if f["name"] == "domain")

    token = {"personalAccessToken": "reader", "tokenEnds": "never"}
    kept = await sk.put("jira", {"domain": domain["default"], **token})
    elsewhere = await sk.put("jira", {"domain": "http://platform-api:8000/other", **token})
    gitlab = await sk.put("gitlab", {"server": PRACTICE_JIRA, "accessToken": "glpat-1234"})

    assert (domain["default"], kept.status_code) == (PRACTICE_JIRA, 200), kept.text
    assert (await systems.places())["Jira"] == (PRACTICE_JIRA, None)
    key = sk.n8n.credentials["wab-jira-read"]
    assert (key["type"], key["data"]["domain"], key["data"]["allowedDomains"]) == (
        "jiraSoftwareServerPatApi",
        "http://blocks-api:8001/practice-jira",
        "blocks-api",
    )
    assert (elsewhere.status_code, elsewhere.json()["detail"]) == (422, OWN_ADDRESS)
    assert (gitlab.status_code, gitlab.json()["detail"]) == (422, OWN_ADDRESS)


async def test_check_now_on_a_system_not_added_calls_out_nowhere(sk: Lab):
    connections = connections_of(sk)
    sk.n8n.calls.clear()

    jira = await sk.call("alice", "POST", "/api/v1/settings/systems/jira/check")
    unknown = await sk.call("alice", "POST", "/api/v1/settings/systems/nowhere/check")

    assert (jira.status_code, unknown.status_code) == (404, 404)
    assert connections.checked == [], "the connection named jira was not checked"
    assert not [c for c in sk.n8n.calls if c.endswith("/test")]


@pytest.mark.parametrize(
    "server",
    ["https://ops:pw-1234@gitlab.example.test", "https://ops@gitlab.example.test/"],
    ids=["user-and-password", "user"],
)
async def test_an_address_holding_a_user_or_password_is_refused_and_kept_nowhere(
    sk: Lab, server: str
):
    """The Fable review of DG9, minor 6: an address is shown to everyone signed in and kept in
    deploy records, unsealed, so a password typed into it would be too."""
    refused = await sk.put("gitlab", {"server": server, "accessToken": "glpat-1234"})

    assert refused.status_code == 422, refused.text
    assert "pw-1234" not in refused.text
    assert await sk.row("gitlab") is None
    assert sk.creates() == [], "n8n was never asked"


POSTGRES = {"database": "support", "user": "wf", "password": "pw-1234", "port": 5432}


@pytest.mark.parametrize(
    "host",
    ["db.inside.example", "10.20.0.9", "db.reserved.example", "db.bench.example", "192.168.1.4"],
    ids=["private-name", "private-ip", "reserved", "benchmark", "private-ip-192"],
)
async def test_a_database_on_a_private_or_reserved_address_no_setting_names_is_refused(
    sk: Lab, host: str, caplog: pytest.LogCaptureFixture
):
    """The Fable review of DG9, M2: n8n reaches a database outside its SSRF protection, so the
    platform refuses for it what n8n refuses for a web address, unless PRIVATE_SYSTEM_HOSTS
    names the host, the list the DevNet move gives n8n's N8N_SSRF_ALLOWED_HOSTNAMES too."""
    refused = await sk.put("postgres", {**POSTGRES, "host": host})

    assert refused.status_code == 422, refused.text
    assert "PRIVATE_SYSTEM_HOSTS" in refused.json()["detail"]
    assert sk.creates() == [], "n8n was never asked"
    assert "alice" in caplog.text and "postgres" in caplog.text, "the try is logged with who"


async def test_a_database_at_a_public_address_or_a_named_private_host_is_added(sk: Lab):
    public = await sk.put("postgres", {**POSTGRES, "host": "db.public.example"})
    named = await sk.put("postgres", {**POSTGRES, "host": "db.devnet.example"})

    assert (public.status_code, named.status_code) == (200, 200), named.text
    [key] = list(sk.n8n.credentials.values())
    assert key["data"]["host"] == "10.20.0.8"


@pytest.mark.parametrize(
    "said",
    [
        "connect ECONNREFUSED 10.20.0.8:6379",
        "connect ETIMEDOUT 10.20.0.8:5432",
        'password authentication failed for user "wf"',
    ],
)
async def test_a_database_s_failed_test_says_one_fixed_sentence_never_n8n_s_words(
    sk: Lab, said: str, caplog: pytest.LogCaptureFixture
):
    """Whether a port is open, or a password works, must not come back to the person (M2)."""
    sk.n8n.test_answer = lambda _: ("Error", said)

    failed = await sk.put("postgres", {**POSTGRES, "host": "db.devnet.example"})

    assert failed.status_code == 422, failed.text
    assert failed.json()["detail"] == DATABASE_DIDNT_CONNECT.format(name="Postgres")
    assert "alice" in caplog.text, "the failed try is logged with who"


async def test_a_renewal_whose_record_can_t_be_written_leaves_n8n_s_key_as_it_was(
    sk: Lab, monkeypatch: pytest.MonkeyPatch
):
    """The Fable review of DG9, minor 5: the record is written first, so n8n never holds a new
    key under the fixed id while the record still names the old one."""
    await sk.put("zendesk", ZENDESK)
    [ours] = list(sk.n8n.credentials)

    async def fails(*_: object, **__: object) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(n8n_credentials._history, "record_systems_change", fails)
    with pytest.raises(RuntimeError):
        await sk.keys.put(
            Putting(
                "zendesk",
                "Zendesk",
                "zendeskApi",
                {**ZENDESK, "apiToken": "zen-new-5678"},
                "https://acme.zendesk.com",
                "ops@example.test",
                "carol",
            )
        )

    assert sk.n8n.credentials[ours]["data"]["apiToken"] == "zen-token-1234"


async def test_the_fingerprint_can_t_confirm_a_guessed_key_without_the_sealing_secret(sk: Lab):
    """The Fable review of DG9, minor 7: a database reader who guesses a key can't check the
    guess against the stored fingerprint without SETTINGS_ENCRYPTION_KEY."""
    await sk.put("zendesk", ZENDESK)
    async with sk.db.connection("orchestration") as conn:
        row = await (
            await conn.execute(
                "SELECT kind, fingerprint FROM orchestration.system_keys WHERE system = 'zendesk'"
            )
        ).fetchone()
    assert row is not None
    [key] = list(sk.n8n.credentials.values())
    salt = row["fingerprint"].partition(":")[0]
    body = json.dumps({"kind": row["kind"], "data": key["data"]}, sort_keys=True)
    alone = json.dumps(secrets_in(key["data"]))
    kept = row["fingerprint"].split(":")

    for guess in (body, alone):
        assert hashlib.sha256((salt + guess).encode()).hexdigest() not in kept


async def test_n8n_s_words_never_repeat_a_secret_however_it_is_written(sk: Lab):
    """The Fable review of DG9, minor 8: n8n may repeat a secret URL-encoded or in base64."""
    secret = "p@ss/word+1234"
    encoded = base64.b64encode(secret.encode()).decode()
    sk.n8n.test_answer = lambda _: ("Error", f"bad {quote(secret, safe='')} or {encoded}")

    failed = await sk.put("zendesk", {**ZENDESK, "apiToken": secret})

    assert failed.status_code == 422, failed.text
    for form in (secret, quote(secret, safe=""), quote(secret), encoded):
        assert form not in failed.json()["detail"], form


async def test_every_field_a_form_draws_as_secret_is_one_the_scrubber_hides(sk: Lab):
    """One list decides what is secret, for a save and for each test after (minor 8)."""
    for system in [s for s in CATALOGUE.values() if isinstance(s.setup, Form)]:
        drawn = await sk.call("bob", "GET", f"/api/v1/settings/systems/{system.id}/form")
        if drawn.status_code != 200:
            continue
        for f in drawn.json()["fields"]:
            if f["kind"] == "secret":
                assert secrets_in({f["name"]: "a-secret-value"}), (system.id, f["name"])


async def test_an_unexpected_answer_from_n8n_s_test_is_a_plain_refusal(sk: Lab):
    """The Fable review of DG9, minor 11: a 4xx from n8n's test was raised as a 500."""
    sk.n8n.test_answer = lambda _: 400

    tried = await sk.put("zendesk", ZENDESK)

    assert tried.status_code == 422, tried.text
    assert "n8n said" not in tried.json()["detail"]
    assert await sk.row("zendesk") is None and sk.n8n.credentials == {}


async def test_a_key_is_recorded_bound_only_when_n8n_holds_it_to_its_host(
    sk: Lab, caplog: pytest.LogCaptureFixture
):
    """The Fable review of DG9, M3: where n8n's type has no allowed-domain fields, the key is
    made unbound, recorded so, and said in the log, so no generic block gets it."""
    [pagerduty] = [t for t in sk.n8n.credential_types if t["name"] == "pagerDutyApi"]
    pagerduty["_sendable"] = []

    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    assert (await sk.put("pagerduty", {"apiToken": "pd-token-1234"})).status_code == 200

    made = {key.kind: key.bound for key in (await sk.keys.made()).values()}
    assert made == {"zendeskApi": True, "pagerDutyApi": False}
    assert "PagerDuty" in caplog.text and "own blocks" in caplog.text
