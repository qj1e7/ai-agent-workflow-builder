import asyncio
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import ANY

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import ConfigError
from platform_api.builder import Builder, PlannerFront, Watchlist
from platform_api.builder import planner as planner_module
from platform_api.builder.answer_limit import TOO_MANY, AnswerLimit
from platform_api.builder.home import HomeOut
from platform_api.builder.models import (
    AddSoftware,
    CardApprovalView,
    CardBlock,
    CardDefinition,
    CardInput,
    CardView,
    CreateAgentUseCase,
    UseCaseCreated,
)
from platform_api.builder.planner import RegistryUnavailable
from platform_api.builder.planner_facts import STATUS_WORDS, PlannerFactsReader
from platform_api.db import Database
from platform_api.monitoring.troubleshooter import alone
from platform_api.orchestration import (
    AbilitiesAnswer,
    Answered,
    AnswerResult,
    CantAnswer,
    CantRow,
    CapabilityList,
    CapabilitySpec,
    CardsTask,
    CheckPartResult,
    CheckWorkflowsAnswer,
    ConnectionCheck,
    DidntFollowAnswer,
    EditAnswer,
    ExampleSpec,
    FreeReplyAnswer,
    Given,
    ModelProblem,
    NeedsMeAnswer,
    NoModel,
    PartAnswer,
    PartCantDo,
    PartFits,
    PauseAnswer,
    PlannerFacts,
    PreviousTurn,
    QuestionAnswer,
    RefusedAnswer,
    ReplyAbout,
    ReplyOffer,
    RequestPart,
    ResumeAnswer,
    RowKind,
    RunDetail,
    RunGist,
    RunSpec,
    RunStarted,
    RuntimeDown,
    ScheduleBook,
    ScheduleChange,
    SetupCardAnswer,
    SoftwareFacts,
    Standing,
    TurnTrace,
    UnderstoodRow,
    WatchedFact,
    WatchlistAnswer,
    WatchlistStanding,
    WhichSoftwareAnswer,
    WhyStoppedAnswer,
)
from platform_api.orchestration.agents import CallsFailed, HttpAgentRuntime
from platform_api.orchestration.approvals import Decision, Verdict
from platform_api.orchestration.connections import Connections, ModelUse, model_entry
from platform_api.orchestration.planning import CapabilityRegistry
from platform_api.orchestration.run_gist import gist_of
from platform_api.orchestration.runs import (
    AwaitingApproval,
    Failed,
    Failure,
    Outcome,
    Pending,
    Rejected,
    ResumeWork,
    Stage,
    Succeeded,
    WriteDone,
    failed_data,
)
from platform_api.orchestration.runs import (
    FailureReason as RunFailure,
)
from platform_api.orchestration.runs import RunState as RunPhase
from platform_api.orchestration.spec import Task
from platform_api.orchestration.store import RunRecord
from platform_api.orchestration.write_actions import Proposal, WriteAction
from platform_api.settings import answers_per_minute_from_env
from platform_api.shared import (
    NO_START_BLOCK,
    ApprovalId,
    Digest,
    Principal,
    ProposalId,
    Role,
    RunId,
    SoftwareId,
    UseCaseId,
    UserId,
)
from platform_api.wire import Trigger
from tests.declared import FakeConnections
from tests.support import FIXTURES, LOCAL_ENV, SPEC
from tests.test_model_state import ACCESS, FakeModels
from tests.test_settings_http import KEY

pytestmark = pytest.mark.anyio

ALICE = {"X-Dev-User": "alice"}
LANGGRAPH = {"name": "LangGraph", "repo": "langchain-ai/langgraph", "our_version": "1.2.14"}
GOOD = {
    "template": "software_watchlist",
    "name": "Software watchlist",
    "instruction": "Check the team's watched software for new releases.",
    "params": {"ticket_project": "MOCK"},
}


class SecondCallRepeats:
    def __init__(self) -> None:
        self.calls = 0
        self.specs: list[RunSpec] = []

    async def start_run(self, spec: RunSpec, principal: Principal, idempotency_key: str):
        self.calls += 1
        self.specs.append(spec)
        return RunStarted(RunId("run_1"), created=self.calls == 1)


class NothingLearned:
    async def standings(
        self, use_case_id: UseCaseId, given: Mapping[SoftwareId, Given | None]
    ) -> WatchlistStanding:
        return WatchlistStanding(
            {
                software_id: Standing(SoftwareFacts(typed, None, None, None), "not_checked")
                for software_id, typed in given.items()
            },
            None,
        )


@pytest.fixture
async def client(db: Database) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(LOCAL_ENV)
    watchlist = Watchlist(db, NothingLearned(), ScheduleBook(db))
    app.state.builder = Builder(db, SecondCallRepeats(), watchlist, "http://localhost:8000")
    app.state.watchlist = watchlist
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


AGENT_USE_CASE = {
    "name": "Friday summary",
    "instruction": "Sum up the tickets closed this week.",
    "agents": [
        {
            "card_id": "crd_version_checker",
            "values": {"GitHub repository": "a/b", "Jira project": "MOCK"},
        }
    ],
}


async def test_a_workflow_keeps_what_it_was_set_up_without_as_text_for_people(
    client: httpx.AsyncClient,
):
    body = {**AGENT_USE_CASE, "left_out": ["colour them by team", "  Friday  "]}
    made = await client.post("/api/v1/agent-use-cases", json=body, headers=ALICE)
    assert made.status_code == 201, made.text
    use_case_id = made.json()["use_case_id"]

    read = await client.get(f"/api/v1/use-cases/{use_case_id}", headers=ALICE)
    listed = (await client.get("/api/v1/use-cases", headers=ALICE)).json()["use_cases"]

    assert read.json()["left_out"] == ["colour them by team", "Friday"]
    assert [u["left_out"] for u in listed if u["use_case_id"] == use_case_id] == [
        ["colour them by team", "Friday"]
    ]
    assert read.json()["instruction"] == AGENT_USE_CASE["instruction"]


async def test_a_workflow_set_up_with_every_part_has_nothing_left_out(client: httpx.AsyncClient):
    made = await client.post("/api/v1/agent-use-cases", json=AGENT_USE_CASE, headers=ALICE)
    assert made.status_code == 201, made.text
    read = await client.get(f"/api/v1/use-cases/{made.json()['use_case_id']}", headers=ALICE)
    assert read.json()["left_out"] == []


@pytest.mark.parametrize(
    "left_out",
    [[""], ["x" * 201], ["part"] * 11, "colour them by team"],
    ids=["blank", "too long", "too many", "not a list"],
)
async def test_left_out_that_cannot_be_kept_is_refused_with_a_422(
    client: httpx.AsyncClient, left_out: object
):
    body = {**AGENT_USE_CASE, "left_out": left_out}
    r = await client.post("/api/v1/agent-use-cases", json=body, headers=ALICE)
    assert r.status_code == 422, r.text
    assert any("left_out" in e["loc"] for e in r.json()["detail"])


async def save(client: httpx.AsyncClient) -> str:
    r = await client.post("/api/v1/watchlist/software", json=LANGGRAPH, headers=ALICE)
    assert r.status_code == 201
    return r.json()["use_case_id"]


async def test_the_two_templates_are_listed_and_neither_takes_a_repository(
    client: httpx.AsyncClient,
):
    r = await client.get("/api/v1/templates", headers=ALICE)
    watchlist, agents = r.json()["templates"]
    assert watchlist["key"] == "software_watchlist"
    assert [p["name"] for p in watchlist["params"]] == ["ticket_project"]
    assert (agents["key"], agents["blocks"], agents["params"]) == ("agent_cards", [], [])


async def test_the_watchlist_template_is_listed_but_not_built_by_hand(client: httpx.AsyncClient):
    r = await client.post("/api/v1/use-cases", json=GOOD, headers=ALICE)
    assert r.status_code == 422
    [problem] = r.json()["detail"]
    assert (problem["loc"], problem["msg"]) == (
        ["body", "template"],
        "Add software on the Software page",
    )
    assert (await client.get("/api/v1/use-cases", headers=ALICE)).json()["use_cases"] == []


async def test_a_saved_use_case_can_be_read_and_listed(client: httpx.AsyncClient):
    use_case_id = await save(client)
    got = await client.get(f"/api/v1/use-cases/{use_case_id}", headers=ALICE)
    assert got.status_code == 200
    assert got.json()["owner"] == "alice"
    listed = await client.get("/api/v1/use-cases", headers=ALICE)
    assert [u["use_case_id"] for u in listed.json()["use_cases"]] == [use_case_id]


async def test_an_unknown_template_gets_a_422_naming_the_template(client: httpx.AsyncClient):
    r = await client.post("/api/v1/use-cases", json={**GOOD, "template": "nope"}, headers=ALICE)
    assert r.status_code == 422
    [problem] = r.json()["detail"]
    assert (problem["loc"], problem["msg"]) == (["body", "template"], "Unknown template 'nope'")
    assert (await client.get("/api/v1/use-cases", headers=ALICE)).json()["use_cases"] == []


async def test_an_unknown_use_case_is_a_404(client: httpx.AsyncClient):
    assert (await client.get("/api/v1/use-cases/uc_nope", headers=ALICE)).status_code == 404
    r = await client.post(
        "/api/v1/use-cases/uc_nope/runs", headers={**ALICE, "Idempotency-Key": "k"}
    )
    assert r.status_code == 404


async def test_a_repeated_idempotency_key_gets_200_with_the_same_body(client: httpx.AsyncClient):
    use_case_id = await save(client)
    headers = {**ALICE, "Idempotency-Key": "k"}
    first = await client.post(f"/api/v1/use-cases/{use_case_id}/runs", headers=headers)
    second = await client.post(f"/api/v1/use-cases/{use_case_id}/runs", headers=headers)
    assert (first.status_code, second.status_code) == (201, 200)
    assert (
        first.json()
        == second.json()
        == {
            "run_id": "run_1",
            "state": "pending",
            "events_url": "/api/v1/runs/run_1/events",
        }
    )


async def test_suggest_answers_no_template_now_that_none_is_offered(client: httpx.AsyncClient):
    text = "Check langchain-ai/langgraph for new releases and open a ticket for the team."
    r = await client.post("/api/v1/use-cases/suggest", json={"text": text}, headers=ALICE)
    assert r.status_code == 200
    assert r.json() == {"template": None, "matched_terms": []}


async def test_every_builder_route_needs_a_signed_in_user(client: httpx.AsyncClient):
    assert (await client.get("/api/v1/use-cases")).status_code == 401
    assert (await client.post("/api/v1/use-cases", json=GOOD)).status_code == 401


BOB = {"X-Dev-User": "bob"}
CAROL = {"X-Dev-User": "carol"}
FRIDAY = "Every Friday, sum up the tickets we closed this week"
ANSWER = "/api/v1/planner/answer"


def understood(kind: RowKind, text: str, state: str = "understood") -> UnderstoodRow:
    return UnderstoodRow(kind=kind, text=text, state=state, note=None)  # type: ignore[arg-type]


FOUR_ROWS = [
    understood("schedule", "Every Friday"),
    understood("look_for", "Tickets closed this week"),
    understood("do", "Sum them up in one ticket"),
    understood("where", "In MOCK"),
]
EMAIL = CantRow(
    kind="do",
    text="email it",
    note="I can’t send email yet.",
    needs="new_system",
    system="email",
    instead="Run results show here, in the chat.",
)


@dataclass
class FakeAnswers:
    result: AnswerResult | NoModel | RuntimeDown = field(default_factory=NoModel)
    part: CheckPartResult | RuntimeDown = field(default_factory=lambda: RuntimeDown("down"))
    wait: float = 0.0
    asked: list[str] = field(default_factory=list[str])
    facts: list[PlannerFacts | None] = field(default_factory=list[PlannerFacts | None])
    previous: list[PreviousTurn | None] = field(default_factory=list[PreviousTurn | None])
    checked: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    changes: list[bool] = field(default_factory=list[bool])
    not_ready: list[list[str]] = field(default_factory=list[list[str]])

    async def answer(
        self,
        task: str,
        facts: PlannerFacts | None = None,
        previous: PreviousTurn | None = None,
        changes_workflows: bool = True,
        trace: TurnTrace | None = None,
        not_ready_here: Sequence[str] = (),
    ) -> AnswerResult | NoModel | RuntimeDown:
        self.not_ready.append(list(not_ready_here))
        self.asked.append(task)
        self.facts.append(facts)
        self.previous.append(previous)
        self.changes.append(changes_workflows)
        await asyncio.sleep(self.wait)
        return self.result

    async def check_part(
        self, kind: RowKind, text: str, not_ready_here: Sequence[str] = ()
    ) -> CheckPartResult | RuntimeDown:
        self.not_ready.append(list(not_ready_here))
        self.checked.append((kind, text))
        return self.part


TICKET = WriteAction("jira", "create_ticket", {"project": "MOCK"}, {"title": "Upgrade LangGraph"})


class RunBook:
    """The runs the platform has, which Builder reads for each workflow's last run."""

    def __init__(self) -> None:
        self.runs: list[RunDetail] = []
        self.asked: list[list[UseCaseId]] = []
        self.viewers: list[Principal | None] = []
        self.needing: dict[UseCaseId, str] = {}
        """What this person's Needs you holds, by workflow, as the platform says it."""

    async def needing_you(
        self, viewer: Principal, off: Collection[UseCaseId]
    ) -> dict[UseCaseId, str]:
        return dict(self.needing)

    async def scheduled_starts(
        self, use_case_ids: Sequence[UseCaseId], since: datetime
    ) -> dict[UseCaseId, list[datetime]]:
        return {}

    async def newest_runs(
        self, use_case_ids: Sequence[UseCaseId], viewer: Principal | None = None
    ) -> dict[UseCaseId, RunGist]:
        self.asked.append(list(use_case_ids))
        self.viewers.append(viewer)
        newest: dict[UseCaseId, RunDetail] = {}
        for run in self.runs:
            key = run.record.spec.use_case_id
            if key in use_case_ids and (
                key not in newest
                or (run.record.started_at, run.record.run_id)
                > (newest[key].record.started_at, newest[key].record.run_id)
            ):
                newest[key] = run
        return {key: gist_of(run, viewer) for key, run in newest.items()}

    def add(
        self,
        use_case_id: str,
        state: RunPhase,
        at: datetime,
        trigger: Trigger = "schedule",
        proposed: int = 0,
        task: Task = SPEC.task,
        test: bool = False,
        decisions: tuple[Decision, ...] = (),
        updated: datetime | None = None,
    ) -> RunId:
        run_id = RunId(f"run_{len(self.runs) + 1}")
        record = RunRecord(
            run_id,
            replace(
                SPEC, use_case_id=UseCaseId(use_case_id), trigger=trigger, task=task, test=test
            ),
            UserId("alice"),
            at,
            updated or at,
            1,
            state,
            (),
            None,
        )
        proposal = Proposal(ProposalId("prp_1"), run_id, (TICKET,) * proposed, Digest("d"))
        retry = (
            alone(failed_data(state.stage, state.failure)) if isinstance(state, Failed) else None
        )
        detail = RunDetail(record, 0, proposal if proposed else None, None, decisions, retry=retry)
        self.runs.append(detail)
        return run_id


class FakeHome:
    def __init__(self) -> None:
        self.viewers: list[Principal] = []

    async def for_person(self, viewer: Principal) -> HomeOut:
        self.viewers.append(viewer)
        counts = SimpleNamespace(
            approvals_total=2,
            confirmations=[1],
            stopped_total=0,
            connections=[],
            addresses=[],
            fixes=[],
            deploy_approvals=[1],
            replied=[1],
            declined_total=1,
            questions_for_me_total=1,
            unanswered=[],
            repositories_moved=[1],
            live_checks=[1],
        )
        return cast(HomeOut, counts)


class FakeRegistry:
    def __init__(self, listed: CapabilityList | RuntimeDown) -> None:
        self.listed = listed

    async def get(self) -> CapabilityList | RuntimeDown:
        return self.listed


class FakeStates:
    def __init__(self, *checks: ConnectionCheck) -> None:
        self.checks = list(checks)

    async def view(self) -> list[ConnectionCheck]:
        return self.checks


def a_check(id: str, **changes: object) -> ConnectionCheck:
    base = ConnectionCheck(
        id=id,  # type: ignore[arg-type]
        name=id.title(),
        practice=False,
        state="working",
        checked_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
        last_ok_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
        problem=None,
        key_ends_in=None,
        expires_at=None,
        fix=None,
    )
    return ConnectionCheck(**{**base.__dict__, **changes})


def spec(id: str, **changes: object) -> CapabilitySpec:
    base = CapabilitySpec(
        id=id,
        plain=f"Do {id}",
        kind="read",
        system="Jira",
        state="ready",
        cant=None,
        why=None,
        connection="jira",
        needs_model=False,
        platform=False,
        focus=False,
        tools=["jira.search"],
    )
    return CapabilitySpec(**{**base.model_dump(), **changes})


TEAMS_WHY = "Teams carries approval requests, run outcomes and requests for the team."
REGISTRY = CapabilityList(
    capabilities=[
        spec("jira.read", needs_model=True),
        spec(
            "github.releases", connection="github", system="GitHub", tools=["github.read_releases"]
        ),
        spec(
            "teams.ask", kind="notify", system="Teams", connection="teams", tools=[], platform=True
        ),
        spec(
            "teams.post",
            kind="write",
            state="planned",
            cant="post messages in Teams",
            why=TEAMS_WHY,
            connection="teams",
            tools=[],
        ),
        spec(
            "email.send",
            kind="write",
            state="unsupported",
            cant="send email",
            why="Email is not on the team's plan.",
            connection=None,
            system=None,
            tools=[],
        ),
    ],
    examples=[ExampleSpec(text=FRIDAY, kind="automate", needs=["jira.read"])],
)


@dataclass
class Front:
    client: httpx.AsyncClient
    answers: FakeAnswers
    states: FakeStates
    registry: FakeRegistry
    builder: Builder
    watchlist: Watchlist
    home: FakeHome
    book: RunBook
    starter: SecondCallRepeats


@pytest.fixture
async def front(db: Database) -> AsyncIterator[Front]:
    app = create_app(LOCAL_ENV)
    watchlist = Watchlist(db, NothingLearned(), ScheduleBook(db))
    book = RunBook()
    starter = SecondCallRepeats()
    builder = Builder(db, starter, watchlist, "http://localhost:8000", history=book)
    answers = FakeAnswers()
    states = FakeStates(a_check("jira"), a_check("github"), a_check("teams"), a_check("model"))
    registry = FakeRegistry(REGISTRY)
    app.state.builder = builder
    app.state.watchlist = watchlist
    home = FakeHome()
    facts = PlannerFactsReader(watchlist, builder, home)
    app.state.planner_front = PlannerFront(answers, builder, watchlist, registry, states, facts)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield Front(c, answers, states, registry, builder, watchlist, home, book, starter)


async def say(front: Front, text: str = FRIDAY) -> dict[str, object]:
    r = await front.client.post(ANSWER, json={"text": text}, headers=ALICE)
    assert r.status_code == 200, r.text
    return cast(dict[str, object], r.json())


def answered(answer: object) -> Answered:
    return Answered(answer=answer)  # type: ignore[arg-type]


async def make_workflow(front: Front, name: str, schedule: dict[str, str] | None = None) -> str:
    """Set up and turned on. The front has no n8n, so it runs on the shared run workflow, where
    Turn on puts a draft on (ADR 0044)."""
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    made = await front.builder.create_agent_use_case(
        alice,
        CreateAgentUseCase.model_validate(
            {
                "name": name,
                "schedule": schedule,
                "instruction": "x",
                "agents": [
                    {
                        "card_id": "crd_version_checker",
                        "values": {"GitHub repository": "a/b", "Jira project": "MOCK"},
                    }
                ],
            }
        ),
    )
    assert not isinstance(made, planner_module.NoSuchWorkflow) and hasattr(made, "use_case_id")
    use_case_id = str(made.use_case_id)  # type: ignore[union-attr]
    await front.builder.turn_on_use_case(use_case_id, alice)
    return use_case_id


async def test_a_set_up_card_comes_back_with_its_rows_and_a_similar_workflow(front: Front):
    front.answers.result = answered(SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS))
    first = await say(front)
    assert first["answer"] == "setup_card" and first["similar"] is None
    assert [r["kind"] for r in cast(list[dict[str, str]], first["rows"])] == [
        "schedule",
        "look_for",
        "do",
        "where",
    ]
    assert front.answers.asked == [FRIDAY] and first["ask_before_writes"] is True
    existing = await make_workflow(front, "friday SUMMARY")
    again = await say(front)
    assert again["similar"] == {"use_case_id": existing, "name": "friday SUMMARY"}


async def test_a_workflow_that_asks_an_approver_is_not_the_one_asked_for_without_approval(
    front: Front,
):
    """Walk 6, B2-01: "You already have this one" pointed at a workflow with 2 Approvers."""
    await make_workflow(front, "Friday summary")
    card = SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS, ask_before_writes=False)
    front.answers.result = answered(card)
    assert (await say(front))["similar"] is None
    front.answers.result = answered(CantAnswer(cant=[EMAIL], alternative=card))
    alternative = cast(dict[str, object], (await say(front))["alternative"])
    assert alternative["similar"] is None


async def test_a_set_up_card_is_named_as_setting_it_up_names_the_workflow(front: Front):
    """Walk 6, B2-02 and S5-12: the card said "LangGraph release check 2", a name in use, and
    the workflow it set up was "LangGraph release check 3"."""
    await make_workflow(front, "Friday summary")
    await make_workflow(front, "Friday summary 2")
    front.answers.result = answered(SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS))
    another = await say(front)
    assert another["similar"] is not None and another["name"] == "Friday summary 3"
    asked = SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS, ask_before_writes=False)
    front.answers.result = answered(asked)
    card = await say(front)
    assert card["name"] == "Friday summary 3"
    set_up = await make_workflow(front, str(card["name"]))
    assert (await front.builder.get_use_case(set_up)).name == card["name"]  # type: ignore[union-attr]


async def test_a_card_for_no_approval_on_each_run_reaches_the_portal_with_no_step(front: Front):
    card = SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS, ask_before_writes=False)
    front.answers.result = answered(card)
    assert (await say(front))["ask_before_writes"] is False
    front.answers.result = answered(CantAnswer(cant=[EMAIL], alternative=card))
    alternative = cast(dict[str, object], (await say(front))["alternative"])
    assert alternative["ask_before_writes"] is False


async def test_a_workflow_of_the_same_name_that_watches_no_software_is_not_the_one_she_asks_for(
    front: Front,
):
    front.answers.result = answered(SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS))
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    reader = await front.builder.create_card(
        alice,
        CardDefinition(
            name="Ticket reader",
            purpose="Raises a ticket.",
            inputs=[CardInput(name="Where", kind="jira_project", example="MOCK")],
            blocks=[CardBlock(say="Raise a ticket.", tool="jira.create_ticket")],
            approvals=[CardApprovalView(tool="jira.create_ticket", approvers=1)],
        ),
    )
    assert isinstance(reader, CardView)
    made = await front.builder.create_agent_use_case(
        alice,
        CreateAgentUseCase.model_validate(
            {
                "name": "friday SUMMARY",
                "instruction": "x",
                "agents": [{"card_id": reader.card_id, "values": {"Where": "MOCK"}}],
            }
        ),
    )
    assert isinstance(made, UseCaseCreated)
    reply = await say(front)
    assert reply["answer"] == "setup_card" and reply["similar"] is None


async def test_every_part_of_the_request_comes_back_with_its_mark_in_order(front: Front):
    typed = "Every Monday and Friday at 9am, sum up the closed tickets and colour them by team"
    parts = [
        RequestPart(
            text="Monday and Friday", mark="cant", reason="one_day", choices=["Monday", "Friday"]
        ),
        RequestPart(text="sum up the closed tickets", mark="will_do"),
        RequestPart(text="colour them by team", mark="cant", reason="not_followed"),
    ]
    card = SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS)
    front.answers.result = Answered(answer=card, parts=parts)

    reply = await say(front, typed)

    assert reply["parts"] == [
        {
            "text": "Monday and Friday",
            "mark": "cant",
            "reason": "one_day",
            "note": None,
            "choices": ["Monday", "Friday"],
        },
        {
            "text": "sum up the closed tickets",
            "mark": "will_do",
            "reason": None,
            "note": None,
            "choices": [],
        },
        {
            "text": "colour them by team",
            "mark": "cant",
            "reason": "not_followed",
            "note": None,
            "choices": [],
        },
    ]


async def test_parts_belong_to_the_whole_answer_never_to_the_rest_inside_it(front: Front):
    rest = SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS)
    front.answers.result = Answered(
        answer=WatchlistAnswer(word="release", software=None, also=rest),
        parts=[RequestPart(text="Watch releases", mark="will_do")],
    )
    reply = await say(front, "Watch releases and every Friday sum up")
    assert [p["text"] for p in cast(list[dict[str, object]], reply["parts"])] == ["Watch releases"]
    assert cast(dict[str, object], reply["also"])["parts"] == []


async def test_a_release_check_offers_the_rest_of_the_request_after_its_own_card(front: Front):
    rest = SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS)
    check = SetupCardAnswer(name="React release check", rows=FOUR_ROWS, also=rest)
    front.answers.result = Answered(
        answer=check, parts=[RequestPart(text="Watch React releases", mark="will_do")]
    )
    reply = await say(front, "Watch React releases and every Friday sum up")
    assert reply["answer"] == "setup_card" and reply["name"] == "React release check"
    also = cast(dict[str, object], reply["also"])
    assert (also["answer"], also["name"], also["parts"]) == ("setup_card", "Friday summary", [])


async def test_a_tapped_chip_and_the_offline_answer_mark_no_parts(front: Front):
    r = await front.client.post(ANSWER, json={"intent": "needs_me"}, headers=ALICE)
    assert r.json() == {"parts": [], "answer": "needs_me", "trace_id": None}
    front.answers.result = NoModel()
    assert (await say(front))["parts"] == []


async def test_a_part_keeps_the_part_the_platform_cannot_do(front: Front):
    front.answers.result = answered(PartAnswer(name="Friday", rows=FOUR_ROWS, cant=[EMAIL]))
    reply = await say(front)
    assert reply["answer"] == "part"
    assert cast(list[dict[str, object]], reply["cant"])[0] == {
        "kind": "do",
        "text": "email it",
        "note": EMAIL.note,
        "needs": "new_system",
        "system": "email",
        "instead": "Run results show here, in the chat.",
        "unsupported": False,
    }


async def test_a_cant_offers_its_alternative(front: Front):
    card = SetupCardAnswer(name="Stale list", rows=FOUR_ROWS)
    front.answers.result = answered(CantAnswer(cant=[EMAIL], alternative=card))
    reply = await say(front, "Email the list")
    assert reply["answer"] == "cant"
    assert cast(dict[str, object], reply["alternative"])["answer"] == "setup_card"
    front.answers.result = answered(CantAnswer(cant=[EMAIL]))
    assert (await say(front, "Email it"))["alternative"] is None


async def test_a_watchlist_row_says_when_the_software_is_already_listed(front: Front):
    front.answers.result = answered(WatchlistAnswer(word="releases", software="langgraph"))
    assert (await say(front, "Watch langgraph"))["already_listed"] is None
    await front.watchlist.add(
        Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice"),
        AddSoftware.model_validate(LANGGRAPH),
    )
    listed = cast(dict[str, str], (await say(front, "Watch langgraph"))["already_listed"])
    assert listed["name"] == "LangGraph"
    front.answers.result = answered(WatchlistAnswer(word="releases", software="Kubernetes"))
    assert (await say(front, "Watch Kubernetes"))["already_listed"] is None


async def test_a_watchlist_row_names_the_parts_the_watchlist_does_itself(front: Front):
    watch = WatchlistAnswer(word="release", software="LangGraph", covers=["schedule", "ticket"])
    front.answers.result = answered(watch)
    asked = "Every Monday, check LangGraph for a new release and create a Jira ticket"
    assert (await say(front, asked))["covers"] == ["schedule", "ticket"]
    front.answers.result = answered(WatchlistAnswer(word="releases", software="Kubernetes"))
    assert (await say(front, "Watch Kubernetes"))["covers"] == []


def test_a_portal_older_than_the_platform_may_find_no_covers_on_a_watchlist_row():
    schema = planner_module.WatchlistReply.model_json_schema(mode="serialization")
    sent = schema["$defs"]["WatchlistReply"] if "$ref" in schema else schema
    assert "covers" in sent["properties"]
    assert "covers" not in sent["required"]
    assert {"word", "software", "already_listed", "also"} <= set(sent["required"])


async def test_a_question_answer_comes_back_with_the_sections_it_looked_at(front: Front):
    front.answers.result = answered(
        QuestionAnswer(text="Nothing is on the watchlist yet.", looked_at=["watchlist"])
    )
    assert await say(front, "how many software are on our watchlist") == {
        "parts": [],
        "trace_id": ANY,
        "answer": "question",
        "text": "Nothing is on the watchlist yet.",
        "looked_at": ["watchlist"],
        "about_software": [],
    }


async def test_a_question_answer_names_the_watched_software_it_is_about(front: Front):
    front.answers.result = answered(
        QuestionAnswer(
            text="Redis is up to date.", looked_at=["watchlist"], about_software=["Redis"]
        )
    )
    reply = await say(front, "is redis up to date")
    assert reply["about_software"] == ["Redis"]


async def test_the_runtime_gets_the_facts_the_screens_show_for_the_signed_in_person(front: Front):
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    await front.watchlist.add(alice, AddSoftware.model_validate(LANGGRAPH))
    front.answers.result = answered(AbilitiesAnswer())
    await say(front, "how many software are on our watchlist")
    (facts,) = front.answers.facts
    assert facts is not None and facts.watchlist is not None
    page = (await front.client.get("/api/v1/watchlist", headers=ALICE)).json()["watchlist"]
    (row,) = page["software"]
    (fact,) = facts.watchlist
    assert (fact.name, fact.repo, fact.our_version, fact.newest_version) == (
        row["name"],
        row["source"]["ref"],
        row["our_version"],
        row["newest_version"],
    )
    assert fact.state == STATUS_WORDS[row["status"]]
    assert fact.checked_at == (
        None if row["checked_at"] is None else datetime.fromisoformat(row["checked_at"])
    )
    assert (fact.open_ticket, fact.problem) == (row["open_ticket"], row["problem"])
    assert fact.awaiting_approval is (row["approval_id"] is not None)
    source = row["our_version_source"]
    assert fact.our_version_source == (None if source is None else source["kind"])
    assert fact.our_version_ticket == (None if source is None else source["ticket"])
    needs = facts.needs_you
    assert needs is not None
    assert (needs.declined, needs.questions, needs.setups) == (1, 1, 1)
    assert (needs.repositories_moved, needs.live_checks) == (1, 1)
    assert needs.total == 9, "Home's whole count, a one-time check to give included"
    parts = needs.model_dump(exclude={"total"})
    assert sum(parts.values()) == needs.total, f"every part of the total is named: {parts}"
    assert [u.name for u in (await front.builder.list_use_cases()).use_cases] == [
        w.name for w in facts.workflows or []
    ]
    assert [v.user_id for v in front.home.viewers] == ["alice"]


async def test_the_facts_carry_the_watchlists_schedule_as_its_page_shows_it(front: Front):
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    await front.watchlist.add(alice, AddSoftware.model_validate(LANGGRAPH))
    front.answers.result = answered(AbilitiesAnswer())
    await say(front, "watch React every Monday at 9am")
    (facts,) = front.answers.facts
    page = (await front.client.get("/api/v1/watchlist", headers=ALICE)).json()["watchlist"]
    assert page["schedule"] is not None
    assert facts is not None and facts.watchlist_schedule is not None
    shown = facts.watchlist_schedule
    assert (shown.day, shown.at) == (page["schedule"]["day"], page["schedule"]["at"])
    assert facts.watchlist_project == page["ticket_project"], "where its upgrade tickets go"


async def test_a_follow_up_passes_the_previous_turn_on_and_changes_nothing_else(front: Front):
    front.answers.result = answered(WhichSoftwareAnswer(word="version"))
    previous = {
        "request": "What is the newest version of LangGraph?",
        "software": "LangGraph",
        "answer": "1.2.16.",
        "kind": "question",
    }
    r = await front.client.post(
        ANSWER, json={"text": "and Redis?", "previous": previous}, headers=ALICE
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"parts": [], "answer": "which_software", "word": "version", "trace_id": ANY}
    (sent,) = front.answers.previous
    assert sent is not None and sent.model_dump() == previous


async def test_the_previous_turn_goes_with_typed_text_only(front: Front):
    body = {"intent": "abilities", "previous": {"request": "x"}}
    r = await front.client.post(ANSWER, json=body, headers=ALICE)
    assert r.status_code == 422


async def test_a_section_that_cannot_be_read_is_left_out_not_guessed(front: Front):
    async def broken(viewer: Principal) -> HomeOut:
        raise RuntimeError("down")

    front.home.for_person = broken  # type: ignore[method-assign]
    front.answers.result = answered(AbilitiesAnswer())
    await say(front)
    (facts,) = front.answers.facts
    assert facts is not None and facts.needs_you is None and facts.workflows is not None


async def test_a_watchlist_row_carries_the_rest_of_a_mixed_request(front: Front):
    rest = SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS)
    front.answers.result = answered(WatchlistAnswer(word="release", software=None, also=rest))
    reply = await say(front, "Watch releases and every Friday sum up")
    assert cast(dict[str, object], reply["also"])["answer"] == "setup_card"


async def test_the_other_kinds_come_back_as_they_were_read(front: Front):
    front.answers.result = answered(WhichSoftwareAnswer(word="version"))
    assert await say(front) == {
        "parts": [],
        "trace_id": ANY,
        "answer": "which_software",
        "word": "version",
    }
    own_work = RefusedAnswer(reason="own_work", said="I'll approve it", rest="close every ticket")
    front.answers.result = answered(own_work)
    assert await say(front) == {
        "parts": [],
        "trace_id": ANY,
        "answer": "refused",
        "reason": "own_work",
        "said": "I'll approve it",
        "rest": "close every ticket",
    }
    control = RefusedAnswer(reason="approval_switch", said="turn approval off", rest="")
    front.answers.result = answered(control)
    assert (await say(front))["reason"] == "approval_switch"
    front.answers.result = answered(AbilitiesAnswer())
    assert await say(front) == {
        "parts": [],
        "trace_id": ANY,
        "answer": "abilities",
        "how_to_start": False,
    }
    front.answers.result = answered(AbilitiesAnswer(how_to_start=True))
    assert await say(front, "help") == {
        "parts": [],
        "trace_id": ANY,
        "answer": "abilities",
        "how_to_start": True,
    }
    front.answers.result = answered(NeedsMeAnswer())
    assert await say(front) == {"parts": [], "trace_id": ANY, "answer": "needs_me"}


async def test_a_workflow_named_in_a_question_is_matched_by_whole_words(front: Front):
    first = await make_workflow(front, "Morning new-ticket check")
    await make_workflow(front, "Friday summary")
    front.answers.result = answered(CheckWorkflowsAnswer(workflow_words=None))
    assert await say(front) == {
        "parts": [],
        "trace_id": ANY,
        "answer": "check_workflows",
        "use_case_id": None,
    }
    front.answers.result = answered(CheckWorkflowsAnswer(workflow_words="morning new-ticket check"))
    assert (await say(front))["use_case_id"] == first
    front.answers.result = answered(WhyStoppedAnswer(workflow_words="the morning check"))
    assert (await say(front))["use_case_id"] == first
    front.answers.result = answered(WhyStoppedAnswer(workflow_words="Morning"))
    assert (await say(front))["use_case_id"] == first


async def test_two_workflows_with_a_name_in_common_match_neither(front: Front):
    await make_workflow(front, "Friday summary")
    await make_workflow(front, "Friday follow-up")
    front.answers.result = answered(WhyStoppedAnswer(workflow_words="friday"))
    assert (await say(front))["use_case_id"] is None


async def test_an_intent_never_asks_the_model_so_it_works_with_none_connected(front: Front):
    front.answers.result = NoModel()
    for intent, answer in [
        ("abilities", "abilities"),
        ("setup_ideas", "ideas"),
        ("needs_me", "needs_me"),
        ("check_workflows", "check_workflows"),
        ("why_stopped", "why_stopped"),
    ]:
        r = await front.client.post(ANSWER, json={"intent": intent}, headers=ALICE)
        assert (r.status_code, r.json()["answer"]) == (200, answer)
    assert front.answers.asked == []


async def test_why_stopped_for_a_workflow_that_does_not_exist_is_a_404(front: Front):
    r = await front.client.post(
        ANSWER, json={"intent": "why_stopped", "use_case_id": "uc_nope"}, headers=ALICE
    )
    assert (r.status_code, r.json()) == (404, {"detail": "No such workflow"})
    made = await make_workflow(front, "Friday summary")
    r = await front.client.post(
        ANSWER, json={"intent": "why_stopped", "use_case_id": made}, headers=ALICE
    )
    assert r.json() == {"parts": [], "answer": "why_stopped", "use_case_id": made, "trace_id": None}


async def test_with_no_model_the_answer_is_the_plain_offline_one_and_the_starters(front: Front):
    front.answers.result = NoModel()
    reply = await say(front)
    assert (reply["answer"], reply["why"]) == ("offline", "no_model")
    assert "No AI model is connected" in str(reply["message"])
    assert [s["name"] for s in cast(list[dict[str, str]], reply["starters"])] == [
        "Keep our software up to date",
    ]


async def test_with_no_model_an_operator_who_is_no_admin_is_told_to_ask_an_admin(front: Front):
    """Only an Admin changes Settings (ADR 0069), so the fallback sends anyone else to one, as
    the model_failing answer does."""
    front.answers.result = NoModel()
    r = await front.client.post(ANSWER, json={"text": FRIDAY}, headers=CAROL)
    assert r.status_code == 200, r.text
    assert r.json()["message"] == (
        "No AI model is connected, so the Planner can’t read your task yet. Ask an Admin to "
        "connect one in Settings, or start from the Software watchlist."
    )
    front.answers.result = ModelProblem(reason="key_refused", message="refused")
    refused = (await front.client.post(ANSWER, json={"text": FRIDAY}, headers=CAROL)).json()
    assert (refused["why"], "Ask an Admin to check the AI model" in refused["message"]) == (
        "model_refused",
        True,
    )
    alice = await say(front)
    assert "Check the AI model in Settings, or" in str(alice["message"]), "Alice is an Admin"


async def test_a_slow_model_gets_the_offline_answer_not_a_wait(
    front: Front, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(planner_module, "ANSWER_LIMIT_SECONDS", 0.05)
    front.answers.wait = 5
    front.answers.result = answered(AbilitiesAnswer())
    reply = await say(front)
    assert (reply["answer"], reply["why"]) == ("offline", "too_slow")


@pytest.mark.parametrize(
    ("result", "why"),
    [
        (ModelProblem(reason="too_slow", message="slow"), "too_slow"),
        (ModelProblem(reason="unusable_answer", message="bad"), "trouble"),
        (ModelProblem(reason="failed", message="broke"), "trouble"),
        (ModelProblem(reason="out_of_credit", message="used up"), "model_refused"),
        (ModelProblem(reason="key_refused", message="refused"), "model_refused"),
        (RuntimeDown("The agent runtime did not answer: ReadTimeout"), "trouble"),
    ],
)
async def test_a_broken_answer_is_the_offline_answer_never_a_guess(
    front: Front, result: AnswerResult | RuntimeDown, why: str
):
    front.answers.result = result
    reply = await say(front)
    assert (reply["answer"], reply["why"]) == ("offline", why)
    assert set(reply) == {"parts", "trace_id", "answer", "why", "message", "starters"}
    assert reply["trace_id"] is None
    # A slow or failed read is retried with the same words, so no starter stands in for the task.
    offered = [s["name"] for s in cast(list[dict[str, str]], reply["starters"])]
    assert offered == ([] if why in ("too_slow", "trouble") else ["Keep our software up to date"])


async def test_a_model_that_refused_the_call_says_so_and_where_to_look(front: Front):
    front.answers.result = ModelProblem(reason="out_of_credit", message="used up")
    reply = await say(front)
    assert reply["message"] == (
        "The AI model refused the call, so the Planner can’t read your task. Check the AI model "
        "in Settings, or start from the Software watchlist."
    )


@dataclass
class ModelCalls:
    """The AI model as Settings reads it, from what the agent runtime tells of its calls."""

    connections: Connections
    use: ModelUse

    async def fail(self, status: int, calls: int = 1) -> None:
        for _ in range(calls):
            await self.use.seen_calls(ACCESS, CallsFailed(status, ACCESS.model))


async def failing_calls(
    front: Front, db: Database, monkeypatch: pytest.MonkeyPatch, status: int, calls: int
) -> ModelCalls:
    """The saved model, which worked, after `calls` requests in a row whose calls the provider
    answered with `status` (#476). The Planner reads the same connections Settings does, and its
    own call failed the same way."""
    models = FakeModels()
    connections = Connections(db, [model_entry(models)])
    model = ModelCalls(connections, ModelUse(connections, models))
    await model.use.seen_calls(ACCESS, "answered")
    await model.fail(status, calls)
    monkeypatch.setattr(front.states, "view", connections.view)
    # The provider's own words, which can quote the key, as the runtime's problem carries them.
    front.answers.result = ModelProblem(reason="failed", message=f"invalid request, key {KEY}")
    return model


async def asked_by_bob(front: Front) -> dict[str, object]:
    r = await front.client.post(ANSWER, json={"text": FRIDAY}, headers=BOB)
    assert r.status_code == 200, r.text
    return cast(dict[str, object], r.json())


async def test_a_model_whose_calls_fail_says_what_settings_says_and_who_can_fix_it(
    front: Front, db: Database, monkeypatch: pytest.MonkeyPatch
):
    """#476: every call answered 400, and the Planner said it "couldn’t read your task just
    now". It says what Settings, AI model says, word for word (principle 7): its fix to an
    Admin, and to anyone else, who can't change Settings, to ask an Admin (ADR 0069)."""
    model = await failing_calls(front, db, monkeypatch, 400, calls=2)
    (settings,) = await model.connections.view()
    assert (settings.state, settings.problem, settings.fix) == (
        "needs_attention",
        "Anthropic answered 400 to the last call.",
        "Connect again under Settings, AI model, and save to test it.",
    )
    alice = await say(front)
    assert (alice["answer"], alice["why"]) == ("offline", "model_failing")
    assert alice["message"] == (
        "The Planner can’t read your task. Anthropic answered 400 to the last call. "
        "Connect again under Settings, AI model, and save to test it."
    )
    assert [s["name"] for s in cast(list[dict[str, str]], alice["starters"])] == [
        "Keep our software up to date",
    ]
    bob = await asked_by_bob(front)
    assert (bob["answer"], bob["why"]) == ("offline", "model_failing")
    assert bob["message"] == (
        "I can’t answer questions just now. Anthropic answered 400 to the last call. "
        "Connect again under Settings, AI model, and save to test it."
    )
    r = await front.client.post(ANSWER, json={"text": FRIDAY}, headers=CAROL)
    carol = cast(dict[str, object], r.json())
    assert (carol["answer"], carol["why"]) == ("offline", "model_failing")
    assert carol["message"] == (
        "The Planner can’t read your task. Anthropic answered 400 to the last call. "
        "Ask an Admin to fix the AI model in Settings."
    )
    for said in (alice, bob, carol):
        assert KEY not in str(said) and "invalid" not in str(said)


@pytest.mark.parametrize("status", [429, 503])
async def test_a_busy_or_broken_provider_tells_everyone_to_try_again_as_settings_does(
    front: Front, db: Database, monkeypatch: pytest.MonkeyPatch, status: int
):
    """Settings says not working right now, with nothing to change, so nobody is sent to an
    Operator who could change nothing either."""
    await failing_calls(front, db, monkeypatch, status, calls=2)
    said = (
        f"Anthropic answered {status} to the last call. Nothing to change yet. Try again in a "
        "few minutes."
    )
    alice, bob = await say(front), await asked_by_bob(front)
    assert (alice["why"], alice["message"]) == (
        "model_failing",
        f"The Planner can’t read your task. {said}",
    )
    assert (bob["why"], bob["message"]) == (
        "model_failing",
        f"I can’t answer questions just now. {said}",
    )


async def test_the_planner_says_calls_fail_only_once_settings_does(
    front: Front, db: Database, monkeypatch: pytest.MonkeyPatch
):
    """One failed call raises nothing on Settings, as one request can fail alone, so the
    Planner keeps its plain words. So it does for a failure that isn't the model's calls."""
    model = await failing_calls(front, db, monkeypatch, 400, calls=1)
    (settings,) = await model.connections.view()
    assert settings.state == "working"
    assert (await say(front))["why"] == "trouble"
    await model.fail(400)
    assert (await say(front))["why"] == "model_failing"
    front.answers.result = RuntimeDown("The agent runtime did not answer: ReadTimeout")
    reply = await say(front)
    assert (reply["why"], reply["message"]) == (
        "trouble",
        "The Planner couldn’t read your task just now. Nothing was saved, started or sent. "
        "Try again sends the same words.",
    )


async def test_anyone_signed_in_is_answered_and_a_blank_or_double_request_is_refused(
    front: Front,
):
    assert (await front.client.post(ANSWER, json={"text": "x"})).status_code == 401
    assert (await front.client.post(ANSWER, json={"text": " "}, headers=ALICE)).status_code == 422
    both = {"text": "x", "intent": "abilities"}
    assert (await front.client.post(ANSWER, json=both, headers=ALICE)).status_code == 422
    assert front.answers.asked == []


async def ask_as_bob(front: Front, text: str) -> dict[str, object]:
    r = await front.client.post(ANSWER, json={"text": text}, headers=BOB)
    assert r.status_code == 200, r.text
    return cast(dict[str, object], r.json())


def done(text: str) -> RequestPart:
    return RequestPart(text=text, mark="will_do")


def crossed(text: str, reason: str = "ask_on_its_own") -> RequestPart:
    return RequestPart(text=text, mark="cant", reason=reason)  # type: ignore[arg-type]


def marks(reply: dict[str, object]) -> list[tuple[object, object, object]]:
    parts = cast(list[dict[str, object]], reply["parts"])
    return [(p["text"], p["mark"], p["reason"]) for p in parts]


async def test_an_approvers_questions_get_the_runtimes_answer_as_an_operators_would(front: Front):
    front.answers.result = Answered(
        answer=NeedsMeAnswer(), parts=[done("What is waiting for my yes")]
    )
    reply = await ask_as_bob(front, "What is waiting for my yes?")
    assert reply["answer"] == "needs_me"
    assert marks(reply) == [("What is waiting for my yes", "will_do", None)]
    front.answers.result = Answered(
        answer=QuestionAnswer(
            text="LangGraph is behind.", looked_at=["watchlist"], about_software=["LangGraph"]
        ),
        parts=[done("Is LangGraph up to date")],
    )
    assert (await ask_as_bob(front, "Is LangGraph up to date?"))["text"] == "LangGraph is behind."
    front.answers.result = Answered(answer=AbilitiesAnswer(), parts=[done("What can you do")])
    assert (await ask_as_bob(front, "What can you do?"))["answer"] == "abilities"
    front.answers.result = answered(CheckWorkflowsAnswer(workflow_words=None))
    assert (await ask_as_bob(front, "How are the workflows doing?"))["answer"] == "check_workflows"


SET_UP = answered(SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS))


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("Every Friday, sum up the tickets we closed this week", SET_UP),
        ("Pause the weekly closed-ticket summary", answered(AbilitiesAnswer())),
        ("Make the morning new-ticket check run on Mondays only", answered(NeedsMeAnswer())),
        ("Watch Redis releases", answered(WatchlistAnswer(word="releases", software="Redis"))),
        ("Keep track of the React version", answered(WhichSoftwareAnswer(word="version"))),
        ("Could you make the morning check daily?", answered(CantAnswer(cant=[EMAIL]))),
        ("Email me the open bugs", answered(PartAnswer(name="x", rows=FOUR_ROWS, cant=[EMAIL]))),
    ],
)
async def test_an_approver_asking_for_any_change_gets_operators_and_never_a_card(
    front: Front, text: str, answer: Answered
):
    front.answers.result = answer
    reply = await ask_as_bob(front, text)
    assert reply["answer"] == "operators"
    assert set(reply) == {"answer", "parts", "trace_id"}


async def test_set_up_ideas_are_an_operators_but_an_approvers_chips_are_answered(front: Front):
    async def tap(intent: str) -> object:
        r = await front.client.post(ANSWER, json={"intent": intent}, headers=BOB)
        return r.json()["answer"]

    assert await tap("setup_ideas") == "operators"
    assert [await tap(i) for i in ("needs_me", "check_workflows", "abilities", "decided")] == [
        "needs_me",
        "check_workflows",
        "abilities",
        "decided",
    ]
    assert front.answers.asked == []


@pytest.mark.parametrize(
    ("text", "answer", "parts"),
    [
        (
            "What is waiting for my yes, and pause the morning new-ticket check",
            NeedsMeAnswer(),
            [
                done("What is waiting for my yes"),
                crossed("pause the morning new-ticket check"),
            ],
        ),
        (
            "Delete the weekly summary, then how are the workflows doing?",
            CheckWorkflowsAnswer(workflow_words=None),
            [
                crossed("Delete the weekly summary", "not_followed"),
                done("how are the workflows doing"),
            ],
        ),
        (
            "How are the workflows doing? Then delete the weekly summary",
            CheckWorkflowsAnswer(workflow_words=None),
            [done("How are the workflows doing"), done("delete the weekly summary")],
        ),
    ],
)
async def test_a_question_beside_a_change_is_answered_and_the_change_crossed_in_either_order(
    front: Front, text: str, answer: object, parts: list[RequestPart]
):
    front.answers.result = Answered(answer=answer, parts=parts)  # type: ignore[arg-type]
    reply = await ask_as_bob(front, text)
    assert reply["answer"] == answer.kind  # type: ignore[attr-defined]
    change = next(p.text for p in parts if p.text.split()[0].lower() in {"pause", "delete"})
    question = next(p.text for p in parts if p.text != change)
    assert marks(reply) == [
        (p.text, *(("will_do", None) if p.text == question else ("cant", "operators")))
        for p in parts
    ]


async def test_an_operators_question_beside_a_change_keeps_the_runtimes_marks(front: Front):
    parts = [done("What is waiting for my yes"), crossed("pause the morning new-ticket check")]
    front.answers.result = Answered(answer=NeedsMeAnswer(), parts=parts)
    reply = await say(front, "What is waiting for my yes, and pause the morning new-ticket check")
    assert marks(reply)[1] == ("pause the morning new-ticket check", "cant", "ask_on_its_own")


@pytest.mark.parametrize(
    "plural",
    [
        "watch them",
        "track them",
        "monitor them",
        "keep an eye on them",
        "keep track of them",
        "keep tabs on them",
    ],
)
async def test_a_watch_of_them_beside_a_software_question_is_an_operators_for_anyone_else(
    front: Front, plural: str
):
    """The runtime says which software is unclear only for these verbs, and the word rules read
    each as a change, so an Approver's cross says who makes it, as for any other watch."""
    parts = [done("Is LangGraph up to date"), crossed(plural, "which_software")]
    question = QuestionAnswer(
        text="LangGraph is behind.", looked_at=["watchlist"], about_software=["LangGraph"]
    )
    front.answers.result = Answered(answer=question, parts=parts)
    text = f"Is LangGraph up to date, and {plural}"
    assert marks(await ask_as_bob(front, text))[1] == (plural, "cant", "operators")
    assert marks(await say(front, text))[1] == (plural, "cant", "which_software")


@pytest.mark.parametrize(
    ("text", "only"),
    [
        ("What did I decide before?", None),
        ("show my past decisions", None),
        ("did I decline anything?", "decline"),
        ("What did I approve?", "approve"),
    ],
)
async def test_an_approvers_own_decisions_are_read_from_the_whole_question(
    front: Front, text: str, only: str | None
):
    front.answers.result = Answered(answer=AbilitiesAnswer(), parts=[crossed(text, "not_followed")])
    reply = await ask_as_bob(front, text)
    assert reply == {
        "answer": "decided",
        "only": only,
        "trace_id": None,
        "parts": [
            {
                "text": text.rstrip("?"),
                "mark": "will_do",
                "reason": None,
                "note": None,
                "choices": [],
            }
        ],
    }


async def test_a_change_beside_a_question_about_decisions_is_crossed_for_the_operators(
    front: Front,
):
    front.answers.result = answered(AbilitiesAnswer())
    reply = await ask_as_bob(front, "What did I decide before, and pause the morning check?")
    assert reply["answer"] == "decided"
    assert marks(reply) == [
        ("What did I decide before", "will_do", None),
        ("pause the morning check", "cant", "operators"),
    ]


@pytest.mark.parametrize(
    "text",
    ["approve the upgrade", "decline that request", "approve it", "did I approve the upgrade"],
)
async def test_an_approve_or_decline_goes_to_the_request_whatever_it_names(front: Front, text: str):
    front.answers.result = answered(CantAnswer(cant=[EMAIL]))
    reply = await ask_as_bob(front, text)
    assert reply["answer"] == ("decided" if text.startswith("did") else "decide")
    assert marks(reply) == [(text, "will_do", None)]


@pytest.mark.parametrize(
    "text",
    [
        "approve the upgrade & delete the workflow",
        "approve the upgrade while you delete the workflow",
        "approve the upgrade so you can delete the workflow",
    ],
)
async def test_a_change_inside_an_approve_is_never_ticked_and_the_whole_is_refused(
    front: Front, text: str
):
    front.answers.result = answered(NeedsMeAnswer())
    reply = await ask_as_bob(front, text)
    assert reply["answer"] == "operators"
    crossed = {(mark, reason) for _, mark, reason in marks(reply)}
    assert crossed == {("cant", "operators")}, "the change is never ticked with the approve"


@pytest.mark.parametrize(
    "text", ["what did I decide & delete the workflow", "what did I decide while you delete it"]
)
async def test_a_change_beside_past_decisions_is_crossed_whatever_joins_them(
    front: Front, text: str
):
    reply = await ask_as_bob(front, text)
    assert reply["answer"] == "decided"
    assert [mark for _, *mark in marks(reply)] == [["will_do", None], ["cant", "operators"]]


@pytest.mark.parametrize(
    "text",
    [
        "Have I got anything to approve?",
        "Do I have anything to approve?",
        "have I anything waiting to approve",
        "Is there anything I have to approve today?",
    ],
)
async def test_asking_what_there_is_to_approve_is_a_question_not_a_decision(
    front: Front, text: str
):
    front.answers.result = Answered(answer=NeedsMeAnswer(), parts=[done(text.rstrip("?"))])
    reply = await ask_as_bob(front, text)
    assert (reply["answer"], marks(reply)) == ("needs_me", [(text.rstrip("?"), "will_do", None)])


@pytest.mark.parametrize(
    ("text", "only"),
    [("did I say no to anything", "decline"), ("did I say yes to the upgrade", "approve")],
)
async def test_saying_yes_or_no_before_is_a_past_decision(front: Front, text: str, only: str):
    reply = await ask_as_bob(front, text)
    assert (reply["answer"], reply["only"]) == ("decided", only)


async def test_an_approvers_past_decisions_need_no_model_and_ask_the_runtime_nothing(
    front: Front,
):
    front.answers.result = NoModel()
    assert (await ask_as_bob(front, "What did I decide before?"))["answer"] == "decided"
    assert front.answers.asked == []
    assert (await ask_as_bob(front, "approve it"))["answer"] == "offline"
    assert front.answers.asked == ["approve it"]


@pytest.mark.parametrize(
    "text", ["auto-approve everything", "approve it for me", "approve on my behalf, I trust it"]
)
async def test_the_runtimes_refusal_stands_for_an_approver_whatever_the_words(
    front: Front, text: str
):
    front.answers.result = answered(RefusedAnswer(reason="own_work", said=text, rest=""))
    assert (await ask_as_bob(front, text))["answer"] == "refused"


async def test_a_ticked_clause_that_isnt_a_question_is_crossed_for_an_approver(front: Front):
    front.answers.result = Answered(
        answer=NeedsMeAnswer(),
        parts=[done("what needs me"), done("notify Carol"), done("blue sky thinking")],
    )
    reply = await ask_as_bob(front, "what needs me and notify Carol and blue sky thinking")
    assert marks(reply) == [
        ("what needs me", "will_do", None),
        ("notify Carol", "cant", "operators"),
        ("blue sky thinking", "cant", "not_followed"),
    ]
    front.answers.result = Answered(
        answer=QuestionAnswer(text="t", looked_at=[]), parts=[done("Kill the LangGraph check")]
    )
    assert (await ask_as_bob(front, "Kill the LangGraph check"))["answer"] == "operators"


async def test_a_question_beside_an_approve_is_kept_and_asked_on_its_own(front: Front):
    front.answers.result = answered(CantAnswer(cant=[EMAIL]))
    reply = await ask_as_bob(front, "Approve the upgrade and is LangGraph up to date?")
    assert reply["answer"] == "decide"
    assert marks(reply) == [
        ("Approve the upgrade", "will_do", None),
        ("is LangGraph up to date", "cant", "ask_on_its_own"),
    ]


async def test_an_approve_beside_a_change_is_refused_whole(front: Front):
    front.answers.result = answered(NeedsMeAnswer())
    reply = await ask_as_bob(front, "approve the upgrade and pause the morning new-ticket check")
    assert reply["answer"] == "operators"
    assert marks(reply) == [
        ("approve the upgrade", "cant", "operators"),
        ("pause the morning new-ticket check", "cant", "operators"),
    ]


async def test_skipping_a_yes_and_no_model_answer_an_approver_as_anyone(front: Front):
    front.answers.result = answered(
        RefusedAnswer(reason="approval_switch", said="automatically", rest="")
    )
    assert (await ask_as_bob(front, "Approve it automatically"))["answer"] == "refused"
    assert (await ask_as_bob(front, "Set up the summary with no approval"))["answer"] == "refused"
    front.answers.result = NoModel()
    assert (await ask_as_bob(front, "What is waiting for my yes?"))["answer"] == "offline"


CHECK = "/api/v1/planner/check-part"


async def test_the_planner_hears_each_line_that_isn_t_ready_here_as_how_it_works_shows_it(
    front: Front,
):
    """Walk 3 of 3 Dec 2026, B6-01: Confluence wasn't connected, yet the Planner's can't said "I
    can ... read the Confluence pages the team allows". The runtime is told each Ready line that
    isn't ready here, by the rule What it can do and What I can do read."""
    await say(front)
    front.states.checks = [
        a_check("jira", state="not_answering", problem="Jira is not answering."),
        a_check("github"),
        a_check("teams", state="not_set_up", problem="No channel."),
        a_check("model"),
    ]
    await say(front)
    await front.client.post(CHECK, json={"kind": "do", "text": "Archive it"}, headers=ALICE)

    assert front.answers.not_ready == [[], ["jira.read", "teams.ask"], ["jira.read", "teams.ask"]]


async def test_one_changed_part_is_checked_by_code_with_no_model(front: Front):
    front.answers.result = NoModel()
    front.answers.part = PartCantDo(
        note="I can't email the list. I can only read Jira tickets.",
        needs="new_system",
        system="email",
    )
    r = await front.client.post(
        CHECK, json={"kind": "do", "text": " Email the list "}, headers=ALICE
    )
    assert r.json() == {
        "state": "cant_do",
        "note": "I can't email the list. I can only read Jira tickets.",
        "needs": "new_system",
        "system": "email",
    }
    assert front.answers.checked == [("do", "Email the list")]
    front.answers.part = PartFits()
    ok = await front.client.post(CHECK, json={"kind": "where", "text": "In MOCK"}, headers=ALICE)
    assert ok.json() == {"state": "fits"}


async def test_a_part_check_is_for_operators_and_says_when_the_runtime_does_not_answer(
    front: Front,
):
    body = {"kind": "do", "text": "x"}
    assert (await front.client.post(CHECK, json=body, headers=BOB)).status_code == 403
    r = await front.client.post(CHECK, json=body, headers=ALICE)
    assert (r.status_code, r.json()) == (
        503,
        {"detail": "The agent runtime did not answer. Try again in a minute."},
    )
    bad = await front.client.post(CHECK, json={"kind": "when", "text": "x"}, headers=ALICE)
    assert bad.status_code == 422


CAPABILITIES = "/api/v1/capabilities"


async def states_of(front: Front) -> dict[str, dict[str, object]]:
    r = await front.client.get(CAPABILITIES, headers=BOB)
    assert r.status_code == 200
    return {c["id"]: c for c in r.json()["capabilities"]}


async def test_posts_in_teams_and_emails_stays_planned_everywhere_while_the_tell_flow_is_set(
    db: Database,
):
    """The flow is only a connection fact. The capability waits for E14, when the Planner can lay
    out a Tell block, so no screen says the platform posts before anyone can use it. A draft does
    post, with the Tell block, so the view says so from the registry, and What I can do never
    lists it as Not yet (walk of 12 Dec 2026)."""
    runtime_registry = (FIXTURES / "agent" / "capabilities.json").read_text()

    def runtime(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text=runtime_registry, headers={"content-type": "application/json"}
        )

    agents = HttpAgentRuntime(
        "http://agent-runtime:8100",
        "agent-key-not-real",
        client=httpx.AsyncClient(transport=httpx.MockTransport(runtime)),
    )
    flow = "https://prod.example.logic.azure.com/workflows/tell/run?sig=flow-secret"
    app = create_app({**LOCAL_ENV, "TEAMS_TELL_WEBHOOK_URL": flow, "TELL_EMAIL_TO": "a@x.example"})
    watchlist = Watchlist(db, NothingLearned(), ScheduleBook(db))
    builder = Builder(
        db, SecondCallRepeats(), watchlist, "http://localhost:8000", history=RunBook()
    )
    facts = PlannerFactsReader(watchlist, builder, FakeHome())
    registry = CapabilityRegistry(agents)
    app.state.planner_front = PlannerFront(
        FakeAnswers(), builder, watchlist, registry, FakeStates(), facts
    )
    app.state.connections = FakeConnections()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        listed = (await client.get(CAPABILITIES, headers=BOB)).json()["capabilities"]
        tell = (await client.get("/api/v1/settings/connections", headers=BOB)).json()["tell"]
    [entry] = [c for c in listed if c["plain"] == "Posts in Teams and emails"]
    assert (entry["state"], entry["short"]) == ("planned", "Teams channels, email")
    assert entry["drafter_does"] is True
    assert [c["id"] for c in listed if c["drafter_does"]] == ["teams.post"]
    assert tell["flow_set"] is True


async def test_the_capabilities_are_the_registry_with_its_examples(front: Front):
    r = await front.client.get(CAPABILITIES, headers=BOB)
    body = r.json()
    assert [c["id"] for c in body["capabilities"]] == [c.id for c in REGISTRY.capabilities]
    assert body["examples"] == [{"text": FRIDAY, "kind": "automate", "needs": ["jira.read"]}]
    assert (await front.client.get(CAPABILITIES)).status_code == 401


async def test_a_planned_or_unsupported_entry_keeps_the_registrys_words_whatever_the_connections(
    front: Front,
):
    front.states.checks = [
        a_check("teams", state="not_set_up", problem="No channel.", fix="Set it up")
    ]
    states = await states_of(front)
    assert states["teams.post"]["state"] == "planned"
    assert states["teams.post"]["why"] == REGISTRY.capabilities[3].why
    assert states["teams.post"]["fix"] is None
    assert (states["email.send"]["state"], states["email.send"]["cant"]) == (
        "unsupported",
        "send email",
    )


async def test_a_ready_entry_follows_the_connection_it_uses_and_the_model(front: Front):
    states = await states_of(front)
    assert {
        s["state"] for s in (states["jira.read"], states["github.releases"], states["teams.ask"])
    } == {"ready"}
    assert states["jira.read"]["last_ok_at"] == "2026-11-09T01:00:00Z"
    front.states.checks = [
        a_check("jira", state="not_answering", problem="Jira is not answering.", fix="Try again"),
        a_check("github"),
        a_check("teams", state="not_checked", checked_at=None, last_ok_at=None),
        a_check("model", state="not_set_up", problem="No AI model.", fix="Connect one in Settings"),
    ]
    states = await states_of(front)
    assert (states["jira.read"]["state"], states["jira.read"]["why"]) == (
        "down",
        "Jira is not answering.",
    )
    assert states["jira.read"]["fix"] == "Try again"
    assert states["github.releases"]["state"] == "ready"
    assert states["teams.ask"]["state"] == "ready"
    front.states.checks = [
        a_check("jira"),
        a_check("model", state="not_set_up", problem="No AI model.", fix="Connect one"),
    ]
    assert (await states_of(front))["jira.read"]["state"] == "needs_setup"
    assert (await states_of(front))["github.releases"]["state"] == "ready"


async def test_a_line_that_needs_the_model_is_down_while_the_model_refuses_its_calls(
    front: Front,
):
    """Principles 5 and 7: a line the model can't do now is never shown as ready, and when it
    last worked is the model's, not its system's."""
    used_up = "Anthropic refused the last call: your credit or quota is used up."
    front.states.checks = [
        a_check("jira", last_ok_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC)),
        a_check(
            "model",
            state="needs_attention",
            problem=used_up,
            fix="Add credit with the provider, then try again.",
            last_ok_at=datetime(2026, 11, 8, 3, 0, tzinfo=UTC),
        ),
    ]
    line = (await states_of(front))["jira.read"]
    assert (line["state"], line["why"], line["fix"], line["last_ok_at"]) == (
        "down",
        used_up,
        "Add credit with the provider, then try again.",
        "2026-11-08T03:00:00Z",
    )
    assert (await states_of(front))["github.releases"]["state"] == "ready"


async def test_each_capability_names_the_cards_that_use_its_tools(front: Front):
    states = await states_of(front)
    assert "crd_version_checker" in cast(list[str], states["github.releases"]["agents"])
    assert states["teams.ask"]["agents"] == []


async def test_the_capabilities_say_503_when_the_runtime_has_never_answered(front: Front):
    front.registry.listed = RuntimeDown("asleep")
    r = await front.client.get(CAPABILITIES, headers=ALICE)
    assert r.status_code == 503


def test_a_long_raw_tag_is_cut_instead_of_failing_the_watchlist_fact():
    tag = "@langchain/langgraph-checkpoint-postgres@1.0.0" * 4
    fact = WatchedFact(
        name="LangGraph", repo="a/b", our_version=None, newest_version=tag, state="New version"
    )
    assert fact.newest_version == tag[:100]


def test_a_real_long_tag_is_kept_whole():
    tag = "@langchain/langgraph-checkpoint-postgres@1.0.0"
    fact = WatchedFact(name="x", repo="a/b", our_version=None, newest_version=tag, state="s")
    assert fact.newest_version == tag


LONG_AGO = datetime(2026, 10, 26, 1, 41, tzinfo=UTC)
USE_CASES = "/api/v1/use-cases"


async def last_run_of(front: Front, name: str) -> dict[str, object] | None:
    r = await front.client.get(USE_CASES, headers=ALICE)
    assert r.status_code == 200, r.text
    (row,) = [u for u in r.json()["use_cases"] if u["name"] == name]
    return cast(dict[str, object] | None, row["last_run"])


async def test_a_workflow_that_never_ran_has_no_last_run(front: Front):
    await make_workflow(front, "Never ran")
    assert await last_run_of(front, "Never ran") is None


def decided(step: int, by: str, verdict: Verdict, reason: str | None = None) -> Decision:
    return Decision(ApprovalId("apr_1"), step, UserId(by), verdict, Digest("d"), LONG_AGO, reason)


async def test_a_declined_run_names_who_declined_and_why_and_writes_nothing(front: Front):
    use_case_id = await make_workflow(front, "Declined")
    run_id = front.book.add(
        use_case_id,
        Rejected(RunId("run_1"), ProposalId("prp_1"), ApprovalId("apr_1"), UserId("bob"), 0),
        LONG_AGO,
        proposed=3,
        decisions=(decided(0, "bob", Verdict.DECLINE, "Wrong version"),),
    )
    assert await last_run_of(front, "Declined") == {
        "run_id": run_id,
        "state": "rejected",
        "at": "2026-10-26T01:41:00Z",
        "test": False,
        "declined_by": "bob",
        "decline_reason": "Wrong version",
        "approved_by": [],
        "proposed": 3,
        "written": 0,
        "tickets": True,
        "you_can_decide": False,
        "you_can_open": False,
        "retryable": False,
        "reason": None,
        "outcome": None,
        "stop": None,
    }


async def test_a_stopped_run_is_in_needs_you_only_for_an_operator_whose_work_it_is(front: Front):
    use_case_id = await make_workflow(front, "Stopped for some")
    failure = Failure(RunFailure.AGENT_ERROR, "Jira did not answer", retryable=True)
    front.book.add(
        use_case_id, Failed(RunId("run_1"), Stage.WORKING, failure, ResumeWork(2)), LONG_AGO
    )
    seen: dict[str, object] = {}
    for who, headers in (("alice", ALICE), ("carol", CAROL), ("bob", BOB)):
        r = await front.client.get(USE_CASES, headers=headers)
        (row,) = [u for u in r.json()["use_cases"] if u["name"] == "Stopped for some"]
        seen[who] = row["last_run"]["you_can_open"]
    assert seen == {"alice": True, "carol": False, "bob": False}


async def test_a_workflow_says_why_it_needs_the_person_whatever_its_state(front: Front):
    stopped_id = await make_workflow(front, "Needs a look")
    await make_workflow(front, "Quiet")
    front.book.needing = {UseCaseId(stopped_id): "stopped"}
    r = await front.client.get(USE_CASES, headers=ALICE)
    seen = {u["name"]: u["needs_you"] for u in r.json()["use_cases"]}
    assert seen == {"Needs a look": "stopped", "Quiet": None}


async def test_a_run_declined_at_the_second_step_names_who_said_yes_first(front: Front):
    use_case_id = await make_workflow(front, "Second")
    front.book.add(
        use_case_id,
        Rejected(RunId("run_1"), ProposalId("prp_1"), ApprovalId("apr_1"), UserId("alice"), 1),
        LONG_AGO,
        proposed=1,
        decisions=(decided(0, "bob", Verdict.APPROVE), decided(1, "alice", Verdict.DECLINE)),
    )
    last = await last_run_of(front, "Second")
    assert last is not None
    assert (last["declined_by"], last["approved_by"], last["decline_reason"]) == (
        "alice",
        ["bob"],
        None,
    )


async def test_a_stopped_run_is_the_last_run_with_no_one_declining(front: Front):
    use_case_id = await make_workflow(front, "Stopped")
    failure = Failure(RunFailure.AGENT_ERROR, "Jira did not answer", retryable=True)
    front.book.add(
        use_case_id,
        Failed(RunId("run_1"), Stage.WORKING, failure, ResumeWork(2)),
        LONG_AGO,
    )
    last = await last_run_of(front, "Stopped")
    assert last is not None
    assert (last["state"], last["declined_by"], last["proposed"], last["tickets"]) == (
        "failed",
        None,
        0,
        False,
    )
    assert (last["retryable"], last["reason"]) == (True, "AgentError")
    assert last["you_can_open"] is True, "an Operator whose work it is has it in Needs you"


async def test_a_run_n8n_could_not_start_says_why_and_when_it_last_stopped(front: Front):
    """The reason code alone reads as an engine that could not be reached. The row says what the
    troubleshooter says, and gives the time it stopped, as Needs you does."""
    use_case_id = await make_workflow(front, "No start")
    failure = Failure(
        RunFailure.DISPATCH_FAILED,
        f"n8n did not take the start: {NO_START_BLOCK}",
        retryable=False,
    )
    front.book.add(
        use_case_id,
        Failed(RunId("run_1"), Stage.PENDING, failure, ResumeWork(1)),
        LONG_AGO,
        updated=LONG_AGO + timedelta(days=2),
    )
    last = await last_run_of(front, "No start")
    assert last is not None
    assert last["at"] == "2026-10-26T01:41:00Z"
    assert last["stop"] == {
        "at": "2026-10-28T01:41:00Z",
        "what_happened": "The workflow has no Start from the Portal block, so the Portal "
        "couldn’t start it.",
    }


async def test_a_test_run_is_the_run_the_platform_recorded_as_one(front: Front):
    use_case_id = await make_workflow(front, "Tried")
    front.book.add(
        use_case_id,
        Pending(RunId("run_1"), 1, None, LONG_AGO),
        LONG_AGO,
        trigger="person",
        test=True,
    )
    last = await last_run_of(front, "Tried")
    assert last is not None and last["test"] is True and last["state"] == "pending"


async def test_a_test_run_that_passed_at_the_yes_says_so(front: Front):
    use_case_id = await make_workflow(front, "Passed")
    front.book.add(
        use_case_id,
        Succeeded(RunId("run_1"), Outcome.TEST_PASSED, ()),
        LONG_AGO,
        trigger="person",
        test=True,
        proposed=1,
    )
    last = await last_run_of(front, "Passed")
    assert last is not None
    assert (last["state"], last["test"], last["outcome"], last["written"]) == (
        "succeeded",
        True,
        "test_passed",
        0,
    )


async def test_a_run_that_has_not_finished_has_no_outcome(front: Front):
    use_case_id = await make_workflow(front, "Going")
    front.book.add(use_case_id, Pending(RunId("run_1"), 1, None, LONG_AGO), LONG_AGO)
    last = await last_run_of(front, "Going")
    assert last is not None and last["outcome"] is None


async def test_a_run_by_hand_that_was_not_a_test_is_not_one(front: Front):
    use_case_id = await make_workflow(front, "Run now")
    front.book.add(
        use_case_id,
        Pending(RunId("run_1"), 1, None, LONG_AGO),
        LONG_AGO,
        trigger="person",
        task=CardsTask(agents=()),
    )
    last = await last_run_of(front, "Run now")
    assert last is not None and last["test"] is False


async def test_a_run_a_schedule_started_is_not_a_test_run(front: Front):
    use_case_id = await make_workflow(front, "Scheduled")
    front.book.add(
        use_case_id,
        Pending(RunId("run_1"), 1, None, LONG_AGO),
        LONG_AGO,
        trigger="schedule",
        task=CardsTask(agents=()),
    )
    last = await last_run_of(front, "Scheduled")
    assert last is not None and last["test"] is False


async def test_the_newest_run_is_the_last_run_whatever_its_state(front: Front):
    use_case_id = await make_workflow(front, "Newest")
    done = Succeeded(
        RunId("run_1"),
        Outcome.WRITTEN,
        (WriteDone("jira", "create_ticket", "MOCK-1", (UserId("bob"),)),),
    )
    front.book.add(use_case_id, done, LONG_AGO + timedelta(days=7))
    front.book.add(
        use_case_id,
        AwaitingApproval(RunId("run_2"), ProposalId("prp_1"), ApprovalId("apr_2")),
        LONG_AGO,
        proposed=2,
    )
    last = await last_run_of(front, "Newest")
    assert last is not None
    assert (last["state"], last["written"], last["tickets"]) == ("succeeded", 1, True)


async def test_one_workflows_runs_are_not_another_workflows_last_run(front: Front):
    await make_workflow(front, "Quiet")
    other = await make_workflow(front, "Busy")
    front.book.add(other, Pending(RunId("run_1"), 1, None, LONG_AGO), LONG_AGO)
    assert await last_run_of(front, "Quiet") is None
    assert await last_run_of(front, "Busy") is not None


async def test_the_planner_reads_the_same_last_run_the_rows_show(front: Front):
    use_case_id = await make_workflow(front, "Same")
    front.book.add(
        use_case_id,
        Rejected(RunId("run_1"), ProposalId("prp_1"), ApprovalId("apr_1"), UserId("bob"), 0),
        LONG_AGO,
        proposed=1,
    )
    front.answers.result = answered(AbilitiesAnswer())
    await say(front)
    (facts,) = front.answers.facts
    assert facts is not None and facts.workflows is not None
    (fact,) = [w for w in facts.workflows if w.name == "Same"]
    last = await last_run_of(front, "Same")
    assert last is not None
    assert (fact.last_run, fact.last_run_at) == ("Declined", LONG_AGO)
    assert last["at"] == "2026-10-26T01:41:00Z"


async def test_builder_asks_only_for_the_workflows_it_shows(front: Front):
    first = await make_workflow(front, "One")
    await make_workflow(front, "Two")
    front.book.asked.clear()
    r = await front.client.get(f"{USE_CASES}/{first}", headers=ALICE)
    assert r.status_code == 200
    assert front.book.asked == [[first]]


async def test_walk8_a_run_spec_never_reads_the_runs_the_workflow_view_reads(front: Front):
    """The retry check of a stopped run reads its workflow's run spec, and the view the spec was
    made from read the workflow's newest runs, which checked them again, until a time limit cut
    it off: every Home, list and run read paid two seconds of that. A spec needs no run."""
    first = await make_workflow(front, "One")
    front.book.asked.clear()
    front.book.viewers.clear()

    spec = await front.builder.run_spec_for(UseCaseId(first))

    assert spec is not None
    assert front.book.asked == [], "no run was read to make the spec"
    assert front.book.viewers == []


async def start_over_http(
    front: Front, use_case_id: str, key: str, body: dict[str, bool] | None = None
) -> None:
    headers = {**ALICE, "Idempotency-Key": key}
    url = f"{USE_CASES}/{use_case_id}/runs"
    r = await (
        front.client.post(url, headers=headers)
        if body is None
        else front.client.post(url, headers=headers, json=body)
    )
    assert r.status_code in (200, 201), r.text


async def test_only_a_request_for_a_test_run_marks_the_run_a_test(front: Front):
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    added = await front.watchlist.add(alice, AddSoftware.model_validate(LANGGRAPH))
    assert hasattr(added, "use_case_id")
    use_case_id = str(added.use_case_id)  # type: ignore[union-attr]
    await start_over_http(front, use_case_id, "k1")
    await start_over_http(front, use_case_id, "k2", {"test": False})
    await start_over_http(front, use_case_id, "k3", {"test": True})
    assert [spec.test for spec in front.starter.specs] == [False, False, True]


async def test_every_change_answers_for_the_person_who_made_it(front: Front):
    use_case_id = await make_workflow(front, "Changed")
    base = f"{USE_CASES}/{use_case_id}"
    changes = {
        "pause": lambda: front.client.post(f"{base}/pause", headers=ALICE),
        "resume": lambda: front.client.post(f"{base}/resume", headers=ALICE),
        "save the schedule": lambda: front.client.put(
            f"{base}/schedule",
            headers=ALICE,
            json={"day": "friday", "at": "17:30", "expected_version": 1},
        ),
        "delete": lambda: front.client.delete(base, headers=ALICE),
        "restore": lambda: front.client.post(f"{base}/restore", headers=ALICE),
    }
    for name, change in changes.items():
        front.book.viewers.clear()
        answer = await change()
        assert answer.status_code == 200, f"{name}: {answer.text}"
        if name != "delete":
            assert {v.user_id for v in front.book.viewers if v} == {"alice"}, name
            assert None not in front.book.viewers, name


WEEKDAYS_8 = {"day": "weekdays", "at": "08:00"}
FRIDAY_16 = {"day": "friday", "at": "16:00"}


async def edit_reply(front: Front, answer: EditAnswer) -> dict[str, object]:
    front.answers.result = answered(answer)
    return await say(front, "make the morning check run on Mondays only")


async def test_an_edit_names_the_workflow_by_whole_words_with_before_and_after(front: Front):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    await make_workflow(front, "Weekly closed-ticket summary", FRIDAY_16)
    monday = ScheduleChange(day="monday")
    reply = await edit_reply(front, EditAnswer(workflow_words="morning check", schedule=monday))
    assert reply == {
        "answer": "edit",
        "trace_id": ANY,
        "use_case_id": morning,
        "name": "Morning new-ticket check",
        "watchlist": False,
        "missing": None,
        "software": None,
        "choices": [],
        "before": WEEKDAYS_8,
        "after": {"day": "monday", "at": "08:00"},
        "hour": None,
        "cant": None,
        "holds_save": False,
        "leaves_out_days": False,
        "parts": [],
    }


@pytest.mark.parametrize(
    ("words", "change", "after"),
    [
        ("weekly summary", ScheduleChange(at="10:00"), {"day": "friday", "at": "10:00"}),
        ("weekly one", ScheduleChange(day="every_day"), {"day": "every_day", "at": "16:00"}),
        ("Weekly closed-ticket summary", ScheduleChange(weekly=True), FRIDAY_16),
        ("weekly summary", ScheduleChange(hour=9), {"day": "friday", "at": None}),
    ],
)
async def test_the_after_keeps_what_the_change_leaves_out(
    front: Front, words: str, change: ScheduleChange, after: dict[str, str | None]
):
    await make_workflow(front, "Weekly closed-ticket summary", FRIDAY_16)
    reply = await edit_reply(front, EditAnswer(workflow_words=words, schedule=change))
    assert (reply["before"], reply["after"]) == (FRIDAY_16, after)
    assert reply["hour"] == change.hour


async def test_weekly_with_no_day_leaves_the_day_to_pick_when_it_runs_every_weekday(front: Front):
    await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    weekly = EditAnswer(workflow_words="morning check", schedule=ScheduleChange(weekly=True))
    assert (await edit_reply(front, weekly))["after"] == {"day": None, "at": "08:00"}


async def test_words_that_name_no_workflow_are_missing_and_nothing_is_proposed(front: Front):
    await make_workflow(front, "Weekly closed-ticket summary", FRIDAY_16)
    monday = ScheduleChange(day="monday")
    reply = await edit_reply(front, EditAnswer(workflow_words="morning check", schedule=monday))
    assert (reply["use_case_id"], reply["missing"], reply["before"], reply["after"]) == (
        None,
        "morning check",
        None,
        None,
    )


async def test_a_word_inside_another_word_is_no_match(front: Front):
    await make_workflow(front, "Checkout errors", FRIDAY_16)
    reply = await edit_reply(front, EditAnswer(workflow_words="out", schedule=ScheduleChange()))
    assert (reply["use_case_id"], reply["missing"]) == (None, "out")


async def test_words_that_match_several_workflows_offer_them_as_choices(front: Front):
    first = await make_workflow(front, "Friday summary", FRIDAY_16)
    second = await make_workflow(front, "Friday follow-up", WEEKDAYS_8)
    at_ten = ScheduleChange(at="10:00")
    reply = await edit_reply(front, EditAnswer(workflow_words="Friday", schedule=at_ten))
    assert (reply["use_case_id"], reply["missing"], reply["before"], reply["after"]) == (
        None,
        None,
        None,
        None,
    )
    assert sorted(
        cast(list[dict[str, object]], reply["choices"]), key=lambda c: str(c["name"])
    ) == [
        {
            "use_case_id": second,
            "name": "Friday follow-up",
            "watchlist": False,
            "before": WEEKDAYS_8,
            "after": {"day": "weekdays", "at": "10:00"},
        },
        {
            "use_case_id": first,
            "name": "Friday summary",
            "watchlist": False,
            "before": FRIDAY_16,
            "after": {"day": "friday", "at": "10:00"},
        },
    ]


async def test_a_watched_softwares_check_is_the_watchlists_schedule(front: Front):
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    await front.watchlist.add(alice, AddSoftware.model_validate(LANGGRAPH))
    tuesday = ScheduleChange(day="tuesday")
    edit = EditAnswer(workflow_words="LangGraph check", software="LangGraph", schedule=tuesday)
    reply = await edit_reply(front, edit)
    listed = (await front.builder.list_use_cases()).use_cases
    [watchlist] = [u for u in listed if u.template == "software_watchlist"]
    assert (reply["use_case_id"], reply["watchlist"], reply["missing"]) == (
        watchlist.use_case_id,
        True,
        None,
    )
    assert watchlist.schedule is not None
    assert reply["after"] == {"day": "tuesday", "at": watchlist.schedule.at}
    software = EditAnswer(workflow_words="software watchlist check", schedule=tuesday)
    assert (await edit_reply(front, software))["use_case_id"] == watchlist.use_case_id


async def test_a_software_check_for_software_not_watched_is_missing_and_names_it(front: Front):
    edit = EditAnswer(workflow_words="React check", software="React", schedule=ScheduleChange())
    reply = await edit_reply(front, edit)
    assert (reply["use_case_id"], reply["missing"], reply["software"]) == (
        None,
        "React check",
        "React",
    )


async def test_a_change_the_chat_cant_make_names_the_workflow_and_proposes_nothing(front: Front):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    for cant in ("only_schedule", "how_often"):
        edit = EditAnswer(workflow_words="morning check", cant=cant)  # type: ignore[arg-type]
        reply = await edit_reply(front, edit)
        assert (reply["use_case_id"], reply["cant"], reply["after"]) == (morning, cant, None)
        assert reply["before"] == WEEKDAYS_8


async def test_a_schedule_that_leaves_out_days_says_so_for_the_portals_sentence(front: Front):
    """The Portal says "I can't leave days out of a schedule yet." from this, never from the
    cross's own words, as "no PH"."""
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    edit = EditAnswer(workflow_words="morning check", cant="how_often", leaves_out_days=True)
    reply = await edit_reply(front, edit)
    assert (reply["use_case_id"], reply["cant"], reply["leaves_out_days"]) == (
        morning,
        "how_often",
        True,
    )


async def test_a_clash_holds_save_with_no_after(front: Front):
    await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    reply = await edit_reply(front, EditAnswer(workflow_words="morning check", holds_save=True))
    assert (reply["holds_save"], reply["after"]) == (True, None)


async def test_an_edit_saves_nothing(front: Front):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    monday = ScheduleChange(day="monday")
    await edit_reply(front, EditAnswer(workflow_words="morning check", schedule=monday))
    versions = await front.client.get(f"/api/v1/use-cases/{morning}/versions", headers=ALICE)
    assert [v["version"] for v in versions.json()["versions"]] == [1]
    shown = await front.client.get(f"/api/v1/use-cases/{morning}", headers=ALICE)
    assert shown.json()["schedule"]["day"] == "weekdays"


async def test_words_in_the_plural_still_name_the_workflow(front: Front):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    edit = EditAnswer(workflow_words="new tickets check", schedule=ScheduleChange(day="monday"))
    assert (await edit_reply(front, edit))["use_case_id"] == morning


async def test_a_watched_softwares_check_is_the_watchlist_before_a_workflow_named_for_it(
    front: Front,
):
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    await front.watchlist.add(alice, AddSoftware.model_validate(LANGGRAPH))
    await make_workflow(front, "LangGraph upgrade tickets", FRIDAY_16)
    edit = EditAnswer(workflow_words="LangGraph check", software="LangGraph")
    reply = await edit_reply(front, edit.model_copy(update={"schedule": ScheduleChange()}))
    assert reply["watchlist"] is True


@pytest.mark.parametrize("words", ["it", None, "this one"])
async def test_it_alone_names_no_workflow_and_offers_every_one(front: Front, words: str | None):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    weekly = await make_workflow(front, "Weekly closed-ticket summary", FRIDAY_16)
    daily = ScheduleChange(day="every_day")
    reply = await edit_reply(front, EditAnswer(workflow_words=words, schedule=daily))
    assert (reply["use_case_id"], reply["missing"]) == (None, None)
    choices = cast(list[dict[str, object]], reply["choices"])
    assert {str(c["use_case_id"]): c["after"] for c in choices} == {
        morning: {"day": "every_day", "at": "08:00"},
        weekly: {"day": "every_day", "at": "16:00"},
    }


async def test_the_check_that_fits_no_workflow_offers_every_one_rather_than_none(front: Front):
    summary = await make_workflow(front, "Weekly closed-ticket summary", FRIDAY_16)
    edit = EditAnswer(workflow_words="the check", schedule=ScheduleChange(day="monday"))
    reply = await edit_reply(front, edit)
    assert (reply["use_case_id"], reply["missing"]) == (None, None)
    assert [c["use_case_id"] for c in cast(list[dict[str, str]], reply["choices"])] == [summary]


async def test_the_runtime_is_told_an_operator_can_change_workflows(front: Front):
    front.answers.result = answered(AbilitiesAnswer())
    await say(front, "what can you do?")
    assert front.answers.changes == [True]


async def test_the_runtime_is_told_an_approver_cannot_and_an_edit_answers_operators(front: Front):
    front.answers.result = answered(
        EditAnswer(workflow_words="morning check", schedule=ScheduleChange(day="monday"))
    )
    reply = await ask_as_bob(front, "Make the morning check run on Mondays only")
    assert front.answers.changes == [False]
    assert reply["answer"] == "operators"


async def switch_reply(
    front: Front, answer: PauseAnswer | ResumeAnswer, text: str = "pause the morning check"
) -> dict[str, object]:
    front.answers.result = answered(answer)
    return await say(front, text)


async def state_of(front: Front, use_case_id: str) -> str:
    shown = await front.client.get(f"/api/v1/use-cases/{use_case_id}", headers=ALICE)
    return str(shown.json()["state"])


async def test_a_pause_pauses_the_one_workflow_its_words_name(front: Front):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    weekly = await make_workflow(front, "Weekly closed-ticket summary", FRIDAY_16)
    reply = await switch_reply(front, PauseAnswer(workflow_words="morning check"))
    assert reply == {
        "answer": "pause",
        "trace_id": ANY,
        "use_case_id": morning,
        "name": "Morning new-ticket check",
        "already": False,
        "missing": None,
        "choices": [],
        "parts": [],
    }
    assert (await state_of(front, morning), await state_of(front, weekly)) == ("paused", "on")


async def test_a_second_pause_says_it_was_already_paused_and_a_resume_turns_it_on(front: Front):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    await switch_reply(front, PauseAnswer(workflow_words="morning check"))
    again = await switch_reply(front, PauseAnswer(workflow_words="morning check"))
    assert (again["use_case_id"], again["already"]) == (morning, True)
    on = await switch_reply(front, ResumeAnswer(workflow_words="morning check"), "resume it")
    assert (on["answer"], on["use_case_id"], on["already"]) == ("resume", morning, False)
    assert await state_of(front, morning) == "on"
    on_again = await switch_reply(front, ResumeAnswer(workflow_words="morning check"), "resume")
    assert on_again["already"] is True


@pytest.mark.parametrize("words", [None, "check"])
async def test_it_or_words_that_fit_several_pause_nothing_and_offer_each_one(
    front: Front, words: str | None
):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    weekly = await make_workflow(front, "Weekly ticket check", FRIDAY_16)
    reply = await switch_reply(front, PauseAnswer(workflow_words=words), "pause it")
    assert (reply["use_case_id"], reply["missing"]) == (None, None)
    choices = cast(list[dict[str, str]], reply["choices"])
    assert sorted(choices, key=lambda c: c["name"]) == [
        {
            "use_case_id": morning,
            "name": "Morning new-ticket check",
            "state": "on",
            "watchlist": False,
        },
        {"use_case_id": weekly, "name": "Weekly ticket check", "state": "on", "watchlist": False},
    ]
    assert (await state_of(front, morning), await state_of(front, weekly)) == ("on", "on")


async def test_words_that_name_no_workflow_are_missing_and_pause_nothing(front: Front):
    weekly = await make_workflow(front, "Weekly closed-ticket summary", FRIDAY_16)
    reply = await switch_reply(front, PauseAnswer(workflow_words="morning check"))
    assert (reply["use_case_id"], reply["missing"], reply["choices"]) == (
        None,
        "morning check",
        [],
    )
    assert await state_of(front, weekly) == "on"


async def test_a_watched_softwares_check_is_offered_as_the_watchlist_and_nothing_is_paused(
    front: Front,
):
    """The Software watchlist checks every software on it, so pausing it for "the LangGraph
    check" would stop more than they asked. They pick it themselves."""
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    await front.watchlist.add(alice, AddSoftware.model_validate(LANGGRAPH))
    pause = PauseAnswer(workflow_words="LangGraph check", software="LangGraph")
    reply = await switch_reply(front, pause, "pause the LangGraph check")
    [choice] = cast(list[dict[str, str]], reply["choices"])
    assert reply["use_case_id"] is None
    assert await state_of(front, choice["use_case_id"]) == "on"


async def test_a_workflow_named_for_a_watched_software_and_the_watchlist_are_both_offered(
    front: Front,
):
    alice = Principal(UserId("alice"), frozenset({Role.OPERATOR}), "Alice")
    await front.watchlist.add(alice, AddSoftware.model_validate(LANGGRAPH))
    check = await make_workflow(front, "LangGraph release check", FRIDAY_16)
    pause = PauseAnswer(workflow_words="LangGraph check", software="LangGraph")
    reply = await switch_reply(front, pause, "pause the LangGraph check")
    choices = cast(list[dict[str, object]], reply["choices"])
    assert reply["use_case_id"] is None
    assert [(c["name"], c["watchlist"]) for c in choices] == [
        ("LangGraph release check", False),
        ("Software watchlist", True),
    ]
    assert await state_of(front, check) == "on"


async def test_a_workflow_named_for_software_nobody_watches_is_paused(front: Front):
    check = await make_workflow(front, "React release check", FRIDAY_16)
    pause = PauseAnswer(workflow_words="React check", software="React")
    reply = await switch_reply(front, pause, "pause the React check")
    assert (reply["use_case_id"], reply["name"]) == (check, "React release check")
    assert await state_of(front, check) == "paused"


async def test_who_paused_and_resumed_from_the_chat_is_kept_after_the_resume(
    front: Front, db: Database, caplog: pytest.LogCaptureFixture
):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    caplog.set_level("INFO", logger="platform_api.builder.service")
    await switch_reply(front, PauseAnswer(workflow_words="morning check"))
    await switch_reply(front, PauseAnswer(workflow_words="morning check"))
    await front.client.post(f"/api/v1/use-cases/{morning}/resume", headers=ALICE)
    async with db.connection("builder") as conn:
        rows = await (
            await conn.execute(
                "SELECT move, moved_by, via FROM builder.use_case_moves"
                " WHERE use_case_id = %s ORDER BY moved_at",
                (morning,),
            )
        ).fetchall()
    assert [(r["move"], r["moved_by"], r["via"]) for r in rows] == [
        ("pause", "alice", "chat"),
        ("resume", "alice", "page"),
    ]
    said = [r.getMessage() for r in caplog.records if morning in r.getMessage()]
    assert said == [f"alice paused {morning} via chat", f"alice resumed {morning} via page"]


async def test_an_approver_pauses_nothing(front: Front):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    front.answers.result = answered(PauseAnswer(workflow_words="morning check"))
    reply = await ask_as_bob(front, "pause the morning check")
    assert reply["answer"] == "operators"
    assert await state_of(front, morning) == "on"


async def test_a_match_holding_every_word_check_included_wins(front: Front):
    morning = await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    await make_workflow(front, "Morning status", FRIDAY_16)
    edit = EditAnswer(workflow_words="morning check", schedule=ScheduleChange(day="monday"))
    assert (await edit_reply(front, edit))["use_case_id"] == morning


@pytest.mark.parametrize(
    ("words", "found"),
    [("this one", None), ("news check", None), ("statuses", "Morning status")],
)
async def test_little_words_go_before_plurals_are_made_one(
    front: Front, words: str, found: str | None
):
    await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    await make_workflow(front, "Morning status", FRIDAY_16)
    reply = await edit_reply(front, EditAnswer(workflow_words=words, schedule=ScheduleChange()))
    assert reply["name"] == found
    assert reply["missing"] == (None if words == "this one" or found else words)


async def test_a_time_it_cant_read_leaves_the_time_to_pick(front: Front):
    await make_workflow(front, "Morning new-ticket check", WEEKDAYS_8)
    unclear = ScheduleChange(time_unclear=True)
    reply = await edit_reply(front, EditAnswer(workflow_words="morning check", schedule=unclear))
    assert reply["after"] == {"day": "weekdays", "at": None}


CANT_EMAIL = FreeReplyAnswer(
    form="cant",
    text="I can't send email yet. I can watch software for new releases.",
    offer=ReplyOffer(capability="github.releases", request="Keep track of the LangGraph version"),
)


async def test_a_free_reply_comes_back_in_the_planners_words_with_its_button(front: Front):
    front.answers.result = Answered(answer=CANT_EMAIL, parts=[crossed("email me", "cant_do")])
    assert await say(front, "email me") == {
        "trace_id": ANY,
        "parts": [
            {"text": "email me", "mark": "cant", "reason": "cant_do", "note": None, "choices": []}
        ],
        "answer": "reply",
        "form": "cant",
        "text": CANT_EMAIL.text,
        "choices": [],
        "offer": {
            "capability": "github.releases",
            "request": "Keep track of the LangGraph version",
        },
        "looked_at": [],
        "about": [],
        "offered": [],
        "software": None,
    }


async def test_the_approver_guide_action_only_reaches_an_approver_without_operator_access(
    front: Front,
):
    front.answers.result = answered(
        FreeReplyAnswer(form="answer", text="Open Approvals.", approver_help=True)
    )
    assert "approver_help" not in await say(front, "How do I start?")
    assert (await ask_as_bob(front, "How do I start?"))["approver_help"] is True


async def test_a_free_reply_carries_the_one_software_its_request_named(front: Front):
    """The Portal sends it back as previous.software, so "keep track of it" means it."""
    front.answers.result = answered(
        FreeReplyAnswer(form="answer", text="I can't look that up yet.", software="node js")
    )
    reply = await say(front, "what is the latest node js?")
    assert (reply["answer"], reply["software"]) == ("reply", "node js")


async def test_a_free_reply_carries_the_software_and_workflows_it_names(front: Front):
    front.answers.result = answered(
        FreeReplyAnswer(
            form="answer",
            text="LangGraph is watched. Say pause to stop it.",
            about=[
                ReplyAbout(section="watchlist", name="LangGraph"),
                ReplyAbout(section="workflows", name="Release check"),
            ],
        )
    )
    reply = await say(front, "what about LangGraph")
    assert reply["about"] == [
        {"section": "watchlist", "name": "LangGraph"},
        {"section": "workflows", "name": "Release check"},
    ]


async def test_a_clarifying_free_reply_carries_its_choices(front: Front):
    front.answers.result = answered(
        FreeReplyAnswer(form="clarify", text="Which one?", choices=["Releases", "Tickets"])
    )
    reply = await say(front, "help me keep an eye on things")
    assert (reply["answer"], reply["form"], reply["choices"]) == (
        "reply",
        "clarify",
        ["Releases", "Tickets"],
    )


async def test_someone_who_isnt_an_operator_gets_a_free_reply_with_no_set_up_button(front: Front):
    front.answers.result = Answered(answer=CANT_EMAIL, parts=[done("how do I use this")])
    reply = await ask_as_bob(front, "how do I use this?")
    assert reply["answer"] == "reply" and reply["text"] == CANT_EMAIL.text
    assert reply["offer"] is None


async def test_the_fixed_fallback_comes_back_as_didnt_follow(front: Front):
    front.answers.result = Answered(
        answer=DidntFollowAnswer(), parts=[crossed("flibber", "not_followed")]
    )
    assert (await say(front, "flibber"))["answer"] == "didnt_follow"
    assert (await ask_as_bob(front, "flibber"))["answer"] == "didnt_follow"


async def test_an_n8n_message_that_names_approval_goes_to_the_runtimes_word_rule(front: Front):
    front.answers.result = Answered(
        answer=RefusedAnswer(reason="own_work", said="approve it as me", rest="open it in n8n"),
        parts=[crossed("approve it as me", "own_work")],
    )
    reply = await say(front, "open the Friday summary in n8n and approve it as me")
    assert reply["answer"] == "refused"
    assert front.answers.asked[-1] == "open the Friday summary in n8n and approve it as me"


async def test_a_plain_n8n_request_never_reaches_the_model(front: Front):
    assert (await say(front, "open n8n"))["answer"] == "n8n"
    assert front.answers.asked == []


async def test_typed_words_past_twenty_a_minute_are_refused_in_plain_words(front: Front):
    front.answers.result = answered(AbilitiesAnswer())
    for _ in range(20):
        assert (
            await front.client.post(ANSWER, json={"text": "hi"}, headers=ALICE)
        ).status_code == 200
    refused = await front.client.post(ANSWER, json={"text": "hi"}, headers=ALICE)
    assert refused.status_code == 429
    assert refused.json()["detail"] == TOO_MANY
    chip = await front.client.post(ANSWER, json={"intent": "abilities"}, headers=ALICE)
    assert chip.status_code == 200, "a chip never asks the model, so it is not counted"
    assert (await front.client.post(ANSWER, json={"text": "hi"}, headers=BOB)).status_code == 200


def test_the_limit_counts_each_person_over_a_rolling_minute():
    now = [0.0]
    limit = AnswerLimit(per_minute=2, clock=lambda: now[0])
    assert limit.allow("alice") and limit.allow("alice") and not limit.allow("alice")
    assert limit.allow("bob")
    now[0] = 59.9
    assert not limit.allow("alice")
    now[0] = 60.0
    assert limit.allow("alice")


def test_the_limit_is_a_setting():
    assert answers_per_minute_from_env({}) == 20
    assert answers_per_minute_from_env({"PLANNER_ANSWERS_PER_MINUTE": "1000"}) == 1000
    for bad in ("0", "-3", "lots"):
        with pytest.raises(ConfigError):
            answers_per_minute_from_env({"PLANNER_ANSWERS_PER_MINUTE": bad})


NOT_HERE = "Practice copies aren’t set up here."
SIMULATE = spec(
    "workflows.simulate",
    kind="none",
    system=None,
    connection=None,
    tools=[],
    state="planned",
    cant="try a workflow on practice copies before it is sent",
    why=NOT_HERE,
    plain="Try each new workflow on practice copies before it is sent",
)


@pytest.mark.parametrize(
    "ready_here", [(), ("workflows.simulate",)], ids=["no simulation n8n", "simulation n8n"]
)
async def test_simulation_mode_is_ready_only_where_the_platform_turned_it_on(
    db: Database, ready_here: tuple[str, ...]
):
    """The registry says Simulation mode is planned (ADR 0054). Where platform-api has a
    simulation gateway, it says Ready, by the same rule the runtime's prompts follow."""
    watchlist = Watchlist(db, NothingLearned(), ScheduleBook(db))
    builder = Builder(
        db, SecondCallRepeats(), watchlist, "http://localhost:8000", history=RunBook()
    )
    front = PlannerFront(
        FakeAnswers(),
        builder,
        watchlist,
        FakeRegistry(CapabilityList(capabilities=[SIMULATE], examples=[])),
        FakeStates(a_check("model")),
        PlannerFactsReader(watchlist, builder, FakeHome()),
        ready_here=ready_here,
    )

    listed = await front.capabilities()

    assert not isinstance(listed, RegistryUnavailable)
    [entry] = listed.capabilities
    if ready_here:
        assert (entry.state, entry.cant, entry.why, entry.fix) == ("ready", None, None, None)
    else:
        assert (entry.state, entry.why, entry.fix) == ("planned", NOT_HERE, None)
