import hashlib
import hmac
import logging
import os
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Protocol, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.security import APIKeyHeader

from agent_runtime.abilities import CAPABILITY_LIST, not_ready_here
from agent_runtime.addresses import AddressPolicy
from agent_runtime.answers import ANSWER_TIMEOUT_SECONDS, TaskRead, answer_task, check_one_part
from agent_runtime.call_failures import noting
from agent_runtime.card_runner import CardRunner
from agent_runtime.catalogue import IN_THE_IMAGE, Catalogue, CatalogueUnusable, load
from agent_runtime.confluence import ConfluenceReaderFor, PlatformConfluenceFor, no_confluence
from agent_runtime.contract import (
    AgentCard,
    AgentCards,
    AgentEvent,
    AgentEventPost,
    AnswerRequest,
    AnswerResult,
    CapabilityList,
    CardsInputs,
    CauseRequest,
    CauseResult,
    CheckPartRequest,
    CheckPartResult,
    ChooseRequest,
    ChooseResult,
    ConnectRequest,
    ConnectResult,
    DraftRequest,
    DraftResult,
    DraftStage,
    ExplainWordingRequest,
    ExplainWordingResult,
    FindSoftwareRequest,
    FindSoftwareResult,
    GitHubCheckResult,
    Health,
    InputKind,
    ModelAccess,
    ModelProblem,
    ModelTestResult,
    ScenarioExplainRequest,
    ScenarioExplainResult,
    ScenarioWriteRequest,
    ScenarioWriteResult,
    TaskError,
    TaskFailed,
    TaskRequest,
    TaskResult,
    ToolList,
    WorkflowDraftRequest,
    WorkflowDraftResult,
)
from agent_runtime.discovery import discovery_context, discovery_turn, general_reading
from agent_runtime.draft_stream import DRAFT_STREAM, draft_stream
from agent_runtime.drafter_knowledge import Knowledge, KnowledgeAt, N8nMcp, knowledge_at
from agent_runtime.drafting import choose_agents, draft_card
from agent_runtime.events import Clock, EventLog, EventSink
from agent_runtime.explain_wording import reword
from agent_runtime.find_software import SoftwareFinder
from agent_runtime.fixing.starter import (
    FixAccepted,
    FixStart,
    RefineStart,
    Starter,
    run_fix,
    run_refinement,
)
from agent_runtime.github import GitHubConnection, GitHubReleaseSource
from agent_runtime.guarded import GuardedModels
from agent_runtime.jira import JiraReaderFor, PlatformJiraFor, no_jira
from agent_runtime.metrics import (
    CountRequests,
    MetricsPage,
    MetricsPort,
    OfflineAnswers,
    RequestTimes,
    page_registry,
)
from agent_runtime.model_access import ModelProbe, chat_for, summarizer_for
from agent_runtime.model_calls import MODEL_CALLS_HEADER, seen
from agent_runtime.monitoring.langfuse_tracing import LangfuseSettings, LangfuseTracing
from agent_runtime.monitoring.masking import Masker
from agent_runtime.monitoring.tracing import NoTracing, Traced, Tracing
from agent_runtime.origins import Origin, origin_of, parse_origin_list
from agent_runtime.planner import FixedPlanner, Planner, run_cards, run_task
from agent_runtime.planner_led import PLANNER_MODES, PlannerMode, led
from agent_runtime.platform_github import PlatformGitHubFor, no_github
from agent_runtime.registries import (
    DEFAULT_MAVEN_BASE,
    DEFAULT_NPM_BASE,
    MavenCentralSource,
    NpmRegistrySource,
)
from agent_runtime.release_source import ReleasesFor, ReleaseSource
from agent_runtime.request_cause import OutsideClient
from agent_runtime.run_time_edit import run_time_edit
from agent_runtime.scenario_explaining import explain_failures
from agent_runtime.scenario_writing import write_scenarios
from agent_runtime.summary import (
    ChatFor,
    ModelSummarizer,
    Recorder,
    Summarizer,
    TemplateSummarizer,
    model_factory,
)
from agent_runtime.task_state import task_state
from agent_runtime.tools import tool_list, value_problem
from agent_runtime.troubleshooting import find_cause
from agent_runtime.turn_time import TurnClock
from agent_runtime.version_checker import VersionChecker
from agent_runtime.vulnerabilities import (
    DEFAULT_NVD_BASE,
    DEFAULT_OSV_BASE,
    AdvisoryReader,
    Nvd,
    Osv,
)
from agent_runtime.workflow_drafter import DEFAULT_DRAFTER_MODEL, drafting

log = logging.getLogger(__name__)

CALLBACK_TIMEOUT_SECONDS = 2.0
DEFAULT_GITHUB_API_BASE = "https://api.github.com"
TOKEN_HEADER = "X-Callback-Token"
KEY_HEADER = "X-Agent-Key"

AGENT_CARDS = AgentCards(
    agents=[
        AgentCard(
            id="planner",
            display="Planner",
            description="Reads the task and decides which specialist agents to bring in.",
            capabilities=["plan a task", "bring in specialists", "hand proposals to the platform"],
        ),
        AgentCard(
            id="version_checker",
            display="Version checker",
            description="Reads the newest version of each watched software from GitHub "
            "releases, Maven Central or npm, compares it with the version the team runs, and "
            "suggests an upgrade ticket for each one that is behind. For a Maven Central or npm "
            "package whose version someone gave, it also looks up known vulnerabilities in "
            "that version.",
            capabilities=[
                "read GitHub releases",
                "read Maven Central and npm versions",
                "look up known vulnerabilities in OSV and NVD",
                "compare with the version the team runs",
                "suggest upgrade tickets",
            ],
        ),
    ]
)


MODEL_NEEDED = TaskError(
    type="ModelNeeded",
    message="Connect an AI model in Settings to run agents.",
    retryable=False,
)
NO_MODEL = ModelProblem(reason="failed", message="No AI model is connected.")


def utc_now() -> datetime:
    return datetime.now(UTC)


class SettingsError(ValueError):
    pass


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise SettingsError(f"{name} must be set")
    return value


def _platform_jira_url(env: Mapping[str, str], origins: frozenset[Origin]) -> str | None:
    """Where the Jira and Confluence tools read, through the platform (ADR 0035). Each read
    carries the task's callback token, so the address must be one the callbacks may go to."""
    if env.get("PRACTICE_JIRA_URL", "").strip():
        raise SettingsError("PRACTICE_JIRA_URL is now PLATFORM_JIRA_URL. Rename the setting.")
    url = env.get("PLATFORM_JIRA_URL", "").strip()
    if not url:
        return None
    if origin_of(url) not in origins:
        raise SettingsError(
            "PLATFORM_JIRA_URL must be at one of CALLBACK_ALLOWED_ORIGINS, because the Jira "
            "tools send each task’s callback token there"
        )
    return url


LANGFUSE_NAMES: Final = ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL")


def _langfuse(env: Mapping[str, str]) -> LangfuseSettings | None:
    public_key, secret_key, base_url = (env.get(name, "").strip() for name in LANGFUSE_NAMES)
    if not (public_key or secret_key or base_url):
        return None
    missing = [name for name in LANGFUSE_NAMES if not env.get(name, "").strip()]
    if missing:
        raise SettingsError(
            f"{' and '.join(missing)} must be set too. Set all three Langfuse settings, or none."
        )
    address = urlsplit(base_url)
    on_the_stack = address.scheme == "http" and "." not in (address.hostname or ".")
    if not (on_the_stack or (address.scheme == "https" and address.hostname)):
        raise SettingsError(
            "LANGFUSE_BASE_URL must be an https address, or http to a service on the stack"
        )
    return LangfuseSettings(
        public_key=public_key,
        secret_key=secret_key,
        base_url=base_url,
        environment=env.get("LANGFUSE_TRACING_ENVIRONMENT", "").strip() or None,
        release=env.get("LANGFUSE_RELEASE", "").strip() or None,
    )


def _planner_mode(env: Mapping[str, str]) -> PlannerMode:
    named = env.get("PLANNER_MODE", "").strip() or "rules"
    for mode in PLANNER_MODES:
        if named == mode:
            return mode
    raise SettingsError(f"PLANNER_MODE must be one of {', '.join(PLANNER_MODES)}")


TASK_STATE_SETTINGS: Final = ("off", "on")


def _task_state(env: Mapping[str, str]) -> bool:
    named = env.get("PLANNER_TASK_STATE", "").strip().casefold() or "on"
    if named not in TASK_STATE_SETTINGS:
        raise SettingsError(f"PLANNER_TASK_STATE must be one of {', '.join(TASK_STATE_SETTINGS)}")
    return named == "on"


PLANNER_READ_TIMEOUT_RANGE: Final = (1.0, 25.0)
"""The shortest and longest the Planner's reading of a task may wait. Every call of a turn waits at
most for what is left of the turn's 32 seconds (`turn_time`), so a long reading leaves less time
for the question lane, the free reply and the verifier, which then fall back."""


def planner_read_timeout(env: Mapping[str, str]) -> float:
    raw = env.get("PLANNER_READ_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return ANSWER_TIMEOUT_SECONDS
    low, high = PLANNER_READ_TIMEOUT_RANGE
    try:
        seconds = float(raw)
    except ValueError as not_a_number:
        raise SettingsError("PLANNER_READ_TIMEOUT_SECONDS must be a number of seconds.") from (
            not_a_number
        )
    if not low <= seconds <= high:
        raise SettingsError(f"PLANNER_READ_TIMEOUT_SECONDS must be between {low:g} and {high:g}.")
    return seconds


def _drafter_knowledge(env: Mapping[str, str]) -> KnowledgeAt | None:
    try:
        return knowledge_at(env)
    except ValueError as unusable:
        raise SettingsError(str(unusable)) from unusable


SHORTEST_METRICS_KEY: Final = 32


def metrics_key_from_env(env: Mapping[str, str]) -> str | None:
    """WAB_METRICS_KEY opens the metrics page (ADR 0073). Without it, that port stays shut."""
    key = env.get("WAB_METRICS_KEY", "").strip()
    if key and len(key) < SHORTEST_METRICS_KEY:
        raise SettingsError(f"WAB_METRICS_KEY needs at least {SHORTEST_METRICS_KEY} characters")
    return key or None


def _nvd_key(env: Mapping[str, str]) -> str | None:
    key = env.get("NVD_API_KEY", "").strip()
    if not all(33 <= ord(character) < 127 for character in key):
        raise SettingsError(
            "NVD_API_KEY holds a space, a line break or a character that is not a plain "
            "letter, digit or symbol. Paste the key again."
        )
    return key or None


@dataclass(frozen=True)
class Sources:
    """Where the Version checker reads, besides GitHub (ADR 0025). Each has a default on the
    open internet. Inside DevNet each needs an allowed route or an internal mirror."""

    maven_base: str = DEFAULT_MAVEN_BASE
    npm_base: str = DEFAULT_NPM_BASE
    osv_base: str = DEFAULT_OSV_BASE
    nvd_base: str = DEFAULT_NVD_BASE
    nvd_api_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Sources:
        return cls(
            maven_base=env.get("MAVEN_REPO_BASE") or DEFAULT_MAVEN_BASE,
            npm_base=env.get("NPM_REGISTRY_BASE") or DEFAULT_NPM_BASE,
            osv_base=env.get("OSV_API_BASE") or DEFAULT_OSV_BASE,
            nvd_base=env.get("NVD_API_BASE") or DEFAULT_NVD_BASE,
            nvd_api_key=_nvd_key(env),
        )


@dataclass(frozen=True)
class Settings:
    agent_api_key: str
    callback_allowed_origins: frozenset[Origin]
    github_api_base: str
    """GITHUB_API_BASE. Only the Planner's software search and the GitHub connection check read
    GitHub here, with no token, so only public repositories (the Fable review of DG13, minor 5).
    A workflow's agents read GitHub through the platform, with GitHub's System key
    (platform_github, DG13)."""
    summary_model: str | None
    model_base_url: str | None
    model_api_key: str | None
    model_private_hosts: frozenset[str] = frozenset()
    platform_jira_url: str | None = None
    """PLATFORM_JIRA_URL: platform-api's address, where the agents read Jira, Confluence and GitHub
    for a task. None reads none of them."""
    sources: Sources = field(default_factory=Sources)
    free_reply: bool = True
    """PLANNER_FREE_REPLY=off gives every dead end the fixed fallback, with no model call
    (ADR 0047)."""
    verifier_model: str | None = None
    """PLANNER_VERIFIER_MODEL: the model the free reply's verifier runs on, through the same
    connection. None runs it on the connected model, the Planner's own (ADR 0048)."""
    langfuse: LangfuseSettings | None = None
    """Where traces go. None keeps tracing off (ADR 0050)."""
    planner_mode: PlannerMode = "rules"
    """PLANNER_MODE: rules, today's Planner and the default, or ai_led, where the model leads
    through checked tools on top of the rules (ADR 0049)."""
    task_state: bool = True
    """Keep the current task through questions and corrections by default (ADR 0083).
    PLANNER_TASK_STATE=off on both services restores the previous single-turn context."""
    planner_read_timeout: float = ANSWER_TIMEOUT_SECONDS
    """PLANNER_READ_TIMEOUT_SECONDS: how long the Planner's reading of the task waits for the
    model. 8 seconds fits a cloud model; a model the team hosts itself can take longer on the same
    answer."""
    drafter_model: str = DEFAULT_DRAFTER_MODEL
    """DRAFTER_MODEL: the model the workflow drafter runs on, through the same connection as the
    Planner's (ADR 0051, section 7)."""
    n8n_catalogue: Path = IN_THE_IMAGE
    """N8N_CATALOGUE: where the catalogue of n8n's blocks is. The image carries it."""
    drafter_knowledge: KnowledgeAt | None = None
    """DRAFTER_KNOWLEDGE_URL and DRAFTER_KNOWLEDGE_TOKEN: where n8n-mcp answers the drafter's
    knowledge tools. None keeps the drafter as it was (ADR 0060)."""
    metrics_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Self:
        api_key = _required(env, "AGENT_API_KEY")
        raw_origins = _required(env, "CALLBACK_ALLOWED_ORIGINS")
        try:
            origins = parse_origin_list(raw_origins)
        except ValueError as bad_origins:
            raise SettingsError(f"CALLBACK_ALLOWED_ORIGINS: {bad_origins}") from bad_origins
        return cls(
            agent_api_key=api_key,
            callback_allowed_origins=origins,
            github_api_base=env.get("GITHUB_API_BASE") or DEFAULT_GITHUB_API_BASE,
            summary_model=env.get("AGENT_SUMMARY_MODEL") or None,
            model_base_url=env.get("AGENT_MODEL_BASE_URL") or None,
            model_api_key=env.get("AGENT_MODEL_API_KEY") or None,
            model_private_hosts=frozenset(
                host.strip().lower()
                for host in env.get("AGENT_MODEL_PRIVATE_HOSTS", "").split(",")
                if host.strip()
            ),
            platform_jira_url=_platform_jira_url(env, origins),
            sources=Sources.from_env(env),
            free_reply=env.get("PLANNER_FREE_REPLY", "").strip().casefold() != "off",
            verifier_model=env.get("PLANNER_VERIFIER_MODEL", "").strip() or None,
            langfuse=_langfuse(env),
            planner_mode=_planner_mode(env),
            task_state=_task_state(env),
            planner_read_timeout=planner_read_timeout(env),
            drafter_model=env.get("DRAFTER_MODEL", "").strip() or DEFAULT_DRAFTER_MODEL,
            n8n_catalogue=Path(env.get("N8N_CATALOGUE", "").strip() or IN_THE_IMAGE),
            drafter_knowledge=_drafter_knowledge(env),
            metrics_key=metrics_key_from_env(env),
        )

    @property
    def address_policy(self) -> AddressPolicy:
        return AddressPolicy(listed_hosts=self.model_private_hosts)


class Callbacks(Protocol):
    def sink_for(self, request: TaskRequest) -> EventSink: ...


class HttpCallbacks:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._client = OutsideClient(
            transport=transport, timeout=CALLBACK_TIMEOUT_SECONDS, follow_redirects=False
        )

    def sink_for(self, request: TaskRequest) -> EventSink:
        def post(event: AgentEvent) -> None:
            body = AgentEventPost(task_id=request.task_id, event=event)
            try:
                response = self._client.post(
                    request.callback.url,
                    content=body.model_dump_json(),
                    headers={
                        "Content-Type": "application/json",
                        TOKEN_HEADER: request.callback.token,
                    },
                )
                if response.status_code >= 300:
                    log.warning(
                        "callback for task %s answered %s", request.task_id, response.status_code
                    )
            except httpx.HTTPError as error:
                log.warning(
                    "callback for task %s failed: %s", request.task_id, type(error).__name__
                )

        return post


type SummarizerFor = Callable[[ModelAccess], Summarizer]
# The chat model an agent runs on: the one in the request, else the runtime's own, else none.
type ChatSource = Callable[[ModelAccess | None], ChatFor | None]


def _summarizer_under_default_policy(access: ModelAccess) -> Summarizer:
    policy = AddressPolicy()
    return summarizer_for(access, policy, GuardedModels(policy))


def _chat_under_default_policy(access: ModelAccess | None) -> ChatFor | None:
    if access is None:
        return None
    policy = AddressPolicy()
    return chat_for(access, policy, GuardedModels(policy))


class GitHubCheck(Protocol):
    def check(self) -> GitHubCheckResult: ...


def _anonymous_github() -> GitHubCheck:
    return GitHubConnection(DEFAULT_GITHUB_API_BASE)


@dataclass(frozen=True)
class Runtime:
    checker: VersionChecker
    planner: Planner
    clock: Clock
    callbacks: Callbacks
    summarizer_for: SummarizerFor = field(default=_summarizer_under_default_policy)
    cards: CardRunner | None = None
    chat_source: ChatSource = field(default=_chat_under_default_policy)
    github: GitHubCheck = field(default_factory=_anonymous_github)
    finder: SoftwareFinder | None = None
    knowledge: Knowledge | None = None
    """n8n-mcp, for the workflow drafter's knowledge tools (ADR 0060)."""


def build_summarizer(settings: Settings) -> Summarizer:
    if settings.summary_model:
        factory = model_factory(settings.model_base_url, settings.model_api_key)
        return ModelSummarizer(settings.summary_model, factory=factory)
    return TemplateSummarizer()


def build_runtime(settings: Settings) -> Runtime:
    policy = settings.address_policy
    models = GuardedModels(policy)

    def summarizer_under_policy(access: ModelAccess) -> Summarizer:
        return summarizer_for(access, policy, models)

    def chat_source(access: ModelAccess | None) -> ChatFor | None:
        if access is not None:
            return chat_for(access, policy, models)
        if settings.summary_model:
            name = settings.summary_model

            def from_settings(timeout: float):
                factory = model_factory(
                    settings.model_base_url, settings.model_api_key, timeout=timeout
                )
                return factory(name)

            return from_settings
        return None

    platform = settings.platform_jira_url
    jira_for: JiraReaderFor = PlatformJiraFor(platform) if platform else no_jira
    github_for: ReleasesFor = PlatformGitHubFor(platform) if platform else no_github
    confluence_for: ConfluenceReaderFor = (
        PlatformConfluenceFor(platform) if platform else no_confluence
    )
    found = settings.sources
    registries: dict[str, ReleaseSource] = {
        "maven": MavenCentralSource(found.maven_base),
        "npm": NpmRegistrySource(found.npm_base),
    }
    advisories = AdvisoryReader(
        Osv(found.osv_base), Nvd(found.nvd_base, api_key=found.nvd_api_key), sleep=time.sleep
    )
    return Runtime(
        checker=VersionChecker(
            github_for,
            build_summarizer(settings),
            sleep=time.sleep,
            registries=registries,
            advisories=advisories,
        ),
        planner=FixedPlanner(),
        clock=utc_now,
        callbacks=HttpCallbacks(),
        summarizer_for=summarizer_under_policy,
        cards=CardRunner(github_for, jira_for, sleep=time.sleep, confluence_for=confluence_for),
        chat_source=chat_source,
        github=GitHubConnection(settings.github_api_base),
        finder=SoftwareFinder(GitHubReleaseSource(settings.github_api_base), registries),
        knowledge=N8nMcp(settings.drafter_knowledge) if settings.drafter_knowledge else None,
    )


class ModelChecks(Protocol):
    def connect(self, request: ConnectRequest) -> ConnectResult: ...

    def test(self, access: ModelAccess, record: Recorder) -> ModelTestResult: ...


class TaskIdReused(Exception):
    pass


def fingerprint(request: TaskRequest) -> str:
    # The model is left out: a key replaced between two tries of one task is the same task.
    return hashlib.sha256(request.model_dump_json(exclude={"model"}).encode()).hexdigest()


# In memory: results are lost on restart and the dict grows with every task id.
class TaskStore:
    def __init__(self) -> None:
        self._results: dict[str, tuple[str, TaskResult]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def run_once(self, request: TaskRequest, run: Callable[[], TaskResult]) -> TaskResult:
        digest = fingerprint(request)
        with self._guard:
            lock = self._locks.setdefault(request.task_id, threading.Lock())
        with lock:
            if request.task_id not in self._results:
                self._results[request.task_id] = (digest, run())
            stored_digest, result = self._results[request.task_id]
            if stored_digest != digest:
                raise TaskIdReused(request.task_id)
            return result


class CatalogueSource:
    """The catalogue of n8n's blocks, read on the first draft and kept. A catalogue that can't
    be used is read again on the next draft, so the error stays until the file is fixed."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._read: Catalogue | None = None
        self._lock = threading.Lock()

    def get(self) -> Catalogue:
        with self._lock:
            if self._read is None:
                self._read = load(self._path)
            return self._read


def _tracing_for(settings: Settings) -> Tracing:
    if settings.langfuse is None:
        return NoTracing()
    return LangfuseTracing(settings.langfuse, Masker.from_env(os.environ))


def create_app(
    settings: Settings | None = None,
    runtime: Runtime | None = None,
    models: ModelChecks | None = None,
    tracing: Tracing | None = None,
    fixes: Starter | None = None,
) -> FastAPI:
    config = settings or Settings.from_env(os.environ)
    active = runtime or build_runtime(config)
    traces = tracing or _tracing_for(config)
    probe = models or ModelProbe(config.address_policy)
    store = TaskStore()
    catalogues = CatalogueSource(config.n8n_catalogue)

    def traced_chats(traced: Traced) -> Callable[[ModelAccess], ChatFor | None]:
        def chats(access: ModelAccess) -> ChatFor | None:
            chat = active.chat_source(access)
            return traced.models(chat) if chat else None

        return chats

    def fix(body: FixStart) -> None:
        with traces.job("fix", body.model.api_key, body.token, session=body.run_id) as traced:
            run_fix(body, traced_chats(traced), config.drafter_model, catalogues.get)

    def refine(body: RefineStart) -> None:
        with traces.job(
            "refinement", body.model.api_key, body.token, session=body.drafted_id
        ) as traced:
            run_refinement(body, traced_chats(traced), config.drafter_model, catalogues.get)

    starter = fixes or Starter(fix, refine=refine)
    app = FastAPI(title="Agent API", version="0.1.0")
    expected_key = config.agent_api_key.encode()

    @app.middleware("http")
    async def tell_what_the_model_calls_found(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        with seen() as calls:
            request.state.model_calls = calls
            response = await call_next(request)
        found = calls.found()
        if found is not None:
            response.headers[MODEL_CALLS_HEADER] = str(found)
        return response

    offline_answers: OfflineAnswers | None = None
    if config.metrics_key is not None:
        # Added last, so they sit outside the rest: each request is counted once it has ended.
        registry = page_registry()
        offline_answers = OfflineAnswers(registry)
        app.add_middleware(CountRequests, times=RequestTimes(registry))
        app.add_middleware(MetricsPort, page=MetricsPage(config.metrics_key, registry))

    key_header = APIKeyHeader(name=KEY_HEADER, auto_error=False)

    def require_key(supplied: str | None = Depends(key_header)) -> None:
        if not hmac.compare_digest((supplied or "").encode(), expected_key):
            raise HTTPException(status_code=401, detail="Missing or wrong agent key")

    @app.post("/v1/tasks", dependencies=[Depends(require_key)])
    def post_task(body: TaskRequest) -> TaskResult:
        if origin_of(body.callback.url) not in config.callback_allowed_origins:
            raise HTTPException(status_code=422, detail="callback.url is not at an allowed origin")

        if isinstance(body.inputs, CardsInputs):
            return post_cards_task(body, body.inputs)

        checker = active.checker
        if body.model is not None:
            checker = checker.with_summarizer(active.summarizer_for(body.model))

        def run() -> TaskResult:
            events = EventLog(active.clock, active.callbacks.sink_for(body))
            if not checker.asks_a_model:
                return run_task(body, active.planner, checker, events)
            with traces.run(body) as traced:
                return run_task(body, active.planner, checker.recorded(traced.models), events)

        try:
            return store.run_once(body, run)
        except TaskIdReused as reused:
            raise HTTPException(
                status_code=409, detail="task_id was already used with a different request"
            ) from reused

    def post_cards_task(body: TaskRequest, inputs: CardsInputs) -> TaskResult:
        runner = active.cards
        if runner is None:
            raise HTTPException(status_code=501, detail="this runtime does not run agent cards")
        for agent in inputs.agents:
            kinds: dict[str, InputKind] = {item.name: item.kind for item in agent.card.inputs}
            for name, value in agent.values.items():
                if value_problem(kinds[name], value) is not None:
                    raise HTTPException(
                        status_code=422, detail=f"the value of {name} does not fit its kind"
                    )
        chat = active.chat_source(body.model)
        if chat is None:
            # Not stored: the same task id can run once a model is connected.
            return TaskFailed(task_id=body.task_id, error=MODEL_NEEDED, events=[])
        today = active.clock().astimezone(ZoneInfo(body.time_zone)).date()

        def run() -> TaskResult:
            events = EventLog(active.clock, active.callbacks.sink_for(body))
            with traces.run(body) as traced:
                return run_cards(
                    body, inputs, active.planner, runner, traced.models(chat), today, events
                )

        try:
            return store.run_once(body, run)
        except TaskIdReused as reused:
            raise HTTPException(
                status_code=409, detail="task_id was already used with a different request"
            ) from reused

    @app.get("/v1/tools", dependencies=[Depends(require_key)])
    def list_tools() -> ToolList:
        return tool_list()

    @app.get("/v1/capabilities", dependencies=[Depends(require_key)])
    def list_capabilities() -> CapabilityList:
        return CAPABILITY_LIST

    @app.post("/v1/cards/draft", dependencies=[Depends(require_key)])
    def draft(body: DraftRequest) -> DraftResult:
        chat = active.chat_source(body.model)
        if chat is None:
            return NO_MODEL
        with traces.job("agent-draft", body.model.api_key) as traced:
            return draft_card(body, traced.models(chat))

    @app.post("/v1/planner/choose", dependencies=[Depends(require_key)])
    def choose(body: ChooseRequest) -> ChooseResult:
        chat = active.chat_source(body.model)
        if chat is None:
            return NO_MODEL
        with traces.job("agent-choice", body.model.api_key) as traced:
            return choose_agents(body, traced.models(chat))

    def verifier_for(access: ModelAccess) -> ChatFor | None:
        """The verifier's model, PLANNER_VERIFIER_MODEL through the same connection, or None for
        the connected model itself."""
        named = config.verifier_model
        return active.chat_source(access.model_copy(update={"model": named})) if named else None

    @app.post("/v1/planner/answer", dependencies=[Depends(require_key)])
    def answer(body: AnswerRequest) -> AnswerResult:
        chat = active.chat_source(body.model)
        if chat is None:
            return NO_MODEL
        verifier = verifier_for(body.model) or chat
        clock = TurnClock()
        with (
            not_ready_here(body.not_ready_here),
            task_state(config.task_state),
            traces.turn(body) as turn,
            noting() as failed,
        ):
            traced, verify = clock.bound(turn.models(chat)), clock.bound(turn.models(verifier))
            context = discovery_context(body)
            if context and (reading := discovery_turn(body, context, traced)):
                result, fell_back = reading, None
            elif config.planner_mode == "ai_led":
                done = led(body, traced, verify_with=verify)
                result, fell_back = done.result, done.fell_back
            else:
                result = answer_task(
                    body,
                    traced,
                    config.free_reply,
                    verify_with=verify,
                    read_timeout=config.planner_read_timeout,
                )
                fell_back = None
            if context and context.plan is None:
                result = general_reading(result, body.task, context.zone)
            turn.answered(result, fell_back)
        if isinstance(result, ModelProblem):
            # Only a failed reading ends a turn in a model problem: every later call has a fallback.
            cause = failed.last_of(TaskRead.__name__) or "ours"
            if offline_answers is not None:
                offline_answers.add(cause)
            said = f"the offline answer, {result.reason}, {cause}"
        else:
            said = f"answered {result.answer.kind}"
        log.info(
            "Planner turn (%s) took %.1f s and %d model calls: %s",
            config.planner_mode,
            clock.elapsed(),
            clock.calls,
            said,
        )
        return result

    @app.post("/v1/workflows/explain", dependencies=[Depends(require_key)])
    def explain_wording(body: ExplainWordingRequest) -> ExplainWordingResult:
        chat = active.chat_source(body.model)
        if chat is None:
            return NO_MODEL
        verifier = verifier_for(body.model) or chat
        with traces.job("workflow-explain", body.model.api_key) as traced:
            return reword(body, traced.models(chat), verify_with=traced.models(verifier))

    @app.post("/v1/troubleshooter/cause", dependencies=[Depends(require_key)])
    def troubleshooter_cause(body: CauseRequest) -> CauseResult:
        chat = active.chat_source(body.model)
        if chat is None:
            return NO_MODEL
        with traces.job("stop-cause", body.model.api_key) as traced:
            return find_cause(body, traced.models(chat))

    @app.post("/v1/simulation/scenarios", dependencies=[Depends(require_key)])
    def simulation_scenarios(body: ScenarioWriteRequest) -> ScenarioWriteResult:
        chat = active.chat_source(body.model)
        if chat is None:
            return NO_MODEL
        with traces.job("practice-cases", body.model.api_key) as traced:
            return write_scenarios(body, traced.models(chat))

    @app.post("/v1/simulation/explain", dependencies=[Depends(require_key)])
    def simulation_explain(body: ScenarioExplainRequest) -> ScenarioExplainResult:
        chat = active.chat_source(body.model)
        if chat is None:
            return NO_MODEL
        with traces.job("practice-explain", body.model.api_key) as traced:
            return explain_failures(body, traced.models(chat))

    @app.post(
        "/v1/workflows/draft",
        dependencies=[Depends(require_key)],
        response_model=WorkflowDraftResult,
        response_model_exclude={"missing"},
    )
    def draft_a_workflow(
        body: WorkflowDraftRequest, request: Request
    ) -> WorkflowDraftResult | StreamingResponse:
        try:
            catalogue = catalogues.get()
        except CatalogueUnusable as unusable:
            log.error("drafter: %s", unusable)
            raise HTTPException(status_code=503, detail=str(unusable)) from unusable

        def run(
            report: Callable[[DraftStage], None], go_on: Callable[[], bool]
        ) -> WorkflowDraftResult:
            report("reading_request")
            if config.task_state and (alone := run_time_edit(body, catalogue)) is not None:
                report("checking_plan")
                log.info("drafter: code moved only the run time, with no model")
                return alone
            drafter = body.model.model_copy(update={"model": config.drafter_model})
            chat = active.chat_source(drafter)
            knowledge = active.knowledge
            if knowledge is not None and not knowledge.matches(catalogue):
                knowledge = None
            if chat is None:
                return NO_MODEL
            with traces.job("workflow-draft", body.model.api_key) as traced:
                return drafting(
                    body,
                    traced.models(chat),
                    catalogue,
                    knowledge=knowledge,
                    report=report,
                    go_on=go_on,
                )[0]

        if request.headers.get("accept", "").lower() == DRAFT_STREAM:
            return StreamingResponse(
                draft_stream(run, request.state.model_calls), media_type=DRAFT_STREAM
            )
        return run(lambda _: None, lambda: True)

    @app.post("/v1/fixes", status_code=202, dependencies=[Depends(require_key)])
    def start_a_fix(body: FixStart) -> FixAccepted:
        """Runs a fix platform-api started (ADR 0055, PR 6), once for its fix id, and answers at
        once. The fix's token goes only to an allowed origin."""
        if origin_of(body.platform_url) not in config.callback_allowed_origins:
            raise HTTPException(status_code=422, detail="platform_url is not at an allowed origin")
        return starter.start(body)

    @app.post("/v1/refinements", status_code=202, dependencies=[Depends(require_key)])
    def start_a_refinement(body: RefineStart) -> FixAccepted:
        """Runs a refinement of a drafted workflow's Check that platform-api started (ADR 0054,
        section 7), once for its id, and answers at once. Its token goes only to an allowed
        origin."""
        if origin_of(body.platform_url) not in config.callback_allowed_origins:
            raise HTTPException(status_code=422, detail="platform_url is not at an allowed origin")
        return starter.start(body)

    @app.post("/v1/planner/check-part", dependencies=[Depends(require_key)])
    def check_part(body: CheckPartRequest) -> CheckPartResult:
        with not_ready_here(body.not_ready_here):
            return check_one_part(body)

    @app.post("/v1/connections/github/check", dependencies=[Depends(require_key)])
    def check_github() -> GitHubCheckResult:
        return active.github.check()

    @app.post("/v1/software/find", dependencies=[Depends(require_key)])
    def find_software(body: FindSoftwareRequest) -> FindSoftwareResult:
        if active.finder is None:
            raise HTTPException(status_code=501, detail="this runtime does not find software")
        return active.finder.find(body.name, body.tag_pattern)

    @app.post("/v1/models/connect", dependencies=[Depends(require_key)])
    def connect_model(body: ConnectRequest) -> ConnectResult:
        return probe.connect(body)

    @app.post("/v1/models/test", dependencies=[Depends(require_key)])
    def test_model(body: ModelAccess) -> ModelTestResult:
        with traces.job("model-test", body.api_key) as traced:
            return probe.test(body, traced.models)

    @app.get("/v1/agents")
    def list_agents() -> AgentCards:
        return AGENT_CARDS

    @app.get("/healthz")
    def healthz() -> Health:
        return Health()

    return app
