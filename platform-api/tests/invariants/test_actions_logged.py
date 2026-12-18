"""P3. Every action is logged with who did it. ACTIONS has one row for each kind of thing the
platform logs: each event kind of a run's activity log, each area of the settings history, each
state of a deploy's log (builder.deploy_steps) and each team default
(builder.team_default_changes). A person's action names that person in its log row, and the
platform's own steps say why no person is named. A new kind fails the first test
until it has a row, so the unit that adds an action adds its row and the way to drive it.

A schedule's run names the person who turned the workflow on, the run's publisher, as its
starter (orchestration/n8n_calls.py, NewRun), so no row needs a `schedule` today."""

import json
import typing
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, LiteralString

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder import Builder
from platform_api.builder.deploys import DeployState, Passed
from platform_api.builder.draft_tests import DEPLOY_TESTING, DraftTestStep
from platform_api.builder.team_defaults import DefaultKey, TeamDefaults
from platform_api.builder.team_requests import TeamRequests
from platform_api.builder.watchlist import Watchlist
from platform_api.db import Database
from platform_api.monitoring import ActivityLog
from platform_api.monitoring.events import ActivityEvent
from platform_api.orchestration.approval_control import ApprovalControl
from platform_api.orchestration.confirmations import Area
from platform_api.orchestration.ended_tests import TestExecutionStep
from platform_api.orchestration.people_store import People
from platform_api.orchestration.runs import Failed
from platform_api.orchestration.schedule_store import ScheduleBook
from platform_api.shared import N8nExecutionId, RunId
from tests.conftest import PostgresUrls
from tests.decision_file import PATH as DECISION_FILE
from tests.decision_file import decision_records_for
from tests.fake_n8n import FakeN8n
from tests.support import ALICE, LOCAL_ENV, approval_off
from tests.test_ask_by_risk import by_risk, connect, press, reads_and_tells
from tests.test_ask_by_risk import made as drafted_as
from tests.test_builder_http import NothingLearned, SecondCallRepeats
from tests.test_builder_lifecycle import Lab as BuilderLab
from tests.test_builder_lifecycle import ModelConnected
from tests.test_drafted_workflows import Lab as DraftedLab
from tests.test_drafted_workflows import lab
from tests.test_fix_approval import FixLab, approved, fix_lab
from tests.test_n8n_builder import N8nLab
from tests.test_n8n_lifecycle import made
from tests.test_n8n_versions import Accounts, Requests, Versions, monday_at_nine, on_n8n
from tests.test_orchestrator import (
    RUN_AGENTS,
    WRITE_ACTION,
    Harness,
    open_harness,
    start,
    work_leg_to_approval,
)
from tests.test_people_http import model_settings_for
from tests.test_system_keys import system_keys_lab
from tests.test_team_requests import SUPPORT, RecordingChannel, SomeRuns
from tests.test_test_run_after_a_failed_deploy import deploy_whose_test_fails

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab", "lab"]


@dataclass
class Lab:
    """One signed-in client on an app with what an action needs, and the database it logs to."""

    db: Database
    client: httpx.AsyncClient

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.client.request(method, path, headers={"X-Dev-User": user}, json=body)


@dataclass
class RunsLab(Lab):
    h: Harness


@dataclass(frozen=True)
class ByPerson:
    lab: str
    """The fixture whose app the action goes through."""
    drive: Callable[[Any], Awaitable[str]]
    """Does the action through the platform's routes, and gives the id of who did it."""
    who: Callable[[dict[str, Any]], set[str]]
    """Who the action's log row names."""


@dataclass(frozen=True)
class ByThePlatform:
    why: str


def actor(row: dict[str, Any]) -> set[str]:
    return {row["actor"]["id"]} if row["actor"]["kind"] == "user" else set()


def data(field: str) -> Callable[[dict[str, Any]], set[str]]:
    def named(row: dict[str, Any]) -> set[str]:
        value = row["data"][field]
        return set(value) if isinstance(value, list) else {value}

    return named


def approved_or_deployed_by(row: dict[str, Any]) -> set[str]:
    """A change names who approved it on its run, or with no approval on the run, who deployed
    the version that made it (DG7). tests/test_n8n_write.py drives the second."""
    deployed = row["data"].get("deployed_by")
    return set(row["data"]["approved_by"]) | ({deployed} if deployed else set())


def changed_by(row: dict[str, Any]) -> set[str]:
    return {row["changed_by"]}


def by(row: dict[str, Any]) -> set[str]:
    return {row["by"]}


async def to_approval(lab: RunsLab) -> tuple[RunId, str, str]:
    run_id, _, approval_id = await work_leg_to_approval(lab.h, by=ALICE)
    page = (await lab.call("bob", "GET", f"/api/v1/approvals/{approval_id}")).json()
    return run_id, approval_id, page["digest"]


async def run_started(lab: RunsLab) -> str:
    await to_approval(lab)
    return "alice"


async def approved_by_bob(lab: RunsLab) -> str:
    run_id, approval_id, digest = await to_approval(lab)
    body = {"step": 0, "verdict": "approve", "digest": digest}
    decided = await lab.call("bob", "POST", f"/api/v1/approvals/{approval_id}/decisions", body)
    assert decided.status_code == 201, decided.text
    await lab.h.orchestrator.tick()
    await lab.h.orchestrator.on_step(run_id, WRITE_ACTION, N8nExecutionId("42"))
    return "bob"


async def declined_by_bob(lab: RunsLab) -> str:
    _, approval_id, digest = await to_approval(lab)
    body = {"step": 0, "verdict": "decline", "digest": digest, "reason": "Wrong version"}
    decided = await lab.call("bob", "POST", f"/api/v1/approvals/{approval_id}/decisions", body)
    assert decided.status_code == 201, decided.text
    return "bob"


async def retried_by_carol(lab: RunsLab) -> str:
    lab.h.agent.mode = "failed"
    run_id = await start(lab.h)
    await lab.h.orchestrator.tick()
    await lab.h.orchestrator.on_step(run_id, RUN_AGENTS, N8nExecutionId("41"))
    assert isinstance(await lab.h.state(run_id), Failed)
    retried = await lab.call("carol", "POST", f"/api/v1/runs/{run_id}/retry")
    assert retried.status_code == 202, retried.text
    return "carol"


async def reported_by_alice(lab: Lab) -> str:
    headers = {"X-Dev-User": "alice", "Idempotency-Key": "p3"}
    sent = await lab.client.post("/api/v1/team-requests", json=SUPPORT, headers=headers)
    assert sent.status_code == 201, sent.text
    return "alice"


async def fix_asked_for_by_alice(fix_lab: FixLab) -> str:
    await fix_lab.set_up_and_stop()
    await fix_lab.ask("alice")
    return "alice"


async def fix_approved_by_bob(fix_lab: FixLab) -> str:
    await fix_lab.set_up_and_stop()
    await approved(fix_lab)
    return "bob"


async def fix_deployed_by_carol(fix_lab: FixLab) -> str:
    await fix_lab.set_up_and_stop()
    await approved(fix_lab, user="carol")
    fix_lab.trials.answer = Passed()
    await fix_lab.work()
    return "carol"


async def person_added_by_alice(lab: Lab) -> str:
    body = {"email": "dave@example.test", "display": "Dave", "operator": True, "approver": False}
    added = await lab.call("alice", "POST", "/api/v1/people", body)
    assert added.status_code == 201, added.text
    return "alice"


async def model_saved_by_alice(lab: Lab) -> str:
    body = {"style": "openai", "base_url": "https://llm.example", "model": "m", "api_key": "k-x"}
    saved = await lab.call("alice", "PUT", "/api/v1/settings/model", body)
    assert saved.status_code == 200, saved.text
    return "alice"


async def approval_off_asked_by_bob(lab: Lab) -> str:
    """ADR 0069: Bob asks, and the history names him before a second Admin confirms."""
    body = {"choice": "off", "confirmed": True}
    off = await lab.call("bob", "PUT", "/api/v1/settings/approval", body)
    assert off.status_code == 200, off.text
    return "bob"


async def who_approved_what_downloaded_by_alice(lab: Lab) -> str:
    taken = await lab.call("alice", "GET", f"{DECISION_FILE}?from=2026-11-01&to=2026-11-30")
    assert taken.status_code == 200, taken.text
    return "alice"


async def system_added_by_bob(lab: Lab) -> str:
    """DG9: any Admin (ADR 0069) adds a system on Settings, Systems, with no approval."""
    body = {"fields": {"subdomain": "acme", "email": "ops@example.test", "apiToken": "zen-1234"}}
    added = await lab.call("bob", "PUT", "/api/v1/settings/systems/zendesk", body)
    assert added.status_code == 200, added.text
    return "bob"


async def jira_default_set_by_alice(lab: Lab) -> str:
    """DG14: any Admin changes a team default, with no approval."""
    body = {"value": "MOCK"}
    changed = await lab.call("alice", "PUT", "/api/v1/settings/team-defaults/jira_project", body)
    assert changed.status_code == 200, changed.text
    return "alice"


async def approvers_default_set_by_bob(lab: Lab) -> str:
    body = {"value": "2 Approvers, one after the other"}
    changed = await lab.call("bob", "PUT", "/api/v1/settings/team-defaults/approvers", body)
    assert changed.status_code == 200, changed.text
    return "bob"


async def usual_number_moved_by_alice(lab: Lab) -> str:
    """ADR 0070, section 5: any Admin moves the usual number, with no approval."""
    body = {"value": "35"}
    changed = await lab.call("alice", "PUT", "/api/v1/settings/team-defaults/ask_above", body)
    assert changed.status_code == 200, changed.text
    return "alice"


async def schedule_saved_by_carol(v: Versions) -> str:
    """DG7: a new time on a deployed workflow is a new version, carried in Carol's name."""
    use_case_id, _ = await made(v.own, on=True)
    await monday_at_nine(v, use_case_id, 1, user="carol")
    return "carol"


async def draft_test_pressed_by_carol(v: Versions) -> str:
    """ADR 0061, amended 6 Dec 2026: Test run on a draft whose deploy's test run failed keeps a
    record in the name of who pressed."""
    use_case_id = await deploy_whose_test_fails(v.own)
    started = await v.call("carol", "POST", f"/api/v1/use-cases/{use_case_id}/runs", {"test": True})
    assert started.status_code == 201, started.text
    return "carol"


async def pressed(lab: DraftedLab, user: str = "carol") -> dict[str, Any]:
    view = await lab.start(user="alice")
    answer = await lab.deploy(view["drafted_id"], view["revision"], user=user)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def deploy_pressed_by_carol(lab: DraftedLab) -> str:
    await pressed(lab)
    return "carol"


async def deploy_approved_by_bob(lab: DraftedLab) -> str:
    approval = (await pressed(lab))["approval"]
    assert (await lab.approve(approval["approval_id"])).status_code == 201
    return "bob"


async def deploy_declined_by_bob(lab: DraftedLab) -> str:
    approval_id = (await pressed(lab))["approval"]["approval_id"]
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    body = {"verdict": "decline", "digest": page["digest"], "reason": "Too risky as it is"}
    path = f"/api/v1/deploy-approvals/{approval_id}/decisions"
    assert (await lab.call("bob", "POST", path, body)).status_code == 201
    return "bob"


async def deployed_by_alice_with_approval_off(lab: DraftedLab) -> str:
    assert lab.control is not None
    await approval_off(lab.control)
    await pressed(lab, "alice")
    await lab.work()
    return "alice"


async def a_report_deployed_by_carol_under_ask_by_risk(lab: DraftedLab) -> str:
    """ADR 0070: nobody had to approve it, so the log names who pressed."""
    connect(lab)
    await by_risk(lab)
    await press(lab, await drafted_as(lab, reads_and_tells()))
    return "carol"


async def deploy_withdrawn_by_carol_s_second_press(lab: DraftedLab) -> str:
    first = await pressed(lab)
    assert lab.control is not None
    await approval_off(lab.control)
    again = await lab.deploy(first["drafted_id"], first["revision"], user="carol")
    assert again.status_code == 200, again.text
    return "carol"


PLATFORM = "the platform's own step, named by its actor"
OLD_ENGINE = "a step of the shared run workflow, which runs no workflow since ENGINE-PLAN E10"
AGENT = "an agent's report from inside a run, named by the agent"
FIX_AGENT = "the fix coordinator's work on a fix a person asked for, named by the coordinator"
DEPLOY_STEP = "a step of Deploy to live, which its deploy's press and approval name"

ACTIONS: dict[str, ByPerson | ByThePlatform] = {
    "run_created": ByPerson("runs", run_started, actor),
    "approval_decided": ByPerson("runs", approved_by_bob, actor),
    "write_action_done": ByPerson("runs", approved_by_bob, approved_or_deployed_by),
    "run_rejected": ByPerson("runs", declined_by_bob, data("by")),
    "run_retried": ByPerson("runs", retried_by_carol, actor),
    "support_reported": ByPerson("team", reported_by_alice, actor),
    "fix_started": ByPerson("fix_lab", fix_asked_for_by_alice, data("asked_by")),
    "fix_decided": ByPerson("fix_lab", fix_approved_by_bob, actor),
    "fix_tried": ByPerson("fix_lab", fix_deployed_by_carol, data("pressed_by")),
    "settings.people": ByPerson("settings", person_added_by_alice, changed_by),
    "settings.model": ByPerson("settings", model_saved_by_alice, changed_by),
    "settings.approval": ByPerson("settings", approval_off_asked_by_bob, changed_by),
    "settings.systems": ByPerson("settings", system_added_by_bob, changed_by),
    "settings.downloads": ByPerson("settings", who_approved_what_downloaded_by_alice, changed_by),
    "defaults.jira_project": ByPerson("settings", jira_default_set_by_alice, changed_by),
    "defaults.approvers": ByPerson("settings", approvers_default_set_by_bob, changed_by),
    "defaults.ask_above": ByPerson("settings", usual_number_moved_by_alice, changed_by),
    "deploy.pressed": ByPerson("lab", deploy_pressed_by_carol, by),
    "deploy.approval_off": ByPerson("lab", deployed_by_alice_with_approval_off, by),
    "deploy.approval_not_needed": ByPerson("lab", a_report_deployed_by_carol_under_ask_by_risk, by),
    "deploy.approved": ByPerson("lab", deploy_approved_by_bob, by),
    "deploy.declined": ByPerson("lab", deploy_declined_by_bob, by),
    "deploy.on": ByPerson("lab", deployed_by_alice_with_approval_off, by),
    "deploy.withdrawn": ByPerson("lab", deploy_withdrawn_by_carol_s_second_press, by),
    "deploy.carried": ByPerson("versions", schedule_saved_by_carol, by),
    "draft_test.pressed": ByPerson("versions", draft_test_pressed_by_carol, by),
    "draft_test.ended": ByThePlatform(
        "the run's end, or what ended the time the draft may be test-run, kept with why"
    ),
    "test_execution.deleted": ByThePlatform(
        "the sweep of ended test runs, once n8n's record of the execution was kept (ADR 0061, B1)"
    ),
    "deploy.waiting": ByThePlatform("the platform sent the request, after the press it names"),
    "deploy.moved": ByThePlatform(DEPLOY_STEP),
    "deploy.tested": ByThePlatform(DEPLOY_STEP),
    "deploy.test_failed": ByThePlatform(DEPLOY_STEP),
    "deploy.failed": ByThePlatform(DEPLOY_STEP),
    "deploy.expired": ByThePlatform("the clock: nobody decided in time"),
    "leg_dispatched": ByThePlatform(OLD_ENGINE),
    "step_started": ByThePlatform(OLD_ENGINE),
    "step_finished": ByThePlatform(OLD_ENGINE),
    "step_retried": ByThePlatform(OLD_ENGINE),
    "agent_joined": ByThePlatform(AGENT),
    "agent_step_started": ByThePlatform(AGENT),
    "agent_step_finished": ByThePlatform(AGENT),
    "agent_failed": ByThePlatform(AGENT),
    "agent_message": ByThePlatform(AGENT),
    "write_action_proposed": ByThePlatform("the Planner's or the workflow's proposal"),
    "approval_requested": ByThePlatform(PLATFORM),
    "not_asked": ByThePlatform("our API's count, at or under the Ask an Approver step's number"),
    "approval_announced": ByThePlatform(PLATFORM),
    "approval_announce_failed": ByThePlatform(PLATFORM),
    "approval_outcome_not_posted": ByThePlatform(PLATFORM),
    "approval_reminded": ByThePlatform("the clock: nobody had answered yet"),
    "approval_admins_told": ByThePlatform("the People list: too few may decide"),
    "approval_reminder_failed": ByThePlatform("the clock: nobody had answered yet"),
    "write_action_denied": ByThePlatform("the safety checker's refusal"),
    "run_succeeded": ByThePlatform(PLATFORM),
    "run_failed": ByThePlatform(PLATFORM),
    "execution_linked": ByThePlatform("n8n's execution, linked at its first call"),
    "run_skipped": ByThePlatform(PLATFORM),
    "run_expired": ByThePlatform("the clock: nobody decided in time"),
    "execution_resumed": ByThePlatform("n8n resuming after a decision, which names who decided"),
    "run_lost": ByThePlatform(PLATFORM),
    "told": ByThePlatform("the workflow's Tell block"),
    "read": ByThePlatform("the workflow's Read block, once its source answers fresh"),
    "key_renewed": ByThePlatform(
        "a note at a run's first call of a renewal, which settings.systems logs with who made it"
    ),
    "live_check_asked": ByThePlatform(
        "the live check at a run's start, which only reads, as the account that makes the write"
    ),
    "live_check_stopped": ByThePlatform("the live check at a run's start"),
    "fix_handoff": ByThePlatform(FIX_AGENT),
    "fix_round": ByThePlatform(FIX_AGENT),
    "fix_proposed": ByThePlatform(FIX_AGENT),
    "fix_handed_back": ByThePlatform(FIX_AGENT),
}


def kinds_logged() -> set[str]:
    union, _ = typing.get_args(ActivityEvent.__value__)
    events = {event.model_fields["kind"].default for event in typing.get_args(union)}
    areas = {f"settings.{area}" for area in typing.get_args(Area.__value__)}
    deploys = {f"deploy.{state}" for state in typing.get_args(DeployState.__value__)}
    defaults = {f"defaults.{key}" for key in typing.get_args(DefaultKey.__value__)}
    draft_tests = {f"draft_test.{step}" for step in typing.get_args(DraftTestStep.__value__)}
    executions = {f"test_execution.{step}" for step in typing.get_args(TestExecutionStep.__value__)}
    return events | areas | deploys | defaults | draft_tests | executions


def test_every_kind_of_action_has_a_row():
    logged = kinds_logged()
    assert sorted(logged - set(ACTIONS)) == [], "a new kind is logged: add its row to ACTIONS"
    assert sorted(set(ACTIONS) - logged) == [], "a row names a kind nothing logs any more"


def driven_in(lab: str) -> list[str]:
    return sorted(k for k, row in ACTIONS.items() if isinstance(row, ByPerson) and row.lab == lab)


def test_every_person_s_action_is_driven_by_a_test_below():
    labs = {row.lab for row in ACTIONS.values() if isinstance(row, ByPerson)}
    assert labs == {"runs", "team", "fix_lab", "settings", "lab", "versions"}


async def rows_of(db: Database, kind: str) -> list[dict[str, Any]]:
    if kind.startswith("deploy."):
        query: LiteralString = "SELECT by FROM builder.deploy_steps WHERE state = %s"
        context, key = "builder", kind.removeprefix("deploy.")
    elif kind == "draft_test.pressed":
        query, context, key = _PRESSED_DRAFT_TESTS, "builder", None
    elif kind == "draft_test.ended":
        query, context, key = _ENDED_DRAFT_TESTS, "builder", None
    elif kind.startswith("defaults."):
        query = "SELECT changed_by FROM builder.team_default_changes WHERE key = %s"
        context, key = "builder", kind.removeprefix("defaults.")
    elif kind.startswith("settings."):
        query = "SELECT changed_by FROM orchestration.settings_changes WHERE area = %s"
        context, key = "orchestration", kind.removeprefix("settings.")
    else:
        query = "SELECT actor, data FROM monitoring.run_events WHERE kind = %s"
        context, key = "monitoring", kind
    async with db.connection(context) as conn:
        args = () if key is None else (key,)
        return [dict(row) for row in await (await conn.execute(query, args)).fetchall()]


_PRESSED_DRAFT_TESTS: LiteralString = "SELECT pressed_by AS by FROM builder.draft_tests"
_ENDED_DRAFT_TESTS: LiteralString = (
    "SELECT ended_why FROM builder.draft_tests WHERE ended_at IS NOT NULL"
)


async def test_a_draft_test_s_end_is_kept_with_why(versions: Versions):
    """Test 17. A record ends once, with why, whatever ends it: its run's end here, then a press
    of Deploy to live on a draft still being test-run."""
    v = versions
    await draft_test_pressed_by_carol(v)
    [use_case] = await rows_of(v.own.lab.h.db, "draft_test.pressed")
    assert use_case == {"by": "carol"}
    async with v.own.lab.h.db.connection("builder") as conn:
        row = await (await conn.execute("SELECT use_case_id FROM builder.draft_tests")).fetchone()
    assert row is not None
    pressed = await v.own.planner.press(row["use_case_id"])
    assert pressed.status_code == 200, pressed.text

    await v.own.planner.work()

    assert await rows_of(v.own.lab.h.db, "draft_test.ended") == [{"ended_why": DEPLOY_TESTING}]


async def assert_names_who_did_it(lab: Any, db: Database, kind: str) -> None:
    """Only the rows the action wrote, since a lab may log its own setting up, as the People
    list's seed does in the name of `deploy`."""
    row = ACTIONS[kind]
    assert isinstance(row, ByPerson)
    before = Counter(json.dumps(line, sort_keys=True) for line in await rows_of(db, kind))
    who = await row.drive(lab)
    after = Counter(json.dumps(line, sort_keys=True) for line in await rows_of(db, kind))
    logged = [json.loads(line) for line in (after - before).elements()]
    assert logged, f"{kind}: nothing was logged"
    assert [row.who(line) for line in logged] == [{who}] * len(logged)


@pytest.fixture
async def runs(postgres: PostgresUrls) -> AsyncIterator[RunsLab]:
    async with open_harness(postgres) as h:
        people = People(h.db)
        assert await people.seed_dev(DEV_PEOPLE)
        app = create_app(LOCAL_ENV)
        app.state.people = people
        app.state.orchestrator = h.orchestrator
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield RunsLab(h.db, client, h)


@pytest.fixture
async def versions(postgres: PostgresUrls) -> AsyncIterator[Versions]:
    """A builder on a fake n8n, with Deploy to live beside it, as tests/test_n8n_versions.py
    makes it. Its own fixture here, since `lab` names the drafted workflows' lab."""
    async with open_harness(postgres) as h:
        watchlist = Watchlist(h.db, NothingLearned(), ScheduleBook(h.db))
        app = create_app(LOCAL_ENV)
        people = People(h.db)
        assert await people.seed_dev(DEV_PEOPLE)
        app.state.people = people
        app.state.watchlist = watchlist
        app.state.orchestrator = h.orchestrator
        builder = Builder(
            h.db, h.orchestrator, watchlist, "http://localhost:8000", ModelConnected()
        )
        app.state.builder = builder
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            lab = BuilderLab(h, app, client, builder)
            n8n = FakeN8n()
            requests = Requests(n8n)
            on_n8n(lab, n8n, requests)
            yield Versions(N8nLab(lab, n8n), Accounts(), requests)


@pytest.fixture
async def team(db: Database) -> AsyncIterator[Lab]:
    app = create_app(LOCAL_ENV)
    watchlist = Watchlist(db, NothingLearned(), ScheduleBook(db))
    app.state.builder = Builder(db, SecondCallRepeats(), watchlist, "http://localhost:8000")
    log = ActivityLog(db)
    channel = RecordingChannel()
    app.state.team_requests = TeamRequests(db, channel, SomeRuns(), log, "http://localhost:8080")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Lab(db, client)


@pytest.fixture
async def settings(db: Database) -> AsyncIterator[Lab]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    app = create_app(LOCAL_ENV)
    app.state.people = people
    app.state.model_settings = model_settings_for(db, people)
    app.state.approval_control = ApprovalControl(db, people)
    app.state.system_keys, _, _ = system_keys_lab(db, people)
    app.state.team_defaults = TeamDefaults(db, None, ["MOCK"], "Asia/Singapore")
    app.state.decision_records = decision_records_for(db)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Lab(db, client)


@pytest.mark.parametrize("kind", driven_in("runs"))
async def test_a_run_action_names_who_did_it(runs: RunsLab, kind: str):
    await assert_names_who_did_it(runs, runs.db, kind)


@pytest.mark.parametrize("kind", driven_in("team"))
async def test_a_report_to_the_team_names_who_did_it(team: Lab, kind: str):
    await assert_names_who_did_it(team, team.db, kind)


@pytest.mark.parametrize("kind", driven_in("fix_lab"))
async def test_a_fix_action_names_who_did_it(fix_lab: FixLab, kind: str):
    await assert_names_who_did_it(fix_lab, fix_lab.db, kind)


@pytest.mark.parametrize("kind", driven_in("lab"))
async def test_a_deploy_step_names_who_did_it(lab: DraftedLab, kind: str):
    await assert_names_who_did_it(lab, lab.db, kind)


@pytest.mark.parametrize("kind", driven_in("versions"))
async def test_a_carried_version_names_who_made_it(versions: Versions, kind: str):
    await assert_names_who_did_it(versions, versions.own.lab.h.db, kind)


@pytest.mark.parametrize("kind", driven_in("settings"))
async def test_a_settings_change_names_who_did_it(settings: Lab, kind: str):
    await assert_names_who_did_it(settings, settings.db, kind)
