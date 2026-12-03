"""A System key reaches only its own system (ADR 0061, section 4, the Fable review of DG9, M3).
n8n lets a generic block, such as HTTP Request, use any key of a type it names and send it to any
host n8n reaches, unless the key's allowed domains hold it to its system's host. So a key goes to
a block outside its own system's blocks only when the platform bound it to its host, and the
checker counts a generic block that names an unbound key as a stop n8n would run anyway."""

from typing import Any

import pytest

from platform_api.orchestration.platform_keys import MadeKey, attach_keys
from platform_api.orchestration.workflow_check import platform_stops

UNBOUND = "wab-s-0000000001"
BOUND = "wab-s-0000000002"
MADE = {
    UNBOUND: MadeKey("pagerDutyApi", frozenset({"n8n-nodes-base.pagerDuty"}), bound=False),
    BOUND: MadeKey("zendeskApi", frozenset({"n8n-nodes-base.zendesk"}), bound=True),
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
