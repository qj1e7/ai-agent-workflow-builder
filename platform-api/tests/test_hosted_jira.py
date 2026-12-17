"""A Jira the company hosts, added on Settings, Systems with a personal access token (ADR 0079).
The address picks the form, the token's own user is the account, n8n alone holds the token beside
our database, and a step n8n can't do on such a Jira waits at Deploy to live."""

import json
import secrets
from typing import Any

import httpx
import pytest

from platform_api.builder.deploys import Described, SystemPlace, moved_places, place_json
from platform_api.builder.sweep import Drifted, what_moved
from platform_api.orchestration.hosted_jira import cant_there
from platform_api.orchestration.keys_in_use import KeyInUse
from platform_api.orchestration.platform_addresses import PRIVATE_ADDRESS
from platform_api.orchestration.platform_keys import MadeKey, attach_keys, made_key
from platform_api.orchestration.system_jira import DATA_CENTER, SettingsJira, reading
from platform_api.orchestration.system_keys import WRITER_TOKEN
from platform_api.settings import KeySystem, N8nKey
from platform_api.wiring import SystemsHeld
from tests.test_n8n_lifecycle import made
from tests.test_n8n_versions import Versions, lab
from tests.test_own_confluence import ONLY_HTTPS
from tests.test_sweep_takes_off import moving, sweep_of
from tests.test_system_keys import (
    GIVEN,
    NAMES,
    PRACTICE_JIRA,
    PRACTICE_KEY,
    WORKS,
    Lab,
    platform_keys,
    sk,
    wired,
)

__all__ = ["lab", "moving", "sk"]

pytestmark = pytest.mark.anyio

JIRA = "https://jira.codesparks.example"
USER = WORKS["/rest/api/2/myself"]
FORM = "/api/v1/settings/systems/jira/form"


def a_token() -> str:
    return f"made-up-{secrets.token_hex(12)}"


async def add(
    sk: Lab, token: str, address: str = JIRA, status: int = 200, **changed: str
) -> httpx.Response:
    async def answer(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={**USER, **changed} if status == 200 else {})

    sk.outside.answer = answer
    fields = {"domain": address, "personalAccessToken": token, "tokenEnds": "never"}
    return await sk.put("jira", fields)


def jira_key(sk: Lab) -> dict[str, Any]:
    [key] = sk.n8n.credentials.values()
    return key


async def test_the_address_picks_what_jira_s_form_asks(sk: Lab):
    form = (await sk.call("bob", "GET", FORM)).json()

    assert [(f["name"], f["label"]) for f in form["fields"]] == [("domain", "Web address")]
    asked = {way["at"]: [f["label"] for f in way["fields"]] for way in form["ways"]}
    cloud = ["Email", "API Token"]
    assert asked == {
        "atlassian.net": cloud,
        "jira.com": cloud,
        "api.atlassian.com": cloud,
        None: ["Personal Access Token", "Token end date", "Day it ends"],
    }
    assert form["ways"][-1]["notes"] == [
        "Workflows read whatever this key can read, for anyone who builds them. Use a key that "
        "sees only what the team should read.",
        "The token can do all its owner can. Use a shared account that can do only what workflows "
        "need.",
        "It needs Jira 8.14 or later. For Jira Cloud, use its atlassian.net address.",
        "Tested against a stand-in, not yet a real Jira your company hosts.",
    ]


async def test_the_token_is_tested_then_n8n_holds_it_for_that_jira_alone_and_no_answer_shows_it(
    sk: Lab, caplog: pytest.LogCaptureFixture
):
    token = a_token()

    saved = await add(sk, token)

    assert saved.status_code == 200, saved.text
    [asked] = sk.outside.seen
    assert (asked.method, str(asked.url)) == ("GET", f"{JIRA}/rest/api/2/myself")
    assert asked.headers["Authorization"] == f"Bearer {token}"
    key = jira_key(sk)
    assert key["type"] == "jiraSoftwareServerPatApi"
    assert key["data"] == {
        "domain": JIRA,
        "personalAccessToken": token,
        "allowedHttpRequestDomains": "domains",
        "allowedDomains": "jira.codesparks.example",
    }
    row = await sk.row("jira")
    assert row is not None
    assert (row["address"], row["account"], row["state"]) == (JIRA, "Workflow reader", "working")
    assert (row["key_ends"], row["ours_only"]) == ("never", False)
    assert "Tested against a stand-in, not yet a real Jira your company hosts." in row["notes"]
    assert await sk.history() == [
        ("alice", f"Jira was added at {JIRA}, as Workflow reader (user key JIRAUSER10100).")
    ]
    async with sk.db.connection("orchestration") as conn:
        kept = await (await conn.execute("SELECT * FROM orchestration.system_keys")).fetchall()
    assert token not in f"{saved.text} {row} {kept} {caplog.text}"


async def test_our_reads_use_it_as_data_center_s_api(sk: Lab):
    token = a_token()
    await add(sk, token)

    key = await sk.keys.in_use("jira")

    assert isinstance(key, KeyInUse)
    seen: list[httpx.Request] = []

    async def jira(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"key": "SUP", "name": "Support"}])

    client = httpx.AsyncClient(transport=httpx.MockTransport(jira))
    reads = reading(key, SettingsJira("Task", "https://other.example", "x/{key}"), client)
    assert [p.key for p in await reads.projects()] == ["SUP"]
    assert str(seen[0].url) == f"{JIRA}/rest/api/2/project"
    assert seen[0].headers["Authorization"] == f"Bearer {token}"
    assert reads.browse_url("SUP-1") == f"{JIRA}/browse/SUP-1"


async def test_another_user_or_address_is_another_account_and_a_new_token_or_name_is_not(sk: Lab):
    async def held() -> dict[str, SystemPlace]:
        return dict(await SystemsHeld(sk.systems, {}).held())

    await add(sk, a_token())
    place = (await held())["Jira"]
    assert json.loads(json.dumps(place_json(place)))["account"] == "JIRAUSER10100"
    deployed = Described((place,), ())

    await add(sk, a_token(), name="renamed", displayName="Reader of tickets")
    assert moved_places(deployed, await held()) == [], "the same user, renamed"
    await add(sk, a_token(), key="JIRAUSER10200")
    [(was, now)] = moved_places(deployed, await held())
    assert (was.account, now.account) == ("JIRAUSER10100", "JIRAUSER10200"), "the same name"
    await add(sk, a_token(), "https://jira-b.codesparks.example")
    [(was, now)] = moved_places(deployed, await held())
    assert (was.address, now.address) == (JIRA, "https://jira-b.codesparks.example")


async def test_cloud_to_hosted_and_back_keeps_one_key_and_pauses_what_was_live(
    sk: Lab, moving: tuple[Versions, dict[str, SystemPlace]]
):
    """One Jira at a time (ADR 0079, section 1): the new key takes the old one's place in n8n and
    in our database, whichever way it goes."""
    v, places = moving
    old, token, new = a_token(), a_token(), a_token()

    async def cloud(api_token: str) -> httpx.Response:
        sk.outside.answer = None
        email = "workflows@codesparks.example"
        return await sk.put(
            "jira", {"domain": "acme.atlassian.net", "email": email, "apiToken": api_token}
        )

    async def pauses(saved: httpx.Response, use_case_id: str, workflow_id: str) -> None:
        assert saved.status_code == 200, saved.text
        places["Jira"] = (await SystemsHeld(sk.systems, {}).held())["Jira"]
        drifted = await sweep_of(v.builder.sweep).sweep()
        assert Drifted(use_case_id, (what_moved(["Jira"]),)) in drifted
        assert v.n8n.workflows[workflow_id]["activeVersionId"] is None

    async def only(kind: str, secret: str) -> None:
        key = jira_key(sk)
        assert key["type"] == kind
        assert secret in key["data"].values()
        kept = await sk.keys.in_use("jira")
        assert isinstance(kept, KeyInUse)
        for gone in {old, token, new} - {secret}:
            assert gone not in f"{sk.n8n.credentials} {kept.data}"

    first = await cloud(old)
    assert first.status_code == 200, first.text
    places["Jira"] = (await SystemsHeld(sk.systems, {}).held())["Jira"]
    live_on_cloud = await made(v.own, on=True)
    assert await sweep_of(v.builder.sweep).sweep() == []

    await pauses(await add(sk, token), *live_on_cloud)
    await only(DATA_CENTER, token)
    live_on_hosted = await made(v.own, on=True)

    await pauses(await cloud(new), *live_on_hosted)
    await only("jiraSoftwareCloudApi", new)


async def test_a_refused_token_or_one_with_no_user_key_saves_nothing(sk: Lab):
    token = a_token()
    refused = await add(sk, token, status=401)
    nobody = await add(sk, token, key="")
    unclear = await add(sk, token, status=302)

    assert refused.json()["detail"] == (
        "Jira didn’t accept this token. It is wrong, has expired or was turned off. Make a new "
        "one in Jira, in the account’s profile."
    )
    assert nobody.json()["detail"] == (
        "Jira took the token but didn’t give its user’s key, so it can’t be connected here."
    )
    assert {a.status_code for a in (refused, nobody, unclear)} == {422, 503}
    assert await sk.row("jira") is None
    assert sk.n8n.credentials == {}


async def test_n8n_must_reach_that_jira_too(sk: Lab):
    sk.n8n.test_answer = lambda _: ("Error", "connect ECONNREFUSED")

    refused = await add(sk, a_token())

    assert refused.status_code == 422
    assert await sk.row("jira") is None


@pytest.mark.parametrize(
    ("address", "said"),
    [
        ("http://jira.codesparks.example", ONLY_HTTPS),
        ("http://jira", ONLY_HTTPS),
        ("https://jira.unnamed.example", PRIVATE_ADDRESS.format(host="jira.unnamed.example")),
    ],
)
async def test_plain_http_or_an_unnamed_private_host_gets_no_token(
    sk: Lab, address: str, said: str, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setitem(NAMES, "jira", "140.82.112.23")

    refused = await add(sk, a_token(), address)

    assert (refused.status_code, refused.json()["detail"]) == (422, said)
    assert (sk.outside.seen, sk.n8n.credentials) == ([], {})


async def test_the_writer_s_token_is_refused_here_too(sk: Lab):
    writer = a_token()
    wired(sk, sk.keys, jira_writer_token=writer)

    refused = await add(sk, writer)

    assert (refused.status_code, refused.json()["detail"]) == (422, WRITER_TOKEN)
    assert writer not in refused.text


async def test_a_cloud_key_s_field_is_refused_at_a_hosted_jira_and_the_other_way(sk: Lab):
    said = "The form for Jira doesn’t ask for a field you sent."
    hosted = await sk.put("jira", {"domain": JIRA, "email": "a@b", "apiToken": a_token()})
    cloud = await sk.put("jira", {"domain": "acme.atlassian.net", "personalAccessToken": a_token()})

    assert [hosted.json()["detail"], cloud.json()["detail"]] == [said, said]


async def test_an_update_starts_from_the_address_and_never_puts_a_user_key_in_email(sk: Lab):
    await add(sk, a_token())

    form = (await sk.call("alice", "GET", FORM)).json()

    assert form["fields"][0]["default"] == JIRA
    assert {f["name"]: f["default"] for way in form["ways"] for f in way["fields"]} == {
        "email": None,
        "apiToken": None,
        "personalAccessToken": None,
        "tokenEnds": None,
        "tokenEndsOn": None,
    }


async def test_the_practice_jira_s_own_key_still_works_and_names_no_account(sk: Lab):
    """Its address is the platform's own, which our guarded client never calls, so n8n's test
    alone says whether its key works."""
    given: dict[KeySystem, N8nKey] = {**GIVEN, "jira": PRACTICE_KEY}
    keys = platform_keys(sk, given)
    await keys.adopt()
    await keys.sweep()
    systems = wired(sk, keys)

    checked = await systems.check("jira")

    assert checked is not None and not isinstance(checked, str)
    assert (await systems.places())["Jira"] == (PRACTICE_JIRA, None)
    assert not [r for r in sk.outside.seen if r.url.path.endswith("/myself")]
    row = await sk.row("jira")
    assert row is not None and row["state"] == "working"


@pytest.mark.parametrize("block", ["jira", "jiraTool", "jiraTrigger"])
@pytest.mark.parametrize(
    ("kind", "version"), [(DATA_CENTER, "serverPat"), ("jiraSoftwareCloudApi", "cloud")]
)
def test_each_of_n8n_s_jira_blocks_gets_the_key_and_its_version(
    block: str, kind: str, version: str
):
    made: dict[str, MadeKey] = {"wab-jira-read": made_key("jira", kind, bound=True)}
    other = "cloud" if version == "serverPat" else "serverPat"
    node = {"name": "J", "type": f"n8n-nodes-base.{block}", "parameters": {"jiraVersion": other}}

    [attached] = attach_keys({"nodes": [node]}, made)["nodes"]

    assert attached["credentials"] == {kind: {"id": "wab-jira-read", "name": "Jira"}}
    assert attached["parameters"]["jiraVersion"] == version


def step(name: str, block: str = "jira", **parameters: Any) -> dict[str, Any]:
    return {"name": name, "type": f"n8n-nodes-base.{block}", "parameters": parameters}


LABELS = (
    "“{name}” sets labels, and n8n leaves them out on a Jira your company hosts. Take the labels "
    "out."
)
PERSON = "“{name}” looks up or deletes a person, which n8n can’t do on a Jira your company hosts."
CHANGELOG = (
    "“{name}” reads a ticket’s changelog, which n8n can’t do on a Jira your company hosts. Use Get "
    "an issue, with changelog under Expand."
)
PEOPLE = (
    "“{name}” emails people by name, which n8n can’t do on a Jira your company hosts. Pick a "
    "group, the assignee or the reporter."
)


@pytest.mark.parametrize(
    ("node", "said"),
    [
        (step("New", additionalFields={"labels": ["a"]}), LABELS),
        (step("New", operation="create", additionalFields={"serverLabels": ["a"]}), LABELS),
        (step("Edit", operation="update", updateFields={"labels": ["a"]}), LABELS),
        (step("Who", resource="user", operation="get"), PERSON),
        (step("Gone", "jiraTool", resource="user", operation="delete"), PERSON),
        (step("Past", operation="changelog"), CHANGELOG),
        (
            step(
                "Mail",
                operation="notify",
                notificationRecipientsUi={"notificationRecipientsValues": {"users": ["x"]}},
            ),
            PEOPLE,
        ),
        (step("New", additionalFields={"assignee": "ann", "labels": []}), None),
        (step("Edit", operation="update", updateFields={"summary": "s"}), None),
        (step("Find", operation="getAll"), None),
        (step("Add", resource="user", operation="create"), None),
        (
            step("Raw", operation="notify", jsonParameters=True, notificationRecipientsUi={}),
            None,
        ),
        ({**step("Off", operation="changelog"), "disabled": True}, None),
        (step("Other", "github", operation="changelog"), None),
    ],
)
def test_a_step_n8n_cant_do_on_a_hosted_jira_says_so_and_what_to_do(
    node: dict[str, Any], said: str | None
):
    expected = [] if said is None else [said.format(name=node["name"])]
    assert cant_there({"nodes": [node]}) == expected
