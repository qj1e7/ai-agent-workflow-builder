import gc
import os
import re
import subprocess
import sys
import weakref

import pytest

from platform_api.app import create_app
from platform_api.bootstrap import record_status
from platform_api.db import Database
from platform_api.orchestration.approvals import Refusal
from platform_api.orchestration.service import DecisionRefused, RetryLater
from platform_api.readiness import readiness_of
from tests.conftest import PostgresUrls
from tests.support import LOCAL_ENV as LOCAL
from tests.support import TestClient

ROUTES = {
    ("GET", "/healthz"),
    ("GET", "/healthz/ready"),
    ("GET", "/api/v1/dev/users"),
    ("GET", "/api/v1/me"),
    ("GET", "/api/v1/home"),
    ("GET", "/api/v1/home/needs"),
    ("POST", "/api/v1/home/unanswered/{approval_id}/put-away"),
    ("POST", "/api/v1/home/settings-news/{change_id}/put-away"),
    ("GET", "/api/v1/home/waiting-on-others"),
    ("GET", "/api/v1/home/following-up"),
    ("GET", "/api/v1/templates"),
    ("POST", "/api/v1/use-cases"),
    ("GET", "/api/v1/use-cases"),
    ("POST", "/api/v1/use-cases/suggest"),
    ("GET", "/api/v1/use-cases/{use_case_id}"),
    ("POST", "/api/v1/use-cases/{use_case_id}/runs"),
    ("GET", "/api/v1/use-cases/{use_case_id}/simulation"),
    ("POST", "/api/v1/use-cases/{use_case_id}/simulation"),
    ("POST", "/api/v1/use-cases/{use_case_id}/pause"),
    ("POST", "/api/v1/use-cases/{use_case_id}/resume"),
    ("POST", "/api/v1/use-cases/{use_case_id}/turn-on"),
    ("GET", "/api/v1/use-cases/{use_case_id}/deploy"),
    ("POST", "/api/v1/use-cases/{use_case_id}/deploy"),
    ("GET", "/api/v1/use-cases/{use_case_id}/deploy-again"),
    ("POST", "/api/v1/use-cases/{use_case_id}/deploy-again"),
    ("POST", "/api/v1/use-cases/{use_case_id}/put-back"),
    ("PUT", "/api/v1/use-cases/{use_case_id}/schedule"),
    ("GET", "/api/v1/use-cases/{use_case_id}/versions"),
    ("POST", "/api/v1/use-cases/{use_case_id}/versions/{version}/undo"),
    ("POST", "/api/v1/use-cases/{use_case_id}/versions/{version}/rollback"),
    ("POST", "/api/v1/use-cases/{use_case_id}/versions/{version}/change"),
    ("POST", "/api/v1/use-cases/{use_case_id}/repository-renames"),
    ("POST", "/api/v1/drafted-workflows"),
    ("GET", "/api/v1/drafted-workflows"),
    ("POST", "/api/v1/drafted-workflows/in-sandbox"),
    ("GET", "/api/v1/drafted-workflows/{drafted_id}"),
    ("GET", "/api/v1/drafted-workflows/{drafted_id}/progress"),
    ("POST", "/api/v1/drafted-workflows/{drafted_id}/changes"),
    ("POST", "/api/v1/drafted-workflows/{drafted_id}/deploy"),
    ("POST", "/api/v1/drafted-workflows/{drafted_id}/answers"),
    ("POST", "/api/v1/drafted-workflows/{drafted_id}/n8n"),
    ("POST", "/api/v1/drafted-workflows/{drafted_id}/n8n/done"),
    ("POST", "/api/v1/drafted-workflows/{drafted_id}/n8n/stop"),
    ("POST", "/api/v1/drafted-workflows/{drafted_id}/discard"),
    ("POST", "/api/v1/drafted-workflows/{drafted_id}/simulation"),
    ("GET", "/api/v1/deploy-approvals/{approval_id}"),
    ("POST", "/api/v1/deploy-approvals/{approval_id}/decisions"),
    ("POST", "/api/v1/n8n/sweep"),
    ("GET", "/api/v1/use-cases/{use_case_id}/n8n"),
    ("GET", "/api/v1/runs/{run_id}/n8n"),
    ("GET", "/api/v1/runs/{run_id}/blocks"),
    ("GET", "/api/v1/me/n8n"),
    ("PUT", "/api/v1/people/{person_id}/n8n-access"),
    ("DELETE", "/api/v1/use-cases/{use_case_id}"),
    ("POST", "/api/v1/use-cases/{use_case_id}/restore"),
    ("PUT", "/api/v1/drafts/{draft_id}"),
    ("GET", "/api/v1/drafts"),
    ("DELETE", "/api/v1/drafts/{draft_id}"),
    ("GET", "/api/v1/tools"),
    ("GET", "/api/v1/agent-cards"),
    ("POST", "/api/v1/agent-cards"),
    ("POST", "/api/v1/agent-cards/check"),
    ("GET", "/api/v1/agent-cards/{card_id}"),
    ("PUT", "/api/v1/agent-cards/{card_id}"),
    ("POST", "/api/v1/builder/plan"),
    ("POST", "/api/v1/planner/answer"),
    ("POST", "/api/v1/planner/check-part"),
    ("POST", "/api/v1/planner/drafts"),
    ("GET", "/api/v1/capabilities"),
    ("POST", "/api/v1/agent-use-cases"),
    ("GET", "/api/v1/watchlist"),
    ("POST", "/api/v1/watchlist/find"),
    ("POST", "/api/v1/watchlist/software"),
    ("PUT", "/api/v1/watchlist/schedule"),
    ("DELETE", "/api/v1/watchlist/schedule"),
    ("POST", "/api/v1/team-requests"),
    ("GET", "/api/v1/team-requests"),
    ("GET", "/api/v1/team-requests/{request_id}"),
    ("POST", "/api/v1/team-requests/{request_id}/replies"),
    ("POST", "/api/v1/team-requests/{request_id}/seen"),
    ("DELETE", "/api/v1/watchlist/software/{software_id}"),
    ("POST", "/api/v1/watchlist/software/{software_id}/restore"),
    ("POST", "/api/v1/watchlist/software/{software_id}/address"),
    ("POST", "/api/v1/watchlist/software/{software_id}/address/undo"),
    ("GET", "/api/v1/runs"),
    ("GET", "/api/v1/runs/{run_id}"),
    ("GET", "/api/v1/runs/{run_id}/jira-status"),
    ("POST", "/api/v1/runs/{run_id}/retry"),
    ("GET", "/api/v1/runs/{run_id}/events"),
    ("GET", "/api/v1/runs/{run_id}/troubleshoot"),
    ("GET", "/api/v1/runs/{run_id}/what-changed"),
    ("GET", "/api/v1/approvals/{approval_id}"),
    ("POST", "/api/v1/approvals/{approval_id}/decisions"),
    ("POST", "/api/v1/approvals/{approval_id}/questions"),
    ("POST", "/api/v1/approvals/{approval_id}/questions/{question_id}/answer"),
    ("GET", "/api/v1/decisions"),
    ("GET", "/api/v1/teams-stub/messages"),
    ("GET", "/api/v1/mock-jira/tickets"),
    ("POST", "/api/v1/mock-jira/tickets/{key}/done"),
    ("POST", "/internal/v1/runs/{run_id}/steps/{step}"),
    ("POST", "/internal/v1/runs/{run_id}/agent-events"),
    ("POST", "/internal/v1/runs/{run_id}/fixes/{fix_id}/events"),
    ("POST", "/internal/v1/runs/{run_id}/fixes/{fix_id}/scenarios"),
    ("POST", "/internal/v1/runs/{run_id}/fixes/{fix_id}/simulations"),
    ("POST", "/internal/v1/runs/{run_id}/fixes/{fix_id}/checks"),
    ("POST", "/api/v1/drafted-workflows/{drafted_id}/refinements"),
    ("POST", "/internal/v1/drafted/{drafted_id}/refinements/{fix_id}/events"),
    ("POST", "/internal/v1/drafted/{drafted_id}/refinements/{fix_id}/revisions"),
    ("POST", "/internal/v1/drafted/{drafted_id}/refinements/{fix_id}/scenarios"),
    ("POST", "/internal/v1/drafted/{drafted_id}/refinements/{fix_id}/simulations"),
    ("POST", "/internal/v1/drafted/{drafted_id}/refinements/{fix_id}/checks"),
    ("POST", "/api/v1/changes/{change_id}/refinements"),
    ("POST", "/internal/v1/changes/{change_id}/refinements/{fix_id}/events"),
    ("POST", "/internal/v1/changes/{change_id}/refinements/{fix_id}/revisions"),
    ("POST", "/internal/v1/changes/{change_id}/refinements/{fix_id}/scenarios"),
    ("POST", "/internal/v1/changes/{change_id}/refinements/{fix_id}/simulations"),
    ("POST", "/internal/v1/changes/{change_id}/refinements/{fix_id}/checks"),
    ("POST", "/internal/v1/runs/{run_id}/fixes/{fix_id}/revisions"),
    ("POST", "/internal/v1/runs/{run_id}/fixes/{fix_id}/refusals"),
    ("POST", "/api/v1/runs/{run_id}/fixes"),
    ("GET", "/api/v1/fixes/{fix_id}"),
    ("POST", "/api/v1/fixes/{fix_id}/deploy"),
    ("POST", "/api/v1/fixes/{fix_id}/discard"),
    ("POST", "/api/v1/fixes/{fix_id}/answers"),
    ("GET", "/api/v1/use-cases/{use_case_id}/change"),
    ("POST", "/api/v1/use-cases/{use_case_id}/changes"),
    ("GET", "/api/v1/changes/{change_id}"),
    ("POST", "/api/v1/changes/{change_id}/done"),
    ("POST", "/api/v1/changes/{change_id}/simulation"),
    ("POST", "/api/v1/changes/{change_id}/deploy"),
    ("POST", "/api/v1/changes/{change_id}/discard"),
    ("GET", "/internal/v1/runs/{run_id}/jira/tickets"),
    ("GET", "/internal/v1/runs/{run_id}/jira/tickets/{key}"),
    ("GET", "/internal/v1/runs/{run_id}/github/repos/{owner}/{name}"),
    ("GET", "/internal/v1/runs/{run_id}/github/repos/{owner}/{name}/releases"),
    ("GET", "/internal/v1/runs/{run_id}/confluence/pages/{page}"),
    ("GET", "/internal/v1/n8n/options"),
    ("POST", "/internal/v1/n8n/calls/record"),
    ("POST", "/internal/v1/n8n/calls/read"),
    ("POST", "/internal/v1/n8n/calls/agent"),
    ("POST", "/internal/v1/n8n/calls/propose"),
    ("POST", "/internal/v1/n8n/calls/ask"),
    ("POST", "/internal/v1/n8n/calls/write"),
    ("POST", "/internal/v1/n8n/calls/tell"),
    ("POST", "/internal/v1/n8n/failures"),
    ("GET", "/api/v1/settings/model"),
    ("PUT", "/api/v1/settings/model"),
    ("DELETE", "/api/v1/settings/model"),
    ("POST", "/api/v1/settings/model/connect"),
    ("POST", "/api/v1/settings/model/address-decision"),
    ("GET", "/api/v1/settings/connections"),
    ("POST", "/api/v1/settings/connections/{connection}/check"),
    ("GET", "/api/v1/settings/history"),
    ("GET", "/api/v1/settings/approval"),
    ("PUT", "/api/v1/settings/approval"),
    ("GET", "/api/v1/settings/unanswered"),
    ("PUT", "/api/v1/settings/unanswered/remind-after"),
    ("PUT", "/api/v1/settings/unanswered/backups/{person_id}"),
    ("GET", "/api/v1/settings/approval/records"),
    ("GET", "/api/v1/place-choices/{kind}"),
    ("GET", "/api/v1/settings/team-defaults"),
    ("PUT", "/api/v1/settings/team-defaults/{key}"),
    ("GET", "/api/v1/settings/ai-usage"),
    ("GET", "/api/v1/settings/teams"),
    ("PUT", "/api/v1/settings/teams/{kind}"),
    ("DELETE", "/api/v1/settings/teams/{kind}"),
    ("GET", "/api/v1/settings/systems"),
    ("PUT", "/api/v1/settings/sign-in/{provider}/app"),
    ("POST", "/api/v1/settings/sign-in/{provider}/start"),
    ("POST", "/api/v1/settings/sign-in/{provider}/finish"),
    ("POST", "/api/v1/settings/sign-in/{provider}/move"),
    ("POST", "/api/v1/settings/sign-in/{provider}/cancel"),
    ("GET", "/api/v1/settings/systems/{system}/form"),
    ("PUT", "/api/v1/settings/systems/{system}"),
    ("POST", "/api/v1/settings/systems/{system}/check"),
    ("POST", "/api/v1/settings/systems/{system}/remove"),
    ("GET", "/api/v1/people"),
    ("POST", "/api/v1/people"),
    ("PUT", "/api/v1/people/{person_id}/operator"),
    ("POST", "/api/v1/people/{person_id}/approver"),
    ("DELETE", "/api/v1/people/{person_id}/approver"),
    ("POST", "/api/v1/people/{person_id}/admin"),
    ("DELETE", "/api/v1/people/{person_id}/admin"),
    ("DELETE", "/api/v1/people/{person_id}"),
    ("GET", "/api/v1/confirmations"),
    ("POST", "/api/v1/confirmations/{confirmation_id}/decisions"),
}


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(LOCAL))


def test_openapi_lists_every_route(client: TestClient):
    paths = client.get("/openapi.json").json()["paths"]
    listed = {(method.upper(), path) for path, ops in paths.items() for method in ops}
    assert listed == ROUTES


def test_the_shared_run_workflow_s_old_failure_route_is_gone(client: TestClient):
    """n8n's error workflow reports every failure through /internal/v1/n8n/failures, which reads
    the block and its words from n8n's own record (W9d). Nothing has posted to the old route
    since the run workflow's own Report failure block went (#272), and its words named no block
    a fix or the run's Details could use."""
    body = {"execution_id": "41", "workflow": "run", "last_node": "x", "message": "m"}
    answer = client.post("/internal/v1/workflow-failures", json=body)
    assert answer.status_code == 404


def test_with_practice_systems_off_no_practice_jira_route_is_served():
    real_jira = {"JIRA_BASE_URL": "https://jira.example.com", "JIRA_API_TOKEN": "pat"}
    client = TestClient(create_app({**LOCAL, **real_jira, "PRACTICE_SYSTEMS": "off"}))
    paths = client.get("/openapi.json").json()["paths"]
    assert [path for path in paths if "mock-jira" in path] == []
    assert "/api/v1/teams-stub/messages" in paths
    alice = {"X-Dev-User": "alice"}
    assert client.get("/api/v1/mock-jira/tickets", headers=alice).status_code == 404
    assert client.post("/api/v1/mock-jira/tickets/MOCK-1/done", headers=alice).status_code == 404
    rest = "/practice-jira/rest/api/2/issue/MOCK-1"
    assert client.get(rest, headers={"Authorization": "Bearer x"}).status_code == 404


def test_with_a_real_jira_the_practice_jira_is_not_served_even_with_practice_systems_on():
    real_jira = {"JIRA_BASE_URL": "https://jira.example.com", "JIRA_API_TOKEN": "pat"}
    client = TestClient(create_app({**LOCAL, **real_jira}))
    alice = {"X-Dev-User": "alice"}
    assert client.get("/api/v1/mock-jira/tickets", headers=alice).status_code == 404
    assert client.get("/practice-jira/browse/MOCK-1").status_code == 404
    assert "/api/v1/teams-stub/messages" in client.get("/openapi.json").json()["paths"]


@pytest.mark.parametrize(
    ("path", "headers", "status"),
    [
        ("/healthz", {}, 200),
        ("/api/v1/dev/users", {}, 200),
        ("/api/v1/runs", {}, 401),
        ("/no/such/route", {}, 404),
        ("/openapi.json", {}, 200),
    ],
)
def test_every_response_forbids_content_sniffing(
    client: TestClient, path: str, headers: dict[str, str], status: int
):
    response = client.get(path, headers=headers)
    assert response.status_code == status
    assert response.headers["x-content-type-options"] == "nosniff"


N8N_ROUTES = {(method, path) for method, path in ROUTES if path.startswith("/internal/v1/n8n/")}


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


@pytest.fixture(scope="module")
def door() -> TestClient:
    return TestClient(
        create_app({**LOCAL, "WAB_API_URL": "http://blocks-api:8001"}),
        base_url="http://blocks-api:8001",
    )


@pytest.mark.parametrize(("method", "path"), sorted(ROUTES - N8N_ROUTES))
@pytest.mark.parametrize("host", ["blocks-api:8001", "platform-api:8000"])
def test_n8n_s_door_answers_no_route_but_our_blocks(
    door: TestClient, method: str, path: str, host: str
):
    answer = door.request(method, concrete(path), headers={"Host": host, "X-Dev-User": "bob"})
    assert answer.status_code == 404
    assert answer.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(("method", "path"), sorted(N8N_ROUTES))
def test_n8n_s_door_answers_our_blocks_routes(door: TestClient, method: str, path: str):
    assert door.request(method, concrete(path)).status_code == 401


def test_with_a_door_everyone_else_still_reaches_every_route(door: TestClient):
    everyone = TestClient(door.app, base_url="http://platform-api:8000")
    assert everyone.get("/healthz").status_code == 200
    assert everyone.get("/api/v1/me", headers={"X-Dev-User": "bob"}).status_code == 200


def test_a_trailing_slash_is_not_found_and_never_redirects(client: TestClient):
    response = client.get("/api/v1/runs/", headers={"X-Dev-User": "alice"}, follow_redirects=False)
    assert response.status_code == 404
    assert "location" not in response.headers


def test_healthz(client: TestClient):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_an_app_that_is_let_go_is_freed():
    """FastAPI caches every endpoint function it has seen. An endpoint that held the app would
    keep each test's app alive, and the full garbage collections, slower as the heap grows, came
    to stall the event loop for more than five seconds mid-suite."""
    client = TestClient(create_app(LOCAL))
    assert client.get("/healthz").status_code == 200
    app = weakref.ref(client.app)
    client.close()
    del client
    gc.collect()
    assert app() is None


def test_events_route_documents_both_content_types(client: TestClient):
    op = client.get("/openapi.json").json()["paths"]["/api/v1/runs/{run_id}/events"]["get"]
    assert set(op["responses"]["200"]["content"]) == {"application/json", "text/event-stream"}
    assert {p["name"] for p in op["parameters"]} >= {"after", "Last-Event-ID"}


def test_step_route_refuses_a_bad_step_name():
    app = create_app(LOCAL)
    app.state.orchestrator = None
    client = TestClient(app)
    r = client.post(
        "/internal/v1/runs/run_01JD1Z7K9Q3M5N8P2R4T6V8W0X/steps/delete_everything",
        headers={"X-Step-Key": LOCAL["STEP_KEY"], "X-N8N-Execution": "1"},
    )
    assert r.status_code == 422


@pytest.mark.anyio
async def test_readiness_names_a_copier_that_is_not_listening(db: Database):
    readiness = await readiness_of(db, True, copying=False)
    assert [(c.name, c.ok) for c in readiness.checks][:2] == [
        ("activity_log", True),
        ("activity_copy", False),
    ]
    assert readiness.ready is False


@pytest.mark.anyio
async def test_readiness_says_the_copy_is_behind_and_stays_ready(
    db: Database, postgres: PostgresUrls
):
    record_status(postgres.owner, ready=True, detail="all workflows loaded", workflows=[])

    readiness = await readiness_of(db, True, copying=True, copy_behind=True)

    copy = readiness.checks[1]
    assert (copy.name, copy.ok, readiness.ready) == ("activity_copy", True, True)
    assert copy.detail == (
        "listening for events to copy to Cosmos DB, but the copy is behind and retrying"
    )


@pytest.mark.anyio
async def test_readiness_is_not_ready_before_bootstrap(db: Database):
    readiness = await readiness_of(db, True)
    assert readiness.ready is False
    assert [(c.name, c.ok) for c in readiness.checks] == [
        ("activity_log", True),
        ("workflows", False),
        ("self_test", False),
        ("key_sweep", False),
    ]


class RefusingOrchestrator:
    async def decide(self, *args: object) -> DecisionRefused:
        return DecisionRefused(Refusal.OWN_WORK)

    async def on_step(self, *args: object) -> None:
        raise RetryLater("n8n is still starting")


@pytest.fixture
def refusing_client() -> TestClient:
    app = create_app(LOCAL)
    app.state.orchestrator = RefusingOrchestrator()
    return TestClient(app)


def test_a_refused_decision_answers_the_documented_refusal_body(refusing_client: TestClient):
    r = refusing_client.post(
        "/api/v1/approvals/apr_1/decisions",
        headers={"X-Dev-User": "alice"},
        json={"step": 0, "verdict": "approve", "digest": "sha256:" + "0" * 64},
    )
    assert r.status_code == 403
    assert r.json() == {
        "refusal": "own_work",
        "message": "This run is your own work, so another Approver must decide.",
    }


# The shape new_id("run") makes: run_ and 26 characters of Crockford's base 32.
A_RUN_ID = "run_01JD1Z7K9Q3M5N8P2R4T6V8W0X"


def test_a_step_told_to_retry_answers_the_documented_retry_body(refusing_client: TestClient):
    r = refusing_client.post(
        f"/internal/v1/runs/{A_RUN_ID}/steps/run_agents",
        headers={"X-Step-Key": LOCAL["STEP_KEY"], "X-N8N-Execution": "1"},
    )
    assert r.status_code == 503
    assert r.json() == {"detail": "n8n is still starting", "retryable": True}


@pytest.mark.parametrize(
    "run_id",
    [
        "run_1",
        A_RUN_ID[:-1],
        A_RUN_ID + "X",
        A_RUN_ID.lower(),
        A_RUN_ID[:-1] + "O",
        "apr_" + A_RUN_ID.removeprefix("run_"),
        "run_01JD1Z7K9Q3M5N8P2R4T6V8W0X#",
    ],
)
def test_step_route_refuses_a_run_id_that_is_not_one(refusing_client: TestClient, run_id: str):
    """n8n's run workflow takes run_id from a webhook that anyone may call while the editor is
    open (ADR 0034). The step key is real, so the route checks the id's shape before the
    orchestrator sees it. The refusing orchestrator would answer 503."""
    r = refusing_client.post(
        f"/internal/v1/runs/{run_id.replace('#', '%23')}/steps/run_agents",
        headers={"X-Step-Key": LOCAL["STEP_KEY"], "X-N8N-Execution": "1"},
    )
    assert r.status_code == 422
    assert r.json() == {"detail": "Not a run id"}


def test_a_bad_step_key_is_refused_before_the_run_id_is_looked_at(refusing_client: TestClient):
    r = refusing_client.post(
        "/internal/v1/runs/run_1/steps/run_agents",
        headers={"X-Step-Key": "wrong", "X-N8N-Execution": "1"},
    )
    assert r.status_code == 401


# The image's command, `python -m platform_api.serve`, makes this Config: uvicorn sets up its own
# loggers, then builds the app. The script then logs as the moves to n8n do.
UNDER_UVICORN = """
import logging

import uvicorn

from platform_api.app import create_app

uvicorn.Config("platform_api.app:create_app", factory=True).load()
create_app()

moves = logging.getLogger("platform_api.builder.moves")
moves.info("%s moves to n8n once run %s ends", "uc_waiting", "run_1")
moves.info("%s runs as n8n workflow %s from version %d", "uc_moved", "wf1", 2)
logging.getLogger("uvicorn.error").info("uvicorn's own line")
logging.getLogger("uvicorn.access").info(
    '%s - "%s %s HTTP/%s" %d', "127.0.0.1:5000", "POST", "/internal/v1/n8n/failures", "1.1", 202
)
"""
STAMP = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} "
# CI points COSMOS_ENDPOINT at the emulator for the Cosmos DB tests, with no COSMOS_KEY.
WITHOUT_COSMOS = {name: v for name, v in os.environ.items() if not name.startswith("COSMOS_")}


def test_the_app_under_uvicorn_logs_each_line_once():
    done = subprocess.run(
        [sys.executable, "-c", UNDER_UVICORN],
        env={**WITHOUT_COSMOS, **LOCAL},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr

    errors = done.stderr.splitlines()
    moves = [
        re.sub(f"^{STAMP}", "", line)
        for line in errors
        if "n8n workflow" in line or "moves" in line
    ]
    logger = "platform_api.builder.moves"
    assert moves == [
        f"INFO {logger}: uc_waiting moves to n8n once run run_1 ends",
        f"INFO {logger}: uc_moved runs as n8n workflow wf1 from version 2",
    ]
    assert errors.count("INFO:     uvicorn's own line") == 1
    access = 'INFO:     127.0.0.1:5000 - "POST /internal/v1/n8n/failures HTTP/1.1" 202 Accepted'
    assert done.stdout.splitlines().count(access) == 1
    assert access not in done.stderr
