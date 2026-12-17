import json
import os
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any, NoReturn, cast

import httpx
import psycopg
import pytest

type Json = dict[str, Any]

PLATFORM_API_URL = os.environ.get("PLATFORM_API_URL", "http://platform-api:8000")
MOCK_GITHUB_URL = os.environ.get("MOCK_GITHUB_URL", "http://mock-github:8200")
MOCK_MODEL_URL = os.environ.get("MOCK_MODEL_URL", "http://mock-model:8300")
MOCK_CONFLUENCE_URL = os.environ.get("MOCK_CONFLUENCE_URL", "http://mock-confluence:8400")
MOCK_SLACK_URL = os.environ.get("MOCK_SLACK_URL", "http://mock-slack:8500")
N8N_URL = os.environ.get("N8N_BASE_URL", "http://n8n:5678")
DATABASE_URL = os.environ.get("E2E_DATABASE_URL", "")
WAIT_SECONDS = float(os.environ.get("E2E_WAIT_SECONDS", "90"))

TERMINAL_STATES = frozenset({"succeeded", "rejected", "failed"})
PASSES = frozenset({"passed", "not_checked"})
"""The states of a line in Checks before deploy that let Deploy to live go."""
TERMINAL_EVENTS = frozenset({"run_succeeded", "run_rejected", "run_failed"})

OUR_VERSION = "1.2.14"
EXPECTED_TITLE = "Upgrade LangGraph from 1.2.14 to 1.2.16"


def fail(message: str) -> NoReturn:
    pytest.fail(message, pytrace=False)


OLD_ENGINE_KINDS = frozenset({"leg_dispatched", "step_started"})
"""Only the shared run workflow dispatches legs and starts steps. Both engines finish the agents'
step, which keeps what they found in the run's log."""


def assert_story(events: list[Json], story: list[str]) -> None:
    """The run told these events in this order, with others between them, and ran on its own n8n
    workflow, where no leg of the shared run workflow is dispatched."""
    kinds = [event["kind"] for event in events]
    rest = iter(kinds)
    assert all(kind in rest for kind in story), f"{story} is not in order in {kinds}"
    assert not OLD_ENGINE_KINDS & set(kinds), f"the shared run workflow ran it: {kinds}"


@dataclass
class SseFrame:
    id: str = ""
    event: str = ""
    data: list[str] = field(default_factory=list[str])

    def activity(self, run_id: str) -> Json:
        event: Json = json.loads("\n".join(self.data))
        if self.event != "activity" or str(event["seq"]) != self.id:
            fail(f"SSE frame for {run_id} is malformed: id={self.id!r} event={self.event!r}")
        return event


def sse_frames(lines: Iterable[str], deadline: float) -> Iterator[SseFrame]:
    frame = SseFrame()
    for line in lines:
        if time.monotonic() > deadline:
            return
        if line == "":
            if frame.data:
                yield frame
            frame = SseFrame()
        elif line.startswith("id:"):
            frame.id = line[3:].strip()
        elif line.startswith("event:"):
            frame.event = line[6:].strip()
        elif line.startswith("data:"):
            frame.data.append(line[5:].strip())


class Api:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.client = httpx.Client(base_url=base_url, timeout=15)

    def request(
        self,
        user: str | None,
        method: str,
        path: str,
        *,
        expect: Iterable[int],
        headers: dict[str, str] | None = None,
        json_body: Json | None = None,
    ) -> httpx.Response:
        sent = dict(headers or {})
        if user is not None:
            sent["X-Dev-User"] = user
        try:
            response = self.client.request(method, path, headers=sent, json=json_body)
        except httpx.HTTPError as error:
            fail(f"{method} {path} as {user}: no answer from {self.base_url} ({error!r})")
        allowed = tuple(expect)
        if response.status_code not in allowed:
            fail(
                f"{method} {path} as {user}: expected {' or '.join(map(str, allowed))}, "
                f"got {response.status_code}. Body: {response.text[:300]!r}"
            )
        return response

    def get(self, user: str | None, path: str, *, expect: Iterable[int] = (200,)) -> Json:
        return self.request(user, "GET", path, expect=expect).json()

    def post(
        self,
        user: str | None,
        path: str,
        body: Json | None = None,
        *,
        expect: Iterable[int],
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        return self.request(user, "POST", path, expect=expect, headers=headers, json_body=body)

    def in_n8n(self, use_case_id: str, *, expect: Iterable[int] = (200,)) -> Json:
        """The workflow as n8n holds it. Only an Operator who isn't an Approver can have n8n
        access, so Carol reads it, once Alice has given her that access."""
        access = {"n8n_access": True}
        self.request(
            "alice", "PUT", "/api/v1/people/carol/n8n-access", expect=(200,), json_body=access
        )
        return self.get("carol", f"/api/v1/use-cases/{use_case_id}/n8n", expect=expect)

    def watch_langgraph(self, user: str) -> str:
        self.clear_watchlist(user)
        added = self.add_software(user, "LangGraph", "langchain-ai/langgraph", OUR_VERSION).json()
        if [row["name"] for row in added.get("software", [])] != ["LangGraph"]:
            fail(f"watch LangGraph: unexpected watchlist {added!r}")
        return added["use_case_id"]

    def set_up(self, user: str, body: Json) -> str:
        """A Planner layout set up and deployed to live (ADR 0061): pressed by `user`, approved
        by Bob unless approval is off, moved, tested and on."""
        made = self.post(user, "/api/v1/agent-use-cases", body, expect=(201,)).json()
        self.deploy(user, made["use_case_id"])
        return made["use_case_id"]

    def deploy(self, user: str, use_case_id: str) -> Json:
        """Deploy to live for a Planner layout, approved by Bob when an Approver is asked, and
        followed until the deploy ends."""
        path = f"/api/v1/use-cases/{use_case_id}/deploy"
        press = self.post(user, path, expect=(200, 409))
        if press.status_code == 409:
            waiting = [c for c in self.get(user, path)["checks"] if c["state"] not in PASSES]
            fail(f"Deploy to live of {use_case_id} as {user}: {press.text[:300]!r}. {waiting=}")
        pressed = press.json()
        link = pressed["approval_link"]
        if link is not None:
            approval_id = link.rsplit("/", 1)[1]
            page = self.get("bob", f"/api/v1/deploy-approvals/{approval_id}")
            self.post(
                "bob",
                f"/api/v1/deploy-approvals/{approval_id}/decisions",
                {"verdict": "approve", "digest": page["digest"]},
                expect=(201,),
            )

        def ended() -> Json | None:
            view = self.get(user, path)
            deploy: Json = view["deploy"] or {}
            state = deploy.get("state")
            return view if state in {"on", "test_failed", "failed", "declined"} else None

        done = self.poll(f"the deploy of {use_case_id}", ended)
        if done["deploy"]["state"] != "on":
            fail(f"deploy of {use_case_id} ended {done['deploy']!r}")
        return done

    def start_run(
        self, user: str, use_case_id: str, key: str | None = None
    ) -> tuple[str, httpx.Response]:
        response = self.post(
            user,
            f"/api/v1/use-cases/{use_case_id}/runs",
            expect=(200, 201),
            headers={"Idempotency-Key": key or str(uuid.uuid4())},
        )
        started = response.json()
        if not started.get("run_id"):
            fail(f"start run: no run_id in {started!r}")
        return started["run_id"], response

    def run_view(self, user: str, run_id: str) -> Json:
        return self.get(user, f"/api/v1/runs/{run_id}")

    def events_after(self, user: str, run_id: str, after: int = 0) -> list[Json]:
        return self.get(user, f"/api/v1/runs/{run_id}/events?after={after}")["events"]

    def delete(self, user: str, path: str, *, expect: Iterable[int]) -> httpx.Response:
        return self.request(user, "DELETE", path, expect=expect)

    def tickets(self, user: str = "alice") -> list[Json]:
        return self.get(user, "/api/v1/mock-jira/tickets")["tickets"]

    def mark_done(self, user: str, key: str, *, expect: Iterable[int] = (200,)) -> httpx.Response:
        return self.post(user, f"/api/v1/mock-jira/tickets/{key}/done", expect=expect)

    def watchlist(self, user: str = "alice") -> Json | None:
        return self.get(user, "/api/v1/watchlist")["watchlist"]

    def add_software(
        self,
        user: str,
        name: str,
        repo: str,
        our_version: str | None = None,
        *,
        expect: Iterable[int] = (201,),
    ) -> httpx.Response:
        body: Json = {"name": name, "repo": repo, "our_version": our_version}
        return self.post(user, "/api/v1/watchlist/software", body, expect=expect)

    def find_software(
        self, user: str, name: str, *, expect: Iterable[int] = (200,)
    ) -> httpx.Response:
        return self.post(user, "/api/v1/watchlist/find", {"name": name}, expect=expect)

    def remove_software(
        self, user: str, software_id: str, *, expect: Iterable[int] = (200,)
    ) -> httpx.Response:
        return self.delete(user, f"/api/v1/watchlist/software/{software_id}", expect=expect)

    def clear_watchlist(self, user: str = "alice") -> None:
        """One watchlist per team, so a test on a stack that kept state starts from an empty one."""
        watchlist = self.watchlist(user)
        if watchlist is None:
            return
        for row in watchlist["software"]:
            self.remove_software(user, row["id"])

    def connect_mock_model(self, model: str = "mock-model") -> None:
        """Alice saves the mock model in Settings. Its address is not a known provider, so Bob
        confirms it, as an Approver would. A fix needs the name claude-sonnet-5-5, which its cost
        count can price."""
        settings = self.get("alice", "/api/v1/settings/model")
        active = settings["active"]
        if active is not None and active["base_url"] == MOCK_MODEL_URL and active["model"] == model:
            return
        saved = self.request(
            "alice",
            "PUT",
            "/api/v1/settings/model",
            expect=(200,),
            json_body={
                "style": "anthropic",
                "base_url": MOCK_MODEL_URL,
                "model": model,
                "api_key": "e2e-mock-key-not-real",
            },
        ).json()
        if saved["status"] == "awaiting_confirmation":
            pending = self.get("bob", "/api/v1/settings/model")["pending"]
            self.post(
                "bob",
                "/api/v1/settings/model/address-decision",
                {"verdict": "confirm", "digest": pending["digest"]},
                expect=(200,),
            )
        elif saved["status"] != "saved":
            fail(f"the mock model was not saved: {saved}")
        if self.get("alice", "/api/v1/settings/model")["active"] is None:
            fail("the mock model is not active after saving it")

    def turn_model_off(self) -> None:
        self.delete("alice", "/api/v1/settings/model", expect=(204,))

    def describe_run(self, user: str, run_id: str) -> str:
        try:
            view = self.run_view(user, run_id)
        except pytest.fail.Exception as error:
            return f"run state unknown ({error})"
        return (
            f"run {run_id} is in state {view.get('state')!r} with last_seq {view.get('last_seq')}"
        )

    def wait_for_state(self, user: str, run_id: str, states: set[str]) -> Json:
        deadline = time.monotonic() + WAIT_SECONDS
        view: Json = {}
        while time.monotonic() < deadline:
            view = self.run_view(user, run_id)
            if view["state"] in states:
                return view
            if view["state"] in TERMINAL_STATES:
                fail(f"run {run_id} ended in {view['state']!r}, wanted {sorted(states)}: {view}")
            time.sleep(0.5)
        fail(
            f"run {run_id} stuck in state {view.get('state')!r} for {WAIT_SECONDS:.0f}s, "
            f"wanted {sorted(states)}"
        )

    def stream_until(
        self,
        user: str,
        run_id: str,
        until: set[str],
        *,
        last_event_id: int | None = None,
    ) -> list[Json]:
        headers = {"Accept": "text/event-stream", "X-Dev-User": user}
        if last_event_id is not None:
            headers["Last-Event-ID"] = str(last_event_id)
        deadline = time.monotonic() + WAIT_SECONDS
        events: list[Json] = []
        path = f"/api/v1/runs/{run_id}/events"
        timeout = httpx.Timeout(10, read=WAIT_SECONDS)
        try:
            with self.client.stream("GET", path, headers=headers, timeout=timeout) as response:
                if response.status_code != 200:
                    fail(f"SSE for {run_id}: expected 200, got {response.status_code}")
                content_type = response.headers.get("content-type", "")
                if "text/event-stream" not in content_type:
                    fail(f"SSE for {run_id}: content-type was {content_type!r}")
                for frame in sse_frames(response.iter_lines(), deadline):
                    event = frame.activity(run_id)
                    events.append(event)
                    if event["kind"] in until:
                        return events
                    if event["kind"] in TERMINAL_EVENTS:
                        said = event.get("data")
                        fail(
                            f"run {run_id} ended with {event['kind']} "
                            f"before {sorted(until)}: {said}"
                        )
        except httpx.TransportError as error:
            fail(f"SSE for {run_id} broke ({error!r}). {self.describe_run(user, run_id)}")
        seen = [e["kind"] for e in events][-3:]
        fail(
            f"no {sorted(until)} within {WAIT_SECONDS:.0f}s. "
            f"{self.describe_run(user, run_id)}; last events {seen}"
        )

    def poll(self, what: str, probe: Callable[[], Any]) -> Any:
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            found = probe()
            if found:
                return found
            time.sleep(0.5)
        fail(f"timed out after {WAIT_SECONDS:.0f}s waiting for {what}")


def live_though_nobody_deployed_it(
    api: Api,
    name: str,
    set_up: Callable[[str], Json],
    publish: Callable[[str], None],
    tidy: Callable[[Api, str], None],
) -> Json:
    """A workflow whose version in n8n nobody deployed, seen live. The drift check looks every 60
    seconds and may turn it off before this sees it live, and n8n never publishes it then. So the
    next try starts over with a fresh workflow, right after that look."""
    for attempt in range(1, 4):
        created = set_up(f"{name} {attempt}")
        use_case_id, workflow_id = created["use_case_id"], created["n8n_workflow_id"]
        publish(workflow_id)

        def settled(workflow_id: str = workflow_id, use_case_id: str = use_case_id) -> str | None:
            status = N8N_OWNER.call("GET", f"/workflows/{workflow_id}/publication-status")
            if status["status"] == "published":
                return "live"
            view = api.get("alice", f"/api/v1/use-cases/{use_case_id}")
            return "turned off" if view["state"] == "changed_outside" else None

        if api.poll("n8n to publish the version nobody deployed", settled) == "live":
            return created
        tidy(api, use_case_id)
    fail("the drift check turned off the version nobody deployed first, three times in a row")


class MockGithub:
    def set_mode(self, mode: str) -> None:
        try:
            response = httpx.post(f"{MOCK_GITHUB_URL}/_admin/mode", json={"mode": mode}, timeout=5)
        except httpx.HTTPError as error:
            fail(f"mock-github at {MOCK_GITHUB_URL} is unreachable ({error!r})")
        if response.status_code != 200:
            fail(f"mock-github refused mode {mode!r}: {response.status_code} {response.text[:200]}")


class MockConfluence:
    """The mock Confluence's switches, and the pages the platform asked it for."""

    def _post(self, path: str, body: Json) -> Json:
        try:
            response = httpx.post(f"{MOCK_CONFLUENCE_URL}{path}", json=body, timeout=5)
        except httpx.HTTPError as error:
            fail(f"mock-confluence at {MOCK_CONFLUENCE_URL} is unreachable ({error!r})")
        if response.status_code != 200:
            fail(f"mock-confluence refused {path}: {response.status_code} {response.text[:200]}")
        return response.json()

    def set_mode(self, mode: str) -> None:
        self._post("/_admin/mode", {"mode": mode})

    def forget_reads(self) -> None:
        self._post("/_admin/reads", {})

    def reads(self) -> list[str]:
        return httpx.get(f"{MOCK_CONFLUENCE_URL}/_admin/reads", timeout=5).json()["reads"]


def assert_gapless(events: list[Json], run_id: str, start: int = 1) -> None:
    seqs = [event["seq"] for event in events]
    assert seqs == list(range(start, start + len(events))), f"seq not gapless from {start}: {seqs}"
    assert {event["run_id"] for event in events} == {run_id}


def sent_to_slack() -> list[Json]:
    """Every message n8n's own Slack block sent, oldest first, as mock Slack got it."""
    answer = httpx.get(f"{MOCK_SLACK_URL}/_sent", timeout=10)
    answer.raise_for_status()
    return list(answer.json()["sent"])


def approval_requested(events: list[Json]) -> Json:
    return next(e["data"] for e in reversed(events) if e["kind"] == "approval_requested")


class N8nOwner:
    """n8n's /rest as its owner, the way the platform reads it, signed in once for the whole run:
    n8n allows only a few sign-ins a minute. It signs in again only when n8n ends the session."""

    def __init__(self) -> None:
        self._client: httpx.Client | None = None

    def _sign_in(self, client: httpx.Client) -> None:
        login = {
            "emailOrLdapLoginId": os.environ["N8N_OWNER_EMAIL"],
            "password": os.environ["N8N_OWNER_PASSWORD"],
        }
        client.post("/rest/login", json=login).raise_for_status()

    def call(self, method: str, path: str, body: object = None) -> Any:
        """n8n's answer, as n8n_answer reads it. A call that changes something is checked by
        reading back what it changed, never by its answer alone."""
        return n8n_answer(self.send(method, f"/rest{path}", body))

    def send(self, method: str, path: str, body: object = None) -> httpx.Response:
        """n8n's answer as it came, for a path from n8n's root, such as a refusal."""
        if self._client is None:
            self._client = httpx.Client(base_url=N8N_URL, timeout=30)
            self._sign_in(self._client)
        answer = self._client.request(method, path, json=body)
        if answer.status_code == 401:
            self._sign_in(self._client)
            answer = self._client.request(method, path, json=body)
        return answer


def n8n_answer(answer: httpx.Response) -> Any:
    """What n8n's /rest gave for a 2xx: the `data` it wraps most answers in, the whole body when it
    wraps nothing, or None for an empty body. Raises for any other status."""
    answer.raise_for_status()
    if not answer.content:
        return None
    found: object = answer.json()
    wrapped = cast(dict[str, Any], found) if isinstance(found, dict) else {"data": found}
    return wrapped.get("data", wrapped)


N8N_OWNER = N8nOwner()


def tickets_for(api: Api, run_id: str) -> list[Json]:
    """The tickets a run wrote, by the run's own record of what it made, or by the run named in
    a ticket's label. A change made under its subject's key, as a workflow's own n8n run makes
    it (ENGINE-PLAN 2.3.8), is labelled with the subject, not the run."""
    written: list[Json] = api.run_view("alice", run_id).get("written") or []
    made = {w["external_reference"] for w in written}
    return [t for t in api.tickets() if t["run_id"] == run_id or t["key"] in made]


def bob_decides(api: Api, approval_id: str, verdict: str, digest: str) -> httpx.Response:
    return api.post(
        "bob",
        f"/api/v1/approvals/{approval_id}/decisions",
        {"step": 0, "verdict": verdict, "digest": digest},
        expect=(201,),
    )


@dataclass(frozen=True)
class SeededTicket:
    title: str
    issue_type: str
    days_since_update: int
    assignee: str | None = None


def seed_tickets(project: str, tickets: list[SeededTicket]) -> list[str]:
    """Practice Jira tickets last updated some days ago, as a project that has been quiet for a
    while would hold. No API call can set a ticket's update time, so this writes the rows. It
    returns the keys in the order given."""
    if not DATABASE_URL:
        fail("E2E_DATABASE_URL is not set, so the practice Jira cannot be seeded.")
    keys: list[str] = []
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute("LOCK TABLE orchestration.mock_jira_tickets IN EXCLUSIVE MODE")
        for ticket in tickets:
            row = connection.execute(
                "INSERT INTO orchestration.mock_jira_tickets "
                "(key, number, project, title, body, created_at, labels, issue_type, creator, "
                "updated_at, assignee) "
                "SELECT %s || '-' || n, n, %s, %s, '', now() - make_interval(days => %s), "
                "'{}', %s, 'e2e', now() - make_interval(days => %s), %s "
                "FROM (SELECT coalesce(max(number), 0) + 1 AS n "
                "FROM orchestration.mock_jira_tickets) AS next "
                "RETURNING key",
                (
                    project,
                    project,
                    ticket.title,
                    ticket.days_since_update + 30,
                    ticket.issue_type,
                    ticket.days_since_update,
                    ticket.assignee,
                ),
            ).fetchone()
            assert row is not None
            keys.append(str(row[0]))
    return keys


def remove_tickets(keys: list[str]) -> None:
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            "DELETE FROM orchestration.mock_jira_tickets WHERE key = ANY(%s)", (keys,)
        )
