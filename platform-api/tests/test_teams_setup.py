"""ADR 0063: Admins (ADR 0069) connect Teams on Settings, Systems. The three addresses, the two
channel names and the email list are one setup, sealed by the vault port, never shown, logged or
echoed, and saved only after the flow takes a test post. Every address here is an example host."""

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

import platform_api
from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.db import Database
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.people_store import People
from platform_api.orchestration.platform_addresses import (
    IpAddress,
    PlatformAddresses,
    VettedTransport,
)
from platform_api.orchestration.teams_flows import read_flow
from platform_api.orchestration.teams_setup import (
    Connected,
    DeployTeams,
    FlowPoster,
    NotConnected,
    Refused,
    Saved,
    TeamsGiven,
    TeamsSetup,
)
from tests.support import ALICE, CAROL, LOCAL_ENV

pytestmark = pytest.mark.anyio

HOST = "0123abcd.01.environment.api.powerplatform.example"
HOSTS = frozenset({HOST})
SECRET = "teams-setup-test-secret"


def flow(flow_id: str, sig: str = "s3cr3t-sig") -> str:
    return (
        f"https://{HOST}/powerautomate/automations/direct/workflows/{flow_id}"
        f"/triggers/manual/paths/invoke?api-version=1&sv=1.0&sig={sig}"
    )


A = "aaaa0000-0000-0000-0000-00000000a1b2"
B = "bbbb0000-0000-0000-0000-00000000c3d4"
C = "cccc0000-0000-0000-0000-00000000e5f6"
NAMES = {
    HOST: "93.184.216.40",
    "inside.environment.example": "172.18.0.4",
    "platform-api": "172.18.0.2",
    "n8n": "172.18.0.3",
    "postgres": "172.18.0.4",
}


async def resolve(host: str) -> frozenset[IpAddress]:
    found = NAMES.get(host)
    return frozenset() if found is None else frozenset({ip_address(found)})


ADDRESSES = PlatformAddresses(frozenset({"platform-api", "n8n", "postgres"}), resolve=resolve)
SECRETS = ("s3cr3t-sig", "other-sig", "/triggers/manual/paths/invoke", "sig=")
"""No part of an address beyond its host may show anywhere."""


@dataclass
class Flow:
    """The team's flow in Power Automate, as a test sees it."""

    status: int = 202
    posts: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    during: Callable[[], Awaitable[None]] | None = None
    error: Exception | None = None

    async def handle(self, request: httpx.Request) -> httpx.Response:
        if self.during is not None:
            await self.during()
        if self.error is not None:
            raise self.error
        self.posts.append((str(request.url), json.loads(request.content)))
        return httpx.Response(self.status, json={"echo": str(request.url)})


@dataclass
class Lab:
    db: Database
    people: People
    flow: Flow
    setup: TeamsSetup
    client: httpx.AsyncClient
    app: FastAPI

    async def call(
        self, user: str | None, method: str, path: str, body: Any = None
    ) -> httpx.Response:
        headers = {} if user is None else {"X-Dev-User": user}
        return await self.client.request(method, path, headers=headers, json=body)

    async def save(self, kind: str, user: str = "alice", **body: Any) -> httpx.Response:
        return await self.call(user, "PUT", f"/api/v1/settings/teams/{kind}", body)

    async def view(self, user: str = "carol") -> dict[str, Any]:
        return (await self.call(user, "GET", "/api/v1/settings/teams")).json()

    async def row(self, kind: str) -> dict[str, Any]:
        return next(r for r in (await self.view())["rows"] if r["kind"] == kind)

    async def history(self) -> list[str]:
        changes = (await self.call("bob", "GET", "/api/v1/settings/history")).json()["changes"]
        return [c["summary"] for c in reversed(changes) if c["area"] == "systems"]

    async def a_minute_later(self) -> None:
        async with self.db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.teams_test_posts SET at = at - interval '61 seconds'"
            )


def teams_setup(
    db: Database,
    people: People,
    poster: FlowPoster,
    deploy: DeployTeams | None = None,
    hosts: frozenset[str] = HOSTS,
    domains: frozenset[str] = frozenset({"example.test"}),
    secret: str | None = SECRET,
) -> TeamsSetup:
    return TeamsSetup(
        db,
        None if secret is None else KeyBox(secret),
        ADDRESSES,
        people,
        deploy or DeployTeams(None, None, None, "CODESparks Ops", ()),
        hosts,
        domains,
        poster,
    )


async def lab_for(db: Database, setup: TeamsSetup, people: People, flow: Flow) -> Lab:
    app = create_app(LOCAL_ENV)
    app.state.people = people
    app.state.teams_setup = setup
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return Lab(db, people, flow, setup, client, app)


@pytest.fixture
async def ts(db: Database) -> AsyncIterator[Lab]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    found = Flow()
    setup = teams_setup(db, people, FlowPoster(httpx.MockTransport(found.handle)))
    lab = await lab_for(db, setup, people, found)
    async with lab.client:
        yield lab


def shows_nothing(*texts: str) -> None:
    for text in texts:
        for secret in SECRETS:
            assert secret not in text, f"{secret!r} showed in {text[:200]!r}"


async def test_any_admin_saves_each_address_and_nothing_ever_shows_it(
    ts: Lab, caplog: pytest.LogCaptureFixture
):
    """Tests 1 and 5: after a save of each address, the API's answers, the history and every log
    line at every level, httpx's included, hold no part of it beyond its host."""
    caplog.set_level(logging.DEBUG)
    for name in ("httpx", "httpcore", "platform_api"):
        logging.getLogger(name).setLevel(logging.DEBUG)

    approvals = await ts.save("approvals", address=flow(A), channel="CODESparks Ops")
    tell = await ts.save(
        "tell",
        user="bob",
        address=flow(B),
        channel="CODESparks Ops",
        email_to=["ana@example.test"],
    )
    await ts.a_minute_later()
    requests = await ts.save("requests", address=flow(C))

    assert [r.status_code for r in (approvals, tell, requests)] == [200, 200, 200], tell.text
    assert approvals.json()["said"] == "Sent a test post. Check CODESparks Ops."
    assert tell.json()["said"] == "Sent a test post. Check CODESparks Ops and your inbox."
    view = await ts.call("carol", "GET", "/api/v1/settings/teams")
    shows_nothing(approvals.text, tell.text, requests.text, view.text)
    rows = {r["kind"]: r for r in view.json()["rows"]}
    assert (rows["approvals"]["flow"], rows["approvals"]["connected_by"]) == ("a1b2", "Alice")
    assert (rows["tell"]["flow"], rows["tell"]["email_to"]) == ("c3d4", ["ana@example.test"])
    assert rows["requests"]["state"] == "connected"
    history = await ts.history()
    assert history == [
        "Alice connected approval requests through flow …a1b2, in CODESparks Ops.",
        "Bob connected Tell posts through flow …c3d4, in CODESparks Ops.",
        "Bob changed the email list. Added: ana@example.test.",
        "Alice connected team requests through flow …e5f6.",
    ]
    shows_nothing(*history, *(r.getMessage() for r in caplog.records))
    async with ts.db.transaction("orchestration") as uow:
        sealed = [
            r["sealed"]
            for r in await (
                await uow.conn.execute("SELECT sealed FROM orchestration.teams_posts")
            ).fetchall()
        ]
    shows_nothing(*sealed)
    assert {KeyBox(SECRET).open(s) for s in sealed} == {
        read_flow(flow(i), HOSTS).url  # type: ignore[union-attr]
        for i in (A, B, C)
    }
    assert {KeyBox("another-secret").open(s) for s in sealed} == {None}, "only the key opens it"


async def test_the_test_post_holds_only_our_fixed_words_and_emails_only_for_tell_posts(ts: Lab):
    await ts.save("approvals", address=flow(A))
    await ts.save("tell", user="bob", address=flow(B), email_to=["ana@example.test"])
    await ts.a_minute_later()
    await ts.save("tell", address=flow(B, "other-sig"), email_to=[])

    [(to_a, first), (to_b, second), (_, third)] = ts.flow.posts
    assert to_a == read_flow(flow(A), HOSTS).url  # type: ignore[union-attr]
    assert to_b == read_flow(flow(B), HOSTS).url  # type: ignore[union-attr]
    assert "emailTo" not in first and "emailTo" not in third
    assert (second["emailTo"], second["emailSubject"]) == (
        "ana@example.test",
        "A test from AI Workflow Builder",
    )
    card = first["attachments"][0]["content"]
    assert [b["text"] for b in card["body"]] == [
        "A test post from AI Workflow Builder.",
        "Teams posts are connected here. No action needed.",
    ]
    assert "actions" not in card or card["actions"] == []


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (404, "The flow didn’t take the test post (404). Nothing changed."),
        (302, "The flow didn’t take the test post (302). Nothing changed."),
        (500, "The flow didn’t take the test post (500). Nothing changed."),
        (
            httpx.ConnectTimeout("no"),
            "The flow didn’t take the test post (no answer). Nothing changed.",
        ),
        (
            httpx.ConnectError("refused"),
            "The flow didn’t take the test post (no answer). Nothing changed.",
        ),
    ],
)
async def test_a_flow_that_doesnt_take_the_test_post_saves_nothing(
    ts: Lab, caplog: pytest.LogCaptureFixture, answer: int | Exception, said: str
):
    caplog.set_level(logging.DEBUG)
    if isinstance(answer, int):
        ts.flow.status = answer
    else:
        ts.flow.error = answer

    refused = await ts.save("tell", address=flow(B), email_to=["ana@example.test"])

    assert (refused.status_code, refused.json()["detail"]) == (422, said)
    assert (await ts.row("tell"))["state"] == "not_connected"
    assert await ts.history() == []
    shows_nothing(refused.text, *(r.getMessage() for r in caplog.records))
    assert "echo" not in refused.text, "the flow's answer appears nowhere"


async def test_a_second_test_post_within_a_minute_is_refused_and_posts_nothing(ts: Lab):
    assert (await ts.save("approvals", address=flow(A))).status_code == 200
    again = await ts.save("approvals", address=flow(A, "other-sig"))

    assert (again.status_code, again.json()["detail"]) == (
        429,
        "Wait a minute before the next test post.",
    )
    assert len(ts.flow.posts) == 1
    shows_nothing(again.text)


@pytest.mark.parametrize(
    "body",
    [
        {"address": [flow(A)]},
        {"address": {"url": flow(A)}},
        {"address": flow(A), "channel": ["x"]},
        {"address": flow(A), "email_to": "ana@example.test", "confirm": "maybe"},
        {"address": flow(A), "extra": flow(A)},
        [flow(A)],
    ],
)
async def test_fastapis_422_never_echoes_an_address(ts: Lab, body: Any):
    refused = await ts.call("alice", "PUT", "/api/v1/settings/teams/tell", body)
    assert refused.status_code == 422
    shows_nothing(refused.text)
    assert HOST not in refused.text


async def test_every_refusal_names_no_address(ts: Lab, caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)
    shapes = [
        flow(A).replace(HOST, "9999ffff.02.environment.api.powerplatform.example"),
        f"https://{HOST}/workflows/aaaa/triggers/../../bbbb/triggers/manual/paths/invoke?sig=s3cr3t-sig",
        flow(A).replace("https://", "http://"),
    ]
    for address in shapes:
        refused = await ts.save("approvals", address=address)
        assert (refused.status_code, refused.json()["detail"]) == (
            422,
            "That isn’t your team’s Power Automate flow address.",
        )
        shows_nothing(refused.text)
    for pasted, words in [
        ([flow(A)], "One line isn’t an email."),
        ([f"{flow(A)}@elsewhere.example"], "One line isn’t at a domain the team may email."),
        (["s3cr3t-sig" * 9], "One line isn’t an email."),
    ]:
        refused = await ts.save("tell", address=flow(B), email_to=pasted)
        assert (refused.status_code, refused.json()["detail"]) == (422, words)
        shows_nothing(refused.text)
    assert ts.flow.posts == []
    shows_nothing(*(r.getMessage() for r in caplog.records))
    assert any("refused" in r.getMessage() for r in caplog.records), "a refusal is logged with who"


async def test_only_an_admin_saves_and_one_who_loses_the_role_during_the_test_post_is_refused(
    ts: Lab,
):
    """Test 2."""
    carol = await ts.save("approvals", user="carol", address=flow(A))
    signed_out = await ts.call(
        None, "PUT", "/api/v1/settings/teams/approvals", {"address": flow(A)}
    )

    async def bob_loses_the_role() -> None:
        async with ts.db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.people SET is_admin = false WHERE id = 'bob'"
            )

    ts.flow.during = bob_loses_the_role
    bob = await ts.save("approvals", user="bob", address=flow(A))

    assert (carol.status_code, signed_out.status_code, bob.status_code) == (403, 401, 403)
    assert (await ts.row("approvals"))["state"] == "not_connected"
    assert await ts.history() == []
    shows_nothing(bob.text, carol.text)


async def test_an_operator_who_isnt_an_admin_sees_the_card_and_can_change_nothing(ts: Lab):
    seen = await ts.view("carol")
    assert seen["can_change"] is False
    assert [r["kind"] for r in seen["rows"]] == ["approvals", "tell", "requests"]
    assert (await ts.view("alice"))["can_change"] is True
    assert (await ts.call("carol", "DELETE", "/api/v1/settings/teams/tell")).status_code == 403


async def test_with_no_host_listed_no_address_can_be_saved(db: Database):
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    found = Flow()
    setup = teams_setup(
        db, people, FlowPoster(httpx.MockTransport(found.handle)), hosts=frozenset()
    )
    lab = await lab_for(db, setup, people, found)
    async with lab.client:
        refused = await lab.save("approvals", address=flow(A))
        view = await lab.view()
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Ask whoever runs the platform to name your Power Automate environment first.",
    )
    assert view["hosts_named"] is False
    assert found.posts == []


async def test_without_the_sealing_key_the_card_says_it_cant_be_saved(db: Database):
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    found = Flow()
    setup = teams_setup(db, people, FlowPoster(httpx.MockTransport(found.handle)), secret=None)
    lab = await lab_for(db, setup, people, found)
    async with lab.client:
        refused = await lab.save("approvals", address=flow(A))
        view = await lab.view()
    assert (refused.status_code, refused.json()["detail"]) == (
        503,
        "Teams posts can’t be saved yet. Ask whoever runs the platform to set its settings key.",
    )
    assert view["can_keep"] is False and found.posts == []


async def test_a_listed_name_that_leads_to_the_platform_is_refused_and_a_3xx_is_never_followed(
    db: Database,
):
    """Test 4. The test post goes through the vetted transport, which looks the name up as it
    connects, so a name that answers with a platform address reaches nothing."""
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    inside = "inside.environment.example"
    found = Flow()
    setup = teams_setup(
        db,
        people,
        FlowPoster(httpx.MockTransport(found.handle)),
        hosts=frozenset({HOST, inside}),
    )
    lab = await lab_for(db, setup, people, found)
    async with lab.client:
        refused = await lab.save("approvals", address=flow(A).replace(HOST, inside))
    assert refused.status_code == 422 and found.posts == []
    shows_nothing(refused.text)

    vetted = FlowPoster(VettedTransport(ADDRESSES))
    with pytest.raises(Exception) as sent:
        await vetted.post(flow(A).replace(HOST, inside), {"type": "message"})
    shows_nothing(str(sent.value))


async def test_the_list_takes_only_the_listed_domains(ts: Lab):
    """Test 6."""
    for bad, words in [
        (["ana@elsewhere.example"], "ana@elsewhere.example isn’t at a domain the team may email."),
        (
            ["ana@example.test, bo@example.test"],
            "“ana@example.test, bo@example.test” isn’t one email.",
        ),
        (["ana@bo@example.test"], "“ana@bo@example.test” isn’t one email."),
        (["Ana <ana@example.test>"], "“Ana <ana@example.test>” isn’t one email."),
        (["ana"], "“ana” isn’t one email."),
    ]:
        refused = await ts.save("tell", address=flow(B), email_to=bad)
        assert (refused.status_code, refused.json()["detail"]) == (422, words)
    assert ts.flow.posts == []
    empty = await ts.save("tell", address=flow(B), email_to=[])
    assert empty.status_code == 200
    assert empty.json()["said"] == "Sent a test post. Check CODESparks Ops."


async def test_without_listed_domains_only_signed_in_peoples_domains_pass(db: Database):
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    found = Flow()
    setup = teams_setup(
        db, people, FlowPoster(httpx.MockTransport(found.handle)), domains=frozenset()
    )
    lab = await lab_for(db, setup, people, found)
    async with lab.client:
        added = await lab.call(
            "alice",
            "POST",
            "/api/v1/people",
            {"email": "sam@gmail.example", "display": "Sam", "operator": True},
        )
        assert added.status_code in (200, 201), added.text
        not_open = await lab.save("tell", address=flow(B), email_to=["carol@gmail.example"])
        nobody = await lab.save("tell", address=flow(B), email_to=["ana@example.test"])
        async with db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.people SET entra_oid = 'oid-alice', bound_at = now()"
                " WHERE id = 'alice'"
            )
        signed_in = await lab.save("tell", address=flow(B), email_to=["ana@example.test"])
    assert not_open.status_code == 422, "adding a person at a new domain doesn't open it"
    assert nobody.status_code == 422, "nobody has signed in through the organisation yet"
    assert signed_in.status_code == 200, signed_in.text


async def test_a_narrower_domain_list_applies_to_a_saved_list_at_once(db: Database):
    """Fable m3: the deploy drops a domain, and the next Tell emails nobody at it, though nobody
    saved the list again. The list on Settings shows only who is emailed."""
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    found = Flow()
    poster = FlowPoster(httpx.MockTransport(found.handle))
    wide = teams_setup(db, people, poster, domains=frozenset({"example.test", "partner.example"}))
    saved = await wide.save(
        "tell", TeamsGiven(flow(B), None, ("ana@example.test", "bo@partner.example")), ALICE
    )
    assert isinstance(saved, Saved), saved

    narrow = teams_setup(db, people, poster, domains=frozenset({"example.test"}))

    tell = (await narrow.now()).tell
    assert isinstance(tell, Connected) and tell.email_to == ("ana@example.test",)
    assert (await wide.now()).tell.email_to == ("ana@example.test", "bo@partner.example")


async def test_the_deploys_value_is_used_until_a_save_and_disconnect_wins_after_a_restart(
    ts: Lab, db: Database
):
    """Test 7."""
    deploy = DeployTeams(flow(A), None, flow(B), "Ops from the deploy", ("ana@example.test",))
    poster = FlowPoster(httpx.MockTransport(ts.flow.handle))
    setup = teams_setup(db, ts.people, poster, deploy=deploy)

    now = await setup.now()
    assert isinstance(now.approvals, Connected) and now.approvals.from_settings
    assert isinstance(now.tell, Connected) and now.tell.email_to == ("ana@example.test",)
    assert isinstance(now.requests, NotConnected)
    assert now.requests_go_to() == now.approvals, "team requests fall back to approvals"

    lab = await lab_for(db, setup, ts.people, ts.flow)
    async with lab.client:
        assert (await lab.save("approvals", address=flow(C))).status_code == 200
        assert (await lab.call("bob", "DELETE", "/api/v1/settings/teams/tell")).status_code == 200
    again = teams_setup(db, ts.people, poster, deploy=deploy)
    after = await again.now()
    assert isinstance(after.approvals, Connected) and not after.approvals.from_settings
    assert after.approvals.flow.end == "e5f6"
    assert isinstance(after.tell, NotConnected) and not after.tell.cant_open, "disconnect wins"


async def test_a_sealed_value_that_cant_be_opened_never_falls_back_to_the_deploys(
    ts: Lab, db: Database
):
    assert (await ts.save("approvals", address=flow(C))).status_code == 200
    deploy = DeployTeams(flow(A), None, None, "CODESparks Ops", ())
    poster = FlowPoster(httpx.MockTransport(ts.flow.handle))
    changed_key = teams_setup(db, ts.people, poster, deploy=deploy, secret="a-new-key")

    now = await changed_key.now()
    assert isinstance(now.approvals, NotConnected) and now.approvals.cant_open
    lab = await lab_for(db, changed_key, ts.people, ts.flow)
    async with lab.client:
        assert (await lab.row("approvals"))["state"] == "cant_open"


async def test_two_saves_at_once_leave_one_whole_setup_with_its_history(ts: Lab):
    """Test 12."""
    first, second = await asyncio.gather(
        ts.save(
            "tell", user="alice", address=flow(A), channel="One", email_to=["ana@example.test"]
        ),
        ts.save("tell", user="bob", address=flow(B), channel="Two", email_to=["bo@example.test"]),
    )
    assert (first.status_code, second.status_code) == (200, 200)
    row = await ts.row("tell")
    whole = {("a1b2", "One", ("ana@example.test",)), ("c3d4", "Two", ("bo@example.test",))}
    assert (row["flow"], row["channel"], tuple(row["email_to"])) in whole
    history = await ts.history()
    changes = [line for line in history if " Tell posts " in line and "name" not in line]
    assert len(changes) == 2 and "connected Tell posts" in changes[0]
    assert changes[1].endswith(f"to …{row['flow']}. Nothing paused.")


ELSEWHERE = "9999ffff.02.environment.api.powerplatform.example"


@pytest.mark.parametrize(
    ("why", "body", "flow_answer"),
    [
        ("not_a_flow", {"address": flow(A).replace(HOST, ELSEWHERE)}, 202),
        ("paste_it", {"address": ""}, 202),
        ("channel_name", {"address": flow(A), "channel": "x" * 81}, 202),
        ("not_one_email", {"address": flow(A), "email_to": ["ana.secret@bo@example.test"]}, 202),
        ("not_a_domain", {"address": flow(A), "email_to": ["ana.secret@elsewhere.example"]}, 202),
        ("not_taken", {"address": flow(A), "email_to": ["ana.secret@example.test"]}, 404),
        ("not_admin", {"address": flow(A), "email_to": ["ana.secret@example.test"]}, 202),
    ],
)
async def test_a_refused_save_logs_only_who_which_row_and_a_fixed_reason(
    ts: Lab, caplog: pytest.LogCaptureFixture, why: str, body: dict[str, Any], flow_answer: int
):
    """The security review of A63: refusal words can quote an email, so the log keeps only the
    person, the row and a fixed reason code. The words go to the caller alone."""
    caplog.set_level(logging.DEBUG)
    ts.flow.status = flow_answer
    user = "carol" if why == "not_admin" else "alice"

    if why == "not_admin":
        # The route lets only an Admin in, so the save's own check is called here.
        given = TeamsGiven(body["address"], None, tuple(body["email_to"]), False)
        assert isinstance(await ts.setup.save("tell", given, CAROL), Refused)
        assert (await ts.save("tell", user=user, **body)).status_code == 403
    else:
        refused = await ts.save("tell", user=user, **body)
        assert refused.status_code == 422, refused.text
    lines = [r.getMessage() for r in caplog.records]
    assert any(f"why={why}" in line and user in line for line in lines), lines
    for line in lines:
        for part in ("ana.secret", "elsewhere.example", ELSEWHERE, HOST, *SECRETS):
            assert part not in line, line


async def test_a_refused_disconnect_logs_only_who_which_row_and_a_fixed_reason(
    ts: Lab, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)
    assert (await ts.call("carol", "DELETE", "/api/v1/settings/teams/tell")).status_code == 403
    assert isinstance(await ts.setup.disconnect("tell", CAROL), Refused)
    assert [r.getMessage() for r in caplog.records if "teams_setup" in r.name] == [
        "carol's Disconnect of Tell posts was refused: why=not_admin"
    ]


def test_no_teams_address_can_reach_n8n():
    """Test 1, n8n's part (ADR 0063, section 1): the addresses live only in
    orchestration.teams_posts. Only TeamsSetup reads that table (0050 adds a column of people's ids
    and reads nothing), and it takes nothing from the n8n
    key code but the vault port, so no path makes an n8n credential of an address."""
    src = Path(platform_api.__file__).parent
    readers = sorted(
        path.relative_to(src).as_posix()
        for path in src.rglob("*.py")
        if re.search(r"orchestration\.teams_posts\b(?! import)", path.read_text())
    )
    assert readers == [
        "migrations/orchestration/versions/0044_teams_posts.py",
        "migrations/orchestration/versions/0050_approval_control.py",
        "orchestration/teams_setup.py",
    ]
    setup = (src / "orchestration" / "teams_setup.py").read_text()
    assert re.findall(r"from platform_api\.orchestration\.n8n_\w+ import (.+)", setup) == ["Vault"]
