import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Literal

import httpx
from fastapi import FastAPI

from platform_api.auth import DEV_PEOPLE, ConfigError, DevAuth, OidcAuth
from platform_api.builder import Builder, Home, PlannerFront, TeamRequests, Watchlist
from platform_api.builder.beside_deploys import NEWER_CAME_FIRST, BesideDeploys, Trying, WentLive
from platform_api.builder.change_refinements import ChangeRefinements
from platform_api.builder.changes import Changes
from platform_api.builder.deploy_decisions import DeployDecisions
from platform_api.builder.deploys import (
    APPROVED_JIRA,
    GONE,
    NOT_SAFE_NOW,
    NOT_THE_MOVED_VERSION,
    TEST_DIDNT_START,
    TEST_FAILED,
    TEST_NEEDS_A_MODEL,
    TEST_NO_START,
    TEST_NOTHING_TO_CHECK,
    Deploy,
    Deploys,
    HeldNow,
    Live,
    Passed,
    Renewal,
    Stop,
    SystemPlace,
    Systems,
)
from platform_api.builder.deploys import TELL_NONE as TELL_NOT_SET_UP
from platform_api.builder.discovery import Discovery
from platform_api.builder.discovery_lookup import DiscoveryLookup
from platform_api.builder.discovery_store import DiscoveryStore
from platform_api.builder.draft_tests import DraftTests
from platform_api.builder.drafted_workflows import DraftedWorkflows
from platform_api.builder.fix_parts import FixLayouts, FixParts
from platform_api.builder.fixes import STALE, Fixes, FixSettings
from platform_api.builder.held_before import HeldBefore
from platform_api.builder.key_sweep import KeySweep
from platform_api.builder.live_check_rows import LiveCheckRows
from platform_api.builder.live_uses import DeployUses
from platform_api.builder.models import UseCaseView
from platform_api.builder.n8n_draft import N8nNotReady, NotSafe
from platform_api.builder.n8n_view import InN8nViews
from platform_api.builder.planner_deploys import PlannerDeploys
from platform_api.builder.planner_facts import PlannerFactsReader
from platform_api.builder.redeploys import Redeploys
from platform_api.builder.refinements import Refinements, RefineSettings
from platform_api.builder.service import (
    NOT_TAKEN,
    UNREAD_TEST,
    DeployedVersion,
    NoModelToRun,
    NoStart,
    NoTestRun,
    NothingToCheck,
    NotMovedYet,
    NotThatVersion,
)
from platform_api.builder.simulations import Simulations
from platform_api.builder.stopped_reads import StoppedReads
from platform_api.builder.task_states import TaskStates
from platform_api.builder.team_defaults import TeamDefaults
from platform_api.builder.tell_records import DeployTellRecords
from platform_api.builder.use_case_simulations import UseCaseSimulations
from platform_api.builder.watchlist import OnN8n
from platform_api.builder.what_changed_reads import WhatChangedSince
from platform_api.builder.workflow_report import TellReach
from platform_api.builder.workflows_by_run import RunsKnown, WorkflowsByRun
from platform_api.db import Database
from platform_api.key_places import KeyPlaces, LiveWrites
from platform_api.legacy_n8n_drain import LegacyN8nDrain
from platform_api.monitoring import (
    ActivityLog,
    AiUsage,
    Copier,
    CosmosEvents,
    LangfuseCalls,
    LangfuseScores,
    LangfuseTraces,
    NoTraceScores,
    OldTraces,
    SavedDays,
    TraceScores,
    callback_for,
)
from platform_api.orchestration import (
    KEYS,
    GitHubRepositoryIds,
    NobodyAnswers,
    RunStarted,
    SystemGitHub,
    TryAgain,
    Unanswered,
    self_test,
)
from platform_api.orchestration.agents import HttpAgentRuntime, ModelAccess, PlatformReady
from platform_api.orchestration.approval_control import ApprovalControl
from platform_api.orchestration.confluence_rest import (
    TIMEOUT_SECONDS as CONFLUENCE_TIMEOUT_SECONDS,
)
from platform_api.orchestration.confluence_rest import (
    ConfluencePages,
    confluence_identity,
    confluence_pages,
)
from platform_api.orchestration.connections import (
    TEAMS_NOT_CHECKED,
    Checked,
    ConfluenceChecker,
    Connections,
    Entry,
    JiraChecker,
    ModelUse,
    ModelView,
    Observed,
    SystemGitHubChecker,
    SystemJiraChecker,
    Unset,
    WatchedChannel,
    confluence_probe,
    model_entry,
    practice_teams,
    system_github_probe,
    system_identity,
    system_jira_probe,
)
from platform_api.orchestration.decision_records import DecisionRecords
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.dispatch import (
    PRACTICE,
    ApprovalChannel,
    Identity,
    N8nWaker,
    N8nWebhooks,
    identity_of,
)
from platform_api.orchestration.ended_tests import EndedTestRuns, KeptExecutions
from platform_api.orchestration.jira import (
    JiraError,
    JiraUnavailable,
    JiraWriteConnector,
    jira_site,
)
from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter
from platform_api.orchestration.jira_tickets import JiraTickets, JqlSearch
from platform_api.orchestration.key_tests import WAITS_SECONDS as KEY_TEST_WAITS
from platform_api.orchestration.keys_in_use import KeyInUse, KeysNow, SettingsKeys
from platform_api.orchestration.live_check_daily import DailyLiveChecks
from platform_api.orchestration.live_check_run_start import RunStartChecks
from platform_api.orchestration.live_checks import JiraAccount, LiveChecks, SignInAccess
from platform_api.orchestration.model_settings import KeyBox, ModelSettings
from platform_api.orchestration.n8n import N8nApi, N8nExecutions, N8nWorkflows
from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import (
    CONFLUENCE_PAGE,
    JIRA_TICKETS,
    NODE_WRITES,
    Ended,
    ExecutionFacts,
    FailedExecution,
    N8nFailures,
    N8nReads,
    NodeCatalog,
    NodeOption,
    PlatformWorkflow,
    SourceReads,
    StartedExecution,
    TryLater,
    WriteEntry,
)
from platform_api.orchestration.n8n_credentials import PlatformKeys
from platform_api.orchestration.n8n_run_view import RunsInN8n
from platform_api.orchestration.n8n_starts import N8nStarts
from platform_api.orchestration.people_store import People
from platform_api.orchestration.planning import (
    CapabilityRegistry,
    CardPlanning,
    ExplainWordings,
    PlannerAnswers,
    ProjectFinding,
    WorkflowDrafting,
)
from platform_api.orchestration.platform_addresses import (
    PlatformAddresses,
    VettedTransport,
    platform_addresses,
)
from platform_api.orchestration.run_causes import RunCauses
from platform_api.orchestration.runs import (
    Expired,
    Failed,
    Leg,
    Lost,
    Outcome,
    Rejected,
    Skipped,
    Succeeded,
)
from platform_api.orchestration.sandbox_lists import Catalog, ListsGateway, SandboxLists
from platform_api.orchestration.sandbox_staff import SandboxStaff
from platform_api.orchestration.schedule_store import ScheduleBook
from platform_api.orchestration.service import Orchestrator
from platform_api.orchestration.sign_in_attempts import SignInAttempts
from platform_api.orchestration.simulation_driver import SimulationClient, SimulationDriver
from platform_api.orchestration.simulation_model import SimulationModel, connected_model
from platform_api.orchestration.since_it_worked import SinceItWorked
from platform_api.orchestration.slack_channels import WAITS as SLACK_WAITS
from platform_api.orchestration.slack_channels import SlackChannels
from platform_api.orchestration.stop_cards import StopCards
from platform_api.orchestration.system_catalogue import SystemId
from platform_api.orchestration.system_jira import SettingsJira, SystemJira
from platform_api.orchestration.system_keys import ApprovedChanges, SystemKeys
from platform_api.orchestration.teams import TeamsStub
from platform_api.orchestration.teams_posts import (
    PracticeShows,
    TeamsApprovals,
    TeamsRequests,
    TellOutlets,
    tell_in_practice,
)
from platform_api.orchestration.teams_posts import upgrade as upgrade_teams
from platform_api.orchestration.teams_setup import Connected, DeployTeams, FlowPoster, TeamsSetup
from platform_api.orchestration.watch_store import WatchFacts
from platform_api.orchestration.workflows import load_all
from platform_api.orchestration.write_actions import WriteGateway
from platform_api.practice_jira import (
    PRACTICE_EMAIL,
    PracticeJira,
    practice_reader_token,
    practice_token,
)
from platform_api.request_cause import OutsideClient
from platform_api.settings import GITHUB_API, KeySystem, N8nKey, Settings
from platform_api.shared import N8nExecutionId, Principal, RunId, TaskId, UseCaseId, UserId

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Services:
    settings: Settings
    db: Database
    activity_log: ActivityLog
    orchestrator: Orchestrator
    node_calls: NodeCalls
    builder: Builder
    planner_front: PlannerFront
    cause_finder: RunCauses
    simulation_model: SimulationModel
    drafted: DraftedWorkflows
    simulations: Simulations
    use_case_simulations: UseCaseSimulations
    deploy_approvals: DeployApprovals
    home: Home
    watchlist: Watchlist
    team_requests: TeamRequests
    request_channel: TeamsRequests
    teams_setup: TeamsSetup
    teams_stub: TeamsStub
    jira: JiraRestAdapter
    """The write connector's: the JIRA_ writer account, which nothing outside platform-api holds."""
    jira_client: httpx.AsyncClient
    jira_reads: SystemJira
    model_settings: ModelSettings
    connections: Connections
    people: People
    confluence: ConfluencePages
    github: SystemGitHub
    sandbox_staff: SandboxStaff
    sandbox_lists: SandboxLists | None
    trace_scores: TraceScores
    ai_usage: AiUsage
    old_traces: OldTraces | None
    approval_control: ApprovalControl
    nobody_answers: NobodyAnswers
    decision_records: DecisionRecords
    deploys: Deploys
    planner_deploys: PlannerDeploys
    redeploys: Redeploys
    live_checks: LiveChecks
    """The live check (ADR 0067): checks before deploy and the daily check call it."""
    live_check_daily: DailyLiveChecks
    """Once a day for each live workflow (ADR 0067, section 4), beside the connection checks."""
    what_changed: WhatChangedSince
    copier: Copier | None = None
    cosmos: CosmosEvents | None = None
    waker: N8nWaker | None = None
    practice_jira: PracticeJira | None = None
    n8n: N8nApi | None = None
    starts: N8nStarts | None = None
    in_n8n: InN8nViews | None = None
    keys: PlatformKeys | None = None
    system_keys: SystemKeys | None = None
    sign_in_attempts: SignInAttempts | None = None
    key_sweep: KeySweep | None = None
    ended_tests: EndedTestRuns | None = None
    legacy_drain: LegacyN8nDrain | None = None
    simulation_client: SimulationClient | None = None
    fix_parts: FixParts | None = None
    fixes: Fixes | None = None
    changes: Changes | None = None
    refine_parts: FixParts | None = None
    refinements: Refinements | None = None
    change_refine_parts: FixParts | None = None
    change_refinements: ChangeRefinements | None = None
    team_defaults: TeamDefaults | None = None


def simulations_for(
    settings: Settings, db: Database, model: SimulationModel
) -> tuple[SimulationClient | None, Simulations]:
    """The simulation gateway, where there is one (ADR 0054, PR 7). The model writes and explains
    cases only with SIMULATION_MODEL on, since each is a paid call."""
    if settings.simulation is None:
        return None, Simulations(db, None)
    simulation = settings.simulation
    client = SimulationClient(simulation.url, simulation.start_secret, simulation.sandbox_secret)
    driver = SimulationDriver(client, model if settings.simulation.uses_model else None)
    return client, Simulations(db, driver)


type N8nEditingMode = Literal["sandbox", "none"]


def sandbox_lists_for(
    catalog: Catalog, client: ListsGateway | None, editing: N8nEditingMode
) -> SandboxLists | None:
    """What our blocks list in the sandbox editor goes to its gateway only where people edit in a
    linked sandbox n8n (DG12)."""
    return SandboxLists(catalog, client) if editing == "sandbox" and client is not None else None


def n8n_editing_of(settings: Settings) -> N8nEditingMode:
    """Where people edit in n8n: in the sandbox n8n where one is linked with an editor (ADR 0058,
    decision 3), else nowhere. Never in the platform's own n8n (decision 5)."""
    simulation = settings.simulation
    if simulation is not None and simulation.editor_url and settings.settings_encryption_key:
        return "sandbox"
    return "none"


JIRA_TIMEOUT_SECONDS = 10.0
KEY_HINT_MIN_LENGTH = 8
"""A token shorter than this shows no last two characters, as they would give too much away."""


def key_hint(token: str | None) -> str | None:
    return token[-2:] if token and len(token) >= KEY_HINT_MIN_LENGTH else None


def jira_for(
    settings: Settings, db: Database, client: httpx.AsyncClient
) -> tuple[JiraRestAdapter, PracticeJira | None]:
    """The one Jira adapter (ADR 0035). With no JIRA_BASE_URL it calls the practice Jira that
    platform-api serves itself, over HTTP at its own internal address, as it would call a real
    Jira. The practice Jira's token comes from the callback signing key."""
    jira = settings.jira
    token = jira_writer_token(settings) or ""
    practice = None
    if jira.practice:
        reader = practice_reader_token(settings.callback_signing_key)
        practice = PracticeJira(
            db, token, settings.public_base_url, reader, (settings.watchlist_jira_project,)
        )
    auth = JiraAuth.of(jira.flavor, token, jira_account(settings))
    base_url = jira_address(settings)
    adapter = JiraRestAdapter(
        base_url, jira.flavor, auth, client, issue_type=jira.issue_type, browse_url=jira.browse_url
    )
    return adapter, practice


def jira_writer_token(settings: Settings) -> str | None:
    """The token the write connector signs in to Jira with: the practice Jira's own, made from
    the callback signing key, or JIRA_API_TOKEN."""
    return (
        practice_token(settings.callback_signing_key)
        if settings.jira.practice
        else settings.jira.token
    )


def jira_address(settings: Settings) -> str:
    """Where the write connector calls Jira: JIRA_BASE_URL, or the practice Jira platform-api
    serves at its own address."""
    return settings.jira.base_url or f"{settings.platform_internal_url}/practice-jira"


def jira_account(settings: Settings) -> str | None:
    """Who the write connector signs in to Jira as: the practice Jira's own account, or
    JIRA_EMAIL. A Data Center token holds no account name, so it names none."""
    return PRACTICE_EMAIL if settings.jira.practice else settings.jira.email


def key_in_use(system: KeySystem, key: N8nKey) -> KeyInUse:
    """A key the platform's settings give, as our blocks read with it."""
    return KeyInUse(system, key.kind, key.data, key.asks, account_of(key), from_settings=True)


def account_of(key: N8nKey) -> str | None:
    return key.data.get("email") or key.data.get("user") or None


def typed_address_client(settings: Settings, timeout: float) -> httpx.AsyncClient:
    """For Confluence's System key (ADR 0078), whose address an Admin always typed. So a private
    host needs its name in PRIVATE_SYSTEM_HOSTS, also one the settings give another system's key."""
    addresses = replace(platform_addresses(settings), settings_hosts=frozenset[str]())
    transport = VettedTransport(addresses)
    return OutsideClient(transport=transport, timeout=timeout, follow_redirects=False)


def system_jira(
    settings: Settings,
    keys: KeysNow | None,
    writer: JiraRestAdapter,
    addresses: PlatformAddresses,
) -> SystemJira:
    """Where our blocks read Jira: Jira's System key, or with no n8n, the key the settings give
    n8n. With neither, the writer, which never leaves platform-api."""
    client = OutsideClient(timeout=JIRA_TIMEOUT_SECONDS, follow_redirects=False)
    vetted = OutsideClient(
        transport=VettedTransport(addresses), timeout=JIRA_TIMEOUT_SECONDS, follow_redirects=False
    )
    given = n8n_keys(settings).get("jira")
    found = keys or SettingsKeys({} if given is None else {"jira": key_in_use("jira", given)})
    told = SettingsJira(settings.jira.issue_type, jira_address(settings), settings.jira.browse_url)
    return SystemJira(found, told, client, vetted, writer)


def install(app: FastAPI, services: Services) -> None:
    app.state.settings = services.settings
    app.state.step_key = services.settings.step_key
    app.state.db = services.db
    app.state.activity_log = services.activity_log
    app.state.copier = services.copier
    app.state.orchestrator = services.orchestrator
    app.state.node_calls = services.node_calls
    app.state.builder = services.builder
    app.state.planner_front = services.planner_front
    app.state.cause_finder = services.cause_finder
    app.state.simulation_model = services.simulation_model
    app.state.drafted = services.drafted
    app.state.use_case_simulations = services.use_case_simulations
    app.state.home = services.home
    app.state.watchlist = services.watchlist
    app.state.team_requests = services.team_requests
    app.state.teams_stub = services.teams_stub
    app.state.teams_setup = services.teams_setup
    app.state.jira = services.jira_reads
    app.state.practice_jira = services.practice_jira
    app.state.live_check_daily = services.live_check_daily
    app.state.model_settings = services.model_settings
    app.state.connections = services.connections
    app.state.people = services.people
    app.state.approval_control = services.approval_control
    app.state.nobody_answers = services.nobody_answers
    app.state.decision_records = services.decision_records
    app.state.system_keys = services.system_keys
    app.state.sign_in_attempts = services.sign_in_attempts
    app.state.team_defaults = services.team_defaults
    app.state.ai_usage = services.ai_usage
    app.state.deploys = services.deploys
    app.state.planner_deploys = services.planner_deploys
    app.state.redeploys = services.redeploys
    app.state.confluence = services.confluence
    app.state.github = services.github
    app.state.n8n_editing = services.sandbox_staff
    app.state.in_n8n = services.in_n8n
    app.state.fix_parts = services.fix_parts
    app.state.fixes = services.fixes
    app.state.what_changed = services.what_changed
    app.state.changes = services.changes
    app.state.refine_parts = services.refine_parts
    app.state.refinements = services.refinements
    app.state.change_refine_parts = services.change_refine_parts
    app.state.change_refinements = services.change_refinements


class ConnectedModel:
    """The model connected in Settings, read afresh for each fix."""

    def __init__(self, access: Callable[[], Awaitable[ModelAccess | None]]) -> None:
        self._access = access

    async def access(self) -> ModelAccess | None:
        return await self._access()


class BuilderTries:
    """A change's or a fix's deploy (ADR 0061, DG6): the builder tries the new version beside the
    one in use with the one real test run, and puts it in use, in a deploy's terms. n8n not
    answering is tried again, and a newer version of the workflow ends the deploy."""

    def __init__(self, builder: Builder) -> None:
        self._builder = builder

    async def try_beside(
        self,
        use_case_id: str,
        document: dict[str, Any],
        by: Principal,
        stopped_version: int,
        key: str | None = None,
    ) -> Trying | Stop | TryAgain:
        return _as_step(
            await self._builder.try_beside(use_case_id, document, by, stopped_version, key)
        )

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
        return _as_step(
            await self._builder.put_tried_live(
                use_case_id, trying, document, by, authors, stopped_version, made, back_to
            )
        )

    async def put_back_in_use(self, use_case_id: str, tried: str, deploy_id: str) -> None:
        await self._builder.put_in_use_back(use_case_id, tried, deploy_id)


def _as_step[T](answer: T | str) -> T | Stop | TryAgain:
    if not isinstance(answer, str):
        return answer
    if answer in (NOT_TAKEN, UNREAD_TEST):
        return TryAgain(answer)
    return Stop(NEWER_CAME_FIRST if answer == STALE else answer)


class BuilderTrials:
    """Deploy to live's test run and turn on (ADR 0061, section 1): the builder starts the real
    test run of the draft it moved, which writes nothing, the orchestrator says how it ended, and
    the builder turns the workflow on in the name of the person who pressed."""

    def __init__(self, builder: Builder, runs: Orchestrator) -> None:
        self._builder = builder
        self._runs = runs

    async def start(
        self, use_case_id: str, by: Principal, key: str, marked: bool = False
    ) -> str | Stop:
        started = await self._builder.start_run(
            UseCaseId(use_case_id), by, key, test=True, marked=marked, by_deploy=True
        )
        match started:
            case RunStarted(run_id=run_id):
                return run_id
            case NoTestRun(words) | NotMovedYet(words):
                return Stop(words)
            case NoModelToRun():
                return Stop(TEST_NEEDS_A_MODEL)
            case NothingToCheck():
                return Stop(TEST_NOTHING_TO_CHECK)
            case NoStart():
                return Stop(TEST_NO_START)
            case _:
                return Stop(TEST_DIDNT_START)

    async def outcome(self, run_id: str) -> Passed | Stop | None:
        """Passed once the test run reached the Ask an Approver step, or found nothing to write.
        Every other end is a failed test, and a run still going is None."""
        detail = await self._runs.get_run(RunId(run_id))
        if detail is None:
            return Stop(TEST_FAILED)
        match detail.record.state:
            case Succeeded(outcome=Outcome.TEST_PASSED | Outcome.NOTHING_TO_WRITE):
                return Passed()
            case Succeeded() | Failed() | Rejected() | Skipped() | Expired() | Lost():
                return Stop(TEST_FAILED)
            case _:
                return None

    async def turn_on(self, deploy: Deploy, by: Principal) -> Live | Stop | TryAgain:
        assert deploy.version is not None and deploy.n8n_version_id is not None
        deployed = DeployedVersion(deploy.version, deploy.n8n_version_id)
        return _turned_on(
            deploy, await self._builder.turn_on_deployed(deploy.use_case_id, by, deployed)
        )


class BuilderTurnsOnAgain:
    """Deploy to live again's turn on: the version in use goes live again, and the sweep's mark
    is cleared, in the name of the person who pressed."""

    def __init__(self, builder: Builder) -> None:
        self._builder = builder

    async def turn_on(self, deploy: Deploy, by: Principal) -> Live | Stop | TryAgain:
        assert deploy.version is not None and deploy.n8n_version_id is not None
        deployed = DeployedVersion(deploy.version, deploy.n8n_version_id)
        return _turned_on(
            deploy, await self._builder.turn_on_again(deploy.use_case_id, by, deployed)
        )


def _turned_on(
    deploy: Deploy,
    answer: UseCaseView | N8nNotReady | NotSafe | HeldBefore | NotThatVersion | None,
) -> Live | Stop | TryAgain:
    assert deploy.version is not None and deploy.n8n_version_id is not None
    match answer:
        case N8nNotReady(detail):
            return TryAgain(detail)
        case NotSafe():
            return Stop(NOT_SAFE_NOW)
        case NotThatVersion():
            return Stop(NOT_THE_MOVED_VERSION)
        case HeldBefore(words):
            return Stop(words)
        case None:
            return Stop(GONE)
        case _:
            return Live(deploy.version, deploy.n8n_version_id)


def deploy_systems(settings: Settings, keys: Mapping[KeySystem, N8nKey]) -> dict[str, SystemPlace]:
    """Each system's address and account as the platform's settings and these keys hold them,
    by the name the workflow report gives it, for the deploy record (ADR 0061, section 4). A key's
    place is where platform-api reads the system with it, which its System key names too
    (n8n_credentials.adopt). With System keys, each key's row is read over these (`SystemsHeld`).

    Jira has two identities (DG13). Jira is where n8n's Jira block and our reads go, with Jira's
    key. APPROVED_JIRA is where approved changes go, as the JIRA_ writer account, which only the
    write connector holds. With no Jira key, our reads go as that writer too, so Jira names it."""
    writer = SystemPlace(APPROVED_JIRA, jira_address(settings), jira_account(settings))
    held = {
        APPROVED_JIRA: writer,
        "Jira": SystemPlace("Jira", writer.address, writer.account),
        "Confluence": SystemPlace(
            "Confluence", settings.confluence.base_url, settings.confluence.email
        ),
    }
    for system, key in keys.items():
        said = KEYS[system].said
        held[said] = SystemPlace(said, key.asks, account_of(key))
    # With no GitHub key, our reads and the agents' read GitHub's public API with none
    # (system_github), so the record names it there. A record naming a system with no address
    # never runs (deploys.still_in_place), and the release check reads GitHub.
    held.setdefault("GitHub", SystemPlace("GitHub", GITHUB_API, None))
    # A Tell's places are Settings, Teams posts' (`WithTell`), read when asked (ADR 0063).
    return held


async def system_keys_of(
    settings: Settings,
    db: Database,
    keys: PlatformKeys | None,
    api: N8nApi | None,
    workflows: N8nWorkflows | None,
    people: People,
) -> SystemKeys | None:
    """Settings, Systems (DG9). Each key Key Vault gives through the settings becomes its
    system's System key first, at the place where platform-api reads the system with it."""
    if keys is None or api is None or workflows is None:
        return None
    await keys.adopt()
    return SystemKeys(
        db,
        keys,
        api,
        platform_addresses(settings),
        people,
        workflows.n8n_version,
        ApprovedChanges(APPROVED_JIRA, jira_address(settings), jira_account(settings)),
        jira_writer_token(settings),
        named_in_settings=frozenset[SystemId](
            () if settings.confluence.base_url is None else ("confluence",)
        ),
        time_zone=settings.team_time_zone,
        uses=DeployUses(db),
        company_certificates=settings.company_certificates,
    )


def sign_in_attempts_for(
    settings: Settings, db: Database, keys: PlatformKeys, box: KeyBox | None, people: People
) -> SignInAttempts:
    return SignInAttempts(
        db,
        keys,
        box,
        people,
        settings.auth.public_base_url,
        DeployUses(db),
        time_zone=settings.team_time_zone,
    )


@dataclass(frozen=True)
class SystemsHeld:
    """The Systems port read from System keys (DG9): each added system's address and account,
    over what the platform's settings hold for the systems no key names, such as Confluence,
    GitHub's public API, the Tell flow's host and where approved Jira changes go. Our own blocks
    read each system with the key of the same row (keys_in_use, DG13)."""

    keys: SystemKeys
    settings_hold: Mapping[str, SystemPlace]

    async def held(self) -> Mapping[str, SystemPlace]:
        held = dict(self.settings_hold)
        names, access = await self.keys.account_names(), await self.keys.access()
        for said, (address, account) in (await self.keys.places()).items():
            held[said] = SystemPlace(
                said, address, account, account_name=names.get(said), gives=access.get(said)
            )
        for said, removals in (await self.keys.removals()).items():
            held[said] = replace(held.get(said, SystemPlace(said, None, None)), removals=removals)
        return held

    async def renewals(self) -> Mapping[str, Renewal]:
        return {said: Renewal(by, at) for said, (by, at) in (await self.keys.renewals()).items()}

    async def key_savers(self) -> Mapping[str, UserId]:
        return await self.keys.savers()

    async def connectors(self) -> Mapping[str, frozenset[UserId]]:
        return await self.keys.connectors()

    async def settings_only(self) -> frozenset[str]:
        """A System key is never one: its save or the key sweep notes a new one."""
        added = (await self.keys.places()).keys()
        return frozenset(self.settings_hold) - added - {"GitHub"}

    async def without_key(self) -> frozenset[str]:
        """GitHub with no System key is read as anyone can read it (`deploy_systems`)."""
        return frozenset({"GitHub"}) - (await self.keys.places()).keys()


TELL_SYSTEMS: Final = ("Teams", "email", "Teams and email")
"""The systems the workflow report names for a Tell (builder/workflow_report.py, TELL_PLACES)."""


@dataclass(frozen=True)
class WithTell:
    """The Systems port with a Tell's three places as Settings, Teams posts holds them now, read
    when asked (ADR 0063, section 5): the Tell flow's one-way mark, never its address, or no flow.
    Whoever connected the flow is its saver, so a party of each deploy it causes (DG15), and its
    renewal pauses nothing but is said on the deploy card and the workflow."""

    systems: Systems
    setup: TeamsSetup

    async def _tell(self) -> Connected | None:
        tell = (await self.setup.now()).tell
        return tell if isinstance(tell, Connected) else None

    async def held(self) -> Mapping[str, SystemPlace]:
        held = dict(await self.systems.held())
        tell = await self._tell()
        for said in TELL_SYSTEMS:
            held[said] = (
                SystemPlace(said, TELL_NOT_SET_UP, None)
                if tell is None
                else SystemPlace(said, tell.flow.mark, None, end=tell.flow.end)
            )
        return held

    async def renewals(self) -> Mapping[str, Renewal]:
        renewals = dict(await self.systems.renewals())
        tell = await self._tell()
        if tell is not None and tell.renewed_at is not None:
            for said in TELL_SYSTEMS:
                renewals[said] = Renewal(tell.renewed_by_name or "Someone", tell.renewed_at)
        return renewals

    async def key_savers(self) -> Mapping[str, UserId]:
        savers = dict(await self.systems.key_savers())
        tell = await self._tell()
        if tell is not None and tell.connected_by is not None:
            for said in TELL_SYSTEMS:
                savers[said] = tell.connected_by
        return savers

    async def connectors(self) -> Mapping[str, frozenset[UserId]]:
        connectors = dict(await self.systems.connectors())
        tell = await self._tell()
        if tell is not None and tell.chosen_by:
            for said in TELL_SYSTEMS:
                connectors[said] = tell.chosen_by
        return connectors

    async def settings_only(self) -> frozenset[str]:
        only = await self.systems.settings_only()
        tell = await self._tell()
        return only | set(TELL_SYSTEMS) if tell is not None and tell.from_settings else only

    async def without_key(self) -> frozenset[str]:
        return await self.systems.without_key()


class NoN8nReads:
    """Without n8n's owner sign-in the platform cannot read n8n, so it vouches for no execution,
    no node call is taken, and every failure report is refused."""

    async def execution(self, execution_id: N8nExecutionId) -> ExecutionFacts | None:
        return None

    async def platform_workflows(self) -> dict[str, PlatformWorkflow]:
        return {}

    async def in_place(self, workflow: PlatformWorkflow) -> bool | TryLater:
        return False

    async def ended(self, execution_id: N8nExecutionId) -> Ended | None:
        return None

    async def started_by(
        self, workflow_id: str, nonce: str, since: datetime
    ) -> StartedExecution | TryLater | None:
        return TryLater("The platform cannot reach n8n.")

    async def stop(self, execution_id: N8nExecutionId) -> bool | TryLater:
        return TryLater("The platform cannot reach n8n.")

    async def failure(self, execution_id: N8nExecutionId) -> FailedExecution | None:
        return None


@dataclass(frozen=True)
class N8nParts:
    api: N8nApi | None
    reads: N8nReads
    drafts: N8nWorkflows | None
    landing: N8nExecutions | None
    failures: N8nFailures


def _n8n_http() -> httpx.AsyncClient:
    """A client for the platform's n8n webhooks: starts, legs and wake-ups. Only wiring builds
    one, so tests/test_live_change_paths.py can hold every way into the platform's n8n."""
    return OutsideClient(timeout=10.0, follow_redirects=False)


def n8n_api_of(settings: Settings) -> N8nApi | None:
    """One per process: the owner's sign-in and API key are shared by every part that calls n8n."""
    return None if settings.n8n_owner is None else N8nApi(settings.n8n_base_url, settings.n8n_owner)


def n8n_parts(settings: Settings, db: Database, api: N8nApi | None) -> N8nParts:
    if api is None:
        return N8nParts(None, NoN8nReads(), None, None, NoN8nReads())
    api.read_kept_from(KeptExecutions(db))
    executions = N8nExecutions(api)
    workflows = N8nWorkflows(api, db)
    return N8nParts(api, executions, workflows, executions, workflows)


def jira_projects(settings: Settings) -> tuple[str, ...]:
    """The team's Jira projects, where a Jira write may land: WATCHLIST_JIRA_PROJECT. A Read
    block reads any project Jira's key can see (DG13)."""
    return (settings.watchlist_jira_project,)


def node_writes(settings: Settings) -> list[WriteEntry]:
    """The writes a Propose a change block may name (`NODE_WRITES`), each in the team's Jira
    projects, since each is a Jira write."""
    places = tuple(NodeOption(project, project) for project in jira_projects(settings))
    return [replace(write, places=places) for write in NODE_WRITES]


GITHUB_TIMEOUT_SECONDS = 10.0


def system_github(
    settings: Settings, keys: PlatformKeys | None, addresses: PlatformAddresses
) -> SystemGitHub:
    """The GitHub our Read block and the agents read (DG13): GitHub's System key, or with no
    n8n, the settings' key, or none. Nothing writes to GitHub, so it is the key n8n's GitHub
    block holds too."""
    client = OutsideClient(timeout=GITHUB_TIMEOUT_SECONDS, follow_redirects=False)
    vetted = OutsideClient(
        transport=VettedTransport(addresses), timeout=GITHUB_TIMEOUT_SECONDS, follow_redirects=False
    )
    given = settings.n8n_keys.get("github")
    found = keys or SettingsKeys({} if given is None else {"github": key_in_use("github", given)})
    return SystemGitHub(found, client, vetted)


def read_sources(jira: JqlSearch, confluence: ConfluencePages) -> dict[str, SourceReads]:
    """The Read block's sources besides GitHub's releases, which the builder reads itself."""
    return {CONFLUENCE_PAGE: confluence, JIRA_TICKETS: JiraTickets(jira)}


def deploy_teams(settings: Settings) -> DeployTeams:
    """The deploy's own Teams values, a starting value only: a save on Settings wins (ADR 0063,
    section 7)."""
    return DeployTeams(
        settings.teams_webhook_url,
        settings.teams_requests_webhook_url,
        settings.teams_tell_webhook_url,
        settings.teams_channel,
        settings.tell_email_to,
    )


def teams_setup_for(
    settings: Settings,
    db: Database,
    people: People,
    vault: KeyBox | None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> TeamsSetup:
    """Settings, Teams posts (ADR 0063): every sender reads it when it posts. Each post goes
    through DG-NET's vetted transport, which looks the name up as it connects."""
    addresses = platform_addresses(settings)
    return TeamsSetup(
        db,
        vault,
        addresses,
        people,
        deploy_teams(settings),
        settings.teams_flow_hosts,
        settings.tell_email_domains,
        FlowPoster(transport or VettedTransport(addresses)),
    )


def approval_channel(setup: TeamsSetup, practice: TeamsStub) -> TeamsApprovals:
    """Where approval cards go (ADR 0036, ADR 0063): the flow Settings names, else the practice
    copy."""
    return TeamsApprovals(setup, practice)


def tell_outlets(settings: Settings, db: Database, setup: TeamsSetup) -> TellOutlets:
    """Where a Tell goes, read when it sends: the Tell flow Settings names, else the practice
    copy."""
    return TellOutlets(db, setup, settings.public_base_url, settings.teams_channel)


@dataclass(frozen=True)
class TellReachOf:
    """Whether a Tell has a flow now, and the team's email list, read when a report or a draft's
    card is drawn."""

    setup: TeamsSetup

    async def now(self) -> TellReach:
        now = await self.setup.now()
        flow = isinstance(now.tell, Connected)
        return TellReach(flow, tell_in_practice(now), flow and bool(now.tell.email_to))


def trace_scores_for(settings: Settings) -> TraceScores:
    """Where the platform writes code flags on the Planner's traces (ADR 0050). Off unless the
    three Langfuse settings are set."""
    langfuse = settings.langfuse
    if langfuse is None:
        return NoTraceScores()
    return LangfuseScores(
        langfuse.base_url, langfuse.public_key, langfuse.secret_key, langfuse.environment
    )


def ai_calls_for(settings: Settings) -> LangfuseCalls | None:
    """Where the platform reads its AI calls for AI usage, under the same three settings."""
    langfuse = settings.langfuse
    if langfuse is None:
        return None
    return LangfuseCalls(
        langfuse.base_url, langfuse.public_key, langfuse.secret_key, langfuse.environment
    )


def old_traces_for(settings: Settings, db: Database, runs: RunsKnown) -> OldTraces | None:
    """Deletes traces after 60 days, under the same three settings and the environment, which says
    which traces are the platform's own."""
    langfuse, calls = settings.langfuse, ai_calls_for(settings)
    if langfuse is None or calls is None or langfuse.environment is None:
        return None
    traces = LangfuseTraces(
        langfuse.base_url, langfuse.public_key, langfuse.secret_key, langfuse.environment
    )
    return OldTraces(db, calls, traces, runs, SavedDays(db), settings.team_time_zone, db.clock)


CONFLUENCE_UNSET = "Confluence is not connected."


NO_CONFLUENCE: Final = Identity("confluence")


def confluence_entry(settings: Settings, confluence: ConfluenceChecker | None) -> Entry:
    """Confluence is optional: the platform runs without it, and only the reads that need it say
    so. An Admin may add one while the platform runs (ADR 0078)."""
    unset = Unset(CONFLUENCE_UNSET)
    if confluence is None:
        return Entry("confluence", "Confluence", NO_CONFLUENCE, unset)
    given = settings.confluence
    without_key = NO_CONFLUENCE if given.base_url is None else confluence_identity(given)
    return Entry(
        "confluence",
        "Confluence",
        system_identity("confluence", confluence, without_key, None),
        Checked(
            confluence_probe(confluence, key_hint(given.token), key_hint, settings.team_time_zone)
        ),
        known_as={NO_CONFLUENCE: unset},
    )


def connections_for(
    settings: Settings,
    db: Database,
    reads: SystemJiraChecker,
    jira: JiraChecker,
    channel: ApprovalChannel,
    github: SystemGitHubChecker,
    models: ModelView,
    confluence: ConfluenceChecker | None = None,
) -> tuple[Connections, ApprovalChannel]:
    """Home's checks. Jira and GitHub are checked with the System keys our blocks and the agents
    read with (DG13), and Jira also with `jira`, the write connector's account for approved
    changes."""
    jira_settings = settings.jira
    writer = writer_identity(settings)
    practice_jira = jira_address(settings) if jira_settings.practice else None
    teams = Entry(
        "teams",
        "Teams",
        channel.identity_now,
        Observed(TEAMS_NOT_CHECKED),
        known_as={PRACTICE: Checked(practice_teams)},
    )
    connections = Connections(
        db,
        [
            Entry(
                "jira",
                "Jira",
                system_identity("jira", reads, writer, practice_jira),
                Checked(system_jira_probe(reads, jira, key_hint(jira_settings.token), key_hint)),
            ),
            Entry(
                "github",
                "GitHub",
                system_identity("github", github, Identity("github"), None),
                Checked(system_github_probe(github, key_hint)),
            ),
            teams,
            confluence_entry(settings, confluence),
            model_entry(models),
        ],
    )
    return connections, WatchedChannel(channel, connections)


def writer_identity(settings: Settings) -> Identity:
    """The write connector's account: the practice copy, or a one-way fingerprint of
    JIRA_BASE_URL and its account and token."""
    jira = settings.jira
    if jira.base_url is None:
        return PRACTICE
    return identity_of("jira", jira.base_url, jira.flavor, jira.email or "", jira.token or "")


def live_checks_for(
    settings: Settings,
    db: Database,
    writer: JiraRestAdapter,
    reads: SystemJira,
    confluence: ConfluencePages,
    access: SignInAccess | None = None,
) -> LiveChecks:
    """The live check (ADR 0067). It asks as the account that makes each write: the write
    connector's for our block, and Jira's System key now for n8n's Jira block, with the identity
    connection checks give that key. Confluence is asked with the settings' key, and not at all
    once it has a System key, which nothing writes with. Checks before deploy call it
    (`LiveWrites`)."""
    writer_id = writer_identity(settings)
    practice_at = jira_address(settings) if settings.jira.practice else None
    key_identity = system_identity("jira", reads, writer_id, practice_at)

    async def system_key() -> JiraAccount | None:
        try:
            jira = await reads.now()
        except JiraUnavailable:
            return None
        return JiraAccount(await key_identity(), jira)

    return LiveChecks(db, JiraAccount(writer_id, writer), system_key, confluence, access=access)


NO_ADMIN = (
    "Nobody holds the Admin role. Set FIRST_ADMINS to two work emails and start platform-api again."
)
"""ADR 0069, section 6: platform-api doesn't start without an Admin."""
ADMINS_ALONE = (
    "The People list is empty. Set FIRST_OPERATOR and FIRST_APPROVERS with FIRST_ADMINS, so "
    "the platform has an Operator and two Approvers, and start platform-api again."
)
"""Admins alone would fill the list, and FIRST_OPERATOR is only read while it is empty."""


async def build(settings: Settings) -> Services:
    db = Database(settings.database)
    await db.open()
    cosmos = None if settings.cosmos is None else CosmosEvents.connect(settings.cosmos)
    copier = None if cosmos is None else Copier(db, cosmos)
    if settings.activity_reader == "cosmos" and cosmos is not None:
        activity = ActivityLog(db, copy=cosmos, status=copier)
    else:
        activity = ActivityLog(db)
    await activity.start()
    if copier is not None:
        await copier.start()
    people = People(db)
    match settings.auth:
        case DevAuth():
            await people.seed_dev(DEV_PEOPLE)
        case OidcAuth():
            await people.seed_first(settings.first_people)
            if settings.first_admins is not None and await people.empty():
                raise ConfigError(ADMINS_ALONE)
    await people.seed_admins(settings.first_admins)
    if not await people.has_admin():
        raise ConfigError(NO_ADMIN)
    jira_client = OutsideClient(timeout=JIRA_TIMEOUT_SECONDS, follow_redirects=False)
    jira, practice_jira = jira_for(settings, db, jira_client)
    site = jira_site(settings.jira.base_url)

    def mint(run_id: RunId, task_id: TaskId, expires_at: datetime) -> tuple[str, str]:
        callback = callback_for(
            settings.callback_signing_key,
            settings.platform_internal_url,
            run_id,
            task_id,
            expires_at,
        )
        return callback.url, callback.token

    definitions = {d.name: d for d in load_all()}

    def path_for(workflow: str, leg: Leg) -> str:
        return definitions[workflow].webhook_path(leg)

    agents = HttpAgentRuntime(settings.agent_runtime_url, settings.agent_api_key)
    secret = settings.settings_encryption_key
    box = KeyBox(secret) if secret else None
    model_settings = ModelSettings(db, agents, box, people=people)
    teams_setup = teams_setup_for(settings, db, people, box)
    teams = TeamsStub(db, settings.teams_channel, shows_notices=PracticeShows(teams_setup))
    channel = teams_channel = approval_channel(teams_setup, teams)
    n8n_api = n8n_api_of(settings)
    keys = (
        None
        if n8n_api is None
        else PlatformKeys(
            db,
            n8n_api,
            n8n_keys(settings),
            box,
            outside=OutsideClient(
                transport=VettedTransport(platform_addresses(settings)),
                timeout=KEY_TEST_WAITS,
                follow_redirects=False,
            ),
            addresses=platform_addresses(settings),
        )
    )
    jira_reads = system_jira(settings, keys, jira, platform_addresses(settings))
    editing = n8n_editing_of(settings)
    in_sandbox = editing == "sandbox"
    editor_url = settings.simulation.editor_url if settings.simulation is not None else None
    waker = None
    if settings.node_key is not None and box is not None:
        waker = N8nWaker(settings.n8n_base_url, settings.node_key, box, _n8n_http())
    confluence = confluence_pages(
        settings.confluence,
        keys,
        typed_address_client(settings, CONFLUENCE_TIMEOUT_SECONDS),
    )
    github = system_github(settings, keys, platform_addresses(settings))
    connections, channel = connections_for(
        settings, db, jira_reads, jira, channel, github, model_settings, confluence
    )
    agents.watch_model_calls(ModelUse(connections, model_settings))
    gateway = WriteGateway(db, [JiraWriteConnector(jira, db, site)])
    n8n = n8n_parts(settings, db, n8n_api)
    key_sweep = (
        None
        if n8n.drafts is None or keys is None
        else KeySweep(db, keys, n8n.drafts, platform_addresses(settings))
    )
    starts = (
        None
        if n8n.api is None
        else N8nStarts(db, n8n.api, settings.n8n_base_url, settings.start_secret, _n8n_http())
    )
    stop_cards = StopCards(
        teams_channel, settings.public_base_url, time_zone=settings.team_time_zone
    )
    orchestrator = Orchestrator(
        db,
        activity,
        N8nWebhooks(settings.n8n_base_url, path_for, _n8n_http()),
        channel,
        agents,
        gateway,
        mint,
        models=model_settings,
        people=people,
        public_base_url=settings.public_base_url,
        time_zone=settings.team_time_zone,
        waker=waker,
        landing=n8n.landing,
        starts=starts,
        stop_cards=stop_cards,
    )
    schedules = ScheduleBook(db)
    watch_facts = WatchFacts(db, jira, site.identity)
    software_page = f"{settings.public_base_url}/software"
    watchlist = Watchlist(
        db,
        watch_facts,
        schedules,
        settings.watchlist_jira_project,
        ProjectFinding(agents),
        None if n8n.drafts is None else OnN8n(n8n.drafts, watch_facts, software_page),
        time_zone=settings.team_time_zone,
    )
    await watchlist.adopt_ticket_project()
    simulation_model = SimulationModel(agents, connected_model(db, model_settings))
    simulation_client, simulations = simulations_for(settings, db, simulation_model)
    sandbox_staff = SandboxStaff(
        db, simulation_client if in_sandbox else None, box, editor_url if in_sandbox else None
    )

    people.changed = sandbox_staff.nudge
    use_case_simulations = UseCaseSimulations(db, simulations)
    system_keys = await system_keys_of(settings, db, keys, n8n_api, n8n.drafts, people)
    systems = WithTell(
        (
            HeldNow(deploy_systems(settings, n8n_keys(settings)))
            if system_keys is None
            else SystemsHeld(system_keys, deploy_systems(settings, n8n_keys(settings)))
        ),
        teams_setup,
    )
    teams_setup.serve(DeployTellRecords(db))
    await upgrade_teams(teams_setup)
    # DG14: what the team's keys reach, for the defaults a new draft copies in and the checks
    # before any version goes live (walk 6, M1).
    slack_keys = keys or SettingsKeys(
        {}
        if (slack := settings.n8n_keys.get("slack")) is None
        else {"slack": key_in_use("slack", slack)}
    )
    slack_channels = SlackChannels(
        slack_keys,
        OutsideClient(timeout=SLACK_WAITS, follow_redirects=False),
        OutsideClient(
            transport=VettedTransport(platform_addresses(settings)),
            timeout=SLACK_WAITS,
            follow_redirects=False,
        ),
    )
    # ADR 0067: one live check for checks before deploy and, in later steps, a run's start, the
    # daily check and an Approver's yes.
    live_checks = live_checks_for(
        settings,
        db,
        jira,
        jira_reads,
        confluence,
        None if system_keys is None else system_keys.access,
    )
    places = KeyPlaces(
        jira_reads,
        confluence,
        github,
        slack_channels,
        system_keys,
        systems.held,
        practice=None if simulation_client is None else simulation_client.practice_hosts,
        writes=LiveWrites(live_checks, settings.jira.issue_type),
    )
    builder = Builder(
        db,
        orchestrator,
        watchlist,
        settings.public_base_url,
        CardPlanning(db, model_settings, agents),
        schedules,
        orchestrator,
        n8n=n8n.drafts,
        github=github,
        writes=node_writes(settings),
        requests=orchestrator,
        open_runs=watch_facts,
        time_zone=settings.team_time_zone,
        keys=keys,
        simulations=use_case_simulations,
        tell=TellReachOf(teams_setup),
        reads=read_sources(jira_reads, confluence),
        systems=systems,
        addresses=platform_addresses(settings),
        places=places,
    )
    # Before any run can start: a run left on the shared run workflow, whose blocks are off, ends
    # first (E11), so the workflows it held back can move.
    log.info("ended on the shared run workflow: %s", await orchestrator.stop_old_engine_runs())
    if builder.moves is not None:
        # Before any run can start: a workflow n8n lost comes back first, then whatever is left on
        # the shared run workflow moves to its own (ENGINE-PLAN 2.6, E10).
        log.info("restored to n8n: %s", await builder.moves.restore_if_asked())
        log.info("moved to n8n: %s", await builder.moves.move_all())
    if builder.sweep is not None:
        builder.sweep.settles_with(teams_setup.settle)
        # This release's rules, such as a block the class file now turns off, grade every
        # workflow before any of its runs starts (ENGINE-PLAN E11). A look that fails here is
        # made again by the sweep every minute, until every version carries this release's mark.
        try:
            log.info("swept before any run: %s", await builder.sweep.sweep())
        except Exception:
            log.exception("could not sweep the workflows before any run")
    facts = builder.facts
    simulations.knows_agents_from(facts.known)
    if starts is not None:
        starts.check_versions_with(facts)
    sources = facts.sources
    tells = tell_outlets(settings, db, teams_setup)
    catalog = NodeCatalog(facts, sources, node_writes(settings))
    node_calls = NodeCalls(
        db,
        activity,
        agents,
        mint,
        catalog,
        facts,
        n8n.reads,
        sources,
        gateway.sites,
        model_settings,
        box=box,
        time_zone=settings.team_time_zone,
        gateway=gateway,
        tells=tells,
        failures=n8n.failures,
        switch=n8n.drafts,
        nudge=orchestrator.nudge,
        pinned=facts,
        stop_cards=stop_cards,
        refusals=keys,
    )
    orchestrator.serve_retries(node_calls)
    sandbox_lists = sandbox_lists_for(catalog, simulation_client, editing)
    request_channel = TeamsRequests(teams_setup)
    team_requests = TeamRequests(
        db, request_channel, orchestrator, activity, settings.public_base_url
    )
    deploy_approvals = DeployApprovals(
        db, teams_channel, people, settings.public_base_url, settings.team_time_zone
    )
    teams_setup.counts_deploys(deploy_approvals.waiting)
    nobody_answers = NobodyAnswers(db)
    home = Home(
        builder,
        orchestrator,
        people,
        team_requests,
        connections,
        watchlist,
        deploy_approvals,
        Unanswered(db),
        nobody_answers,
    )
    trace_scores = trace_scores_for(settings)
    # One fact for the card, the capabilities and the Planner's prompts (ADR 0054, PR 7).
    ready_here: tuple[PlatformReady, ...] = ("workflows.simulate",) if simulations.available else ()
    team_defaults = TeamDefaults(
        db, places, jira_projects(settings), settings.team_time_zone.key, people=people
    )
    await team_defaults.seed(settings.watchlist_jira_project)
    planner_tasks = TaskStates(db) if settings.planner_task_state else None
    drafted = DraftedWorkflows(
        db,
        WorkflowDrafting(db, model_settings, agents),
        deploy_approvals,
        facts,
        n8n.drafts,
        settings.public_base_url,
        settings.team_time_zone.key,
        slack_channels,
        # People edit a draft's copy in the sandbox n8n, never the platform's (ADR 0058, decision
        # 3), and only where its editor is linked.
        sandbox_staff,
        task_states=planner_tasks,
        simulations=simulations,
        sandbox=simulation_client,
        tell=TellReachOf(teams_setup),
        places=places,
        defaults=team_defaults,
        practice_jira_address=(
            jira_address(settings) if settings.practice_systems and settings.jira.practice else None
        ),
    )
    deploy_approvals.serve(drafted)
    home.counts_drafted(drafted.how_many_listed)
    home.reads_subjects(drafted.subjects)
    builder.reads_deploys_needing(home.deploys_needing)
    approval_control = ApprovalControl(db, people)
    deploys = Deploys(
        db,
        deploy_approvals,
        approval_control,
        people,
        BuilderTrials(builder, orchestrator),
        builder,
        systems,
        repository_ids=GitHubRepositoryIds(github),
        writes=places,
    )
    drafted.serve_deploys(deploys)
    since_it_worked = SinceItWorked(db, n8n.landing)
    drafted.serve_key_history(since_it_worked)
    home.reads_deploys(deploys.unanswered)
    live_check_rows = LiveCheckRows(db, deploys)
    live_check_daily = DailyLiveChecks(live_checks, live_check_rows, db.clock)
    # ADR 0067, sections 5 and 6: a run's first call, Run now before its start goes, and an
    # Approver's yes on a waiting run ask the live check of the record the run runs under.
    run_start_checks = RunStartChecks(live_checks, live_check_rows, db.clock, sign_ins=keys)
    node_calls.check_writes_with(run_start_checks)
    if starts is not None:
        starts.check_writes_with(run_start_checks)
    orchestrator.check_writes_with(run_start_checks)
    draft_tests = DraftTests(
        db, deploys, approval_control, systems, BuilderTrials(builder, orchestrator)
    )
    deploys.also_each_round(draft_tests.work_once)
    builder.serve_draft_tests(draft_tests)
    watchlist.carried = deploys.fill_missing
    if builder.moves is not None:
        builder.moves.carried = deploys.fill_missing
    planner_deploys = PlannerDeploys(
        db,
        deploy_approvals,
        deploys,
        builder,
        n8n.drafts,
        places=places,
        simulations=use_case_simulations,
    )
    builder.when_deleted(planner_deploys.deleted)
    builder.when_draft_changed(planner_deploys.draft_changed)
    drafted.serve_side(planner_deploys.side)
    redeploys = Redeploys(
        db,
        deploy_approvals,
        deploys,
        builder,
        systems,
        n8n.drafts,
        BuilderTurnsOnAgain(builder),
        places=places,
    )
    drafted.serve_side(redeploys.side)
    builder.serve_way_back(redeploys)
    builder.serve_going_back(deploys)
    stopped = StoppedReads(db, RunsInN8n(db, n8n.landing)) if settings.fix_real_reads else None
    fixes = Fixes(
        db,
        activity,
        RunsInN8n(db, n8n.landing),
        drafted,
        deploy_approvals,
        agents,
        ConnectedModel(connected_model(db, model_settings)),
        deploys,
        FixSettings(
            on=settings.fix_model,
            signing_key=settings.callback_signing_key,
            platform_url=settings.platform_internal_url,
        ),
        ExplainWordings(db, model_settings, agents),
        stopped,
    )
    drafted.serve_side(fixes)
    stop_cards.serve(fixes, facts)
    BesideDeploys(db, fixes, BuilderTries(builder), deploys)
    # A live workflow changes only through a sandbox copy n8n and Deploy to live (ADR 0058, decision
    # 5, and ADR 0061), so only where the sandbox's editor is linked.
    changes = Changes(
        db,
        deploy_approvals,
        sandbox_staff,
        simulation_client if in_sandbox else None,
        simulations,
        builder,
        deploys,
        settings.team_time_zone.key,
        places=places,
        schedules=schedules,
    )
    changes.when_draft_changed(planner_deploys.draft_changed)
    drafted.serve_side(changes)
    BesideDeploys(db, changes, BuilderTries(builder), deploys)
    uses_model = settings.simulation is not None and settings.simulation.uses_model
    refinements = Refinements(
        db,
        drafted,
        simulations,
        agents,
        ConnectedModel(connected_model(db, model_settings)),
        RefineSettings(
            on=uses_model,
            signing_key=settings.callback_signing_key,
            platform_url=settings.platform_internal_url,
        ),
    )
    drafted.serve_refinements(refinements)
    # Fix it for me when a change's practice cases fail (ADR 0055, amended 9 Dec 2026).
    change_refinements = ChangeRefinements(
        db,
        drafted,
        simulations,
        agents,
        ConnectedModel(connected_model(db, model_settings)),
        refinements.settings,
    )
    change_refinements.serve(changes)
    changes.serve_refinements(change_refinements)
    fix_layouts = FixLayouts(
        facts, n8n.drafts, settings.public_base_url, settings.team_time_zone.key
    )

    async def ticket_projects() -> Mapping[str, str] | None:
        # Check the account that would create a ticket, even when the separate read
        # key has a different scope. Never use the list cached for displaying settings.
        try:
            return {project.key: project.name for project in await jira.projects()}
        except JiraError:
            return None

    # Even after rollout stops, guard chats with an open plan and recover
    # existing receipts. Only a new chat may return to the earlier flow.
    lookup = DiscoveryLookup(
        builder,
        watchlist,
        github,
        ticket_projects,
        connections,
        approval_control,
        settings.team_time_zone.key,
        layout_ready=n8n.drafts is not None,
        routes=settings.planner_discovery_routes,
    )
    discovery = Discovery(
        DiscoveryStore(db),
        lookup,
        drafted,
        planner_tasks or TaskStates(db),
        settings.planner_discovery_operators,
        enabled=settings.planner_discovery and planner_tasks is not None,
    )
    return Services(
        settings=settings,
        db=db,
        activity_log=activity,
        orchestrator=orchestrator,
        node_calls=node_calls,
        builder=builder,
        planner_front=PlannerFront(
            PlannerAnswers(db, model_settings, agents, ready_here),
            builder,
            watchlist,
            CapabilityRegistry(agents),
            connections,
            PlannerFactsReader(watchlist, builder, home),
            scores=trace_scores,
            pseudonym_key=settings.trace_pseudonym_key,
            drafted=drafted,
            ready_here=ready_here,
            task_states=planner_tasks,
            approval_control=approval_control,
            discovery=discovery,
        ),
        cause_finder=RunCauses(db, model_settings, agents, RunsInN8n(db, n8n.landing)),
        simulation_model=simulation_model,
        drafted=drafted,
        simulations=simulations,
        use_case_simulations=use_case_simulations,
        simulation_client=simulation_client,
        fix_parts=FixParts(
            fix_layouts,
            simulation_client,
            simulation_model if uses_model else None,
            fixes,
            fixes,
            stopped,
        ),
        fixes=fixes,
        changes=changes,
        refine_parts=FixParts(
            fix_layouts,
            simulation_client,
            simulation_model if uses_model else None,
            None,
            refinements,
        ),
        refinements=refinements,
        change_refine_parts=FixParts(
            fix_layouts,
            simulation_client,
            simulation_model if uses_model else None,
            None,
            change_refinements,
        ),
        change_refinements=change_refinements,
        deploy_approvals=deploy_approvals,
        home=home,
        watchlist=watchlist,
        team_requests=team_requests,
        request_channel=request_channel,
        teams_setup=teams_setup,
        teams_stub=teams,
        jira=jira,
        jira_client=jira_client,
        jira_reads=jira_reads,
        practice_jira=practice_jira,
        model_settings=model_settings,
        connections=connections,
        people=people,
        confluence=confluence,
        github=github,
        sandbox_staff=sandbox_staff,
        sandbox_lists=sandbox_lists,
        trace_scores=trace_scores,
        ai_usage=AiUsage(
            ai_calls_for(settings),
            SavedDays(db),
            WorkflowsByRun(db, orchestrator),
            settings.team_time_zone,
            db.clock,
        ),
        old_traces=old_traces_for(settings, db, orchestrator),
        approval_control=approval_control,
        nobody_answers=nobody_answers,
        decision_records=DecisionRecords(
            db, activity, DeployDecisions(db), settings.team_time_zone
        ),
        deploys=deploys,
        planner_deploys=planner_deploys,
        redeploys=redeploys,
        live_checks=live_checks,
        live_check_daily=live_check_daily,
        what_changed=WhatChangedSince(db, since_it_worked, deploy_approvals, systems),
        copier=copier,
        cosmos=cosmos,
        waker=waker,
        n8n=n8n.api,
        starts=starts,
        in_n8n=(None if n8n.drafts is None else InN8nViews(db, people, RunsInN8n(db, n8n.landing))),
        keys=keys,
        system_keys=system_keys,
        sign_in_attempts=None
        if keys is None
        else sign_in_attempts_for(settings, db, keys, box, people),
        team_defaults=team_defaults,
        key_sweep=key_sweep,
        ended_tests=(
            None if n8n.api is None else EndedTestRuns(db, n8n.api, settings.n8n_execution_age)
        ),
        legacy_drain=(
            None
            if n8n_api is None or n8n.drafts is None or keys is None
            else LegacyN8nDrain(
                db,
                n8n_api,
                n8n.drafts,
                keys,
                settings.team_time_zone.key,
                platform_addresses(settings),
            )
        ),
    )


def n8n_keys(settings: Settings) -> dict[KeySystem, N8nKey]:
    """The keys Key Vault gives, and with none for Jira while the practice Jira serves, its
    browse-only account, so n8n's Jira block reads the practice Jira as it would a real one. n8n
    reaches it at its door, and platform-api asks it at its own address."""
    keys = dict(settings.n8n_keys)
    if "jira" not in keys and settings.jira.practice:
        url = f"{settings.platform_internal_url}/practice-jira"
        door = url if settings.blocks_api is None else f"{settings.blocks_api.url}/practice-jira"
        token = practice_reader_token(settings.callback_signing_key)
        data = {"domain": door, "personalAccessToken": token}
        keys["jira"] = N8nKey("jiraSoftwareServerPatApi", data, url)
    return keys


class Runner:
    def __init__(self, services: Services) -> None:
        self._services = services
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._services.orchestrator.run_forever(self._stop)),
            asyncio.create_task(self._services.node_calls.sweep_forever(self._stop)),
            asyncio.create_task(self_test.watch_forever(self._services.db, self._stop)),
        ]
        if (sweep := self._services.builder.sweep) is not None:
            self._tasks.append(asyncio.create_task(sweep.sweep_forever(self._stop)))
        if (moves := self._services.builder.moves) is not None:
            self._tasks.append(asyncio.create_task(moves.move_forever(self._stop)))
        if (key_sweep := self._services.key_sweep) is not None:
            self._tasks.append(asyncio.create_task(key_sweep.sweep_forever(self._stop)))
        if (sign_ins := self._services.sign_in_attempts) is not None:
            self._tasks.append(asyncio.create_task(sign_ins.sweep_forever(self._stop)))
        if (ended_tests := self._services.ended_tests) is not None:
            self._tasks.append(asyncio.create_task(ended_tests.sweep_forever(self._stop)))
        if (drain := self._services.legacy_drain) is not None:
            self._tasks.append(asyncio.create_task(drain.drain_forever(self._stop)))
        self._tasks.append(
            asyncio.create_task(self._services.connections.check_forever(self._stop))
        )
        self._tasks.append(
            asyncio.create_task(self._services.live_check_daily.check_forever(self._stop))
        )
        self._tasks.append(
            asyncio.create_task(self._services.deploy_approvals.work_forever(self._stop))
        )
        self._tasks.append(asyncio.create_task(self._services.deploys.work_forever(self._stop)))
        if (fixes := self._services.fixes) is not None:
            self._tasks.append(asyncio.create_task(fixes.work_forever(self._stop)))
        if (changes := self._services.changes) is not None and changes.offered:
            self._tasks.append(asyncio.create_task(changes.work_forever(self._stop)))
        if (copies := self._services.drafted.copies).available:
            self._tasks.append(asyncio.create_task(copies.sweep_forever(self._stop)))
        if (sandbox_staff := self._services.sandbox_staff).offered:
            self._tasks.append(asyncio.create_task(sandbox_staff.settle_forever(self._stop)))
        if (sandbox_lists := self._services.sandbox_lists) is not None:
            self._tasks.append(asyncio.create_task(sandbox_lists.send_forever(self._stop)))
        if (old_traces := self._services.old_traces) is not None:
            self._tasks.append(asyncio.create_task(old_traces.clean_forever(self._stop)))

    async def stop(self) -> None:
        self._stop.set()
        self._services.orchestrator.nudge()
        self._services.sandbox_staff.nudge()
        self._services.deploy_approvals.nudge()
        self._services.deploys.nudge()
        # A simulation takes minutes. Past its limit an unfinished one shows as not finished.
        self._services.simulations.cancel()
        await self._services.drafted.settle()
        for task in self._tasks:
            await task
        await self._services.teams_setup.poster.close()
        if self._services.waker is not None:
            await self._services.waker.close()
        if self._services.starts is not None:
            await self._services.starts.close()
        if self._services.keys is not None:
            await self._services.keys.close()
        if self._services.n8n is not None:
            await self._services.n8n.close()
        if self._services.simulation_client is not None:
            await self._services.simulation_client.close()
        await self._services.trace_scores.close()
        await self._services.ai_usage.close()
        if self._services.old_traces is not None:
            await self._services.old_traces.close()
        if self._services.copier is not None:
            await self._services.copier.stop()
        await self._services.activity_log.stop()
        await self._services.jira_client.aclose()
        await self._services.jira_reads.close()
        await self._services.confluence.close()
        if self._services.cosmos is not None:
            await self._services.cosmos.close()
        await self._services.github.close()
        await self._services.db.close()
