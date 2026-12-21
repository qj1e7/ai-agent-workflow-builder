"""Drafts built in the sandbox n8n, as the builder keeps them (ADR 0058, decisions 1 to 4 and 6).
Each new revision's copy is asked for in the background once the revision is kept, and the
builder keeps the copy's id with the revision. A copy the sandbox n8n refuses goes back to the
drafter once for each drafted workflow, as an Edit with n8n's words. A copy lost to a restart is
made again, or taken back by its kept id. Each drafted workflow keeps one live copy, so a new
revision's copy removes the one before, by its id. A copy open for editing is never made again or
removed, and the copy a person edited becomes the revision Done keeps. Every copy goes once the
drafted workflow is set up, and a copy that won't go never holds the set-up back. With no sandbox,
nothing is asked."""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder import drafted_workflows
from platform_api.builder.deploys import Deploys
from platform_api.builder.drafted_in_n8n import not_kept, sign_ins_not_kept
from platform_api.builder.drafted_sandbox import (
    FINDINGS_KEPT,
    Copying,
    findings_of,
    sent_back_words,
)
from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS
from platform_api.builder.drafted_workflows import (
    ASK_FOR_CHANGE_FIRST,
    BUILT_IN_SANDBOX,
    GONE_IN_N8N,
    NO_EDITING,
    NOT_READ,
    NOT_THIS_COPY,
    REFUSED_THERE,
    SANDBOX_DIDNT_ANSWER,
    WAITING_FOR_SANDBOX,
    DraftedWorkflows,
    only_the_opener,
)
from platform_api.builder.team_defaults import TeamDefaults
from platform_api.builder.workflow_report import HIDDEN
from platform_api.contracts.drafted_stories import PAGERDUTY_KEY, laid, resolve_old_incidents
from platform_api.db import Database, utcnow
from platform_api.orchestration import SandboxRefused, SimulationClient, made_key
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.people_store import People
from platform_api.orchestration.sandbox import SandboxAccount
from platform_api.orchestration.sandbox_staff import SET_PASSWORD
from platform_api.shared import TEAM_TIME_ZONE
from tests.conftest import PostgresUrls, truncate_all
from tests.fake_n8n import OWNER_PROJECT
from tests.support import LOCAL_ENV
from tests.test_deploy_approvals import Channel
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import (
    Channels,
    Drafter,
    Editors,
    Facts,
    N8n,
    Sandbox,
    deploys_for,
    drafted,
)
from tests.test_n8n_versions import saved_in_n8ns_editor
from tests.test_simulation_gateway import SANDBOX_SECRET, START_SECRET, Gateway, sandbox_of

pytestmark = pytest.mark.anyio

WORDS = (
    "Draft an n8n workflow that every Monday at 9:00 checks langchain-ai/langgraph for a new "
    "release and raises a ticket in MOCK"
)
SAYS_NO = "Could not find property option"
STILL_NO = "Could not find property option rule"


@dataclass
class Clock:
    ahead: timedelta = timedelta()

    def __call__(self) -> datetime:
        return utcnow() + self.ahead


@dataclass
class Lab:
    db: Database
    clock: Clock
    drafted: DraftedWorkflows
    approvals: DeployApprovals
    drafter: Drafter
    sandbox: Sandbox
    client: httpx.AsyncClient
    editors: Editors
    facts: Facts
    deploys: Deploys | None = None

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.client.request(method, path, headers={"X-Dev-User": user}, json=body)

    async def open(self, view: dict[str, Any]) -> dict[str, Any]:
        """Alice opens the newest revision's copy in the sandbox n8n."""
        path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n"
        r = await self.call("alice", "POST", path, {"revision": view["revision"]})
        assert r.status_code == 200, r.text
        return r.json()

    async def done(self, view: dict[str, Any], touch: bool = True) -> dict[str, Any]:
        """Done in n8n, once Alice moved the run a minute later in each copy open in her space,
        since a Done with nothing changed keeps nothing."""
        if touch:
            for workflow_id in self.sandbox.spaces:
                a_minute_later(self.sandbox.held[workflow_id])
        r = await self.call(
            "alice", "POST", f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"
        )
        assert r.status_code == 200, r.text
        await self.drafted.settle()
        return await self.read(view["drafted_id"])

    async def start(self) -> dict[str, Any]:
        r = await self.call("alice", "POST", "/api/v1/drafted-workflows", {"words": WORDS})
        assert r.status_code == 202, r.text
        await self.drafted.settle()
        return await self.read(r.json()["drafted_id"])

    async def read(self, drafted_id: str) -> dict[str, Any]:
        r = await self.call("bob", "GET", f"/api/v1/drafted-workflows/{drafted_id}")
        assert r.status_code == 200, r.text
        await self.drafted.settle()
        return r.json()

    async def answer(self, view: dict[str, Any]) -> dict[str, Any]:
        body = {"revision": view["revision"], "setting": APPROVERS, "choice": ANY_APPROVER}
        path = f"/api/v1/drafted-workflows/{view['drafted_id']}/answers"
        r = await self.call("alice", "POST", path, body)
        assert r.status_code == 200, r.text
        await self.drafted.settle()
        return await self.read(view["drafted_id"])

    async def set_up(self, view: dict[str, Any]) -> None:
        path = f"/api/v1/drafted-workflows/{view['drafted_id']}/deploy"
        sent = await self.call("carol", "POST", path, {"revision": view["revision"]})
        assert sent.status_code == 200, sent.text
        approval_id = sent.json()["approval"]["approval_id"]
        page = (await self.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
        decided = await self.call(
            "bob",
            "POST",
            f"/api/v1/deploy-approvals/{approval_id}/decisions",
            {"verdict": "approve", "digest": page["digest"]},
        )
        assert decided.status_code == 201, decided.text
        await self.approvals.work_once()
        assert self.deploys is not None
        await self.deploys.work_once()
        await self.drafted.settle()

    async def revisions(self, drafted_id: str) -> list[dict[str, Any]]:
        async with self.db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT revision, made_by, digest, sandbox, sandbox_workflow_id,"
                    " sandbox_findings FROM builder.drafted_revisions WHERE drafted_id = %s"
                    " ORDER BY revision",
                    (drafted_id,),
                )
            ).fetchall()
        return [dict(row) for row in rows]

    async def moving_back(self, drafted_id: str) -> list[int]:
        """The revisions whose copy a person edited still waits to go back."""
        async with self.db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT revision FROM builder.drafted_revisions"
                    " WHERE drafted_id = %s AND sandbox_move_back ORDER BY revision",
                    (drafted_id,),
                )
            ).fetchall()
        return [int(row["revision"]) for row in rows]

    async def sent_back(self, drafted_id: str) -> int | None:
        async with self.db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT sandbox_sent_back FROM builder.drafted_workflows WHERE drafted_id = %s",
                    (drafted_id,),
                )
            ).fetchone()
        assert row is not None
        return row["sandbox_sent_back"]


async def lab_of(
    postgres: PostgresUrls, sandbox: Sandbox | None, gateway: Copying | None = None
) -> AsyncIterator[Lab]:
    truncate_all(postgres.owner)
    clock = Clock()
    db = Database(postgres.contexts, clock=clock)
    await db.open()
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    drafter = Drafter(answers=[drafted(release_check()), drafted(release_check("friday 09:00"))])
    approvals = DeployApprovals(db, Channel(), people, "https://portal.example", TEAM_TIME_ZONE)
    editors, facts = Editors(), Facts()
    drafted_workflows = DraftedWorkflows(
        db,
        drafter,
        approvals,
        facts,
        N8n(),
        "https://portal.example",
        TEAM_TIME_ZONE.key,
        Channels(),
        editors,
        sandbox=sandbox if gateway is None else gateway,
        defaults=TeamDefaults(db, None, ["MOCK"], TEAM_TIME_ZONE.key),
    )
    approvals.serve(drafted_workflows)
    deploys, _, _ = deploys_for(db, approvals, drafted_workflows, people)
    app = create_app(LOCAL_ENV)
    app.state.people = people
    app.state.drafted = drafted_workflows
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield Lab(
                db,
                clock,
                drafted_workflows,
                approvals,
                drafter,
                sandbox or Sandbox(),
                client,
                editors,
                facts,
                deploys,
            )
        await drafted_workflows.settle()
    finally:
        await db.close()


@pytest.fixture
async def lab(postgres: PostgresUrls) -> AsyncIterator[Lab]:
    async for made in lab_of(postgres, Sandbox()):
        yield made


@pytest.fixture
async def bare(postgres: PostgresUrls) -> AsyncIterator[Lab]:
    async for made in lab_of(postgres, None):
        yield made


@dataclass
class Gatewayed:
    """The builder with the real simulation gateway, over its signed routes, in front of a fake
    sandbox n8n."""

    lab: Lab
    gateway: Gateway

    def restart(self) -> None:
        """The gateway starts again, knowing no copy."""
        _, accounts, drafts = sandbox_of(self.gateway.sandbox)
        self.gateway.app.state.drafts, self.gateway.app.state.accounts = drafts, accounts

    def stored(self, workflow_id: str) -> str:
        return json.dumps(self.gateway.sandbox.workflows[workflow_id], sort_keys=True)


@pytest.fixture
async def gatewayed(postgres: PostgresUrls) -> AsyncIterator[Gatewayed]:
    gateway = Gateway()
    transport = httpx.ASGITransport(app=gateway.app)
    client = SimulationClient(
        "http://gateway:8600",
        START_SECRET,
        SANDBOX_SECRET,
        client=httpx.AsyncClient(transport=transport),
    )
    assert isinstance(await gateway.accounts.ensure("alice@example.test"), SandboxAccount)
    try:
        async for made in lab_of(postgres, None, client):
            made.drafter.answers = [drafted(release_check()), drafted(release_check())]
            yield Gatewayed(made, gateway)
    finally:
        await client.close()


async def test_each_new_revision_gets_a_copy_and_the_builder_keeps_its_id(lab: Lab):
    first = await lab.start()
    view = await lab.answer(first)

    drafted_id = view["drafted_id"]
    one, two = await lab.revisions(drafted_id)
    assert (one["made_by"], two["made_by"]) == ("drafter", "answer")
    assert lab.sandbox.asked == [(one["digest"], None), (two["digest"], None)]
    assert one["digest"] == two["digest"], "who says yes is not in the document"
    assert (one["sandbox"], one["sandbox_workflow_id"]) == ("built", "wfSandbox1")
    assert (two["sandbox"], two["sandbox_workflow_id"]) == ("built", "wfSandbox1")
    assert lab.sandbox.owners == {f"drafted:{drafted_id}"}, "every copy is the drafted workflow's"
    assert view["sandbox"] == {
        "state": "built",
        "workflow_id": "wfSandbox1",
        "findings": [],
        "sent_back": False,
    }
    assert first["sandbox"]["state"] == "built"

    r = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        {"words": "post on fridays instead", "revision": 2},
    )
    assert r.status_code == 202, r.text
    await lab.drafted.settle()
    one, two, three = await lab.revisions(drafted_id)
    assert three["digest"] != one["digest"]
    assert (three["sandbox"], three["sandbox_workflow_id"]) == ("built", "wfSandbox2")
    assert lab.sandbox.removed == [(one["digest"], "wfSandbox1")], "one copy, removed by its id"
    assert (one["sandbox"], two["sandbox"]) == ("removed", "removed")
    assert set(lab.sandbox.n8n) == {"wfSandbox2"}


async def test_a_refusal_goes_back_to_the_drafter_once_and_the_next_one_is_kept(lab: Lab):
    lab.sandbox.refuses = [(SAYS_NO,), (STILL_NO,)]
    view = await lab.start()

    drafted_id = view["drafted_id"]
    [(words, _, none), (sent_back, _, current)] = lab.drafter.asked
    assert (words, none) == (WORDS, None)
    assert sent_back == sent_back_words((SAYS_NO,))
    assert SAYS_NO in sent_back
    assert current is not None and current.name == "Release check"
    one, two = await lab.revisions(drafted_id)
    assert (one["sandbox"], one["sandbox_findings"]) == ("refused", [SAYS_NO])
    assert (two["made_by"], two["sandbox"], two["sandbox_findings"]) == (
        "drafter",
        "refused",
        [STILL_NO],
    )
    assert await lab.sent_back(drafted_id) == 1
    assert (view["revision"], view["state"], view["words"]) == (2, "draft", sent_back)
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, "Answer 1 question first"), (
        "a question comes before n8n's hold, as on the card"
    )
    assert view["sandbox"] == {
        "state": "refused",
        "workflow_id": None,
        "findings": [STILL_NO],
        "sent_back": True,
    }

    lab.sandbox.refuses = [(SAYS_NO,)]
    r = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        {"words": "post at 10:00 instead", "revision": 2},
    )
    assert r.status_code == 202, r.text
    await lab.drafted.settle()
    after = await lab.read(drafted_id)
    assert len(lab.drafter.asked) == 3, "one goes back for each drafted workflow"
    assert (after["revision"], after["sandbox"]["state"]) == (3, "refused")
    assert after["sandbox"]["sent_back"] is True
    assert await lab.sent_back(drafted_id) == 1


async def test_a_revision_a_person_made_is_not_sent_back(lab: Lab):
    first = await lab.start()
    lab.sandbox.refuses = [(SAYS_NO,)]

    view = await lab.answer(first)

    assert len(lab.drafter.asked) == 1
    assert (view["revision"], view["made_by"]) == (2, "answer")
    assert view["sandbox"] == {
        "state": "refused",
        "workflow_id": None,
        "findings": [SAYS_NO],
        "sent_back": False,
    }
    assert await lab.sent_back(view["drafted_id"]) is None
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, ASK_FOR_CHANGE_FIRST)


async def test_a_draft_can_t_be_sent_while_its_copy_is_building(lab: Lab):
    first = await lab.start()
    gate = lab.sandbox.gate = asyncio.Event()
    path = f"/api/v1/drafted-workflows/{first['drafted_id']}"
    body = {"revision": first["revision"], "setting": APPROVERS, "choice": ANY_APPROVER}
    try:
        assert (await lab.call("alice", "POST", f"{path}/answers", body)).status_code == 200
        view = (await lab.call("bob", "GET", path)).json()
        assert (view["sandbox"]["state"], view["needed"]) == ("building", 0)
        assert (view["can_deploy"], view["why_not_deploy"]) == (False, WAITING_FOR_SANDBOX)
        sent = await lab.call("carol", "POST", f"{path}/deploy", {"revision": view["revision"]})
        assert (sent.status_code, sent.json()["detail"]) == (409, WAITING_FOR_SANDBOX)
    finally:
        gate.set()

    await lab.drafted.settle()
    built = await lab.read(first["drafted_id"])
    assert (built["sandbox"]["state"], built["can_deploy"], built["why_not_deploy"]) == (
        "built",
        True,
        None,
    )


@pytest.mark.parametrize(
    ("sandbox", "words"),
    [("refused", ASK_FOR_CHANGE_FIRST), ("not_answered", SANDBOX_DIDNT_ANSWER)],
)
async def test_a_draft_the_sandbox_refused_or_didn_t_answer_for_can_t_be_sent(
    lab: Lab, sandbox: str, words: str
):
    """The platform's n8n would refuse at set-up what the sandbox n8n refused (ADR 0058, amended
    on 3 Dec 2026), and the card says the same words in place of Turn on."""
    first = await lab.start()
    lab.sandbox.refuses = [(SAYS_NO,)] if sandbox == "refused" else []
    lab.sandbox.down = sandbox == "not_answered"

    view = await lab.answer(first)

    assert (view["sandbox"]["state"], view["needed"], view["risky"]) == (sandbox, 0, 0)
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, words)
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/deploy"
    sent = await lab.call("carol", "POST", path, {"revision": view["revision"]})
    assert (sent.status_code, sent.json()["detail"]) == (409, words)
    assert (await lab.read(view["drafted_id"]))["approval"] is None


async def test_a_refusal_is_not_sent_back_while_the_revision_waits_for_an_approver(lab: Lab):
    view = await lab.answer(await lab.start())
    drafted_id = view["drafted_id"]
    r = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        {"words": "post at 10:00 instead", "revision": 2},
    )
    assert r.status_code == 202, r.text
    await lab.drafted.settle()
    changed = await lab.read(drafted_id)
    assert (changed["made_by"], changed["sandbox"]["state"]) == ("drafter", "built")
    path = f"/api/v1/drafted-workflows/{drafted_id}/deploy"
    sent = await lab.call("carol", "POST", path, {"revision": changed["revision"]})
    assert sent.status_code == 200, sent.text
    lab.sandbox.n8n.clear()
    lab.sandbox.refuses = [(SAYS_NO,)]
    lab.clock.ahead += timedelta(minutes=2)

    await lab.read(drafted_id)
    after = await lab.read(drafted_id)

    assert len(lab.drafter.asked) == 2
    assert (after["revision"], after["state"]) == (3, "waiting")
    assert after["sandbox"]["state"] == "refused"
    assert after["sandbox"]["sent_back"] is False
    assert await lab.sent_back(drafted_id) is None


async def test_a_lost_copy_is_made_again_and_a_restarted_gateway_takes_its_copy_back(lab: Lab):
    view = await lab.start()
    drafted_id = view["drafted_id"]
    [one] = await lab.revisions(drafted_id)
    assert view["sandbox"]["workflow_id"] == "wfSandbox1"

    lab.sandbox.n8n.clear()
    await lab.read(drafted_id)
    assert len(lab.sandbox.asked) == 1, "asked at most once a minute"

    lab.clock.ahead += timedelta(minutes=2)
    again = await lab.read(drafted_id)
    assert lab.sandbox.asked[-1] == (one["digest"], "wfSandbox1")
    again = await lab.read(drafted_id)
    assert again["sandbox"]["workflow_id"] == "wfSandbox2"
    [one] = await lab.revisions(drafted_id)
    assert one["sandbox_workflow_id"] == "wfSandbox2"

    lab.sandbox.index.clear()
    lab.clock.ahead += timedelta(minutes=2)
    await lab.read(drafted_id)
    assert lab.sandbox.asked[-1] == (one["digest"], "wfSandbox2")
    owner = f"drafted:{drafted_id}"
    assert (lab.sandbox.made, lab.sandbox.index) == (2, {(owner, one["digest"]): "wfSandbox2"})


async def test_a_sandbox_that_didn_t_answer_is_asked_again_and_on_trying_again(lab: Lab):
    lab.sandbox.down = True
    view = await lab.answer(await lab.start())
    assert view["sandbox"]["state"] == "not_answered"

    lab.sandbox.down = False
    lab.clock.ahead += timedelta(minutes=2)
    r = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{view['drafted_id']}/simulation",
        {"revision": view["revision"]},
    )
    assert r.status_code == 409, "no simulation here, but the copy is asked for again"
    await lab.drafted.settle()
    after = await lab.read(view["drafted_id"])
    assert after["sandbox"]["state"] == "built"


async def test_set_up_removes_every_copy_of_the_drafted_workflow(lab: Lab):
    view = await lab.answer(await lab.start())
    one, two = await lab.revisions(view["drafted_id"])

    await lab.set_up(view)

    assert lab.sandbox.removed == [(one["digest"], "wfSandbox1")], "both share one copy"
    assert lab.sandbox.n8n == {}
    assert [r["sandbox"] for r in await lab.revisions(view["drafted_id"])] == [
        "removed",
        "removed",
    ]
    after = await lab.read(view["drafted_id"])
    assert after["deploy"]["state"] == "moved"
    assert after["sandbox"]["state"] == "removed"
    assert len(lab.sandbox.asked) == 2, "a set-up workflow's copy is never asked for again"


async def test_a_copy_that_won_t_go_never_holds_the_set_up_back_and_the_sweep_removes_it(
    lab: Lab,
):
    view = await lab.answer(await lab.start())
    lab.sandbox.keeps_copies = True

    await lab.set_up(view)

    after = await lab.read(view["drafted_id"])
    assert after["deploy"]["state"] == "moved"
    assert len(lab.sandbox.n8n) == 1
    assert [r["sandbox"] for r in await lab.revisions(view["drafted_id"])] == ["built", "built"]

    lab.sandbox.keeps_copies = False
    await lab.drafted.copies.sweep()

    assert lab.sandbox.n8n == {}
    assert [r["sandbox"] for r in await lab.revisions(view["drafted_id"])] == [
        "removed",
        "removed",
    ]


async def test_with_no_sandbox_nothing_is_asked_and_the_card_says_unavailable(bare: Lab):
    view = await bare.answer(await bare.start())

    assert view["sandbox"] == {
        "state": "unavailable",
        "workflow_id": None,
        "findings": [],
        "sent_back": False,
    }
    assert [r["sandbox"] for r in await bare.revisions(view["drafted_id"])] == [None, None]
    assert (view["state"], view["can_deploy"]) == ("draft", True)
    await bare.set_up(view)
    assert (await bare.read(view["drafted_id"]))["deploy"]["state"] == "moved"
    assert bare.sandbox.asked == []


async def _no_names() -> list[str]:
    return []


async def test_two_drafted_workflows_with_one_digest_never_touch_each_others_copy(
    gatewayed: Gatewayed, monkeypatch: pytest.MonkeyPatch
):
    """The same words drafted twice at once can give the same plan, name and digest, since each
    reads the names in use before either is saved. Each drafted workflow gets its own copy, and
    one's Edit, Done, move back, restart and removal leave the other's as it was."""
    lab, sandbox = gatewayed.lab, gatewayed.gateway.sandbox
    monkeypatch.setattr(drafted_workflows, "names_in_use", lambda *_: _no_names())
    mine = await lab.answer(await lab.start())
    theirs = await lab.answer(await lab.start())
    [*_, my_newest] = await lab.revisions(mine["drafted_id"])
    [*_, their_newest] = await lab.revisions(theirs["drafted_id"])
    assert my_newest["digest"] == their_newest["digest"]
    my_copy, their_copy = mine["sandbox"]["workflow_id"], theirs["sandbox"]["workflow_id"]
    assert None not in (my_copy, their_copy) and my_copy != their_copy
    before = gatewayed.stored(their_copy)

    gatewayed.restart()
    lab.clock.ahead += timedelta(minutes=2)
    for view in (mine, theirs):
        assert (await lab.read(view["drafted_id"]))["sandbox"] == view["sandbox"]
    assert sandbox.calls.count("POST /api/v1/workflows") == 2, "each took its own back"

    opened = await lab.open(mine)
    assert opened["sandbox"]["workflow_id"] == my_copy
    sandbox.save_draft(my_copy, a_minute_later)
    done = await lab.done(mine)
    assert (done["made_by"], done["sandbox"]["workflow_id"]) == ("n8n", my_copy)
    assert sandbox.home_of(my_copy) == OWNER_PROJECT, "moved back once Done"
    assert gatewayed.stored(their_copy) == before
    assert not any(their_copy in call for call in sandbox.calls if call.startswith("PUT")), (
        "never written or moved"
    )

    await lab.set_up(theirs)
    assert their_copy not in sandbox.workflows
    assert (await lab.read(mine["drafted_id"]))["sandbox"]["workflow_id"] == my_copy
    assert my_copy in sandbox.workflows


def test_n8n_s_words_are_kept_short_with_any_key_hidden():
    key = "token=" + "k3y" * 6
    kept = findings_of(SandboxRefused((f"It holds {key} here", "", *(["x" * 900] * 9))))

    assert kept[0] == f"It holds {HIDDEN} here"
    assert len(kept) == FINDINGS_KEPT
    assert all(len(f) <= 500 for f in kept)
    assert findings_of(SandboxRefused(())) == ("n8n gave no reason.",)
    assert len(sent_back_words(kept)) <= 2000


# Edit in n8n and Done in n8n, in the sandbox (ADR 0058, decision 3)


def a_minute_later(document: dict[str, Any]) -> None:
    for node in document["nodes"]:
        if node["name"] == "Every Monday":
            at = node["parameters"]["rule"]["interval"][0]
            at["triggerAtMinute"] = at.get("triggerAtMinute", 0) + 1


def schedule_hour(document: dict[str, Any]) -> int:
    trigger = next(n for n in document["nodes"] if n["name"] == "Every Monday")
    return trigger["parameters"]["rule"]["interval"][0]["triggerAtHour"]


async def test_an_open_copy_is_never_made_again_or_removed_until_done(lab: Lab):
    view = await lab.answer(await lab.start())
    opened = await lab.open(view)
    workflow_id = opened["sandbox"]["workflow_id"]
    lab.sandbox.held[workflow_id]["nodes"][0]["notes"] = "Alice is changing this"
    asked = len(lab.sandbox.asked)

    lab.sandbox.index.clear()
    for _ in range(3):
        lab.clock.ahead += timedelta(minutes=2)
        await lab.read(view["drafted_id"])
    await lab.drafted.copies.sweep()

    assert len(lab.sandbox.asked) == asked, "a gateway that restarted is never asked again"
    assert lab.sandbox.removed == []
    assert lab.sandbox.held[workflow_id]["nodes"][0]["notes"] == "Alice is changing this"
    after = await lab.done(view)
    assert (after["made_by"], after["in_n8n"]) == ("n8n", None), "read by the id it kept"


async def test_edit_in_n8n_on_an_older_revision_names_the_newest(lab: Lab):
    view = await lab.answer(await lab.start())
    await lab.open(view)
    after = await lab.done(view)

    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n"
    r = await lab.call("alice", "POST", path, {"revision": view["revision"]})

    newest = {"detail": "A newer revision is below.", "revision": after["revision"]}
    assert (r.status_code, r.json()) == (409, newest)


async def test_done_keeps_the_edited_copy_as_the_new_revision_s_copy(lab: Lab):
    view = await lab.answer(await lab.start())
    opened = await lab.open(view)
    workflow_id = opened["sandbox"]["workflow_id"]
    for node in lab.sandbox.held[workflow_id]["nodes"]:
        if node["name"] == "Every Monday":
            node["parameters"]["rule"]["interval"][0]["triggerAtHour"] = 17
        node["position"] = [123, 456]

    after = await lab.done(view)

    one, two, three = await lab.revisions(view["drafted_id"])
    assert (three["made_by"], three["sandbox"], three["sandbox_workflow_id"]) == (
        "n8n",
        "built",
        workflow_id,
    )
    assert lab.sandbox.asked[-1] == (three["digest"], workflow_id)
    assert lab.sandbox.adopted == [workflow_id, workflow_id], "on Edit, then on Done"
    assert lab.sandbox.made == 1 and lab.sandbox.removed == [], "one copy all along"
    assert lab.sandbox.index == {(f"drafted:{view['drafted_id']}", three["digest"]): workflow_id}
    held = lab.sandbox.held[workflow_id]
    assert schedule_hour(held) == 17
    assert all(n["position"] != [123, 456] for n in held["nodes"]), "changed to the revision"
    assert after["sandbox"]["state"] == "built" and after["can_edit_in_n8n"] is False, "Bob reads"


async def test_done_with_nothing_changed_keeps_no_revision(lab: Lab):
    """Walk, 12 Dec 2026: Carol opened a draft's copy, touched nothing and pressed Done, and got
    Revision 2, the same as Revision 1. Done compares the copy with the revision it was opened
    from, as a change's Done does, so nothing is kept and the copy stays hers to change."""
    view = await lab.answer(await lab.start())
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"

    unchanged = await lab.call("alice", "POST", path)

    assert (unchanged.status_code, unchanged.json()["detail"]) == (409, "Nothing changed yet.")
    after = await lab.read(view["drafted_id"])
    assert (after["revision"], after["in_n8n"]["revision"]) == (view["revision"], view["revision"])
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}, "hers to change"


async def test_done_with_nothing_changed_puts_on_a_key_added_since_the_draft(lab: Lab):
    """K19: the card says to do this, so it must be all it takes."""
    lab.drafter.answers = [drafted(resolve_old_incidents())]
    view = await lab.start()
    added = "An Admin adds PagerDuty on Settings, Systems."
    assert view["why_not_deploy"] == (
        f"“Find old incidents” and “Resolve incidents” have no key yet. {added}"
    )
    lab.facts.keys.update(PAGERDUTY_KEY)
    await lab.open(view)

    after = await lab.done(view, touch=False)

    assert (after["revision"], after["why_not_deploy"]) == (view["revision"] + 1, None)


def wrote_on_the_sticky_note(document: dict[str, Any]) -> None:
    note = next(n for n in document["nodes"] if n["type"] == "n8n-nodes-base.stickyNote")
    note["parameters"]["content"] += "\nAsk Bob first."


def moved_a_block(document: dict[str, Any]) -> None:
    for node in document["nodes"]:
        if node["name"] == "Read new releases":
            node["position"] = [node["position"][0] + 200, node["position"][1] + 100]


def set_the_time_zone(document: dict[str, Any]) -> None:
    document["settings"]["timezone"] = "UTC"


@pytest.mark.parametrize(
    ("edits", "said"),
    [
        ((wrote_on_the_sticky_note,), "Nothing to save. Sticky notes aren’t kept."),
        ((moved_a_block,), "Nothing to save. Where blocks sit isn’t kept."),
        ((set_the_time_zone,), "Nothing to save. The time zone isn’t kept."),
        (
            (wrote_on_the_sticky_note, moved_a_block),
            "Nothing to save. Sticky notes and where blocks sit aren’t kept.",
        ),
        (
            (wrote_on_the_sticky_note, moved_a_block, set_the_time_zone),
            "Nothing to save. Sticky notes, where blocks sit and the time zone aren’t kept.",
        ),
    ],
)
async def test_done_with_only_what_the_platform_lays_out_again_says_it_isn_t_kept(
    lab: Lab, edits: tuple[Any, ...], said: str
):
    """Review of #463: Alice wrote on the Sticky Note, moved a block or set the time zone, and
    pressed Done. The layout puts each back as it was, so nothing is kept, and Done says what
    isn't, never a plain "Nothing changed yet." for what she did (principles 4 and 7)."""
    view = await lab.answer(await lab.start())
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    for edit in edits:
        edit(lab.sandbox.held[workflow_id])

    done = await lab.call(
        "alice", "POST", f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"
    )

    assert (done.status_code, done.json()["detail"]) == (409, said)
    after = await lab.read(view["drafted_id"])
    assert (after["revision"], after["in_n8n"]["revision"]) == (view["revision"], view["revision"])
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}, "hers to change"


def set_the_time_zone_to_default(document: dict[str, Any]) -> None:
    document["settings"]["timezone"] = "DEFAULT"


async def test_done_names_nothing_for_an_edit_that_runs_the_same(lab: Lab):
    """Review of the Done words: n8n's "DEFAULT" time zone runs on the team's zone, so it is not
    named as not kept (principle 7)."""
    view = await lab.answer(await lab.start())
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    set_the_time_zone_to_default(lab.sandbox.held[workflow_id])

    done = await lab.call(
        "alice", "POST", f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"
    )

    assert (done.status_code, done.json()["detail"]) == (409, "Nothing changed yet.")


def test_a_whole_number_n8n_gives_back_as_a_float_is_not_a_changed_sticky_note():
    note = {"type": "n8n-nodes-base.stickyNote", "parameters": {"width": 240}, "position": [0, 1]}
    again = {**note, "parameters": {"width": 240.0}, "position": [0.0, 1.0]}

    assert not_kept({"nodes": [again]}, {"nodes": [note]}, "Asia/Singapore") is None


async def test_done_with_only_a_key_picked_keeps_a_revision_that_says_it_isn_t_kept(lab: Lab):
    """A key Alice picked in n8n runs as before once the platform's keys go back on, but she did
    it, so Done keeps a revision whose card says the key isn't kept, never "Nothing changed yet."
    """
    view = await lab.answer(await lab.start())
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    for node in lab.sandbox.held[workflow_id]["nodes"]:
        if node["name"] == "Propose a ticket":
            node["credentials"] = {"jiraSoftwareCloudApi": {"id": "my-own", "name": "Mine"}}

    done = await lab.done(view, touch=False)

    assert done["revision"] == view["revision"] + 1
    assert done["notes"] == [
        "The key picked on “Propose a ticket” in n8n isn’t kept. The platform puts on only the "
        "keys it may use."
    ]


async def test_done_that_keeps_a_revision_names_a_time_zone_it_doesn_t_keep(lab: Lab):
    """I28: Alice moved the run a minute later and set the time zone. Done keeps a revision with
    the new time, and the layout puts the team's time zone back, so its card says the time zone
    isn't kept, in the words Done uses when nothing is kept (principles 4 and 7)."""
    view = await lab.answer(await lab.start())
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    set_the_time_zone(lab.sandbox.held[workflow_id])

    done = await lab.done(view)

    assert done["revision"] == view["revision"] + 1
    assert done["notes"] == ["The time zone isn’t kept."]


async def test_done_that_keeps_a_revision_names_no_time_zone_left_as_it_was(lab: Lab):
    view = await lab.answer(await lab.start())
    await lab.open(view)

    done = await lab.done(view)

    assert (done["revision"], done["notes"]) == (view["revision"] + 1, [])


async def test_a_step_s_number_set_in_n8n_shows_as_chosen_there_never_as_a_guess(lab: Lab):
    """ADR 0070, section 5. Setting it back to 0 there asks every time again."""
    lab.drafter.answers = [drafted(resolve_old_incidents())]
    view = await lab.start()
    for number, shown in ((50, "Only above 50 records"), (0, "Every time")):
        workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
        [step] = [
            node
            for node in lab.sandbox.held[workflow_id]["nodes"]
            if node["type"] == "CUSTOM.wabAskForYes"
        ]
        step["parameters"]["askAbove"] = number

        view = await lab.done(view, touch=False)

        [setting] = [s for s in view["settings"] if s["kind"] == "ask_above"]
        assert (setting["value"], setting["mark"], setting["how"], setting["said"]) == (
            shown,
            "filled",
            "n8n",
            "Alice typed it in n8n",
        )
        assert view["asks_above"] == (number or None)


async def test_safety_done_takes_the_usual_number_off_a_step_now_before_our_own_changes(lab: Lab):
    """ADR 0061, section 6: that step asks on every run unless a person gives it a number."""
    lab.drafter.answers = [drafted(resolve_old_incidents())]
    view = await lab.start()
    assert view["asks_above"] == 20
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    ours = json.loads(json.dumps(laid(release_check())).replace("Ask for a yes", "Ask an Approver"))
    [step] = [node for node in ours["nodes"] if node["type"] == "CUSTOM.wabAskForYes"]
    step["parameters"]["askAbove"] = 20
    held = lab.sandbox.held[workflow_id]
    held["nodes"], held["connections"] = ours["nodes"], ours["connections"]

    done = await lab.done(view, touch=False)

    assert done["revision"] == view["revision"] + 1
    assert (done["asks_above"], done["asks_note"]) == (None, None)
    assert [s for s in done["settings"] if s["kind"] == "ask_above"] == []


async def test_done_reads_a_copy_n8ns_editor_saved_with_its_defaults_left_out(lab: Lab):
    """n8n's editor leaves the Read's source out as it saves, since it is at its default. Done
    still finds the repository where a repository goes (walkthrough 3 Dec, blocker 1)."""
    view = await lab.answer(await lab.start())
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    saved_in_n8ns_editor(lab.sandbox.held[workflow_id])
    a_minute_later(lab.sandbox.held[workflow_id])

    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"
    done = await lab.call("alice", "POST", path)

    assert done.status_code == 200, done.text
    assert (done.json()["revision"], done.json()["in_n8n"]) == (3, None)
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT document FROM builder.drafted_revisions"
                " WHERE drafted_id = %s AND revision = 3",
                (view["drafted_id"],),
            )
        ).fetchone()
    assert row is not None
    [read] = [n for n in row["document"]["nodes"] if n["type"] == "CUSTOM.wabRead"]
    assert read["parameters"] == {"source": "github_releases", "place": "langchain-ai/langgraph"}


async def test_done_moves_the_edited_copy_back_to_the_gateways_space_by_the_id_it_kept(lab: Lab):
    view = await lab.answer(await lab.start())
    opened = await lab.open(view)
    workflow_id = opened["sandbox"]["workflow_id"]
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}

    await lab.done(view)

    _, two, three = await lab.revisions(view["drafted_id"])
    assert lab.sandbox.returns[0] == (two["digest"], workflow_id), "before Done reads it"
    assert {kept for _, kept in lab.sandbox.returns} == {workflow_id}, "only the kept id moves"
    assert lab.sandbox.returns[-1] == (three["digest"], workflow_id)
    assert lab.sandbox.spaces == {}, "Alice can no longer edit a copy the platform doesn't track"


async def test_done_keeps_nothing_while_the_copy_can_t_leave_the_person_s_space(lab: Lab):
    """What Done reads is final: the copy leaves Alice's space first. While the sandbox won't
    take it back, Done keeps no revision, so nothing she saves there goes unseen in what is
    sent."""
    view = await lab.answer(await lab.start())
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    lab.sandbox.keeps_in_spaces = True
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"

    stuck = await lab.call("alice", "POST", path)

    assert stuck.status_code == 503, "Done kept it while Alice could still change her copy"
    assert stuck.json()["detail"] == NOT_READ
    after = await lab.read(view["drafted_id"])
    assert (after["revision"], after["can_deploy"]) == (view["revision"], False)
    assert after["in_n8n"] is not None
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}


async def test_a_done_that_keeps_nothing_leaves_the_copy_in_the_person_s_space(lab: Lab):
    view = await lab.answer(await lab.start())
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    for node in lab.sandbox.held[workflow_id]["nodes"]:
        if node["name"] == "Read new releases":
            node["onError"] = "continueRegularOutput"
    lab.sandbox.index.clear()
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"

    refused = await lab.call("alice", "POST", path)

    assert refused.status_code == 409 and "onError" in refused.json()["detail"]
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}, "even after a restart"
    assert (await lab.read(view["drafted_id"]))["in_n8n"]["revision"] == view["revision"]


async def left_in_her_space(lab: Lab, view: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """A drafted workflow Done kept while its copy stayed in Alice's space, marked to move back,
    as Done kept one before it took the copy back first."""
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    after = await lab.done(view)
    async with lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.drafted_revisions SET sandbox_move_back = true"
            " WHERE drafted_id = %s AND revision = %s",
            (view["drafted_id"], after["revision"]),
        )
    lab.sandbox.spaces[workflow_id] = "alice@example.test"
    lab.sandbox.returns.clear()
    return workflow_id, after


async def test_a_copy_left_in_a_person_s_space_is_moved_back_by_the_sweep(lab: Lab):
    view = await lab.answer(await lab.start())
    workflow_id, _ = await left_in_her_space(lab, view)
    lab.sandbox.keeps_in_spaces = True

    await lab.drafted.copies.sweep()

    kept = (await lab.revisions(view["drafted_id"]))[-1]
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}
    assert await lab.moving_back(view["drafted_id"]) == [kept["revision"]]
    assert lab.sandbox.returns == [(kept["digest"], workflow_id)]

    lab.sandbox.keeps_in_spaces = False
    await lab.drafted.copies.sweep()
    await lab.drafted.copies.sweep()

    assert lab.sandbox.spaces == {}
    assert await lab.moving_back(view["drafted_id"]) == []
    assert len(lab.sandbox.returns) == 2, "once back, never moved again"


async def test_the_sweep_never_moves_back_a_copy_open_for_editing_again(lab: Lab):
    view = await lab.answer(await lab.start())
    _, after = await left_in_her_space(lab, view)
    workflow_id = (await lab.open(after))["sandbox"]["workflow_id"]

    await lab.drafted.copies.sweep()

    assert lab.sandbox.returns == [], "opening it again cleared the mark"
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}
    assert await lab.moving_back(view["drafted_id"]) == []
    done = await lab.done(after)
    assert lab.sandbox.spaces == {} and await lab.moving_back(view["drafted_id"]) == []
    assert done["revision"] == 4


async def test_a_move_is_for_the_exact_copy_the_builder_asked_for(lab: Lab):
    view = await lab.answer(await lab.start())
    opened = await lab.open(view)
    workflow_id = opened["sandbox"]["workflow_id"]
    assert lab.sandbox.moves[-1][1] == workflow_id, "the move names the id ready() answered"
    assert (await lab.read(view["drafted_id"]))["in_n8n"]["revision"] == opened["revision"]


async def test_a_move_of_another_workflow_is_refused_and_recorded_nowhere(lab: Lab):
    view = await lab.answer(await lab.start())
    lab.sandbox.moves_to = "wfSomeoneElses"

    refused = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n",
        {"revision": view["revision"]},
    )

    assert (refused.status_code, refused.json()["detail"]) == (409, NOT_THIS_COPY)
    after = await lab.read(view["drafted_id"])
    assert after["in_n8n"] is None
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT in_n8n_id FROM builder.drafted_workflows WHERE drafted_id = %s",
                (view["drafted_id"],),
            )
        ).fetchone()
    assert row is not None and row["in_n8n_id"] is None


async def test_a_copy_the_sandbox_won_t_take_back_is_refused_and_removed(lab: Lab):
    view = await lab.answer(await lab.start())
    opened = await lab.open(view)
    workflow_id = opened["sandbox"]["workflow_id"]
    lab.sandbox.refuses = [(SAYS_NO,)]

    after = await lab.done(view)

    assert (after["made_by"], after["revision"]) == ("n8n", 3)
    assert after["sandbox"] == {
        "state": "refused",
        "workflow_id": None,
        "findings": [SAYS_NO],
        "sent_back": False,
    }
    assert len(lab.drafter.asked) == 1, "a person's revision never goes back to the drafter"
    assert [removed for _, removed in lab.sandbox.removed] == [workflow_id]
    assert lab.sandbox.n8n == {}
    refused = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n",
        {"revision": after["revision"]},
    )
    assert (refused.status_code, refused.json()["detail"]) == (409, REFUSED_THERE)


async def test_a_copy_lost_while_open_says_so_and_frees_the_draft(lab: Lab):
    view = await lab.answer(await lab.start())
    opened = await lab.open(view)
    lab.sandbox.n8n.pop(opened["sandbox"]["workflow_id"])

    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"
    gone = await lab.call("alice", "POST", path)

    assert (gone.status_code, gone.json()["detail"]) == (409, GONE_IN_N8N)
    after = await lab.read(view["drafted_id"])
    assert (after["in_n8n"], after["revision"]) == (None, 2)


async def test_a_refused_done_leaves_stop_editing_which_gives_the_draft_its_ways_out_back(
    lab: Lab,
):
    """Done refuses a copy it can't read back, and the copy stays open to put right. Stop editing
    is the way out when the person can't: nothing changed in the sandbox is kept, the copy is
    the revision again in the gateway's own space, and the draft can be changed, opened again or
    turned on as before (walkthrough 3 Dec, blocker 1)."""
    view = await lab.answer(await lab.start())
    drafted_id = view["drafted_id"]
    before = (await lab.call("alice", "GET", f"/api/v1/drafted-workflows/{drafted_id}")).json()
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    for node in lab.sandbox.held[workflow_id]["nodes"]:
        if node["type"] == "CUSTOM.wabRead":
            node["parameters"]["place"] = "<<nowhere>>"
    refused = await lab.call("alice", "POST", f"/api/v1/drafted-workflows/{drafted_id}/n8n/done")
    assert refused.status_code == 409, refused.text
    stuck = (await lab.call("alice", "GET", f"/api/v1/drafted-workflows/{drafted_id}")).json()
    assert stuck["in_n8n"] is not None and stuck["can_deploy"] is False

    stop = f"/api/v1/drafted-workflows/{drafted_id}/n8n/stop"
    carol = await lab.call("carol", "POST", stop)
    assert (carol.status_code, carol.json()["detail"]) == (403, only_the_opener("Alice"))
    stopped = await lab.call("alice", "POST", stop)
    await lab.drafted.settle()

    assert stopped.status_code == 200, stopped.text
    after = (await lab.call("alice", "GET", f"/api/v1/drafted-workflows/{drafted_id}")).json()
    ways = ("in_n8n", "revision", "can_deploy", "why_not_deploy", "can_edit_in_n8n")
    assert {k: after[k] for k in ways} == {k: before[k] for k in ways}
    assert lab.sandbox.spaces == {}, "the copy went back to the gateway's own space"
    held = lab.sandbox.held[workflow_id]
    assert "<<nowhere>>" not in json.dumps(held), "nothing changed in n8n is kept"
    again = await lab.call("alice", "POST", stop)
    assert again.status_code == 200, "stopping a draft nobody has open changes nothing"


async def test_stop_editing_frees_the_draft_only_once_the_copy_left_the_person_s_space(lab: Lab):
    """The safety review's m5: Stop editing freed the draft, then changed the copy back in the
    background. While the sandbox didn't answer, the edited copy stayed in Alice's space and the
    draft could be sent. Now the copy leaves her space first, as Done takes it."""
    view = await lab.answer(await lab.start())
    drafted_id = view["drafted_id"]
    workflow_id = (await lab.open(view))["sandbox"]["workflow_id"]
    lab.sandbox.keeps_in_spaces = True
    stop = f"/api/v1/drafted-workflows/{drafted_id}/n8n/stop"

    stuck = await lab.call("alice", "POST", stop)

    assert stuck.status_code == 503, "Stop freed the draft while Alice could still change her copy"
    assert stuck.json()["detail"] == NOT_READ
    after = await lab.read(drafted_id)
    assert (after["in_n8n"] is not None, after["can_deploy"]) == (True, False)
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}

    lab.sandbox.keeps_in_spaces = False
    stopped = await lab.call("alice", "POST", stop)

    assert stopped.status_code == 200, stopped.text
    assert lab.sandbox.spaces == {}, "out of her space before the draft is free"
    assert stopped.json()["in_n8n"] is None


async def lost_in_the_sandbox(gatewayed: Gatewayed) -> tuple[dict[str, Any], str]:
    """Alice has the draft open in the sandbox n8n, then the sandbox n8n starts again with nothing,
    as after a reset, and so does the gateway (walkthrough 2, dw_01M8WP6EJW...)."""
    lab = gatewayed.lab
    view = await lab.answer(await lab.start())
    opened = await lab.open(view)
    gatewayed.gateway.sandbox.workflows.clear()
    gatewayed.restart()
    lab.clock.ahead += timedelta(minutes=2)
    return view, opened["sandbox"]["workflow_id"]


async def test_stop_editing_works_once_the_sandbox_lost_the_copy(gatewayed: Gatewayed):
    lab = gatewayed.lab
    view, lost = await lost_in_the_sandbox(gatewayed)
    drafted_id = view["drafted_id"]

    stopped = await lab.call("alice", "POST", f"/api/v1/drafted-workflows/{drafted_id}/n8n/stop")
    await lab.drafted.settle()

    assert stopped.status_code == 200, stopped.text
    after = await lab.read(drafted_id)
    assert after["in_n8n"] is None
    assert after["sandbox"]["state"] == "built" and after["sandbox"]["workflow_id"] != lost


async def test_a_draft_whose_copy_the_sandbox_lost_is_no_longer_said_to_be_open_there(
    gatewayed: Gatewayed,
):
    """Nothing asked about a copy someone has open, so after a reset the draft said In n8n for
    good, with an editor link to a workflow n8n no longer has, and Done and Stop editing as its
    only ways out. A read now asks, at most once a minute, and a copy the sandbox no longer
    holds ends the editing as Stop editing does: the draft gets a new copy, to open again."""
    lab = gatewayed.lab
    view, lost = await lost_in_the_sandbox(gatewayed)
    drafted_id = view["drafted_id"]

    await lab.read(drafted_id)
    await lab.drafted.settle()

    after = (await lab.call("alice", "GET", f"/api/v1/drafted-workflows/{drafted_id}")).json()
    assert after["in_n8n"] is None
    assert after["sandbox"]["state"] == "built" and after["sandbox"]["workflow_id"] != lost
    assert after["can_edit_in_n8n"] is True


async def test_the_workflows_list_notices_a_copy_the_sandbox_lost(gatewayed: Gatewayed):
    """Walkthrough 3, B-00 and C-01: Workflows listed a draft as In n8n after the sandbox lost its
    copy, until the draft itself was opened. A list asks as a read does, at most once a minute
    for each draft open there, so its next read is honest."""
    lab = gatewayed.lab
    view, _ = await lost_in_the_sandbox(gatewayed)
    listed = "/api/v1/drafted-workflows"

    await lab.call("alice", "GET", listed)
    await lab.drafted.settle()

    after = (await lab.call("alice", "GET", listed)).json()["drafted"]
    assert [d["in_n8n"] for d in after if d["drafted_id"] == view["drafted_id"]] == [False]


async def test_an_open_copy_the_sandbox_can_t_show_now_stays_open(lab: Lab):
    view = await lab.answer(await lab.start())
    await lab.open(view)
    lab.sandbox.down = True
    lab.clock.ahead += timedelta(minutes=2)

    await lab.read(view["drafted_id"])

    assert (await lab.read(view["drafted_id"]))["in_n8n"] is not None, "it may still be there"


async def test_a_sandbox_that_doesn_t_answer_on_done_changes_nothing(lab: Lab):
    view = await lab.answer(await lab.start())
    await lab.open(view)
    lab.sandbox.down = True

    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"
    down = await lab.call("alice", "POST", path)

    assert (down.status_code, down.json()["detail"]) == (503, NOT_READ)
    assert (await lab.read(view["drafted_id"]))["in_n8n"] is not None


# Build it in the sandbox (ADR 0058, point 6)

IN_SANDBOX = "/api/v1/drafted-workflows/in-sandbox"


async def build(lab: Lab, user: str = "alice", key: str | None = None) -> httpx.Response:
    headers = {"X-Dev-User": user, **({} if key is None else {"Idempotency-Key": key})}
    return await lab.client.post(IN_SANDBOX, headers=headers)


async def test_build_it_in_the_sandbox_opens_a_new_workflow_in_your_own_space_there(lab: Lab):
    built = await build(lab)

    assert built.status_code == 201, built.text
    view = built.json()
    workflow_id = view["sandbox"]["workflow_id"]
    assert (view["revision"], view["made_by"], view["words"]) == (1, "n8n", BUILT_IN_SANDBOX)
    assert view["in_n8n"]["editor_url"] == f"http://sandbox.localhost:5690/workflow/{workflow_id}"
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}
    assert lab.sandbox.owners == {f"drafted:{view['drafted_id']}"}
    [one] = await lab.revisions(view["drafted_id"])
    assert (one["made_by"], one["sandbox"]) == ("n8n", "built")


async def test_a_workflow_built_in_the_sandbox_says_so_on_its_note_and_takes_a_free_name(lab: Lab):
    """Walk 7, S2-02 and the name clashes: the note said "Drafted by the Workflow drafter." and
    four workflows were named "New workflow"."""
    first = (await build(lab)).json()
    second = (await build(lab, "alice", "again")).json()

    assert (first["name"], second["name"]) == ("New workflow", "New workflow 2")
    for view in (first, second):
        held = lab.sandbox.held[view["sandbox"]["workflow_id"]]
        [note] = [n for n in held["nodes"] if n["type"] == "n8n-nodes-base.stickyNote"]
        content = note["parameters"]["content"]
        assert "Built by hand in n8n." in content
        assert "Workflow drafter" not in content


async def test_done_reads_a_workflow_built_from_nothing_back_as_any_draft_s(lab: Lab):
    view = (await build(lab)).json()
    held = lab.sandbox.held[view["sandbox"]["workflow_id"]]
    trigger = next(n for n in held["nodes"] if n["type"] == "n8n-nodes-base.manualTrigger")
    held["name"] = "Morning check"
    held["nodes"].append(
        {
            "id": "c0ffee00-0000-4000-8000-000000000001",
            "name": "Nothing to do",
            "type": "n8n-nodes-base.noOp",
            "typeVersion": 1,
            "position": [400, 0],
            "parameters": {},
        }
    )
    held["connections"][trigger["name"]] = {
        "main": [[{"node": "Nothing to do", "type": "main", "index": 0}]]
    }

    after = await lab.done(view)

    assert (after["revision"], after["made_by"], after["name"]) == (2, "n8n", "Morning check")
    assert (after["state"], after["in_n8n"]) == ("draft", None)
    assert [b["name"] for b in after["blocks"]][-3:] == [
        trigger["name"],
        "Record the run",
        "Nothing to do",
    ], "the layout puts Record the run after the trigger"
    assert after["report"] is not None, "checked again, as any read-back"


SAYS_WHICH_SIGN_IN = (
    "“Read the sheet” signs in with the key on Settings, Systems, not as a person. Share the "
    "sheet with the service account’s email."
)


def signs_in(document: dict[str, Any], how: str | None) -> None:
    [step] = [n for n in document["nodes"] if n["name"] == "Read the sheet"]
    step["parameters"].pop("authentication", None)
    if how is not None:
        step["parameters"]["authentication"] = how


@pytest.mark.parametrize("how", ["oAuth2", None], ids=["named", "left-out-as-n8n-s-default"])
async def test_done_says_a_sheets_step_set_to_google_s_sign_in_keeps_the_platform_s_key(
    lab: Lab, how: str | None
):
    """ADR 0078, section 2, point 4. n8n's editor leaves out a value it starts on, so a step set
    to a person's own Google account comes back naming no way at all."""
    lab.facts.keys["wab-s-made-up"] = made_key("sheets", "googleApi", bound=True)
    view = (await build(lab)).json()
    held = lab.sandbox.held[view["sandbox"]["workflow_id"]]
    trigger = next(n for n in held["nodes"] if n["type"] == "n8n-nodes-base.manualTrigger")
    held["nodes"].append(
        {
            "id": "c0ffee00-0000-4000-8000-000000000003",
            "name": "Read the sheet",
            "type": "n8n-nodes-base.googleSheets",
            "typeVersion": 4.7,
            "position": [400, 0],
            "parameters": {"operation": "read"},
        }
    )
    held["connections"][trigger["name"]] = {
        "main": [[{"node": "Read the sheet", "type": "main", "index": 0}]]
    }
    signs_in(held, how)

    kept = await lab.done(view)

    assert kept["notes"] == [SAYS_WHICH_SIGN_IN]

    workflow_id = (await lab.open(kept))["sandbox"]["workflow_id"]
    signs_in(lab.sandbox.held[workflow_id], how)
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"
    nothing_else = await lab.call("alice", "POST", path)

    assert (nothing_else.status_code, nothing_else.json()["detail"]) == (
        409,
        f"Nothing to save. {SAYS_WHICH_SIGN_IN}",
    )


def test_a_sheets_step_on_the_platform_s_way_is_not_named():
    """n8n's first version of the block starts on the service account, so one that names no way
    is already on it."""

    def step(version: float, parameters: dict[str, Any]) -> dict[str, Any]:
        kind = "n8n-nodes-base.googleSheets"
        node = {"name": "Read", "type": kind, "typeVersion": version, "parameters": parameters}
        return {"nodes": [node]}

    ours = step(4.7, {"authentication": "serviceAccount"})
    assert sign_ins_not_kept(ours, ours) == ()
    assert sign_ins_not_kept(step(1, {}), step(1, {"authentication": "serviceAccount"})) == ()
    assert sign_ins_not_kept(step(4.7, {}), step(4.7, {})) == (), "no key, so nothing is switched"


async def test_done_keeps_a_wire_drawn_from_start_from_the_portal_and_the_note_says_who_built_it(
    lab: Lab,
):
    """Walk 8, major 3 and R-H1-01: Carol wired Start from the Portal to a Set block. The version
    Done stored had no links at all, and the copy's note said it was drafted by the drafter."""
    view = (await build(lab)).json()
    workflow_id = view["sandbox"]["workflow_id"]
    held = lab.sandbox.held[workflow_id]
    [start] = [n["name"] for n in held["nodes"] if n["type"] == "CUSTOM.wabStartFromPortal"]
    held["nodes"].append(
        {
            "id": "c0ffee00-0000-4000-8000-000000000002",
            "name": "Edit Fields",
            "type": "n8n-nodes-base.set",
            "typeVersion": 3.4,
            "position": [400, 0],
            "parameters": {"assignments": {"assignments": []}, "options": {}},
        }
    )
    held["connections"][start] = {"main": [[{"node": "Edit Fields", "type": "main", "index": 0}]]}

    after = await lab.done(view)

    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT document FROM builder.drafted_revisions"
                " WHERE drafted_id = %s AND revision = 2",
                (view["drafted_id"],),
            )
        ).fetchone()
    assert row is not None
    kept = row["document"]
    names = {n["name"]: n["type"] for n in kept["nodes"]}
    [start] = [name for name, kind in names.items() if kind == "CUSTOM.wabStartFromPortal"]
    led = {t["node"] for t in kept["connections"][start]["main"][0]}
    onward = {
        t["node"]
        for name in led
        if names[name] == "CUSTOM.wabRecordTheRun"
        for t in kept["connections"][name]["main"][0]
    }
    assert "Edit Fields" in led | onward, kept["connections"]
    [note] = [n for n in kept["nodes"] if n["type"] == "n8n-nodes-base.stickyNote"]
    assert "Built by hand in n8n." in note["parameters"]["content"]
    assert "Workflow drafter" not in note["parameters"]["content"]
    copy = lab.sandbox.held[after["sandbox"]["workflow_id"]]
    [note] = [n for n in copy["nodes"] if n["type"] == "n8n-nodes-base.stickyNote"]
    assert "Workflow drafter" not in note["parameters"]["content"]


async def test_the_same_key_answers_the_workflow_it_built_opened_again(lab: Lab):
    first = (await build(lab, key="press-1")).json()
    again = await build(lab, key="press-1")

    assert again.status_code == 201, again.text
    assert again.json()["drafted_id"] == first["drafted_id"]
    assert lab.sandbox.made == 1


async def test_build_it_in_the_sandbox_is_refused_with_the_words_edit_in_n8n_uses(lab: Lab):
    lab.editors.waiting = frozenset({"alice"})
    waiting = await build(lab)
    no_access = await build(lab, "bob")

    assert (waiting.status_code, waiting.json()["detail"]) == (409, SET_PASSWORD)
    assert no_access.status_code == 403
    assert lab.sandbox.made == 0
    async with lab.db.connection("builder") as conn:
        made = await (
            await conn.execute("SELECT count(*) FROM builder.drafted_workflows")
        ).fetchone()
    assert made is not None and made["count"] == 0, "nothing is made for someone who can't open it"


async def test_with_no_sandbox_build_it_in_the_sandbox_isn_t_there(bare: Lab):
    refused = await build(bare)

    assert (refused.status_code, refused.json()["detail"]) == (409, NO_EDITING)
    assert bare.sandbox.asked == []


async def test_who_began_a_workflow_is_the_same_for_its_note_and_a_later_change(lab: Lab):
    """Walk 10, minor 5: a change's note names who made the workflow as its layout did."""
    built = (await build(lab)).json()
    drafted = await lab.start()

    async with lab.db.connection("builder") as conn:
        made: list[str | None] = []
        for view in (built, drafted):
            row = await (
                await conn.execute(
                    "SELECT use_case_id FROM builder.drafted_workflows WHERE drafted_id = %s",
                    (view["drafted_id"],),
                )
            ).fetchone()
            assert row is not None
            made.append(await drafted_workflows.made_of(conn, row["use_case_id"]))
        unknown = await drafted_workflows.made_of(conn, "uc_00000000000000000000000000")

    assert (made, unknown) == (["person", "drafter"], None)
