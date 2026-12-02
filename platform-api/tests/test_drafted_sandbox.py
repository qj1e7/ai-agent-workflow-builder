"""Drafts built in the sandbox n8n, as the builder keeps them (ADR 0058, decisions 1, 2, 4 and 6).
Each new revision's copy is asked for in the background once the revision is kept, and the
builder keeps the copy's id with the revision. A copy the sandbox n8n refuses goes back to the
drafter once for each drafted workflow, as an Edit with n8n's words. A copy lost to a restart is
made again, or taken back by its kept id. Every copy goes once the drafted workflow is set up, and
a copy that won't go never holds the set-up back. With no sandbox, nothing is asked."""

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder.drafted_sandbox import (
    FINDINGS_KEPT,
    findings_of,
    sent_back_words,
)
from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS
from platform_api.builder.drafted_workflows import DraftedWorkflows
from platform_api.builder.workflow_report import HIDDEN
from platform_api.db import Database, utcnow
from platform_api.orchestration import (
    DraftCopyOut,
    SandboxDidntAnswer,
    SandboxRefused,
)
from platform_api.orchestration.people_store import People
from platform_api.orchestration.setup_approvals import SetUpApprovals
from platform_api.shared import TEAM_TIME_ZONE
from tests.conftest import PostgresUrls, truncate_all
from tests.support import LOCAL_ENV
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import Channels, Drafter, Facts, N8n, Staff, drafted
from tests.test_setup_approvals import Channel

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
class Sandbox:
    """The gateway's routes for a draft's copy, faked. `n8n` is what the sandbox n8n holds, a
    digest by workflow id, and `index` what the gateway remembers, a workflow id by digest."""

    n8n: dict[str, str] = field(default_factory=dict[str, str])
    index: dict[str, str] = field(default_factory=dict[str, str])
    asked: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])
    """Each ask to make a copy: the digest, and the id the builder kept."""
    refuses: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])
    """n8n's words for the next asks, one ask each."""
    down: bool = False
    keeps_copies: bool = False
    removed: list[str] = field(default_factory=list[str])
    made: int = 0

    async def make_draft_copy(
        self, digest: str, version: Mapping[str, Any], workflow_id: str | None = None
    ) -> DraftCopyOut | SandboxRefused | SandboxDidntAnswer:
        self.asked.append((digest, workflow_id))
        if self.down:
            return SandboxDidntAnswer()
        if self.refuses:
            return SandboxRefused(self.refuses.pop(0))
        held = self.index.get(digest)
        if held is not None and held in self.n8n:
            return DraftCopyOut(digest=digest, workflow_id=held, person=None, made=False)
        if workflow_id is not None and self.n8n.get(workflow_id) == digest:
            self.index[digest] = workflow_id
            return DraftCopyOut(digest=digest, workflow_id=workflow_id, person=None, made=False)
        self.made += 1
        made = f"wfSandbox{self.made}"
        self.n8n[made] = digest
        self.index[digest] = made
        return DraftCopyOut(digest=digest, workflow_id=made, person=None, made=True)

    async def remove_draft_copy(self, digest: str) -> SandboxDidntAnswer | None:
        if self.keeps_copies:
            return SandboxDidntAnswer()
        self.removed.append(digest)
        held = self.index.pop(digest, None)
        if held is not None:
            self.n8n.pop(held, None)
        return None


@dataclass
class Lab:
    db: Database
    clock: Clock
    drafted: DraftedWorkflows
    approvals: SetUpApprovals
    drafter: Drafter
    sandbox: Sandbox
    client: httpx.AsyncClient

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.client.request(method, path, headers={"X-Dev-User": user}, json=body)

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
        path = f"/api/v1/drafted-workflows/{view['drafted_id']}/send"
        sent = await self.call("carol", "POST", path, {"revision": view["revision"]})
        assert sent.status_code == 200, sent.text
        approval_id = sent.json()["approval"]["approval_id"]
        page = (await self.call("bob", "GET", f"/api/v1/setup-approvals/{approval_id}")).json()
        decided = await self.call(
            "bob",
            "POST",
            f"/api/v1/setup-approvals/{approval_id}/decisions",
            {"verdict": "approve", "digest": page["digest"]},
        )
        assert decided.status_code == 201, decided.text
        await self.approvals.work_once()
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


async def lab_of(postgres: PostgresUrls, sandbox: Sandbox | None) -> AsyncIterator[Lab]:
    truncate_all(postgres.owner)
    clock = Clock()
    db = Database(postgres.contexts, clock=clock)
    await db.open()
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    drafter = Drafter(answers=[drafted(release_check()), drafted(release_check("friday 09:00"))])
    approvals = SetUpApprovals(db, Channel(), people, "https://portal.example", TEAM_TIME_ZONE)
    drafted_workflows = DraftedWorkflows(
        db,
        drafter,
        approvals,
        Facts(),
        N8n(),
        "https://portal.example",
        TEAM_TIME_ZONE.key,
        Channels(),
        Staff(),
        "https://n8n.example",
        sandbox=sandbox,
    )
    approvals.serve(drafted_workflows)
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
    three = (await lab.revisions(drafted_id))[2]
    assert three["digest"] != one["digest"]
    assert (three["sandbox"], three["sandbox_workflow_id"]) == ("built", "wfSandbox2")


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
    assert view["can_send"] is True, "n8n's words are advice on the card, not a block"


async def test_a_refusal_is_not_sent_back_while_the_revision_waits_for_an_approver(lab: Lab):
    view = await lab.answer(await lab.start())
    drafted_id = view["drafted_id"]
    lab.sandbox.down = True
    r = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        {"words": "post at 10:00 instead", "revision": 2},
    )
    assert r.status_code == 202, r.text
    await lab.drafted.settle()
    changed = await lab.read(drafted_id)
    assert (changed["made_by"], changed["sandbox"]["state"]) == ("drafter", "not_answered")
    path = f"/api/v1/drafted-workflows/{drafted_id}/send"
    sent = await lab.call("carol", "POST", path, {"revision": changed["revision"]})
    assert sent.status_code == 200, sent.text
    lab.sandbox.down = False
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
    assert (lab.sandbox.made, lab.sandbox.index) == (2, {one["digest"]: "wfSandbox2"})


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

    assert lab.sandbox.removed == [one["digest"], two["digest"]], "both share one copy"
    assert lab.sandbox.n8n == {}
    assert [r["sandbox"] for r in await lab.revisions(view["drafted_id"])] == [
        "removed",
        "removed",
    ]
    after = await lab.read(view["drafted_id"])
    assert after["set_up"]["state"] == "set_up"
    assert after["sandbox"]["state"] == "removed"
    assert len(lab.sandbox.asked) == 2, "a set-up workflow's copy is never asked for again"


async def test_a_copy_that_won_t_go_never_holds_the_set_up_back_and_the_sweep_removes_it(
    lab: Lab,
):
    view = await lab.answer(await lab.start())
    lab.sandbox.keeps_copies = True

    await lab.set_up(view)

    after = await lab.read(view["drafted_id"])
    assert after["set_up"]["state"] == "set_up"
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
    assert (view["state"], view["can_send"]) == ("draft", True)
    await bare.set_up(view)
    assert (await bare.read(view["drafted_id"]))["set_up"]["state"] == "set_up"
    assert bare.sandbox.asked == []


def test_n8n_s_words_are_kept_short_with_any_key_hidden():
    key = "token=" + "k3y" * 6
    kept = findings_of(SandboxRefused((f"It holds {key} here", "", *(["x" * 900] * 9))))

    assert kept[0] == f"It holds {HIDDEN} here"
    assert len(kept) == FINDINGS_KEPT
    assert all(len(f) <= 500 for f in kept)
    assert findings_of(SandboxRefused(())) == ("n8n gave no reason.",)
    assert len(sent_back_words(kept)) <= 2000
