"""Drafted workflows, end to end in platform-api with the drafter, n8n and Teams faked (ADR 0051,
build step 6): the words go to the drafter unchanged, code lays the plan out and checks it, a
revision is sent only when nothing is needed and nothing is flagged, any Approver who is not a
party approves that exact digest, and only that digest is set up as a Draft."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder.checks_before_deploy import WriteLines
from platform_api.builder.deploys import (
    APPROVED_JIRA,
    Deploy,
    Deploys,
    HeldNow,
    Live,
    Passed,
    Stop,
    SystemPlace,
)
from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS
from platform_api.builder.drafted_workflows import (
    CHANGED,
    KEY_PASTED,
    N8N_NOT_READY,
    PAUSED,
    DraftedWorkflows,
    asks_for_approval,
)
from platform_api.builder.workflow_report import Team, TellReach
from platform_api.db import Database
from platform_api.orchestration import (
    CanEdit,
    ChangedInN8n,
    DraftCopyOut,
    DrafterFacts,
    DraftReporter,
    HeldCopyOut,
    KnownOptions,
    ListedWorkflow,
    ModelProblem,
    N8nWorkflow,
    NoModel,
    NoN8nAccess,
    NoSandboxAccount,
    NotYet,
    RuntimeDown,
    SandboxDidntAnswer,
    SandboxEditing,
    SandboxRefused,
    SavedDraft,
    StaffClosed,
    TryAgain,
    WorkflowDrafted,
    WorkflowDraftResult,
    WorkflowNotDrafted,
    WorkflowPlan,
    Written,
    workflow_digest,
)
from platform_api.orchestration.approval_control import ApprovalControl
from platform_api.orchestration.approvals import Approved, Verdict
from platform_api.orchestration.deploy_approvals import Decided, DeployApprovals
from platform_api.orchestration.n8n_calls import NodeOption, SourceRead
from platform_api.orchestration.people_store import People
from platform_api.orchestration.platform_keys import MadeKey
from platform_api.orchestration.sandbox import CopyOwner, sandbox_form
from platform_api.orchestration.sandbox_staff import NO_SANDBOX, SET_PASSWORD
from platform_api.orchestration.simulation_gateway import DocumentOut
from platform_api.orchestration.slack_channels import ChannelList
from platform_api.shared import TEAM_TIME_ZONE, ApprovalId, Principal, UserId
from tests.conftest import PostgresUrls
from tests.support import ALICE, BOB, CAROL, LOCAL_ENV, said_on, stands
from tests.test_deploy_approvals import Channel
from tests.test_drafted_layout import hacker_news, release_check

pytestmark = pytest.mark.anyio

ERROR_WORKFLOW = "wfErrorReporter01"
EDITOR = "http://sandbox.localhost:5690"
WORDS = (
    "Draft an n8n workflow that every Monday at 9:00 checks langchain-ai/langgraph for a new "
    "release and raises a ticket in MOCK"
)


@dataclass
class Drafter:
    answers: list[WorkflowDraftResult | NoModel | RuntimeDown] = field(
        default_factory=lambda: [drafted(release_check())]
    )
    asked: list[tuple[str, DrafterFacts, WorkflowPlan | None]] = field(
        default_factory=list[tuple[str, DrafterFacts, WorkflowPlan | None]]
    )

    async def draft(
        self,
        words: str,
        facts: DrafterFacts,
        current: WorkflowPlan | None,
        *,
        report: DraftReporter | None = None,
    ) -> WorkflowDraftResult | NoModel | RuntimeDown:
        self.asked.append((words, facts, current))
        return self.answers.pop(0) if self.answers else drafted(release_check())


def drafted(plan: WorkflowPlan) -> WorkflowDrafted:
    return WorkflowDrafted(plan=plan, catalogue="n8nio/n8n:2.42.6@sha256:x", sent_back=[], turns=3)


@dataclass
class N8n:
    saved: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    """Every workflow n8n created, in order."""
    sent: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    """Every document the platform sent n8n to create, as it was sent."""
    held: dict[str, N8nWorkflow] = field(default_factory=dict[str, N8nWorkflow])
    """What n8n still holds, by id."""
    projects: dict[str, str] = field(default_factory=dict[str, str])
    """Where each workflow n8n holds sits. The platform's own project is "platform"."""
    removed: list[str] = field(default_factory=list[str])
    changes_it: bool = False
    down: bool = False
    version: str | None = "2.42.6"
    """The n8n version the last bootstrap read."""
    error_workflow: str | None = ERROR_WORKFLOW
    """The error workflow the last bootstrap loaded."""
    key_names: dict[str, str] = field(default_factory=dict[str, str])
    """What n8n holds each key under, by id, which it writes over the name a block was sent with
    (n8n 2.42.6, replaceInvalidCredentials)."""

    def _names_keys(self, workflow: dict[str, Any]) -> None:
        for node in workflow["nodes"]:
            for named in (node.get("credentials") or {}).values():
                named["name"] = self.key_names.get(named["id"], named["name"])

    async def error_workflow_id(self) -> str | None:
        return self.error_workflow

    async def n8n_version(self) -> str | None:
        return self.version

    async def save_draft(
        self,
        document: Mapping[str, Any],
        created: Callable[[str], Awaitable[None]] | None = None,
    ) -> SavedDraft:
        if self.down:
            raise httpx.ConnectError("n8n is down")
        kept = deepcopy(dict(document))
        pins = kept.pop("pinData", None)
        if self.changes_it:
            kept["settings"]["callerPolicy"] = "any"
        self._names_keys(kept)
        self.sent.append(deepcopy(dict(document)))
        for number, node in enumerate(kept["nodes"]):
            # As real n8n, which keeps the ids the API sends and makes one only when none came.
            node.setdefault("id", f"n8n-{number}")
        self.saved.append(kept)
        workflow_id = f"wf{len(self.saved)}"
        self.held[workflow_id] = N8nWorkflow(workflow_id, "v1", None, kept, pins)
        self.projects[workflow_id] = "platform"
        if created is not None:
            await created(workflow_id)
        return SavedDraft(workflow_id, "v1", kept, pins)

    async def platform_project(self) -> str | None:
        return "platform"

    async def workflows_in(self, project_id: str) -> list[ListedWorkflow]:
        if self.down:
            raise httpx.ConnectError("n8n is down")
        return [
            ListedWorkflow(w, None) for w in self.held.values() if self.projects[w.id] == project_id
        ]

    async def look(self, workflow_id: str) -> N8nWorkflow | None:
        return self.held.get(workflow_id)

    async def change(
        self, workflow_id: str, expected_version_id: str, document: Mapping[str, Any], live: bool
    ) -> Written | ChangedInN8n:
        """Saves over the draft under the version compare, as n8n's PUT with publish off does."""
        held = self.held.get(workflow_id)
        if held is None or held.version_id != expected_version_id or live:
            return ChangedInN8n()
        kept = deepcopy(dict(document))
        pins = kept.pop("pinData", None) or held.pins
        self._names_keys(kept)
        for number, node in enumerate(kept["nodes"]):
            node.setdefault("id", f"n8n-{number}")
        version = f"v{int(held.version_id.removeprefix('v')) + 1}"
        self.held[workflow_id] = N8nWorkflow(
            workflow_id, version, held.active_version_id, kept, pins
        )
        return Written(version, kept)

    async def remove(self, workflow_id: str) -> None:
        self.removed.append(workflow_id)
        self.held.pop(workflow_id, None)
        self.projects.pop(workflow_id, None)


@dataclass
class Sandbox:
    """The gateway's routes for a draft's copy, faked. `n8n` is what the sandbox n8n holds, a
    digest by workflow id, `held` each copy as it holds it now, `spaces` whose own space each
    sits in, and `index` what the gateway remembers, a workflow id by owner and digest."""

    n8n: dict[str, str] = field(default_factory=dict[str, str])
    held: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    spaces: dict[str, str] = field(default_factory=dict[str, str])
    index: dict[tuple[str, str], str] = field(default_factory=dict[tuple[str, str], str])
    owners: set[str] = field(default_factory=set[str])
    """Every owner a call named."""
    accounts: frozenset[str] = frozenset({"alice@example.test", "carol@example.test"})
    asked: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])
    """Each ask to make a copy: the digest, and the id the builder kept."""
    adopted: list[str] = field(default_factory=list[str])
    """Each copy taken over, changed in place, by the revision asked for."""
    refuses: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])
    """n8n's words for the next asks, one ask each."""
    down: bool = False
    keeps_copies: bool = False
    gate: asyncio.Event | None = None
    """When set, each ask to make a copy waits for it, so the copy stays building."""
    removed: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])
    """Each removal: the digest, and the id the builder kept."""
    made: int = 0
    moves: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])
    """Each move into a person's space: the digest, and the id the builder asked for."""
    moves_to: str | None = None
    """When set, the id the gateway answers a move with, as a gateway that moved another copy."""
    returns: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    """Each move back to the gateway's own space: the digest, and the id the builder kept."""
    keeps_in_spaces: bool = False
    """When set, a copy doesn't move back to the gateway's own space."""

    async def make_draft_copy(
        self,
        owner: CopyOwner,
        digest: str,
        version: Mapping[str, Any],
        workflow_id: str | None = None,
        *,
        adopt: bool = False,
    ) -> DraftCopyOut | SandboxRefused | SandboxDidntAnswer:
        self.owners.add(owner)
        self.asked.append((digest, workflow_id))
        if self.gate is not None:
            await self.gate.wait()
        if self.down:
            return SandboxDidntAnswer()
        if self.refuses:
            return SandboxRefused(self.refuses.pop(0))
        if adopt and workflow_id in self.n8n:
            self.adopted.append(workflow_id)
            for known in [k for k, held in self.index.items() if held == workflow_id]:
                del self.index[known]
            return self._keep(owner, digest, workflow_id, version, made=False)
        held = self.index.get((owner, digest))
        if held is not None and held in self.n8n:
            return self._out(owner, digest, held, made=False)
        if workflow_id is not None and self.n8n.get(workflow_id) == digest:
            self.index[owner, digest] = workflow_id
            return self._out(owner, digest, workflow_id, made=False)
        self.made += 1
        return self._keep(owner, digest, f"wfSandbox{self.made}", version, made=True)

    async def draft_copy(
        self, owner: CopyOwner, digest: str, workflow_id: str | None = None
    ) -> HeldCopyOut | SandboxDidntAnswer | None:
        self.owners.add(owner)
        if self.down:
            return SandboxDidntAnswer()
        found = workflow_id or self.index.get((owner, digest))
        if found is None or found not in self.n8n:
            return None
        return HeldCopyOut(
            owner=owner,
            digest=digest,
            workflow_id=found,
            person=self.spaces.get(found),
            version_id="v1",
            document=DocumentOut.model_validate(self.held[found]),
        )

    async def move_draft_copy(
        self, owner: CopyOwner, digest: str, email: str, workflow_id: str | None = None
    ) -> DraftCopyOut | NoSandboxAccount | SandboxDidntAnswer | None:
        self.owners.add(owner)
        self.moves.append((digest, workflow_id))
        if self.down:
            return SandboxDidntAnswer()
        found = self.index.get((owner, digest))
        if found is None or found not in self.n8n:
            return None
        if workflow_id is not None and workflow_id != found:
            return None
        if email not in self.accounts:
            return NoSandboxAccount()
        self.spaces[found] = email
        return self._out(owner, digest, self.moves_to or found, made=False)

    async def return_draft_copy(
        self, owner: CopyOwner, digest: str, workflow_id: str
    ) -> SandboxDidntAnswer | None:
        self.owners.add(owner)
        self.returns.append((digest, workflow_id))
        if self.down or self.keeps_in_spaces:
            return SandboxDidntAnswer()
        self.spaces.pop(workflow_id, None)
        return None

    async def remove_draft_copy(
        self, owner: CopyOwner, digest: str, workflow_id: str | None = None
    ) -> SandboxDidntAnswer | None:
        self.owners.add(owner)
        if self.keeps_copies:
            return SandboxDidntAnswer()
        self.removed.append((digest, workflow_id))
        found = self.index.pop((owner, digest), None) if workflow_id is None else workflow_id
        for known in [k for k, held in self.index.items() if held == found]:
            del self.index[known]
        if found is not None:
            for kept in (self.n8n, self.held, self.spaces):
                kept.pop(found, None)
        return None

    def _keep(
        self,
        owner: CopyOwner,
        digest: str,
        workflow_id: str,
        version: Mapping[str, Any],
        made: bool,
    ) -> DraftCopyOut:
        self.n8n[workflow_id] = digest
        self.held[workflow_id] = sandbox_form(version)
        self.index[owner, digest] = workflow_id
        return self._out(owner, digest, workflow_id, made)

    def _out(self, owner: CopyOwner, digest: str, workflow_id: str, made: bool) -> DraftCopyOut:
        person = self.spaces.get(workflow_id)
        return DraftCopyOut(
            owner=owner, digest=digest, workflow_id=workflow_id, person=person, made=made
        )


@dataclass
class Editors:
    """Operators' accounts in the sandbox n8n, faked: Alice and Carol have n8n access, and an
    account there ready to edit in."""

    with_access: frozenset[str] = frozenset({"alice", "carol"})
    waiting: frozenset[str] = frozenset()
    """Whose account still waits for its password."""
    offered: bool = True
    editor_url: str | None = EDITOR

    async def may_edit(self, person: UserId) -> bool:
        return self.offered and person in self.with_access

    async def editing(self, person: UserId) -> SandboxEditing:
        if person not in self.with_access:
            return NoN8nAccess()
        if not self.offered:
            return StaffClosed(NO_SANDBOX)
        if person in self.waiting:
            return NotYet(SET_PASSWORD)
        return CanEdit(person, f"{person}@example.test")


@dataclass
class Channels:
    seen: list[str] = field(default_factory=lambda: ["#support", "#eng-housekeeping"])
    stale_since: datetime | None = None
    """When Slack last listed them, once it stopped answering."""

    async def listed(self) -> ChannelList:
        return ChannelList(list(self.seen), self.stale_since, self.stale_since is not None)


@dataclass(frozen=True)
class Listed:
    """Each Read source's places, as the editor lists them."""

    listed: Mapping[str, frozenset[str]]

    async def places(self, source: str) -> Sequence[NodeOption]:
        return [NodeOption(place, place) for place in sorted(self.listed.get(source, ()))]

    async def read(self, source: str, place: str, query: str | None) -> SourceRead:
        raise AssertionError("a draft reads nothing")


@dataclass
class Tell:
    """The team's Tell flow, as Settings, Teams posts has it: none until a test connects one."""

    flow: bool = False
    email: bool = False

    async def now(self) -> TellReach:
        return TellReach(self.flow, False, self.flow and self.email)


@dataclass
class Facts:
    """The team's lists: the places each Read source lists, which the draft card's questions
    offer, and the places each write may land, which the checker reads."""

    reads: dict[str, frozenset[str]] = field(
        default_factory=lambda: {
            "github_releases": frozenset({"fastapi/fastapi"}),
            "confluence_page": frozenset({"123456"}),
        }
    )
    writes: dict[str, frozenset[str]] = field(
        default_factory=lambda: {"jira.create_ticket": frozenset({"MOCK"})}
    )
    keys: dict[str, MadeKey] = field(default_factory=dict[str, MadeKey])
    """The keys the platform made in n8n, by their id."""

    @property
    def sources(self) -> Listed:
        return Listed(self.reads)

    async def known(self) -> KnownOptions:
        return KnownOptions(frozenset(), self.writes, {}, self.keys)


HELD = {
    "Jira": SystemPlace("Jira", "https://jira.example.test", "bot@example.test"),
    APPROVED_JIRA: SystemPlace(APPROVED_JIRA, "https://jira.example.test", "bot@example.test"),
    "GitHub": SystemPlace("GitHub", "https://api.github.com", None),
}
"""Each system's address and account as the platform holds them, for the deploy record."""


@dataclass
class Trials:
    """The builder's test run and turn on, faked: each test run answers `answer`, and the turn
    on answers `turned`."""

    answer: Passed | Stop | None = field(default_factory=Passed)
    turned: Stop | TryAgain | None = None
    runs: dict[str, str] = field(default_factory=dict[str, str])
    """Each test run started, by the key it was started with."""
    on: list[tuple[str, str, int, str]] = field(default_factory=list[tuple[str, str, int, str]])
    """Each workflow turned on, with who turned it on and the version and n8n version named."""

    async def start(
        self, use_case_id: str, by: Principal, key: str, marked: bool = False
    ) -> str | Stop:
        return self.runs.setdefault(key, f"run_{len(self.runs) + 1}")

    async def outcome(self, run_id: str) -> Passed | Stop | None:
        return self.answer

    async def turn_on(self, deploy: Deploy, by: Principal) -> Live | Stop | TryAgain:
        assert deploy.version is not None and deploy.n8n_version_id is not None
        if self.turned is not None:
            return self.turned
        self.on.append((deploy.use_case_id, by.user_id, deploy.version, deploy.n8n_version_id))
        return Live(deploy.version, deploy.n8n_version_id)


class Rules:
    async def todays_rules(self) -> Team:
        return Team(ERROR_WORKFLOW, TEAM_TIME_ZONE.key, await Facts().known(), tell_flow=False)


def deploys_for(
    db: Database,
    approvals: DeployApprovals,
    drafted: DraftedWorkflows,
    people: People,
    writes: WriteLines | None = None,
) -> tuple[Deploys, Trials, ApprovalControl]:
    trials, control = Trials(), ApprovalControl(db, people)
    deploys = Deploys(db, approvals, control, people, trials, Rules(), HeldNow(HELD), writes=writes)
    drafted.serve_deploys(deploys)
    return deploys, trials, control


@dataclass
class Lab:
    db: Database
    drafted: DraftedWorkflows
    approvals: DeployApprovals
    drafter: Drafter
    n8n: N8n
    channel: Channel
    client: httpx.AsyncClient
    sandbox: Sandbox = field(default_factory=Sandbox)
    editors: Editors = field(default_factory=Editors)
    facts: Facts = field(default_factory=Facts)
    deploys: Deploys | None = None
    trials: Trials = field(default_factory=Trials)
    control: ApprovalControl | None = None
    tell: Tell = field(default_factory=Tell)

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.client.request(method, path, headers={"X-Dev-User": user}, json=body)

    async def mine(self, drafted_id: str, user: str = "alice") -> dict[str, Any]:
        """The drafted workflow as this person reads it, once its copy is asked for."""
        await self.drafted.settle()
        r = await self.call(user, "GET", f"/api/v1/drafted-workflows/{drafted_id}")
        assert r.status_code == 200, r.text
        await self.drafted.settle()
        return r.json()

    async def start(
        self, user: str = "alice", words: str = WORDS, answered: bool = True
    ) -> dict[str, Any]:
        """The drafted workflow, with who says yes on each run answered by its starter."""
        r = await self.call(user, "POST", "/api/v1/drafted-workflows", {"words": words})
        assert r.status_code == 202, r.text
        await self.drafted.settle()
        view = await self.read(r.json()["drafted_id"])
        if answered and view["question"] == APPROVERS:
            view = await self.answer(view, APPROVERS, user, choice=ANY_APPROVER)
        return view

    async def answer(
        self,
        view: dict[str, Any],
        setting: str,
        user: str = "alice",
        choice: str | None = None,
        typed: str | None = None,
        status: int = 200,
        link: str | None = None,
    ) -> dict[str, Any]:
        body = {"revision": view["revision"], "setting": setting, "choice": choice, "typed": typed}
        if link is not None:
            body["link"] = link
        r = await self.call(
            user, "POST", f"/api/v1/drafted-workflows/{view['drafted_id']}/answers", body
        )
        assert r.status_code == status, r.text
        if r.status_code != 200:
            return r.json()
        # An answer keeps a new revision, whose copy in the sandbox is made in the background,
        # and Deploy to live waits for it ("Waiting for the sandbox"), as the card shows. So the
        # draft comes back once its copy is made, as a person sees it when the card offers
        # Deploy to live, never while it is still building: a press straight after an answer
        # otherwise raced the copy, and lost it on a slow runner.
        return await self.mine(view["drafted_id"], user)

    async def read(self, drafted_id: str) -> dict[str, Any]:
        r = await self.call("bob", "GET", f"/api/v1/drafted-workflows/{drafted_id}")
        assert r.status_code == 200, r.text
        return r.json()

    async def deploy(self, drafted_id: str, revision: int, user: str = "carol") -> httpx.Response:
        return await self.call(
            user, "POST", f"/api/v1/drafted-workflows/{drafted_id}/deploy", {"revision": revision}
        )

    async def work(self) -> None:
        """The approvals' jobs, then the deploys' steps, until nothing is due."""
        assert self.deploys is not None
        for _ in range(6):
            await self.approvals.work_once()
            await self.deploys.work_once()

    async def approve(self, approval_id: str, user: str = "bob") -> httpx.Response:
        page = await self.call(user, "GET", f"/api/v1/deploy-approvals/{approval_id}")
        assert page.status_code == 200, page.text
        return await self.call(
            user,
            "POST",
            f"/api/v1/deploy-approvals/{approval_id}/decisions",
            {"verdict": "approve", "digest": page.json()["digest"]},
        )

    async def deployed(self, view: dict[str, Any], user: str = "carol") -> dict[str, Any]:
        """Pressed by `user`, approved by Bob, moved, tested and turned on."""
        pressed = await self.deploy(view["drafted_id"], view["revision"], user=user)
        assert pressed.status_code == 200, pressed.text
        approval = pressed.json()["approval"]
        if approval is not None:
            assert (await self.approve(approval["approval_id"])).status_code == 201
        await self.work()
        return await self.read(view["drafted_id"])

    async def use_cases(self) -> list[dict[str, Any]]:
        async with self.db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT u.use_case_id, u.draft, u.engine, u.n8n_workflow_id, u.owner,"
                    " v.document, v.also, v.grade FROM builder.use_cases u"
                    " JOIN builder.use_case_versions v USING (use_case_id)"
                )
            ).fetchall()
        return [dict(row) for row in rows]


@pytest.fixture
async def lab(postgres: PostgresUrls, db: Database) -> AsyncIterator[Lab]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    channel, drafter, n8n = Channel(), Drafter(), N8n()
    sandbox, editors, facts, tell = Sandbox(), Editors(), Facts(), Tell()
    approvals = DeployApprovals(db, channel, people, "https://portal.example", TEAM_TIME_ZONE)
    drafted = DraftedWorkflows(
        db,
        drafter,
        approvals,
        facts,
        n8n,
        "https://portal.example",
        TEAM_TIME_ZONE.key,
        Channels(),
        editors,
        sandbox=sandbox,
        tell=tell,
    )
    approvals.serve(drafted)
    deploys, trials, control = deploys_for(db, approvals, drafted, people)
    app = create_app(LOCAL_ENV)
    app.state.people = people
    app.state.drafted = drafted
    app.state.approval_control = control
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Lab(
            db,
            drafted,
            approvals,
            drafter,
            n8n,
            channel,
            client,
            sandbox,
            editors,
            facts,
            deploys=deploys,
            trials=trials,
            control=control,
            tell=tell,
        )
    await drafted.settle()


async def test_the_drafter_gets_the_words_unchanged_and_the_team_s_facts_but_no_approver(
    lab: Lab,
):
    await lab.start()

    [(words, facts, current)] = lab.drafter.asked
    assert words == WORDS
    assert current is None
    assert facts.jira_projects == ["MOCK"]
    assert facts.repositories == ["fastapi/fastapi"]
    assert "bob" not in facts.model_dump_json() and "Bob" not in facts.model_dump_json()


async def test_an_answer_hands_the_draft_back_once_its_sandbox_copy_is_made(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    """CI's flaky deploy tests (10 Dec): an answer keeps a new revision and asks for its copy in
    the sandbox in the background, and Deploy to live waits for that copy. The Lab handed the
    draft back without waiting, so a press straight after it raced the copy, and on a slow
    runner was refused with "Waiting for the sandbox". Here the copy is held until the Lab
    waits for it, so a Lab that doesn't wait loses that race every time."""
    view = await lab.start(answered=False)
    gate = lab.sandbox.gate = asyncio.Event()
    settle = lab.drafted.settle

    async def waits_for_the_copy() -> None:
        gate.set()
        await settle()

    monkeypatch.setattr(lab.drafted, "settle", waits_for_the_copy)
    try:
        view = await lab.answer(view, APPROVERS, choice=ANY_APPROVER)
        pressed = await lab.deploy(view["drafted_id"], view["revision"])
    finally:
        gate.set()

    assert pressed.status_code == 200, pressed.text
    assert view["sandbox"]["state"] == "built"


async def test_a_drafted_release_check_with_nothing_needed_and_no_flags_can_be_sent(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])

    assert (view["state"], view["revision"], view["name"]) == ("draft", 2, "Release check")
    assert (view["made_by"], view["card_revision"]) == ("answer", 1)
    assert (view["needed"], view["risky"], view["can_deploy"]) == (0, 0, True)
    assert view["why_not_deploy"] is None
    assert [b["name"] for b in view["blocks"]][:2] == ["Every Monday", "Start from the Portal"]
    report = view["report"]
    assert report["approves"] == [
        {
            "block": "Make the ticket",
            "decides": "each_run",
            "approvers": 1,
            "words": report["approves"][0]["words"],
        }
    ]
    assert report["flags"] == []


async def test_a_draft_never_takes_a_name_another_workflow_has(lab: Lab):
    """Walk 3 of 3 Dec 2026, E-03: a second draft took a name in use, so Bob's "Carol asks to set
    up ..." line could mean either. A taken name gets the next free number."""
    first = await lab.start()
    second = await lab.start()
    third = await lab.start()

    assert [first["name"], second["name"], third["name"]] == [
        "Release check",
        "Release check 2",
        "Release check 3",
    ]
    again = await lab.mine(first["drafted_id"])
    assert again["name"] == "Release check", "its own name is never taken from it"


async def test_a_draft_that_reads_hacker_news_first_gets_record_the_run_and_can_be_sent(lab: Lab):
    lab.drafter.answers = [drafted(hacker_news())]
    view = await lab.start()

    assert (view["needed"], view["risky"], view["can_deploy"]) == (0, 1, True)
    assert [b["name"] for b in view["blocks"]][:4] == [
        "Every Monday",
        "Start from the Portal",
        "Record the run",
        "Top stories",
    ]
    assert "runs_before_ours" in [c["rule"] for c in view["report"]["fixed"]]


async def test_a_setting_still_needed_holds_the_send_with_how_many_are_left(lab: Lab):
    """The card asks one question at a time, so the words say this one and how many follow
    (walkthrough 3, C2-02: "Answer 2 questions first" beside one question)."""
    lab.drafter.answers = [drafted(release_check(run_time=None))]
    view = await lab.start()

    assert (view["needed"], view["can_deploy"], view["question"]) == (2, False, "run_time")
    assert view["why_not_deploy"] == "Answer this question, then 1 more"
    r = await lab.deploy(view["drafted_id"], view["revision"])
    assert (r.status_code, r.json()["detail"]) == (409, "Answer this question, then 1 more")
    assert lab.channel.posted == []


async def test_a_draft_with_a_stop_can_t_be_deployed_and_says_why(lab: Lab):
    plan = release_check().model_dump()
    plan["blocks"][2]["parameters"]["action"] = "jira.delete_project"
    lab.drafter.answers = [drafted(WorkflowPlan.model_validate(plan))]
    view = await lab.start()

    assert (view["risky"], view["can_deploy"]) == (0, False)
    why = (
        "Can’t run on this platform as it is: proposes a change the team hasn’t allowed "
        "(“Propose a ticket”)."
    )
    assert view["why_not_deploy"] == why
    assert [f["rule"] for f in view["report"]["flags"]] == ["change_not_allowed"]
    refused = await lab.deploy(view["drafted_id"], view["revision"])
    assert (refused.status_code, refused.json()["detail"]) == (409, why)


def without_an_ask() -> WorkflowPlan:
    """The release check with its Ask an Approver step taken out, so the write runs with no
    approval on each run: a risk note, not a stop."""
    plan = release_check().model_dump()
    plan["blocks"] = [b for b in plan["blocks"] if b["name"] != "Ask for a yes"]
    plan["wires"] = [
        *[w for w in plan["wires"] if "Ask for a yes" not in (w["from_block"], w["to_block"])],
        {
            "from_block": "Propose a ticket",
            "exit": "main",
            "to_block": "Make the ticket",
            "exit_index": 0,
            "input_index": 0,
        },
    ]
    return WorkflowPlan.model_validate(plan)


async def test_a_draft_with_only_a_risk_note_can_be_deployed_and_counts_it(lab: Lab):
    """A write with no Ask an Approver step runs with no approval on each run. The card says
    what looks risky, and Deploy to live still shows (ADR 0061, section 5)."""
    lab.drafter.answers = [drafted(without_an_ask())]
    view = await lab.mine((await lab.start(answered=False))["drafted_id"])
    assert view["question"] is None
    assert not any(s["kind"] == APPROVERS for s in view["settings"])

    assert (view["risky"], view["needed"], view["can_deploy"]) == (1, 0, True)
    assert view["why_not_deploy"] is None
    assert [f["rule"] for f in view["report"]["flags"]] == ["no_yes_before_write"]
    assert [(s["write"], s["kept"]) for s in view["approval_steps"]] == [("Make the ticket", False)]
    assert (await lab.deploy(view["drafted_id"], view["revision"])).status_code == 200


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (
            WorkflowNotDrafted(
                why="gave_up",
                message="I couldn’t draft that.",
                catalogue="x",
                sent_back=[],
                turns=4,
            ),
            "I couldn’t draft that.",
        ),
        (NoModel(), "I couldn’t draft that. No AI model is connected yet."),
        (
            RuntimeDown("503"),
            "I couldn’t draft that. The drafting service didn’t return an answer. "
            "Try again in a moment.",
        ),
        (
            ModelProblem(reason="too_slow", message="private provider details"),
            "I couldn’t draft that. Drafting took too long. Try again in a moment.",
        ),
        (
            WorkflowNotDrafted(
                why="too_long",
                message="I couldn’t draft that.",
                catalogue="x",
                sent_back=[],
                turns=2,
            ),
            "I couldn’t draft that. Drafting took too long. Try again in a moment.",
        ),
        (
            ModelProblem(reason="out_of_credit", message="used up"),
            "I couldn’t draft that. The AI model refused the call.",
        ),
    ],
)
async def test_a_draft_that_didn_t_work_says_so_and_offers_nothing_to_send(
    lab: Lab, answer: WorkflowDraftResult | NoModel | RuntimeDown, said: str
):
    lab.drafter.answers = [answer]
    view = await lab.start()

    assert (view["state"], view["said"], view["can_deploy"]) == ("not_drafted", said, False)
    assert view["instead"] is None


async def test_a_draft_it_couldn_t_make_offers_the_task_the_drafter_could_draft_instead(lab: Lab):
    """The card offers it as a chip that sends it to the Planner (walkthrough 2, B4-02)."""
    said = "I couldn’t draft that. The only Jira change I can make is creating a ticket."
    lab.drafter.answers = [
        WorkflowNotDrafted(
            why="no_tool_call",
            message=said,
            instead="List the tickets not updated for 90 days",
            catalogue="x",
            sent_back=[],
            turns=1,
        )
    ]
    view = await lab.start()

    assert (view["state"], view["said"]) == ("not_drafted", said)
    assert view["instead"] == "List the tickets not updated for 90 days"


@pytest.mark.parametrize(
    ("running", "catalogue"),
    [
        ("2.43.0", "n8nio/n8n:2.42.6@sha256:x"),
        ("2.42.6", "n8nio/n8n:2.43.0@sha256:y"),
        ("2.42.6", "someone/n8n:2.42.6@sha256:z"),
    ],
    ids=["n8n-moved-on", "drafter-moved-on", "another-image"],
)
async def test_drafting_is_paused_while_the_drafter_s_catalogue_is_not_the_n8n_that_runs(
    lab: Lab, running: str, catalogue: str
):
    """ADR 0051, section 8: bootstrap reads which n8n runs, and each draft names the image its
    catalogue came from."""
    lab.n8n.version = running
    lab.drafter.answers = [drafted(release_check()).model_copy(update={"catalogue": catalogue})]
    view = await lab.start()

    assert (view["state"], view["said"], view["can_deploy"]) == ("not_drafted", PAUSED, False)
    assert lab.n8n.saved == []


async def test_drafting_is_paused_before_any_model_while_no_bootstrap_has_read_n8n(lab: Lab):
    """A bootstrap loaded the error workflow but read no version: one from before the version
    was recorded, so the platform is part way through an update."""
    lab.n8n.version = None
    view = await lab.start()

    assert (view["state"], view["said"]) == ("not_drafted", PAUSED)
    assert lab.drafter.asked == [], "no model reads anything"


async def test_before_any_bootstrap_has_run_n8n_is_not_ready_rather_than_updating(lab: Lab):
    lab.n8n.version = None
    lab.n8n.error_workflow = None
    view = await lab.start()

    assert (view["state"], view["said"]) == ("not_drafted", N8N_NOT_READY)
    assert lab.drafter.asked == [], "no model reads anything"


async def test_words_shaped_like_a_key_are_refused_before_anything_is_kept_or_sent(lab: Lab):
    r = await lab.call(
        "alice",
        "POST",
        "/api/v1/drafted-workflows",
        {"words": "Draft a workflow with ghp_abcdefghijklmnopqrstuvwxyz0123 for GitHub"},
    )

    assert (r.status_code, r.json()["detail"]) == (409, KEY_PASTED)
    assert lab.drafter.asked == []
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute("SELECT count(*) AS n FROM builder.drafted_revisions")
        ).fetchone()
    assert row is not None and row["n"] == 0


async def test_only_an_operator_may_draft_change_or_send(lab: Lab):
    view = await lab.start()
    drafted_id = view["drafted_id"]

    assert (
        await lab.call("bob", "POST", "/api/v1/drafted-workflows", {"words": WORDS})
    ).status_code == 403
    change = {"words": "post at 9 instead", "revision": 1}
    path = f"/api/v1/drafted-workflows/{drafted_id}/changes"
    assert (await lab.call("bob", "POST", path, change)).status_code == 403
    assert (await lab.deploy(drafted_id, view["revision"], user="bob")).status_code == 403


async def test_the_same_idempotency_key_answers_the_draft_it_started(lab: Lab):
    key = {"Idempotency-Key": str(uuid.uuid4()), "X-Dev-User": "alice"}
    body = {"words": WORDS}
    first = await lab.client.post("/api/v1/drafted-workflows", json=body, headers=key)
    again = await lab.client.post("/api/v1/drafted-workflows", json=body, headers=key)
    await lab.drafted.settle()

    assert first.json()["drafted_id"] == again.json()["drafted_id"]
    assert len(lab.drafter.asked) == 1


async def test_settle_returns_when_a_draft_ended_before_its_clean_up_ran(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    # A draft task that has ended but whose done callback, which takes it off the running set,
    # hasn't run yet. gather() on futures that are all done completes without giving the loop a
    # turn, so a settle that waits while the set is non-empty spun here for good (CI, 17 Nov).
    ended = asyncio.get_running_loop().create_future()
    ended.set_result(None)
    lab.drafted._running.add(ended)  # pyright: ignore[reportPrivateUsage, reportArgumentType]
    real_gather = asyncio.gather
    gathers = 0

    def counted_gather(*futures: Any, return_exceptions: bool = False) -> Any:
        nonlocal gathers
        gathers += 1
        assert gathers < 100, "settle keeps gathering drafts that have already ended"
        return real_gather(*futures, return_exceptions=return_exceptions)

    monkeypatch.setattr(asyncio, "gather", counted_gather)

    await lab.drafted.settle()


async def test_a_question_posted_as_a_change_cannot_start_a_revision(lab: Lab):
    view = await lab.start()
    drafted_id = view["drafted_id"]
    before = await revisions_of(lab, drafted_id)
    asked = list(lab.drafter.asked)
    for words in (
        "Will I need an approver for this?",
        "Who would approve this?",
        "Do I need approval to go live?",
        "Would I need to ask somebody first?",
        "Can we skip approval?",
        "Could you please skip approval?",
        "Could you just skip approval?",
        "Please only skip approval?",
        "Is there a way to see who approved this?",
        "What would happen if we moved it to Friday?",
        "If this ran on Friday, who would be notified?",
        "Can I preview this without running it?",
        "Can you show me a preview?",
        "Can you run a preview?",
        "Could you send me a quick recap?",
        "Can we change it later?",
        "Would it be possible to run a test?",
        "Could we edit this after approval?",
        "Please make the explanation shorter.",
        "Can you run it now?",
        "Would you create a ticket now?",
        "Do not change anything. Move to Friday?",
        "Could you move it to Friday? Please don’t change anything yet.",
        "Make it 10 am? No changes please.",
        "Change it to 10 am, but do not change the draft yet.",
        "Could you walk me through the steps?",
        "Does that create a ticket now?",
        "What day is it set for?",
        "Can I change this later?",
        "Will I get a Teams message when this runs?",
        "Will this post to Teams or just make a ticket?",
        "What have we decided so far?",
        "Explain this to a new teammate.",
        "Could you give me a quick recap?",
        "I am just curious, does it send a message?",
        "could you tell me when it runs",
        "Every time it runs, who approves?",
        "Friday, will I need approval?",
        "Will you notify me when this runs?",
        "Can you summarize this draft?",
        "What if I\nmove it to Tuesday?",
        "What if I changed the time? Keep everything else.",
        "Can we skip approval? Send an email.",
        "Do I need an approver? Keep it short.",
        "Keep the time.",
        "No change is needed.",
        "No email please.",
        "No-change requested.",
        "Should it run without approval instead?",
        "Thanks, that helps!",
        "Yes, do it.",
        "   ",
    ):
        r = await lab.call(
            "alice",
            "POST",
            f"/api/v1/drafted-workflows/{drafted_id}/changes",
            {"words": words, "revision": view["revision"]},
        )
        assert r.status_code == 409, words
    assert await revisions_of(lab, drafted_id) == before
    assert lab.drafter.asked == asked


async def test_an_explicit_change_still_reaches_the_drafter_in_the_original_words(lab: Lab):
    view = await lab.start()
    drafted_id = view["drafted_id"]
    for words in (
        "Make it 10 am instead.",
        "Move it to 10 am.",
        "Change the name to QA report.",
        "Could you move it to Friday?",
        "Use MOCK for the ticket.",
        "Change the schedule to Mondays.",
        "Only run it manually.",
        "Set the project to MOCK.",
        "Does it run at 9? Make it 10.",
        "What about Fridays?",
        "Every Tuesday at 10 am Singapore time.",
        "Only send the summary on Mondays.",
        "Keep only the tickets from MOCK.",
        "No, make that Wednesday.",
        "Should it run at 10 instead?",
    ):
        r = await lab.call(
            "alice",
            "POST",
            f"/api/v1/drafted-workflows/{drafted_id}/changes",
            {"words": words, "revision": view["revision"]},
        )
        assert r.status_code == 202, (words, r.text)
        assert r.json()["revision"] == view["revision"] + 1
        view = await lab.mine(drafted_id)
        assert lab.drafter.asked[-1][0] == words


async def test_an_approval_requested_after_editing_started_needs_a_fresh_choice(lab: Lab):
    opened = await lab.start()
    drafted_id, revision = opened["drafted_id"], opened["revision"]
    before = await revisions_of(lab, drafted_id)
    asked = list(lab.drafter.asked)
    path = f"/api/v1/drafted-workflows/{drafted_id}/changes"
    question = {"words": "Will I need an approver for this?", "revision": revision}
    edit = {"words": "Move it to 10 am.", "revision": revision}
    stale = {**edit, "replace_approval_id": "an-earlier-request"}
    assert (await lab.call("alice", "POST", path, stale)).status_code == 409
    waiting = (await lab.deploy(drafted_id, revision)).json()
    assert waiting["state"] == "waiting"
    approval_id = waiting["approval"]["approval_id"]
    for body in (
        question,
        edit,
        stale,
        {**question, "replace_approval_id": approval_id},
        {**edit, "replace_approval_id": approval_id, "from_chat": str(uuid.uuid4())},
    ):
        r = await lab.call("alice", "POST", path, body)
        assert r.status_code == 409, r.text
        after = await lab.mine(drafted_id)
        assert (after["state"], after["revision"]) == ("waiting", revision)
        assert after["approval"]["approval_id"] == approval_id
    assert await revisions_of(lab, drafted_id) == before
    assert lab.drafter.asked == asked


async def test_a_confirmed_replacement_cannot_undo_a_decision_ahead_of_its_deploy(lab: Lab):
    opened = await lab.start()
    drafted_id, revision = opened["drafted_id"], opened["revision"]
    sent = (await lab.deploy(drafted_id, revision)).json()
    approval_id = ApprovalId(sent["approval"]["approval_id"])
    state = await lab.approvals.get(approval_id)
    assert state is not None
    decided = await lab.approvals.decide(
        approval_id, BOB, Verdict.APPROVE, state.request.digest, None
    )
    assert isinstance(decided, Decided) and isinstance(decided.status, Approved)
    # The deploy worker hasn't followed the decision yet. Its record alone looks replaceable.
    assert (await lab.read(drafted_id))["deploy"]["state"] == "waiting"
    r = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        {"revision": revision, "words": "Move it to 10 am.", "replace_approval_id": approval_id},
    )
    assert r.status_code == 409, r.text
    assert (await lab.read(drafted_id))["revision"] == revision
    state = await lab.approvals.get(approval_id)
    assert state is not None and state.status == decided.status


async def test_a_failed_revision_insert_keeps_the_acknowledged_approval_open(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    opened = await lab.start()
    drafted_id, revision = opened["drafted_id"], opened["revision"]
    sent = (await lab.deploy(drafted_id, revision)).json()
    approval_id = sent["approval"]["approval_id"]

    async def failed(*args: object) -> None:
        raise RuntimeError("failed revision insert")

    monkeypatch.setattr("platform_api.builder.drafted_workflows._begin", failed)
    with pytest.raises(RuntimeError, match="failed revision insert"):
        await lab.drafted.change(
            drafted_id, ALICE, revision, "Move it to 10 am.", replace_approval_id=approval_id
        )
    after = await lab.mine(drafted_id)
    assert (after["state"], after["revision"]) == ("waiting", revision)
    assert after["approval"]["approval_id"] == approval_id


async def test_a_failed_approval_cancellation_never_publishes_a_new_revision(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    opened = await lab.start()
    drafted_id, revision = opened["drafted_id"], opened["revision"]
    sent = (await lab.deploy(drafted_id, revision)).json()
    approval_id = sent["approval"]["approval_id"]
    before = await revisions_of(lab, drafted_id)
    asked = list(lab.drafter.asked)

    async def unavailable(*args: object) -> None:
        raise RuntimeError("could not save cancellation")

    monkeypatch.setattr(DeployApprovals, "_end", unavailable)
    with pytest.raises(RuntimeError, match="could not save cancellation"):
        await lab.drafted.change(
            drafted_id, ALICE, revision, "Move it to 10 am.", replace_approval_id=approval_id
        )

    after = await lab.mine(drafted_id)
    assert await revisions_of(lab, drafted_id) == before
    assert (after["state"], after["revision"]) == ("waiting", revision)
    assert after["approval"]["approval_id"] == approval_id
    assert lab.drafter.asked == asked


async def test_a_change_sends_the_plan_as_it_stands_and_replaces_a_waiting_approval(lab: Lab):
    view = await lab.start()
    drafted_id = view["drafted_id"]
    pressed = await lab.deploy(drafted_id, view["revision"])
    assert pressed.status_code == 200
    path = f"/api/v1/drafted-workflows/{drafted_id}/changes"
    headers = {"X-Dev-User": "alice", "Idempotency-Key": str(uuid.uuid4())}
    body = {
        "words": "post at 10:00 instead",
        "revision": 2,
        "replace_approval_id": pressed.json()["approval"]["approval_id"],
    }
    r = await lab.client.post(path, headers=headers, json=body)
    assert r.status_code == 202, r.text
    assert r.json()["state"] == "drafting"
    await lab.drafted.settle()
    after = await lab.read(drafted_id)
    replay = await lab.client.post(path, headers=headers, json=body)
    assert replay.status_code == 202 and replay.json()["revision"] == 3

    words, _, current = lab.drafter.asked[-1]
    assert words == "post at 10:00 instead"
    assert current is not None and current.name == "Release check"
    assert (after["revision"], after["state"], after["replaced_waiting"]) == (3, "draft", True)
    assert (after["approval"], after["card_revision"], after["question"]) == (None, 3, None)
    stale = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        {"words": "drop it", "revision": 2},
    )
    assert (stale.status_code, stale.json()) == (
        409,
        {"detail": "A newer revision is below.", "revision": 3},
    )


async def change_with_key(
    lab: Lab, drafted_id: str, revision: int, key: str, user: str = "alice"
) -> httpx.Response:
    return await lab.client.post(
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        json={"words": "post at 10:00 instead", "revision": revision},
        headers={"X-Dev-User": user, "Idempotency-Key": key},
    )


async def revisions_of(lab: Lab, drafted_id: str) -> list[tuple[int, str, str | None]]:
    async with lab.db.connection("builder") as conn:
        rows = await (
            await conn.execute(
                "SELECT revision, asked_by, idempotency_key FROM builder.drafted_revisions"
                " WHERE drafted_id = %s ORDER BY revision",
                (drafted_id,),
            )
        ).fetchall()
    return [(r["revision"], r["asked_by"], r["idempotency_key"]) for r in rows]


async def test_a_change_sent_again_with_its_key_answers_the_revision_it_made(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    """A retry after a lost answer, while the change drafts and once it is drafted, is never a
    second revision and never a 409 for the revision the key made."""
    view = await lab.start()
    drafted_id = view["drafted_id"]
    key = str(uuid.uuid4())
    go_on = asyncio.Event()
    draft = lab.drafter.draft

    async def held(
        words: str,
        facts: DrafterFacts,
        current: WorkflowPlan | None,
        *,
        report: DraftReporter | None = None,
    ) -> WorkflowDraftResult | NoModel | RuntimeDown:
        await go_on.wait()
        return await draft(words, facts, current, report=report)

    monkeypatch.setattr(lab.drafter, "draft", held)

    first = await change_with_key(lab, drafted_id, view["revision"], key)
    drafting = await change_with_key(lab, drafted_id, view["revision"], key)
    go_on.set()
    await lab.drafted.settle()
    drafted_again = await change_with_key(lab, drafted_id, view["revision"], key)

    assert (first.status_code, drafting.status_code, drafted_again.status_code) == (202, 202, 202)
    assert (first.json()["revision"], first.json()["state"]) == (3, "drafting")
    assert first.json()["progress"] == {"revision": 3, "sequence": 1, "stage": "preparing"}
    assert drafting.json() == first.json()
    assert (drafted_again.json()["revision"], drafted_again.json()["state"]) == (3, "draft")
    assert [words for words, _, _ in lab.drafter.asked].count("post at 10:00 instead") == 1
    assert [(n, k) for n, _, k in await revisions_of(lab, drafted_id)] == [
        (1, None),
        (2, None),
        (3, key),
    ]


async def test_a_new_key_asks_for_a_new_change(lab: Lab):
    view = await lab.start()
    drafted_id = view["drafted_id"]
    first = await change_with_key(lab, drafted_id, view["revision"], str(uuid.uuid4()))
    await lab.drafted.settle()

    second = await change_with_key(lab, drafted_id, first.json()["revision"], str(uuid.uuid4()))
    stale = await change_with_key(lab, drafted_id, view["revision"], str(uuid.uuid4()))
    await lab.drafted.settle()

    assert (second.status_code, second.json()["revision"]) == (202, 4)
    assert (stale.status_code, stale.json()) == (
        409,
        {"detail": "A newer revision is below.", "revision": 4},
    )
    assert len(await revisions_of(lab, drafted_id)) == 4


async def test_a_key_is_never_matched_across_people_or_drafted_workflows(lab: Lab):
    """Carol's change with the key Alice used is her own, and so is Alice's change of another
    drafted workflow with that key."""
    view = await lab.start()
    other = await lab.start()
    key = str(uuid.uuid4())
    mine = await change_with_key(lab, view["drafted_id"], view["revision"], key)
    await lab.drafted.settle()

    carol_s = await change_with_key(lab, view["drafted_id"], 3, key, user="carol")
    elsewhere = await change_with_key(lab, other["drafted_id"], other["revision"], key)
    await lab.drafted.settle()

    assert (mine.json()["revision"], carol_s.json()["revision"]) == (3, 4)
    assert elsewhere.json()["revision"] == other["revision"] + 1
    asked = [(n, by, k) for n, by, k in await revisions_of(lab, view["drafted_id"]) if k]
    assert [n for n, _, _ in asked] == [3, 4] and asked[0][1] != asked[1][1]
    assert [n for n, _, k in await revisions_of(lab, other["drafted_id"]) if k] == [
        other["revision"] + 1
    ]


async def test_a_deploy_or_an_answer_of_an_older_revision_names_the_newest(lab: Lab):
    view = await lab.start(answered=False)
    drafted_id = view["drafted_id"]
    answered = await lab.answer(view, APPROVERS, choice=ANY_APPROVER)

    deploy = await lab.deploy(drafted_id, view["revision"])
    answer = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/answers",
        {"revision": view["revision"], "setting": APPROVERS, "choice": ANY_APPROVER},
    )

    newest = {"detail": "A newer revision is below.", "revision": answered["revision"]}
    assert (deploy.status_code, deploy.json()) == (409, newest)
    assert (answer.status_code, answer.json()) == (409, newest)


@pytest.mark.parametrize(
    ("answer", "not_changed"),
    [
        (
            RuntimeDown("503"),
            "I couldn’t make that change. The drafting service didn’t return an answer. "
            "Try again in a moment. The draft is as it was.",
        ),
        (
            ModelProblem(reason="too_slow", message="slow"),
            "I couldn’t make that change. Drafting took too long. Try again in a moment. "
            "The draft is as it was.",
        ),
        (
            WorkflowNotDrafted(
                why="gave_up",
                message="I couldn’t draft that. The only Jira change I can make is creating a "
                "ticket.",
                instead="Make a ticket for each old bug",
                catalogue="x",
                sent_back=[],
                turns=4,
            ),
            "I couldn’t make that change. The only Jira change I can make is creating a ticket. "
            "The draft is as it was.",
        ),
        (
            NoModel(),
            "I couldn’t make that change. No AI model is connected yet. The draft is as it was.",
        ),
    ],
)
async def test_a_change_the_drafter_couldn_t_make_keeps_the_draft_as_it_was(
    lab: Lab, answer: WorkflowDraftResult | NoModel | RuntimeDown, not_changed: str
):
    """A failed change once left only "I couldn't draft that": the draft that worked was off
    Workflows, and neither its revision nor the new one could be deployed or discarded."""
    view = await lab.start()
    drafted_id = view["drafted_id"]
    pressed = await lab.deploy(drafted_id, view["revision"])
    assert pressed.status_code == 200
    lab.drafter.answers = [answer]

    r = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        {
            "words": "post at 10:00 instead",
            "revision": view["revision"],
            "replace_approval_id": pressed.json()["approval"]["approval_id"],
        },
    )
    assert r.status_code == 202, r.text
    after = await lab.mine(drafted_id)

    assert (after["revision"], after["card_revision"], after["state"]) == (3, 3, "draft")
    assert (after["not_changed"], after["said"], after["instead"]) == (not_changed, None, None)
    assert after["blocks"] == view["blocks"] and after["name"] == view["name"]
    assert (after["can_deploy"], after["can_discard"], after["replaced_waiting"]) == (
        True,
        True,
        True,
    )
    listed = (await lab.call("alice", "GET", "/api/v1/drafted-workflows")).json()["drafted"]
    assert [(i["drafted_id"], i["state"]) for i in listed] == [(drafted_id, "draft")]
    assert (await lab.deploy(drafted_id, after["revision"])).status_code == 200


async def test_the_change_after_one_not_made_starts_from_the_draft_as_it_was(lab: Lab):
    view = await lab.start()
    drafted_id = view["drafted_id"]
    lab.drafter.answers = [RuntimeDown("503")]
    path = f"/api/v1/drafted-workflows/{drafted_id}/changes"
    await lab.call("alice", "POST", path, {"words": "post at 10:00", "revision": 2})
    await lab.drafted.settle()

    again = await lab.call("alice", "POST", path, {"words": "post at 10:00", "revision": 3})
    assert again.status_code == 202, again.text
    after = await lab.mine(drafted_id)

    _, _, current = lab.drafter.asked[-1]
    assert current is not None and current.name == view["name"]
    assert (after["revision"], after["state"], after["not_changed"]) == (4, "draft", None)


async def test_a_first_draft_that_couldn_t_be_made_is_still_not_drafted(lab: Lab):
    lab.drafter.answers = [RuntimeDown("503")]
    view = await lab.start()

    assert (view["state"], view["said"], view["not_changed"]) == (
        "not_drafted",
        "I couldn’t draft that. The drafting service didn’t return an answer. "
        "Try again in a moment.",
        None,
    )


async def test_a_change_cut_off_by_a_restart_reads_as_not_made(lab: Lab):
    """ADR 0051, section 4: a revision still drafting after five minutes reads as not drafted. A
    change keeps the draft it was asked of, on its card and on Workflows."""
    view = await lab.start()
    drafted_id = view["drafted_id"]
    async with lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words,"
            " started_at, state) VALUES (%s, 3, 'u_alice', 'post at 10:00', %s, 'drafting')",
            (drafted_id, uow.now - timedelta(minutes=6)),
        )

    listed = (await lab.call("alice", "GET", "/api/v1/drafted-workflows")).json()["drafted"]
    after = await lab.mine(drafted_id)

    assert [(i["drafted_id"], i["state"]) for i in listed] == [(drafted_id, "draft")]
    assert (after["revision"], after["state"], after["not_changed"]) == (
        3,
        "draft",
        "I couldn’t make that change. Drafting took too long. Try again in a moment. "
        "The draft is as it was.",
    )
    assert after["blocks"] == view["blocks"]


async def test_a_sent_revision_waits_for_an_approver_who_is_not_a_party(lab: Lab):
    view = await lab.start(user="alice")
    drafted_id = view["drafted_id"]

    sent = await lab.deploy(drafted_id, view["revision"], user="carol")
    await lab.approvals.work_once()

    assert sent.json()["state"] == "waiting"
    approval = sent.json()["approval"]
    assert approval["link"] == f"/deploy-approvals/{approval['approval_id']}"
    [notice] = lab.channel.posted
    own_work = "Alice can’t decide, because it is their own work."
    assert own_work in said_on(notice, "asked_by")
    page = await lab.call("alice", "GET", f"/api/v1/deploy-approvals/{approval['approval_id']}")
    assert page.json()["you_can_decide"] is False
    assert page.json()["why_not"] == "Waiting for an Approver. You can’t approve your own draft."
    refused = await lab.call(
        "alice",
        "POST",
        f"/api/v1/deploy-approvals/{approval['approval_id']}/decisions",
        {"verdict": "approve", "digest": page.json()["digest"]},
    )
    assert refused.status_code == 403


async def test_bob_s_yes_moves_the_approved_digest_into_n8n_and_deploys_it(lab: Lab):
    view = await lab.start()
    drafted_id = view["drafted_id"]
    sent = (await lab.deploy(drafted_id, view["revision"])).json()
    approval_id = sent["approval"]["approval_id"]
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    assert page["you_can_decide"] is True

    r = await lab.approve(approval_id)
    await lab.work()

    assert r.status_code == 201, r.text
    [saved] = lab.n8n.saved
    assert workflow_digest(saved) == page["digest"]
    [use_case] = await lab.use_cases()
    assert (use_case["engine"], use_case["n8n_workflow_id"]) == ("own", "wf1")
    assert {a["by"] for a in use_case["also"]} == {"alice", "carol"}
    after = await lab.read(drafted_id)
    assert (after["state"], after["deploy"]["state"], after["deploy"]["use_case_id"]) == (
        "deployed",
        "on",
        use_case["use_case_id"],
    )
    [told] = lab.channel.updated
    assert told.card.state == "approved" and stands(told).startswith("Approved by Bob ")


async def test_a_workflow_n8n_holds_otherwise_than_approved_never_goes_live(lab: Lab):
    lab.n8n.changes_it = True
    view = await lab.start()
    sent = (await lab.deploy(view["drafted_id"], view["revision"])).json()

    await lab.approve(sent["approval"]["approval_id"])
    await lab.work()

    assert lab.n8n.removed == ["wf1"]
    assert await lab.use_cases() == []
    after = await lab.read(view["drafted_id"])
    assert (after["state"], after["deploy"]["state"], after["deploy"]["words"]) == (
        "draft",
        "failed",
        CHANGED,
    )
    assert lab.trials.on == []


async def test_a_decline_needs_a_reason_from_the_short_list(lab: Lab):
    view = await lab.start()
    sent = (await lab.deploy(view["drafted_id"], view["revision"])).json()
    approval_id = sent["approval"]["approval_id"]
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    path = f"/api/v1/deploy-approvals/{approval_id}/decisions"

    bare = await lab.call("bob", "POST", path, {"verdict": "decline", "digest": page["digest"]})
    made_up = await lab.call(
        "bob", "POST", path, {"verdict": "decline", "digest": page["digest"], "reason": "Meh"}
    )
    declined = await lab.call(
        "bob",
        "POST",
        path,
        {"verdict": "decline", "digest": page["digest"], "reason": "Not needed"},
    )

    assert (bare.status_code, made_up.status_code, declined.status_code) == (422, 422, 201)
    after = await lab.read(view["drafted_id"])
    assert (after["state"], after["deploy"]["state"]) == ("draft", "declined")
    assert (after["approval"]["decided_by"], after["approval"]["reason"]) == ("Bob", "Not needed")
    assert lab.n8n.saved == []


async def test_w16h_a2_a_declined_draft_stays_a_draft_with_every_way_forward(lab: Lab):
    """W16h A2: "Walk18 http" offered only Discard once Bob declined it, and left its maker's
    Home. It stays a draft, listed with who declined it and why, and may be changed, deployed
    again or discarded. Deploy to live again asks an Approver again, never its presser."""
    view = await lab.start()
    drafted_id = view["drafted_id"]
    sent = (await lab.deploy(drafted_id, view["revision"], user="alice")).json()
    first = sent["approval"]["approval_id"]
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{first}")).json()
    no = {"verdict": "decline", "digest": page["digest"], "reason": "Not needed"}
    path = f"/api/v1/deploy-approvals/{first}/decisions"
    assert (await lab.call("bob", "POST", path, no)).status_code == 201
    await lab.work()

    after = await lab.mine(drafted_id)
    assert (after["state"], after["deploy"]["state"]) == ("draft", "declined")
    assert (after["approval"]["decided_by"], after["approval"]["reason"]) == ("Bob", "Not needed")
    assert (after["can_deploy"], after["can_discard"], after["why_not_deploy"]) == (
        True,
        True,
        None,
    )
    listed = (await lab.call("alice", "GET", "/api/v1/drafted-workflows")).json()["drafted"]
    assert [(i["state"], i["declined_by"], i["reason"]) for i in listed] == [
        ("declined", "Bob", "Not needed")
    ]

    again = await lab.deploy(drafted_id, view["revision"], user="alice")
    assert again.status_code == 200, again.text
    asked = again.json()["approval"]
    assert (asked["status"], asked["approval_id"] != first) == ("waiting", True)
    own = await lab.call(
        "alice",
        "POST",
        f"/api/v1/deploy-approvals/{asked['approval_id']}/decisions",
        {"verdict": "approve", "digest": page["digest"]},
    )
    assert own.status_code == 403, "nobody approves their own press"
    assert lab.n8n.saved == []


@pytest.mark.parametrize(
    ("words", "asked"),
    [
        ("Raise a ticket for each new release, and ask an Approver before each one", True),
        ("Remove leavers from GitLab. Two approvers must approve each removal.", True),
        ("Ask Bob first, then create the ticket", True),
        ("Create a Jira ticket for each new release, no approval needed", False),
        (WORDS, False),
    ],
)
def test_only_words_that_ask_for_approval_mark_the_step_as_the_person_s_own(
    words: str, asked: bool
):
    assert asks_for_approval(words) is asked


async def test_the_approval_step_is_from_your_words_when_the_words_asked_for_one(lab: Lab):
    plain = await lab.mine((await lab.start())["drafted_id"])
    asked = await lab.mine(
        (await lab.start(words=f"{WORDS}, and ask an Approver before each ticket"))["drafted_id"]
    )

    assert [s["from_words"] for s in plain["approval_steps"]] == [False]
    assert [s["from_words"] for s in asked["approval_steps"]] == [True]


async def test_whoever_may_approve_a_waiting_draft_finds_it_on_workflows_too(lab: Lab):
    """Walk Z1, W3: Carol's draft waits for an Approver. It is on Bob's and Alice's Home, so it is
    on their Workflows too, with the approval they may decide. Carol pressed, so she can't."""
    view = await lab.start("carol")
    sent = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()
    approval_id = sent["approval"]["approval_id"]

    for person in (ALICE, BOB, CAROL):
        r = await lab.call(person.user_id, "GET", "/api/v1/drafted-workflows")
        assert r.status_code == 200, r.text
        listed = [
            (i["drafted_id"], i["state"], i["approval_to_decide"]) for i in r.json()["drafted"]
        ]
        mine = None if person is CAROL else approval_id
        assert listed == [(view["drafted_id"], "waiting", mine)], person.user_id
        assert await lab.drafted.how_many_listed(person) == 1, person.user_id


async def test_the_count_of_drafted_rows_is_the_rows_the_list_gives(lab: Lab):
    """I12: the rail counts what Workflows lists, by the list's own rule: each person's own, with
    none that was discarded, set up or couldn't be drafted."""
    kept = await lab.start()
    gone = await lab.start()
    r = await lab.call("alice", "POST", f"/api/v1/drafted-workflows/{gone['drafted_id']}/discard")
    assert r.status_code == 200, r.text
    for person in (ALICE, BOB, CAROL):
        r = await lab.call(person.user_id, "GET", "/api/v1/drafted-workflows")
        listed = r.json()["drafted"] if r.status_code == 200 else []
        assert await lab.drafted.how_many_listed(person) == len(listed), person.user_id
    listed = (await lab.call("alice", "GET", "/api/v1/drafted-workflows")).json()["drafted"]
    assert [i["drafted_id"] for i in listed] == [kept["drafted_id"]]
