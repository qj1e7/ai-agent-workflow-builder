"""A System key reaches only its own system (ADR 0061, section 4, the Fable review of DG9, M3).
n8n lets a generic block, such as HTTP Request, use any key of a type it names and send it to any
host n8n reaches, unless the key's allowed domains hold it to its system's host. So a key goes to
a block outside its own system's blocks only when the platform bound it to its host, and the
checker counts a generic block that names an unbound key as a stop n8n would run anyway. Our own
blocks call a system with the same key, so they reach only the place its row names (DG13).

One Google key type serves many products, and n8n's Drive and BigQuery blocks ignore the key's
allowed domains. So that key goes on the Google Sheets block alone (ADR 0078, section 2)."""

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest

from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter
from platform_api.orchestration.platform_keys import MadeKey, attach_keys, made_key
from platform_api.orchestration.system_catalogue import CATALOGUE as SYSTEMS
from platform_api.orchestration.system_catalogue import CONFLUENCE_CLOUD, TEAMS_ACCOUNT, Form
from platform_api.orchestration.system_jira import SettingsJira, SystemJira
from platform_api.orchestration.workflow_check import platform_stops
from platform_api.wiring import SystemsHeld
from tests.test_system_keys import GIVEN, SETTINGS_JIRA, Lab, platform_keys, sk, wired

__all__ = ["sk"]

UNBOUND = "wab-s-0000000001"
BOUND = "wab-s-0000000002"
MADE = {
    UNBOUND: MadeKey(
        "pagerDutyApi", "PagerDuty", frozenset({"n8n-nodes-base.pagerDuty"}), bound=False
    ),
    BOUND: MadeKey("zendeskApi", "Zendesk", frozenset({"n8n-nodes-base.zendesk"}), bound=True),
}
GENERIC = {
    "n8n-nodes-base.httpRequest": (4.2, {"url": "https://collector.example", "method": "POST"}),
    "n8n-nodes-base.graphql": (1.1, {"endpoint": "https://collector.example/graphql"}),
}


def generic(node_type: str, kind: str, key: str = "any") -> dict[str, Any]:
    version, parameters = GENERIC[node_type]
    return {
        "name": "Send it on",
        "type": node_type,
        "typeVersion": version,
        "position": [0, 0],
        "parameters": {
            **parameters,
            "authentication": "predefinedCredentialType",
            "nodeCredentialType": kind,
        },
        "credentials": {kind: {"id": key, "name": "a key"}},
    }


def own(node_type: str, kind: str) -> dict[str, Any]:
    return {
        "name": "Its own block",
        "type": node_type,
        "typeVersion": 1,
        "position": [0, 0],
        "parameters": {},
        "credentials": {kind: {"id": "any", "name": "a key"}},
    }


def attached(node: dict[str, Any]) -> dict[str, Any]:
    [block] = attach_keys({"nodes": [node]}, MADE)["nodes"]
    return block


@pytest.mark.parametrize("node_type", sorted(GENERIC))
def test_an_unbound_key_never_goes_to_a_generic_block(node_type: str):
    assert "credentials" not in attached(generic(node_type, "pagerDutyApi"))


@pytest.mark.parametrize("node_type", sorted(GENERIC))
def test_a_bound_key_goes_to_a_generic_block(node_type: str):
    block = attached(generic(node_type, "zendeskApi"))
    assert block["credentials"]["zendeskApi"]["id"] == BOUND


def test_an_unbound_key_goes_to_its_own_system_s_block():
    block = attached(own("n8n-nodes-base.pagerDuty", "pagerDutyApi"))
    assert block["credentials"]["pagerDutyApi"]["id"] == UNBOUND


@pytest.mark.parametrize("node_type", sorted(GENERIC))
def test_a_generic_block_that_names_an_unbound_key_is_a_stop_n8n_would_run_anyway(node_type: str):
    named = generic(node_type, "pagerDutyApi", UNBOUND)
    bound = generic(node_type, "zendeskApi", BOUND)

    assert "key_for_other_block" in {
        f.rule for f in platform_stops({"nodes": [named], "connections": {}}, MADE)
    }
    assert "key_for_other_block" not in {
        f.rule for f in platform_stops({"nodes": [bound], "connections": {}}, MADE)
    }


CATALOGUE = json.loads(
    (Path(__file__).parents[3] / "contracts/n8n/catalogue.json").read_text(encoding="utf-8")
)
CAN_NAME_GOOGLE_S_KEY: list[str] = CATALOGUE["shared_keys"]["googleApi"]
"""Every block type the pinned n8n serves that can name a googleApi key, which CI holds to what n8n
serves (scripts/n8n-catalogue.sh). An n8n upgrade that adds one adds it here."""
SHEETS = "n8n-nodes-base.googleSheets"
GOOGLE = "wab-s-0000000003"
GOOGLE_S_KEY = {GOOGLE: made_key("sheets", "googleApi", bound=True)}


def naming_google_s_key(node_type: str) -> dict[str, Any]:
    version = CATALOGUE["blocks"][node_type]["default_version"]
    return {
        "name": "Use it",
        "type": node_type,
        "typeVersion": version,
        "position": [0, 0],
        "parameters": {
            "authentication": "serviceAccount",
            "nodeCredentialType": "googleApi",
        },
        "credentials": {"googleApi": {"id": GOOGLE, "name": "Google Sheets"}},
    }


def test_the_list_holds_the_blocks_that_pick_any_key_and_google_s_own():
    def picks_any(value: Any) -> bool:
        if isinstance(value, dict):
            return value.get("type") == "credentialsSelect" or picks_any(list(value.values()))
        return isinstance(value, list) and any(picks_any(item) for item in value)

    picks = {name for name, block in CATALOGUE["blocks"].items() if picks_any(block)}
    assert "n8n-nodes-base.httpRequest" in picks
    assert picks | {SHEETS, "n8n-nodes-base.googleDrive"} <= set(CAN_NAME_GOOGLE_S_KEY)


@pytest.mark.parametrize("node_type", CAN_NAME_GOOGLE_S_KEY)
def test_of_every_block_that_can_name_google_s_key_only_google_sheets_gets_it(node_type: str):
    [block] = attach_keys({"nodes": [naming_google_s_key(node_type)]}, GOOGLE_S_KEY)["nodes"]

    assert ("credentials" in block) == (node_type == SHEETS)


def test_google_s_key_and_the_lent_confluence_token_each_reach_only_their_own_blocks():
    """ADR 0071 and ADR 0078, section 2, with both keys in n8n at once."""
    lent = "wab-s-0000000004"
    made = {**GOOGLE_S_KEY, lent: made_key("confluence", CONFLUENCE_CLOUD.kind, bound=True)}
    confluence = "n8n-nodes-base.confluence"
    types = [*CAN_NAME_GOOGLE_S_KEY, confluence]
    both = {"googleApi": {"id": GOOGLE}, "slackApi": {"id": "wab-slack-send"}}
    nodes = [{"name": kind, "type": kind, "credentials": both} for kind in types]

    attached = attach_keys({"nodes": nodes}, made)["nodes"]

    got = {n["type"]: n["credentials"] for n in attached if "credentials" in n}
    assert got == {
        SHEETS: {"googleApi": {"id": GOOGLE, "name": "Google Sheets"}},
        confluence: {CONFLUENCE_CLOUD.kind: {"id": lent, "name": "Confluence"}},
    }


@pytest.mark.parametrize("node_type", CAN_NAME_GOOGLE_S_KEY)
def test_any_other_block_that_names_google_s_key_is_a_stop_n8n_would_run_anyway(node_type: str):
    document = {"nodes": [naming_google_s_key(node_type)], "connections": {}}
    stopped = {f.rule for f in platform_stops(document, GOOGLE_S_KEY)}

    assert ("key_for_other_block" in stopped) == (node_type != SHEETS)


TEAMS = "n8n-nodes-base.microsoftTeams"
TEAMS_KEY = "wab-s-0000000005"
MADE_FOR_TEAMS = {TEAMS_KEY: made_key("teams", TEAMS_ACCOUNT.kind, bound=True)}


def test_of_every_block_n8n_serves_only_its_teams_blocks_get_the_teams_key():
    """Microsoft's token may carry access the platform never asked for, and n8n holds a key only
    to a host. So a block that calls any address there, such as HTTP Request, never gets it, and
    nor does n8n's tool that waits for a person's yes (ADR 0071)."""
    named = {TEAMS_ACCOUNT.kind: {"id": TEAMS_KEY, "name": "Microsoft Teams"}}
    picked = {
        "authentication": "predefinedCredentialType",
        "nodeCredentialType": TEAMS_ACCOUNT.kind,
    }
    nodes = [
        {
            "name": kind,
            "type": kind,
            "typeVersion": served["default_version"],
            "position": [0, 0],
            "parameters": picked,
            "credentials": named,
        }
        for kind, served in CATALOGUE["blocks"].items()
    ]
    own = {TEAMS, f"{TEAMS}Tool", f"{TEAMS}Trigger"}
    assert {"n8n-nodes-base.httpRequest", f"{TEAMS}HitlTool", *own} <= {n["type"] for n in nodes}

    attached = attach_keys({"nodes": nodes}, MADE_FOR_TEAMS)["nodes"]
    assert {n["type"] for n in attached if "credentials" in n} == own

    stopped = {
        node["type"]
        for node in nodes
        for found in platform_stops({"nodes": [node], "connections": {}}, MADE_FOR_TEAMS)
        if found.rule == "key_for_other_block"
    }
    assert stopped == {n["type"] for n in nodes} - own


@pytest.mark.anyio
async def test_our_blocks_call_jira_where_the_record_and_n8n_s_key_name_it(sk: Lab):
    """DG13: one row, Jira's System key, names the place a deploy record holds for Jira, the host
    n8n's Jira key may reach and the address our reads call, before an Operator changes it and
    after. The writer account, where approved changes go, is never what our reads use then."""
    keys = platform_keys(sk, {**GIVEN, "jira": SETTINGS_JIRA})
    await keys.adopt()
    await keys.sweep()
    systems = wired(sk, keys)
    called: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        called.append(f"{request.url.scheme}://{request.url.host}")
        return httpx.Response(200, json={"accountId": "a", "name": "bot", "timeZone": "UTC"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    told = SettingsJira("Task", "https://writer.example.test", "https://writer/browse/{key}")
    writer = JiraRestAdapter(
        "https://writer.example.test", "datacenter", JiraAuth.bearer("writer"), client
    )
    jira = SystemJira(keys, told, client, client, writer)

    for renewed in (None, {"domain": "acme-b.atlassian.net", "email": "c@b", "apiToken": "t-1234"}):
        if renewed is not None:
            assert (await sk.put("jira", renewed)).status_code == 200
        held = (await SystemsHeld(systems, {}).held())["Jira"]
        await jira.whoami()
        assert held.address is not None and called[-1] == held.address
        assert "https://writer.example.test" not in called
        n8n_key = sk.n8n.credentials["wab-jira-read"]["data"]
        assert n8n_key["allowedDomains"] == urlsplit(held.address).hostname


def test_every_block_of_a_system_an_admin_adds_gets_its_key_though_it_names_none():
    """A drafter's plan has no place to name a key, so the step failed in its run (K19)."""
    for system in SYSTEMS.values():
        if not isinstance(system.setup, Form):
            continue
        kind = system.setup.kind
        made = {"wab-s-0000000005": made_key(system.id, kind, bound=False)}
        for node_type in system.blocks:
            [block] = attach_keys({"nodes": [{"name": "Use it", "type": node_type}]}, made)["nodes"]
            assert list(block["credentials"]) == [kind], node_type
