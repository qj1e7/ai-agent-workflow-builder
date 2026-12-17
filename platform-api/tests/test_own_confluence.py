"""A Confluence the company hosts, added on Settings, Systems with an access token (ADR 0078, step
1): the token stays in platform-api, every call goes through the vetted transport and only reads,
an Admin alone saves it, and another address or account pauses the workflows that use it."""

import json
import secrets
import ssl
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta
from ipaddress import ip_address
from typing import Any, cast

import httpx
import pytest

from platform_api import wiring
from platform_api.builder.deploys import Described, SystemPlace, moved_places, place_json
from platform_api.builder.redeploys import _moved  # pyright: ignore[reportPrivateUsage]
from platform_api.builder.sweep import Drifted, what_moved
from platform_api.db import json as jsonb
from platform_api.orchestration.confluence_rest import (
    CANT_READ,
    NAME_IT_BY_ID,
    SYSTEM_TOKEN_REFUSED,
    ConfluencePages,
    ConfluenceRefused,
    ConfluenceRest,
    ConfluenceUnavailable,
)
from platform_api.orchestration.connections import Connections
from platform_api.orchestration.keys_in_use import KeyInUse, KeyUnusable
from platform_api.orchestration.live_check_lines import ConfluencePage, ConfluenceSpace
from platform_api.orchestration.live_checks import LiveChecks, NotChecked
from platform_api.orchestration.n8n_calls import CONFLUENCE_PAGE, NodeOption, ReadRefused
from platform_api.orchestration.platform_addresses import (
    PRIVATE_ADDRESS,
    IpAddress,
    PlatformAddresses,
    VettedTransport,
)
from platform_api.orchestration.system_catalogue import CATALOGUE, OurForm, SystemId
from platform_api.orchestration.system_keys import NOT_FOUND, OWN_ADDRESS
from platform_api.orchestration.systems_history import PointsTo
from platform_api.settings import ConfluencePage as ListedPage
from platform_api.settings import Settings, is_test_environment, settings_from_env
from platform_api.wiring import SystemsHeld
from tests.fake_n8n import FakeN8n
from tests.practice import no_wait
from tests.support import LOCAL_ENV
from tests.test_n8n_lifecycle import made
from tests.test_n8n_versions import Versions, lab
from tests.test_platform_addresses import Network
from tests.test_sweep_takes_off import moving, sweep_of
from tests.test_system_keys import ADDRESSES, ZENDESK, Lab, platform_keys, resolve, sk

__all__ = ["lab", "moving", "sk"]

pytestmark = pytest.mark.anyio

WIKI = "https://wiki.codesparks.example"
USER = {
    "type": "known",
    "username": "wf-reader",
    "userKey": "8a7f808a5c1d2e3f",
    "displayName": "Workflow reader",
}
ONLY_HTTPS = (
    "Use an address that starts with https. Without it, others on the network could read the token."
)
HAS_A_QUERY = (
    "Web address has a ? or a # in it. Put only the address there, without them and what follows."
)
NOT_ATLASSIAN = "The form for Confluence doesn’t ask for a field you sent."
"""The form asks a site at atlassian.net for a service account instead (ADR 0071)."""


def a_token() -> str:
    return f"made-up-{secrets.token_hex(12)}"


def filled(token: str, address: str = WIKI) -> dict[str, str]:
    return {"address": address, "accessToken": token, "tokenEnds": "never"}


async def add(
    sk: Lab, token: str, address: str = WIKI, user: str = "alice", **changed: str
) -> httpx.Response:
    async def answer(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={**USER, **changed})

    sk.outside.answer = answer
    return await sk.put("confluence", filled(token, address), user=user)


def pages_of(
    sk: Lab, settings: ConfluenceRest | None = None, *listed: ListedPage
) -> ConfluencePages:
    return ConfluencePages(listed, settings, keys=sk.keys, vetted=sk.outside.client())


async def a_day_passes(sk: Lab) -> None:
    async with sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET tested_at = %s, checked_at = %s",
            (uow.now - timedelta(days=2), uow.now - timedelta(days=2)),
        )


async def test_the_token_never_goes_into_n8n_when_it_is_saved_checked_swept_or_renewed(sk: Lab):
    first, second = a_token(), a_token()

    added = await add(sk, first)
    checked = await sk.call("alice", "POST", "/api/v1/settings/systems/confluence/check")
    await sk.keys.sweep()
    await a_day_passes(sk)
    await sk.keys.sweep()
    renewed = await add(sk, second)
    await sk.keys.sweep()

    assert [r.status_code for r in (added, checked, renewed)] == [200, 200, 200], added.text
    assert sk.n8n.credentials == {}
    said_to_n8n = "\n".join(sk.n8n.sent)
    assert first not in said_to_n8n and second not in said_to_n8n
    assert WIKI not in said_to_n8n and "confluenceServerToken" not in said_to_n8n
    assert await sk.keys.made() == {}, "so no block in n8n is given it"
    assert await sk.keys.ours() == {}, "and no live workflow in n8n may name it"

    await sk.put("zendesk", ZENDESK)
    assert ZENDESK["apiToken"] in "\n".join(sk.n8n.sent), "a key n8n does get is seen here"


async def test_the_sweep_tests_the_token_each_day_and_takes_a_new_name(sk: Lab):
    await add(sk, a_token())
    await a_day_passes(sk)

    async def renamed(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={**USER, "displayName": "Reader of pages"})

    sk.outside.answer = renamed
    asked = len(sk.outside.seen)
    await sk.keys.sweep()
    await sk.keys.sweep()

    assert len(sk.outside.seen) == asked + 1
    row = await sk.row("confluence")
    assert row is not None and (row["state"], row["account"]) == ("working", "Reader of pages")


def test_n8n_has_no_key_type_of_this_kind_so_it_would_refuse_one():
    setup = CATALOGUE["confluence"].setup
    assert isinstance(setup, OurForm)
    assert setup.kind not in {t["name"] for t in FakeN8n().credential_types}


async def test_a_key_kept_here_under_its_id_in_n8n_is_deleted_there(sk: Lab):
    await add(sk, a_token())
    async with sk.db.connection("orchestration") as conn:
        row = await (await conn.execute("SELECT id FROM orchestration.system_keys")).fetchone()
    assert row is not None
    theirs = sk.n8n.add_credential("somewhere", "httpHeaderAuth")
    sk.n8n.credentials[row["id"]] = {**sk.n8n.credentials.pop(theirs), "id": row["id"]}

    await sk.keys.sweep()

    assert sk.n8n.credentials == {}


async def test_the_form_asks_for_an_address_a_token_and_its_end_and_needs_no_n8n(sk: Lab):
    form = (await sk.call("bob", "GET", "/api/v1/settings/systems/confluence/form")).json()

    fields = [*form["fields"], *form["ways"][1]["fields"]]
    assert [(f["label"], f["kind"], f["required"]) for f in fields] == [
        ("Web address", "text", True),
        ("Access token", "secret", True),
        ("Token end date", "choice", True),
        ("Day it ends", "date", True),
    ]
    assert form["ours_only"] is True
    assert sk.n8n.calls == []


async def test_the_card_says_whose_token_it_is_and_only_what_our_read_block_does(sk: Lab):
    token = a_token()
    saved = await add(sk, token)
    row = await sk.row("confluence")

    assert token not in saved.text
    assert row is not None
    assert (row["address"], row["account"], row["state"]) == (WIKI, "Workflow reader", "working")
    assert (row["reads"], row["changes"], row["ours_only"]) == (["Read Confluence pages"], [], True)
    assert row["notes"] == [
        "Only our own Read block reads it. n8n’s Confluence block can’t reach this server.",
        "Workflows read whatever this key can read, for anyone who builds them. Use a key that "
        "sees only what the team should read.",
        "The token can do all its owner can. Use a shared account with read access only.",
        "Tested against a stand-in, not yet a real Confluence server.",
    ]
    assert await sk.history() == [
        (
            "alice",
            f"Confluence was added at {WIKI}, as Workflow reader (user key 8a7f808a5c1d2e3f).",
        )
    ]


async def test_the_token_is_kept_sealed(sk: Lab):
    token = a_token()
    await add(sk, token)
    async with sk.db.connection("orchestration") as conn:
        row = await (await conn.execute("SELECT * FROM orchestration.system_keys")).fetchone()
    assert row is not None and token not in str(dict(row))


async def test_only_an_admin_saves_or_checks_it(sk: Lab):
    refused = await add(sk, a_token(), user="carol")
    assert refused.status_code == 403
    assert sk.outside.seen == [], "nothing was asked"

    await add(sk, a_token())
    asked = len(sk.outside.seen)
    check = await sk.call("carol", "POST", "/api/v1/settings/systems/confluence/check")
    assert check.status_code == 403
    assert len(sk.outside.seen) == asked


@pytest.mark.parametrize(
    ("address", "says"),
    [
        ("http://wiki.codesparks.example", ONLY_HTTPS),
        ("http://platform-api", OWN_ADDRESS),
        ("https://wiki.codesparks.example/?next=", HAS_A_QUERY),
        ("https://wiki.codesparks.example/#top", HAS_A_QUERY),
        ("http://10.20.0.10", ONLY_HTTPS),
        ("https://codesparks.atlassian.net/wiki", NOT_ATLASSIAN),
        ("codesparks.atlassian.net", NOT_ATLASSIAN),
        ("https://CODESPARKS.Atlassian.NET./wiki", NOT_ATLASSIAN),
        ("http://codesparks.atlassian.net", NOT_ATLASSIAN),
        ("https://atlassian.net", NOT_ATLASSIAN),
        ("https://postgres", OWN_ADDRESS),
        ("https://169.254.169.254", OWN_ADDRESS),
        ("https://sneaky.example.test", NOT_FOUND.format(host="sneaky.example.test")),
        ("https://wiki.unnamed.example", PRIVATE_ADDRESS.format(host="wiki.unnamed.example")),
        ("https://10.20.0.10", PRIVATE_ADDRESS.format(host="10.20.0.10")),
        ("https://[::ffff:10.20.0.10]", PRIVATE_ADDRESS.format(host="::ffff:10.20.0.10")),
        ("ftp://wiki.codesparks.example", "Web address isn’t a web address."),
    ],
)
async def test_an_address_the_token_may_not_go_to_is_refused_before_anything_is_sent(
    sk: Lab, address: str, says: str
):
    refused = await add(sk, a_token(), address)

    assert (refused.status_code, refused.json()["detail"]) == (422, says)
    assert sk.outside.seen == []
    assert await sk.row("confluence") is None


async def test_a_private_host_the_platform_s_settings_name_is_added(sk: Lab):
    added = await add(sk, a_token(), "https://wiki.devnet.example")
    assert added.status_code == 200, added.text


def test_the_private_host_words_say_who_can_allow_it_and_how():
    said = PRIVATE_ADDRESS.format(host="wiki.devnet.example")
    assert "Ask the team that runs the platform" in said and "PRIVATE_SYSTEM_HOSTS" in said


@pytest.mark.parametrize(
    ("address", "taken"),
    [
        ("http://wiki", True),
        ("http://wiki:8400/wiki", True),
        ("http://wiki.codesparks.example", False),
        ("http://10.20.0.10", False),
        ("http://[fd00::1]", False),
        ("http://169090570", False),
    ],
)
async def test_a_test_environment_also_takes_plain_http_to_a_service_of_the_stack(
    sk: Lab, monkeypatch: pytest.MonkeyPatch, address: str, taken: bool
):
    async def stack(host: str) -> frozenset[IpAddress]:
        return frozenset({ip_address("172.18.0.9")}) if host == "wiki" else await resolve(host)

    inside = replace(
        ADDRESSES, resolve=stack, private_hosts=frozenset({"wiki"}), test_environment=True
    )
    monkeypatch.setattr(sk.systems, "_addresses", inside)

    assert ((await add(sk, a_token(), address)).status_code == 200) is taken


def test_a_test_environment_is_one_by_its_address_in_code_alone():
    assert is_test_environment("http://localhost:8080")
    assert not is_test_environment("https://portal.devnet.example")
    assert not is_test_environment("https://localhost.devnet.example")


async def held(sk: Lab) -> Mapping[str, SystemPlace]:
    return await SystemsHeld(sk.systems, {}).held()


async def test_another_account_or_address_pauses_what_uses_it_and_a_new_token_or_name_does_not(
    sk: Lab,
):
    await add(sk, a_token())
    place = (await held(sk))["Confluence"]
    recorded = json.loads(json.dumps(place_json(place)))
    assert recorded == {
        "system": "Confluence",
        "address": WIKI,
        "account": USER["userKey"],
        "account_name": "Workflow reader",
        "needs": [],
    }
    deployed = Described((place,), ())

    await add(sk, a_token())
    assert moved_places(deployed, await held(sk)) == [], "a new token of the same user"
    await add(sk, a_token(), displayName="Somebody else’s old name")
    assert moved_places(deployed, await held(sk)) == [], "a new name of the same user"

    await add(sk, a_token(), userKey="another-user")
    [(was, now)] = moved_places(deployed, await held(sk))
    assert (was.account, now.account) == (USER["userKey"], "another-user"), "the same name"

    await add(sk, a_token(), "https://wiki-b.codesparks.example")
    [(was, now)] = moved_places(deployed, await held(sk))
    assert (was.address, now.address) == (WIKI, "https://wiki-b.codesparks.example")


async def test_a_token_that_becomes_another_user_s_by_the_daily_test_pauses_the_live_workflow(
    sk: Lab, moving: tuple[Versions, dict[str, SystemPlace]]
):
    """Nobody saved anything, so only the test each day sees whose token it is now."""
    v, places = moving
    use_case_id, workflow_id = await made(v.own, on=True)
    await add(sk, a_token())
    places["Confluence"] = (await held(sk))["Confluence"]
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET systems = systems || %s WHERE systems IS NOT NULL",
            (jsonb([place_json(places["Confluence"])]),),
        )
    assert await sweep_of(v.builder.sweep).sweep() == []

    async def someone_else(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={**USER, "userKey": "another-user"})

    sk.outside.answer = someone_else
    await a_day_passes(sk)
    await sk.keys.sweep()
    places["Confluence"] = (await held(sk))["Confluence"]

    assert await sweep_of(v.builder.sweep).sweep() == [
        Drifted(use_case_id, (what_moved(["Confluence"]),))
    ]
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None


async def test_the_form_says_what_adding_pauses_only_where_the_settings_name_a_confluence(sk: Lab):
    async def notes() -> list[str]:
        form = await sk.call("alice", "GET", "/api/v1/settings/systems/confluence/form")
        return form.json()["notes"]

    plain = await notes()
    sk.systems._named_in_settings = frozenset[SystemId]({"confluence"})  # pyright: ignore[reportPrivateUsage]
    assert await notes() == [
        "The platform’s settings name a Confluence already. Adding one here pauses the live "
        "workflows that read it, until they are deployed again.",
        *plain,
    ]

    await add(sk, a_token())
    assert await notes() == plain, "once added, an update pauses nothing by itself"


def test_a_paused_workflow_names_each_account_and_two_of_one_name_by_their_ids():
    def moved(was: tuple[str, str], now: tuple[str, str]) -> tuple[str | None, str | None]:
        a, b = (SystemPlace("Confluence", WIKI, i, account_name=name) for i, name in (was, now))
        view = _moved(a, b)
        return view.was_account, view.account

    assert moved(("8a7f", "Lee"), ("9b8e", "Kim")) == ("Lee", "Kim")
    assert moved(("8a7f", "Lee"), ("9b8e", "Lee")) == ("8a7f", "9b8e")


def test_the_history_reads_back_whose_token_it_was():
    was = PointsTo(WIKI, "8a7f", "Lee, as (the) reader")
    read = PointsTo.read(was.words)
    assert (read, read.account_name) == (was, was.account_name)
    plain = PointsTo("https://acme.zendesk.com", "ops@example.test")
    assert PointsTo.read(plain.words) == plain


PAGE: dict[str, Any] = {
    "id": "4821",
    "title": "Release notes",
    "version": {"number": 3},
    "body": {"storage": {"value": "<p>1.2.14</p>"}},
    "operations": [],
}


def wiki(seen: list[httpx.Request], status: int = 200) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if status != 200:
            return httpx.Response(status, headers={"Location": "https://elsewhere.example/"})
        match request.url.path.rpartition("/rest/api")[2]:
            case "/content/search":
                return httpx.Response(200, json={"results": [PAGE]})
            case "/user/current":
                return httpx.Response(200, json=USER)
            case _:
                return httpx.Response(200, json=PAGE)

    # The client would follow a redirect, so the adapter itself must not.
    return httpx.AsyncClient(transport=httpx.MockTransport(answer), follow_redirects=True)


class Keys:
    def __init__(self, token: str | None, address: str = WIKI) -> None:
        self.token, self.address = token, address

    async def key_now(self, system: str) -> KeyInUse | KeyUnusable | None:
        assert system == "confluence"
        if self.token is None:
            return None
        data = {"address": self.address, "accessToken": self.token}
        return KeyInUse(system, "confluenceServerToken", data, self.address, "8a7f", False)


async def test_every_read_uses_the_key_of_that_moment_and_none_the_settings_confluence():
    """A key on Systems takes the place of the settings file's, and a new one counts at once."""
    plain, vetted = list[httpx.Request](), list[httpx.Request]()
    keys = Keys(None)
    ours = wiki(plain)
    settings = ConfluenceRest("https://old.example/wiki", "Basic old", ours, no_wait)
    listed = (ListedPage("11", "Software inventory"),)
    pages = ConfluencePages(listed, settings, ours, keys=keys, vetted=wiki(vetted))
    assert await pages.find("Software inventory") == "11"
    await pages.read_page("11")
    assert len(plain) == 1

    tokens = [a_token(), a_token()]
    for token in tokens:
        keys.token = token
        read = await pages.read(CONFLUENCE_PAGE, "4821", None)
        assert isinstance(read, list) and read[0]["title"] == "Release notes"

    assert len(plain) == 1, "the settings' Confluence is asked no more"
    assert [r.headers["Authorization"] for r in vetted] == [f"Bearer {t}" for t in tokens]
    assert str(vetted[0].url).startswith(f"{WIKI}/rest/api/content/4821")
    assert await pages.places(CONFLUENCE_PAGE) == [NodeOption("4821", "Release notes")]
    by_title = await pages.read(CONFLUENCE_PAGE, "Software inventory", None)
    assert by_title == ReadRefused(NAME_IT_BY_ID), "that list names pages of another Confluence"


async def test_at_the_address_the_settings_give_the_listed_titles_still_work():
    settings = ConfluenceRest(f"{WIKI}/", "Basic old", wiki([]), no_wait)
    listed = (ListedPage("11", "Software inventory"),)
    pages = ConfluencePages(listed, settings, keys=Keys(a_token()), vetted=wiki([]))
    assert await pages.find("software inventory") == "11"


async def test_whatever_is_asked_of_it_only_gets_are_sent_and_no_redirect_is_followed():
    for status in (200, 302):
        seen = list[httpx.Request]()
        pages = ConfluencePages((), None, keys=Keys(a_token()), vetted=wiki(seen, status))
        await pages.check()
        for ask in (pages.read_page("4821"), pages.reached()):
            try:
                await ask
            except ConfluenceRefused, ConfluenceUnavailable:
                assert status == 302
        await pages.places(CONFLUENCE_PAGE)
        await pages.read(CONFLUENCE_PAGE, "4821", None)
        assert {r.method for r in seen} == {"GET"}
        assert {r.url.host for r in seen} == {"wiki.codesparks.example"}


async def test_the_live_check_asks_it_nothing_and_says_n8n_s_block_cant_reach_it(sk: Lab):
    seen = list[httpx.Request]()
    pages = ConfluencePages((), None, keys=Keys(a_token()), vetted=wiki(seen))

    async def no_jira() -> None:
        return None

    live = LiveChecks(sk.db, cast(Any, None), no_jira, pages, sleep=no_wait)
    checked = await live.check(
        [ConfluencePage(("Update",), "4821"), ConfluenceSpace(("Add",), "OPS")]
    )

    says = "Not checked. n8n’s Confluence block can’t reach this server. Use our Read block."
    assert [result for _, result in checked.readings] == [NotChecked(says)] * 2
    assert seen == []


async def test_a_key_the_platform_can_t_open_reads_nothing_anywhere():
    class Unusable:
        async def key_now(self, system: str) -> KeyUnusable:
            return KeyUnusable(system)

    plain = list[httpx.Request]()
    settings = ConfluenceRest("https://old.example/wiki", "Basic old", wiki(plain), no_wait)
    pages = ConfluencePages((), settings, keys=Unusable(), vetted=wiki(plain))

    with pytest.raises(ConfluenceRefused) as refused:
        await pages.read_page("4821")
    assert str(refused.value) == CANT_READ
    assert plain == []


async def test_a_refused_token_names_where_an_admin_puts_a_new_one():
    pages = ConfluencePages((), None, keys=Keys(a_token()), vetted=wiki([], 401))
    with pytest.raises(ConfluenceRefused) as refused:
        await pages.read_page("4821")
    assert str(refused.value) == SYSTEM_TOKEN_REFUSED


@pytest.mark.parametrize(
    "now_at",
    ["172.18.0.4", "127.0.0.1", "169.254.169.254", "10.20.0.11", "192.168.1.4"],
    ids=["the-platform", "this-machine", "metadata", "private", "private-ip-192"],
)
async def test_an_address_that_later_leads_inside_gets_no_token_at_a_test_or_a_read(
    sk: Lab, now_at: str
):
    await add(sk, a_token())

    async def moved(host: str) -> frozenset[IpAddress]:
        if host == "wiki.codesparks.example":
            return frozenset({ip_address(now_at)})
        return await resolve(host)

    network = Network()
    inside = replace(ADDRESSES, resolve=moved)
    client = httpx.AsyncClient(transport=VettedTransport(inside, network))
    keys = platform_keys(sk, {}, client)
    pages = ConfluencePages((), None, keys=keys, vetted=client)

    await keys.check("confluence")
    with pytest.raises((ConfluenceRefused, ConfluenceUnavailable)):
        await pages.read_page("4821")
    assert network.connected == []


async def test_a_page_read_says_what_to_do_about_an_address_now_on_a_private_network():
    client = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, Network()))
    keys = Keys(a_token(), "https://wiki.unnamed.example")
    pages = ConfluencePages((), None, keys=keys, vetted=client)
    with pytest.raises(ConfluenceRefused, match="PRIVATE_SYSTEM_HOSTS"):
        await pages.read_page("4821")
    assert await pages.check() == "address_refused"


async def test_a_private_host_the_settings_name_is_called():
    network = Network()
    client = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, network))
    await client.get("https://wiki.devnet.example/rest/api/user/current")
    assert network.connected == [("10.20.0.10", 443)]


async def test_the_app_s_own_client_refuses_an_unnamed_private_host(
    monkeypatch: pytest.MonkeyPatch,
):
    """Also one the settings give another system's key, since an Admin typed this address."""

    def addresses(_: Settings) -> PlatformAddresses:
        return replace(ADDRESSES, settings_hosts=frozenset({"wiki.unnamed.example"}))

    monkeypatch.setattr(wiring, "platform_addresses", addresses)
    async with wiring.typed_address_client(settings_from_env(LOCAL_ENV), 1.0) as client:
        with pytest.raises(httpx.ConnectError, match="PRIVATE_SYSTEM_HOSTS"):
            await client.get("https://wiki.unnamed.example/rest/api/user/current")


async def test_a_certificate_the_platform_doesn_t_trust_is_said_as_such(sk: Lab):
    async def untrusted(request: httpx.Request) -> httpx.Response:
        refused = httpx.ConnectError("TLS", request=request)
        raise refused from ssl.SSLCertVerificationError("self-signed certificate")

    sk.outside.answer = untrusted
    tried = await sk.put("confluence", filled(a_token()))

    assert (tried.status_code, tried.json()["detail"]) == (
        503,
        "Confluence answered with a certificate the platform doesn’t trust, so the key wasn’t "
        "sent. If your company makes its own certificates, ask the team that runs the platform to "
        "add them to COMPANY_CERTIFICATES in the platform’s settings.",
    )


async def test_home_says_confluence_is_not_set_up_until_an_admin_adds_one(sk: Lab):
    """The connection follows the key: an Admin adds Confluence while the platform runs."""
    entry = wiring.confluence_entry(settings_from_env(LOCAL_ENV), pages_of(sk))
    connections = Connections(sk.db, [entry])

    [before] = await connections.view()
    assert (before.state, before.fix) == (
        "not_set_up",
        "An Admin can add it under Settings, Systems.",
    )
    await add(sk, a_token())
    [after] = await connections.view()
    assert after.state == "working"
