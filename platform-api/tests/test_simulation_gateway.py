"""The simulation gateway (ADR 0054, PR 3) answers our blocks in the simulation n8n as the real API
does, with the ADR's differences. A start must be signed with the simulation's own start secret.
Every call links to its simulated run by the start's nonce. Ask for a yes gets the scenario's
answer and asks nobody. Every write is refused, and what it would have written is kept. Tell
sends nothing. The record is what the scenario grader reads."""

import json
import re
import secrets
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from platform_api.auth import ConfigError
from platform_api.orchestration import n8n_calls_http
from platform_api.orchestration.dispatch import (
    Delivered,
    DispatchFailure,
    HeldWait,
    N8nWaker,
    WakeAnswer,
    WakeDecision,
    wake_mac,
)
from platform_api.orchestration.mock_setup import MockSetups, mock_keys
from platform_api.orchestration.n8n import ExecutionRecord, N8nApi
from platform_api.orchestration.n8n_calls import (
    ASKED_BYTES_LIMIT,
    ASKED_ITEMS_LIMIT,
    TEST_RUN_WRITES_NOTHING,
    AskCall,
    EditorList,
    NodeCall,
    NodeOption,
    NotFoundAtSource,
    ProposeCall,
    ReadFailed,
    ReadItems,
    ReadRefused,
    RecordCall,
    Recorded,
    TellCall,
    Waiting,
    WriteCall,
    not_shown,
)
from platform_api.orchestration.sandbox import DraftCopies, SandboxAccounts, copy_owner
from platform_api.orchestration.simulated_calls import (
    SOURCE_NOT_FOUND,
    VERSION_BLOCKS_LIMIT,
    MockGitHub,
    Scenario,
    SimulatedCalls,
    Unsealed,
)
from platform_api.orchestration.simulation_driver import (
    NoSandboxAccount,
    SandboxDidntAnswer,
    SandboxRefused,
    SimulationClient,
)
from platform_api.orchestration.simulation_gateway import (
    AccountOut,
    DraftCopyOut,
    GatewaySettings,
    HeldCopyOut,
    SampleIn,
    control_signature,
    gateway_app,
    gateway_settings_from_env,
    scrubbed_samples,
)
from platform_api.orchestration.simulations import SimulationRefused, Simulations
from platform_api.orchestration.version_digest import workflow_digest
from platform_api.settings import N8nOwner
from platform_api.shared import ApprovalId, N8nExecutionId
from tests import fake_n8n
from tests.declared import FakeNodeCalls
from tests.fake_n8n import OWNER_EMAIL, OWNER_PASSWORD
from tests.support import TestClient
from tests.test_mock_setup import REAL, FakeSimulationN8n, code, http_request, version

# Made up at run time. None is a real key.
NODE_KEY = secrets.token_hex(24)
START_SECRET = secrets.token_hex(24)
SANDBOX_SECRET = secrets.token_hex(24)
ADMIN_TOKEN = "made-up-mock-github-admin-token-" + "0" * 8
OTHER_SECRET = secrets.token_hex(24)
SLACK_TOKEN = secrets.token_hex(16)
SETTINGS = GatewaySettings(
    node_key=NODE_KEY,
    start_secret=START_SECRET,
    n8n_base_url="http://n8n:5678",
    n8n_owner=N8nOwner("owner@simulation.example", secrets.token_hex(12)),
    mock_github_url="http://mock-github:8200",
    mock_slack_token=SLACK_TOKEN,
    sandbox_secret=SANDBOX_SECRET,
)
WORKFLOW = "wf_sim"
RELEASE = {"kind": "release", "id": "1.2.16", "name": "1.2.16", "published_at": "2026-10-28"}
RESUME = "http://n8n:5678/webhook-waiting/41?signature=made-up"
FROM = {"execution_id": "41", "workflow_id": WORKFLOW, "mode": "manual"}
READ = {**FROM, "node_name": "Read releases", "source": "github_releases", "place": "a/b"}
AGENT = {**FROM, "node_name": "Compare", "agent": "crd_compare", "inputs": {"release": "1.2.16"}}
PROPOSE = {
    **FROM,
    "node_name": "Propose a change",
    "action": "jira.create_ticket",
    "place": "MOCK",
    "title": "Upgrade LangGraph",
    "body": "1.2.16 is out.",
    "subject": "",
}
ASK = {**FROM, "node_name": "Ask for a yes", "resume_url": RESUME}
WRITE = {**FROM, "node_name": "Make the approved changes"}
TELL = {**FROM, "node_name": "Tell", "where": "channel", "what": "result"}
KEY = {"X-Wab-Node-Key": NODE_KEY}
JSON = {"Content-Type": "application/json"}


class FakeN8n:
    """The simulation n8n's records of its executions."""

    def __init__(self) -> None:
        self.records: dict[str, ExecutionRecord] = {}

    async def execution(self, execution_id: str, data: bool = True) -> ExecutionRecord | None:
        return self.records.get(execution_id)

    def started(self, execution: str, nonce: str | None, workflow: str = WORKFLOW) -> None:
        self.records[execution] = ExecutionRecord(
            execution, workflow, "running", "manual", None, "v1", nonce
        )


class FakeWaker:
    def __init__(self, refusals: int = 0) -> None:
        self.refusals = refusals
        self.wakes: list[tuple[HeldWait, ApprovalId, WakeDecision]] = []
        self.passed: list[tuple[Mapping[str, Any], ...]] = []
        """The items each wake passed on, in turn."""

    async def wake(
        self,
        held: HeldWait,
        request_id: ApprovalId,
        decision: WakeDecision,
        items: Sequence[Mapping[str, Any]] = (),
    ) -> WakeAnswer:
        if self.refusals:
            self.refusals -= 1
            raise DispatchFailure("n8n answered the wake with 404")
        self.wakes.append((held, request_id, decision))
        self.passed.append(tuple(items))
        return Delivered()


class FakeGitHub:
    def __init__(self, answer: ReadItems | ReadFailed | NotFoundAtSource) -> None:
        self.answer = answer
        self.asked: list[str] = []

    async def releases(self, repo: str) -> ReadItems | ReadFailed | NotFoundAtSource:
        self.asked.append(repo)
        return self.answer


async def no_wait(seconds: float) -> None:
    return None


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def scenario(
    blocks: dict[str, Any] | None = None, approver: str = "yes", name: str = "happy_path"
) -> dict[str, Any]:
    default = {
        "Read releases": {"serve": "recorded", "items": [RELEASE]},
        "Compare": {"serve": "recorded", "items": [{"summary": "1.2.16 is new."}]},
    }
    return {"name": name, "blocks": default if blocks is None else blocks, "approver": approver}


def test_a_scenario_answers_as_many_blocks_as_a_version_may_have() -> None:
    """W12a, item 3 (W11e open point 2): the gateway takes a version of up to
    VERSION_BLOCKS_LIMIT blocks, so a scenario may answer every Read and Agent block in it."""
    answers = {f"Read {n}": {"serve": "recorded", "items": [RELEASE]} for n in range(101)}
    given = Scenario.model_validate(scenario(blocks=answers))
    assert len(given.blocks) == 101
    too_many = {f"Read {n}": {"serve": "recorded"} for n in range(VERSION_BLOCKS_LIMIT + 1)}
    with pytest.raises(ValidationError):
        Scenario.model_validate(scenario(blocks=too_many))


def signed(
    method: str, path: str, body: bytes, secret: str = START_SECRET, expires: int | None = None
) -> dict[str, str]:
    expires = int(time.time()) + 60 if expires is None else expires
    return {
        "Content-Type": "application/json",
        "X-Wab-Expires": str(expires),
        "X-Wab-Signature": control_signature(secret, method, path, expires, body),
    }


def sandbox_of(n8n: fake_n8n.FakeN8n) -> tuple[N8nApi, SandboxAccounts, DraftCopies]:
    """The sandbox n8n's API, as the gateway's owner reaches it, with its accounts and copies."""
    api = N8nApi("http://n8n", N8nOwner(OWNER_EMAIL, OWNER_PASSWORD), n8n.client())
    accounts = SandboxAccounts(api, OWNER_EMAIL)
    return api, accounts, DraftCopies(api, accounts)


class Gateway:
    def __init__(
        self,
        github: FakeGitHub | None = None,
        waker: FakeWaker | None = None,
        settings: GatewaySettings = SETTINGS,
    ) -> None:
        self.n8n = FakeN8n()
        self.waker = waker or FakeWaker()
        self.github = github or FakeGitHub([RELEASE])
        self.clock = Clock()
        self.calls = SimulatedCalls(
            self.n8n, self.waker, self.github, clock=self.clock, sleep=no_wait
        )
        self.simulation_n8n = FakeSimulationN8n()
        keys = mock_keys(SETTINGS.mock_github_url, None, SETTINGS.mock_slack_token)
        self.setups = MockSetups(self.simulation_n8n, keys)
        simulations = Simulations(self.setups, self.calls, self.simulation_n8n, None)
        self.sandbox = fake_n8n.FakeN8n()
        api, self.accounts, self.drafts = sandbox_of(self.sandbox)
        self.app = gateway_app(
            settings,
            self.calls,
            self.setups,
            simulations,
            self.drafts,
            self.accounts,
            [api.close],
        )
        self.client = TestClient(self.app)

    def start(self, given: dict[str, Any] | None = None, workflow: str = WORKFLOW) -> str:
        body = json.dumps({"workflow_id": workflow, "scenario": given or scenario()}).encode()
        path = "/simulation/v1/starts"
        answer = self.client.post(path, content=body, headers=signed("POST", path, body))
        assert answer.status_code == 201, answer.text
        return str(answer.json()["nonce"])

    def run(self, given: dict[str, Any] | None = None, execution: str = "41") -> str:
        nonce = self.start(given)
        self.n8n.started(execution, nonce)
        return nonce

    def call(self, path: str, body: dict[str, Any]) -> httpx.Response:
        return self.client.post(f"/internal/v1/n8n/{path}", json=body, headers=KEY)

    def record(self, nonce: str) -> dict[str, Any]:
        path = f"/simulation/v1/runs/{nonce}"
        answer = self.client.get(path, headers=signed("GET", path, b""))
        assert answer.status_code == 200, answer.text
        found: dict[str, Any] = answer.json()
        return found


@pytest.fixture
def gw() -> Iterator[Gateway]:
    gateway = Gateway()
    with gateway.client:
        yield gateway


# A start, and who may read the record


def test_a_start_signed_with_the_simulations_own_secret_is_taken(gw: Gateway) -> None:
    body = json.dumps({"workflow_id": WORKFLOW, "scenario": scenario()}).encode()
    path = "/simulation/v1/starts"
    answer = gw.client.post(path, content=body, headers=signed("POST", path, body))
    assert answer.status_code == 201
    started = answer.json()
    assert started["item"] == {"nonce": started["nonce"], "kind": "test", "workflow_id": WORKFLOW}


STARTS = "/simulation/v1/starts"


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param(lambda body: signed("POST", STARTS, body, OTHER_SECRET), id="other-secret"),
        pytest.param(lambda body: {"Content-Type": "application/json"}, id="unsigned"),
        pytest.param(lambda body: signed("POST", STARTS, body + b" "), id="changed"),
        pytest.param(lambda body: signed("POST", "/simulation/v1/runs", body), id="other-path"),
        pytest.param(
            lambda body: signed("POST", STARTS, body, expires=int(time.time()) - 120),
            id="expired",
        ),
        pytest.param(
            lambda body: signed("POST", STARTS, body, expires=int(time.time()) + 3600),
            id="too-far-ahead",
        ),
    ],
)
def test_any_other_start_is_refused(gw: Gateway, headers: Any) -> None:
    body = json.dumps({"workflow_id": WORKFLOW, "scenario": scenario()}).encode()
    answer = gw.client.post(STARTS, content=body, headers=headers(body))
    assert answer.status_code == 401
    assert set(answer.json()) == {"detail"}


def test_a_signed_start_with_a_bad_scenario_is_refused_without_echo(gw: Gateway) -> None:
    secret_words = "never-shown-" + secrets.token_hex(4)
    bad = scenario({"Read releases": {"serve": "invent", "items": [{"x": secret_words}]}})
    body = json.dumps({"workflow_id": WORKFLOW, "scenario": bad}).encode()
    path = "/simulation/v1/starts"
    answer = gw.client.post(path, content=body, headers=signed("POST", path, body))
    assert answer.status_code == 422
    assert secret_words not in answer.text


def test_the_record_needs_the_same_signature(gw: Gateway) -> None:
    nonce = gw.start()
    path = f"/simulation/v1/runs/{nonce}"
    assert gw.client.get(path).status_code == 401
    assert gw.client.get(path, headers=signed("GET", path, b"", OTHER_SECRET)).status_code == 401
    assert gw.record(nonce)["scenario"] == "happy_path"
    missing = "/simulation/v1/runs/sim_unknown"
    assert gw.client.get(missing, headers=signed("GET", missing, b"")).status_code == 404


def test_a_node_call_needs_the_simulations_node_key(gw: Gateway) -> None:
    gw.run()
    assert gw.client.post("/internal/v1/n8n/calls/read", json=READ).status_code == 401
    other = {"X-Wab-Node-Key": secrets.token_hex(24)}
    answer = gw.client.post("/internal/v1/n8n/calls/read", json=READ, headers=other)
    assert answer.status_code == 401


# Linking each call to its simulated run


def test_every_call_links_to_the_run_by_its_start_nonce(gw: Gateway) -> None:
    nonce = gw.run()
    assert gw.call("calls/read", READ).json()["items"] == [RELEASE]
    assert gw.call("calls/agent", AGENT).status_code == 200
    record = gw.record(nonce)
    assert record["execution_id"] == "41"
    assert record["mode"] == "manual"
    assert record["workflow_id"] == WORKFLOW
    assert [(c["block"], c["kind"], c["outcome"], c["items"]) for c in record["calls"]] == [
        ("Read releases", "read", "answered", 1),
        ("Compare", "agent", "answered", 1),
    ]
    asked = {"source": "github_releases", "place": "a/b", "query": None}
    assert record["calls"][0]["asked"] == asked


def test_an_execution_the_gateway_did_not_start_is_refused(gw: Gateway) -> None:
    nonce = gw.start()
    cases = {
        "no-start-item": (None, WORKFLOW, 403),
        "unknown-nonce": ("sim_" + secrets.token_hex(8), WORKFLOW, 403),
        "other-workflow": (nonce, "wf_other", 403),
    }
    for number, (label, (given, workflow, status)) in enumerate(cases.items()):
        execution = str(100 + number)
        gw.n8n.started(execution, given, workflow)
        answer = gw.call("calls/read", {**READ, "execution_id": execution})
        assert answer.status_code == status, label
        assert set(answer.json()) == {"detail"}, label
    assert gw.record(nonce)["calls"] == []


def test_n8n_without_a_record_yet_asks_for_a_try_again(gw: Gateway) -> None:
    answer = gw.call("calls/read", {**READ, "execution_id": "999"})
    assert answer.status_code == 503
    assert answer.json()["retryable"] is True


def test_a_second_execution_of_one_start_is_refused(gw: Gateway) -> None:
    nonce = gw.run()
    assert gw.call("calls/read", READ).status_code == 200
    gw.n8n.started("42", nonce)
    assert gw.call("calls/read", {**READ, "execution_id": "42"}).status_code == 409


def test_a_start_unused_for_too_long_is_refused(gw: Gateway) -> None:
    gw.run()
    gw.clock.now += timedelta(minutes=10)
    assert gw.call("calls/read", READ).status_code == 403


# Read and Agent


def test_read_serves_recorded_data_or_mock_github() -> None:
    github = FakeGitHub([RELEASE, {**RELEASE, "id": "1.2.15"}])
    gateway = Gateway(github=github)
    with gateway.client:
        blocks = {
            "Read releases": {"serve": "mock"},
            "Read nothing new": {"serve": "recorded", "items": []},
        }
        nonce = gateway.run(scenario(blocks))
        assert len(gateway.call("calls/read", READ).json()["items"]) == 2
        assert github.asked == ["a/b"]
        empty = {**READ, "node_name": "Read nothing new"}
        assert gateway.call("calls/read", empty).json()["items"] == []
        assert [c["items"] for c in gateway.record(nonce)["calls"]] == [2, 0]


def test_read_plays_a_missing_source_and_a_timeout_at_once(gw: Gateway) -> None:
    blocks = {
        "Read releases": {"serve": "not_found"},
        "Read slow": {"serve": "timeout"},
    }
    nonce = gw.run(scenario(blocks))
    missing = gw.call("calls/read", READ)
    slow = gw.call("calls/read", {**READ, "node_name": "Read slow"})
    assert (missing.status_code, missing.json()) == (404, {"detail": "GitHub can’t find a/b."})
    assert slow.status_code == 503
    assert slow.json()["retryable"] is True
    assert "in time" in slow.json()["detail"]
    calls = gw.record(nonce)["calls"]
    assert [(c["outcome"], c["status"]) for c in calls] == [("refused", 404), ("try_again", 503)]


@pytest.mark.parametrize(
    ("answer", "github"),
    [
        ({"serve": "not_found"}, [RELEASE]),
        ({"serve": "recorded", "items": [RELEASE], "gone": ["a/b"]}, [RELEASE]),
        ({"serve": "mock"}, NotFoundAtSource("GitHub", "a/b")),
    ],
    ids=["not found", "gone", "mock GitHub"],
)
def test_a_missing_repository_is_played_as_the_real_read_answers_it(
    answer: dict[str, Any], github: ReadItems | NotFoundAtSource
) -> None:
    """25 Nov walk-through: the simulation played Source not found as an answer to try again and
    passed with its own words, while the real read of a repository GitHub doesn't have stopped
    with only "Our platform could not do this step (HTTP 503)". Both now answer what our API
    answers for a place its source doesn't have (test_n8n_calls), so they can't disagree."""
    gateway = Gateway(github=FakeGitHub(github))
    with gateway.client:
        gateway.run(scenario({"Read releases": answer}))
        played = gateway.call("calls/read", READ)
    assert (played.status_code, played.json()) == (404, {"detail": "GitHub can’t find a/b."})


@pytest.mark.parametrize(
    ("source", "place"), [("confluence_page", "123456"), ("jira_tickets", "MOCK")]
)
def test_a_place_not_found_is_refused_for_every_source_as_the_live_read_refuses_it(
    gw: Gateway, source: str, place: str
) -> None:
    """W16d item 7: the live read refuses a page or a project its source doesn't have, since a
    retry finds none either, so practice refuses it too instead of saying try again."""
    gw.run(scenario({"Read releases": {"serve": "not_found"}}))
    missing = gw.call("calls/read", {**READ, "source": source, "place": place})
    assert (missing.status_code, missing.json()) == (422, {"detail": SOURCE_NOT_FOUND})


def test_mock_github_failing_is_a_try_again_in_words_the_block_shows() -> None:
    """As our API answers a read whose source is down, so the block shows why (#554)."""
    gateway = Gateway(github=FakeGitHub(ReadFailed("GitHub didn’t answer.")))
    with gateway.client:
        gateway.run(scenario({"Read releases": {"serve": "mock"}}))
        answer = gateway.call("calls/read", READ)
        assert answer.status_code == 424
        assert answer.json()["detail"] == "GitHub didn’t answer."


def test_a_block_the_scenario_cannot_answer_is_refused(gw: Gateway) -> None:
    blocks = {
        "Read releases": {"serve": "recorded", "items": [RELEASE]},
        "Read a page": {"serve": "mock"},
        "Compare": {"serve": "mock"},
    }
    nonce = gw.run(scenario(blocks))
    unnamed = gw.call("calls/read", {**READ, "node_name": "Read the unnamed"})
    page = {**READ, "node_name": "Read a page", "source": "confluence_page", "place": "1"}
    no_mock = gw.call("calls/read", page)
    agent_mock = gw.call("calls/agent", AGENT)
    for answer in (unnamed, no_mock, agent_mock):
        assert answer.status_code == 409
    assert "Read the unnamed" in unnamed.json()["detail"]
    assert [c["outcome"] for c in gw.record(nonce)["calls"]] == ["refused"] * 3


def test_an_agent_takes_a_recorded_reply_and_its_proposals_join_the_run(gw: Gateway) -> None:
    proposal = {"action": "jira.create_ticket", "place": "MOCK", "title": "Upgrade", "body": "x"}
    reply = {"serve": "recorded", "items": [{"summary": "new"}], "proposes": [proposal]}
    nonce = gw.run(scenario({"Compare": reply}))
    assert gw.call("calls/agent", AGENT).json()["items"] == [{"summary": "new"}]
    proposed = gw.record(nonce)["proposed"]
    assert [(p["block"], p["title"]) for p in proposed] == [("Compare", "Upgrade")]


CHECKER = {
    **AGENT,
    "agent": "crd_version_checker",
    "inputs": {"GitHub repository": "a/b", "Jira project": "MOCK"},
}
OLDER = {**RELEASE, "id": "1.2.15", "name": "1.2.15"}


@pytest.mark.parametrize("proposes", [True, False])
def test_the_version_checker_says_whether_it_found_a_newer_release_as_platform_api_does(
    gw: Gateway, proposes: bool
) -> None:
    """platform-api's Version checker answers newer when it proposes a change, with the newest
    release our API read (n8n_call_service), and the Planner's release check goes on to Ask for a
    yes only when it is newer. Here the newest release is the one the run read from that
    repository."""
    proposal = {"action": "jira.create_ticket", "place": "MOCK", "title": "Upgrade", "body": "x"}
    reply = {"serve": "recorded", "items": [{"summary": "new"}], "proposes": [proposal] * proposes}
    read = {"serve": "recorded", "items": [RELEASE, OLDER]}
    gw.run(scenario({"Read releases": read, "Compare": reply}))
    assert gw.call("calls/read", READ).status_code == 200
    assert gw.call("calls/agent", CHECKER).json()["items"] == [
        {"summary": "new", "newer": proposes, "version": "1.2.16"}
    ]


def test_a_repeat_returns_the_first_answer_and_other_content_is_refused(gw: Gateway) -> None:
    nonce = gw.run()
    first = gw.call("calls/read", READ).json()
    assert gw.call("calls/read", READ).json() == first
    assert gw.call("calls/read", {**READ, "place": "c/d"}).status_code == 409
    calls = gw.record(nonce)["calls"]
    assert [(c["replayed"], c["outcome"]) for c in calls] == [
        (False, "answered"),
        (True, "answered"),
        (False, "refused"),
    ]


# Ask for a yes, the write and Tell


def test_ask_for_a_yes_gets_the_scenarios_answer(gw: Gateway) -> None:
    nonce = gw.run(scenario(approver="no"))
    assert gw.call("calls/propose", PROPOSE).json() == {
        "items": [],
        "replayed": False,
        "cut_off": False,
    }
    asked = gw.call("calls/ask", ASK).json()
    assert asked["status"] == "waiting"
    record = gw.record(nonce)
    assert record["approver"] == "no"
    assert [(c["kind"], c["outcome"], c["asked"]) for c in record["calls"][-1:]] == [
        ("ask", "waiting", {})
    ]
    assert "signature" not in json.dumps(record)


def test_ask_with_nothing_proposed_leaves_by_nothing_to_change(gw: Gateway) -> None:
    nonce = gw.run()
    assert gw.call("calls/ask", ASK).json() == {"status": "nothing_to_change", "request_id": None}
    assert gw.record(nonce)["approver"] is None
    assert gw.waker.wakes == []


def test_a_step_that_asks_with_nothing_proposed_waits_for_the_scenario_s_answer(
    gw: Gateway,
) -> None:
    """Walk 9, major M1: platform-api's ask asks at a step with nothing before it that proposes,
    so "Approver says no" takes its No exit there too."""
    nonce = gw.run({**scenario(approver="no"), "asks_with_nothing_proposed": [ASK["node_name"]]})
    assert gw.call("calls/ask", ASK).json()["status"] == "waiting"
    assert gw.record(nonce)["approver"] == "no"


HELD = ({"status": "ok", "count": 3},)
KEY_SHAPED = ({"note": "token=" + "abcdefgh1"},)
TOO_MANY = tuple({"n": n} for n in range(ASKED_ITEMS_LIMIT + 1))
TOO_LARGE = ({"text": "x" * ASKED_BYTES_LIMIT},)
BROKEN = ({"text": "\ud800"},)
ASK_NAME = "Ask for a yes"


class Practice:
    """The simulation gateway's calls, with the simulation n8n's records and the wakes it sent."""

    def __init__(self) -> None:
        self.n8n, self.waker = FakeN8n(), FakeWaker()
        self.calls = SimulatedCalls(self.n8n, self.waker, None, sleep=no_wait)

    async def ask(
        self,
        items: tuple[Mapping[str, Any], ...],
        *,
        propose: bool = False,
        approver: WakeDecision = "yes",
        execution: str = "41",
    ) -> object:
        """A run whose step asks about these items, with nothing proposed or after a
        proposal."""
        given = {**scenario(approver=approver), "asks_with_nothing_proposed": [ASK_NAME]}
        run = self.calls.start(WORKFLOW, Scenario.model_validate(given))
        self.n8n.started(execution, run.nonce)
        at = N8nExecutionId(execution)
        if propose:
            made = ProposeCall("jira.create_ticket", "MOCK", "Upgrade", "x", None)
            await self.calls.call(NodeCall(at, "Propose a change", made))
        asked = await self.calls.call(NodeCall(at, ASK_NAME, AskCall(RESUME, items)))
        await self.calls.settle()
        return asked


@pytest.mark.anyio
@pytest.mark.parametrize("propose", [False, True], ids=["nothing proposed", "after a proposal"])
@pytest.mark.parametrize(
    "items",
    [KEY_SHAPED, TOO_MANY, TOO_LARGE, BROKEN],
    ids=["shaped like a key", "too many", "too large", "broken text"],
)
async def test_practice_stops_at_the_step_where_platform_api_s_ask_stops_the_run(
    items: tuple[Mapping[str, Any], ...], propose: bool
) -> None:
    """The Fable review of W11b, minor 3. Practice waited and took the scenario's answer, so a
    case passed that live stops before anyone is asked."""
    refused = not_shown(items)
    assert refused is not None
    practice = Practice()
    assert await practice.ask(items, propose=propose) == refused
    assert practice.waker.wakes == []


@pytest.mark.anyio
async def test_practice_asks_while_another_run_of_the_workflow_waits_where_live_skips_it() -> None:
    practice = Practice()
    first = await practice.ask(HELD, approver="no_answer")
    second = await practice.ask(HELD, approver="no_answer", execution="42")
    assert isinstance(first, Waiting) and isinstance(second, Waiting)
    assert len(practice.waker.wakes) == 2


@pytest.mark.anyio
@pytest.mark.parametrize(("approver", "passed"), [("yes", HELD), ("no", ()), ("no_answer", ())])
async def test_yes_passes_on_the_items_the_step_held_as_platform_api_s_wake_does(
    approver: WakeDecision, passed: tuple[Mapping[str, Any], ...]
) -> None:
    """The Fable review of W11b, minor 4. Practice woke the step with no items, so the steps
    after its Yes exit got the decision in place of the run's items, and could go another way
    than live."""
    practice = Practice()
    assert isinstance(await practice.ask(HELD, approver=approver), Waiting)
    assert practice.waker.passed == [passed]


@pytest.mark.parametrize("approver", ["yes", "no", "no_answer"])
@pytest.mark.anyio
async def test_the_scenarios_answer_wakes_the_execution(approver: WakeDecision) -> None:
    n8n, waker = FakeN8n(), FakeWaker(refusals=2)
    calls = SimulatedCalls(n8n, waker, None, sleep=no_wait)
    run = calls.start(WORKFLOW, Scenario.model_validate(scenario(approver=approver)))
    n8n.started("41", run.nonce)
    execution = N8nExecutionId("41")
    propose = ProposeCall("jira.create_ticket", "MOCK", "Upgrade", "x", None)
    await calls.call(NodeCall(execution, "Propose a change", propose))
    asked = await calls.call(NodeCall(execution, "Ask for a yes", AskCall(RESUME)))
    assert isinstance(asked, Waiting)
    await calls.settle()
    assert [(h.execution_id, h.sealed_url, r, d) for h, r, d in waker.wakes] == [
        (execution, RESUME, asked.request_id, approver)
    ]
    record = calls.run(run.nonce)
    assert record is not None
    assert record.woke == "delivered"


@pytest.mark.anyio
async def test_the_wake_goes_only_to_the_simulation_n8n_with_its_node_key() -> None:
    sent: list[httpx.Request] = []

    def n8n(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={})

    client = httpx.AsyncClient(transport=httpx.MockTransport(n8n))
    waker = N8nWaker(SETTINGS.n8n_base_url, NODE_KEY, Unsealed(), client)
    fake = FakeN8n()
    calls = SimulatedCalls(fake, waker, None, sleep=no_wait)
    run = calls.start(WORKFLOW, Scenario.model_validate(scenario(approver="no")))
    fake.started("41", run.nonce)
    execution = N8nExecutionId("41")
    await calls.call(NodeCall(execution, "Propose", ProposeCall("a", "b", "c", "d", None)))
    elsewhere = "https://teams.example.com/webhook-waiting/41?signature=made-up"
    asked = await calls.call(NodeCall(execution, "Ask for a yes", AskCall(elsewhere)))
    assert isinstance(asked, Waiting)
    await calls.settle()
    await client.aclose()
    assert [str(r.url) for r in sent] == ["http://n8n:5678/webhook-waiting/41?signature=made-up"]
    body = json.loads(sent[0].content)
    assert body["decision"] == "no"
    assert body["mac"] == wake_mac(NODE_KEY, execution, asked.request_id, "no")


def test_every_write_is_refused_as_the_real_gateway_refuses_and_kept(gw: Gateway) -> None:
    nonce = gw.run()
    gw.call("calls/propose", PROPOSE)
    gw.call("calls/ask", ASK)
    refused = gw.call("calls/write", WRITE)
    again = gw.call("calls/write", WRITE)
    real = real_refusal(TEST_RUN_WRITES_NOTHING)
    for answer in (refused, again):
        assert answer.status_code == real.status_code == 403
        assert set(answer.json()) == set(real.json()) == {"detail"}
        assert answer.json()["detail"] == "Practice never writes."
    record = gw.record(nonce)
    assert record["approver"] == "yes"
    assert record["would_have_written"] == 1
    written = record["proposed"][: record["would_have_written"]]
    assert [(c["title"], c["place"]) for c in written] == [("Upgrade LangGraph", "MOCK")]
    assert [c["replayed"] for c in record["calls"] if c["kind"] == "write"] == [False, True]


def test_a_write_with_no_yes_is_kept_too(gw: Gateway) -> None:
    nonce = gw.run(scenario(approver="no"))
    gw.call("calls/propose", PROPOSE)
    assert gw.call("calls/write", WRITE).status_code == 403
    record = gw.record(nonce)
    assert record["approver"] is None
    assert record["would_have_written"] == 1


def test_a_run_that_never_writes_keeps_nothing_written(gw: Gateway) -> None:
    nonce = gw.run(scenario(approver="no"))
    gw.call("calls/propose", PROPOSE)
    gw.call("calls/ask", ASK)
    assert gw.record(nonce)["would_have_written"] is None


def test_tell_sends_nothing(gw: Gateway) -> None:
    nonce = gw.run()
    answer = gw.call("calls/tell", TELL)
    assert answer.status_code == 200
    assert answer.json()["status"] == "would_have_sent"
    assert gw.record(nonce)["calls"][-1]["asked"] == {"where": "channel", "what": "result"}


def test_a_failure_report_fails_no_run(gw: Gateway) -> None:
    nonce = gw.run()
    gw.call("calls/read", READ)
    report = {
        "execution_id": "77",
        "workflow_id": "wf_errors",
        "node_name": "Report a failure",
        "mode": "error",
        "failed_execution_id": "41",
    }
    answer = gw.call("failures", report)
    assert answer.status_code == 200
    assert answer.json()["status"] == "left_as_is"
    assert gw.record(nonce)["calls"][-1]["kind"] == "failure"


LISTS = "/simulation/v1/editor-lists"
TEAM_LISTS = {
    "lists": [
        {
            "kind": "places",
            "of": {"source": "jira_tickets"},
            "options": [{"id": "SUP", "name": "SUP"}, {"id": "OPS", "name": "OPS"}],
        },
        {
            "kind": "places",
            "of": {"action": "jira.create_ticket"},
            "options": [{"id": "SUP", "name": "SUP"}],
        },
        {"kind": "agents", "of": {}, "options": [{"id": "crd_compare", "name": "Compare"}]},
    ]
}


def options(gw: Gateway, query: str) -> Any:
    answer = gw.client.get(f"/internal/v1/n8n/options?{query}", headers=KEY)
    assert answer.status_code == 200, answer.text
    return answer.json()["options"]


def test_the_editor_lists_nothing_until_platform_api_sends_its_lists(gw: Gateway) -> None:
    assert options(gw, "kind=agents") == []
    assert options(gw, "kind=places&source=jira_tickets") == []


def test_our_blocks_list_the_teams_places_by_name_as_platform_api_sent_them(gw: Gateway) -> None:
    """platform-api reads the names, and sends them over the link, so the gateway lists them in
    the sandbox editor and reaches no real system itself (DG12)."""
    assert signed_call(gw, "PUT", LISTS, TEAM_LISTS).status_code == 204
    places = options(gw, "kind=places&source=jira_tickets&workflow=wfAnyone")
    assert places == [{"id": "SUP", "name": "SUP"}, {"id": "OPS", "name": "OPS"}]
    assert options(gw, "kind=places&action=jira.create_ticket") == [{"id": "SUP", "name": "SUP"}]
    assert options(gw, "kind=agents") == [{"id": "crd_compare", "name": "Compare"}]
    assert options(gw, "kind=places&source=github_releases") == []
    assert options(gw, "kind=write_actions") == []

    fewer = {"lists": [{"kind": "agents", "of": {}, "options": []}]}
    assert signed_call(gw, "PUT", LISTS, fewer).status_code == 204
    assert options(gw, "kind=places&source=jira_tickets") == []


def test_lists_not_signed_with_the_sandbox_routes_secret_change_nothing(gw: Gateway) -> None:
    for secret in (START_SECRET, NODE_KEY, OTHER_SECRET):
        assert signed_call(gw, "PUT", LISTS, TEAM_LISTS, secret).status_code == 401
    assert options(gw, "kind=places&source=jira_tickets") == []


@pytest.mark.parametrize(
    "lists",
    [
        {"lists": [{"kind": "secrets", "of": {}, "options": []}]},
        {"lists": [{"kind": "agents", "of": {"workflow": "wf1"}, "options": []}]},
        {"lists": [{"kind": "agents", "of": {}, "options": [{"id": "x" * 201, "name": "x"}]}]},
        {"lists": [{"kind": "agents", "of": {}, "options": [{"id": "x"}]}]},
    ],
)
def test_lists_that_are_not_the_editors_are_refused_and_change_nothing(
    gw: Gateway, lists: dict[str, Any]
) -> None:
    assert signed_call(gw, "PUT", LISTS, TEAM_LISTS).status_code == 204
    assert signed_call(gw, "PUT", LISTS, lists).status_code == 422
    assert options(gw, "kind=agents") == [{"id": "crd_compare", "name": "Compare"}]


@pytest.mark.anyio
async def test_a_run_that_calls_without_end_is_stopped() -> None:
    n8n = FakeN8n()
    calls = SimulatedCalls(n8n, FakeWaker(), None, sleep=no_wait, call_limit=3)
    run = calls.start(WORKFLOW, Scenario.model_validate(scenario()))
    n8n.started("41", run.nonce)
    answers = [
        await calls.call(NodeCall(N8nExecutionId("41"), f"Write {n}", WriteCall()))
        for n in range(4)
    ]
    assert [getattr(a, "status", None) for a in answers] == [403, 403, 403, 409]
    record = calls.run(run.nonce)
    assert record is not None
    assert len(record.calls) == 3


@pytest.mark.anyio
async def test_a_run_that_sends_too_much_is_stopped() -> None:
    """The record is capped by its size too, so a few large calls can't fill the gateway's
    memory either."""
    n8n = FakeN8n()
    calls = SimulatedCalls(n8n, FakeWaker(), None, sleep=no_wait, byte_limit=3000)
    run = calls.start(WORKFLOW, Scenario.model_validate(scenario()))
    n8n.started("41", run.nonce)
    long = "x" * 1200
    answers = [
        await calls.call(
            NodeCall(
                N8nExecutionId("41"),
                f"Propose {n}",
                ProposeCall("jira.create_ticket", "MOCK", "Upgrade", long, None),
            )
        )
        for n in range(4)
    ]
    assert [getattr(a, "status", None) for a in answers] == [None, None, 409, 409]
    assert "too much" in str(getattr(answers[2], "detail", ""))
    record = calls.run(run.nonce)
    assert record is not None
    assert len(record.calls) == 2
    assert len(record.model_dump_json()) < 2 * 3000, "past the limit by one call at most"


@pytest.mark.anyio
async def test_a_refused_write_counts_only_its_own_call_toward_the_size_limit() -> None:
    """What the write would have made is the changes already proposed. The record holds them
    once, as proposed, and counts them once, so a write after a large change is not taken for
    a run that sent too much."""
    n8n = FakeN8n()
    calls = SimulatedCalls(n8n, FakeWaker(), None, sleep=no_wait, byte_limit=4000)
    run = calls.start(WORKFLOW, Scenario.model_validate(scenario()))
    n8n.started("41", run.nonce)
    large = ProposeCall("jira.create_ticket", "MOCK", "Upgrade", "x" * 1200, None)
    execution = N8nExecutionId("41")
    await calls.call(NodeCall(execution, "Propose a change", large))
    refused = await calls.call(NodeCall(execution, "Write", WriteCall()))
    assert getattr(refused, "status", None) == 403
    told = await calls.call(NodeCall(execution, "Tell", TellCall("channel", "result")))
    assert getattr(told, "status", None) != 409, "counted once, the record is under its limit"
    record = calls.run(run.nonce)
    assert record is not None
    assert record.would_have_written == 1
    assert len(record.model_dump_json()) < 4000


@pytest.mark.anyio
async def test_record_the_run_goes_on_once_the_start_links_the_simulated_run() -> None:
    n8n = FakeN8n()
    calls = SimulatedCalls(n8n, FakeWaker(), None, sleep=no_wait)
    run = calls.start(WORKFLOW, Scenario.model_validate(scenario()))
    n8n.started("41", run.nonce)
    answer = await calls.call(NodeCall(N8nExecutionId("41"), "Record the run", RecordCall()))
    assert answer == Recorded(goes_on=True)
    record = calls.run(run.nonce)
    assert record is not None and record.execution_id == "41"
    assert [(c.block, c.kind, c.outcome) for c in record.calls] == [
        ("Record the run", "record", "answered")
    ]
    n8n.started("42", None)
    refused = await calls.call(NodeCall(N8nExecutionId("42"), "Record the run", RecordCall()))
    assert getattr(refused, "status", None) == 403, "an execution no simulation started stops"


@pytest.mark.anyio
async def test_the_gateway_keeps_only_its_newest_runs() -> None:
    calls = SimulatedCalls(FakeN8n(), FakeWaker(), None, sleep=no_wait, run_limit=2)
    given = Scenario.model_validate(scenario())
    first, second, third = (calls.start(WORKFLOW, given) for _ in range(3))
    assert calls.run(first.nonce) is None
    assert calls.run(second.nonce) is not None
    assert calls.run(third.nonce) is not None


@pytest.mark.anyio
async def test_the_gateway_forgets_its_oldest_runs_past_what_it_may_hold_in_all() -> None:
    """Each run's scenario counts, so runs under the count limit can't fill the gateway's memory
    with large scenarios."""
    calls = SimulatedCalls(FakeN8n(), FakeWaker(), None, sleep=no_wait, held_limit=11_000)
    items = [{**RELEASE, "id": f"1.2.{n}", "name": "x" * 100} for n in range(30)]
    large = Scenario.model_validate(
        scenario({"Read releases": {"serve": "recorded", "items": items}})
    )
    assert 4500 < len(large.model_dump_json()) < 5500
    first, second, third = (calls.start(WORKFLOW, large) for _ in range(3))
    assert calls.run(first.nonce) is None
    assert calls.run(second.nonce) is not None
    assert calls.run(third.nonce) is not None


@pytest.mark.anyio
async def test_what_a_run_records_counts_too_but_never_forgets_the_run_it_records() -> None:
    n8n = FakeN8n()
    calls = SimulatedCalls(n8n, FakeWaker(), None, sleep=no_wait, held_limit=6000)
    older = calls.start(WORKFLOW, Scenario.model_validate(scenario()))
    newer = calls.start(WORKFLOW, Scenario.model_validate(scenario()))
    n8n.started("41", newer.nonce)
    for n in range(3):
        change = ProposeCall("jira.create_ticket", "MOCK", "Upgrade", "x" * 1200, None)
        await calls.call(NodeCall(N8nExecutionId("41"), f"Propose {n}", change))
    assert calls.run(older.nonce) is None
    record = calls.run(newer.nonce)
    assert record is not None and len(record.calls) == 3
    assert len(record.model_dump_json()) > 6000, "alone past the limit, and still kept"


def test_a_sample_sent_to_the_gateway_keeps_the_origin_it_was_sent_with() -> None:
    items = [RELEASE]
    sent = [
        SampleIn.model_validate(
            {"id": "from-mock", "answer": "read.release", "origin": "mock", "items": items}
        ),
        SampleIn.model_validate({"id": "from-a-run", "answer": "read.release", "items": items}),
    ]
    samples = scrubbed_samples(sent)
    assert [getattr(samples.get(s), "origin", None) for s in ("from-mock", "from-a-run")] == [
        "mock",
        "real_run",
    ]


# Mock GitHub


@pytest.mark.anyio
async def test_mock_github_answers_as_the_read_block_expects() -> None:
    asked: list[str] = []

    def github(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if request.url.path == "/repos/a/missing/releases":
            return httpx.Response(404, json={"message": "Not Found"})
        if request.url.path == "/repos/a/private/releases":
            return httpx.Response(403, json={})
        if request.url.path == "/repos/a/down/releases":
            return httpx.Response(503, json={})
        return httpx.Response(
            200,
            json=[
                {"tag_name": "1.2.16", "name": "", "published_at": "2026-10-28", "draft": False},
                {"tag_name": "1.3.0", "name": "1.3.0", "published_at": None, "draft": True},
            ],
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(github))
    mock = MockGitHub("http://mock-github:8200", client)
    assert await mock.releases("a/b") == [
        {"kind": "release", "id": "1.2.16", "name": "1.2.16", "published_at": "2026-10-28"}
    ]
    assert await mock.releases("a/missing") == NotFoundAtSource("GitHub", "a/missing")
    assert isinstance(await mock.releases("../../user"), ReadRefused), "as the live read refuses it"
    assert await mock.releases("a/private") == ReadRefused("Mock GitHub refused the read.")
    assert await mock.releases("a/down") == ReadFailed("Mock GitHub had a problem.")
    await client.aclose()
    assert asked == [
        "http://mock-github:8200/repos/a/b/releases?per_page=100",
        "http://mock-github:8200/repos/a/missing/releases?per_page=100",
        "http://mock-github:8200/repos/a/private/releases?per_page=100",
        "http://mock-github:8200/repos/a/down/releases?per_page=100",
    ]


# The mock setup (ADR 0054, PR 4)

COPIES = "/simulation/v1/copies"


def ask_copy(gw: Gateway, given: dict[str, Any], secret: str = START_SECRET) -> httpx.Response:
    body = json.dumps(given).encode()
    return gw.client.post(COPIES, content=body, headers=signed("POST", COPIES, body, secret))


def test_a_signed_request_makes_the_versions_copy_in_the_simulation_n8n(gw: Gateway) -> None:
    answer = ask_copy(gw, {"version": version()})
    assert answer.status_code == 201, answer.text
    copied = answer.json()
    made = [what for what, _ in gw.simulation_n8n.done]
    assert made == ["project", "delete", "credential", "delete", "credential", "workflow"]
    assert copied["workflow_id"] == "copy-6"
    assert {b["block"]: (b["mode"], b["mock"]) for b in copied["blocks"]} == {
        "Start from the Portal": ("ours", None),
        "Read releases": ("mock", "github"),
        "Read issues": ("pinned", None),
        "Is it new": ("runs", None),
        "Ask for a yes": ("ours", None),
        "Post in Slack": ("mock", "slack"),
        "Post in Teams": ("pinned", None),
    }
    assert copied["not_tried"] == ["Read issues", "Post in Teams"]
    slack = gw.simulation_n8n.keys["sim-mock-slack"]
    assert slack[2] == {"accessToken": SLACK_TOKEN}
    assert SLACK_TOKEN not in answer.text


def test_a_scenario_may_pin_a_block_with_no_mock(gw: Gateway) -> None:
    answer = ask_copy(gw, {"version": version(), "pins": {"Read issues": [{"key": "MOCK-1"}]}})
    assert answer.status_code == 201, answer.text
    document = gw.simulation_n8n.done[-1][1]
    assert document["pinData"]["Read issues"] == [{"json": {"key": "MOCK-1"}}]


def test_a_copy_request_not_signed_with_the_start_secret_makes_nothing(gw: Gateway) -> None:
    answer = ask_copy(gw, {"version": version()}, OTHER_SECRET)
    assert answer.status_code == 401
    assert gw.simulation_n8n.done == []


def test_a_version_with_http_request_and_code_is_copied_and_both_run(gw: Gateway) -> None:
    answer = ask_copy(gw, {"version": version(http_request(), code())})
    assert answer.status_code == 201, answer.text
    modes = {b["block"]: b["mode"] for b in answer.json()["blocks"]}
    assert (modes["Call anything"], modes["Run code"]) == ("runs", "runs")
    assert answer.json()["not_tried"] == ["Read issues", "Post in Teams"]
    assert not any(real in json.dumps(gw.simulation_n8n.done[-1][1]) for real in REAL)


def test_a_version_the_setup_cant_copy_as_it_is_is_refused_and_makes_nothing(
    gw: Gateway,
) -> None:
    twin = {**version()["nodes"][-1], "id": "twin"}
    answer = ask_copy(gw, {"version": version(twin)})
    assert answer.status_code == 422
    refused = answer.json()
    assert [b["block"] for b in refused["blocks"]] == [twin["name"]]
    assert "Two blocks" in refused["blocks"][0]["why"]
    assert gw.simulation_n8n.done == []


# Drafts built in the sandbox n8n (ADR 0058)

DRAFTED = {**version(http_request()), "pinData": {"Read releases": [{"json": {"real": "run"}}]}}
DIGEST = workflow_digest(DRAFTED)
DRAFTS = "/simulation/v1/drafts"
OWNER = copy_owner("drafted", "dw_01JZ0000000000000000000001")
OTHER_OWNER = copy_owner("drafted", "dw_01JZ0000000000000000000002")
DRAFT = f"{DRAFTS}/{OWNER}/{DIGEST}"
ALICE = "alice@example.com"


def signed_call(
    gw: Gateway, method: str, path: str, given: Any = None, secret: str = SANDBOX_SECRET
) -> httpx.Response:
    body = b"" if given is None else json.dumps(given).encode()
    headers = signed(method, path, body, secret)
    return gw.client.request(method, path, content=body, headers=headers)


def make_draft(gw: Gateway, secret: str = SANDBOX_SECRET, path: str = DRAFT) -> httpx.Response:
    return signed_call(gw, "POST", path, {"version": DRAFTED}, secret)


def test_a_signed_request_makes_a_drafts_copy_once_for_its_digest(gw: Gateway) -> None:
    first = make_draft(gw)
    assert first.status_code == 201, first.text
    made = first.json()
    assert made == {
        "owner": OWNER,
        "digest": DIGEST,
        "workflow_id": made["workflow_id"],
        "person": None,
        "made": True,
    }
    again = make_draft(gw)
    assert (again.status_code, again.json()) == (200, {**made, "made": False})
    stored = gw.sandbox.workflows[made["workflow_id"]]
    assert "Call anything" in [n["name"] for n in stored["nodes"]]
    assert not any(real in json.dumps(stored) for real in REAL)
    assert '"real": "run"' not in json.dumps(stored)
    assert gw.sandbox.calls.count("POST /api/v1/workflows") == 1


def test_a_gateway_that_restarted_takes_back_the_copy_the_builder_kept(gw: Gateway) -> None:
    made = make_draft(gw).json()
    api, accounts, drafts = sandbox_of(gw.sandbox)
    gw.app.state.drafts, gw.app.state.accounts = drafts, accounts
    body = {"version": DRAFTED, "workflow_id": made["workflow_id"]}
    again = signed_call(gw, "POST", DRAFT, body)
    assert (again.status_code, again.json()) == (200, {**made, "made": False})
    assert gw.sandbox.calls.count("POST /api/v1/workflows") == 1
    for bad in ("../workflows", "", "a" * 65):
        refused = signed_call(gw, "POST", DRAFT, {**body, "workflow_id": bad})
        assert refused.status_code == 422, bad


def test_a_draft_n8n_does_not_keep_as_sent_is_refused_with_findings(gw: Gateway) -> None:
    gw.sandbox.keeps = lambda document: {**document, "name": "Renamed by n8n"}
    answer = make_draft(gw)
    assert answer.status_code == 422
    assert answer.json()["findings"] == [
        "n8n did not keep the draft as it was sent: it changed its name."
    ]
    assert gw.sandbox.workflows == {}


def test_a_copy_is_read_moved_and_removed(gw: Gateway) -> None:
    made = make_draft(gw).json()
    path = DRAFT
    held = signed_call(gw, "GET", path)
    assert held.status_code == 200, held.text
    assert held.json()["workflow_id"] == made["workflow_id"]
    assert held.json()["document"]["name"] == DRAFTED["name"]
    move = f"{path}/move"
    assert signed_call(gw, "POST", move, {"email": ALICE}).status_code == 409
    account = signed_call(gw, "POST", "/simulation/v1/accounts", {"email": ALICE})
    assert account.status_code == 200, account.text
    assert account.json()["state"] == "invited"
    assert account.json()["set_password_url"].startswith("http://n8n/signup?token=")
    moved = signed_call(gw, "POST", move, {"email": ALICE})
    assert (moved.status_code, moved.json()["person"]) == (200, ALICE)
    assert signed_call(gw, "DELETE", path).status_code == 204
    assert made["workflow_id"] not in gw.sandbox.workflows
    assert signed_call(gw, "GET", path).status_code == 404
    assert signed_call(gw, "POST", move, {"email": ALICE}).status_code == 404
    assert signed_call(gw, "DELETE", path).status_code == 204


def test_a_move_names_the_workflow_and_only_that_digests_copy_moves(gw: Gateway) -> None:
    made = make_draft(gw).json()
    move = f"{DRAFT}/move"
    signed_call(gw, "POST", "/simulation/v1/accounts", {"email": ALICE})
    wrong = signed_call(gw, "POST", move, {"email": ALICE, "workflow_id": "wfSomeoneElses"})
    assert wrong.status_code == 404, "another workflow is not this digest's copy"
    held = signed_call(gw, "GET", DRAFT)
    assert held.json()["person"] is None, "nothing moved"
    moved = signed_call(gw, "POST", move, {"email": ALICE, "workflow_id": made["workflow_id"]})
    assert (moved.status_code, moved.json()["person"]) == (200, ALICE)


def test_a_kept_copy_moves_back_to_the_gateways_space_and_only_that_one(gw: Gateway) -> None:
    made = make_draft(gw).json()
    signed_call(gw, "POST", "/simulation/v1/accounts", {"email": ALICE})
    move = f"{DRAFT}/move"
    assert signed_call(gw, "POST", move, {"email": ALICE}).status_code == 200
    path = f"{DRAFT}/copies/{made['workflow_id']}/return"
    other = f"{DRAFT}/copies/wfSomeoneElses/return"
    assert signed_call(gw, "POST", other).status_code == 404
    assert signed_call(gw, "GET", DRAFT).json()["person"] == ALICE
    assert signed_call(gw, "POST", path).status_code == 204
    assert signed_call(gw, "GET", DRAFT).json()["person"] is None
    assert signed_call(gw, "POST", path).status_code == 204, "again changes nothing"


def test_a_copy_a_person_edited_is_adopted_in_place_by_the_next_revision(gw: Gateway) -> None:
    """Done in n8n (ADR 0058, decision 3): the copy a person edited becomes the new revision's,
    changed in place to it wherever it sits, so the drafted workflow keeps one copy."""
    made = make_draft(gw).json()
    workflow_id = made["workflow_id"]
    gw.sandbox.save_draft(workflow_id, lambda w: w["nodes"][0].update(notes="moved by Alice"))
    after = {**DRAFTED, "name": "Release check, read back"}
    next_draft = f"{DRAFTS}/{OWNER}/{workflow_digest(after)}"
    body = {"version": after, "workflow_id": workflow_id, "adopt": True}
    adopted = signed_call(gw, "POST", next_draft, body)
    assert (adopted.status_code, adopted.json()["workflow_id"]) == (200, workflow_id)
    assert adopted.json()["made"] is False
    stored = gw.sandbox.workflows[workflow_id]
    assert stored["name"] == "Release check, read back"
    assert "notes" not in stored["nodes"][0], "changed back to the new revision as it is"
    assert gw.sandbox.calls.count("POST /api/v1/workflows") == 1
    old = signed_call(gw, "GET", DRAFT)
    assert old.status_code == 404, "no longer the old revision's"
    held = signed_call(gw, "GET", next_draft)
    assert held.json()["workflow_id"] == workflow_id
    refused = signed_call(gw, "POST", next_draft, {**body, "workflow_id": None})
    assert refused.status_code == 422, "adopt names the copy it adopts"


def test_the_copy_the_builder_kept_is_read_and_removed_by_its_id_after_a_restart(
    gw: Gateway,
) -> None:
    made = make_draft(gw).json()
    workflow_id = made["workflow_id"]
    gw.sandbox.save_draft(workflow_id, lambda w: w["nodes"][0].update(notes="changed by Alice"))
    api, accounts, drafts = sandbox_of(gw.sandbox)
    gw.app.state.drafts, gw.app.state.accounts = drafts, accounts
    kept = f"{DRAFT}/copies/{workflow_id}"
    assert signed_call(gw, "GET", DRAFT).status_code == 404, "it knows no copy"
    held = signed_call(gw, "GET", kept)
    assert held.status_code == 200, held.text
    assert held.json()["document"]["nodes"][0]["notes"] == "changed by Alice"
    assert signed_call(gw, "DELETE", kept).status_code == 204
    assert workflow_id not in gw.sandbox.workflows
    assert signed_call(gw, "GET", kept).status_code == 404
    assert signed_call(gw, "DELETE", kept).status_code == 204, "nothing left to do"
    calls = len(gw.sandbox.calls)
    for bad in ("a" * 65, "w-1", "w.1"):
        assert signed_call(gw, "DELETE", f"{DRAFT}/copies/{bad}").status_code == 422
    assert len(gw.sandbox.calls) == calls


def test_two_owners_of_one_digest_each_get_and_change_only_their_own_copy(gw: Gateway) -> None:
    mine = make_draft(gw).json()
    theirs_path = f"{DRAFTS}/{OTHER_OWNER}/{DIGEST}"
    made = make_draft(gw, path=theirs_path)
    assert made.status_code == 201, made.text
    theirs = made.json()
    assert (theirs["owner"], theirs["digest"]) == (OTHER_OWNER, DIGEST)
    assert theirs["workflow_id"] != mine["workflow_id"]
    before = json.dumps(gw.sandbox.workflows[theirs["workflow_id"]], sort_keys=True)
    signed_call(gw, "POST", "/simulation/v1/accounts", {"email": ALICE})

    moved = signed_call(gw, "POST", f"{DRAFT}/move", {"email": ALICE})
    assert (moved.status_code, moved.json()["workflow_id"]) == (200, mine["workflow_id"])
    stolen = f"{DRAFT}/copies/{theirs['workflow_id']}"
    assert signed_call(gw, "GET", stolen).status_code == 404
    assert signed_call(gw, "POST", f"{stolen}/return").status_code == 404
    assert signed_call(gw, "DELETE", stolen).status_code == 204
    after = {**DRAFTED, "name": "Release check, read back"}
    adopt = {"version": after, "workflow_id": theirs["workflow_id"], "adopt": True}
    taken = signed_call(gw, "POST", f"{DRAFTS}/{OWNER}/{workflow_digest(after)}", adopt)
    assert taken.json()["workflow_id"] not in (mine["workflow_id"], theirs["workflow_id"])
    assert signed_call(gw, "DELETE", DRAFT).status_code == 204

    assert mine["workflow_id"] not in gw.sandbox.workflows
    assert json.dumps(gw.sandbox.workflows[theirs["workflow_id"]], sort_keys=True) == before
    held = signed_call(gw, "GET", theirs_path)
    assert (held.json()["workflow_id"], held.json()["person"]) == (theirs["workflow_id"], None)


def test_an_account_is_made_once_and_ended(gw: Gateway) -> None:
    accounts = "/simulation/v1/accounts"
    first = signed_call(gw, "POST", accounts, {"email": ALICE}).json()
    gw.sandbox.accept(first["n8n_user_id"])
    ready = signed_call(gw, "POST", accounts, {"email": ALICE}).json()
    assert ready == {
        "email": ALICE,
        "n8n_user_id": first["n8n_user_id"],
        "state": "ready",
        "set_password_url": None,
    }
    assert signed_call(gw, "POST", f"{accounts}/end", {"email": ALICE}).status_code == 204
    assert [user for user, _ in gw.sandbox.deleted_users] == [first["n8n_user_id"]]
    assert signed_call(gw, "POST", f"{accounts}/end", {"email": ALICE}).status_code == 204
    owner = signed_call(gw, "POST", accounts, {"email": OWNER_EMAIL})
    assert owner.status_code == 409


ZEROS = f"{DRAFTS}/{OWNER}/{'0' * 64}"
SANDBOX_CALLS = [
    ("POST", ZEROS, {"version": version()}),
    ("POST", ZEROS, {"version": version(), "workflow_id": "w", "adopt": True}),
    ("GET", ZEROS, None),
    ("GET", f"{ZEROS}/copies/wfKept1", None),
    ("DELETE", ZEROS, None),
    ("DELETE", f"{ZEROS}/copies/wfKept1", None),
    ("POST", f"{ZEROS}/move", {"email": ALICE}),
    ("POST", f"{ZEROS}/copies/wfKept1/return", None),
    ("POST", "/simulation/v1/accounts", {"email": ALICE}),
    ("POST", "/simulation/v1/accounts/end", {"email": ALICE}),
]


@pytest.mark.parametrize(("method", "path", "given"), SANDBOX_CALLS)
def test_a_sandbox_call_not_signed_with_the_sandbox_routes_secret_does_nothing(
    gw: Gateway, method: str, path: str, given: Any
) -> None:
    assert signed_call(gw, method, path, given, OTHER_SECRET).status_code == 401
    body = b"" if given is None else json.dumps(given).encode()
    unsigned = gw.client.request(method, path, content=body)
    assert unsigned.status_code == 401
    changed = signed(method, path, body + b" " if body else b"x", SANDBOX_SECRET)
    assert gw.client.request(method, path, content=body, headers=changed).status_code == 401
    assert gw.sandbox.calls == []


@pytest.mark.parametrize(("method", "path", "given"), SANDBOX_CALLS)
def test_the_start_secret_and_the_node_key_the_sandbox_n8n_holds_open_no_sandbox_route(
    gw: Gateway, method: str, path: str, given: Any
) -> None:
    """The sandbox n8n holds the start secret and the node key, and people sign in to its editor,
    so neither may make a draft's copy or an account (ADR 0058, decision 3)."""
    assert signed_call(gw, method, path, given, START_SECRET).status_code == 401
    body = b"" if given is None else json.dumps(given).encode()
    for headers in (KEY, {**KEY, **signed(method, path, body, NODE_KEY)}):
        sent = gw.client.request(method, path, content=body, headers=headers)
        assert sent.status_code == 401, headers
    assert gw.sandbox.calls == []


def test_the_scenario_routes_still_take_only_the_start_secret(gw: Gateway) -> None:
    body = json.dumps({"workflow_id": WORKFLOW, "scenario": scenario()}).encode()
    path = "/simulation/v1/starts"
    for secret in (SANDBOX_SECRET, NODE_KEY):
        refused = gw.client.post(path, content=body, headers=signed("POST", path, body, secret))
        assert refused.status_code == 401
    assert gw.client.post(path, content=body, headers=signed("POST", path, body)).status_code == 201


@pytest.mark.parametrize(("method", "path", "given"), SANDBOX_CALLS)
def test_a_gateway_without_the_sandbox_routes_secret_refuses_every_sandbox_call(
    method: str, path: str, given: Any
) -> None:
    closed = Gateway(settings=replace(SETTINGS, sandbox_secret=None))
    for secret in (SANDBOX_SECRET, START_SECRET):
        assert signed_call(closed, method, path, given, secret).status_code == 401
    assert closed.sandbox.calls == []


def test_a_bad_owner_digest_or_email_is_refused_without_echo(gw: Gateway) -> None:
    assert signed_call(gw, "GET", f"{DRAFTS}/{OWNER}/not-a-digest").status_code == 422
    for owner in ("dw_1", "drafted:", "Drafted:dw_1", f"drafted:{'x' * 65}", "drafted:a%2Fb"):
        answer = signed_call(gw, "GET", f"{DRAFTS}/{owner}/{DIGEST}")
        assert answer.status_code in (404, 422), owner
        made = make_draft(gw, path=f"{DRAFTS}/{owner}/{DIGEST}")
        assert made.status_code in (404, 422), owner
    sneaky = "a/../workflows@x.example"
    answer = signed_call(gw, "POST", "/simulation/v1/accounts", {"email": sneaky})
    assert answer.status_code == 422
    assert sneaky not in answer.text
    assert gw.sandbox.calls == []


@pytest.mark.anyio
async def test_platform_api_reads_the_sandboxs_practice_hosts_once_from_its_mock_keys() -> None:
    """Walk 5: the checks before deploy stop a block that calls one of these, so a workflow never
    goes live calling mock-github, which only the sandbox reaches."""
    gateway = Gateway()
    transport = httpx.ASGITransport(app=gateway.app)
    client = SimulationClient(
        "http://gateway:8600",
        START_SECRET,
        SANDBOX_SECRET,
        client=httpx.AsyncClient(transport=transport),
    )
    assert await client.practice_hosts() == frozenset({"mock-github"})
    path = "/simulation/v1/practice-hosts"
    assert signed_call(gateway, "POST", path, {}, START_SECRET).json() == {"hosts": ["mock-github"]}
    assert signed_call(gateway, "POST", path, {}).status_code == 401, "n8n routes' secret"
    down = httpx.MockTransport(lambda _: httpx.Response(503))
    gone = SimulationClient(
        "http://gateway:8600",
        START_SECRET,
        SANDBOX_SECRET,
        client=httpx.AsyncClient(transport=down),
    )
    assert await gone.practice_hosts() is None


@pytest.mark.anyio
async def test_platform_apis_client_signs_each_sandbox_call_as_the_gateway_checks() -> None:
    gateway = Gateway()
    transport = httpx.ASGITransport(app=gateway.app)
    client = SimulationClient(
        "http://gateway:8600",
        START_SECRET,
        SANDBOX_SECRET,
        client=httpx.AsyncClient(transport=transport),
    )
    made = await client.make_draft_copy(OWNER, DIGEST, DRAFTED)
    assert isinstance(made, DraftCopyOut) and made.made and made.owner == OWNER
    held = await client.draft_copy(OWNER, DIGEST)
    assert isinstance(held, HeldCopyOut) and held.workflow_id == made.workflow_id
    assert await client.move_draft_copy(OWNER, DIGEST, ALICE) == NoSandboxAccount()
    account = await client.sandbox_account(ALICE)
    assert isinstance(account, AccountOut) and account.state == "invited"
    moved = await client.move_draft_copy(OWNER, DIGEST, ALICE)
    assert isinstance(moved, DraftCopyOut) and moved.person == ALICE
    assert await client.move_draft_copy(OWNER, DIGEST, ALICE, "wfSomeoneElses") is None
    assert await client.return_draft_copy(OWNER, DIGEST, made.workflow_id) is None
    back = await client.draft_copy(OWNER, DIGEST, made.workflow_id)
    assert isinstance(back, HeldCopyOut) and back.person is None
    assert await client.move_draft_copy(OWNER, DIGEST, ALICE, made.workflow_id) is not None
    assert await client.end_sandbox_account(ALICE) is None
    kept = await client.draft_copy(OWNER, DIGEST, made.workflow_id)
    assert isinstance(kept, HeldCopyOut) and kept.workflow_id == made.workflow_id
    after = {**DRAFTED, "name": "Read back"}
    adopted = await client.make_draft_copy(
        OWNER, workflow_digest(after), after, made.workflow_id, adopt=True
    )
    assert isinstance(adopted, DraftCopyOut) and adopted.workflow_id == made.workflow_id
    assert await client.remove_draft_copy(OWNER, workflow_digest(after), made.workflow_id) is None
    assert await client.draft_copy(OWNER, workflow_digest(after), made.workflow_id) is None
    assert await client.remove_draft_copy(OWNER, DIGEST) is None
    assert await client.draft_copy(OWNER, DIGEST) is None
    gateway.sandbox.keeps = lambda document: {**document, "connections": {}}
    refused = await client.make_draft_copy(OWNER, DIGEST, DRAFTED)
    assert refused == SandboxRefused(
        ("n8n did not keep the draft as it was sent: it changed its connections.",)
    )
    await client.close()


@pytest.mark.anyio
async def test_platform_apis_client_sends_the_editor_lists_as_the_gateway_checks() -> None:
    gateway = Gateway()
    transport = httpx.ASGITransport(app=gateway.app)
    client = SimulationClient(
        "http://gateway:8600",
        START_SECRET,
        SANDBOX_SECRET,
        client=httpx.AsyncClient(transport=transport),
    )
    sent = [EditorList("places", {"source": "jira_tickets"}, (NodeOption("SUP", "Support"),))]
    assert await client.send_editor_lists(sent) is None
    assert await gateway.calls.options("places", {"source": "jira_tickets"}) == [
        NodeOption("SUP", "Support")
    ]
    other = SimulationClient(
        "http://gateway:8600",
        START_SECRET,
        OTHER_SECRET,
        client=httpx.AsyncClient(transport=transport),
    )
    assert await other.send_editor_lists([]) == SandboxDidntAnswer()
    await client.close()
    await other.close()


@pytest.mark.anyio
async def test_a_copy_given_back_on_done_goes_to_its_person_again_as_it_is_after_a_restart() -> (
    None
):
    """A live change's Done gives its copy back to the gateway's space, and opening the change
    again moves it into the person's space. A gateway that restarted knows no copy, so the builder
    has it take the copy back by its id as the builder read it, which changes nothing in it."""
    gateway = Gateway()
    owner = copy_owner("change", "chg_01JZ0000000000000000000001")

    def client_of(app: FastAPI) -> SimulationClient:
        transport = httpx.ASGITransport(app=app)
        return SimulationClient(
            "http://gateway:8600",
            START_SECRET,
            SANDBOX_SECRET,
            client=httpx.AsyncClient(transport=transport),
        )

    client = client_of(gateway.app)
    made = await client.make_draft_copy(owner, DIGEST, DRAFTED)
    assert isinstance(made, DraftCopyOut)
    copy_id = made.workflow_id
    assert isinstance(await client.sandbox_account(ALICE), AccountOut)
    assert isinstance(await client.move_draft_copy(owner, DIGEST, ALICE, copy_id), DraftCopyOut)
    gateway.sandbox.save_draft(copy_id, lambda w: w["nodes"][0].update(notes="Alice's edit"))
    assert await client.return_draft_copy(owner, DIGEST, copy_id) is None
    await client.close()

    _, accounts, drafts = sandbox_of(gateway.sandbox)
    simulations = Simulations(gateway.setups, gateway.calls, gateway.simulation_n8n, None)
    app = gateway_app(SETTINGS, gateway.calls, gateway.setups, simulations, drafts, accounts)
    restarted = client_of(app)
    assert await restarted.move_draft_copy(owner, DIGEST, ALICE, copy_id) is None, "knows none"
    held = await restarted.draft_copy(owner, DIGEST, copy_id)
    assert isinstance(held, HeldCopyOut) and held.person is None
    writes = gateway.sandbox.calls.count(f"PUT /api/v1/workflows/{copy_id}")
    document = held.document.model_dump(mode="json")
    taken = await restarted.make_draft_copy(owner, DIGEST, document, copy_id, adopt=True)
    assert isinstance(taken, DraftCopyOut) and taken.workflow_id == copy_id
    assert gateway.sandbox.calls.count(f"PUT /api/v1/workflows/{copy_id}") == writes, "unchanged"
    moved = await restarted.move_draft_copy(owner, DIGEST, ALICE, copy_id)
    assert isinstance(moved, DraftCopyOut) and moved.person == ALICE
    after = await restarted.draft_copy(owner, DIGEST, copy_id)
    assert isinstance(after, HeldCopyOut) and after.document.nodes[0]["notes"] == "Alice's edit"
    await restarted.close()


# Its settings


def test_the_gateway_reads_only_its_own_settings() -> None:
    env = {
        "WAB_NODE_KEY": NODE_KEY,
        "WAB_START_SECRET": START_SECRET,
        "N8N_BASE_URL": "http://n8n:5678/",
        "N8N_OWNER_EMAIL": "owner@simulation.example",
        "N8N_OWNER_PASSWORD": SETTINGS.n8n_owner.password,
        "MOCK_GITHUB_URL": "http://mock-github:8200",
        "MOCK_JIRA_URL": "http://mock-jira:8700/",
        "MOCK_SLACK_TOKEN": SLACK_TOKEN,
        "SANDBOX_ROUTES_SECRET": SANDBOX_SECRET,
        "DATABASE_URL": "postgresql://someone@elsewhere/platform",
    }
    settings = gateway_settings_from_env(env)
    assert settings == GatewaySettings(
        NODE_KEY,
        START_SECRET,
        "http://n8n:5678",
        N8nOwner("owner@simulation.example", SETTINGS.n8n_owner.password),
        "http://mock-github:8200",
        "http://mock-jira:8700",
        SLACK_TOKEN,
        SANDBOX_SECRET,
    )
    assert NODE_KEY not in repr(settings)
    assert START_SECRET not in repr(settings)
    assert SLACK_TOKEN not in repr(settings)
    assert SANDBOX_SECRET not in repr(settings)
    closed = gateway_settings_from_env(
        {k: v for k, v in env.items() if k != "SANDBOX_ROUTES_SECRET"}
    )
    assert closed.sandbox_secret is None
    short = SANDBOX_SECRET[:31]
    with pytest.raises(ConfigError, match="SANDBOX_ROUTES_SECRET") as refused:
        gateway_settings_from_env({**env, "SANDBOX_ROUTES_SECRET": short})
    assert short not in str(refused.value)
    for held in (START_SECRET, NODE_KEY):
        with pytest.raises(ConfigError, match="must differ"):
            gateway_settings_from_env({**env, "SANDBOX_ROUTES_SECRET": held, "WAB_NODE_KEY": held})
    for name in ("WAB_NODE_KEY", "WAB_START_SECRET", "N8N_BASE_URL", "N8N_OWNER_PASSWORD"):
        with pytest.raises(ConfigError, match=name):
            gateway_settings_from_env({k: v for k, v in env.items() if k != name})
    mocks = ("MOCK_GITHUB_URL", "MOCK_JIRA_URL", "MOCK_SLACK_TOKEN")
    bare = gateway_settings_from_env({k: v for k, v in env.items() if k not in mocks})
    assert (bare.mock_github_url, bare.mock_jira_url, bare.mock_slack_token) == (None, None, None)
    assert bare.mock_github_admin_token is None


def test_the_gateway_alone_holds_mock_github_s_admin_token() -> None:
    """The sandbox n8n's blocks reach mock GitHub too, so the token that steers it differs from
    every secret the sandbox n8n holds."""
    env = {
        "WAB_NODE_KEY": NODE_KEY,
        "WAB_START_SECRET": START_SECRET,
        "N8N_BASE_URL": "http://n8n:5678/",
        "N8N_OWNER_EMAIL": "owner@simulation.example",
        "N8N_OWNER_PASSWORD": SETTINGS.n8n_owner.password,
        "MOCK_GITHUB_URL": "http://mock-github:8200",
        "MOCK_GITHUB_ADMIN_TOKEN": ADMIN_TOKEN,
    }
    settings = gateway_settings_from_env(env)
    assert settings.mock_github_admin_token == ADMIN_TOKEN
    assert ADMIN_TOKEN not in repr(settings)
    for held in (START_SECRET, NODE_KEY):
        with pytest.raises(ConfigError, match="MOCK_GITHUB_ADMIN_TOKEN") as refused:
            gateway_settings_from_env({**env, "MOCK_GITHUB_ADMIN_TOKEN": held})
        assert held not in str(refused.value)


def test_a_start_secret_shorter_than_32_characters_is_refused() -> None:
    env = {
        "WAB_NODE_KEY": NODE_KEY,
        "N8N_BASE_URL": "http://n8n:5678/",
        "N8N_OWNER_EMAIL": "owner@simulation.example",
        "N8N_OWNER_PASSWORD": SETTINGS.n8n_owner.password,
    }
    short = START_SECRET[:31]
    with pytest.raises(ConfigError, match="WAB_START_SECRET") as refused:
        gateway_settings_from_env({**env, "WAB_START_SECRET": short})
    assert short not in str(refused.value)
    held = gateway_settings_from_env({**env, "WAB_START_SECRET": START_SECRET[:32]})
    assert held.start_secret == START_SECRET[:32]


def test_every_route_but_health_refuses_a_call_any_block_in_the_sandbox_could_make(
    gw: Gateway,
) -> None:
    """n8n's SSRF protection lets every block in the sandbox, HTTP Request and Code included, call
    the gateway by name (spike DG-S2). No block can read a secret, so every route but /healthz
    refuses a call that is neither signed nor sends the node key, whatever it asks."""
    nonce = gw.run()
    filled = {"owner": OWNER, "digest": DIGEST, "workflow_id": "wfKept1", "nonce": nonce}
    made = make_draft(gw)
    assert made.status_code == 201, made.text
    sandbox_before, simulation_before = list(gw.sandbox.calls), list(gw.simulation_n8n.done)
    body = json.dumps({"version": version(), "email": ALICE, **READ}).encode()
    routes = [
        (method.upper(), path)
        for path, methods in gw.app.openapi()["paths"].items()
        for method in methods
        if path != "/healthz"
    ]
    for method, path in routes:
        target = re.sub(r"\{(\w+)\}", lambda m: filled[m.group(1)], path)
        answer = gw.client.request(method, f"{target}?kind=places", content=body, headers=JSON)
        assert answer.status_code == 401, (method, path, answer.status_code)
    assert len(routes) == 25, routes
    for page in ("/openapi.json", "/docs", "/redoc"):
        assert gw.client.get(page).status_code == 404, page
    assert (gw.sandbox.calls, gw.simulation_n8n.done) == (sandbox_before, simulation_before)
    assert gw.record(nonce)["calls"] == []
    assert gw.client.get("/healthz").status_code == 200


def test_the_gateway_has_only_its_own_routes(gw: Gateway) -> None:
    app = gw.client.app
    assert isinstance(app, FastAPI)
    platform = FastAPI()
    platform.include_router(n8n_calls_http.router)
    real = set(platform.openapi()["paths"])
    assert len(real) == 9
    assert set(app.openapi()["paths"]) == {
        "/healthz",
        "/simulation/v1/starts",
        "/simulation/v1/runs/{nonce}",
        "/simulation/v1/copies",
        "/simulation/v1/simulations",
        "/simulation/v1/plans",
        "/simulation/v1/practice-hosts",
        "/simulation/v1/drafts/{owner}/{digest}",
        "/simulation/v1/drafts/{owner}/{digest}/copies/{workflow_id}",
        "/simulation/v1/drafts/{owner}/{digest}/copies/{workflow_id}/return",
        "/simulation/v1/drafts/{owner}/{digest}/move",
        "/simulation/v1/accounts",
        "/simulation/v1/accounts/end",
        "/simulation/v1/editor-lists",
        *real,
    }


def real_refusal(refused: Any) -> httpx.Response:
    """How the platform's own API answers a test run's write, with the same router."""
    app = FastAPI()
    app.state.settings = SETTINGS
    app.state.node_calls = FakeNodeCalls(refused)
    app.include_router(n8n_calls_http.router)
    with TestClient(app) as client:
        return client.post("/internal/v1/n8n/calls/write", json=WRITE, headers=KEY)


class NeverProposeSeen:
    """A simulation that keeps the agents it was told never propose, and runs nothing."""

    def __init__(self) -> None:
        self.seen: list[frozenset[str]] = []

    async def simulate(
        self,
        version: Any,
        scenarios: Any,
        samples: Any,
        *,
        fall_back: bool = False,
        never_propose: frozenset[str] = frozenset(),
    ) -> SimulationRefused:
        self.seen.append(never_propose)
        return SimulationRefused(("Nothing was run.",))


def test_the_agents_that_never_propose_reach_the_simulation_s_plan(gw: Gateway) -> None:
    """So the grader counts the same Agents as known write steps as the checker's note does (ADR
    0055, amended 6 Dec 2026). A body that names none leaves every Agent counted."""
    seen = NeverProposeSeen()
    gw.app.state.simulations = seen
    path = "/simulation/v1/simulations"
    for given in ({"never_propose": ["crd_reader", "crd_other"]}, {}):
        body = json.dumps({"version": version(), **given}).encode()
        answer = gw.client.post(path, content=body, headers=signed("POST", path, body))
        assert answer.status_code == 422, answer.text
    assert seen.seen == [frozenset({"crd_reader", "crd_other"}), frozenset()]
