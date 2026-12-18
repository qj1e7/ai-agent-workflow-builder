"""A new use case is laid out as an n8n workflow of its own that the safety checker graded
(ENGINE-PLAN 2.5), kept as a draft until Deploy to live moves it into the platform's n8n (ADR
0061), and node calls learn about it from the builder's facts."""

import importlib
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, LiteralString, Protocol
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI

from platform_api.builder import Builder
from platform_api.builder.card_store import CardLibrary
from platform_api.builder.cards import VERSION_CHECKER_ID
from platform_api.builder.checks_before_deploy import Places
from platform_api.builder.deploys import (
    POLL,
    PRESSED_BEFORE_ITS_STEPS,
    TEST_FAILED,
    Deploy,
    Deploys,
    HeldNow,
    Live,
    Passed,
    Stop,
    Systems,
    counted_for,
)
from platform_api.builder.draft_tests import DraftTests
from platform_api.builder.drafted_workflows import DraftedWorkflows
from platform_api.builder.models import CardBlock, CardDefinition
from platform_api.builder.n8n_draft import ADDING, CHECKING, FIT, READY
from platform_api.builder.n8n_facts import BuilderWorkflowFacts
from platform_api.builder.planner_deploys import PlannerDeploys
from platform_api.builder.redeploys import Redeploys
from platform_api.builder.versions import run_digest
from platform_api.db import Database, json
from platform_api.orchestration import (
    AgentToRun,
    ApprovalOff,
    CannotRun,
    Linked,
    NodeOption,
    NotFoundAtSource,
    OwnWorkflow,
    Publisher,
    RanVersion,
    ReadFailed,
    ReadRefused,
    TryAgain,
    WriteEntry,
    grade,
    next_run,
)
from platform_api.orchestration.approval_control import ApprovalControl
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.keys_in_use import SettingsKeys
from platform_api.orchestration.n8n import N8nApi, N8nWorkflows
from platform_api.orchestration.n8n_calls import WATCHLIST_CHECKER, SourceReads
from platform_api.orchestration.system_github import SystemGitHub
from platform_api.settings import N8nOwner
from platform_api.shared import TEAM_TIME_ZONE, Principal, RunId, UseCaseId, UserId
from platform_api.wiring import BuilderTrials, BuilderTurnsOnAgain
from tests import test_builder_lifecycle
from tests.fake_n8n import OWNER_EMAIL, OWNER_PASSWORD, FakeN8n
from tests.support import (
    BOB,
    PRESSES_AT_ONCE,
    TEAM_ZONE,
    approval_off,
    deploy_requests,
    deploys_of,
    pressed_at_once,
)
from tests.test_builder_lifecycle import VALUES, Lab, ModelConnected
from tests.test_deploy_approvals import Channel
from tests.test_drafted_workflows import HELD, Drafter, Facts
from tests.test_orchestrator import Harness

pytestmark = pytest.mark.anyio

lab = test_builder_lifecycle.lab
ERROR_WORKFLOW = "wfErrorReporter01"
LONDON = ZoneInfo("Europe/London")
REPO = VALUES["GitHub repository"]
BODY: dict[str, Any] = {
    "name": "LangGraph release check",
    "instruction": "Check LangGraph for new releases.",
    "agents": [{"card_id": VERSION_CHECKER_ID, "values": VALUES}],
    "schedule": {"day": "every_day", "at": "08:00"},
}


class Drafts(N8nWorkflows):
    """The real drafts store on a fake n8n, with bootstrap's error workflow loaded."""

    def __init__(
        self, n8n: FakeN8n, db: Database, error_workflow: str | None = ERROR_WORKFLOW
    ) -> None:
        owner = N8nOwner(OWNER_EMAIL, OWNER_PASSWORD)
        super().__init__(N8nApi("http://n8n", owner, n8n.client()), db)
        self._error_workflow = error_workflow

    async def error_workflow_id(self) -> str | None:
        return self._error_workflow


def github_answering(status: int, body: object) -> SystemGitHub:
    """GitHub's public API, read with no key, answering every read the same."""
    answer = httpx.MockTransport(lambda request: httpx.Response(status, json=body))
    client = httpx.AsyncClient(transport=answer)
    return SystemGitHub(SettingsKeys({}), client, client)


@dataclass
class FakedTestRuns:
    """The deploy's test run, faked: it passes, or while `passes` is False it is still running,
    so the deploy stays moved and the workflow is in the platform's n8n, off. The turn on is the
    builder's own."""

    on: BuilderTrials
    passes: bool = True
    fails: bool = False
    """The test run stopped, so the deploy ends test_failed and the workflow stays a draft in the
    platform's n8n."""

    marked: list[bool] = field(default_factory=list[bool])
    """Whether each test run started on a workflow marked changed outside."""

    async def start(self, use_case_id: str, by: Principal, key: str, marked: bool = False) -> str:
        self.marked.append(marked)
        return f"run_{key}"

    async def outcome(self, run_id: str) -> Passed | Stop | None:
        if self.fails:
            return Stop(TEST_FAILED)
        return Passed() if self.passes else None

    async def turn_on(self, deploy: Deploy, by: Principal) -> Live | Stop | TryAgain:
        return await self.on.turn_on(deploy, by)


class LabLike(Protocol):
    """A lab with a harness, an app whose state holds the people and the builder, and a way to
    call its routes as a person."""

    h: Harness
    app: FastAPI

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response: ...


@dataclass
class Planner:
    """Deploy to live for a Planner layout, wired as the platform wires it, with the test run
    faked."""

    lab: LabLike
    n8n: FakeN8n
    drafted: DraftedWorkflows
    deploys: Deploys
    approvals: DeployApprovals
    control: ApprovalControl
    runs: FakedTestRuns
    redeploys: Redeploys

    async def read(self, use_case_id: str, user: str = "alice") -> dict[str, Any]:
        r = await self.lab.call(user, "GET", f"/api/v1/use-cases/{use_case_id}/deploy")
        assert r.status_code == 200, r.text
        return r.json()

    async def press(self, use_case_id: str, user: str = "alice") -> httpx.Response:
        return await self.lab.call(user, "POST", f"/api/v1/use-cases/{use_case_id}/deploy")

    async def approve(self, approval_id: str, user: str = "bob") -> httpx.Response:
        page = await self.lab.call(user, "GET", f"/api/v1/deploy-approvals/{approval_id}")
        assert page.status_code == 200, page.text
        return await self.lab.call(
            user,
            "POST",
            f"/api/v1/deploy-approvals/{approval_id}/decisions",
            {"verdict": "approve", "digest": page.json()["digest"]},
        )

    async def work(self) -> None:
        for _ in range(6):
            await self.approvals.work_once()
            await self.deploys.work_once()

    async def approval_off(self) -> None:
        if not isinstance(await self.control.state(), ApprovalOff):
            await approval_off(self.control)

    async def deployed(self, use_case_id: str, passes: bool = True) -> None:
        """Deployed with approval off, as far as the move while the test run runs, else to on."""
        await self.approval_off()
        self.runs.passes = passes
        pressed = await self.press(use_case_id)
        assert pressed.status_code == 200, pressed.text
        await self.work()

    async def move(self, action: str, use_case_id: str, user: str = "alice") -> httpx.Response:
        path = f"/api/v1/use-cases/{use_case_id}"
        if action == "delete":
            return await self.lab.call(user, "DELETE", path)
        return await self.lab.call(user, "POST", f"{path}/{action}")

    async def row(self, sql: LiteralString, *args: object) -> dict[str, Any]:
        async with self.lab.h.db.connection("builder") as conn:
            found = await (await conn.execute(sql, args)).fetchone()
        assert found is not None
        return dict(found)


AS_HELD: Systems = HeldNow(HELD)


def planner_for(
    lab: LabLike, n8n: FakeN8n, systems: Systems = AS_HELD, places: Places | None = None
) -> Planner:
    """The deploys beside the lab's builder, which must already lay workflows out in n8n, with
    each system where `systems` holds it."""
    db, people, builder = lab.h.db, lab.app.state.people, lab.app.state.builder
    approvals = DeployApprovals(db, Channel(), people, "https://portal.example", TEAM_TIME_ZONE)
    drafted = DraftedWorkflows(
        db, Drafter(), approvals, Facts(), None, "https://portal.example", TEAM_TIME_ZONE.key
    )
    approvals.serve(drafted)
    control = ApprovalControl(db, people)
    runs = FakedTestRuns(BuilderTrials(builder, lab.h.orchestrator))
    deploys = Deploys(db, approvals, control, people, runs, builder, systems)
    drafted.serve_deploys(deploys)
    draft_tests = DraftTests(db, deploys, control, systems, runs.on)
    deploys.also_each_round(draft_tests.work_once)
    builder.serve_draft_tests(draft_tests)
    planner_deploys = PlannerDeploys(
        db,
        approvals,
        deploys,
        builder,
        Drafts(n8n, db),
        places=places,
        simulations=getattr(lab.app.state, "use_case_simulations", None),
    )
    builder.when_deleted(planner_deploys.deleted)
    builder.when_draft_changed(planner_deploys.draft_changed)
    drafted.serve_side(planner_deploys.side)
    redeploys = Redeploys(
        db,
        approvals,
        deploys,
        builder,
        systems,
        Drafts(n8n, db),
        BuilderTurnsOnAgain(builder),
        places=places,
    )
    drafted.serve_side(redeploys.side)
    builder.serve_way_back(redeploys)
    lab.app.state.drafted = drafted
    lab.app.state.approval_control = control
    lab.app.state.planner_deploys = planner_deploys
    lab.app.state.redeploys = redeploys
    return Planner(lab, n8n, drafted, deploys, approvals, control, runs, redeploys)


@dataclass
class N8nLab:
    lab: Lab
    n8n: FakeN8n
    systems: Systems = AS_HELD
    places: Places | None = None
    planner: Planner = field(init=False)

    def __post_init__(self) -> None:
        self.planner = planner_for(self.lab, self.n8n, self.systems, self.places)

    async def create(self, body: Mapping[str, Any] = BODY) -> httpx.Response:
        return await self.lab.call("alice", "POST", "/api/v1/agent-use-cases", body)

    async def moved(self, body: Mapping[str, Any] = BODY) -> str:
        """Set up, then moved into the platform's n8n by Deploy to live, off while its test run
        runs."""
        created = await self.create(body)
        assert created.status_code == 201, created.text
        use_case_id = created.json()["use_case_id"]
        await self.planner.deployed(use_case_id, passes=False)
        return use_case_id

    async def deployed(self, body: Mapping[str, Any] = BODY) -> str:
        """Set up, then deployed to live with approval off: on in the platform's n8n."""
        created = await self.create(body)
        assert created.status_code == 201, created.text
        use_case_id = created.json()["use_case_id"]
        await self.planner.deployed(use_case_id)
        return use_case_id

    async def row(self, sql: LiteralString, *args: object) -> dict[str, Any] | None:
        async with self.lab.h.db.connection("builder") as conn:
            found = await (await conn.execute(sql, args)).fetchone()
        return None if found is None else dict(found)

    def facts(
        self, github: SystemGitHub | None = None, reads: Mapping[str, SourceReads] | None = None
    ) -> BuilderWorkflowFacts:
        return BuilderWorkflowFacts(
            self.lab.h.db,
            self.lab.builder,
            github or github_answering(200, []),
            WRITES,
            reads=reads or {},
            systems=HeldNow(HELD),
        )


async def as_linked(
    db: Database,
    facts: BuilderWorkflowFacts,
    workflow_id: str,
    version_id: str,
    test_run: str | None = None,
) -> RanVersion | None:
    """The version as the ask and write checks of a run see it, linked by its first call to
    the newest record that makes it deployed, or to none, and for a test run to that run."""
    async with db.connection("builder") as conn:
        newest = next(iter(await counted_for(conn, workflow_id, version_id)), None)
    linked = Linked(
        None if newest is None else newest.deploy_id, RunId(test_run) if test_run else None
    )
    return await facts.version(workflow_id, version_id, linked)


async def its_test_run(n8n_lab: N8nLab, use_case_id: str) -> str:
    """The test run the deploy testing the draft keeps."""
    row = await n8n_lab.row(
        "SELECT test_run_id FROM builder.deploys WHERE use_case_id = %s AND state = 'moved'",
        use_case_id,
    )
    assert row is not None and row["test_run_id"] is not None
    return str(row["test_run_id"])


WRITES = [
    WriteEntry(
        "jira.create_ticket",
        "Create a Jira ticket",
        "jira",
        "create_ticket",
        "project",
        (NodeOption("MOCK", "MOCK"),),
    )
]


def with_n8n(
    lab: Lab, drafts: N8nWorkflows, time_zone: ZoneInfo = TEAM_TIME_ZONE, runs: bool = False
) -> None:
    """With `runs`, the views read each workflow's runs, as the platform's do."""
    lab.builder = Builder(
        lab.h.db,
        lab.h.orchestrator,
        lab.app.state.watchlist,
        "https://portal.example",
        ModelConnected(),
        history=lab.h.orchestrator if runs else None,
        n8n=drafts,
        writes=WRITES,
        time_zone=time_zone,
        systems=HeldNow(HELD),
    )
    lab.app.state.builder = lab.builder


@pytest.fixture
async def n8n_lab(lab: Lab) -> AsyncIterator[N8nLab]:
    n8n = FakeN8n()
    with_n8n(lab, Drafts(n8n, lab.h.db))
    yield N8nLab(lab, n8n)


async def test_a_new_use_case_is_laid_out_as_a_draft_the_checker_says_can_run(n8n_lab: N8nLab):
    created = await n8n_lab.create()
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["grade"] == "can_run"
    assert n8n_lab.n8n.workflows == {}, "only Deploy to live puts it in the platform's n8n"
    use_case_id = body["use_case_id"]
    await n8n_lab.planner.deployed(use_case_id, passes=False)
    held = n8n_lab.n8n.workflows["wf1"]
    assert held["activeVersionId"] is None, "a draft is never published"
    assert grade(held, ERROR_WORKFLOW, TEAM_ZONE).grade == "can_run"
    names = [block["name"] for block in body["blocks"]]
    assert names == [
        "Daily 8:00",
        "Start from the Portal",
        "Read release",
        "Compare",
        "Newer?",
        "Ask an Approver",
        "Create ticket",
        "Nothing to change",
    ]
    ask = next(b for b in body["blocks"] if b["name"] == "Ask an Approver")
    assert {"exit": "Yes", "to": "Create ticket"} in ask["next"]


async def test_with_another_team_time_zone_the_workflow_runs_on_it_and_can_run(lab: Lab):
    n8n = FakeN8n()
    with_n8n(lab, Drafts(n8n, lab.h.db), LONDON)

    made = N8nLab(lab, n8n)
    created = await made.create()

    assert (created.status_code, created.json()["grade"]) == (201, "can_run"), created.text
    await made.planner.deployed(created.json()["use_case_id"], passes=False)
    held = n8n.workflows["wf1"]
    assert held["settings"]["timezone"] == "Europe/London"
    assert grade(held, ERROR_WORKFLOW, "Europe/London").grade == "can_run"
    fires = next_run(held, "wf1", datetime(2026, 11, 13, 12, 0, tzinfo=LONDON), TEAM_ZONE)
    assert fires is not None
    assert (fires.astimezone(LONDON).day, fires.astimezone(LONDON).hour) == (14, 8)
    use_case_id = created.json()["use_case_id"]
    view = (await lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (view["schedule"]["at"], view["schedule"]["time_zone"]) == ("08:00", "Europe/London")


async def test_the_build_log_replays_in_the_sketch_s_words_and_order(n8n_lab: N8nLab):
    log = (await n8n_lab.create()).json()["build_log"]
    assert [(line["kind"], line["text"]) for line in log] == [
        ("status", ADDING),
        ("check", FIT),
        ("status", CHECKING),
        (
            "note",
            "I added an approval step. Before each ticket is made, "
            "an Approver must approve it in the Portal.",
        ),
        ("status", READY),
    ]
    times = [datetime.fromisoformat(line["at"]) for line in log]
    assert times == sorted(times)


async def test_the_use_case_keeps_its_layout_until_the_move_names_n8n_s_record(
    n8n_lab: N8nLab,
):
    use_case_id = (await n8n_lab.create()).json()["use_case_id"]
    use_case_sql: LiteralString = (
        "SELECT engine, n8n_workflow_id, draft FROM builder.use_cases WHERE use_case_id = %s"
    )
    version_sql: LiteralString = (
        "SELECT n8n_version_id, grade, published_by, published_in, document, digest"
        " FROM builder.use_case_versions WHERE use_case_id = %s"
    )
    assert await n8n_lab.row(use_case_sql, use_case_id) == {
        "engine": "own",
        "n8n_workflow_id": None,
        "draft": True,
    }
    laid = await n8n_lab.row(version_sql, use_case_id)
    assert laid is not None
    assert (laid["n8n_version_id"], laid["grade"]) == (None, "can_run")
    assert laid["digest"] == run_digest(laid["document"])

    await n8n_lab.planner.deployed(use_case_id, passes=False)

    use_case = await n8n_lab.row(use_case_sql, use_case_id)
    assert use_case == {"engine": "own", "n8n_workflow_id": "wf1", "draft": True}
    version = await n8n_lab.row(version_sql, use_case_id)
    assert version is not None
    held = n8n_lab.n8n.workflows["wf1"]
    assert (version["n8n_version_id"], version["grade"]) == (held["versionId"], "can_run")
    assert (version["published_by"], version["published_in"]) == (None, None)
    assert version["document"]["nodes"] == held["nodes"]
    assert version["digest"] == laid["digest"]
    view = await n8n_lab.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")
    assert [b["name"] for b in view.json()["blocks"]][:3] == [
        "Daily 8:00",
        "Start from the Portal",
        "Read release",
    ]


async def test_when_n8n_does_not_keep_the_move_as_sent_nothing_goes_live(lab: Lab):
    n8n = FakeN8n()
    n8n.keeps = lambda document: {**document, "nodes": document["nodes"][1:]}
    with_n8n(lab, Drafts(n8n, lab.h.db))
    made = N8nLab(lab, n8n)
    use_case_id = (await made.create()).json()["use_case_id"]

    await made.planner.deployed(use_case_id)

    assert n8n.workflows == {}, "the draft n8n changed on the way in is removed"
    deploy = await made.planner.deploys.latest(use_case_id)
    assert deploy is not None and deploy.state == "failed"
    [listed] = await lab.listed()
    assert listed["state"] == "draft"


async def test_a_draft_its_first_call_would_refuse_is_refused_at_set_up(n8n_lab: N8nLab):
    """Graded with what the editor's lists hold, so a draft never reads safe and then fails at
    its first call: here the platform writes to MOCK only."""
    agents = [{"card_id": VERSION_CHECKER_ID, "values": {**VALUES, "Jira project": "PROD"}}]
    refused = await n8n_lab.create({**BODY, "agents": agents})
    assert refused.status_code == 422
    assert [e["msg"] for e in refused.json()["detail"]] == [
        "“Compare” writes to a place the platform does not allow."
    ]
    assert await n8n_lab.lab.listed() == []


async def test_the_draft_s_own_repository_is_a_place_its_read_may_read(n8n_lab: N8nLab):
    other = {**VALUES, "GitHub repository": "acme/planted"}
    created = await n8n_lab.create(
        {**BODY, "agents": [{"card_id": VERSION_CHECKER_ID, "values": other}]}
    )
    assert created.status_code == 201, created.text
    assert NodeOption("acme/planted", "acme/planted") in await n8n_lab.lab.builder.facts.places(
        "github_releases"
    )


async def test_n8n_without_its_error_workflow_is_not_ready(lab: Lab):
    n8n = FakeN8n()
    with_n8n(lab, Drafts(n8n, lab.h.db, error_workflow=None))
    refused = await N8nLab(lab, n8n).create()
    assert refused.status_code == 503
    assert (n8n.workflows, await lab.listed()) == ({}, [])


async def test_without_n8n_a_use_case_runs_on_the_shared_workflow(lab: Lab):
    created = await lab.call("alice", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201
    assert (created.json()["build_log"], created.json()["approval_steps"]) == ([], [])
    [listed] = await lab.listed()
    assert listed["blocks"] == []


async def test_node_calls_find_the_use_case_and_its_draft_s_grade(n8n_lab: N8nLab):
    use_case_id = await n8n_lab.moved()
    facts = n8n_lab.facts()
    own = await facts.workflow("wf1")
    assert isinstance(own, OwnWorkflow)
    assert own.spec.use_case_id == use_case_id
    assert await facts.workflow("wf-someone-else") is None
    draft = n8n_lab.n8n.workflows["wf1"]["versionId"]
    assert await as_linked(n8n_lab.lab.h.db, facts, "wf1", draft) is None, "no other run"
    tested = await its_test_run(n8n_lab, use_case_id)
    ran = await as_linked(n8n_lab.lab.h.db, facts, "wf1", draft, tested)
    assert ran is not None and (ran.grade, ran.publisher, ran.deployed) == (
        "can_run",
        None,
        None,
    ), "moved by its deploy and not yet on, so it runs only as that deploy's test run"
    assert ran.trial is not None, "whose deploy says what a write would make"
    assert await as_linked(n8n_lab.lab.h.db, facts, "wf1", "v-unknown") is None


async def test_a_version_published_from_the_portal_runs_as_the_person_who_published_it(
    n8n_lab: N8nLab,
):
    use_case_id = await n8n_lab.moved()
    async with n8n_lab.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET published_by = 'bob', published_in = 'portal'"
            " WHERE use_case_id = %s",
            (use_case_id,),
        )
    draft = n8n_lab.n8n.workflows["wf1"]["versionId"]
    tested = await its_test_run(n8n_lab, use_case_id)
    ran = await as_linked(n8n_lab.lab.h.db, n8n_lab.facts(), "wf1", draft, tested)
    assert ran is not None
    assert (ran.grade, ran.publisher, ran.deployed) == ("can_run", Publisher(UserId("bob")), None)


async def test_a_deleted_use_case_s_workflow_is_no_longer_ours(n8n_lab: N8nLab):
    use_case_id = await n8n_lab.moved()
    await n8n_lab.lab.move("alice", "delete", use_case_id)
    assert await n8n_lab.facts().workflow("wf1") is None
    assert await n8n_lab.facts().in_use("wf1") is None


@pytest.mark.parametrize(("pressed", "aside"), [(None, False), ("pause", True), ("delete", True)])
async def test_nobody_hears_that_a_paused_or_deleted_workflow_stopped(
    n8n_lab: N8nLab, pressed: str | None, aside: bool
):
    use_case_id = await n8n_lab.deployed()
    if pressed is not None:
        await n8n_lab.lab.move("alice", pressed, use_case_id)
    assert await n8n_lab.facts().set_aside(UseCaseId(use_case_id)) is aside
    assert await n8n_lab.facts().set_aside(UseCaseId("uc_nobody")) is False


async def test_a_start_again_runs_the_workflow_of_the_version_in_use(n8n_lab: N8nLab):
    use_case_id = await n8n_lab.moved()
    row = await n8n_lab.row(
        "SELECT document FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1",
        use_case_id,
    )
    assert row is not None
    assert await n8n_lab.facts().in_use("wf1") == row["document"]
    assert await n8n_lab.facts().in_use("wf-none") is None


async def test_the_version_checker_runs_with_its_repository_as_what_its_change_is_about(
    n8n_lab: N8nLab,
):
    facts = n8n_lab.facts()
    run = await facts.agent_run(VERSION_CHECKER_ID, VALUES)
    assert isinstance(run, AgentToRun)
    assert run.release_of == REPO
    assert run.card_run.bindings["jira.create_ticket"].target == {"project": "MOCK"}
    assert await facts.agent_run("crd_nobody", VALUES) is None


async def test_an_agent_without_its_write_target_is_refused_never_given_a_default(
    n8n_lab: N8nLab,
):
    refused = await n8n_lab.facts().agent_run(VERSION_CHECKER_ID, {"GitHub repository": REPO})
    assert refused == CannotRun(
        "“Version checker” needs “Jira project”, so our platform knows where its change goes."
    )


async def test_a_read_block_may_read_the_repositories_the_version_checker_watches(
    n8n_lab: N8nLab,
):
    await n8n_lab.moved()
    facts = n8n_lab.facts()
    assert await facts.places("github_releases") == [NodeOption(REPO, REPO)]
    assert await facts.watchlist("wf1") is False, "an agent use case is not the watchlist"
    assert await facts.places("confluence_page") == []


async def test_a_watched_package_is_never_a_github_place(n8n_lab: N8nLab):
    """ADR 0025: a Maven Central or npm package is read from its registry, so a Read block that
    reads GitHub releases is never offered its name as a repository."""
    for body in (
        {"name": "Grafana", "repo": "grafana/grafana", "package": None, "our_version": None},
        {"name": "Express", "repo": None, "package": {"kind": "npm", "ref": "express"}},
    ):
        added = await n8n_lab.lab.call("alice", "POST", "/api/v1/watchlist/software", body)
        assert added.status_code in (200, 201), added.text
    places = [option.id for option in await n8n_lab.facts().places("github_releases")]
    assert "grafana/grafana" in places
    assert "express" not in places


async def test_a_read_block_gets_the_counted_releases_newest_first_or_github_s_trouble(
    n8n_lab: N8nLab,
):
    """Only stable releases whose tag the tag rule takes count, as the Version checker counts."""
    releases = [
        {"tag_name": "1.2.17rc1", "prerelease": True},
        {"tag_name": "cli==0.4.37"},
        {"tag_name": "1.2.16", "name": "1.2.16", "published_at": "2026-11-12T08:00:00Z"},
        {"tag_name": "1.2.15", "draft": True},
        {"tag_name": "v1.2.14", "body": "Notes."},
    ]
    items = await n8n_lab.facts(github_answering(200, releases)).read("github_releases", REPO, None)
    assert items == [
        {
            "kind": "release",
            "id": "1.2.16",
            "name": "1.2.16",
            "published_at": "2026-11-12T08:00:00Z",
        },
        {"kind": "release", "id": "v1.2.14", "name": None, "published_at": None},
    ]
    down = await n8n_lab.facts(github_answering(503, {})).read("github_releases", REPO, None)
    assert down == ReadFailed("GitHub didn’t answer."), "the Read block shows these words (#554)"
    limited = github_answering(403, {"message": "API rate limit exceeded for 203.0.113.7."})
    told = await n8n_lab.facts(limited).read("github_releases", REPO, None)
    assert told == ReadFailed("GitHub is limiting how often we can ask it. Try again later.")
    refused = await n8n_lab.facts(github_answering(401, {})).read("github_releases", REPO, None)
    assert refused == ReadRefused(
        "GitHub refused the read. Check GitHub’s key on Settings, Systems."
    ), "a retry is refused too"


async def test_a_repository_github_does_not_have_is_not_found_at_the_source(n8n_lab: N8nLab):
    """25 Nov walk-through: zzfake-owner/no-such-repo-xyz was read as GitHub trouble to try
    again, so the Read block stopped with only "Our platform could not do this step (HTTP 503)"."""
    gone = "zzfake-owner/no-such-repo-xyz"
    read = await n8n_lab.facts(github_answering(404, {"message": "Not Found"})).read(
        "github_releases", gone, None
    )
    assert read == NotFoundAtSource("GitHub", gone)


WORK_OUT_AGAIN: LiteralString = importlib.import_module(
    "platform_api.migrations.builder.versions.0050_asks_after_a_proposal"
).WORK_OUT_AGAIN
AS_BEFORE_0050: LiteralString = (
    "UPDATE builder.deploys SET asks = (SELECT jsonb_object_agg(key, value - 'after_a_proposal')"
    " FROM jsonb_each(asks)) WHERE deploy_id = %s"
)
"""A record's steps as code from before builder 0050 kept them."""
ASK = "Ask an Approver"


async def ask_set_to(n8n_lab: N8nLab, use_case_id: str, approvers: int) -> None:
    """The layout's step set to ask this many Approvers, in place, as a draft in n8n changes its
    version."""
    row = await n8n_lab.row(
        "SELECT document FROM builder.use_case_versions WHERE use_case_id = %s", use_case_id
    )
    assert row is not None
    document = row["document"]
    next(n for n in document["nodes"] if n["name"] == ASK)["parameters"]["approvers"] = approvers
    async with n8n_lab.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = %s, digest = %s"
            " WHERE use_case_id = %s",
            (json(document), run_digest(document), use_case_id),
        )


@pytest.mark.parametrize("state", ["moved", "tested"])
async def test_safety_steps_worked_out_again_never_come_from_a_layout_edited_after_its_move(
    n8n_lab: N8nLab, state: str
):
    """The Fable review of W11b, major 1. Builder 0050 forgets the steps of a deploy on its way,
    and the worker worked them out again from the layout as it is now, not as it was pressed. The
    record then said 1 Approver while n8n ran the version that asks 2. It reads only the version
    whose digest is the press's, and a deploy past its move that can't be read again ends, to be
    pressed again."""
    use_case_id = (await n8n_lab.create()).json()["use_case_id"]
    await ask_set_to(n8n_lab, use_case_id, 2)
    await n8n_lab.planner.deployed(use_case_id, passes=False)
    if state == "tested":
        n8n_lab.planner.runs.passes = True
        await n8n_lab.planner.deploys.work_once(datetime.now(UTC) + POLL)
    going = await n8n_lab.planner.deploys.going(use_case_id)
    assert going is not None and going.state == state
    assert going.asks is not None and going.asks[ASK].approvers == 2

    await ask_set_to(n8n_lab, use_case_id, 1)
    async with n8n_lab.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(AS_BEFORE_0050, (going.deploy_id,))
        await uow.conn.execute(WORK_OUT_AGAIN)
    await n8n_lab.planner.work()

    after = await n8n_lab.planner.deploys.get(going.deploy_id)
    assert after is not None
    assert after.asks is None, "never the edited layout's steps"
    assert (after.state, after.words) == ("failed", PRESSED_BEFORE_ITS_STEPS)
    assert n8n_lab.n8n.workflows["wf1"]["activeVersionId"] is None, "nothing went live"


async def test_a_layout_s_deploy_approval_says_who_approves_each_run(n8n_lab: N8nLab):
    """W12a, item 1 (W11c open point 6): the layout has an Ask an Approver step, so its deploy
    approval page names how many Approvers decide each run, as a change's and a fix's do."""
    use_case_id = (await n8n_lab.create()).json()["use_case_id"]
    await n8n_lab.planner.control.always_ask(BOB)
    pressed = await n8n_lab.planner.press(use_case_id)
    assert pressed.status_code == 200, pressed.text
    approval_id = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    page = await n8n_lab.lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")
    assert page.status_code == 200, page.text
    assert page.json()["approvers"] == 1


async def test_an_approval_page_says_a_step_after_a_proposal_asks_only_on_a_proposal(
    n8n_lab: N8nLab,
):
    """W12a, item 2 (W11e open point 7): the page's approver words come from the same reading as
    the workflow page's, so a step that asks only when a run proposes a change never reads as
    asking on each run."""
    from tests.test_workflow_report import ask_after_a_proposal

    use_case_id = (await n8n_lab.create()).json()["use_case_id"]
    document = ask_after_a_proposal(1)
    async with n8n_lab.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = %s, digest = %s"
            " WHERE use_case_id = %s",
            (json(document), run_digest(document), use_case_id),
        )
    await n8n_lab.planner.control.always_ask(BOB)
    pressed = await n8n_lab.planner.press(use_case_id)
    assert pressed.status_code == 200, pressed.text
    approval_id = pressed.json()["approval_link"].rsplit("/", 1)[-1]
    page = (await n8n_lab.lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    assert (page["approvers"], page["asks_on_each_run"]) == (1, False)


async def test_the_safety_checker_knows_which_agents_can_propose_a_change(n8n_lab: N8nLab):
    """The Fable review of W11b, minor 5: the Watchlist checker and each card with a write tool,
    never a card that only reads, so a step after that card alone gets a risk note."""
    only_reads = CardDefinition(
        name="Release reader",
        purpose="Reads releases.",
        blocks=[CardBlock(say="Read the releases.", tool="github.read_releases")],
    )
    reader = await CardLibrary(n8n_lab.lab.h.db).create(BOB, only_reads)

    known = await n8n_lab.facts().known()

    assert reader.card_id in known.agents
    assert known.proposes == {WATCHLIST_CHECKER.id, "crd_version_checker"}


async def test_presses_at_the_same_moment_are_each_answered_and_make_one_request(
    n8n_lab: N8nLab,
):
    """I20: seven presses at the same moment used up the platform's database connections, and
    some failed after 30 seconds."""
    created = await n8n_lab.create()
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]

    codes = await pressed_at_once(lambda: n8n_lab.planner.press(use_case_id, user="carol"))

    assert sorted(codes) == [200] + [409] * (PRESSES_AT_ONCE - 1)
    db = n8n_lab.lab.h.db
    assert len(await deploy_requests(db, use_case_id)) == 1
    assert await deploys_of(db, use_case_id) == 1
