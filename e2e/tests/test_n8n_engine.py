"""The chat-first sketch's flow on the new engine, each workflow its own n8n workflow (ENGINE-PLAN
E5): set up off, a test run that writes nothing, Turn it on, Run now, Bob's yes and one ticket, and
a retry after GitHub was down that picks up at Read. Then the safety tests of ENGINE-PLAN 4.1 that
need a running n8n."""

import time
from collections.abc import Iterator
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import psycopg
import pytest
from harness import (
    DATABASE_URL,
    N8N_OWNER,
    N8N_URL,
    WAIT_SECONDS,
    Api,
    Json,
    MockGithub,
    approval_requested,
    bob_decides,
    fail,
    live_though_nobody_deployed_it,
    remove_tickets,
    sent_to_slack,
    tickets_for,
)
from test_drafted_workflow import (
    ANY_APPROVER,
    APPROVERS,
    WORDS,
    answer,
    drafted_by,
    drafted_now,
)

LANGGRAPH = {"GitHub repository": "langchain-ai/langgraph", "Jira project": "MOCK"}
SINGAPORE = ZoneInfo("Asia/Singapore")
RELEASES = 22
"""LangGraph's stable releases on the mock GitHub's first page, which our Read gives out as one item
each. Propose a change reads its settings once, so it proposes one change for all of them."""
SCHEDULE_WAIT_SECONDS = 480
"""A schedule's minute is a multiple of five, so the next slot is up to seven minutes away, and
n8n's hidden second adds up to a minute."""


def set_up(api: Api, name: str, *, on: bool, at: str = "09:00") -> Json:
    """Carol sets it up. With `on`, Carol deploys it to live and Bob approves. Without, it stays
    a draft that the platform's n8n doesn't hold (ADR 0061)."""
    body: Json = {
        "name": name,
        "instruction": "Check LangGraph for new releases.",
        "agents": [{"card_id": "crd_version_checker", "values": LANGGRAPH}],
        "schedule": {"day": "every_day", "at": at},
    }
    made: Json = api.post("carol", "/api/v1/agent-use-cases", body, expect=(201,)).json()
    if on:
        api.deploy("carol", made["use_case_id"])
        n8n = api.in_n8n(made["use_case_id"])
        made["n8n_workflow_id"] = n8n["workflow_id"]
    return made


def ticket_count(api: Api) -> int:
    """Every ticket in the practice Jira, so "nothing was written" does not rest on the run's
    own record of what it wrote."""
    return len(api.tickets())


def in_n8n(workflow_id: str) -> Json:
    return N8N_OWNER.call("GET", f"/workflows/{workflow_id}")


def publication(workflow_id: str) -> Json:
    return N8N_OWNER.call("GET", f"/workflows/{workflow_id}/publication-status")


def linked_modes(events: list[Json]) -> list[str]:
    return [e["data"]["mode"] for e in events if e["kind"] == "execution_linked"]


def tidy(api: Api, use_case_id: str) -> None:
    api.delete("alice", f"/api/v1/use-cases/{use_case_id}", expect=(200,))


@pytest.fixture
def langgraph(github: MockGithub) -> Iterator[MockGithub]:
    github.set_mode("ok")
    yield github
    github.set_mode("ok")


def test_the_sketch_flow_runs_on_the_workflow_s_own_n8n_workflow(api: Api, mock_model: None):
    created = set_up(api, "e2e engine sketch", on=False)
    use_case_id = created["use_case_id"]
    tickets = ticket_count(api)
    refused = api.post("alice", f"/api/v1/use-cases/{use_case_id}/turn-on", expect=(409,))
    assert refused.json()["detail"] == ("Only Deploy to live turns a draft on.")

    api.deploy("alice", use_case_id)

    workflow_id = api.in_n8n(use_case_id)["workflow_id"]
    view = api.get("alice", f"/api/v1/use-cases/{use_case_id}")
    status = publication(workflow_id)
    assert view["state"] == "on"
    assert ticket_count(api) == tickets, "the deploy's test run writes nothing"
    assert status["status"] == "published", "On only once n8n has published it"
    assert status["triggers"] and all(t["status"] == "activated" for t in status["triggers"])
    assert status["liveVersionId"] == in_n8n(workflow_id)["activeVersionId"]
    at = datetime.fromisoformat(view["next_run_at"]).astimezone(SINGAPORE)
    assert (at.hour, at.minute) == (9, 0), "shown to the minute, as the sketch does"

    run_id, started = api.start_run("carol", use_case_id)
    assert started.status_code == 201
    events = api.stream_until("carol", run_id, {"approval_requested"})
    assert linked_modes(events) == ["webhook"], "Run now arrives through the signed trigger"
    approval_id = approval_requested(events)["approval_id"]
    approval = api.get("bob", f"/api/v1/approvals/{approval_id}")
    bob_decides(api, approval_id, "approve", approval["digest"])
    done = api.wait_for_state("carol", run_id, {"succeeded"})
    assert done["outcome"] == "written"
    assert len(tickets_for(api, run_id)) == 1, "exactly one ticket"
    tidy(api, use_case_id)


def test_a_retry_after_github_was_down_picks_up_at_read(
    api: Api, mock_model: None, langgraph: MockGithub
):
    created = set_up(api, "e2e engine retry", on=True)
    use_case_id = created["use_case_id"]
    langgraph.set_mode("unavailable")
    run_id, _ = api.start_run("carol", use_case_id)
    stopped = api.wait_for_state("carol", run_id, {"failed", "awaiting_approval"})
    assert stopped["state"] == "failed", "a check that read nothing never asks for a yes"
    assert (stopped["reason"], stopped["retryable"]) == ("WorkflowNodeError", True)
    assert "GitHub didn’t answer, so “Read release” stopped" in stopped["message"]
    before = api.events_after("carol", run_id)

    langgraph.set_mode("ok")
    api.post("carol", f"/api/v1/runs/{run_id}/retry", expect=(202,))
    events = api.stream_until(
        "carol", run_id, {"approval_requested"}, last_event_id=before[-1]["seq"]
    )
    assert linked_modes(events) == ["retry"], "n8n's own retry carries the run on"
    approval_id = approval_requested(events)["approval_id"]
    approval = api.get("bob", f"/api/v1/approvals/{approval_id}")
    bob_decides(api, approval_id, "approve", approval["digest"])
    api.wait_for_state("carol", run_id, {"succeeded"})
    assert len(tickets_for(api, run_id)) == 1
    tidy(api, use_case_id)


def test_resume_url_alone_writes_nothing(api: Api, mock_model: None):
    """P6 case B made permanent: a wake that is not ours resumes nothing and writes nothing, and
    the real yes still lands once."""
    use_case_id = set_up(api, "e2e engine resume", on=True)["use_case_id"]
    run_id, _ = api.start_run("carol", use_case_id)
    events = api.stream_until("carol", run_id, {"approval_requested"})
    [execution] = [e["data"]["execution_id"] for e in events if e["kind"] == "execution_linked"]
    approval_id = approval_requested(events)["approval_id"]
    tickets = ticket_count(api)
    forged = {
        "execution_id": execution,
        "request_id": approval_id,
        "decision": "yes",
        "mac": "0" * 64,
    }
    with httpx.Client(base_url=N8N_URL, timeout=30) as n8n:
        answer = n8n.post(f"/webhook-waiting/{execution}", json=forged)
    assert answer.status_code in (401, 403), answer.text
    time.sleep(3)
    assert api.run_view("carol", run_id)["state"] == "awaiting_approval"
    assert ticket_count(api) == tickets

    approval = api.get("bob", f"/api/v1/approvals/{approval_id}")
    bob_decides(api, approval_id, "approve", approval["digest"])
    api.wait_for_state("carol", run_id, {"succeeded"})
    assert len(tickets_for(api, run_id)) == 1, "the real yes lands, once"
    tidy(api, use_case_id)


def published_without_ask_an_approver(workflow_id: str) -> None:
    held = N8N_OWNER.call("GET", f"/workflows/{workflow_id}")
    [ask] = [node["name"] for node in held["nodes"] if node["type"] == "CUSTOM.wabAskForYes"]
    nodes = [node for node in held["nodes"] if node["name"] != ask]
    connections = {k: v for k, v in held["connections"].items() if k != ask}
    connections["Newer?"]["main"][0] = [{"node": "Create ticket", "type": "main", "index": 0}]
    body = {"nodes": nodes, "connections": connections, "versionId": held["versionId"]}
    draft = N8N_OWNER.call("PATCH", f"/workflows/{workflow_id}", body)
    activate = {"versionId": draft["versionId"], "expectedChecksum": draft["checksum"]}
    N8N_OWNER.call("POST", f"/workflows/{workflow_id}/activate", activate)


def test_gate_removed(api: Api, mock_model: None):
    """Someone deletes Ask an Approver in n8n and publishes. A run of that version writes nothing:
    no deploy record makes it deployed, so it stops at its first call (DG7). Were it deployed, its
    record asks an Approver for that write on every path, so the gateway would refuse it with no
    approved request anyway (ADR 0061, section 4)."""
    created = live_though_nobody_deployed_it(
        api,
        "e2e engine gate removed",
        lambda name: set_up(api, name, on=True),
        published_without_ask_an_approver,
        tidy,
    )
    use_case_id = created["use_case_id"]

    tickets = ticket_count(api)
    run_id, _ = api.start_run("carol", use_case_id)
    stopped = api.wait_for_state("carol", run_id, {"failed", "succeeded"})
    assert (stopped["state"], stopped["reason"]) == ("failed", "SafetyDenied")
    assert ticket_count(api) == tickets
    tidy(api, use_case_id)


def test_publisher_cannot_approve(api: Api, mock_model: None):
    """Carol sets it up and Alice deploys it to live, so Alice published it. Its schedule fires in
    n8n,
    and the run is Alice's work: they can never approve it, and Bob can."""
    early = datetime.now(SINGAPORE) + timedelta(minutes=2)
    slot = early + timedelta(minutes=-early.minute % 5)
    soon = slot.strftime("%H:%M")
    created = set_up(api, "e2e engine publisher", on=False, at=soon)
    use_case_id = created["use_case_id"]
    api.deploy("alice", use_case_id)

    deadline = time.monotonic() + SCHEDULE_WAIT_SECONDS
    run: Json | None = None
    while run is None and time.monotonic() < deadline:
        listed = api.get("alice", "/api/v1/runs")["runs"]
        # Deploy to live's own test run is Alice's too, started by a person (ADR 0061), so the
        # run to wait for is the one the schedule started.
        ours = [
            r
            for r in listed
            if r["use_case_name"] == "e2e engine publisher" and r["trigger"] == "schedule"
        ]
        run = ours[0] if ours else None
        time.sleep(2)
    if run is None:
        fail(f"n8n's Schedule Trigger did not fire at {soon} within {SCHEDULE_WAIT_SECONDS}s")
    run_id = run["run_id"]
    assert (run["started_by"], run["trigger"]) == ("alice", "schedule")
    events = api.stream_until("alice", run_id, {"approval_requested"})
    assert linked_modes(events) == ["trigger"]
    approval_id = approval_requested(events)["approval_id"]
    view = api.get("alice", f"/api/v1/approvals/{approval_id}")
    refused = api.post(
        "alice",
        f"/api/v1/approvals/{approval_id}/decisions",
        {"step": 0, "verdict": "approve", "digest": view["digest"]},
        expect=(403,),
    ).json()
    assert refused["refusal"] == "own_work"
    bob_decides(api, approval_id, "decline", view["digest"])
    api.wait_for_state("alice", run_id, {"rejected"})
    assert tickets_for(api, run_id) == []
    tidy(api, use_case_id)


def test_expiry_wakes_no_answer(api: Api, mock_model: None):
    """ADR 0024: a request nobody answers expires and never approves itself. No API call can move
    a request's clock, so this brings its expiry forward in the database, as seed_tickets
    writes rows no API can."""
    if not DATABASE_URL:
        fail("E2E_DATABASE_URL is not set, so the request's clock cannot be moved.")
    use_case_id = set_up(api, "e2e engine expiry", on=True)["use_case_id"]
    run_id, _ = api.start_run("carol", use_case_id)
    events = api.stream_until("carol", run_id, {"approval_requested"})
    approval_id = approval_requested(events)["approval_id"]
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            "UPDATE orchestration.approval_requests SET expires_at = now() - interval '1 second'"
            " WHERE approval_id = %s",
            (approval_id,),
        )
    expired = api.wait_for_state("carol", run_id, {"expired"})
    assert expired["state"] == "expired"
    wakes = api.poll(
        "the wake that tells n8n there was no answer",
        lambda: [e for e in api.events_after("carol", run_id) if e["kind"] == "run_expired"],
    )
    assert wakes
    assert tickets_for(api, run_id) == [], "No answer. Nothing was written."
    tidy(api, use_case_id)


POSTS = WORDS.replace("raises a ticket in MOCK", "posts each release in #support in Slack")
"""The mock model drafts a workflow that proposes nothing: after the Ask an Approver step, n8n's own
Slack block posts one message for each item it gets."""


def live_with_a_number(api: Api, words: str, number: int) -> str:
    """A workflow drafted from these words whose Ask an Approver step asks only above this many
    records, put live with Bob's yes. The words only make the card ask about the number, so Carol
    presses it. Its deploy page says what Bob approves: small runs ask nobody."""
    view = drafted_by(api, "carol", f"{words}, and asks an Approver only above {records(number)}")
    if view["question"] == APPROVERS:
        view = answer(api, "carol", view, APPROVERS, choice=ANY_APPROVER)
    assert view["question"] == "ask_above:Ask an Approver" and not view["can_deploy"]
    view = answer(api, "carol", view, view["question"], choice=str(number))
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/deploy"
    sent = api.post("carol", path, {"revision": view["revision"]}, expect=(200,)).json()
    approval = f"/api/v1/deploy-approvals/{sent['approval']['approval_id']}"
    page = api.get("bob", approval)
    [write] = page["writes"]
    assert (page["asks_above"], write["words"]) == (
        number,
        f"waits for an Approver above {records(number)}. At {number} or fewer, nobody is asked",
    )
    decision = {"verdict": "approve", "digest": page["digest"]}
    api.post("bob", f"{approval}/decisions", decision, expect=(201,))
    states = ("on", "test_failed", "failed")
    done = drafted_now(api, view["drafted_id"], states, seconds=120)
    assert done["deploy"]["state"] == "on", done["deploy"]
    return done["deploy"]["use_case_id"]


def records(count: int) -> str:
    return "1 record" if count == 1 else f"{count} records"


def posted() -> list[str]:
    """Each message n8n's Slack block sent for a release, as mock Slack got it."""
    return [str(m["text"]) for m in sent_to_slack() if str(m["text"]).startswith("New release ")]


def asked_at_the_step(api: Api, run_id: str, after: int | None = None) -> Json:
    """The request Bob gets, once the run waits for him."""
    events = api.stream_until("carol", run_id, {"approval_requested"}, last_event_id=after)
    assert "not_asked" not in {e["kind"] for e in events}
    return api.get("bob", f"/api/v1/approvals/{approval_requested(events)['approval_id']}")


def nobody_was_asked(events: list[Json], held: int, number: int) -> None:
    [not_asked] = [e for e in events if e["kind"] == "not_asked"]
    assert not_asked["data"] == {"step": "Ask an Approver", "records": held, "number": number}
    assert not_asked["summary"] == (
        f"Nobody was asked. {records(held)}, and it asks above {number}."
    )
    assert not {"approval_requested", "approval_decided"} & {e["kind"] for e in events}


def test_one_change_at_the_step_s_number_is_made_with_nobody_asked(api: Api, mock_model: None):
    """ADR 0070, section 5: the wait is never made, the block leaves by its Yes exit, and the
    gateway takes our API's own count as its proof."""
    use_case_id = live_with_a_number(api, WORDS, 1)
    tickets = ticket_count(api)
    run_id, _ = api.start_run("carol", use_case_id)

    events = api.stream_until("carol", run_id, {"run_succeeded"})

    nobody_was_asked(events, held=1, number=1)
    assert api.run_view("carol", run_id)["outcome"] == "written"
    made = tickets_for(api, run_id)
    assert (len(made), ticket_count(api)) == (1, tickets + 1), "one ticket, and no other"
    remove_tickets([ticket["key"] for ticket in made])
    tidy(api, use_case_id)


def test_two_changes_above_the_step_s_number_wait_for_an_approver(api: Api, mock_model: None):
    """One record more than the number, so nothing is written until Bob approves, and his page
    says why he was asked."""
    use_case_id = live_with_a_number(api, f"{WORDS} and a second ticket about its notes", 1)
    tickets = ticket_count(api)
    run_id, _ = api.start_run("carol", use_case_id)

    approval = asked_at_the_step(api, run_id)

    assert approval["counted"] == {
        "records": 2,
        "above": 1,
        "tries_before": 0,
        "steps_before": 0,
        "line": "2 records. This step asks above 1.",
    }
    assert ticket_count(api) == tickets, "nothing is written while it waits"
    bob_decides(api, approval["approval_id"], "approve", approval["digest"])
    assert api.wait_for_state("carol", run_id, {"succeeded"})["outcome"] == "written"
    made = tickets_for(api, run_id)
    assert (len(made), ticket_count(api)) == (2, tickets + 2)
    remove_tickets([ticket["key"] for ticket in made])
    tidy(api, use_case_id)


def test_items_at_the_step_s_number_each_make_a_change_with_nobody_asked(
    api: Api, mock_model: None
):
    """No write gateway stands behind n8n's own blocks, so the count is all that holds: what one of
    them does for each item is what our API counted."""
    use_case_id = live_with_a_number(api, POSTS, RELEASES)
    before = len(posted())
    run_id, _ = api.start_run("carol", use_case_id)

    events = api.stream_until("carol", run_id, {"run_succeeded"})

    nobody_was_asked(events, held=RELEASES, number=RELEASES)
    ended = events[-1]["data"]
    assert (ended["outcome"], ended["blocks"]) == ("may_have_changed", ["Post in Slack"]), (
        "n8n's own block ran, so no page says that nothing changed"
    )
    sent = posted()[before:]
    assert (len(sent), len(set(sent))) == (RELEASES, RELEASES), "one message for each release"
    tidy(api, use_case_id)


def test_items_one_above_the_step_s_number_wait_for_an_approver(api: Api, mock_model: None):
    use_case_id = live_with_a_number(api, POSTS, RELEASES - 1)
    before = len(posted())
    run_id, _ = api.start_run("carol", use_case_id)

    approval = asked_at_the_step(api, run_id)

    assert approval["counted"] == {
        "records": RELEASES,
        "above": RELEASES - 1,
        "tries_before": 0,
        "steps_before": 0,
        "line": f"{RELEASES} records. This step asks above {RELEASES - 1}.",
    }
    time.sleep(min(3, WAIT_SECONDS))
    assert len(posted()) == before, "nothing is posted while it waits"
    bob_decides(api, approval["approval_id"], "approve", approval["digest"])
    api.wait_for_state("carol", run_id, {"succeeded"})
    sent = posted()[before:]
    assert (len(sent), len(set(sent))) == (RELEASES, RELEASES), "one message for each release"
    tidy(api, use_case_id)


def test_a_run_tried_again_counts_its_records_again_and_asks(api: Api, mock_model: None):
    """The run posts every release with nobody asked, then fails. Tried again from its trigger it
    would post each one again, so its records count again, and this time an Approver is asked."""
    use_case_id = live_with_a_number(api, f"{POSTS}, then stops with an error", RELEASES)
    before = len(posted())
    run_id, _ = api.start_run("carol", use_case_id)
    api.wait_for_state("carol", run_id, {"failed"})
    first = api.events_after("carol", run_id)
    nobody_was_asked(first, held=RELEASES, number=RELEASES)
    assert len(posted()) == before + RELEASES, "the first try made its changes"
    api.poll("a retry on offer", lambda: api.run_view("carol", run_id)["retryable"])

    api.post("carol", f"/api/v1/runs/{run_id}/retry", expect=(202,))

    approval = asked_at_the_step(api, run_id, after=first[-1]["seq"])
    again = api.events_after("carol", run_id, first[-1]["seq"])
    assert linked_modes(again) == ["webhook"], "a new execution, from the trigger"
    assert approval["counted"] == {
        "records": 2 * RELEASES,
        "above": RELEASES,
        "tries_before": RELEASES,
        "steps_before": 0,
        "line": f"{2 * RELEASES} records, counting the tries before this one. "
        f"This step asks above {RELEASES}.",
    }
    bob_decides(api, approval["approval_id"], "decline", approval["digest"])
    api.wait_for_state("carol", run_id, {"rejected"})
    time.sleep(min(3, WAIT_SECONDS))
    assert len(posted()) == before + RELEASES, "the second try posted nothing"
    tidy(api, use_case_id)
