"""Our own blocks read each system with its System key (DG13, ADR 0061 section 4): one row names
the place a deploy record holds for reads, the place n8n's key reaches and the place our reads
call. Least privilege holds: n8n's Jira key is a read identity, never the JIRA_ writer token,
which only platform-api's write connector holds, and a record names each identity's place, Jira
for what reads and n8n's blocks reach and APPROVED_JIRA for where approved changes go."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from ipaddress import ip_address

import httpx
import pytest
from fastapi import FastAPI

from platform_api.builder.deploys import APPROVED_JIRA
from platform_api.db import Database
from platform_api.orchestration.jira import (
    JiraRefused,
    JiraUnavailable,
    MetaAddressRefused,
    NewIssue,
)
from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter
from platform_api.orchestration.keys_in_use import KeyInUse, KeyUnusable, SettingsKeys
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n_credentials import PlatformKeys
from platform_api.orchestration.platform_addresses import (
    IpAddress,
    PlatformAddresses,
    VettedTransport,
)
from platform_api.orchestration.system_jira import SettingsJira, SystemJira
from platform_api.practice_jira import (
    PRACTICE_EMAIL,
    PracticeJira,
    practice_reader_token,
    practice_token,
)
from platform_api.practice_jira import router as practice_router
from platform_api.settings import ConfigError, settings_from_env
from platform_api.wiring import SystemsHeld, deploy_systems, key_in_use, n8n_keys
from tests.fake_n8n import FakeN8n
from tests.support import LOCAL_ENV
from tests.test_n8n_access import PLATFORM_PROJECT
from tests.test_n8n_api import api_for
from tests.test_platform_addresses import Network
from tests.test_system_keys import ADDRESSES, Lab, Outside, sk, wired

__all__ = ["sk"]

pytestmark = pytest.mark.anyio

SIGNING = LOCAL_ENV["CALLBACK_SIGNING_KEY"]
PRACTICE = "http://platform-api:8000/practice-jira"
WRITER = "writer-token"
REAL = {"JIRA_BASE_URL": "https://acme.atlassian.net", "JIRA_API_TOKEN": WRITER}
CLOUD = {**REAL, "JIRA_API_FLAVOR": "cloud", "JIRA_EMAIL": "writer@example.test"}
READER = {"N8N_KEY_JIRA_TOKEN": "n8n-reader-token"}
READER_ELSEWHERE = {**READER, "N8N_KEY_JIRA_URL": "https://reader.example.test"}
CLOUD_READER = {**READER, "N8N_KEY_JIRA_EMAIL": "reader@example.test"}


@dataclass(frozen=True)
class Stack:
    env: Mapping[str, str]
    reads: tuple[str, str | None] | None
    """Jira's System key's place, where n8n's Jira block and our Read block read, or None when
    the settings give n8n no Jira key."""
    writes: tuple[str, str | None]
    """Where approved changes go, as the writer account."""
    n8n_secret: str | None
    """The secret in n8n's Jira key, or None when n8n holds no Jira key."""


STACKS = {
    "practice Jira": Stack(
        {}, (PRACTICE, None), (PRACTICE, PRACTICE_EMAIL), practice_reader_token(SIGNING)
    ),
    "Data Center Jira with no read key": Stack(
        REAL, None, ("https://acme.atlassian.net", None), None
    ),
    "Data Center Jira with a read key": Stack(
        {**REAL, **READER},
        ("https://acme.atlassian.net", None),
        ("https://acme.atlassian.net", None),
        "n8n-reader-token",
    ),
    "Cloud Jira with a read key": Stack(
        {**CLOUD, **CLOUD_READER},
        ("https://acme.atlassian.net", "reader@example.test"),
        ("https://acme.atlassian.net", "writer@example.test"),
        "n8n-reader-token",
    ),
    "a read key for another Jira": Stack(
        {**REAL, **READER_ELSEWHERE},
        ("https://reader.example.test", None),
        ("https://acme.atlassian.net", None),
        "n8n-reader-token",
    ),
    "practice Jira writes and a real Jira reads": Stack(
        READER_ELSEWHERE,
        ("https://reader.example.test", None),
        (PRACTICE, PRACTICE_EMAIL),
        "n8n-reader-token",
    ),
}


def platform_keys(db: Database, n8n: FakeN8n, env: Mapping[str, str]) -> PlatformKeys:
    async def home() -> str:
        return PLATFORM_PROJECT

    keys = n8n_keys(settings_from_env({**LOCAL_ENV, **env}))
    return PlatformKeys(
        db,
        api_for(n8n),
        keys,
        KeyBox("a-test-sealing-secret"),
        home,
        outside=Outside().client(),
        addresses=ADDRESSES,
    )


def writer_token(env: Mapping[str, str]) -> str:
    return env.get("JIRA_API_TOKEN") or practice_token(SIGNING)


@pytest.mark.parametrize("stack", list(STACKS.values()), ids=list(STACKS))
async def test_n8n_s_jira_key_from_the_settings_is_a_read_identity_never_the_writer(
    sk: Lab, stack: Stack
):
    """The lead's security review of DG13: n8n, and so any n8n block, holds only a read identity
    for Jira (N8N_KEY_JIRA_, or the practice Jira's browse-only account). The JIRA_ writer token
    stays in platform-api's write connector. The record names both places."""
    settings = settings_from_env({**LOCAL_ENV, **stack.env})
    keys = platform_keys(sk.db, sk.n8n, stack.env)
    await keys.adopt()
    await keys.sweep()
    held = await SystemsHeld(wired(sk, keys), deploy_systems(settings, n8n_keys(settings))).held()

    assert writer_token(stack.env) not in str(sk.n8n.credentials)
    jira = sk.n8n.credentials.get("wab-jira-read")
    secret = None if jira is None else jira["data"].get("personalAccessToken")
    assert (secret or (jira and jira["data"].get("apiToken"))) == stack.n8n_secret
    in_use = await keys.in_use("jira")
    if stack.reads is None:
        assert in_use is None
        assert (held["Jira"].address, held["Jira"].account) == stack.writes
    else:
        assert in_use is not None and (in_use.address, in_use.account) == stack.reads
        assert (held["Jira"].address, held["Jira"].account) == stack.reads
    approved = held[APPROVED_JIRA]
    assert (approved.address, approved.account) == stack.writes


@pytest.mark.parametrize("env", [REAL, CLOUD], ids=["Data Center", "Cloud"])
def test_the_settings_never_give_n8n_the_writer_s_token(env: Mapping[str, str]):
    """The Fable review of DG13, minor 1. A Jira key in n8n can be used by every Jira block, so
    a read identity is no convention: the platform refuses to start with the writer's token in
    N8N_KEY_JIRA_TOKEN."""
    reader = {"N8N_KEY_JIRA_TOKEN": WRITER, "N8N_KEY_JIRA_EMAIL": "reader@example.test"}

    with pytest.raises(ConfigError) as refused:
        settings_from_env({**LOCAL_ENV, **env, **reader})

    assert str(refused.value) == (
        "N8N_KEY_JIRA_TOKEN is JIRA_API_TOKEN, the account that makes approved changes. Give n8n "
        "a Jira account that can only read, or leave N8N_KEY_JIRA_TOKEN empty."
    )


def practice_jira(db: Database) -> httpx.AsyncClient:
    store = PracticeJira(
        db, practice_token(SIGNING), "http://localhost:8080", practice_reader_token(SIGNING)
    )
    app = FastAPI()
    app.state.practice_jira = store
    app.include_router(practice_router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app))


PRACTICE_TOLD = SettingsJira("Task", PRACTICE, "/jira/{key}")


async def test_on_the_practice_jira_our_reads_browse_and_only_the_writer_makes_a_ticket(
    db: Database,
):
    """The practice reader, which n8n and our Read block use, is refused a write, and an approved
    write goes through the writer account the write connector holds."""
    client = practice_jira(db)
    settings = settings_from_env(LOCAL_ENV)
    reader = key_in_use("jira", n8n_keys(settings)["jira"])
    writer = JiraRestAdapter(
        PRACTICE, "datacenter", JiraAuth.bearer(practice_token(SIGNING)), client
    )
    reads = SystemJira(SettingsKeys({"jira": reader}), PRACTICE_TOLD, client, client, writer)
    ticket = NewIssue("MOCK", "Upgrade", "", ())

    assert (await reads.jql('project = "MOCK"', 10)).issues == []
    with pytest.raises(JiraRefused):
        await (await reads.now()).create_issue(ticket)
    assert (await writer.create_issue(ticket)).startswith("MOCK-")


@dataclass
class Rows:
    """Jira's System key row as an Operator may change it while the platform runs."""

    key: KeyInUse | KeyUnusable | None

    async def in_use(self, system: str) -> KeyInUse | None:
        key = await self.key_now(system)
        return key if isinstance(key, KeyInUse) else None

    async def key_now(self, system: str) -> KeyInUse | KeyUnusable | None:
        return self.key if system == "jira" else None


@dataclass
class Called:
    seen: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])

    def client(self) -> httpx.AsyncClient:
        def answer(request: httpx.Request) -> httpx.Response:
            self.seen.append((str(request.url), request.headers.get("authorization")))
            return httpx.Response(200, json={"accountId": "a", "name": "bot", "timeZone": "UTC"})

        return httpx.AsyncClient(transport=httpx.MockTransport(answer))


READ_KEY = KeyInUse(
    "jira",
    "jiraSoftwareServerPatApi",
    {"domain": "https://acme.atlassian.net", "personalAccessToken": "n8n-reader-token"},
    "https://acme.atlassian.net",
    None,
    from_settings=True,
)
OPERATOR_KEY = KeyInUse(
    "jira",
    "jiraSoftwareCloudApi",
    {"domain": "https://acme-b.atlassian.net", "email": "carol@b", "apiToken": "carol-token"},
    "https://acme-b.atlassian.net",
    "carol@b",
    from_settings=False,
)
TOLD = SettingsJira("Task", "https://acme.atlassian.net", "https://acme.atlassian.net/browse/{key}")


def reads_of(rows: Rows, settings: Called, vetted: httpx.AsyncClient, writer: Called) -> SystemJira:
    the_writer = JiraRestAdapter(
        "https://acme.atlassian.net", "datacenter", JiraAuth.bearer(WRITER), writer.client()
    )
    return SystemJira(rows, TOLD, settings.client(), vetted, the_writer)


async def test_our_reads_call_the_jira_whose_key_the_row_holds_at_each_call():
    """An Operator's Jira on Systems is the one our reads call from the next call on, as the
    account it names, through the vetted transport, and never with the writer token."""
    rows, settings, operators, writer = Rows(READ_KEY), Called(), Called(), Called()
    reads = reads_of(rows, settings, operators.client(), writer)

    await reads.whoami()
    rows.key = OPERATOR_KEY
    await reads.whoami()

    assert [(u.split("/rest")[0], a) for u, a in settings.seen] == [
        ("https://acme.atlassian.net", "Bearer " + "n8n-reader-token")
    ]
    assert [u.split("/rest")[0] for u, _ in operators.seen] == ["https://acme-b.atlassian.net"]
    assert operators.seen[0][1] is not None and operators.seen[0][1].startswith("Basic ")
    assert writer.seen == []


async def test_with_no_read_key_our_reads_stay_in_platform_api_as_the_writer_account():
    """With JIRA_BASE_URL and no Jira key on Systems or in N8N_KEY_JIRA_, our reads call Jira as
    they did before DG13, from platform-api, and the record names that account for Jira."""
    rows, settings, operators, writer = Rows(None), Called(), Called(), Called()
    reads = reads_of(rows, settings, operators.client(), writer)

    await reads.whoami()

    assert [a for _, a in writer.seen] == [f"Bearer {WRITER}"]
    assert settings.seen == operators.seen == []


async def test_a_jira_key_the_platform_can_t_use_reads_nothing_and_never_as_the_writer():
    """A row that names a place but whose key the platform can't open now, as one sealed with a
    lost key, still names Jira's place on the record, so our reads read nothing rather than read
    as the writer somewhere else."""
    settings, operators, writer = Called(), Called(), Called()
    reads = reads_of(Rows(KeyUnusable("jira")), settings, operators.client(), writer)

    with pytest.raises(JiraUnavailable):
        await reads.whoami()
    assert settings.seen == operators.seen == writer.seen == []


async def test_an_operator_s_jira_that_resolves_to_the_platform_s_own_address_is_never_called():
    """The vetted transport looks the name up as it connects, so an address that answers with one
    of the platform's own later reaches nothing (DG-NET)."""
    sneaky = KeyInUse(
        "jira",
        "jiraSoftwareCloudApi",
        {"domain": "https://sneaky.example.test", "email": "c@b", "apiToken": "t"},
        "https://sneaky.example.test",
        "c@b",
        from_settings=False,
    )
    vetted = httpx.AsyncClient(transport=VettedTransport(ADDRESSES))
    settings, writer = Called(), Called()
    reads = reads_of(Rows(sneaky), settings, vetted, writer)

    with pytest.raises(JiraUnavailable):
        await reads.whoami()
    assert settings.seen == writer.seen == []


async def test_an_operator_s_jira_that_went_private_says_what_to_do_and_is_never_called():
    """A run stops with these words, and the live check and Home say the key needs an Admin."""

    async def inside(_: str) -> frozenset[IpAddress]:
        return frozenset({ip_address("10.20.0.7")})

    network = Network()
    addresses = PlatformAddresses(frozenset(), resolve=inside)
    vetted = httpx.AsyncClient(transport=VettedTransport(addresses, network))
    reads = reads_of(Rows(OPERATOR_KEY), Called(), vetted, Called())

    with pytest.raises(JiraUnavailable, match="Systems can’t be used.*PRIVATE_SYSTEM_HOSTS"):
        await reads.whoami()
    assert await reads.check() == "address_refused"
    jira = await reads.now()
    assert await jira.create_metadata("MOCK", "Task") == MetaAddressRefused()
    assert network.connected == []


async def test_an_operator_s_key_at_the_jira_the_settings_name_is_read_as_the_settings_one_is():
    """Walk 4, minor 9: an Operator may keep the practice Jira's address, which is the platform's
    own, so the vetted transport would refuse every read. The settings chose that address, so
    our reads call it as they call the settings' key."""
    kept = replace(OPERATOR_KEY, address=TOLD.address, data={**OPERATOR_KEY.data, "domain": "d"})
    rows, settings, operators, writer = Rows(kept), Called(), Called(), Called()
    reads = reads_of(rows, settings, operators.client(), writer)

    await reads.whoami()

    assert [u.split("/rest")[0] for u, _ in settings.seen] == ["https://acme.atlassian.net"]
    assert operators.seen == writer.seen == []


async def test_a_ticket_read_from_another_jira_opens_at_that_jira():
    """The settings' browse address is the writer's Jira's, so a read key for another Jira opens
    its tickets at its own address."""
    elsewhere = KeyInUse(
        "jira",
        "jiraSoftwareServerPatApi",
        {"domain": "https://reader.example.test", "personalAccessToken": "n8n-reader-token"},
        "https://reader.example.test",
        None,
        from_settings=True,
    )
    settings, operators, writer = Called(), Called(), Called()

    here = reads_of(Rows(READ_KEY), settings, operators.client(), writer)
    there = reads_of(Rows(elsewhere), settings, operators.client(), writer)
    await here.whoami()
    await there.whoami()

    assert here.browse_url("MOCK-1") == "https://acme.atlassian.net/browse/MOCK-1"
    assert there.browse_url("MOCK-1") == "https://reader.example.test/browse/MOCK-1"
