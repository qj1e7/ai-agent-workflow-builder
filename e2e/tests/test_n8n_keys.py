"""The platform's keys in n8n, on the real n8n (ENGINE-PLAN E16, E17, ADR 0045 as amended): the
platform makes its Jira, GitHub and Slack keys in its own project; a member sees none of them; a
key a member adds is gone within a minute; and each answer spike P8 needs is printed as it is
observed. The platform makes no member account in its n8n (ADR 0058, decision 5), so the member
here is one n8n's owner invited by hand, as anyone who reached the owner could."""

import json
import os

import httpx
from harness import N8N_OWNER, Api, Json
from test_n8n_versions import Member

MOCK_SLACK = os.environ.get("MOCK_SLACK_URL", "http://mock-slack:8500")
PLATFORM_KEYS = {"wab-jira-read", "wab-github-read", "wab-slack-send"}
CHANNEL = "C0E2E16"


def observed(question: str, answer: object) -> None:
    """One line of spike P8's evidence, as the e2e log shows it."""
    print(f"P8 OBSERVED {question}: {json.dumps(answer, default=str)}")


def keys_in_n8n() -> dict[str, Json]:
    """Every key n8n holds, as its owner lists them, by id."""
    listed: list[Json] = N8N_OWNER.call("GET", "/credentials")
    return {str(key["id"]): key for key in listed}


def platform_keys(api: Api) -> dict[str, Json]:
    def made() -> dict[str, Json] | None:
        held = keys_in_n8n()
        return held if set(held) >= PLATFORM_KEYS else None

    return api.poll("the platform to make its Jira, GitHub and Slack keys in n8n", made)


def sent_to_slack() -> list[Json]:
    answer = httpx.get(f"{MOCK_SLACK}/_sent", timeout=10)
    answer.raise_for_status()
    return list(answer.json()["sent"])


def test_member_cannot_select_platform_credential(api: Api):
    platform_keys(api)
    gina = Member("Gina")
    listed: list[Json] = gina.call("GET", "/credentials")
    offered = {str(key["id"]) for key in listed}
    observed("what a member's editor lists", sorted(offered))
    assert not offered & PLATFORM_KEYS, "none of the platform's keys is offered in a member's space"
    for key in PLATFORM_KEYS:
        status = gina.client.get(f"/rest/credentials/{key}").status_code
        observed(f"a member reads the platform's key {key}", status)
        assert status in (403, 404)


def test_type_availability_policies_are_licensed_only(api: Api):
    """Spike P8: n8n's credential and node type policies would replace the sweep, if the free
    edition had them."""
    for path in ("/credential-type-policies/instance", "/node-type-policies/instance"):
        answer = N8N_OWNER.send("GET", f"/rest{path}")
        observed(f"GET /rest{path} on the free edition", (answer.status_code, answer.text[:200]))
        assert answer.status_code in (403, 404), "a licensed feature, off on the free edition"


def test_foreign_credential_is_removed(api: Api):
    platform_keys(api)
    hana = Member("Hana")
    hers = hana.call(
        "POST", "/credentials", {"name": "Mine", "type": "slackApi", "data": {"accessToken": "x"}}
    )
    hers_id = str(hers["id"])
    assert hers_id in keys_in_n8n()
    api.poll(
        "the credential sweep to remove a key a member added", lambda: hers_id not in keys_in_n8n()
    )
    observed("a member's key is removed", True)
    still = keys_in_n8n()
    assert set(still) >= PLATFORM_KEYS, "the platform's own keys stay"
