"""n8n access per person and the In n8n views (ENGINE-PLAN 2.9, E7, E8), on a fake n8n: only an
Operator who is no Approver holds the flag, the In n8n views are for people who do, and the Planner
says nobody opens a workflow in the platform's n8n any more (ADR 0058, decision 5)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, cast

import httpx
import pytest
from psycopg.types.json import Jsonb

from platform_api.bootstrap import LoadedWorkflow, record_status
from platform_api.builder import Builder
from platform_api.builder.n8n_view import InN8nViews
from platform_api.builder.planner import NOT_IN_N8N, AnswerIn, PlannerFront
from platform_api.orchestration import NO_ACCESS
from platform_api.orchestration.n8n import N8nExecutions
from platform_api.orchestration.n8n_run_view import RunsInN8n
from platform_api.orchestration.sandbox_staff import APPROVERS_NO_ACCESS
from platform_api.orchestration.workflow_check import ERROR_WORKFLOW as ERROR_WORKFLOW_NAME
from platform_api.shared import Principal, Role, UserId
from tests.conftest import PostgresUrls
from tests.fake_n8n import OWNER_ID, FakeN8n
from tests.support import NOW
from tests.test_builder_lifecycle import Lab, ModelConnected
from tests.test_n8n_api import api_for
from tests.test_n8n_builder import ERROR_WORKFLOW, WRITES, N8nLab, lab
from tests.test_n8n_lifecycle import Workflows, made

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

PLATFORM_PROJECT = "proj-platform"
CAROL = UserId("carol")


@dataclass
class InN8n:
    own: N8nLab
    postgres: PostgresUrls

    @property
    def n8n(self) -> FakeN8n:
        return self.own.n8n

    @property
    def lab(self) -> Lab:
        return self.own.lab

    async def call(self, user: str, method: str, path: str, body: Any = None) -> httpx.Response:
        return await self.lab.call(user, method, path, body)

    async def give(self, person: str, on: bool = True, by: str = "alice") -> httpx.Response:
        path = f"/api/v1/people/{person}/n8n-access"
        return await self.call(by, "PUT", path, {"n8n_access": on})

    def bootstrapped(self, ready: bool, project: str | None = PLATFORM_PROJECT) -> None:
        loaded = LoadedWorkflow(ERROR_WORKFLOW_NAME, ERROR_WORKFLOW, True, "sha", project)
        record_status(self.postgres.owner, ready=ready, detail="d", workflows=[loaded])

    async def operator(self, name: str) -> str:
        body = {"email": f"{name}@example.test", "display": name.title(), "operator": True}
        added = await self.call("alice", "POST", "/api/v1/people", body)
        assert added.status_code == 201, added.text
        return str(added.json()["id"])


@pytest.fixture
async def s(lab: Lab, postgres: PostgresUrls) -> AsyncIterator[InN8n]:
    n8n = FakeN8n()
    n8n.projects.append(
        {"id": PLATFORM_PROJECT, "type": "personal", "name": "Platform", "creatorId": OWNER_ID}
    )
    workflows = Workflows(n8n, lab.h.db)
    lab.builder = Builder(
        lab.h.db,
        lab.h.orchestrator,
        lab.app.state.watchlist,
        "https://portal.example",
        ModelConnected(),
        n8n=workflows,
        writes=WRITES,
    )
    lab.app.state.builder = lab.builder
    runs = RunsInN8n(lab.h.db, N8nExecutions(api_for(n8n)))
    lab.app.state.in_n8n = InN8nViews(lab.h.db, lab.app.state.people, runs)
    in_n8n = InN8n(N8nLab(lab, n8n), postgres)
    in_n8n.bootstrapped(ready=True)
    yield in_n8n


async def in_the_platforms_project(s: InN8n) -> tuple[str, str]:
    """A workflow that is on, in the platform's project."""
    use_case_id, workflow_id = await made(s.own, on=True)
    s.n8n.workflows[workflow_id]["shared"] = [
        {"projectId": PLATFORM_PROJECT, "role": "workflow:owner"}
    ]
    return use_case_id, workflow_id


async def test_only_an_operator_who_is_no_approver_may_hold_n8n_access(s: InN8n):
    given = await s.give("carol")
    assert given.status_code == 200, given.text
    assert (given.json()["n8n_access"], given.json()["n8n_account"]) == (True, "none")
    for approver in ("bob", "alice"):
        refused = await s.give(approver)
        assert refused.status_code == 409
        assert refused.json()["refusal"] == "n8n_operators_only"
    assert (await s.give("carol", by="bob")).status_code == 403, "only an Operator gives it"


async def test_the_in_n8n_views_are_for_people_with_n8n_access(s: InN8n):
    assert (await s.give("carol")).status_code == 200
    use_case_id, workflow_id = await in_the_platforms_project(s)
    assert (await s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/n8n")).status_code == (
        403
    )
    view = (await s.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}/n8n")).json()
    document = s.n8n.workflows[workflow_id]
    assert [n["name"] for n in view["nodes"]] == [n["name"] for n in document["nodes"]]
    assert {(e["source"], e["target"]) for e in view["edges"]} == {
        (source, target["node"])
        for source, outputs in document["connections"].items()
        for targets in outputs["main"]
        for target in targets or []
    }
    kinds = {n["name"]: n["kind"] for n in view["nodes"]}
    assert kinds["Ask an Approver"] == "ask"
    assert (view["workflow_id"], view["version"]) == (workflow_id, 1)
    assert (view["published_by"], view["published_by_name"]) == ("alice", "Alice")
    versions = (await s.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}/versions")).json()
    assert view["published_at"] == versions["versions"][0]["at"], "the versions list's time"


async def test_a_draft_names_who_made_it_since_nobody_published_it_yet(s: InN8n):
    """W16h A5: a draft in n8n read "saved as a draft by someone we don't know"."""
    assert (await s.give("carol")).status_code == 200
    use_case_id, workflow_id = await made(s.own)
    s.n8n.workflows[workflow_id]["shared"] = [
        {"projectId": PLATFORM_PROJECT, "role": "workflow:owner"}
    ]
    row = await s.own.row(
        "SELECT owner FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert row is not None
    view = (await s.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}/n8n")).json()
    assert (view["published_by"], view["published_by_name"]) == (row["owner"], "Alice")


async def test_a_run_in_n8n_has_each_block_s_state_from_its_calls_then_n8n_s_record(s: InN8n):
    assert (await s.give("carol")).status_code == 200
    use_case_id, workflow_id = await in_the_platforms_project(s)
    version_id = s.n8n.workflows[workflow_id]["activeVersionId"]
    async with s.lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "INSERT INTO orchestration.runs (run_id, use_case_id, idempotency_key, spec,"
            " started_by, started_at, updated_at, state, state_data)"
            " VALUES ('run_n8n', %s, 'k', '{}', 'carol', %s, %s, 'AwaitingApproval', '{}')",
            (use_case_id, NOW, NOW),
        )
        await uow.conn.execute(
            "INSERT INTO orchestration.executions (execution_id, run_id, n8n_workflow_id, mode,"
            " version_id, linked_at) VALUES ('901', 'run_n8n', %s, 'webhook', %s, %s)",
            (workflow_id, version_id, NOW),
        )
        for node, kind in (("Version checker", "agent"), ("Ask an Approver", "ask")):
            await uow.conn.execute(
                "INSERT INTO orchestration.node_calls (execution_id, node_name, run_id, kind,"
                " content_hash, attempts, outcome, call_id, claimed_at, answer, answered_at)"
                " VALUES ('901', %s, 'run_n8n', %s, 'h', 1, %s, %s, %s, '{}', %s)",
                (node, kind, "answered", f"call-{node}", NOW, NOW),
            )
    waiting = (await s.call("carol", "GET", "/api/v1/runs/run_n8n/n8n")).json()
    assert waiting["states"] == {
        "Version checker": "done",
        "Newer?": "done",
        "Ask an Approver": "waiting",
    }, "the IF never calls the platform, so the yes waiting after it says it ran"
    assert (waiting["from_n8n"], waiting["n8n_version_id"]) == (False, version_id)
    assert "Nothing to change" in [n["name"] for n in waiting["nodes"]]
    blocks = {block["name"]: block for block in waiting["blocks"]}
    assert set(blocks) == {n["name"] for n in waiting["nodes"]} - {"About this workflow"}
    assert {(exit["exit"], exit["to"]) for exit in blocks["Newer?"]["next"]} == {
        ("true", "Ask an Approver"),
        ("false", "Nothing to change"),
    }

    async with s.lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.runs SET state = 'Rejected' WHERE run_id = 'run_n8n'"
        )
    s.n8n.execution("901", "success", workflow_id=workflow_id)
    s.n8n.executions["901"]["data"]["resultData"]["runData"] = {
        "Start from the Portal": [{"executionStatus": "success"}],
        "Version checker": [{"executionStatus": "success"}],
        "Ask an Approver": [{"executionStatus": "error"}],
    }
    ended = (await s.call("carol", "GET", "/api/v1/runs/run_n8n/n8n")).json()
    assert ended["from_n8n"] is True
    assert ended["states"] == {
        "Start from the Portal": "done",
        "Version checker": "done",
        "Ask an Approver": "failed",
    }, "n8n's own record says what ran, so nothing is guessed on top of it"
    assert (await s.call("bob", "GET", "/api/v1/runs/run_n8n/n8n")).status_code == 403
    ran = await s.call("bob", "GET", "/api/v1/runs/run_n8n/blocks")
    assert ran.status_code == 200, "the steps everyone reads say what ran (walk 5, M3-01)"
    said = ran.json()
    assert (said["run_id"], said["states"], said["from_n8n"]) == ("run_n8n", ended["states"], True)
    assert said["blocks"] == ended["blocks"], "the steps are the blocks the In n8n tab draws"
    missing = await s.call("bob", "GET", "/api/v1/runs/run_none/blocks")
    assert missing.status_code == 404


def _releases_to_teams(*after_tell: str) -> dict[str, Any]:
    """A workflow of our blocks, as walk 6's Weekly LangGraph releases to Teams: Read, then Tell,
    then the blocks named, in a line."""
    line = ["Start from the Portal", "Read latest releases", "Post in Teams", *after_tell]
    nodes = [
        {"name": "Start from the Portal", "type": "CUSTOM.wabStartFromPortal", "parameters": {}},
        {
            "name": "Read latest releases",
            "type": "CUSTOM.wabRead",
            "parameters": {"source": "github_releases", "place": "langchain-ai/langgraph"},
        },
        {
            "name": "Post in Teams",
            "type": "CUSTOM.wabTell",
            "parameters": {"what": "result", "where": "channel"},
        },
        *(
            {"name": name, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.5}
            for name in after_tell
        ),
    ]
    connections = {
        a: {"main": [[{"node": b, "type": "main", "index": 0}]]}
        for a, b in zip(line, line[1:], strict=False)
    }
    return {"name": "Releases to Teams", "nodes": nodes, "connections": connections}


async def test_a_run_s_steps_are_the_version_it_ran_not_the_one_in_use(s: InN8n):
    use_case_id, workflow_id = await in_the_platforms_project(s)
    ran_version = s.n8n.workflows[workflow_id]["activeVersionId"]
    async with s.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "DELETE FROM builder.use_case_cards WHERE use_case_id = %s", (use_case_id,)
        )
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = %s"
            " WHERE use_case_id = %s AND version = 1",
            (Jsonb(_releases_to_teams("HTTP Request")), use_case_id),
        )
        await uow.conn.execute(
            "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
            " instruction, params, created_at, n8n_version_id, published_by, published_in,"
            " grade, document)"
            " SELECT use_case_id, 2, template, name, instruction, params, created_at,"
            " 'version-two', published_by, published_in, grade, %s"
            " FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1",
            (Jsonb(_releases_to_teams()), use_case_id),
        )
        await uow.conn.execute(
            "UPDATE builder.use_cases SET current_version = 2 WHERE use_case_id = %s",
            (use_case_id,),
        )
    async with s.lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "INSERT INTO orchestration.runs (run_id, use_case_id, idempotency_key, spec,"
            " started_by, started_at, updated_at, state, state_data)"
            " VALUES ('run_v1', %s, 'k', '{}', 'carol', %s, %s, 'Failed', '{}')",
            (use_case_id, NOW, NOW),
        )
        await uow.conn.execute(
            "INSERT INTO orchestration.executions (execution_id, run_id, n8n_workflow_id, mode,"
            " version_id, linked_at) VALUES ('958', 'run_v1', %s, 'webhook', %s, %s)",
            (workflow_id, ran_version, NOW),
        )
    in_use = (await s.call("bob", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert [step["name"] for step in in_use["plan"]] == ["Read latest releases", "Post in Teams"]

    ran = (await s.call("bob", "GET", "/api/v1/runs/run_v1/blocks")).json()
    assert [step["name"] for step in ran["plan"]] == [
        "Read latest releases",
        "Post in Teams",
        "HTTP Request",
    ], "the run's steps are the version it ran, HTTP Request too (walk 6, S2-04)"
    assert "HTTP Request" in [block["name"] for block in ran["blocks"]]


async def test_the_planner_says_nobody_opens_a_workflow_in_the_platform_s_n8n(s: InN8n):
    use_case_id, _ = await in_the_platforms_project(s)
    unused = cast(Any, None)
    front = PlannerFront(unused, s.lab.builder, unused, unused, unused, unused)
    name = (await s.lab.builder.get_use_case(use_case_id)).name  # type: ignore[union-attr]

    async def asked(person: Principal, text: str) -> Any:
        return await front.answer(AnswerIn(text=text), person)

    bob = Principal(UserId("bob"), frozenset({Role.APPROVER}), "Bob")
    no_access = await asked(bob, f"open {name} in n8n")
    assert (no_access.answer, no_access.said) == ("n8n", APPROVERS_NO_ACCESS)
    dana = Principal(UserId(await s.operator("dana")), frozenset({Role.OPERATOR}), "Dana")
    assert (await asked(dana, f"open {name} in n8n")).said == NO_ACCESS
    carol = Principal(CAROL, frozenset({Role.OPERATOR}), "Carol", n8n_access=True)
    assert (await asked(carol, f"Open {name} in n8n please")).said == NOT_IN_N8N
    assert (await asked(carol, "show me N8N")).said == NOT_IN_N8N
