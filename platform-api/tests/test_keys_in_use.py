"""Our own blocks call each system with its System key (DG13, ADR 0061 section 4): one row names
the place a deploy record holds, the place n8n's key reaches and the place our blocks call.

The upgrade keeps every record that ran before in place: Jira's key is the one JIRA_ names, the
account approved writes always went through, and N8N_KEY_JIRA_ is no longer read."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import httpx
import pytest

from platform_api.builder.deploys import Described, SystemPlace, still_in_place
from platform_api.db import Database
from platform_api.orchestration.jira import (
    PRACTICE_SITE,
    JiraUnavailable,
    JiraWriteConnector,
    jira_site,
)
from platform_api.orchestration.keys_in_use import KeyInUse
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n_credentials import PlatformKeys
from platform_api.orchestration.platform_addresses import VettedTransport
from platform_api.orchestration.system_jira import SettingsJira, SystemJira, jira_now
from platform_api.orchestration.write_actions import WriteAction, WriteKey, WriteRefused
from platform_api.practice_jira import practice_token
from platform_api.settings import retired_jira_key_warning, settings_from_env
from platform_api.shared import ProposalId, RunId
from platform_api.wiring import SystemsHeld, deploy_systems, n8n_keys
from tests.fake_n8n import FakeN8n
from tests.support import LOCAL_ENV
from tests.test_n8n_access import PLATFORM_PROJECT
from tests.test_n8n_api import api_for
from tests.test_system_keys import ADDRESSES, Lab, sk, wired

__all__ = ["sk"]

pytestmark = pytest.mark.anyio

PRACTICE = "http://platform-api:8000/practice-jira"
REAL = {"JIRA_BASE_URL": "https://jira.example.test", "JIRA_API_TOKEN": "writer-token"}
CLOUD = {**REAL, "JIRA_API_FLAVOR": "cloud", "JIRA_EMAIL": "bot@example.test"}
RETIRED = {
    "N8N_KEY_JIRA_TOKEN": "n8n-reader-token",
    "N8N_KEY_JIRA_URL": "https://reader.example.test",
}
GITHUB = {"N8N_KEY_GITHUB_TOKEN": "gh-reader", "N8N_KEY_GITHUB_URL": "https://ghe.example.test"}


@dataclass(frozen=True)
class Upgrade:
    env: Mapping[str, str]
    before: Mapping[str, tuple[str | None, str | None]]
    """Each system's place as deploy records named it before DG13 (wiring.deploy_systems then)."""
    after: Mapping[str, tuple[str | None, str | None]]
    token: str
    """The secret in n8n's Jira key and in our blocks' calls after the upgrade."""
    kind: str


UPGRADES = {
    "practice Jira": Upgrade(
        {},
        {"Jira": (None, None)},
        {"Jira": (PRACTICE, None)},
        practice_token(LOCAL_ENV["CALLBACK_SIGNING_KEY"]),
        "jiraSoftwareServerPatApi",
    ),
    "Data Center Jira": Upgrade(
        REAL,
        {"Jira": ("https://jira.example.test", None)},
        {"Jira": ("https://jira.example.test", None)},
        "writer-token",
        "jiraSoftwareServerPatApi",
    ),
    "Cloud Jira": Upgrade(
        CLOUD,
        {"Jira": ("https://jira.example.test", "bot@example.test")},
        {"Jira": ("https://jira.example.test", "bot@example.test")},
        "writer-token",
        "jiraSoftwareCloudApi",
    ),
    "Data Center Jira and n8n's old Jira key": Upgrade(
        {**REAL, **RETIRED},
        {"Jira": ("https://jira.example.test", None)},
        {"Jira": ("https://jira.example.test", None)},
        "writer-token",
        "jiraSoftwareServerPatApi",
    ),
    "practice Jira and n8n's old Jira key": Upgrade(
        RETIRED,
        {"Jira": (None, None)},
        {"Jira": (PRACTICE, None)},
        practice_token(LOCAL_ENV["CALLBACK_SIGNING_KEY"]),
        "jiraSoftwareServerPatApi",
    ),
    "GitHub's key": Upgrade(
        {**REAL, **GITHUB},
        {"Jira": ("https://jira.example.test", None), "GitHub": ("https://ghe.example.test", None)},
        {"Jira": ("https://jira.example.test", None), "GitHub": ("https://ghe.example.test", None)},
        "writer-token",
        "jiraSoftwareServerPatApi",
    ),
}


def platform_keys(db: Database, n8n: FakeN8n, env: Mapping[str, str]) -> PlatformKeys:
    async def home() -> str:
        return PLATFORM_PROJECT

    keys = n8n_keys(settings_from_env({**LOCAL_ENV, **env}))
    return PlatformKeys(db, api_for(n8n), keys, KeyBox("a-test-sealing-secret"), home)


def secret_of(data: Mapping[str, Any]) -> object:
    return data.get("personalAccessToken") or data.get("apiToken")


@pytest.mark.parametrize("upgrade", list(UPGRADES.values()), ids=list(UPGRADES))
async def test_the_upgrade_keeps_each_place_records_named_and_gives_one_jira_key(
    sk: Lab, upgrade: Upgrade
):
    """A record that named Jira at an address before DG13 is still in place after it, so the
    release check keeps running. The practice Jira had no address, so its records never ran and
    builder 0043 describes them again. n8n's Jira key becomes the one our blocks write with."""
    settings = settings_from_env({**LOCAL_ENV, **upgrade.env})
    keys = platform_keys(sk.db, sk.n8n, upgrade.env)
    await keys.adopt()
    await keys.sweep()
    held = await SystemsHeld(wired(sk, keys), deploy_systems(settings, n8n_keys(settings))).held()

    assert {s: (held[s].address, held[s].account) for s in upgrade.after} == upgrade.after
    for system, (address, account) in upgrade.before.items():
        recorded = Described((SystemPlace(system, address, account),), ())
        assert still_in_place(recorded, held) is (address is not None), system
    jira = sk.n8n.credentials["wab-jira-read"]
    assert (jira["type"], secret_of(jira["data"])) == (upgrade.kind, upgrade.token)
    in_use = await keys.in_use("jira")
    assert in_use is not None and secret_of(in_use.data) == upgrade.token
    assert (in_use.address, in_use.account) == upgrade.after["Jira"]
    warned = retired_jira_key_warning(settings)
    assert (warned is not None) is ("N8N_KEY_JIRA_TOKEN" in upgrade.env)
    assert "n8n-reader-token" not in str(sk.n8n.credentials), "the old key is read by nothing"


async def test_a_jira_key_n8n_held_before_dg13_is_made_again_from_jira_s_settings(sk: Lab):
    """A stack whose n8n Jira key came from N8N_KEY_JIRA_ restarts on DG13: the row keeps its id
    and the place records name, and the key sweep makes n8n's key again from JIRA_."""
    env = {**REAL, **RETIRED}
    before = platform_keys(sk.db, sk.n8n, env)
    await before.adopt()
    await before.sweep()
    sk.n8n.credentials["wab-jira-read"]["data"] = {
        "domain": RETIRED["N8N_KEY_JIRA_URL"],
        "personalAccessToken": RETIRED["N8N_KEY_JIRA_TOKEN"],
    }
    async with sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET fingerprint = 'salt:from-before'"
            " WHERE system = 'jira'"
        )

    restarted = platform_keys(sk.db, sk.n8n, env)
    await restarted.adopt()
    await restarted.sweep()

    jira = sk.n8n.credentials["wab-jira-read"]
    assert (jira["data"]["domain"], jira["data"]["personalAccessToken"]) == (
        "https://jira.example.test",
        "writer-token",
    )
    assert (await wired(sk, restarted).places())["Jira"] == ("https://jira.example.test", None)


@dataclass
class Rows:
    """Jira's System key row as an Operator may change it while the platform runs."""

    key: KeyInUse | None

    async def in_use(self, system: str) -> KeyInUse | None:
        return self.key if system == "jira" else None


@dataclass
class Called:
    seen: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])

    def client(self) -> httpx.AsyncClient:
        def answer(request: httpx.Request) -> httpx.Response:
            self.seen.append((str(request.url), request.headers.get("authorization")))
            if request.url.path.endswith("/issue"):
                return httpx.Response(201, json={"key": "MOCK-7"})
            return httpx.Response(200, json={"accountId": "a", "name": "bot", "timeZone": "UTC"})

        return httpx.AsyncClient(transport=httpx.MockTransport(answer))


SETTINGS_KEY = KeyInUse(
    "jira",
    "jiraSoftwareServerPatApi",
    {"domain": "https://jira.example.test", "personalAccessToken": "writer-token"},
    "https://jira.example.test",
    None,
    from_settings=True,
)
OPERATOR_KEY = KeyInUse(
    "jira",
    "jiraSoftwareCloudApi",
    {"domain": "https://jira-b.example.test", "email": "carol@b", "apiToken": "carol-token"},
    "https://jira-b.example.test",
    "carol@b",
    from_settings=False,
)
TOLD = SettingsJira("Task", "https://jira.example.test/browse/{key}", None)


def system_jira(rows: Rows, settings: Called, vetted: httpx.AsyncClient) -> SystemJira:
    client = settings.client()
    assert rows.key is not None
    return SystemJira(rows, TOLD, client, vetted, jira_now(rows.key, TOLD, client))


async def test_our_blocks_call_the_jira_whose_key_the_row_holds_at_each_call():
    """DG13: an Operator's Jira on Systems is the one our blocks call from the next call on, as
    the account it names, through the vetted transport."""
    rows, settings, operators = Rows(SETTINGS_KEY), Called(), Called()
    jira = system_jira(rows, settings, operators.client())

    await jira.whoami()
    rows.key = OPERATOR_KEY
    await jira.whoami()

    assert [url.split("/rest")[0] for url, _ in settings.seen] == ["https://jira.example.test"]
    assert [url.split("/rest")[0] for url, _ in operators.seen] == ["https://jira-b.example.test"]
    assert operators.seen[0][1] is not None and operators.seen[0][1].startswith("Basic ")
    assert jira.site == jira_site("https://jira-b.example.test")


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
    rows, settings = Rows(SETTINGS_KEY), Called()
    jira = system_jira(rows, settings, vetted)
    rows.key = sneaky

    with pytest.raises(JiraUnavailable):
        await jira.whoami()
    assert settings.seen == []


async def test_a_write_approved_for_one_jira_is_never_made_in_another(db: Database):
    """ADR 0041 holds while Jira's key can change at run time: the write takes the key once and
    is refused unless its site is the one the approved proposal names."""
    rows, settings, operators = Rows(SETTINGS_KEY), Called(), Called()
    jira = system_jira(rows, settings, operators.client())
    connector = JiraWriteConnector(jira, db)
    approved_at = connector.site
    action = WriteAction(
        "jira",
        "create_ticket",
        {"project": "MOCK", "site": approved_at.identity},
        {"title": "Upgrade", "body": ""},
    )
    rows.key = OPERATOR_KEY

    with pytest.raises(WriteRefused, match="Jira's address changed"):
        await connector.execute(action, WriteKey(RunId("run_1"), ProposalId("prp_1"), 0))
    assert not [url for url, _ in operators.seen + settings.seen if url.endswith("/issue")]

    rows.key = SETTINGS_KEY
    made = await connector.execute(action, WriteKey(RunId("run_1"), ProposalId("prp_1"), 0))
    assert made == "MOCK-7"


def test_the_practice_jira_is_its_own_site_and_any_other_jira_is_named_by_its_address():
    practice = KeyInUse(
        "jira",
        "jiraSoftwareServerPatApi",
        {"domain": "http://blocks-api:8001/practice-jira", "personalAccessToken": "t"},
        PRACTICE,
        None,
        from_settings=True,
    )
    told = SettingsJira("Task", "/jira/{key}", PRACTICE)
    client = httpx.AsyncClient()

    assert jira_now(practice, told, client).site == PRACTICE_SITE
    assert jira_now(SETTINGS_KEY, told, client).site == jira_site("https://jira.example.test")
    as_operator = replace(SETTINGS_KEY, from_settings=False)
    assert jira_now(as_operator, told, client).port.browse_url("MOCK-1") == (
        "https://jira.example.test/browse/MOCK-1"
    )
