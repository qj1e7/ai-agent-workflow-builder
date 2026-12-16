from typing import Any

import pytest

from platform_api.orchestration.n8n_calls import (
    ANOTHER_EXECUTION,
    BUSY,
    NO_YES,
    START_USED,
    TEST_RUN_STOPS,
    VERSION_FAILED,
    AgentCall,
    Answer,
    AskCall,
    CallResult,
    ChangeResult,
    NodeCall,
    NotAsked,
    NothingToChange,
    ProposeCall,
    ReadCall,
    RecordCall,
    Recorded,
    TryLater,
    Waiting,
    WouldMake,
    WriteAnswer,
    WriteCall,
    unknown,
)
from platform_api.shared import ApprovalId, N8nExecutionId, RunId
from tests.declared import NODE_KEY, NODE_KEY_ENV, FakeNodeCalls, app_with, declared_status
from tests.support import TestClient

FROM = {
    "execution_id": "101",
    "workflow_id": "wf_7",
    "node_name": "Read release",
    "mode": "trigger",
}
READ = {**FROM, "source": "github_releases", "place": "langchain-ai/langgraph", "query": None}
AGENT = {**FROM, "node_name": "Compare", "agent": "crd_compare", "inputs": {"Project": "MOCK"}}
PROPOSE = {
    **FROM,
    "node_name": "Propose a change",
    "action": "jira.create_ticket",
    "place": "MOCK",
    "title": "Upgrade LangGraph",
    "body": "1.2.16 is out.",
    "subject": "",
}

ASK = {
    **FROM,
    "node_name": "Ask for a yes",
    "resume_url": "http://n8n:5678/webhook-waiting/101?signature=abc",
}
WAITING = Waiting(ApprovalId("apr_01"))
WRITE = {**FROM, "node_name": "Make the approved changes"}
RECORD = {**FROM, "node_name": "Record the run"}
TWO_OF_THREE = WriteAnswer(
    2,
    3,
    (
        ChangeResult("Create Jira ticket in MOCK: A", "made", "MOCK-1", "/jira/MOCK-1"),
        ChangeResult(
            "Create Jira ticket in MOCK: B",
            "already_made",
            "MOCK-0",
            None,
            RunId("run_0"),
            "Already made in run run_0.",
        ),
        ChangeResult("Create Jira ticket in MOCK: C", "not_made", detail="Jira is down"),
    ),
)

GITHUB_DOWN = TryLater("GitHub didn’t answer.", shown=True)
"""A block shows only a 4xx answer's words, and n8n tries again after any error (api.ts)."""

CASES = [
    pytest.param("/calls/read", READ, {}, None, 401, id="no-key"),
    pytest.param("/calls/read", READ, {"X-Wab-Node-Key": "wrong"}, None, 401, id="wrong-key"),
    pytest.param(
        "/calls/read", {"source": 1}, {"X-Wab-Node-Key": "wrong"}, None, 401, id="key-first"
    ),
    pytest.param("/calls/record", RECORD, NODE_KEY, Recorded(True), 200, id="record"),
    pytest.param("/calls/record", RECORD, NODE_KEY, Recorded(False), 200, id="record-ends"),
    pytest.param("/calls/record", RECORD, NODE_KEY, VERSION_FAILED, 403, id="record-refused"),
    pytest.param("/calls/record", {**RECORD, "place": "x"}, NODE_KEY, None, 422, id="record-asks"),
    pytest.param("/calls/read", READ, NODE_KEY, None, 200, id="read"),
    pytest.param("/calls/read", {**READ, "extra": 1}, NODE_KEY, None, 422, id="read-extra-field"),
    pytest.param("/calls/read", READ, NODE_KEY, START_USED, 403, id="read-start-used"),
    pytest.param("/calls/read", READ, NODE_KEY, ANOTHER_EXECUTION, 409, id="read-another"),
    pytest.param("/calls/read", READ, NODE_KEY, unknown("place", "x"), 422, id="read-unknown"),
    pytest.param("/calls/read", READ, NODE_KEY, BUSY, 503, id="read-busy"),
    pytest.param("/calls/read", READ, NODE_KEY, GITHUB_DOWN, 424, id="read-source-down"),
    pytest.param("/calls/agent", AGENT, NODE_KEY, None, 200, id="agent"),
    pytest.param(
        "/calls/agent",
        {**AGENT, "inputs": {"Notes": "x" * (8 * 1024 + 1)}},
        NODE_KEY,
        None,
        422,
        id="agent-input-over-8-kb",
    ),
    pytest.param(
        "/calls/agent",
        {**AGENT, "inputs": {f"In {n}": "x" * 8000 for n in range(9)}},
        NODE_KEY,
        None,
        422,
        id="agent-inputs-over-64-kb",
    ),
    pytest.param("/calls/propose", PROPOSE, NODE_KEY, None, 200, id="propose"),
    pytest.param("/calls/propose", {**PROPOSE, "title": ""}, NODE_KEY, None, 422, id="no-title"),
    pytest.param("/calls/ask", ASK, NODE_KEY, WAITING, 200, id="ask-waiting"),
    pytest.param("/calls/ask", ASK, NODE_KEY, NothingToChange(), 200, id="ask-nothing"),
    pytest.param("/calls/ask", ASK, NODE_KEY, NotAsked(), 200, id="ask-not-asked"),
    pytest.param("/calls/ask", ASK, NODE_KEY, TEST_RUN_STOPS, 409, id="ask-test-run"),
    pytest.param(
        "/calls/ask",
        {**ASK, "resume_url": "http://n8n:5678/webhook-waiting/102?signature=abc"},
        NODE_KEY,
        None,
        422,
        id="ask-another-execution",
    ),
    pytest.param("/calls/write", WRITE, {}, None, 401, id="write-no-key"),
    pytest.param("/calls/write", WRITE, NODE_KEY, TWO_OF_THREE, 200, id="write-part-done"),
    pytest.param("/calls/write", WRITE, NODE_KEY, NO_YES, 403, id="write-no-yes"),
    pytest.param("/calls/write", WRITE, NODE_KEY, BUSY, 503, id="write-busy"),
    pytest.param(
        "/calls/write",
        {**WRITE, "actions": [{"connector": "jira", "operation": "create_ticket"}]},
        NODE_KEY,
        None,
        422,
        id="write-names-nothing-to-write",
    ),
]


@pytest.mark.parametrize(("path", "body", "headers", "result", "status"), CASES)
def test_the_node_call_routes_answer_the_status_and_declare_it(
    path: str, body: dict[str, Any], headers: dict[str, str], result: CallResult | None, status: int
):
    app = app_with(env=NODE_KEY_ENV, node_calls=FakeNodeCalls(result))
    response = TestClient(app).post(f"/internal/v1/n8n{path}", headers=headers, json=body)
    assert response.status_code == status
    declared_status(app, "POST", f"/internal/v1/n8n{path}", response)
    if 400 <= status < 500 and result is not None:
        assert response.json() == {"detail": result.detail}  # type: ignore[union-attr]


def test_without_a_node_key_set_the_platform_takes_no_node_call():
    calls = FakeNodeCalls()
    app = app_with(node_calls=calls)
    response = TestClient(app).post("/internal/v1/n8n/calls/read", headers=NODE_KEY, json=READ)
    assert response.status_code == 401
    assert calls.calls == []


def test_each_route_hands_the_block_its_call():
    calls = FakeNodeCalls()
    client = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls))
    for path, body in (("read", READ), ("agent", AGENT), ("propose", PROPOSE)):
        assert client.post(
            f"/internal/v1/n8n/calls/{path}", headers=NODE_KEY, json=body
        ).json() == {
            "items": [{"id": "1.2.16"}],
            "replayed": False,
            "cut_off": False,
        }
    run = N8nExecutionId("101")
    assert calls.calls == [
        NodeCall(run, "Read release", ReadCall("github_releases", "langchain-ai/langgraph", None)),
        NodeCall(run, "Compare", AgentCall("crd_compare", {"Project": "MOCK"})),
        NodeCall(
            run,
            "Propose a change",
            ProposeCall("jira.create_ticket", "MOCK", "Upgrade LangGraph", "1.2.16 is out.", None),
        ),
    ]


def test_the_options_answer_the_editors_lists_only_with_the_key():
    client = TestClient(app_with(env=NODE_KEY_ENV))
    path = "/internal/v1/n8n/options?kind=places&action=jira.create_ticket"
    assert client.get(path).status_code == 401
    answered = client.get(path, headers=NODE_KEY)
    assert answered.json() == {"options": [{"id": "MOCK", "name": "MOCK"}]}
    assert client.get("/internal/v1/n8n/options?kind=secrets", headers=NODE_KEY).status_code == 422


def test_a_write_answers_how_many_of_its_changes_are_made_and_each_one():
    """Make the approved changes fails with "2 of 3 made" when made is less than of."""
    calls = FakeNodeCalls(TWO_OF_THREE)
    response = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls)).post(
        "/internal/v1/n8n/calls/write", headers=NODE_KEY, json=WRITE
    )
    assert response.json() == {
        "made": 2,
        "of": 3,
        "results": [
            {
                "change": "Create Jira ticket in MOCK: A",
                "status": "made",
                "reference": "MOCK-1",
                "url": "/jira/MOCK-1",
                "made_in": None,
                "detail": None,
            },
            {
                "change": "Create Jira ticket in MOCK: B",
                "status": "already_made",
                "reference": "MOCK-0",
                "url": None,
                "made_in": "run_0",
                "detail": "Already made in run run_0.",
            },
            {
                "change": "Create Jira ticket in MOCK: C",
                "status": "not_made",
                "reference": None,
                "url": None,
                "made_in": None,
                "detail": "Jira is down",
            },
        ],
        "test": False,
    }
    assert calls.calls == [
        NodeCall(N8nExecutionId("101"), "Make the approved changes", WriteCall())
    ]


def test_a_test_run_s_first_write_answers_that_the_test_passed_and_what_it_would_make():
    """DG7, as spike DG-S2 designed it: Make the approved changes ends the test there, passed."""
    calls = FakeNodeCalls(WouldMake(2))
    response = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls)).post(
        "/internal/v1/n8n/calls/write", headers=NODE_KEY, json=WRITE
    )
    assert (response.status_code, response.json()) == (
        200,
        {"made": 0, "of": 2, "results": [], "test": True},
    )


def test_a_replayed_answer_says_so():
    calls = FakeNodeCalls(Answer((), replayed=True))
    client = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls))
    answer = client.post("/internal/v1/n8n/calls/read", headers=NODE_KEY, json=READ).json()
    assert answer == {"items": [], "replayed": True, "cut_off": False}


def test_an_ask_answers_the_request_the_execution_waits_for():
    calls = FakeNodeCalls(WAITING)
    response = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls)).post(
        "/internal/v1/n8n/calls/ask", headers=NODE_KEY, json=ASK
    )
    assert response.json() == {"status": "waiting", "request_id": "apr_01"}
    [call] = calls.calls
    assert call.work == AskCall(ASK["resume_url"])


@pytest.mark.parametrize(
    "resume_url",
    [
        "https://evil.example/webhook-waiting/102?signature=sig-7f3a",
        "http://n8n:5678/webhook-waiting/101?signature=sig-7f3a" + "x" * 2048,
    ],
    ids=["another-execution", "too-long"],
)
def test_a_refused_resume_address_is_never_echoed(resume_url: str):
    """n8n shows a refusal in the execution's error, which anyone who holds the workflow reads."""
    calls = FakeNodeCalls(WAITING)
    response = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls)).post(
        "/internal/v1/n8n/calls/ask", headers=NODE_KEY, json={**ASK, "resume_url": resume_url}
    )
    assert response.status_code == 422
    for part in ("sig-7f3a", "signature", "evil.example", "n8n:5678", "webhook-waiting"):
        assert part not in response.text
    assert calls.calls == []


def test_the_options_are_asked_for_the_workflow_the_editor_has_open():
    calls = FakeNodeCalls()
    client = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls))
    path = "/internal/v1/n8n/options?kind=agents&workflow=wf_watch"
    assert client.get(path, headers=NODE_KEY).status_code == 200
    assert calls.asked == [("agents", {"workflow": "wf_watch"})]


def test_record_the_run_hands_on_only_its_call_and_says_whether_the_run_goes_on():
    calls = FakeNodeCalls(Recorded(False))
    client = TestClient(app_with(env=NODE_KEY_ENV, node_calls=calls))
    response = client.post("/internal/v1/n8n/calls/record", headers=NODE_KEY, json=RECORD)
    assert response.json() == {"goes_on": False}
    assert calls.calls == [NodeCall(N8nExecutionId("101"), "Record the run", RecordCall())]
