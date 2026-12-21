"""ADR 0063, sections 5 to 7: every sender reads Settings, Teams posts when it posts, so a save
needs no restart. An outcome goes only to the flow that had the request, a renewal of that flow
keeps outcomes going, and a saved address that can't be used sends nowhere else. Every address
here is an example host."""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import psycopg
import pytest

from platform_api.auth import DEV_PEOPLE
from platform_api.builder.deploys import TELL_NONE, HeldNow
from platform_api.builder.tell_records import DeployTellRecords
from platform_api.db import Database
from platform_api.orchestration.approvals import Verdict
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.dispatch import (
    PRACTICE,
    CardNotice,
    DispatchFailure,
    Identity,
    MessageRef,
    RetryPolicy,
    identity_of,
)
from platform_api.orchestration.model_settings import SettingsState
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import NodeCatalog, TellCall
from platform_api.orchestration.people_store import People
from platform_api.orchestration.runs import teams_address_renewed
from platform_api.orchestration.service import Orchestrator
from platform_api.orchestration.teams import (
    TeamsStub,
    decision_message,
    outcome_card,
    webhook_message,
)
from platform_api.orchestration.teams_flows import mark_of
from platform_api.orchestration.teams_posts import (
    CANT_POST,
    NOT_OPENED,
    TeamsApprovals,
    TeamsRequests,
    TellOutlets,
    flow_identity,
    upgrade,
)
from platform_api.orchestration.teams_setup import (
    TELL_SYSTEMS,
    AskFirst,
    Connected,
    DeployTeams,
    Disconnected,
    FlowPoster,
    PostsKind,
    Saved,
    TeamsGiven,
    TeamsSetup,
    tell_renewed,
)
from platform_api.orchestration.tell import Told
from platform_api.orchestration.write_actions import WriteGateway
from platform_api.settings import settings_from_env
from platform_api.shared import TEAM_TIME_ZONE, ApprovalId, N8nExecutionId, UserId
from platform_api.wiring import TELL_NOT_SET_UP, TellReachOf, WithTell, connections_for
from tests.conftest import PostgresUrls
from tests.support import ALICE, BOB, CAROL, LOCAL_ENV, SPEC, said_first
from tests.test_connections import NOTICE as NOTICE_CARD
from tests.test_connections import OUTCOME, FakeJira, FakeModels, FakeSystemGitHub, FakeSystemJira
from tests.test_deploy_approvals import ASK, DIGEST, SetUps
from tests.test_drafted_workflows import HELD
from tests.test_n8n_calls import JIRA, FakeN8n, FakeSources, FakeWorkflows
from tests.test_n8n_tell import BOTH, Tells
from tests.test_n8n_tell import Flow as UnusedFlow
from tests.test_orchestrator import (
    ASK_APPROVAL,
    PUBLIC_BASE_URL,
    RUN_AGENTS,
    Harness,
    mint,
    open_harness,
    start,
    work_leg_to_approval,
)
from tests.test_settings_http import ACTIVE
from tests.test_team_requests import NOTICE as REQUEST
from tests.test_teams_setup import HOST, SECRET, SECRETS, A, B, C, Flow, flow, teams_setup
from tests.test_tell_places import AT, _places, _tell_deployed

pytestmark = pytest.mark.anyio

ASKED = f"{SPEC.use_case_name}: approve 1 change"
APPROVED = f"{ASKED}\nApproved by Bob at 10:14."
TEST_POST = "A test post from AI Workflow Builder."


def first_line(body: dict[str, Any]) -> str:
    """What a person reads first on the card a post carries."""
    return said_first(body["attachments"][0]["content"])


def cards_at(found: Flow, address: str) -> list[str]:
    """Every card posted at this address, but the test posts a save sends."""
    return [
        first_line(body)
        for url, body in found.posts
        if url == address and first_line(body) != TEST_POST
    ]


@dataclass
class Posts:
    db: Database
    flow: Flow
    setup: TeamsSetup
    stub: TeamsStub

    @property
    def approvals(self) -> TeamsApprovals:
        return TeamsApprovals(self.setup, self.stub)

    async def connect(self, kind: PostsKind, address: str, **more: Any) -> None:
        async with self.db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.teams_test_posts SET at = at - interval '61 seconds'"
            )
        given = TeamsGiven(address, more.get("channel"), more.get("email_to"), True)
        saved = await self.setup.save(kind, given, more.get("by", ALICE))
        assert isinstance(saved, Saved), saved


async def posts_on(db: Database, deploy: DeployTeams | None = None, key: str = SECRET) -> Posts:
    await People(db).seed_dev(DEV_PEOPLE)
    found = Flow()
    poster = FlowPoster(httpx.MockTransport(found.handle))
    setup = teams_setup(db, People(db), poster, deploy, secret=key)
    return Posts(db, found, setup, TeamsStub(db, "CODESparks Ops"))


@pytest.fixture
async def p(db: Database) -> Posts:
    return await posts_on(db)


# Test 7: precedence, for the senders.


async def test_with_nothing_connected_cards_go_to_the_practice_copy_and_requests_post_nowhere(
    p: Posts,
):
    ref = await p.approvals.announce(NOTICE_CARD)
    assert ref.identity == PRACTICE and await p.approvals.identity_now() == PRACTICE
    assert len(await p.stub.messages()) == 1
    assert await TeamsRequests(p.setup).post(REQUEST) == "no_channel"
    assert p.flow.posts == []


async def test_team_requests_go_to_the_approval_requests_flow_until_they_have_their_own(p: Posts):
    await p.connect("approvals", flow(A))
    assert await TeamsRequests(p.setup).post(REQUEST) == "posted"
    await p.connect("requests", flow(B))
    assert await TeamsRequests(p.setup).post(REQUEST) == "posted"
    assert [len(cards_at(p.flow, flow(x))) for x in (A, B)] == [1, 1]


async def test_a_saved_address_that_cant_be_opened_posts_nowhere_and_never_falls_back(db: Database):
    before = await posts_on(db)
    await before.connect("approvals", flow(A))
    await before.connect("tell", flow(B), email_to=["ana@example.test"])
    deploy = DeployTeams(flow(C), None, flow(C), "Ops from the deploy", ("ana@example.test",))
    after = await posts_on(db, deploy, key="another-key-than-the-one-it-was-sealed-with")

    with pytest.raises(DispatchFailure) as raised:
        await after.approvals.announce(NOTICE_CARD)
    assert str(raised.value) == CANT_POST
    assert await after.approvals.identity_now() == NOT_OPENED
    assert await TeamsRequests(after.setup).post(REQUEST) == "no_channel"
    tell = await TellOutlets(db, after.setup, "https://wab.example", "Ops").now()
    assert (tell.practice, tell.in_teams_panel) == (True, False)
    assert after.flow.posts == [] and await after.stub.messages() == []


# Test 11: no restart.


async def test_a_post_after_a_save_goes_to_the_new_address_with_no_restart(p: Posts):
    approvals = p.approvals
    await p.connect("approvals", flow(A))
    await approvals.announce(NOTICE_CARD)
    await p.connect("approvals", flow(B))
    await approvals.announce(NOTICE_CARD)
    assert [len(cards_at(p.flow, flow(x))) for x in (A, B)] == [1, 1]

    outlets = TellOutlets(p.db, p.setup, "https://wab.example", "CODESparks Ops")
    assert (await outlets.now()).practice
    await p.connect("tell", flow(C), channel="Support desk", email_to=["ana@example.test"])
    now = await outlets.now()
    assert (now.practice, now.setup.channel, now.setup.email_to) == (
        False,
        "Support desk",
        ("ana@example.test",),
    )


async def test_teams_health_and_the_workflow_report_follow_the_setup_now(p: Posts):
    settings = settings_from_env(LOCAL_ENV)
    connections, watched = connections_for(
        settings,
        p.db,
        FakeSystemJira(),
        FakeJira("working"),
        p.approvals,
        FakeSystemGitHub(),
        FakeModels(SettingsState(True, ACTIVE, None, [])),
    )
    reach = TellReachOf(p.setup)
    (teams,) = [c for c in await connections.view() if c.id == "teams"]
    assert (teams.state, teams.practice) == ("working", True)
    assert (await reach.now()).in_practice and not (await reach.now()).flow

    await p.connect("approvals", flow(A))
    (teams,) = [c for c in await connections.view() if c.id == "teams"]
    assert (teams.state, teams.practice) == ("not_checked", False)
    await watched.announce(NOTICE_CARD)
    (teams,) = [c for c in await connections.view() if c.id == "teams"]
    assert (teams.state, teams.practice) == ("working", False)
    assert not (await reach.now()).in_practice

    await p.connect("tell", flow(B), email_to=["ana@example.test"])
    assert (await reach.now()).flow


async def test_a_senders_errors_after_a_save_hold_no_part_of_the_address(
    p: Posts, caplog: pytest.LogCaptureFixture
):
    """Test 1, for the senders: an answer that isn't 2xx, or no answer, says only that."""
    caplog.set_level(logging.DEBUG)
    await p.connect("approvals", flow(A))
    p.flow.status = 500
    with pytest.raises(DispatchFailure) as refused:
        await p.approvals.announce(NOTICE_CARD)
    p.flow.error = httpx.ConnectError(f"cannot reach {flow(A)}")
    with pytest.raises(DispatchFailure) as unreached:
        await p.approvals.announce(NOTICE_CARD)
    assert await TeamsRequests(p.setup).post(REQUEST) == "failed"
    said = [str(refused.value), str(unreached.value), caplog.text]
    assert said[:2] == ["Teams answered 500", "Teams did not answer (ConnectError)"]
    for part in (*SECRETS, A):
        assert all(part not in words for words in said), part


# Test 9: approval and request changes.


@dataclass
class Running:
    h: Harness
    p: Posts

    def restart(self) -> None:
        self.h.orchestrator = Orchestrator(
            self.h.db,
            self.h.log,
            self.h.engine,
            self.p.approvals,
            self.h.agent,
            WriteGateway(self.h.db, [self.h.jira], poll=0.05),
            mint,
            public_base_url=PUBLIC_BASE_URL,
        )

    async def approve(self, approval_id: ApprovalId) -> None:
        detail = await self.h.orchestrator.get_approval(approval_id, BOB)
        assert detail is not None
        await self.h.orchestrator.decide(
            approval_id, BOB, 0, Verdict.APPROVE, detail.request.digest
        )
        await self.h.orchestrator.tick()


@pytest.fixture
async def r(postgres: PostgresUrls) -> AsyncIterator[Running]:
    async with open_harness(postgres) as h:
        running = Running(h, await posts_on(h.db))
        running.restart()
        yield running


async def test_a_run_approvals_outcome_isnt_posted_to_a_new_flow_and_it_stays_decidable(
    r: Running,
):
    await r.p.connect("approvals", flow(A))
    run_id, _, approval_id = await work_leg_to_approval(r.h)
    assert await r.p.setup.approvals_waiting() == 1
    await r.p.connect("approvals", flow(B))
    await r.approve(approval_id)
    assert cards_at(r.p.flow, flow(A)) == [ASKED]
    assert cards_at(r.p.flow, flow(B)) == []
    assert "approval_outcome_not_posted" in await r.h.kinds(run_id)


async def test_a_renewal_of_the_same_flow_keeps_outcomes_going(r: Running):
    await r.p.connect("approvals", flow(A))
    _, _, approval_id = await work_leg_to_approval(r.h)
    await r.p.connect("approvals", flow(A, sig="other-sig"))
    await r.approve(approval_id)
    assert cards_at(r.p.flow, flow(A)) == [ASKED]
    assert cards_at(r.p.flow, flow(A, sig="other-sig")) == [APPROVED]


async def test_a_card_not_posted_yet_goes_to_the_new_address(r: Running):
    await r.p.connect("approvals", flow(A))
    run_id = await start(r.h)
    await r.h.orchestrator.tick()
    execution = N8nExecutionId("41")
    await r.h.orchestrator.on_step(run_id, RUN_AGENTS, execution)
    await r.h.orchestrator.on_step(run_id, ASK_APPROVAL, execution)
    await r.p.connect("approvals", flow(B))
    await r.h.orchestrator.tick()
    assert cards_at(r.p.flow, flow(A)) == []
    assert cards_at(r.p.flow, flow(B)) == [ASKED]


async def deploy_lab(p: Posts) -> DeployApprovals:
    approvals = DeployApprovals(
        p.db,
        p.approvals,
        People(p.db),
        "https://portal.example",
        TEAM_TIME_ZONE,
        RetryPolicy(delays=(timedelta(seconds=1),)),
    )
    approvals.serve(SetUps(approvals=approvals))
    p.setup.counts_deploys(approvals.waiting)
    return approvals


async def test_a_deploy_approvals_outcome_isnt_posted_to_a_new_flow_and_stays_in_needs_you(
    p: Posts,
):
    approvals = await deploy_lab(p)
    await p.connect("approvals", flow(A))
    request = await approvals.send(ASK, "dep_1")
    await approvals.work_once()
    assert len(cards_at(p.flow, flow(A))) == 1

    await p.connect("approvals", flow(B))
    assert [s.request.id for s in await approvals.waiting_for(BOB)] == [request.id]
    await approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    await approvals.work_once()
    assert len(cards_at(p.flow, flow(A))) == 1
    assert cards_at(p.flow, flow(B)) == []


async def test_the_approval_rows_warning_counts_the_approvals_waiting_and_posts_nothing(p: Posts):
    approvals = await deploy_lab(p)
    await p.connect("approvals", flow(A))
    await approvals.send(ASK, "dep_1")
    await approvals.work_once()
    async with p.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.teams_test_posts SET at = at - interval '61 seconds'"
        )

    asked = await p.setup.save("approvals", TeamsGiven(flow(B), None, None, False), ALICE)
    assert asked == AskFirst(
        "1 approval is waiting. Its card stays in the old channel, and nobody is nudged in "
        "the new one."
    )
    assert [url for url, _ in p.flow.posts if url == flow(B)] == []
    now = (await p.setup.now()).approvals
    assert isinstance(now, Connected) and now.url == flow(A)


# Test 6 and 11, for a Tell: it reads its flow and list when it sends.


@dataclass
class Telling:
    t: Tells
    p: Posts

    def calls_now(self) -> None:
        self.t.calls = NodeCalls(
            self.t.h.db,
            self.t.h.log,
            self.t.h.agent,
            mint,
            NodeCatalog(self.t.workflows, FakeSources(), [JIRA]),
            self.t.workflows,
            self.t.n8n,
            FakeSources(),
            {},
            tells=TellOutlets(self.t.h.db, self.p.setup, "https://wab.example", "CODESparks Ops"),
        )


@pytest.fixture
async def tl(postgres: PostgresUrls) -> AsyncIterator[Telling]:
    async with open_harness(postgres) as h:
        n8n, workflows, sources = FakeN8n(), FakeWorkflows(), FakeSources()
        tells = Tells(h, n8n, workflows, UnusedFlow(), sources, None)  # type: ignore[arg-type]
        telling = Telling(tells, await posts_on(h.db))
        telling.calls_now()
        yield telling


async def test_a_tell_goes_to_the_flow_saved_when_it_sends(tl: Telling):
    await tl.p.connect("tell", flow(A), email_to=["ana@example.test"])
    tl.t.started("101")
    await tl.t.read_and_compare("101")
    await tl.p.connect("tell", flow(B), channel="Support desk", email_to=["bo@example.test"])
    told = await tl.t.tell()
    assert told == Told("sent", "Posted to Support desk and emailed the team’s list.")
    [(url, body)] = [(u, b) for u, b in tl.p.flow.posts if first_line(b) != TEST_POST]
    assert url == flow(B) and body["emailTo"] == "bo@example.test"


async def test_an_empty_list_makes_an_email_tell_say_email_isnt_connected(tl: Telling):
    await tl.p.connect("tell", flow(A), email_to=[])
    tl.t.started("101")
    await tl.t.read_and_compare("101")
    assert await tl.t.tell(tell=TellCall("email", "result")) == Told(
        "not_set_up", "Email isn’t connected, so nothing was sent."
    )
    assert cards_at(tl.p.flow, flow(A)) == []


async def test_a_tell_to_both_with_an_empty_list_posts_the_card_and_says_no_email_went(
    tl: Telling,
):
    await tl.p.connect("tell", flow(A), email_to=[])
    tl.t.started("101")
    await tl.t.read_and_compare("101")
    assert await tl.t.tell(tell=BOTH) == Told(
        "sent",
        "Posted to CODESparks Ops. Email isn’t connected, so nothing was emailed.",
    )
    [body] = [b for u, b in tl.p.flow.posts if u == flow(A) and first_line(b) != TEST_POST]
    assert "emailTo" not in body


# Test 8, for the Systems port: a Tell's places are the flow connected now.


async def test_whoever_chose_where_a_tell_goes_counts_as_connecting_it(
    p: Posts, postgres: PostgresUrls
):
    """ADR 0070, section 2: the email list is part of where a report goes, so whoever changed it
    counts as well as who connected the flow, and a later save by someone else hides neither."""
    ana, ben = ["ana@example.test"], ["ben@example.test"]
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("UPDATE orchestration.people SET is_admin = true WHERE id = 'carol'")
    systems = WithTell(HeldNow(dict(HELD)), p.setup)

    async def chose() -> frozenset[UserId]:
        return (await systems.connectors())["Teams"]

    await p.connect("tell", flow(A), email_to=ana, by=ALICE)
    assert await chose() == {"alice"}
    await p.connect("tell", flow(A), email_to=ben, by=CAROL)
    assert await chose() == {"alice", "carol"}
    await p.connect("tell", flow(A, sig="other-sig"), email_to=ben, by=BOB)
    assert await chose() == {"alice", "bob", "carol"}

    assert isinstance(await p.setup.disconnect("tell", BOB), Disconnected)
    assert "Teams" not in await systems.connectors()
    await p.connect("tell", flow(B), email_to=ben, by=BOB)
    assert await chose() == {"alice", "bob", "carol"}, "the list is still the one Carol set"
    await p.connect("tell", flow(A), email_to=["dan@example.test", "BEN@example.test"], by=BOB)
    assert await chose() == {"alice", "bob", "carol"}, "one Carol added is still on it"
    await p.connect("tell", flow(B), email_to=["dan@example.test"], by=ALICE)
    assert await chose() == {"alice", "bob", "carol"}, "one saved with her is still on it"
    await p.connect("tell", flow(A), email_to=ana, by=BOB)
    assert await chose() == {"bob"}, "a new flow, and nobody from the list before"

    assert isinstance(await p.setup.disconnect("tell", BOB), Disconnected)
    await p.connect("tell", flow(A), email_to=[], by=ALICE)
    assert await chose() == {"alice", "bob"}, "the flow Bob connected is back"


async def test_a_tell_saved_before_that_was_kept_names_everyone_it_still_knows(
    p: Posts, postgres: PostgresUrls
):
    systems = WithTell(HeldNow(dict(HELD)), p.setup)
    await p.connect("tell", flow(A), email_to=["ana@example.test"], by=ALICE)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "UPDATE orchestration.teams_posts SET chosen_by = NULL, changed_by = 'carol',"
            " renewed_by = 'bob', renewed_at = now()"
        )
    assert (await systems.connectors())["Teams"] == {"alice", "bob", "carol"}


async def test_only_a_tell_flow_the_platform_s_settings_give_is_one_nothing_notes(db: Database):
    """A renewed address of the same flow moves no mark, and the settings history has no line."""
    p = await posts_on(db, DeployTeams(None, None, flow(A), "CODESparks Ops", ()))
    systems = WithTell(HeldNow({}), p.setup)
    assert await systems.settings_only() == set(TELL_SYSTEMS)

    await p.connect("tell", flow(A, sig="other-sig"), by=ALICE)
    assert await systems.settings_only() == frozenset(), "Alice saved it on Settings"

    assert isinstance(await p.setup.disconnect("tell", BOB), Disconnected)
    assert await systems.settings_only() == frozenset()


async def test_the_systems_port_reads_the_tell_flow_now_and_its_connector_is_a_party(p: Posts):
    systems = WithTell(HeldNow(dict(HELD)), p.setup)
    held = await systems.held()
    assert {held[said].address for said in TELL_SYSTEMS} == {TELL_NOT_SET_UP}
    assert "Teams" not in await systems.key_savers()
    assert "Teams" not in await systems.connectors()

    await p.connect("tell", flow(A), email_to=["ana@example.test"])
    held = await systems.held()
    assert {held[said].address for said in TELL_SYSTEMS} == {mark_of(flow(A)).mark}
    assert held["Teams"].end == A[-4:]
    assert (await systems.key_savers())["Teams"] == "alice", "a party of each deploy it causes"
    assert (await systems.connectors())["Teams"] == {"alice"}, "ADR 0070, section 2"
    assert "Teams" not in await systems.renewals()
    for part in (*SECRETS, HOST):
        assert part not in repr(held)

    await p.connect("tell", flow(A, sig="other-sig"), email_to=["ana@example.test"])
    renewal = (await systems.renewals())["Teams"]
    assert renewal.by == "Alice"
    async with p.db.connection("orchestration") as conn:
        renewed = await tell_renewed(conn)
    assert renewed is not None and renewed[0] == "Alice"
    note = teams_address_renewed("Alice", datetime(2026, 12, 12, 2, 2, tzinfo=UTC), TEAM_TIME_ZONE)
    assert note.summary == (
        "The Teams address was renewed by Alice on 12 Dec, 10:02, after this version was deployed."
    )


# Test 10: the upgrade.


@dataclass
class BeforeTheUpgrade:
    """The sender before ADR 0063, which knew a channel by its whole address."""

    url: str
    client: httpx.AsyncClient

    async def name_now(self) -> str:
        return "CODESparks Ops"

    async def identity_now(self) -> Identity:
        return identity_of("teams_workflows", self.url)

    async def announce(self, notice: CardNotice) -> MessageRef:
        await self.client.post(self.url, json=webhook_message(decision_message(notice)))
        return MessageRef("CODESparks Ops", notice.approval_id, await self.identity_now())

    async def update(self, ref: MessageRef, notice: CardNotice) -> None:
        await self.client.post(self.url, json=webhook_message(outcome_card(notice)))


async def test_a_card_posted_before_the_upgrade_still_gets_its_outcome(r: Running):
    """Before ADR 0063 a channel was known by its whole address. The first start knows it by its
    flow's mark, and carries the cards already posted over, so their outcomes still go."""
    deploy = DeployTeams(flow(A), None, None, "CODESparks Ops", ())
    before = httpx.AsyncClient(transport=httpx.MockTransport(r.p.flow.handle))
    old = BeforeTheUpgrade(flow(A), before)
    r.h.orchestrator = Orchestrator(
        r.h.db,
        r.h.log,
        r.h.engine,
        old,
        r.h.agent,
        WriteGateway(r.h.db, [r.h.jira], poll=0.05),
        mint,
        public_base_url=PUBLIC_BASE_URL,
    )
    _, _, approval_id = await work_leg_to_approval(r.h)
    await before.aclose()

    r.p = await posts_on(r.h.db, deploy)
    await upgrade(r.p.setup)
    r.restart()
    await r.approve(approval_id)

    assert cards_at(r.p.flow, flow(A)) == [APPROVED]


async def test_the_upgrade_puts_the_flow_in_use_beside_each_record_once_and_pauses_nothing(
    db: Database, postgres: PostgresUrls
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _tell_deployed(conn, "uc_host", [{"system": "Teams", "address": HOST, "account": None}], AT)
    deploy = DeployTeams(None, None, flow(A), "CODESparks Ops", ("ana@example.test",))
    p = await posts_on(db, deploy)
    p.setup.serve(DeployTellRecords(db))

    await upgrade(p.setup)
    await upgrade(p.setup)

    [flow_in_use] = await p.setup.tell_flows()
    assert flow_in_use.at_upgrade and flow_in_use.flow == mark_of(flow(A))
    async with db.connection("builder") as conn:
        row = await (
            await conn.execute("SELECT systems FROM builder.deploys WHERE use_case_id = 'uc_host'")
        ).fetchone()
    assert row is not None
    [kept] = row["systems"]
    assert (kept["address"], kept["first"]["mark"]) == (HOST, mark_of(flow(A)).mark)
    assert await DeployTellRecords(db).would_pause(mark_of(flow(A))) == []


async def _w_names_no_flow(postgres: PostgresUrls, pressed: datetime) -> None:
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _tell_deployed(
            conn, "uc_w", [{"system": "Teams", "address": TELL_NONE, "account": None}], pressed
        )


async def _save_z_pauses_w_by(p: Posts, db: Database, before: str) -> None:
    """Flow Z saved on Settings asks first, pauses W, and W goes by the flow in use before."""
    z = TeamsGiven(flow(C))
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.teams_test_posts SET at = at - interval '61 seconds'"
        )
    asked = await p.setup.save("tell", z, ALICE)
    assert asked == AskFirst("This pauses uc_w until it is deployed again.")
    saved = await p.setup.save("tell", replace(z, confirm=True), ALICE)
    assert isinstance(saved, Saved) and saved.paused == 1
    [w] = await _places(db, "uc_w")
    assert (w["address"], w["first"]["mark"]) == (TELL_NONE, mark_of(flow(before)).mark)
    assert await DeployTellRecords(db).would_pause(mark_of(flow(C))) == ["uc_w"], (
        "the sweep pauses W"
    )


async def test_a_flow_the_deploy_set_after_the_upgrade_is_kept_so_a_saved_one_pauses(
    db: Database, postgres: PostgresUrls
):
    """Fable M1: W named no flow, a later deploy set flow A, and W told through A. A flow saved
    on Settings then moves W's findings, so it pauses W."""
    await _w_names_no_flow(postgres, AT)
    fresh = await posts_on(db)
    fresh.setup.serve(DeployTellRecords(db))
    await upgrade(fresh.setup)
    p = await posts_on(db, DeployTeams(None, None, flow(A), "CODESparks Ops", ()))
    p.setup.serve(DeployTellRecords(db))
    await upgrade(p.setup)

    await _save_z_pauses_w_by(p, db, before=A)
    [kept, saved] = await p.setup.tell_flows()
    assert (kept.flow, kept.by, saved.flow) == (mark_of(flow(A)), None, mark_of(flow(C)))


async def test_a_flow_back_in_use_after_a_cant_open_window_is_kept_so_a_saved_one_pauses(
    db: Database, postgres: PostgresUrls
):
    """Fable M1: W was deployed while the saved flow A couldn't be opened, so it named no flow.
    Once A is in use again, a flow saved on Settings moves W's findings, so it pauses W."""
    p = await posts_on(db)
    p.setup.serve(DeployTellRecords(db))
    await p.connect("tell", flow(A))
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("UPDATE orchestration.tell_flows SET connected_at = now() - interval '1 hour'")
    shut = await posts_on(db, key="another-key-than-the-one-it-was-sealed-with")
    assert not isinstance((await shut.setup.now()).tell, Connected)
    await _w_names_no_flow(postgres, datetime.now(UTC) - timedelta(minutes=30))

    await _save_z_pauses_w_by(p, db, before=A)


# Moved from the senders ADR 0063 retired: the card's shape, and team request cards.


async def test_an_approval_card_posts_as_one_adaptive_card_and_its_channel_is_known_by_its_flow(
    p: Posts,
):
    await p.connect("approvals", flow(A), channel="CODESparks Ops")
    ref = await p.approvals.announce(NOTICE_CARD)
    await p.approvals.update(ref, OUTCOME)

    posted = [
        body for url, body in p.flow.posts if url == flow(A) and first_line(body) != TEST_POST
    ]
    assert posted == [
        webhook_message(decision_message(NOTICE_CARD)),
        webhook_message(outcome_card(OUTCOME)),
    ]
    assert posted[0]["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert ref == MessageRef(
        "CODESparks Ops", NOTICE_CARD.approval_id, flow_identity(mark_of(flow(A)))
    )
    assert not any(part in ref.identity for part in (*SECRETS, HOST))


async def test_a_team_request_card_has_one_button_and_a_failed_post_never_logs_its_address(
    p: Posts, caplog: pytest.LogCaptureFixture
):
    await p.connect("requests", flow(B))
    assert await TeamsRequests(p.setup).post(REQUEST) == "posted"
    [body] = [b for url, b in p.flow.posts if url == flow(B) and first_line(b) != TEST_POST]
    card = body["attachments"][0]["content"]
    assert [a["title"] for a in card["actions"]] == ["Open in AI Workflow Builder"]
    assert card["actions"][0]["url"] == REQUEST.open_url

    for status in (400, 403, 429):
        p.flow.status = status
        assert await TeamsRequests(p.setup).post(REQUEST) == "failed"
    assert not any(part in caplog.text for part in (*SECRETS, HOST))


@pytest.mark.parametrize("status", [408, 500, 502, 503, 504])
async def test_a_team_request_may_have_landed_when_teams_cannot_confirm(
    p: Posts, status: int, caplog: pytest.LogCaptureFixture
):
    await p.connect("requests", flow(B))
    p.flow.status = status
    assert await TeamsRequests(p.setup).post(REQUEST) == "not_confirmed"
    assert str(status) in caplog.text
    assert not any(part in caplog.text for part in (*SECRETS, HOST))


@pytest.mark.parametrize("status", [None, 502, 408])
async def test_a_card_that_may_have_landed_is_not_reposted_after_restart(
    r: Running, status: int | None
):
    from platform_api.orchestration.service import steps_view

    await r.p.connect("approvals", flow(A))
    if status is None:
        r.p.flow.error = httpx.ReadTimeout("waiting for confirmation")
    else:
        r.p.flow.status = status
    run, _, approval_id = await work_leg_to_approval(r.h)
    r.restart()
    r.p.flow.status = 202
    r.p.flow.error = None
    r.h.advance(timedelta(minutes=2))
    await r.h.orchestrator.tick()
    assert len(cards_at(r.p.flow, flow(A))) == (0 if status is None else 1)
    detail = await r.h.orchestrator.get_approval(approval_id, BOB)
    assert detail is not None
    [step] = steps_view(detail.request, detail.decisions, detail.post)
    assert step.post == "unconfirmed" and not step.sent_to and step.sent_at is None
    assert "approval_announce_failed" in await r.h.kinds(run)
    await r.approve(approval_id)


async def test_a_card_with_a_connection_failure_can_still_be_sent(r: Running):
    await r.p.connect("approvals", flow(A))
    r.p.flow.error = httpx.ConnectError("offline")
    run, _, _ = await work_leg_to_approval(r.h)
    r.p.flow.error = None
    r.h.advance(timedelta(seconds=10))
    await r.h.orchestrator.tick()
    assert cards_at(r.p.flow, flow(A)) == [ASKED]
    assert "approval_announced" in await r.h.kinds(run)
