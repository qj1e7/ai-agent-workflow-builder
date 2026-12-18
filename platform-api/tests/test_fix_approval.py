"""The start of a fix and its approval (ADR 0055, sections 6 and 7, PR 6), end to end in
platform-api with the agent runtime, n8n's record of the run and the builder's test run faked.

An Operator asks for a fix on a stopped run. platform-api writes the fix's start itself, with who
asked from the session, and mints the fix's token only once the log took the start. The fixed
version is stored under the fix id, and a proposal of it makes the fix ready. Deploy to live
opens its deploy approval (ADR 0061): the person who asked, everyone who changed the version and
the person who pressed are its parties, and nobody approves their own work. After a yes, the one
real test run, which writes nothing, tries it, and only then is it turned on. A no leaves the fix
off. A fix never changes a setting: when the cause needs one, the hand-back asks the person for
it."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder import fixes as fixes_module
from platform_api.builder.beside_deploys import (
    NEWER_CAME_FIRST,
    NOT_TRIED,
    BesideDeploys,
    Trying,
    WentLive,
)
from platform_api.builder.deploys import POLL, Deploys, Passed, Stop
from platform_api.builder.deploys import TEST_FAILED as DEPLOY_TEST_FAILED
from platform_api.builder.drafted_workflows import DraftedWorkflows
from platform_api.builder.fix_parts import (
    FIX_TOKEN_HEADER,
    FixLayouts,
    FixParts,
    fix_token,
    fix_token_ok,
)
from platform_api.builder.fixes import (
    CODE_IS_ITS_OWN,
    DECLINED,
    FAILED_THE_CHECK,
    FIX_TIME_LIMIT,
    FIXABLE_KINDS,
    HANDED_BACK,
    NEVER_PROPOSED,
    NOT_IN_THE_WORKFLOW,
    NOT_ITS_KIND,
    NOT_LIVE_YET,
    ON,
    ON_PAUSED,
    READY,
    SETTING,
    STALE,
    STOPPED_BEFORE_ANY_STEP,
    TEST_FAILED,
    TESTING,
    VERSION_UNKNOWN,
    YES_FIRST,
    Fixes,
    FixSettings,
    all_clear,
)
from platform_api.builder.kept_keys import KEPT
from platform_api.builder.n8n_facts import BuilderWorkflowFacts, Specs
from platform_api.builder.place_links import Named
from platform_api.builder.stopped_reads import StoppedReads
from platform_api.db import Database
from platform_api.monitoring import (
    PLATFORM,
    ActivityLog,
    FixStartedData,
    PendingEvent,
    RunCreatedData,
    RunFailedData,
    RunRetriedData,
    explain_failure,
    missing_field_words,
)
from platform_api.monitoring.fix_events import handed_back_words
from platform_api.orchestration import (
    GITHUB_RELEASES,
    TYPE_OF,
    AgentRejected,
    AgentUnavailable,
    FixAccepted,
    FixStartRequest,
    ModelAccess,
    NodeState,
    PlanBlock,
    RunInN8n,
    TryAgain,
    WorkflowPlan,
)
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.people_store import People
from platform_api.orchestration.recorded_samples import RecordedSamples, Sample, made_up_like
from platform_api.shared import TEAM_TIME_ZONE, Principal, Role, RunId, SeedPerson, UserId
from tests.conftest import PostgresUrls
from tests.held_connections import tracked
from tests.support import FIXTURES, LOCAL_ENV, approval_off, card_lines, line_text
from tests.test_block_errors import expression_stop, record_of, spike_cases, stop_of
from tests.test_checks_before_deploy import REPO, UNFIT, FakePlaces, fitting, unfit
from tests.test_deploy_approvals import Channel
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import (
    Channels,
    Drafter,
    Facts,
    Lab,
    N8n,
    Trials,
    deploys_for,
    drafted,
)

pytestmark = pytest.mark.anyio

KEY = LOCAL_ENV["CALLBACK_SIGNING_KEY"]
RUN = RunId("run_01STOPPED")
LATER_RUN = RunId("run_01LATER")
"""A plain test run someone started after the fix's own test run."""
TRIED_DRAFT = "v2"
"""The n8n draft a fix's test run tries, which stays n8n's draft when that test run fails."""
READ = "Read new releases"
PROPOSE = "Propose a ticket"
MOVED_FIELD = "={{ 'New release ' + $json.release.tag }}"
CAUSE = {
    "failed_part": [PROPOSE],
    "system": None,
    "failure_kind": "changed_field",
    "detail": "tag",
}
DAVE = SeedPerson(
    UserId("dave"), "dave@example.test", "Dave", frozenset({Role.OPERATOR, Role.APPROVER})
)
"""An Operator who is also an Approver and had no part in the stopped version."""
PASSED = {"verdict": "passed", "step": None, "why": None, "ran": [PROPOSE], "not_reached": []}
ALL_PASSED = {
    "happy_path": {"kind": "happy_path", **PASSED},
    "replay_the_stop": {"kind": "happy_path", **PASSED},
}


def all_passed(plan: WorkflowPlan) -> dict[str, dict[str, Any]]:
    """Both cases passed, each having run every block of the plan."""
    ran = [block.name for block in plan.blocks]
    return {name: {**result, "ran": ran} for name, result in ALL_PASSED.items()}


def fixed(plan: WorkflowPlan) -> WorkflowPlan:
    """The stopped version with only the field the ticket's title reads moved."""
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, "title": MOVED_FIELD}})
        if b.name == PROPOSE
        else b
        for b in plan.blocks
    ]
    return plan.model_copy(update={"blocks": blocks})


def elsewhere(plan: WorkflowPlan, **places: str) -> WorkflowPlan:
    """The stopped version with these settings given another value, which only a person may do."""
    settings = [s.model_copy(update={"value": places.get(s.id, s.value)}) for s in plan.settings]
    return plan.model_copy(update={"settings": settings})


class Clock:
    """The database's clock, which a test moves on. It starts at the real time, as the fix's
    token is checked against the real time."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now

    def later(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@dataclass
class Runtime:
    """The agent runtime's POST /v1/fixes, which runs the coordinator."""

    started: list[FixStartRequest] = field(default_factory=list[FixStartRequest])
    answer: FixAccepted | AgentUnavailable | AgentRejected | None = None

    async def start_fix(
        self, request: FixStartRequest
    ) -> FixAccepted | AgentUnavailable | AgentRejected:
        self.started.append(request)
        return self.answer or FixAccepted(fix_id=request.request.fix_id, started=True)


@dataclass
class Records:
    """n8n's record of the stopped run: where it stopped."""

    stopped_at: str = PROPOSE
    version_id: str | None = None
    """The n8n version its execution ran."""

    async def read(self, run_id: RunId) -> RunInN8n | None:
        nodes: dict[str, NodeState] = {
            name: ("failed" if name == self.stopped_at else "done")
            for name in dict.fromkeys(("Every Monday", READ, PROPOSE, self.stopped_at))
        }
        return RunInN8n(run_id, "", "Failed", "exec-1", "wf1", self.version_id, nodes, True)


@dataclass
class Models:
    access_now: ModelAccess | None = field(
        default_factory=lambda: ModelAccess.model_validate(
            {
                "style": "anthropic",
                "base_url": "https://model.example",
                "model": "m",
                "api_key": "x" * 8,
            }
        )
    )

    opened: int = 0
    """How many times the saved key was opened."""

    async def access(self) -> ModelAccess | None:
        self.opened += 1
        return self.access_now


@dataclass
class Tries:
    """The builder's half of a fix's deploy: the test run of the fixed version beside the version
    in use, and putting it in use. How the test run ended is the deploy's trials' answer."""

    done: list[str] = field(default_factory=list[str])
    tried: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    keys: list[str | None] = field(default_factory=list[str | None])
    """The key each test run was started with."""
    beside: list[int] = field(default_factory=list[int])
    """The version in use each was tried beside, which it was made from."""
    put_by: list[tuple[UserId, frozenset[UserId]]] = field(
        default_factory=list[tuple[UserId, frozenset[UserId]]]
    )
    """Who each put in use, and its authors."""
    db: Database | None = None
    """Where the builder reads the version in use, under the workflow's lock."""
    breaks: bool = False
    """The builder fails as it tries the fix, as when n8n's call raises."""
    paused: bool = False
    """The workflow was paused, so the fix is saved for when someone resumes it."""
    put_back: list[tuple[str, str, str]] = field(default_factory=list[tuple[str, str, str]])
    """Each time the version in use went back over n8n's draft: the workflow, the version the
    deploy had moved there, and the deploy."""

    async def try_beside(
        self,
        use_case_id: str,
        document: dict[str, Any],
        by: Principal,
        stopped_version: int,
        key: str | None = None,
    ) -> Trying | Stop | TryAgain:
        if self.breaks:
            raise RuntimeError("the builder broke")
        if await self._newer(use_case_id, stopped_version):
            return Stop(NEWER_CAME_FIRST)
        self.done.append("check")
        self.tried.append(document)
        self.keys.append(key)
        self.beside.append(stopped_version)
        assert self.db is not None
        async with self.db.transaction("builder") as uow:
            # n8n's draft is the tried version now, as the builder writes it.
            await uow.conn.execute(
                "UPDATE builder.use_cases SET n8n_draft_id = %s WHERE use_case_id = %s",
                (TRIED_DRAFT, use_case_id),
            )
        return Trying(run_id="run_01TEST", draft=TRIED_DRAFT)

    async def put_live(
        self,
        use_case_id: str,
        trying: Trying,
        document: dict[str, Any],
        by: UserId,
        authors: frozenset[UserId],
        stopped_version: int,
        made: Literal["fixed", "changed", "repository_renamed"] = "fixed",
        back_to: int | None = None,
    ) -> WentLive | Stop | TryAgain:
        if await self._newer(use_case_id, stopped_version):
            return Stop(NEWER_CAME_FIRST)
        self.done.append("turned on")
        self.put_by.append((by, authors))
        return WentLive(paused=self.paused, version=stopped_version + 1, n8n_version_id="v2")

    async def put_back_in_use(self, use_case_id: str, tried: str, deploy_id: str) -> None:
        """As the builder does: n8n's draft is the version in use again, under an id of its
        own."""
        assert self.db is not None
        self.put_back.append((use_case_id, tried, deploy_id))
        async with self.db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.use_cases SET n8n_draft_id = 'put-back' WHERE use_case_id = %s",
                (use_case_id,),
            )

    async def _newer(self, use_case_id: str, stopped_version: int) -> bool:
        assert self.db is not None
        async with self.db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT current_version FROM builder.use_cases WHERE use_case_id = %s",
                    (use_case_id,),
                )
            ).fetchone()
        return row is None or row["current_version"] != stopped_version


@dataclass
class FixLab:
    lab: Lab
    db: Database
    clock: Clock
    log: ActivityLog
    fixes: Fixes
    runtime: Runtime
    records: Records
    models: Models
    tries: Tries
    settings: FixSettings
    deploys: Deploys
    places: FakePlaces

    @property
    def trials(self) -> Trials:
        """How the deploy's test run ends: None while it runs."""
        return self.lab.trials

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.lab.call(user, method, path, body)

    async def internal(
        self, path: str, body: Any, token: str | None = None, fix_id: str | None = None
    ) -> httpx.Response:
        asked = self.runtime.started[-1]
        fix_id = fix_id or asked.request.fix_id
        headers = {FIX_TOKEN_HEADER: token or asked.token}
        return await self.lab.client.post(
            f"/internal/v1/runs/{RUN}/fixes/{fix_id}{path}", json=body, headers=headers
        )

    async def set_up_and_stop(self, **stop: Any) -> str:
        """A drafted workflow Alice described and Carol deployed to live, that Bob approved,
        moved, tested and turned on, whose run stopped."""
        use_case_id = await self.set_up()
        await self.stop(use_case_id, **stop)
        return use_case_id

    async def set_up(self) -> str:
        """A drafted workflow Alice described and Carol deployed to live, that Bob approved,
        moved, tested and turned on."""
        lab = self.lab
        view = await lab.start(user="alice")
        assert (await lab.deployed(view, user="carol"))["state"] == "deployed"
        self.trials.answer = None
        [use_case] = await lab.use_cases()
        async with self.db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.use_cases SET draft = false WHERE use_case_id = %s",
                (use_case["use_case_id"],),
            )
        return str(use_case["use_case_id"])

    async def stop(
        self,
        use_case_id: str,
        failed: RunFailedData | None = None,
        version: int = 1,
        run: RunId = RUN,
        ran: str | None = None,
    ) -> None:
        """The run of `version` stops as `failed` says, by default as the platform fails it when
        n8n says Propose a ticket stopped on an expression in its own settings. n8n ran `ran`, by
        default the n8n version that holds `version`."""
        if failed is None:
            failed = await expression_stop({"name": PROPOSE, "type": TYPE_OF["propose"]})
        async with self.db.connection("builder") as conn:
            held = await (
                await conn.execute(
                    "SELECT n8n_version_id FROM builder.use_case_versions"
                    " WHERE use_case_id = %s AND version = %s",
                    (use_case_id, version),
                )
            ).fetchone()
        self.records.version_id = ran or (None if held is None else held["n8n_version_id"])
        async with self.db.transaction("monitoring") as uow:
            created = RunCreatedData(
                use_case_id=use_case_id, use_case_version=version, started_by=UserId("alice")
            )
            await self.log.append(
                uow,
                run,
                [
                    PendingEvent(PLATFORM, "run_created", "Alice started a run.", created),
                    PendingEvent(PLATFORM, "run_failed", "The run stopped.", failed),
                ],
            )

    async def ask(self, user: str = "alice", status: int = 202) -> dict[str, Any]:
        answer = await self.call(user, "POST", f"/api/v1/runs/{RUN}/fixes", {})
        assert answer.status_code == status, answer.text
        return answer.json()

    def stopped(self) -> WorkflowPlan:
        """The stopped version, as platform-api sent it to the coordinator."""
        return self.runtime.started[-1].request.version

    async def refused(self, fix_id: str, draft: WorkflowPlan) -> None:
        """The runtime refuses this draft for changing a person's setting, and hands back."""
        by = "changes_a_persons_setting"
        kept = {"version": draft.model_dump(mode="json"), "cause": CAUSE, "widened_by": by}
        assert (await self.internal("/refusals", kept)).status_code == 204
        data = {"fix_id": fix_id, "why": "widened", "widened_by": by}
        noted = await self.internal("/events", {"kind": "fix_handed_back", "data": data})
        assert noted.json() == {"refused": None}, noted.text

    async def store(self, plan: WorkflowPlan | None = None, **given: Any) -> httpx.Response:
        version = (plan or fixed(self.stopped())).model_dump(mode="json")
        return await self.internal("/revisions", {"version": version, "cause": CAUSE}, **given)

    async def proven(self, plan: WorkflowPlan | None = None) -> None:
        fix_id = self.runtime.started[-1].request.fix_id
        tried = plan or fixed(self.stopped())
        await self.fixes.simulated_on(fix_id, tried, all_passed(tried))

    async def propose(self, version: int, digest: str, **given: Any) -> httpx.Response:
        fix_id = given.pop("fix_id", None) or self.runtime.started[-1].request.fix_id
        data = {"fix_id": fix_id, "version": version, "digest": digest}
        return await self.internal(
            "/events", {"kind": "fix_proposed", "data": data}, fix_id=fix_id, **given
        )

    async def handed_in(self) -> dict[str, Any]:
        """Asked for, proven, stored and proposed: the fix is ready to deploy."""
        view = await self.ask()
        await self.proven()
        stored = await self.store()
        assert stored.status_code == 200, stored.text
        proposed = await self.propose(**stored.json())
        assert proposed.json() == {"refused": None}, proposed.text
        return await self.view(view["fix_id"])

    async def view(self, fix_id: str, user: str = "alice") -> dict[str, Any]:
        answer = await self.call(user, "GET", f"/api/v1/fixes/{fix_id}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    async def page(self, approval_id: str, user: str = "bob") -> dict[str, Any]:
        answer = await self.call(user, "GET", f"/api/v1/deploy-approvals/{approval_id}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    async def decide(
        self, approval_id: str, user: str, verdict: str = "approve", **given: Any
    ) -> httpx.Response:
        digest = given.pop("digest", None) or (await self.page(approval_id))["digest"]
        body = {"verdict": verdict, "digest": digest, **given}
        return await self.call(
            user, "POST", f"/api/v1/deploy-approvals/{approval_id}/decisions", body
        )

    async def deploy(self, fix_id: str, user: str = "alice") -> httpx.Response:
        return await self.call(user, "POST", f"/api/v1/fixes/{fix_id}/deploy", {})

    async def pressed(self, user: str = "alice") -> dict[str, Any]:
        """Handed in, then Deploy to live pressed with approval on: it waits for a yes."""
        view = await self.handed_in()
        answer = await self.deploy(view["fix_id"], user)
        assert answer.status_code == 202, answer.text
        return answer.json()

    async def work(self) -> None:
        """The approvals' jobs, the deploys' steps and the fixes' worker, until nothing is due,
        with the clock on by the time a deploy waits to look at its test run again."""
        for _ in range(6):
            await self.lab.approvals.work_once()
            await self.deploys.work_once()
            await self.fixes.work_once()
            self.clock.later(seconds=POLL.total_seconds())

    async def fix_events(self) -> list[Any]:
        return [e for e in await self.log.read_after(RUN, 0) if e.kind.startswith("fix_")]


class RunReads:
    """What n8n says a run read. `gone` is n8n after it deleted its record."""

    def __init__(self, *reads: Sample) -> None:
        self.held = reads
        self.asked: list[RunId] = []

    async def reads(self, run_id: RunId) -> tuple[Sample, ...]:
        self.asked.append(run_id)
        return self.held


@pytest.fixture
async def fix_lab(postgres: PostgresUrls, db: Database) -> AsyncIterator[FixLab]:
    clock = Clock()
    timed = Database(postgres.contexts, clock=clock)
    await timed.open()
    try:
        people = People(timed)
        assert await people.seed_dev((*DEV_PEOPLE, DAVE))
        channel, drafter, n8n = Channel(), Drafter(), N8n()
        approvals = DeployApprovals(
            timed, channel, people, "https://portal.example", TEAM_TIME_ZONE
        )
        places = FakePlaces()
        drafted = DraftedWorkflows(
            timed,
            drafter,
            approvals,
            Facts(),
            n8n,
            "https://portal.example",
            TEAM_TIME_ZONE.key,
            Channels(),
            places=places,
        )
        approvals.serve(drafted)
        deploys, trials, control = deploys_for(timed, approvals, drafted, people)
        log = ActivityLog(timed)
        layouts = FixLayouts(Facts(), n8n, "https://portal.example", TEAM_TIME_ZONE.key)
        runtime, records, models, tries = Runtime(), Records(), Models(), Tries(db=timed)
        settings = FixSettings(on=True, signing_key=KEY, platform_url="http://platform-api:8000")
        fixes = Fixes(
            timed,
            log,
            records,
            drafted,
            approvals,
            runtime,
            models,
            deploys,
            settings,
        )
        drafted.serve_side(fixes)
        BesideDeploys(timed, fixes, tries, deploys)
        app = create_app(LOCAL_ENV)
        app.state.people = people
        app.state.drafted = drafted
        app.state.fixes = fixes
        app.state.activity_log = log
        app.state.fix_parts = FixParts(layouts, None, None, fixes, fixes)
        app.state.approval_control = control
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            lab = Lab(
                timed,
                drafted,
                approvals,
                drafter,
                n8n,
                channel,
                client,
                deploys=deploys,
                trials=trials,
                control=control,
            )
            yield FixLab(
                lab,
                timed,
                clock,
                log,
                fixes,
                runtime,
                records,
                models,
                tries,
                settings,
                deploys,
                places,
            )
    finally:
        await timed.close()


# The start


async def test_platform_api_writes_the_start_with_who_asked_from_the_session(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    answer = await fix_lab.call(
        "alice", "POST", f"/api/v1/runs/{RUN}/fixes", {"asked_by": "mallory"}
    )
    assert answer.status_code == 202, answer.text
    fix_id = answer.json()["fix_id"]

    [start] = await fix_lab.fix_events()
    assert start.kind == "fix_started"
    assert (start.data.fix_id, start.data.asked_by, start.data.asked_by_name) == (
        fix_id,
        "alice",
        "Alice",
    )
    [asked] = fix_lab.runtime.started
    assert (asked.request.fix_id, asked.request.asked_by, asked.run_id) == (fix_id, "alice", RUN)
    assert asked.request.ends_by == start.data.ends_by
    assert asked.request.stopped_at == [PROPOSE]
    assert [b.name for b in asked.request.version.blocks] == [
        b.name for b in release_check().blocks
    ]
    assert asked.token == fix_token(KEY, RUN, fix_id, start.data.ends_by)
    assert fix_token_ok(KEY, RUN, fix_id, asked.token, datetime.now(UTC))
    assert asked.platform_url == "http://platform-api:8000"
    assert answer.json()["state"] == "drafting"


async def test_no_token_is_minted_when_the_log_refuses_the_start(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    elsewhere = FixStartedData(
        fix_id="fix_01ELSE",
        asked_by=UserId("carol"),
        asked_by_name="Carol",
        ends_by=fix_lab.clock.now + timedelta(minutes=10),
    )
    assert await fix_lab.log.note_fix(RUN, elsewhere) is None
    refused = await fix_lab.ask(status=409)
    assert refused["detail"] == "A fix for this workflow is already under way."
    assert fix_lab.runtime.started == []


async def test_one_fix_at_a_time_for_a_workflow_and_none_once_the_run_goes_on(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    first = await fix_lab.ask()
    second = await fix_lab.ask(user="carol", status=409)
    assert second["detail"] == "A fix for this workflow is already under way."
    assert [a.request.fix_id for a in fix_lab.runtime.started] == [first["fix_id"]]

    async with fix_lab.db.transaction("monitoring") as uow:
        retried = RunRetriedData(leg="work", attempt=2)
        await fix_lab.log.append(
            uow, RUN, [PendingEvent(PLATFORM, "run_retried", "Retried.", retried)]
        )
    fix_lab.clock.later(minutes=21)
    refused = await fix_lab.ask(status=409)
    assert refused["detail"] == "This run isn’t stopped, so there’s nothing to fix."
    assert len(fix_lab.runtime.started) == 1
    starts = [e for e in await fix_lab.fix_events() if e.kind == "fix_started"]
    assert len(starts) == 1


async def test_only_an_operator_asks_for_a_fix_and_only_while_fix_it_for_me_is_on(
    fix_lab: FixLab,
):
    await fix_lab.set_up_and_stop()
    refused = await fix_lab.ask(user="bob", status=403)
    assert refused["detail"] == "Only an Operator can ask for a fix. Ask an Operator on the team."
    fix_lab.fixes.settings = FixSettings(on=False, signing_key=KEY, platform_url="http://x")
    off = await fix_lab.ask(status=409)
    assert off["detail"] == "Fix it for me isn’t turned on here."
    fix_lab.fixes.settings = fix_lab.settings
    fix_lab.models.access_now = None
    no_model = await fix_lab.ask(status=409)
    assert no_model["detail"] == "Fix it for me needs an AI model, and none is connected yet."
    assert fix_lab.runtime.started == []
    assert await fix_lab.fix_events() == []


async def test_a_runtime_that_doesn_t_take_the_fix_hands_it_back_at_once(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    fix_lab.runtime.answer = AgentUnavailable("down")
    view = await fix_lab.ask()
    assert view["state"] == "handed_back"
    assert [e.kind for e in await fix_lab.fix_events()] == ["fix_started", "fix_handed_back"]


# The store of the fixed version


async def test_a_fix_is_stored_once_under_its_fix_id(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.ask()
    await fix_lab.proven()
    first = await fix_lab.store()
    again = await fix_lab.store()
    assert first.status_code == again.status_code == 200, first.text
    assert first.json() == again.json()
    assert first.json()["version"] == 2
    assert (await fix_lab.view(view["fix_id"]))["state"] == "drafting"


async def test_a_fix_is_stored_only_once_its_simulations_here_all_passed(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    await fix_lab.ask()
    unproven = await fix_lab.store()
    assert unproven.status_code == 409
    fix_id = fix_lab.runtime.started[-1].request.fix_id
    failed = {**ALL_PASSED, "happy_path": {**ALL_PASSED["happy_path"], "verdict": "failed"}}
    await fix_lab.fixes.simulated_on(fix_id, fixed(fix_lab.stopped()), failed)
    assert (await fix_lab.store()).status_code == 409


async def test_a_fix_never_changes_a_setting(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    await fix_lab.ask()
    plan = fixed(fix_lab.stopped())
    settings = [
        s.model_copy(update={"value": "langchain-ai/langgraph-py"}) if s.id == "repository" else s
        for s in plan.settings
    ]
    widened = plan.model_copy(update={"settings": settings})
    await fix_lab.proven(widened)
    refused = await fix_lab.store(widened)
    assert (refused.status_code, refused.json()["detail"]) == (422, "A fix can’t change a setting.")


async def test_a_store_that_comes_back_after_the_deadline_stores_nothing(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.ask()
    await fix_lab.proven()
    fix_lab.clock.later(minutes=20, seconds=1)
    late = await fix_lab.store()
    assert late.status_code == 409
    assert (await fix_lab.view(view["fix_id"]))["state"] == "handed_back"


async def test_a_stored_fix_never_proposed_never_waits_for_a_yes_and_is_dropped_on_the_next_start(
    fix_lab: FixLab,
):
    await fix_lab.set_up_and_stop()
    first = await fix_lab.ask()
    await fix_lab.proven()
    stored = await fix_lab.store()
    assert stored.status_code == 200
    fix_lab.clock.later(minutes=21)

    assert await fix_lab.lab.approvals.latest(first["fix_id"]) is None
    late = await fix_lab.propose(**stored.json(), fix_id=first["fix_id"])
    assert late.json() == {"refused": "ended"}
    assert await fix_lab.lab.approvals.latest(first["fix_id"]) is None

    second = await fix_lab.ask()
    assert second["fix_id"] != first["fix_id"]
    dropped = await fix_lab.view(first["fix_id"])
    assert (dropped["state"], dropped["said"]) == ("dropped", NEVER_PROPOSED)


# The proposal and Deploy to live


async def test_a_proposal_makes_the_fix_ready_and_deploy_to_live_asks_for_its_approval(
    fix_lab: FixLab,
):
    await fix_lab.set_up_and_stop()
    ready = await fix_lab.handed_in()
    assert (ready["state"], ready["said"], ready["approval_id"]) == ("ready", READY, None)
    assert (ready["can_deploy"], ready["why_not_deploy"]) == (True, None)
    assert await fix_lab.lab.approvals.latest(ready["fix_id"]) is None, "no request on its own"

    view = await fix_lab.deploy(ready["fix_id"])
    assert view.status_code == 202, view.text
    assert view.json()["state"] == "waiting"
    state = await fix_lab.lab.approvals.latest(ready["fix_id"])
    assert state is not None
    assert (state.request.revision, state.request.sent_by) == (2, "alice")
    assert state.request.parties == {"alice", "carol"}

    page = await fix_lab.page(view.json()["approval_id"])
    assert page["you_can_decide"] is True
    assert page["digest"] == state.request.digest
    evidence = page["fix"]
    assert evidence["cause"]
    assert evidence["changes"] == [f"Changed “{PROPOSE}”: title changed."]
    assert {s["name"]: s["verdict"] for s in evidence["scenarios"]} == {
        "happy_path": "passed",
        "replay_the_stop": "passed",
    }
    assert {c["check"]: c["passed"] for c in evidence["checks"]} == {
        "inside_the_failed_part": True,
        "every_scenario_passed": True,
        "safety_check": True,
        "settings_unchanged": True,
        "approvers_kept": True,
    }
    assert evidence["approvers"] == []
    assert page["approvers"] == 1, "walk 9, m2: who approves each run shows on a fix's page too"
    assert page["report"]["reworded"] is None


async def test_a_proposal_that_isn_t_the_stored_revision_is_refused(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.ask()
    await fix_lab.proven()
    stored = (await fix_lab.store()).json()
    wrong = await fix_lab.propose(stored["version"], "sha256:" + "0" * 64)
    assert wrong.status_code == 422
    assert [e.kind for e in await fix_lab.fix_events()] == ["fix_started"]
    after = await fix_lab.view(view["fix_id"])
    assert (after["state"], after["can_deploy"]) == ("drafting", False)


def asking(plan: WorkflowPlan, approvers: Any = 2) -> WorkflowPlan:
    """The plan with its Ask an Approver step set to ask this many Approvers, one after the
    other."""
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, "approvers": approvers}})
        if b.type == TYPE_OF["ask"]
        else b
        for b in plan.blocks
    ]
    return plan.model_copy(update={"blocks": blocks})


ASK = "Ask for a yes"
STOPPED_AT_THE_ASK = {**CAUSE, "failed_part": [ASK]}


async def test_a_fix_of_a_workflow_whose_write_waits_for_two_approvers_goes_live_with_one(
    fix_lab: FixLab,
):
    """ADR 0061 amends ADR 0055: a fix goes live through Deploy to live with one Approver, and
    two Approvers apply inside the Ask an Approver step, which the fix keeps."""
    fix_lab.lab.drafter.answers = [drafted(asking(release_check()))]
    await fix_lab.set_up_and_stop()
    ready = await fix_lab.handed_in()
    assert (ready["state"], ready["can_deploy"], ready["why_not_deploy"]) == ("ready", True, None)

    pressed = await fix_lab.deploy(ready["fix_id"])
    assert pressed.status_code == 202, pressed.text
    page = await fix_lab.page(pressed.json()["approval_id"])
    assert page["you_can_decide"] is True
    assert (
        "Waits for two Approvers on each run, one after the other, who decide in the Portal."
        in str(page)
    )
    said = card_lines(page, "changed")
    assert said[0] == "A fix for a run that stopped."
    listed = " ".join(page["compared"]["changes"])
    assert all(changed in listed for changed in page["fix"]["changes"])
    assert line_text(page["card"]["title"]).startswith("Deploy to live: a fix for ")
    assert (await fix_lab.decide(pressed.json()["approval_id"], "bob")).status_code == 201


def without_the_ask(plan: WorkflowPlan) -> WorkflowPlan:
    """The plan with its Ask an Approver step gone, the write wired straight after the ticket."""
    blocks = [b for b in plan.blocks if b.name != ASK]
    wires = [
        w.model_copy(update={"from_block": PROPOSE, "exit": "main", "exit_index": 0})
        if w.from_block == ASK
        else w
        for w in plan.wires
        if w.to_block != ASK
    ]
    return plan.model_copy(update={"blocks": blocks, "wires": wires})


@pytest.mark.parametrize("change", ["lowered", "removed"])
async def test_safety_a_fix_never_lowers_or_removes_an_ask_an_approver_step(
    fix_lab: FixLab, change: str
):
    """The final review of the deploy gate, M1: the drafter set the step to two Approvers, the
    run stopped there, and the fix drafter's model hands back the step with one, or with none.
    The step a person chose stays binding (ADR 0061), so neither is stored."""
    fix_lab.lab.drafter.answers = [drafted(asking(release_check()))]
    fix_lab.records.stopped_at = ASK
    await fix_lab.set_up_and_stop()
    await fix_lab.ask()
    stopped = fix_lab.stopped()
    plan = asking(stopped, 1) if change == "lowered" else without_the_ask(stopped)
    await fix_lab.proven(plan)

    refused = await fix_lab.internal(
        "/revisions", {"version": plan.model_dump(mode="json"), "cause": STOPPED_AT_THE_ASK}
    )

    assert (refused.status_code, refused.json()["detail"]) == (422, SETTING)


async def test_a_fix_that_asks_more_approvers_shows_the_count_on_its_own_row(fix_lab: FixLab):
    """A fix may raise a step's Approver count. The approval page shows it as its own row, never
    as a value among the data the fix changed."""
    fix_lab.records.stopped_at = ASK
    await fix_lab.set_up_and_stop()
    view = await fix_lab.ask()
    raised = asking(fix_lab.stopped(), 2)
    await fix_lab.proven(raised)
    stored = await fix_lab.internal(
        "/revisions", {"version": raised.model_dump(mode="json"), "cause": STOPPED_AT_THE_ASK}
    )
    assert stored.status_code == 200, stored.text
    assert (await fix_lab.propose(**stored.json())).json() == {"refused": None}

    pressed = await fix_lab.deploy(view["fix_id"])
    assert pressed.status_code == 202, pressed.text
    page = await fix_lab.page(pressed.json()["approval_id"])
    evidence = page["fix"]
    assert evidence["approvers"] == [
        {"step": ASK, "before": 1, "after": 2, "above_before": None, "above_after": None}
    ]
    assert page["approvers"] == 2, "who approves each run, as the fixed version asks"
    assert evidence["changes"] == []
    assert {c["check"]: c["passed"] for c in evidence["checks"]}["approvers_kept"] is True


def _with_block(plan: WorkflowPlan, name: str, kind: str, **parameters: Any) -> WorkflowPlan:
    added = PlanBlock(name=name, type=kind, version=1, parameters=parameters)
    return plan.model_copy(update={"blocks": [*plan.blocks, added]})


def test_a_fix_s_change_line_names_the_field_a_set_block_sets_as_a_change_approval_does():
    """Walk 9, M2: the fix approval page printed a Set block's fields as raw JSON under "Field it
    reads". It now says what changed in the words a change approval uses: the block, then the
    field by its name. The value a person typed stays hidden."""

    def edit(value: str) -> WorkflowPlan:
        field = {"id": "f1", "name": "status", "type": "string", "value": value}
        assigned = {"assignments": {"assignments": [field]}}
        return _with_block(release_check(), "Edit Fields", "n8n-nodes-base.set", **assigned)

    said = fixes_module.changes_between(edit("={{ $('No such block').item.json.x }}"), edit("ok"))
    assert said == ["Changed “Edit Fields”: the field “status”."]


def test_safety_a_fix_s_change_line_shows_an_address_by_its_host_only():
    def call(url: str) -> WorkflowPlan:
        return _with_block(release_check(), "Call", "n8n-nodes-base.httpRequest", url=url)

    said = fixes_module.changes_between(
        call("https://a.example.test/hook/secret?token=1"), call("https://b.example.test/v2")
    )
    assert said == [
        "Changed “Call”: the address changed from https://a.example.test to https://b.example.test."
    ]


async def test_deploy_to_live_on_a_fix_waits_until_every_check_passes(fix_lab: FixLab):
    """Checks before deploy, with the draft card's rules and words (DG15): the places the fixed
    version's settings name. The press reads them again."""
    await fix_lab.set_up_and_stop()
    fix_lab.places.places[("repository", REPO)] = None

    ready = await fix_lab.handed_in()

    assert [(c["state"], c["words"], c["setting"]) for c in ready["checks"]] == [
        ("not_found", f"GitHub repository {REPO} not found.", "repository")
    ]
    assert (ready["can_deploy"], ready["why_not_deploy"]) == (False, "Fix 1 check first")
    refused = await fix_lab.deploy(ready["fix_id"])
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")

    fix_lab.places.places[("repository", REPO)] = Named(REPO, REPO)
    again = await fix_lab.view(ready["fix_id"])
    assert ([c["state"] for c in again["checks"]], again["can_deploy"]) == (["passed"], True)
    assert (await fix_lab.deploy(ready["fix_id"])).status_code == 202


async def test_the_person_who_asked_for_the_fix_can_never_approve_it(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed()
    page = await fix_lab.page(view["approval_id"], user="alice")
    assert page["you_can_decide"] is False
    own = await fix_lab.decide(view["approval_id"], "alice")
    assert own.status_code == 403
    assert own.json()["detail"].startswith("You can’t approve it.")


async def test_an_approval_by_a_stranger_is_refused(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed()
    not_an_approver = await fix_lab.decide(view["approval_id"], "carol")
    assert not_an_approver.status_code == 403
    stranger = await fix_lab.decide(view["approval_id"], "mallory")
    assert stranger.status_code in {401, 403}
    assert (await fix_lab.view(view["fix_id"]))["state"] == "waiting"


async def test_a_yes_runs_the_test_run_before_the_fix_goes_live(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    drafting = await fix_lab.ask()
    early = await fix_lab.deploy(drafting["fix_id"])
    assert (early.status_code, early.json()["detail"]) == (409, YES_FIRST)
    await fix_lab.proven()
    stored = await fix_lab.store()
    await fix_lab.propose(**stored.json())
    view = await fix_lab.deploy(drafting["fix_id"])
    approval_id = view.json()["approval_id"]
    await fix_lab.work()
    assert fix_lab.tries.done == [], "nothing is tried before the yes"

    yes = await fix_lab.decide(approval_id, "bob")
    assert yes.status_code == 201, yes.text
    await fix_lab.work()
    testing = await fix_lab.view(drafting["fix_id"])
    assert (testing["state"], testing["said"]) == ("testing", TESTING)
    assert fix_lab.tries.done == ["check"], "nothing turns on before the check passed"
    page = await fix_lab.page(approval_id)
    assert [workflow_digest_of(d) for d in fix_lab.tries.tried] == [page["digest"]]

    fix_lab.trials.answer = Passed()
    await fix_lab.work()
    assert fix_lab.tries.done == ["check", "turned on"]
    assert (await fix_lab.view(drafting["fix_id"]))["state"] == "on"


async def test_a_test_run_that_doesn_t_pass_leaves_the_workflow_as_it_was(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await approved(fix_lab)
    fix_lab.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await fix_lab.work()
    assert fix_lab.tries.done == ["check"]
    after = await fix_lab.view(view["fix_id"])
    assert (after["state"], after["said"], after["can_deploy"]) == (
        "test_failed",
        TEST_FAILED,
        False,
    )


@pytest.mark.parametrize(
    ("outcome", "settled", "words"),
    [(Stop(DEPLOY_TEST_FAILED), "test_failed", TEST_FAILED), (Passed(), "live", ON)],
    ids=["failed", "passed"],
)
async def test_the_approval_page_says_where_the_fix_stands_after_the_yes_as_its_run_does(
    fix_lab: FixLab, outcome: Passed | Stop, settled: str, words: str
):
    """A fix's approval page said "Setting it up in n8n." after the yes, whatever came of it."""
    await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed()
    approval_id, fix_id = view["approval_id"], view["fix_id"]

    async def stands() -> tuple[Any, str]:
        page = await fix_lab.page(approval_id)
        return page["after_yes"], (await fix_lab.view(fix_id))["said"]

    assert (await stands())[0] is None, "nothing to say before the yes"
    await fix_lab.decide(approval_id, "bob")
    await fix_lab.work()
    assert await stands() == ({"state": "testing", "words": TESTING}, TESTING)

    fix_lab.trials.answer = outcome
    await fix_lab.work()
    assert await stands() == ({"state": settled, "words": words}, words)


async def test_a_no_leaves_the_fix_off_and_says_so(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed()
    no = await fix_lab.decide(view["approval_id"], "bob", "decline", reason="Not needed")
    assert no.status_code == 201, no.text
    await fix_lab.work()
    after = await fix_lab.view(view["fix_id"])
    assert (after["state"], after["said"]) == ("declined", DECLINED)
    refused = await fix_lab.deploy(view["fix_id"])
    assert (refused.status_code, refused.json()["detail"]) == (409, DECLINED)
    assert fix_lab.tries.done == []


async def test_a_replayed_approval_is_refused(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    first = await fix_lab.pressed()
    first_page = await fix_lab.page(first["approval_id"])
    no = await fix_lab.decide(first["approval_id"], "bob", "decline", reason="Not needed")
    assert no.status_code == 201
    replayed_no = await fix_lab.decide(first["approval_id"], "bob", "decline", reason="Not needed")
    assert replayed_no.status_code == 200
    first_token = fix_lab.runtime.started[-1].token

    second = await fix_lab.pressed()
    assert second["approval_id"] != first["approval_id"]
    old_yes = await fix_lab.decide(second["approval_id"], "bob", digest="sha256:" + "1" * 64)
    assert old_yes.status_code == 403
    late_yes = await fix_lab.decide(first["approval_id"], "bob", digest=first_page["digest"])
    assert late_yes.status_code == 403
    stolen = await fix_lab.store(token=first_token)
    assert stolen.status_code == 401

    yes = await fix_lab.decide(second["approval_id"], "bob")
    again = await fix_lab.decide(second["approval_id"], "bob")
    assert (yes.status_code, again.status_code) == (201, 200)
    await fix_lab.work()
    pressed_again = await fix_lab.deploy(second["fix_id"])
    assert (pressed_again.status_code, pressed_again.json()["detail"]) == (409, TESTING)
    assert fix_lab.tries.done == ["check"]


async def test_a_new_version_of_the_workflow_drops_a_fix_that_still_waits(fix_lab: FixLab):
    use_case_id = await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed()
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET current_version = 2 WHERE use_case_id = %s",
            (use_case_id,),
        )
    page = await fix_lab.page(view["approval_id"])
    assert (page["you_can_decide"], page["why_not"]) == (False, STALE)
    refused = await fix_lab.decide(view["approval_id"], "bob")
    assert (refused.status_code, refused.json()["detail"]) == (403, STALE)
    after = await fix_lab.view(view["fix_id"])
    assert (after["state"], after["said"]) == ("dropped", STALE)
    deploy = await fix_lab.deploys.of_subject(view["fix_id"])
    assert deploy is not None and deploy.state == "withdrawn"


# The hand-back


@pytest.mark.parametrize("why", ["gave_up", "no_progress", "not_replayed", "no_answer"])
async def test_a_hand_back_about_no_place_asks_for_none(fix_lab: FixLab, why: str):
    """#554: a mistake in a ticket's title asked "Which Jira project should it use?"."""
    fix_lab.records.stopped_at = READ
    await fix_lab.set_up_and_stop()
    fix_id = (await fix_lab.ask())["fix_id"]
    data = {"fix_id": fix_id, "why": why}
    await fix_lab.internal("/events", {"kind": "fix_handed_back", "data": data})
    assert (await fix_lab.view(fix_id))["question"] is None
    answered = await fix_lab.call(
        "carol",
        "POST",
        f"/api/v1/fixes/{fix_id}/answers",
        {"setting": "repository", "typed": "langchain-ai/langgraph-py"},
    )
    assert answered.status_code == 409, "nothing was asked, so no answer is taken"


async def test_a_hand_back_never_offers_only_the_project_in_use(fix_lab: FixLab):
    """#554: the one choice was the project the workflow already used."""
    await fix_lab.set_up_and_stop()
    fix_id = (await fix_lab.ask())["fix_id"]
    await fix_lab.refused(fix_id, elsewhere(fix_lab.stopped(), jira_project="OPS"))
    assert (await fix_lab.view(fix_id))["question"] is None


async def test_a_refused_fix_that_changed_no_place_asks_for_none(fix_lab: FixLab):
    """Review of #554: a refused change to the ticket's words asked which place to use."""
    fix_lab.records.stopped_at = READ
    await fix_lab.set_up_and_stop()
    fix_id = (await fix_lab.ask())["fix_id"]
    await fix_lab.refused(fix_id, fixed(fix_lab.stopped()))
    assert (await fix_lab.view(fix_id))["question"] is None


async def test_a_hand_back_asks_for_the_setting_a_fix_may_not_change(fix_lab: FixLab):
    fix_lab.records.stopped_at = READ
    await fix_lab.set_up_and_stop()
    view = await fix_lab.ask()
    await fix_lab.refused(
        view["fix_id"], elsewhere(fix_lab.stopped(), repository="langchain-ai/other")
    )
    after = await fix_lab.view(view["fix_id"])
    assert (after["state"], after["said"]) == ("handed_back", HANDED_BACK)
    question = after["question"]
    assert (question["setting"], question["words"]) == (
        "repository",
        "Which GitHub repository should it read?",
    )

    answered = await fix_lab.call(
        "carol",
        "POST",
        f"/api/v1/fixes/{view['fix_id']}/answers",
        {"setting": "repository", "typed": "langchain-ai/langgraph-py"},
    )
    assert answered.status_code == 200, answered.text
    assert answered.json()["state"] == "ready"
    assert answered.json()["why_not_deploy"] == "Fix 1 check first", "GitHub has no such repo"
    widened = "langchain-ai/langgraph-py"
    fix_lab.places.places[("repository", widened)] = Named(widened, widened)
    pressed = await fix_lab.deploy(view["fix_id"])
    assert pressed.status_code == 202, pressed.text
    state = await fix_lab.lab.approvals.latest(view["fix_id"])
    assert state is not None
    assert {"alice", "carol"} <= state.request.parties, "who pressed and who answered"
    page = await fix_lab.page(pressed.json()["approval_id"])
    assert page["fix"]["changes"] == [
        f"Changed “{READ}”: place from “langchain-ai/langgraph” to “langchain-ai/langgraph-py”."
    ]
    assert page["compared"]["in_use"] == 1
    assert page["compared"]["changes"] == page["fix"]["changes"]

    assert page["fix"]["read_list"] == (
        "Once it is deployed to live, “langchain-ai/langgraph-py” joins the team’s list of "
        "repositories any workflow may read."
    )

    facts = BuilderWorkflowFacts(fix_lab.db, cast(Specs, None), None, ())

    async def readable() -> bool:
        return "langchain-ai/langgraph-py" in {o.id for o in await facts.places(GITHUB_RELEASES)}

    assert not await readable(), "a fix waiting for its yes adds nothing"
    assert (await fix_lab.decide(pressed.json()["approval_id"], "bob")).status_code == 201
    await fix_lab.work()
    assert fix_lab.tries.done == ["check"]
    assert await readable(), "its check may read it"
    fix_lab.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await fix_lab.work()
    assert not await readable(), "a fix whose check failed adds nothing"


async def test_only_the_fix_s_own_start_is_written_by_the_platform(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.ask()
    forged = FixStartedData(
        fix_id=view["fix_id"],
        asked_by=UserId("mallory"),
        asked_by_name="Mallory",
        ends_by=datetime.now(UTC) + timedelta(minutes=5),
    )
    answer = await fix_lab.internal(
        "/events", {"kind": "fix_started", "data": forged.model_dump(mode="json")}
    )
    assert answer.status_code == 422
    assert [e.kind for e in await fix_lab.fix_events()] == ["fix_started"]


# From the security review of the first push


async def bump(fix_lab: FixLab, use_case_id: str) -> None:
    """A person makes a new version of the workflow."""
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET current_version = current_version + 1"
            " WHERE use_case_id = %s",
            (use_case_id,),
        )


async def test_a_version_a_person_made_after_the_proposal_never_lets_the_fix_go_live(
    fix_lab: FixLab,
):
    use_case_id = await fix_lab.set_up_and_stop()
    before = await fix_lab.pressed()
    await bump(fix_lab, use_case_id)
    assert (await fix_lab.decide(before["approval_id"], "bob")).status_code == 403
    await fix_lab.work()
    assert (await fix_lab.deploy(before["fix_id"])).status_code == 409
    assert fix_lab.tries.done == []


async def test_a_version_a_person_made_while_the_fix_is_tried_keeps_it_from_going_live(
    fix_lab: FixLab,
):
    use_case_id = await fix_lab.set_up_and_stop()
    during = await approved(fix_lab)
    await bump(fix_lab, use_case_id)
    fix_lab.trials.answer = Passed()
    await fix_lab.work()
    assert fix_lab.tries.done == ["check"]
    after = await fix_lab.view(during["fix_id"])
    assert (after["state"], after["said"]) == ("dropped", STALE)


async def test_a_fix_that_moves_a_setting_s_place_is_refused(fix_lab: FixLab):
    fix_lab.records.stopped_at = READ
    await fix_lab.set_up_and_stop()
    await fix_lab.ask()
    stopped = fix_lab.stopped()
    moved_blocks = []
    for block in stopped.blocks:
        parameters = dict(block.parameters)
        if block.name == READ:
            parameters["place"] = "langchain-ai/langgraph"
        if block.name == PROPOSE:
            parameters["title"] = "<<repository>>"
        moved_blocks.append(block.model_copy(update={"parameters": parameters}))
    moved = stopped.model_copy(update={"blocks": moved_blocks})
    await fix_lab.proven(moved)
    cause = {**CAUSE, "failed_part": [READ]}
    refused = await fix_lab.internal(
        "/revisions", {"version": moved.model_dump(mode="json"), "cause": cause}
    )
    assert (refused.status_code, refused.json()["detail"]) == (422, SETTING)


# From the review of 4420f1f0


async def events_of(fix_lab: FixLab, kind: str) -> list[Any]:
    return [e for e in await fix_lab.fix_events() if e.kind == kind]


async def approved(fix_lab: FixLab, user: str = "alice") -> dict[str, Any]:
    """A fix `user` deployed to live and Bob said yes to, with its test run under way."""
    view = await fix_lab.pressed(user)
    assert (await fix_lab.decide(view["approval_id"], "bob")).status_code == 201
    await fix_lab.work()
    return view


async def test_the_yes_and_the_turn_on_go_in_the_run_s_log_with_the_approver_and_presser(
    fix_lab: FixLab,
):
    await fix_lab.set_up_and_stop()
    view = await approved(fix_lab, user="carol")
    [decided] = await events_of(fix_lab, "fix_decided")
    data = decided.data
    assert (data.fix_id, data.approval_id, data.verdict, data.by, data.by_name) == (
        view["fix_id"],
        view["approval_id"],
        "approved",
        "bob",
        "Bob",
    )
    assert decided.actor.id == "bob"

    fix_lab.trials.answer = Passed()
    await fix_lab.work()
    [tried] = await events_of(fix_lab, "fix_tried")
    data = tried.data
    assert (data.approval_id, data.approved_by, data.pressed_by, data.result) == (
        view["approval_id"],
        "bob",
        "carol",
        "turned_on",
    )
    assert data.test_run_id == "run_01TEST"


async def fix_record(fix_lab: FixLab, fix_id: str) -> tuple[str | None, datetime | None]:
    async with fix_lab.db.transaction("builder") as uow:
        found = await (
            await uow.conn.execute(
                "SELECT approval_id, approved_at FROM builder.fixes WHERE fix_id = %s", (fix_id,)
            )
        ).fetchone()
    assert found is not None
    return found["approval_id"], found["approved_at"]


async def test_the_fix_s_record_keeps_the_approval_and_when_its_yes_came(fix_lab: FixLab):
    """Walk 9, m6: Bob approved and the fix went live, but builder.fixes kept approval_id and
    approved_at empty. The record now matches the page and the deploy (P3)."""
    await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed()
    assert await fix_record(fix_lab, view["fix_id"]) == (None, None), "no yes yet"
    said_at = fix_lab.clock()
    assert (await fix_lab.decide(view["approval_id"], "bob")).status_code == 201
    fix_lab.trials.answer = Passed()
    await fix_lab.work()
    assert await fix_record(fix_lab, view["fix_id"]) == (view["approval_id"], said_at)
    deploys = await fix_lab.call("alice", "GET", f"/api/v1/fixes/{view['fix_id']}")
    assert deploys.json()["approval_id"] == view["approval_id"]


async def test_a_no_leaves_the_fix_s_record_without_a_yes(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.pressed()
    no = await fix_lab.decide(view["approval_id"], "bob", "decline", reason="Not needed")
    assert no.status_code == 201, no.text
    await fix_lab.work()
    assert await fix_record(fix_lab, view["fix_id"]) == (None, None)


async def test_a_no_and_a_test_run_that_failed_go_in_the_run_s_log(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    first = await fix_lab.pressed()
    no = await fix_lab.decide(first["approval_id"], "bob", "decline", reason="Not needed")
    assert no.status_code == 201
    await fix_lab.work()
    [declined] = await events_of(fix_lab, "fix_decided")
    assert (declined.data.verdict, declined.data.by, declined.data.reason) == (
        "declined",
        "bob",
        "Not needed",
    )

    second = await approved(fix_lab)
    fix_lab.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await fix_lab.work()
    [tried] = await events_of(fix_lab, "fix_tried")
    assert (tried.data.approval_id, tried.data.result) == (second["approval_id"], "test_failed")


async def test_a_paused_workflow_stays_paused_with_the_fix_and_says_so(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await approved(fix_lab)
    fix_lab.tries.paused = True
    fix_lab.trials.answer = Passed()
    await fix_lab.work()
    after = await fix_lab.view(view["fix_id"])
    assert (after["state"], after["said"]) == ("on", ON_PAUSED)
    [tried] = await events_of(fix_lab, "fix_tried")
    assert tried.data.result == "kept_paused"


async def test_a_fix_is_proven_only_once_its_replay_of_the_stop_passed(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await fix_lab.ask()
    plan = fixed(fix_lab.stopped())
    happy = {"happy_path": ALL_PASSED["happy_path"]}
    await fix_lab.fixes.simulated_on(view["fix_id"], plan, happy)
    assert (await fix_lab.store()).status_code == 409
    replay = {**ALL_PASSED["replay_the_stop"], "verdict": "failed", "step": PROPOSE}
    await fix_lab.fixes.simulated_on(view["fix_id"], plan, {"replay_the_stop": replay})
    assert (await fix_lab.store()).status_code == 409
    await fix_lab.proven()
    assert (await fix_lab.store()).status_code == 200


async def test_a_fix_is_proven_only_once_every_case_was_tried_and_the_failed_part_reached(
    fix_lab: FixLab,
):
    """Safety review of 12 Dec 2026, as the team lead chose: every case tried and passed, and a
    case reached each block the fix changed and each block of the failed part. A step outside
    them that no case reached, as the release check's “Nothing to change”, doesn't count."""
    await fix_lab.set_up_and_stop()
    view = await fix_lab.ask()
    plan = fixed(fix_lab.stopped())
    nowhere = {**PASSED, "kind": "happy_path", "ran": [], "not_reached": [PROPOSE, "Tell"]}
    both = {"happy_path": nowhere, "replay_the_stop": nowhere}
    await fix_lab.fixes.simulated_on(view["fix_id"], plan, both)
    assert (await fix_lab.store()).status_code == 409, "no case reached the failed part"
    untried = {**nowhere, "kind": "odd_data", "verdict": "not_tried"}
    reached = {**nowhere, "ran": [PROPOSE]}
    await fix_lab.fixes.simulated_on(
        view["fix_id"], plan, {"happy_path": reached, "odd_data": untried}
    )
    assert (await fix_lab.store()).status_code == 409, "a case wasn't tried"
    elsewhere = {**nowhere, "kind": "odd_data", "not_reached": ["Tell"]}
    await fix_lab.fixes.simulated_on(view["fix_id"], plan, {"odd_data": elsewhere})
    assert (await fix_lab.store()).status_code == 200


def test_a_block_the_fix_changed_counts_as_reached_only_once_a_case_ran_it():
    """Re-review N1: practice never lists a pinned block, or one after a write, as one no case
    reached, so a block the fix changed counts only once a case ran it. The failed part counts
    as reached unless practice listed it as reached by no case."""
    case = {"c": {"verdict": "passed", "ran": ["A"], "not_reached": ["B"]}}
    assert not all_clear(case, changed={"Z"}, part=set())
    assert all_clear(case, changed={"A"}, part=set())
    assert all_clear(case, changed=set(), part={"Z"})
    assert not all_clear(case, changed=set(), part={"B"})


async def test_a_builder_that_breaks_as_it_tries_the_fix_gives_up_and_a_press_tries_again(
    fix_lab: FixLab,
):
    await fix_lab.set_up_and_stop()
    fix_lab.tries.breaks = True
    view = await approved(fix_lab)
    for minutes in range(1, 8):
        await fix_lab.deploys.work_once(fix_lab.clock.now + timedelta(minutes=minutes))
    stuck = await fix_lab.view(view["fix_id"])
    assert (stuck["state"], stuck["said"], stuck["can_deploy"]) == ("testing", NOT_TRIED, True)

    fix_lab.tries.breaks = False
    again = await fix_lab.deploy(view["fix_id"], user="carol")
    assert again.status_code == 202, again.text
    await fix_lab.work()
    assert fix_lab.tries.done == ["check"]
    deploy = await fix_lab.deploys.of_subject(view["fix_id"])
    assert deploy is not None
    assert fix_lab.tries.keys == [f"deploy-test:{deploy.deploy_id}"], "keyed by its deploy"


async def test_a_start_the_platform_couldn_t_keep_is_ended_in_the_log(
    fix_lab: FixLab, monkeypatch: pytest.MonkeyPatch
):
    await fix_lab.set_up_and_stop()

    async def broken(*_: object, **__: object) -> None:
        raise RuntimeError("the database broke")

    monkeypatch.setattr(fixes_module, "_row", broken)
    with pytest.raises(RuntimeError):
        await fix_lab.ask()
    monkeypatch.undo()
    assert [e.kind for e in await fix_lab.fix_events()] == ["fix_started", "fix_handed_back"]
    assert fix_lab.runtime.started == []
    again = await fix_lab.ask()
    assert again["state"] == "drafting"


# Whether a fix can start, read before anyone presses the button


async def test_the_offer_says_a_fix_can_start_and_writes_nothing(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (True, None)
    assert await fix_lab.fix_events() == []
    assert fix_lab.runtime.started == []


async def test_the_offer_says_why_not_in_the_words_the_start_would_refuse_with(fix_lab: FixLab):
    use_case_id = await fix_lab.set_up_and_stop()
    fix_lab.fixes.settings = FixSettings(on=False, signing_key=KEY, platform_url="http://x")
    assert (await fix_lab.fixes.offer(RUN)).why_not == "Fix it for me isn’t turned on here."
    fix_lab.models.access_now = None
    assert (await fix_lab.fixes.offer(RUN)).why_not == "Fix it for me isn’t turned on here.", (
        "connecting a model wouldn't change it, so it isn't asked for"
    )
    fix_lab.fixes.settings = fix_lab.settings
    assert (await fix_lab.fixes.offer(RUN)).why_not == (
        "Fix it for me needs an AI model, and none is connected yet."
    )
    fix_lab.models.access_now = Models().access_now
    await fix_lab.ask()
    busy = await fix_lab.fixes.offer(RUN)
    assert (busy.can, busy.why_not) == (False, "A fix for this workflow is already under way.")
    await bump(fix_lab, use_case_id)
    newer = await fix_lab.fixes.offer(RUN)
    assert newer.can is False
    assert newer.why_not is not None and "newer version" in newer.why_not


async def test_a_run_stopped_by_the_safety_check_of_its_version_names_the_step_that_works(
    fix_lab: FixLab,
):
    """Walk 8, S2b-03: the cause of a version that failed the check is in the workflow, so "the
    cause isn't in the workflow's own settings or wiring" was untrue. A fix can't help, and the
    sandbox copy can."""
    stop = RunFailedData.model_validate(
        {
            "stage": "pending",
            "reason": "SafetyDenied",
            "retryable": False,
            "message": "This version failed the check.",
        }
    )
    await fix_lab.set_up_and_stop(failed=stop)
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not, offer.instead) == (False, FAILED_THE_CHECK, "change")
    assert "Open in n8n" in FAILED_THE_CHECK and "isn’t in the workflow" not in FAILED_THE_CHECK


@pytest.mark.parametrize(
    ("reason", "message", "retryable"),
    [
        ("AgentError", "JiraNotConnected: Jira is not connected.", False),
        ("AgentError", "JiraRefused: Jira refused the key.", False),
        ("AgentError", "UnknownError: something else.", False),
        ("DispatchFailed", "n8n was unreachable.", False),
        ("UnboundIntent", "No binding.", False),
        ("OutOfOrderStep", "Out of order.", False),
        ("StoppedByUpdate", "Updated.", False),
        ("SafetyDenied", "Denied.", False),
        ("WriteFailed", "Jira said no.", False),
        ("TimedOut", "Waited too long.", True),
        ("WorkflowNodeError", "GitHub had a problem three times in a row.", True),
        ("WorkflowNodeError", "“Propose a ticket” failed in n8n: m.", False),
    ],
)
async def test_a_stop_outside_the_workflow_is_offered_no_fix_and_a_start_is_refused(
    fix_lab: FixLab, reason: str, message: str, retryable: bool
):
    """ADR 0055, section 1: only a stop whose cause is inside the workflow gets a fix. It is an
    allow-list: a key, n8n, the platform's own code, an outage and a write that failed get none."""
    stop = RunFailedData.model_validate(
        {"stage": "working", "reason": reason, "retryable": retryable, "message": message}
    )
    await fix_lab.set_up_and_stop(failed=stop)
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (False, NOT_IN_THE_WORKFLOW)
    refused = await fix_lab.ask(status=409)
    assert refused["detail"] == NOT_IN_THE_WORKFLOW
    assert fix_lab.runtime.started == []
    assert await fix_lab.fix_events() == []
    # Where it is off, a stop it couldn't fix anyway is told why, not that it's off.
    fix_lab.fixes.settings = FixSettings(on=False, signing_key=KEY, platform_url="http://x")
    assert (await fix_lab.fixes.offer(RUN)).why_not == NOT_IN_THE_WORKFLOW


@pytest.mark.parametrize(
    "message",
    [
        "Jira project MOCK now needs Component/s on new tickets.",
        "Jira refused the key. An Admin checks it on Settings, Systems.",
        "Jira didn’t answer, so nothing ran.",
    ],
)
async def test_a_live_check_stop_is_offered_no_fix_since_no_step_ran(fix_lab: FixLab, message: str):
    """ADR 0067, section 8: Fix it for me needs a block that failed, and the live check stopped
    the run before any block ran."""
    stop = RunFailedData.model_validate(
        {
            "stage": "working",
            "reason": "LiveCheck",
            "retryable": True,
            "message": message,
            "block": "Record the run",
        }
    )
    await fix_lab.set_up_and_stop(failed=stop)
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not, offer.instead) == (False, STOPPED_BEFORE_ANY_STEP, None)
    refused = await fix_lab.ask(status=409)
    assert refused["detail"] == STOPPED_BEFORE_ANY_STEP
    assert fix_lab.runtime.started == []


async def test_a_refused_fix_keeps_the_draft_its_cause_and_why_and_says_one_reason(
    fix_lab: FixLab,
):
    """Walk 11, major 1: the fix kept no plan, cause or reason for a refusal, and its page and its
    run's history gave two reasons. It keeps the draft code refused, the cause it was asked to
    fix and why (P3), never as a version, and its view says the reason its hand-back says."""
    await fix_lab.set_up_and_stop()
    fix_id = (await fix_lab.ask())["fix_id"]
    refused = fixed(fix_lab.stopped())
    body = {
        "version": refused.model_dump(mode="json"),
        "cause": CAUSE,
        "widened_by": "adds_a_write",
    }
    kept = await fix_lab.internal("/refusals", body)
    assert kept.status_code == 204, kept.text
    data = {"fix_id": fix_id, "why": "widened", "widened_by": "adds_a_write"}
    noted = await fix_lab.internal("/events", {"kind": "fix_handed_back", "data": data})
    assert noted.json() == {"refused": None}, noted.text
    async with fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT refused_plan, refused_by, refused_cause, cause, handed_back_why, plan,"
                " stored_at FROM builder.fixes WHERE fix_id = %s",
                (fix_id,),
            )
        ).fetchone()
    assert row is not None
    assert WorkflowPlan.model_validate(row["refused_plan"]) == refused
    assert (row["refused_by"], row["handed_back_why"]) == ("adds_a_write", "widened")
    assert {k: row["refused_cause"][k] for k in CAUSE} == CAUSE
    assert (row["cause"], row["plan"], row["stored_at"]) == (None, None, None)
    shown = await fix_lab.view(fix_id)
    [back] = [e for e in await fix_lab.fix_events() if e.kind == "fix_handed_back"]
    assert shown["state"] == "handed_back"
    assert shown["why_handed_back"] == handed_back_words("widened", "adds_a_write")
    assert back.summary == f"I couldn’t fix this. {shown['why_handed_back']} Nothing changed."


async def test_an_answered_hand_back_shows_the_platform_s_own_cause_not_the_refused_one(
    fix_lab: FixLab,
):
    """W13a review, major 2: the refused draft's cause went into the column the approval page
    reads, unchecked against where the run stopped. A person then answered the hand-back, and the
    Approver read the runtime's cause words and failed part, not the platform's own."""
    fix_lab.records.stopped_at = READ
    await fix_lab.set_up_and_stop()
    [stopped] = [e.data for e in await fix_lab.log.read_after(RUN, 0) if e.kind == "run_failed"]
    assert isinstance(stopped, RunFailedData)
    fix_id = (await fix_lab.ask())["fix_id"]
    await fix_lab.refused(fix_id, elsewhere(fix_lab.stopped(), repository="langchain-ai/other"))
    answered = await fix_lab.call(
        "carol",
        "POST",
        f"/api/v1/fixes/{fix_id}/answers",
        {"setting": "repository", "typed": REPO},
    )
    assert answered.status_code == 200, answered.text
    fix_lab.places.places[("repository", REPO)] = Named(REPO, REPO)
    pressed = await fix_lab.deploy(fix_id)
    assert pressed.status_code == 202, pressed.text
    page = await fix_lab.page(pressed.json()["approval_id"])
    assert page["fix"]["cause"] == explain_failure(stopped).likely_cause
    assert page["fix"]["failed_part"] == [READ]
    answer = "Carol answered the question, and the platform made the change from the answer."
    assert answer in card_lines(page, "asked_by")


async def test_a_draft_is_kept_as_refused_only_while_nothing_was_stored(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    await fix_lab.ask()
    await fix_lab.proven()
    assert (await fix_lab.store()).status_code == 200
    body = {
        "version": fixed(fix_lab.stopped()).model_dump(mode="json"),
        "cause": CAUSE,
        "widened_by": "adds_a_write",
    }
    assert (await fix_lab.internal("/refusals", body)).status_code == 409


async def kept_refusal(fix_lab: FixLab, fix_id: str) -> tuple[Any, ...]:
    async with fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT refused_plan, refused_by, refused_cause FROM builder.fixes"
                " WHERE fix_id = %s",
                (fix_id,),
            )
        ).fetchone()
    assert row is not None
    return row["refused_plan"], row["refused_by"], row["refused_cause"]


@pytest.mark.parametrize("ended", ["handed_back", "dropped"])
async def test_a_refused_draft_is_kept_once_and_only_while_the_fix_is_drafting(
    fix_lab: FixLab, ended: str
):
    """W13a review, minor 4: a second post, or one after the hand-back or a drop, overwrote the
    refused draft and how it widened, so the fix's reason could differ from the log's. The first
    is kept, and a post once the fix ended is refused."""
    await fix_lab.set_up_and_stop()
    fix_id = (await fix_lab.ask())["fix_id"]
    first = {
        "version": fixed(fix_lab.stopped()).model_dump(mode="json"),
        "cause": CAUSE,
        "widened_by": "adds_a_write",
    }
    other = {
        "version": fix_lab.stopped().model_dump(mode="json"),
        "cause": None,
        "widened_by": "adds_a_key",
    }
    assert (await fix_lab.internal("/refusals", first)).status_code == 204
    kept = await kept_refusal(fix_lab, fix_id)
    assert (await fix_lab.internal("/refusals", other)).status_code == 204
    assert await kept_refusal(fix_lab, fix_id) == kept, "the first is kept"
    if ended == "handed_back":
        data = {"fix_id": fix_id, "why": "widened", "widened_by": "adds_a_write"}
        noted = await fix_lab.internal("/events", {"kind": "fix_handed_back", "data": data})
        assert noted.json() == {"refused": None}, noted.text
    else:
        async with fix_lab.db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.fixes SET dropped_at = %s, dropped_why = 'stale' WHERE fix_id = %s",
                (uow.now, fix_id),
            )
    assert (await fix_lab.internal("/refusals", other)).status_code == 409
    assert await kept_refusal(fix_lab, fix_id) == kept


async def test_a_refused_draft_is_kept_with_each_key_kept_out(fix_lab: FixLab):
    """W13a review, minor 5: a draft refused as adding a key is the one that may hold a key, and
    it was kept as the runtime sent it. It is kept with each key kept out, as a fix's plan is."""
    await fix_lab.set_up_and_stop()
    fix_id = (await fix_lab.ask())["fix_id"]
    key = "sk-ant-api03-" + "x" * 24
    stopped = fix_lab.stopped()
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, "authorization": f"Bearer {key}"}})
        if b.name == PROPOSE
        else b
        for b in stopped.blocks
    ]
    refused = stopped.model_copy(update={"blocks": blocks})
    body = {"version": refused.model_dump(mode="json"), "cause": CAUSE, "widened_by": "adds_a_key"}
    assert (await fix_lab.internal("/refusals", body)).status_code == 204
    plan, by, _ = await kept_refusal(fix_lab, fix_id)
    assert by == "adds_a_key"
    assert key not in json.dumps(plan)
    [kept] = [b for b in WorkflowPlan.model_validate(plan).blocks if b.name == PROPOSE]
    assert kept.parameters["authorization"] == KEPT


async def test_a_hand_back_with_no_reason_kept_reads_as_the_run_s_history_says(fix_lab: FixLab):
    """A fix handed back before its reason was kept, as walk 11's was, or only by its deadline,
    says nothing of its own, so the page reads the run's history."""
    await fix_lab.set_up_and_stop()
    fix_id = (await fix_lab.ask())["fix_id"]
    assert (await fix_lab.view(fix_id))["why_handed_back"] is None
    fix_lab.clock.later(seconds=FIX_TIME_LIMIT.total_seconds())
    shown = await fix_lab.view(fix_id)
    assert (shown["state"], shown["why_handed_back"]) == ("handed_back", None)


async def test_a_test_run_of_a_version_not_live_yet_offers_the_sandbox_step_not_a_fix(
    fix_lab: FixLab,
):
    """Walk 11, major 1: a change's test run stopped, and Fix it for me started from version 1,
    the version in use, which never ran it. The test run tried the change, a version beside the
    one in use, so a fix of the version in use can't help."""
    await fix_lab.set_up_and_stop(ran=TRIED_DRAFT)
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not, offer.instead) == (False, NOT_LIVE_YET, "change")
    assert (await fix_lab.ask(status=409))["detail"] == NOT_LIVE_YET
    assert fix_lab.runtime.started == []
    assert await fix_lab.fix_events() == []


async def test_a_plain_test_run_of_the_draft_a_failed_fix_left_offers_the_sandbox_step(
    fix_lab: FixLab,
):
    """W13a review, major 1: a fix's test run failed, so its version stayed n8n's draft. A plain
    Do a test run then ran that draft, though it named the version in use and nothing marked it
    as beside, and Fix it for me drafted from the version in use, with a failure from another
    document. A fix starts only from a run whose execution ran the version it names."""
    use_case_id = await fix_lab.set_up_and_stop()
    first = await approved(fix_lab)
    fix_lab.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await fix_lab.work()
    assert (await fix_lab.view(first["fix_id"]))["state"] == "test_failed"

    await fix_lab.stop(use_case_id, run=LATER_RUN, ran=TRIED_DRAFT)
    offer = await fix_lab.fixes.offer(LATER_RUN)
    assert (offer.can, offer.why_not, offer.instead) == (False, NOT_LIVE_YET, "change")
    asked = await fix_lab.call("alice", "POST", f"/api/v1/runs/{LATER_RUN}/fixes", {})
    assert (asked.status_code, asked.json()["detail"]) == (409, NOT_LIVE_YET)
    assert len(fix_lab.runtime.started) == 1, "only the first fix started"


@pytest.mark.parametrize("unread", ["execution", "version"])
async def test_a_run_whose_n8n_version_can_t_be_read_offers_no_fix(fix_lab: FixLab, unread: str):
    """Code can't tell the run ran the version it names, so a fix of that version may not help."""
    use_case_id = await fix_lab.set_up_and_stop()
    if unread == "execution":
        fix_lab.records.version_id = None
    else:
        async with fix_lab.db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.use_case_versions SET n8n_version_id = NULL WHERE use_case_id = %s",
                (use_case_id,),
            )
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (False, VERSION_UNKNOWN), "never says check of a live run"
    assert (await fix_lab.ask(status=409))["detail"] == VERSION_UNKNOWN
    assert fix_lab.runtime.started == []


async def test_a_stop_on_a_block_s_own_error_is_offered_a_fix_though_it_can_be_retried(
    fix_lab: FixLab,
):
    """Walk 7, blocker: every block failure can be retried, and Fix it for me was refused for
    each one. The offer reads n8n's account of what failed, never whether a retry may go."""
    await fix_lab.set_up_and_stop()
    [stopped] = [e.data for e in await fix_lab.log.read_after(RUN, 0) if e.kind == "run_failed"]
    assert isinstance(stopped, RunFailedData) and stopped.retryable
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (True, None)
    await fix_lab.ask()
    assert len(fix_lab.runtime.started) == 1


@pytest.mark.parametrize("case", ["code-typeerror", "code-bad-return"])
async def test_a_stop_in_a_block_s_own_code_offers_the_sandbox_step_not_a_fix(
    fix_lab: FixLab, case: str
):
    """W9d: a fix never changes code, a query or a command (the runtime's scope check), so Fix it
    for me would only hand back. The run offers the step that works instead, with words that say
    a fix can't change code. A retry stays as the stop allows it. A Code block that returns the
    wrong shape is an error in its own code too, though n8n gives the error no name."""
    given = spike_cases()[case]
    await fix_lab.set_up_and_stop(failed=await stop_of(record_of(given["block"], given["error"])))
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not, offer.instead) == (False, CODE_IS_ITS_OWN, "change")
    assert (await fix_lab.ask(status=409))["detail"] == CODE_IS_ITS_OWN
    assert fix_lab.runtime.started == []
    assert await fix_lab.fix_events() == []


async def test_a_stop_in_a_setting_of_a_kind_of_block_a_fix_can_t_change_offers_the_sandbox_step(
    fix_lab: FixLab,
):
    """A fix changes only the settings the runtime lets it change for the block's type
    (fixing/scope.py MAY_CHANGE). An Ask an Approver step's settings are a person's choice, so a
    stop on an expression in one gets the sandbox step."""
    fix_lab.records.stopped_at = ASK
    await fix_lab.set_up_and_stop(
        failed=await expression_stop({"name": ASK, "type": TYPE_OF["ask"]})
    )
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not, offer.instead) == (False, NOT_ITS_KIND, "change")
    assert (await fix_lab.ask(status=409))["detail"] == NOT_ITS_KIND
    assert fix_lab.runtime.started == []


async def test_a_stop_a_fix_can_change_has_no_other_step(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    fix_lab.models.access_now = None
    no_model = await fix_lab.fixes.offer(RUN)
    assert (no_model.can, no_model.instead) == (False, None)
    fix_lab.models.access_now = Models().access_now
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.instead) == (True, None)


def test_the_kinds_of_block_a_fix_may_change_are_the_runtime_s_own():
    """One list, the runtime's scope check, written to contracts/fixtures/agent/fix-scope.json."""
    scope = json.loads((FIXTURES / "agent" / "fix-scope.json").read_text())
    assert set(scope["may_change"]) == FIXABLE_KINDS


async def test_the_approval_page_s_cause_says_where_n8n_stopped_the_run_as_the_run_does(
    fix_lab: FixLab,
):
    """W9a, open point 2: the stop a fix carries had no block and no account of n8n's error, so
    with no confirmed cause the approval page said "A workflow node could not reach the
    platform", untrue for a block that stopped on its own setting. The stop now carries both, and
    the page says what the run's Details say."""
    await fix_lab.set_up_and_stop()
    [stopped] = [e.data for e in await fix_lab.log.read_after(RUN, 0) if e.kind == "run_failed"]
    assert isinstance(stopped, RunFailedData)
    view = await fix_lab.ask()
    stop = fix_lab.runtime.started[-1].request.stop
    assert (stop.block, stop.own_error) == (PROPOSE, "setting")
    await fix_lab.proven()
    assert (await fix_lab.store()).status_code == 200
    async with fix_lab.db.transaction("builder") as uow:
        # A fix a person made in the sandbox has no cause the Fix drafter confirmed.
        await uow.conn.execute(
            "UPDATE builder.fixes SET cause = NULL WHERE fix_id = %s", (view["fix_id"],)
        )
    proposed = await fix_lab.propose(**(await fix_lab.store()).json())
    assert proposed.json() == {"refused": None}, proposed.text
    pressed = await fix_lab.deploy(view["fix_id"])
    assert pressed.status_code == 202, pressed.text
    cause = (await fix_lab.page(pressed.json()["approval_id"]))["fix"]["cause"]
    assert (
        cause == f"n8n stopped the run at “{PROPOSE}”, on an error in one of the block’s settings."
    )
    assert cause == explain_failure(stopped).likely_cause


async def test_the_approval_page_carries_n8n_s_words_for_the_stop_as_the_run_s_details_do(
    fix_lab: FixLab,
):
    """Walk 9, M2: a cause of no known kind read "The Edit Fields block stopped on an error.",
    without n8n's "Referenced node doesn't exist", which the run's Details show as the failure
    text. The page carries the stop's own message, the one the run's Details read."""
    await fix_lab.set_up_and_stop()
    [stopped] = [e.data for e in await fix_lab.log.read_after(RUN, 0) if e.kind == "run_failed"]
    assert isinstance(stopped, RunFailedData)
    pressed = await fix_lab.pressed()
    evidence = (await fix_lab.page(pressed["approval_id"]))["fix"]
    assert evidence["failure_text"] == stopped.message
    assert "failed in n8n" in evidence["failure_text"]


async def test_the_offer_says_why_when_the_version_isn_t_one_the_platform_holds(fix_lab: FixLab):
    use_case_id = await fix_lab.set_up_and_stop()
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = document || '{\"edited\": true}'"
            " WHERE use_case_id = %s",
            (use_case_id,),
        )
    edited = await fix_lab.fixes.offer(RUN)
    assert (edited.can, edited.why_not) == (
        False,
        "Fix it for me works only on a version the platform made or approved, and this run’s "
        "version wasn’t.",
    )


async def test_an_offer_that_breaks_says_it_can_t_tell_and_never_raises(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()

    async def broken(_: Any) -> Any:
        raise RuntimeError("the log is down")

    fix_lab.fixes._log.read_after = broken  # type: ignore[method-assign]
    offer = await fix_lab.fixes.offer(RUN)
    assert offer.can is False
    assert offer.why_not == "The platform couldn’t tell whether a fix can start. Try again soon."


async def test_the_offer_doesn_t_open_the_saved_model_key_on_every_read(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    opened = fix_lab.models.opened
    for _ in range(5):
        assert (await fix_lab.fixes.offer(RUN)).can is True
    assert fix_lab.models.opened - opened <= 1
    fix_lab.clock.later(minutes=1)
    assert (await fix_lab.fixes.offer(RUN)).can is True
    assert fix_lab.models.opened - opened <= 2


async def test_a_fix_that_waits_for_a_yes_is_in_the_approver_s_needs_you_and_not_the_asker_s(
    fix_lab: FixLab,
):
    """Home lists a set-up approval for each Approver who may decide it, so a fix waiting for a
    yes is a row in Bob's Needs you, named as a fix, and none in Alice's."""
    from tests.support import ALICE, BOB

    await fix_lab.set_up_and_stop()
    await fix_lab.pressed()
    waiting = await fix_lab.lab.approvals.waiting_for(BOB)
    assert [state.request.name for state in waiting] == ["a fix for Release check"]
    assert await fix_lab.lab.approvals.waiting_for(ALICE) == []


async def test_the_offer_says_so_when_the_run_isn_t_stopped(fix_lab: FixLab):
    assert (await fix_lab.fixes.offer(RUN)).can is False


def workflow_digest_of(document: dict[str, Any]) -> str:
    from platform_api.orchestration import workflow_digest

    return workflow_digest(document)


async def test_deploy_to_live_on_a_fix_waits_while_a_write_doesn_t_fit(fix_lab: FixLab):
    """ADR 0067, section 7: the fixed version's write gets a line, asked before the press takes
    the fix's lock or a connection (#495)."""
    await fix_lab.set_up_and_stop()
    ready = await fix_lab.handed_in()
    asked = unfit(fix_lab.places)

    with tracked():
        shown = await fix_lab.view(ready["fix_id"])
        refused = await fix_lab.deploy(ready["fix_id"])

    assert (shown["checks"][-1]["state"], shown["checks"][-1]["words"]) == (
        "doesnt_fit",
        UNFIT.words,
    )
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, "Fix 1 check first")
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")
    assert asked.asked


async def test_a_press_with_approval_off_while_a_fix_waits_runs_its_write_lines(fix_lab: FixLab):
    """A press that replaces the Approver's yes runs the checks a first press runs, so a field
    that became required while the request waited keeps it waiting."""

    await fix_lab.set_up_and_stop()
    fitting(fix_lab.places)
    waiting = await fix_lab.pressed()
    asked = unfit(fix_lab.places)
    assert fix_lab.lab.control is not None
    await approval_off(fix_lab.lab.control)

    with tracked():
        shown = await fix_lab.view(waiting["fix_id"])
        refused = await fix_lab.deploy(waiting["fix_id"])

    assert (shown["checks"][-1]["state"], shown["checks"][-1]["words"]) == (
        "doesnt_fit",
        UNFIT.words,
    )
    assert (shown["state"], shown["can_deploy"], shown["why_not_deploy"]) == (
        "waiting",
        False,
        "Fix 1 check first",
    )
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")
    deploy = await fix_lab.deploys.of_subject(waiting["fix_id"])
    assert deploy is not None and deploy.state == "waiting", "the request stays"
    assert asked.asked


# What its practice runs replay (ADR 0072)


@pytest.mark.anyio
async def test_each_practice_run_of_a_fix_replays_the_same_reads_though_n8n_deletes_them(
    fix_lab: FixLab,
) -> None:
    """The stopped version fails on real data. A draft tried on made-up data after it could pass
    without fixing anything."""
    await fix_lab.set_up_and_stop()
    view = await fix_lab.ask()
    n8n = RunReads(made_up_like(RecordedSamples().record("read.release", [], "real_run")))
    stopped = StoppedReads(fix_lab.db, n8n)
    first = await stopped.of_fix(view["fix_id"])
    n8n.held = ()
    assert first and await stopped.of_fix(view["fix_id"]) == first
    assert n8n.asked == [RUN], "the run the fix is for, asked once"
    assert await StoppedReads(fix_lab.db, n8n).of_fix("fix_01NOBODY") == ()


FIELD_GONE = RunFailedData(
    reason="WorkflowNodeError",
    message=missing_field_words(PROPOSE, "tag_name", "Read new releases"),
    retryable=False,
    stage="working",
    block=PROPOSE,
)


@pytest.mark.anyio
async def test_a_step_that_names_a_field_its_data_lacks_is_offered_a_fix_with_the_fields_it_has(
    fix_lab: FixLab, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The coordinator gets the fields' names, never a value (ADR 0064, amended 16 Dec 2026)."""
    release = {"name": "9.8.7", "published_at": "2026-10-28", "by": "Priya"}
    read = RecordedSamples().record(
        "read.release", [release], "real_run", block="Read new releases", whole=True
    )
    monkeypatch.setattr(fix_lab.fixes, "_stopped", StoppedReads(fix_lab.db, RunReads(read)))
    await fix_lab.set_up_and_stop(failed=FIELD_GONE)
    assert (await fix_lab.fixes.offer(RUN)).can is True
    await fix_lab.ask()
    request = fix_lab.runtime.started[-1].request
    assert request.stopped_at == [PROPOSE]
    assert request.fields == {"Read new releases": ["name", "published_at", "by"]}
    assert "Priya" not in request.model_dump_json()
    assert "9.8.7" not in request.model_dump_json()


@pytest.mark.anyio
async def test_a_missing_field_is_offered_no_fix_where_practice_plays_made_up_data(
    fix_lab: FixLab,
) -> None:
    await fix_lab.set_up_and_stop(failed=FIELD_GONE)
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (False, NOT_IN_THE_WORKFLOW)


@pytest.mark.anyio
async def test_a_fix_starts_without_the_fields_when_n8n_does_not_say(
    fix_lab: FixLab, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Down(RunReads):
        async def reads(self, run_id: RunId) -> tuple[Sample, ...]:
            raise httpx.ConnectError("no answer")

    monkeypatch.setattr(fix_lab.fixes, "_stopped", StoppedReads(fix_lab.db, Down()))
    await fix_lab.set_up_and_stop()
    await fix_lab.ask()
    assert fix_lab.runtime.started[-1].request.fields == {}
