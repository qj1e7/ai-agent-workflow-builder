"""The five safety properties of the deploy gate build (DEPLOY-GATE-PLAN.md, "Hold the safety
properties after every unit"), on the real stack, in today's form. platform-api's
tests/invariants/ holds the same five as unit tests, with what each property means today.

P2 needs the sandbox n8n, which only a stack linked to the simulation has, and which nothing on
the platform's network can reach. Its test runs there (E2E_SIMULATION=on scripts/e2e.sh), and the
isolation check that scripts/e2e.sh runs right after it lists the sandbox n8n's keys."""

import os
import time
from typing import Any

import httpx
import pytest
from harness import N8N_OWNER, WAIT_SECONDS, Api, Json, approval_requested, bob_decides, fail
from test_drafted_workflow import ANY_APPROVER, APPROVERS, SETTLED, WORDS, answer, drafted_now

P2_WORDS = WORDS.replace("09:00", "08:00")
"""Not WORDS: the same words from the same Operator within 2 minutes join the draft they started
(SAME_WORDS_WITHIN), and the practice systems test drafts WORDS as Carol right after P2."""

LANGGRAPH = {"GitHub repository": "langchain-ai/langgraph", "Jira project": "MOCK"}
MOCK_SLACK = os.environ.get("MOCK_SLACK_URL", "http://mock-slack:8500")
PEOPLE = {"alice", "bob", "carol"}
NOT_A_PERSON = {"platform", "workflow", "agent", "safety_checker"}
SWEEP_SECONDS = 150
"""The drift check looks every 60 seconds, after a run of the sweep that may itself wait."""


def set_up(api: Api, name: str, *, on: bool) -> Json:
    """Carol sets it up. With `on`, Carol deploys it to live and Bob approves. Without, it stays
    a draft that the platform's n8n doesn't hold (ADR 0061)."""
    body: Json = {
        "name": name,
        "instruction": "Check LangGraph for new releases.",
        "agents": [{"card_id": "crd_version_checker", "values": LANGGRAPH}],
        "schedule": {"day": "every_day", "at": "09:00"},
    }
    made: Json = api.post("carol", "/api/v1/agent-use-cases", body, expect=(201,)).json()
    if on:
        api.deploy("carol", made["use_case_id"])
        n8n = api.in_n8n(made["use_case_id"])
        made["n8n_workflow_id"] = n8n["workflow_id"]
    return made


def tidy(api: Api, use_case_id: str) -> None:
    api.delete("alice", f"/api/v1/use-cases/{use_case_id}", expect=(200,))


def sent_to_slack() -> list[Json]:
    answer = httpx.get(f"{MOCK_SLACK}/_sent", timeout=10)
    answer.raise_for_status()
    return list(answer.json()["sent"])


def teams_messages(api: Api) -> list[Json]:
    return api.get("alice", "/api/v1/teams-stub/messages")["messages"]


def published_without_the_yes(workflow_id: str) -> None:
    """Someone deletes Ask an Approver in n8n's editor, joins the check to the write and
    publishes, as the platform's own n8n API lets its owner do."""
    held = N8N_OWNER.call("GET", f"/workflows/{workflow_id}")
    [ask] = [node for node in held["nodes"] if node["type"] == "CUSTOM.wabAskForYes"]
    [write] = [node for node in held["nodes"] if node["type"] == "CUSTOM.wabMakeApprovedChanges"]
    connections: dict[str, Any] = {
        source: links for source, links in held["connections"].items() if source != ask["name"]
    }
    for links in connections.values():
        for targets in links.get("main", []):
            for target in targets:
                if target["node"] == ask["name"]:
                    target["node"] = write["name"]
    nodes = [node for node in held["nodes"] if node["name"] != ask["name"]]
    body = {"nodes": nodes, "connections": connections, "versionId": held["versionId"]}
    draft = N8N_OWNER.call("PATCH", f"/workflows/{workflow_id}", body)
    activate = {"versionId": draft["versionId"], "expectedChecksum": draft["checksum"]}
    N8N_OWNER.call("POST", f"/workflows/{workflow_id}/activate", activate)


def test_p1_only_a_deployed_version_runs_live(api: Api, mock_model: None):
    created = set_up(api, "e2e invariants P1", on=True)
    use_case_id, workflow_id = created["use_case_id"], created["n8n_workflow_id"]
    published_without_the_yes(workflow_id)
    api.poll(
        "n8n to publish the version nobody deployed",
        lambda: (
            N8N_OWNER.call("GET", f"/workflows/{workflow_id}/publication-status")["status"]
            == "published"
        ),
    )
    tickets = len(api.tickets())

    run_id, _ = api.start_run("carol", use_case_id)
    stopped = api.wait_for_state("carol", run_id, {"failed", "succeeded"})

    assert (stopped["state"], stopped["reason"]) == ("failed", "SafetyDenied"), stopped
    assert len(api.tickets()) == tickets, "the run wrote nothing"
    deadline = time.monotonic() + SWEEP_SECONDS
    view: Json = {}
    while time.monotonic() < deadline:
        view = api.get("alice", f"/api/v1/use-cases/{use_case_id}")
        if view["state"] == "changed_outside":
            break
        time.sleep(2)
    else:
        fail(f"the drift check left it {view.get('state')!r} for {SWEEP_SECONDS}s")
    assert N8N_OWNER.call("GET", f"/workflows/{workflow_id}")["activeVersionId"] is None
    assert len(api.tickets()) == tickets
    tidy(api, use_case_id)


def test_p1_a_settings_change_in_n8n_stops_the_next_run_at_once(api: Api, mock_model: None):
    """n8n runs a change to a workflow's settings alone under the same version id (spike DG-S2),
    so the drift check would see it only at its next look. The first call compares the settings
    the execution runs with against the deploy record's, and stops it there (DG7)."""
    created = set_up(api, "e2e invariants P1 settings", on=True)
    use_case_id, workflow_id = created["use_case_id"], created["n8n_workflow_id"]
    held = N8N_OWNER.call("GET", f"/workflows/{workflow_id}")
    settings = {**held["settings"], "timezone": "America/New_York"}
    N8N_OWNER.call("PATCH", f"/workflows/{workflow_id}", {"settings": settings})
    assert (
        N8N_OWNER.call("GET", f"/workflows/{workflow_id}")["activeVersionId"]
        == (held["activeVersionId"])
    ), "n8n keeps the version id"
    tickets = len(api.tickets())

    run_id, _ = api.start_run("carol", use_case_id)
    stopped = api.wait_for_state("carol", run_id, {"failed", "awaiting_approval", "succeeded"})

    assert (stopped["state"], stopped["reason"]) == ("failed", "SafetyDenied"), stopped
    assert len(api.tickets()) == tickets
    tidy(api, use_case_id)


def test_p1_a_version_save_schedule_carried_runs(api: Api, mock_model: None):
    """Save schedule is a new n8n version, which runs because its carried record names it (DG7)."""
    created = set_up(api, "e2e invariants P1 carried", on=True)
    use_case_id = created["use_case_id"]
    view = api.get("carol", f"/api/v1/use-cases/{use_case_id}")
    body = {"day": "monday", "at": "09:30", "expected_version": view["version"]}
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    api.request("carol", "PUT", path, expect=(200,), json_body=body)

    run_id, _ = api.start_run("carol", use_case_id)
    reached = api.wait_for_state("carol", run_id, {"failed", "awaiting_approval", "succeeded"})

    assert reached["state"] == "awaiting_approval", reached
    tidy(api, use_case_id)


@pytest.mark.skipif(
    os.environ.get("E2E_SIMULATION") != "on",
    reason="P2 needs the sandbox n8n of a stack linked to the simulation: "
    "E2E_SIMULATION=on scripts/e2e.sh",
)
def test_p2_the_sandbox_gets_copies_of_a_draft_and_a_change(api: Api, mock_model: None):
    """The copies are made here. The isolation check that follows on the same stacks lists
    every key the sandbox n8n holds and fails on any that isn't a mock key."""
    started = api.post("carol", "/api/v1/planner/answer", {"text": P2_WORDS}, expect=(200,)).json()
    view = drafted_now(api, started["drafted_id"], SETTLED)
    view = answer(api, "carol", view, APPROVERS, choice=ANY_APPROVER)
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/changes"
    change = {"words": "post at 10:00 instead", "revision": view["revision"]}
    api.post("carol", path, change, expect=(202,))
    view = drafted_now(api, view["drafted_id"], SETTLED)
    # The change's copy is made in the background, after its revision is kept, so the draft can
    # read as settled while the copy is still building. Any other state ends the wait.
    drafted = f"/api/v1/drafted-workflows/{view['drafted_id']}"
    sandbox = api.poll(
        "the sandbox copy of the change",
        lambda: (now := api.get("carol", drafted)["sandbox"])["state"] != "building" and now,
    )
    assert sandbox["state"] == "built", sandbox


def test_p3_every_action_on_a_run_names_who_did_it(api: Api, mock_model: None):
    use_case_id = set_up(api, "e2e invariants P3", on=True)["use_case_id"]
    run_id, _ = api.start_run("carol", use_case_id)
    events = api.stream_until("carol", run_id, {"approval_requested"})
    approval_id = approval_requested(events)["approval_id"]
    approval = api.get("bob", f"/api/v1/approvals/{approval_id}")
    bob_decides(api, approval_id, "approve", approval["digest"])
    api.wait_for_state("carol", run_id, {"succeeded"})

    events = api.events_after("carol", run_id)
    by_kind = {e["kind"]: e for e in events}
    assert by_kind["run_created"]["actor"]["id"] == "carol"
    assert by_kind["approval_decided"]["actor"]["id"] == "bob"
    assert by_kind["write_action_done"]["data"]["approved_by"] == ["bob"]
    for event in events:
        actor = event["actor"]
        named = actor["id"] in PEOPLE if actor["kind"] == "user" else actor["kind"] in NOT_A_PERSON
        assert named, f"{event['kind']} names {actor}"
    tidy(api, use_case_id)


def test_p4_an_approver_never_approves_their_own_deploy(api: Api, mock_model: None):
    started = api.post("alice", "/api/v1/planner/answer", {"text": WORDS}, expect=(200,)).json()
    assert started["answer"] == "draft_started", started
    drafted_id = started["drafted_id"]
    view = drafted_now(api, drafted_id, SETTLED)
    view = answer(api, "alice", view, APPROVERS, choice=ANY_APPROVER)
    revision = {"revision": view["revision"]}
    sent = api.post(
        "alice", f"/api/v1/drafted-workflows/{drafted_id}/deploy", revision, expect=(200,)
    )
    approval_id = sent.json()["approval"]["approval_id"]

    page = api.get("alice", f"/api/v1/deploy-approvals/{approval_id}")
    assert page["you_can_decide"] is False
    decision = {"verdict": "approve", "digest": page["digest"]}
    path = f"/api/v1/deploy-approvals/{approval_id}/decisions"
    refused = api.post("alice", path, decision, expect=(403,)).json()
    assert refused["detail"].startswith("You can’t approve it."), refused
    api.post("bob", path, decision, expect=(201,))

    done = drafted_now(api, drafted_id, ("on", "test_failed", "failed"), seconds=120)
    assert (done["deploy"]["state"], done["deploy"]["approved_by"]) == ("on", "Bob"), done["deploy"]
    tidy(api, done["deploy"]["use_case_id"])


def test_p5_a_test_run_writes_nothing_and_posts_nothing(api: Api, mock_model: None):
    """A Planner layout reaches the platform's n8n only through Deploy to live, whose own test
    run is one more that writes nothing. Counted after the deploy, whose approval card is the
    only post."""
    tickets = len(api.tickets())
    use_case_id = set_up(api, "e2e invariants P5", on=True)["use_case_id"]
    assert len(api.tickets()) == tickets, "the deploy's test run wrote nothing"
    cards, slack = len(teams_messages(api)), len(sent_to_slack())

    test_run = api.post(
        "carol",
        f"/api/v1/use-cases/{use_case_id}/runs",
        {"test": True},
        expect=(201,),
        headers={"Idempotency-Key": f"e2e-p5-{use_case_id}"},
    )
    run_id = test_run.json()["run_id"]
    finished = api.wait_for_state("carol", run_id, {"succeeded", "failed"})

    assert (finished["state"], finished["written"]) == ("succeeded", []), finished
    kinds = [e["kind"] for e in api.events_after("carol", run_id)]
    assert "approval_requested" not in kinds, "nobody was asked"
    time.sleep(min(3, WAIT_SECONDS))
    assert len(api.tickets()) == tickets, "practice Jira is unchanged"
    assert len(teams_messages(api)) == cards, "the Teams stub got nothing"
    assert len(sent_to_slack()) == slack, "mock Slack got nothing"
    tidy(api, use_case_id)


def with_an_unpinned_post(workflow_id: str) -> str:
    """Someone adds n8n's HTTP Request after Read release in n8n's editor, posting to mock Slack,
    and saves the draft with no pinned output for it. Nothing is published."""
    held = N8N_OWNER.call("GET", f"/workflows/{workflow_id}")
    [read] = [node for node in held["nodes"] if node["type"] == "CUSTOM.wabRead"]
    post: Json = {
        "id": "e2e-p5-post",
        "name": "Post the release",
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2,
        "position": [0, 400],
        "parameters": {
            "method": "POST",
            "url": f"{MOCK_SLACK}/api/chat.postMessage",
            "sendBody": True,
            "bodyParameters": {"parameters": [{"name": "text", "value": "e2e P5"}]},
        },
    }
    connections: dict[str, Any] = dict(held["connections"])
    links = connections.setdefault(read["name"], {"main": [[]]})
    links["main"][0] = [*links["main"][0], {"node": post["name"], "type": "main", "index": 0}]
    body = {
        "nodes": [*held["nodes"], post],
        "connections": connections,
        "versionId": held["versionId"],
    }
    N8N_OWNER.call("PATCH", f"/workflows/{workflow_id}", body)
    return str(post["name"])


def test_p5_a_block_added_in_n8n_with_no_pin_never_runs_in_a_test_run(api: Api, mock_model: None):
    """A test run is a run by hand, the only run in which n8n uses pinned output in place of a
    block. One of n8n's blocks with none would run for real, so the test run never starts, and
    the refusal names it: the start's pin check (DG-PIN), or until DG10 the check of the draft
    before it."""
    made = set_up(api, "e2e invariants P5 pins", on=True)
    tickets, slack = len(api.tickets()), len(sent_to_slack())
    added = with_an_unpinned_post(made["n8n_workflow_id"])

    answer = api.post(
        "carol",
        f"/api/v1/use-cases/{made['use_case_id']}/runs",
        {"test": True},
        expect=(201, 409),
        headers={"Idempotency-Key": f"e2e-p5-pins-{made['use_case_id']}"},
    )
    if answer.status_code == 409:
        said = str(answer.json()["detail"])
    else:
        run_id = answer.json()["run_id"]
        finished = api.wait_for_state("carol", run_id, {"succeeded", "failed"})
        assert (finished["state"], finished["retryable"]) == ("failed", False), finished
        said = str(finished["message"])

    assert f"“{added}”" in said, said  # the platform's words quote a block name curly
    time.sleep(min(3, WAIT_SECONDS))
    assert len(sent_to_slack()) == slack, "mock Slack got nothing"
    assert len(api.tickets()) == tickets, "practice Jira is unchanged"
    tidy(api, made["use_case_id"])
