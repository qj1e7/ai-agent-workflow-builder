"""The platform's own calls to n8n while it runs (ENGINE-PLAN 2.1 and 2.5), against a fake n8n
that answers as spike P7 recorded n8n 2.42.6 answering."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from platform_api.bootstrap import LoadedWorkflow, record_status
from platform_api.db import Database
from platform_api.orchestration.missing_fields import MissingField
from platform_api.orchestration.n8n import (
    PLATFORM_API_SCOPES,
    ChangedInN8n,
    N8nApi,
    N8nError,
    N8nExecutions,
    N8nWorkflows,
    PublishEvent,
    RetryRefused,
    StillRetrying,
    Written,
    held_record,
    kept_form,
    publisher_of,
    same_as_sent,
)
from platform_api.orchestration.n8n_calls import (
    ExecutionFacts,
    FailedExecution,
    Finished,
    PlatformWorkflow,
    Publisher,
    StartedExecution,
    StillRunning,
    TryLater,
)
from platform_api.orchestration.workflow_check import ERROR_WORKFLOW, TYPE_OF
from platform_api.settings import N8nOwner
from platform_api.shared import N8nExecutionId, UserId
from tests.conftest import PostgresUrls
from tests.fake_n8n import OWNER_EMAIL, OWNER_ID, OWNER_PASSWORD, FakeN8n
from tests.test_workflow_check import RUN_AS_THEY_ARE, RUN_FOR_REAL

pytestmark = pytest.mark.anyio

ALICE, BOB = UserId("alice"), UserId("bob")
WALL = datetime(2026, 11, 13, 9, 0, tzinfo=UTC)
ALICE_IN_N8N = "c3040094-09d8-44f7-9c09-471bf8113c35"
DOCUMENT: dict[str, Any] = {
    "name": "LangGraph release check",
    "nodes": [
        {
            "id": "n1",
            "name": "Start from the Portal",
            "type": "CUSTOM.wabStartFromPortal",
            "typeVersion": 1,
            "position": [0, 200],
            "parameters": {},
        },
        {
            "id": "n2",
            "name": "Read release",
            "type": "CUSTOM.wabRead",
            "typeVersion": 1,
            "position": [220, 0],
            "parameters": {"source": "github_releases", "place": "langchain-ai/langgraph"},
        },
    ],
    "connections": {
        "Start from the Portal": {"main": [[{"node": "Read release", "type": "main", "index": 0}]]}
    },
    "settings": {"timezone": "Asia/Singapore", "saveExecutionProgress": True},
}


class Sleeps:
    def __init__(self) -> None:
        self.now = 0.0
        self.wall = WALL

    def wall_clock(self) -> datetime:
        return self.wall

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def api_for(n8n: FakeN8n, sleeps: Sleeps | None = None) -> N8nApi:
    sleeps = sleeps or Sleeps()
    return N8nApi(
        "http://n8n",
        N8nOwner(OWNER_EMAIL, OWNER_PASSWORD),
        n8n.client(),
        sleep=sleeps.sleep,
        clock=sleeps.clock,
        wall=sleeps.wall_clock,
    )


async def published_workflow(n8n: FakeN8n, api: N8nApi) -> str:
    created = await api.create(DOCUMENT)
    n8n.workflows[created.id]["active"] = True
    n8n.workflows[created.id]["activeVersionId"] = created.version_id
    return created.id


def renamed(document: dict[str, Any]) -> dict[str, Any]:
    return {**document, "name": "LangGraph release check, renamed"}


def with_a_note(document: dict[str, Any]) -> dict[str, Any]:
    """A change to a block, so n8n makes a new version of it: a rename alone keeps the id."""
    first, *rest = document["nodes"]
    return {**document, "nodes": [{**first, "notes": "Checked weekly."}, *rest]}


async def test_a_draft_is_saved_unpublished_and_n8n_holds_what_was_sent() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    created = await api.create(DOCUMENT)
    held = await api.workflow(created.id)
    assert held is not None
    assert held.active_version_id is None, "a draft is not published"
    assert same_as_sent(DOCUMENT, held.document)


async def test_the_platform_signs_in_and_makes_its_key_once() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    for _ in range(3):
        await api.create(DOCUMENT)
    assert (n8n.logins, n8n.keys) == (1, ["key-1"])


def listed_key(key_id: str, label: str, made: datetime, email: str = OWNER_EMAIL) -> dict[str, Any]:
    owner = {"id": OWNER_ID, "email": email}
    return {"id": key_id, "label": label, "createdAt": made.isoformat(), "owner": owner}


async def test_the_platform_s_key_has_only_the_scopes_it_uses_and_runs_out_in_days() -> None:
    n8n = FakeN8n()
    await api_for(n8n).create(DOCUMENT)
    [asked] = n8n.key_requests
    assert asked["label"].startswith("platform-api ")
    assert sorted(asked["scopes"]) == [
        "credential:create",
        "credential:delete",
        "credential:list",
        "credential:read",
        "credential:update",
        "execution:delete",
        "execution:list",
        "execution:read",
        "execution:retry",
        "execution:stop",
        "user:create",
        "user:delete",
        "user:read",
        "workflow:activate",
        "workflow:create",
        "workflow:deactivate",
        "workflow:delete",
        "workflow:list",
        "workflow:move",
        "workflow:read",
        "workflow:update",
    ]
    assert asked["expiresAt"] == int((WALL + timedelta(days=3)).timestamp())


async def test_a_key_that_ran_out_is_replaced_without_a_new_sign_in() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    await api.create(DOCUMENT)
    n8n.keys.clear()
    await api.create(DOCUMENT)
    assert (n8n.logins, len(n8n.key_requests)) == (1, 2)


async def test_a_process_that_starts_within_a_day_of_another_makes_a_key_of_its_own() -> None:
    """n8n 2.42.6 refuses a second key with a label its user already holds. A deploy or a relink
    starts platform-api again while the last process's key is still there (seen 25 Nov 2026)."""
    sleeps = Sleeps()
    n8n = FakeN8n(key_clock=sleeps.wall_clock)
    first = api_for(n8n, sleeps)
    await first.create(DOCUMENT)
    sleeps.wall += timedelta(hours=2)
    second = api_for(n8n, sleeps)
    await second.create(DOCUMENT)
    await first.create(DOCUMENT)
    assert (len(n8n.key_requests), len(n8n.keys)) == (2, 2), "the first process's key still works"
    labels = {k["label"] for k in n8n.listed_keys}
    assert len(labels) == 2 and all(label.startswith("platform-api ") for label in labels)


async def test_two_processes_that_start_at_once_each_make_a_key_of_their_own() -> None:
    """As two replicas would, with a key a third process left two days ago."""
    sleeps = Sleeps()
    left = listed_key("left", "platform-api 0a1b2c3d", WALL - timedelta(days=2))
    n8n = FakeN8n(key_clock=sleeps.wall_clock, interleaves=True, listed_keys=[left])
    one, two = api_for(n8n, sleeps), api_for(n8n, sleeps)
    await asyncio.gather(one.create(DOCUMENT), two.create(DOCUMENT))
    asked = [call for call in n8n.calls if call.endswith(" /rest/api-keys")]
    assert asked.index("POST /rest/api-keys") > 1, "both looked before either made a key"
    await asyncio.gather(one.create(DOCUMENT), two.create(DOCUMENT))
    assert len(n8n.key_requests) == 2
    assert [k["id"] for k in n8n.listed_keys] == ["apikey1", "apikey2"]


async def test_one_process_makes_one_key_however_many_calls_need_it_at_once() -> None:
    n8n = FakeN8n(interleaves=True)
    api = api_for(n8n)
    await asyncio.gather(*(api.create(DOCUMENT) for _ in range(3)))
    assert len(n8n.key_requests) == 1


async def test_making_a_key_removes_only_the_platform_s_own_keys_older_than_a_day() -> None:
    n8n = FakeN8n(
        key_clock=lambda: WALL,
        listed_keys=[
            listed_key("bare", "platform-api", WALL - timedelta(days=2)),
            listed_key("old", "platform-api 0a1b2c3d", WALL - timedelta(days=2)),
            listed_key("live", "platform-api 4e5f6a7b", WALL - timedelta(hours=20)),
            listed_key("hers", "platform-api 8c9d0e1f", WALL - timedelta(days=9), "a@example.com"),
            listed_key("alike", "platform-apis", WALL - timedelta(days=9)),
            listed_key("boot", "platform-bootstrap", WALL - timedelta(days=9)),
            listed_key("staff", "Alice's key", WALL - timedelta(days=9)),
        ],
    )
    await api_for(n8n).create(DOCUMENT)
    kept = [k["id"] for k in n8n.listed_keys]
    assert kept == ["live", "hers", "alike", "boot", "staff", "apikey1"]


async def test_a_process_makes_a_new_key_before_its_own_is_one_another_would_remove() -> None:
    """Keys older than a day are removed, so a process makes a new key at half that age, and a
    key in use is never one another process removes."""
    sleeps = Sleeps()
    n8n = FakeN8n(key_clock=sleeps.wall_clock)
    api = api_for(n8n, sleeps)
    await api.create(DOCUMENT)
    sleeps.wall += timedelta(hours=11, minutes=59)
    await api.create(DOCUMENT)
    assert len(n8n.key_requests) == 1
    sleeps.wall += timedelta(minutes=1)
    await api.create(DOCUMENT)
    assert len(n8n.key_requests) == 2
    assert n8n.deleted_keys == 0, "the key it used until now is under a day old"


async def test_a_name_n8n_says_is_taken_is_tried_once_more_with_a_new_id() -> None:
    n8n = FakeN8n(name_clashes=1)
    await api_for(n8n).create(DOCUMENT)
    first, second = (asked["label"] for asked in n8n.key_requests)
    assert first != second and second.startswith("platform-api ")
    assert len(n8n.keys) == 1


async def test_a_name_taken_twice_is_a_plain_error() -> None:
    n8n = FakeN8n(name_clashes=2)
    with pytest.raises(N8nError, match="a key with that name already exists"):
        await api_for(n8n).create(DOCUMENT)
    assert (len(n8n.key_requests), n8n.keys) == (2, [])


async def test_write_publishes_the_change_when_nothing_changed_under_it() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    workflow_id = await published_workflow(n8n, api)
    before = n8n.workflows[workflow_id]["versionId"]
    written = await api.write(workflow_id, before, with_a_note)
    assert isinstance(written, Written)
    held = n8n.workflows[workflow_id]
    assert held["nodes"][0]["notes"] == "Checked weekly."
    assert held["activeVersionId"] == written.version_id != before


async def test_n8n_keeps_the_version_id_when_a_write_changes_no_block() -> None:
    """n8n 2.42.6 makes a new version only when the blocks or their wires change
    (workflow.service.js, saveNewVersion), so the same document written again keeps its id."""
    n8n = FakeN8n()
    api = api_for(n8n)
    created = await api.create(DOCUMENT)
    written = await api.write(created.id, created.version_id, renamed, publish=False)
    assert isinstance(written, Written) and written.version_id == created.version_id


async def test_a_write_puts_the_pins_its_document_holds_on_the_workflow_and_keeps_them_else() -> (
    None
):
    """Pinned output lives on the workflow, not on a version: n8n 2.42.6's PUT sets the
    workflow's pins when its body names some, and keeps them when it names none
    (workflow-entity-mapper.js). A change's test run needs the pins of the blocks it adds."""
    n8n = FakeN8n()
    api = api_for(n8n)
    created = await api.create(DOCUMENT)
    pins = {"Hook": [{"json": {"skipped": "Hook skipped in the check."}}]}

    written = await api.write(
        created.id, created.version_id, lambda d: {**d, "pinData": pins}, publish=False
    )
    assert isinstance(written, Written) and written.version_id == created.version_id
    assert n8n.workflows[created.id]["pinData"] == pins

    await api.write(created.id, created.version_id, renamed, publish=False)
    assert n8n.workflows[created.id]["pinData"] == pins, "a body with none keeps the workflow's"


def with_a_hook(document: dict[str, Any]) -> dict[str, Any]:
    """A version as the platform kept it from n8n, with n8n's HTTP Request and no pins."""
    hook = {"name": "Hook", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2}
    return {**document, "nodes": [*document["nodes"], hook]}


SKIPPED_HOOK = {"Hook": [{"json": {"skipped": "Hook skipped in the check."}}]}


async def test_each_version_the_platform_writes_to_its_n8n_carries_the_pins_a_test_needs() -> None:
    """Interrogate, Reviewer A: a version put back, restored or moved comes from what the
    platform kept, which n8n gives with no pins, so the platform's own writes pin it, as a layout
    does, else its next test run would never start."""
    n8n = FakeN8n()
    workflows = failures_for(n8n)
    saved = await workflows.save_draft(with_a_hook(DOCUMENT))
    assert n8n.workflows[saved.workflow_id]["pinData"] == SKIPPED_HOOK

    n8n.workflows[saved.workflow_id]["pinData"] = {}
    written = await workflows.change(
        saved.workflow_id, saved.version_id, with_a_hook(DOCUMENT), False
    )
    assert isinstance(written, Written) and written.version_id == saved.version_id
    assert n8n.workflows[saved.workflow_id]["pinData"] == SKIPPED_HOOK


async def test_write_refuses_when_the_draft_changed_since_the_platform_read_it() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    workflow_id = await published_workflow(n8n, api)
    stale = n8n.workflows[workflow_id]["versionId"]
    n8n.edit(workflow_id)
    assert await api.write(workflow_id, stale, renamed) == ChangedInN8n()
    assert n8n.workflows[workflow_id]["name"] == DOCUMENT["name"], "nothing was put"


async def test_write_refuses_when_an_editor_saves_between_the_put_and_the_read_back() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    workflow_id = await published_workflow(n8n, api)
    live = n8n.workflows[workflow_id]["activeVersionId"]
    n8n.after_put = n8n.edit
    current = n8n.workflows[workflow_id]["versionId"]
    assert await api.write(workflow_id, current, renamed) == ChangedInN8n()
    assert n8n.workflows[workflow_id]["activeVersionId"] == live, "nothing was published"


async def test_write_refuses_when_an_editor_saves_just_before_the_publish() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    workflow_id = await published_workflow(n8n, api)
    live = n8n.workflows[workflow_id]["activeVersionId"]
    n8n.after_checksum_read = n8n.edit
    current = n8n.workflows[workflow_id]["versionId"]
    assert await api.write(workflow_id, current, renamed) == ChangedInN8n()
    assert n8n.workflows[workflow_id]["activeVersionId"] == live, "n8n refused the publish"


async def test_write_refuses_when_n8n_keeps_something_other_than_what_was_put() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    workflow_id = await published_workflow(n8n, api)
    live = n8n.workflows[workflow_id]["activeVersionId"]
    n8n.keeps = lambda document: {**document, "nodes": document["nodes"][:1]}
    current = n8n.workflows[workflow_id]["versionId"]
    assert await api.write(workflow_id, current, renamed) == ChangedInN8n()
    assert n8n.workflows[workflow_id]["activeVersionId"] == live, "nothing was published"


async def test_waiting_for_a_publish_ends_only_once_every_trigger_is_activated() -> None:
    n8n = FakeN8n(publishing=["in_progress", "in_progress"])
    api = api_for(n8n)
    workflow_id = await published_workflow(n8n, api)
    status = await api.wait_published(workflow_id)
    assert status.published
    assert n8n.calls.count(f"GET /rest/workflows/{workflow_id}/publication-status") == 3


async def test_waiting_for_a_publish_gives_up_after_its_time() -> None:
    n8n = FakeN8n(publishing=["in_progress"] * 100)
    api = api_for(n8n)
    workflow_id = await published_workflow(n8n, api)
    with pytest.raises(N8nError, match="did not finish publishing"):
        await api.wait_published(workflow_id, timeout=5)


async def test_the_publish_timeline_names_each_publisher_by_n8n_user_id() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    workflow_id = await published_workflow(n8n, api)
    held = n8n.workflows[workflow_id]["versionId"]
    await api.publish(workflow_id, held)
    [event] = await api.publish_timeline(workflow_id)
    assert (event.version_id, event.event, event.user_id) == (held, "activated", OWNER_ID)


def timeline(*events: tuple[str, str, str, str]) -> list[PublishEvent]:
    return [PublishEvent(version, event, user, at) for version, event, user, at in events]


def test_a_publish_in_n8n_is_the_n8n_user_matched_by_their_stored_id() -> None:
    events = timeline(("v2", "activated", ALICE_IN_N8N, "2026-11-13T09:00:00Z"))
    people = {ALICE_IN_N8N: ALICE}
    assert publisher_of("v2", "n8n", None, events, people) == Publisher(ALICE)


def test_a_publisher_nobody_matches_is_never_guessed() -> None:
    events = timeline(("v2", "activated", ALICE_IN_N8N, "2026-11-13T09:00:00Z"))
    assert publisher_of("v2", "n8n", None, events, {OWNER_ID: BOB}) == Publisher(None)
    assert publisher_of("v3", "n8n", None, events, {ALICE_IN_N8N: ALICE}) is None


def test_the_last_activation_of_the_version_is_its_publisher() -> None:
    events = timeline(
        ("v2", "activated", OWNER_ID, "2026-11-13T09:00:00Z"),
        ("v2", "deactivated", ALICE_IN_N8N, "2026-11-13T09:05:00Z"),
        ("v2", "activated", ALICE_IN_N8N, "2026-11-13T09:06:00Z"),
    )
    people = {ALICE_IN_N8N: ALICE, OWNER_ID: BOB}
    assert publisher_of("v2", "n8n", None, events, people) == Publisher(ALICE)


def test_a_portal_publish_is_the_portal_actor_never_the_owner_the_timeline_names() -> None:
    events = timeline(("v1", "activated", OWNER_ID, "2026-11-13T09:00:00Z"))
    assert publisher_of("v1", "portal", BOB, events, {OWNER_ID: ALICE}) == Publisher(BOB)


async def test_an_execution_counts_only_while_n8n_says_it_is_running_or_waiting() -> None:
    n8n = FakeN8n()
    executions = N8nExecutions(api_for(n8n))
    n8n.execution("41", "running", nonce="start_1")
    n8n.execution("42", "waiting")
    for status in ("success", "error", "canceled", "crashed", "new"):
        n8n.execution(f"x-{status}", status, nonce="start_2")
    running = await executions.execution(N8nExecutionId("41"))
    assert running is not None
    assert (running.workflow_id, running.mode, running.start_nonce, running.version_id) == (
        "wf1",
        "webhook",
        "start_1",
        "v1",
    )
    assert await executions.execution(N8nExecutionId("42")) is not None
    for status in ("success", "error", "canceled", "crashed", "new"):
        assert await executions.execution(N8nExecutionId(f"x-{status}")) is None, status
    assert await executions.execution(N8nExecutionId("404")) is None


async def test_a_wake_landed_when_n8n_shows_the_execution_running_or_finished() -> None:
    n8n = FakeN8n()
    executions = N8nExecutions(api_for(n8n))
    for status in ("running", "success", "error", "waiting", "canceled"):
        n8n.execution(status, status)
    landed = {s: await executions.landed(N8nExecutionId(s)) for s in n8n.executions}
    assert landed == {
        "running": True,
        "success": True,
        "error": True,
        "waiting": False,
        "canceled": False,
    }
    assert not await executions.landed(N8nExecutionId("gone"))


def failures_for(n8n: FakeN8n) -> N8nWorkflows:
    return N8nWorkflows(api_for(n8n), None)  # type: ignore[arg-type]


RAN = ExecutionFacts("wf1", "webhook", None, None, "v1", changed=None)
"""The fake's record holds no workflow, so nobody can tell what the execution changed."""
READ_BLOCK = {"name": "Read release", "type": "CUSTOM.wabRead"}
"""The failed block as the fake's error names it."""


async def test_the_sweep_reads_how_each_execution_ended_from_n8n_s_own_record() -> None:
    n8n = FakeN8n()
    n8n.execution("45", "error", failed=("Read release", "GitHub had a problem."))
    n8n.execution("46", "success")
    for status in ("running", "waiting", "crashed"):
        n8n.execution(status, status)
    failures = failures_for(n8n)
    ended = {e: await failures.ended(N8nExecutionId(e)) for e in ("45", "46", "running")}
    assert ended == {
        # The fake's record holds no workflow, so nobody can tell what either one ran or read.
        "45": FailedExecution(
            N8nExecutionId("45"),
            RAN,
            "Read release",
            "GitHub had a problem.",
            READ_BLOCK,
            None,
            may_have_read=True,
        ),
        "46": Finished(N8nExecutionId("46"), None),
        "running": None,
    }
    assert await failures.ended(N8nExecutionId("waiting")) is None
    assert isinstance(await failures.ended(N8nExecutionId("crashed")), FailedExecution)
    assert await failures.ended(N8nExecutionId("gone")) is None


async def test_the_execution_of_a_start_is_found_by_the_nonce_in_its_start_item() -> None:
    """n8n answers a start to Start from the Portal with "Workflow was started" and no execution
    id, so the execution is found among the workflow's webhook runs since the start."""
    n8n = FakeN8n()
    at = "2026-12-04T12:25:16.942Z"
    n8n.execution("80", "success", nonce="start_b", started_at=at)
    n8n.execution("81", "success", nonce="start_a", started_at=at)
    n8n.execution("82", "success", nonce="start_a", started_at="2026-12-04T12:20:00.000Z")
    n8n.execution("83", "success", nonce="start_a", mode="manual", started_at=at)
    n8n.execution("84", "success", nonce="start_a", workflow_id="wf2", started_at=at)
    failures = failures_for(n8n)
    since = datetime(2026, 12, 4, 12, 24, tzinfo=UTC)

    found = await failures.started_by("wf1", "start_a", since)

    started = datetime(2026, 12, 4, 12, 25, 16, 942000, tzinfo=UTC)
    facts = ExecutionFacts(
        "wf1", "webhook", None, "start_a", "v1", started_at=started, changed=None
    )
    assert found == StartedExecution(N8nExecutionId("81"), facts), "n8n's own start time"
    assert "82" not in n8n.data_reads, "one started before the start is never read whole"
    assert await failures.started_by("wf1", "start_c", since) is None


async def test_the_lookup_reads_an_execution_whole_for_its_start_only_once() -> None:
    """The Fable review of W9b, finding 8. Each sweep looks for each unused start among its
    workflow's newest webhook runs. An execution's start item never changes, so one read for
    another start is not read whole again, and only the one of the start looked for is, for its
    state now. One whose start item n8n did not hold yet is read again."""
    n8n = FakeN8n()
    at = "2026-12-04T12:25:16.942Z"
    n8n.execution("80", "success", nonce="start_b", started_at=at)
    n8n.execution("81", "running", nonce="start_a", started_at=at)
    n8n.execution("85", "running", started_at=at)
    failures = failures_for(n8n)
    since = datetime(2026, 12, 4, 12, 24, tzinfo=UTC)

    assert await failures.started_by("wf1", "start_c", since) is None
    assert sorted(n8n.data_reads) == ["80", "81", "85"]
    n8n.data_reads.clear()
    assert await failures.started_by("wf1", "start_c", since) is None
    assert n8n.data_reads == ["85"], "only the one whose start item n8n did not hold"

    n8n.data_reads.clear()
    found = await failures.started_by("wf1", "start_a", since)
    assert isinstance(found, StartedExecution) and found.execution_id == "81"
    assert n8n.data_reads == ["81"]

    n8n.execution("85", "running", nonce="start_d", started_at=at)
    found = await failures.started_by("wf1", "start_d", since)
    assert isinstance(found, StartedExecution) and found.execution_id == "85"


@dataclass
class UnlistedN8n(FakeN8n):
    """n8n while it restarts, for the list of a workflow's executions."""

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/executions":
            raise httpx.ConnectError("n8n is restarting")
        return super().handle(request)


async def test_a_start_is_never_read_as_untaken_while_n8n_cannot_list_its_executions() -> None:
    """The Fable review of W9b, finding 2: the sweep stops looking for a start's execution only
    once n8n was read and held none, so n8n being down is never read as none."""
    n8n = UnlistedN8n()
    since = datetime(2026, 12, 4, 12, 24, tzinfo=UTC)
    assert isinstance(await failures_for(n8n).started_by("wf1", "start_a", since), TryLater)


async def test_a_failure_is_the_block_and_the_words_from_n8n_s_own_record() -> None:
    """With what the execution ran, read from the same record, since n8n no longer reads a failed
    execution as running (#265)."""
    n8n = FakeN8n()
    n8n.execution("45", "error", failed=("Read release", "GitHub had a problem."))
    n8n.execution("46", "error", last_node="Compare", nonce="start_1", retry_of="44")
    failures = failures_for(n8n)
    assert await failures.failure(N8nExecutionId("45")) == FailedExecution(
        N8nExecutionId("45"),
        RAN,
        "Read release",
        "GitHub had a problem.",
        READ_BLOCK,
        None,
        may_have_read=True,
    )
    retried = ExecutionFacts("wf1", "webhook", N8nExecutionId("44"), "start_1", "v1", changed=None)
    assert await failures.failure(N8nExecutionId("46")) == FailedExecution(
        N8nExecutionId("46"), retried, "Compare", None, None, None, may_have_read=True
    )


async def test_a_failure_carries_the_failed_block_as_the_execution_ran_it() -> None:
    """The block's type, parameters and retry settings, from the workflow the execution ran, so
    the stop can name the source it called and the tries n8n made."""
    n8n = FakeN8n()
    n8n.execution("45", "error", failed=("Get releases", "The connection was aborted"))
    github = {
        "name": "Get releases",
        "type": "n8n-nodes-base.github",
        "typeVersion": 1.1,
        "parameters": {"resource": "release", "operation": "getAll"},
        "retryOnFail": True,
        "maxTries": 3,
    }
    other = {"name": "Done", "type": "n8n-nodes-base.noOp", "typeVersion": 1, "parameters": {}}
    n8n.executions["45"]["workflowData"] = {"nodes": [other, github]}
    failures = failures_for(n8n)
    failed = await failures.ended(N8nExecutionId("45"))
    assert isinstance(failed, FailedExecution) and failed.block == github
    assert await failures.failure(N8nExecutionId("45")) == failed


async def test_a_failure_names_n8n_s_own_blocks_that_ran_and_could_change_or_send_something():
    """The blocks a test run skips by their pin, as the execution ran them, each that n8n ran: a
    retry from the first step runs them again."""
    n8n = FakeN8n()
    n8n.execution("45", "error", failed=("Top stories", "Hacker News answered 503."))
    blocks = {
        "Start from the Portal": (TYPE_OF["start"], 1, {}),
        "Record the run": (TYPE_OF["record"], 1, {}),
        "Slack post": RUN_FOR_REAL["Slack post"],
        "Top stories": ("n8n-nodes-base.hackerNews", 1, {}),
        "Slack post after": RUN_FOR_REAL["Slack post"],
    }
    chain = list(blocks)
    n8n.executions["45"]["workflowData"] = {
        "nodes": [
            {"name": name, "type": kind, "typeVersion": version, "parameters": parameters}
            for name, (kind, version, parameters) in blocks.items()
        ],
        "connections": {
            source: {"main": [[{"node": target, "type": "main", "index": 0}]]}
            for source, target in zip(chain, chain[1:], strict=False)
        },
    }
    ran = {name: [{"executionStatus": "success"}] for name in chain[:3]}
    n8n.executions["45"]["data"]["resultData"]["runData"] = {
        **ran,
        "Top stories": [{"executionStatus": "error"}],
    }

    failed = await failures_for(n8n).failure(N8nExecutionId("45"))

    assert isinstance(failed, FailedExecution) and failed.changed == ("Slack post",)


async def test_an_end_names_n8n_s_own_blocks_that_ran_and_could_change_or_send_something():
    """Walk 7, W9a open point 5: n8n ran a deployed workflow to its end with no Ask an Approver
    step, and its own HTTP Request POST and Jira create ran. The record of a success is read for
    them as a failure's is, by the same rule, so the run never reads as having changed nothing.
    A read that ran, and a block that didn't run, are left out."""
    n8n = FakeN8n()
    n8n.execution("46", "success")
    blocks = {
        "Start from the Portal": (TYPE_OF["start"], 1, {}),
        "Record the run": (TYPE_OF["record"], 1, {}),
        "Find issues": RUN_AS_THEY_ARE["Find issues"],
        "Post to the API": RUN_FOR_REAL["HTTP Request POST"],
        "Create an issue": RUN_FOR_REAL["Jira create"],
        "Slack post": RUN_FOR_REAL["Slack post"],
    }
    chain = list(blocks)
    n8n.executions["46"]["workflowData"] = {
        "nodes": [
            {"name": name, "type": kind, "typeVersion": version, "parameters": parameters}
            for name, (kind, version, parameters) in blocks.items()
        ],
        "connections": {
            source: {"main": [[{"node": target, "type": "main", "index": 0}]]}
            for source, target in zip(chain, chain[1:], strict=False)
        },
    }
    ran = {name: [{"executionStatus": "success"}] for name in chain[:-1]}
    n8n.executions["46"]["data"]["resultData"]["runData"] = ran

    ended = await failures_for(n8n).ended(N8nExecutionId("46"))

    assert ended == Finished(N8nExecutionId("46"), ("Post to the API", "Create an issue"))
    assert "46" in n8n.data_reads, "an end is read whole, once n8n says it ended"


def with_a_wrong_field(n8n: FakeN8n, execution: str) -> None:
    """Its Title block named `tag`, which the release Fetch releases read doesn't have."""
    held = n8n.executions[execution]
    title = {"name": "Title", "parameters": {"value": "={{ 'New release ' + $json.tag }}"}}
    held["workflowData"] = {"nodes": [{"name": "Fetch releases"}, title], "connections": {}}
    items = [{"json": {"tag_name": "1.2.16"}}]
    run_data = held["data"]["resultData"]["runData"]
    run_data["Fetch releases"] = [{"data": {"main": [items]}}]
    if held["status"] == "success":
        run_data["Title"] = [{"source": [{"previousNode": "Fetch releases"}], "data": {"main": []}}]
        return
    source = {"main": [{"previousNode": "Fetch releases"}]}
    head = {"node": {"name": "Title"}, "data": {"main": [items]}, "source": source}
    held["data"]["executionData"] = {"nodeExecutionStack": [head]}


NO_TAG = (MissingField("Title", "tag", "Fetch releases"),)


async def test_a_field_the_data_does_not_have_is_read_from_n8n_s_record() -> None:
    n8n = FakeN8n()
    n8n.execution("45", "running")
    n8n.execution("46", "success")
    with_a_wrong_field(n8n, "45")
    with_a_wrong_field(n8n, "46")

    facts = await N8nExecutions(api_for(n8n)).execution(N8nExecutionId("45"))
    assert facts is not None and facts.missing == NO_TAG, "the block that runs now is read too"
    ended = await failures_for(n8n).ended(N8nExecutionId("46"))
    assert isinstance(ended, Finished) and ended.missing == NO_TAG


async def test_a_record_the_check_cannot_work_out_still_reads(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The sweep reads every open run's execution, so one odd record may hold up no other run."""

    def breaks(*_: Any, **__: Any) -> Any:
        raise RuntimeError("an odd record")

    monkeypatch.setattr("platform_api.orchestration.n8n.missing_fields", breaks)
    n8n = FakeN8n()
    n8n.execution("46", "success")
    ended = await failures_for(n8n).ended(N8nExecutionId("46"))
    assert isinstance(ended, Finished) and ended.missing == ()
    assert "could not look for missing fields in n8n execution 46" in caplog.text


async def test_the_copy_the_platform_kept_holds_no_data_so_no_field_reads_as_missing() -> None:
    n8n = FakeN8n()
    n8n.execution("46", "success")
    with_a_wrong_field(n8n, "46")
    assert held_record(kept_form(n8n.executions["46"])).missing == ()


async def test_a_failure_without_the_workflow_takes_the_block_from_n8n_s_error() -> None:
    n8n = FakeN8n()
    n8n.execution("45", "error", failed=("Read release", "GitHub had a problem."))
    failed = await failures_for(n8n).failure(N8nExecutionId("45"))
    assert isinstance(failed, FailedExecution)
    assert failed.block == READ_BLOCK


async def test_an_execution_n8n_ran_to_its_end_or_no_longer_holds_is_no_failure() -> None:
    n8n = FakeN8n()
    n8n.execution("success", "success")
    failures = failures_for(n8n)
    for status in ("success", "gone"):
        assert await failures.failure(N8nExecutionId(status)) is None, status


async def test_an_execution_n8n_still_runs_or_waits_in_is_still_running() -> None:
    """Walk 5 review, M1: n8n's record of such an execution holds no error, and a retry read that
    as nothing having run."""
    n8n = FakeN8n()
    for status in ("running", "waiting", "new"):
        n8n.execution(status, status, failed=("Read release", "words"))
    failures = failures_for(n8n)
    for status in ("running", "waiting", "new"):
        assert isinstance(await failures.failure(N8nExecutionId(status)), StillRunning), status


@pytest.mark.parametrize(
    ("status", "wait_till", "for_good"),
    [
        ("waiting", "3000-01-01T00:00:00.000Z", True),
        ("waiting", None, True),
        ("waiting", "2026-12-04T07:46:58.941Z", False),
        ("running", None, False),
        ("new", None, False),
    ],
)
async def test_an_execution_n8n_waits_in_with_no_time_limit_is_told_from_one_that_runs(
    status: str, wait_till: str | None, for_good: bool
) -> None:
    """W7c review, minor 4: n8n waits with no time limit until 3000-01-01, as our Ask an Approver
    does (spike q4b-waiting and q9-after-restart), and such a wait never ends by itself. A Wait
    with a time ends at it (q4-waiting)."""
    n8n = FakeN8n()
    n8n.execution("45", status, wait_till=wait_till)

    found = await failures_for(n8n).failure(N8nExecutionId("45"))

    assert found == StillRunning(waits_without_limit=for_good)


STOPPED_BEFORE_THE_WRITE = {
    "Start from the Portal": (TYPE_OF["start"], 1, {}),
    "Record the run": (TYPE_OF["record"], 1, {}),
    "Slack post": RUN_FOR_REAL["Slack post"],
    "Ask an Approver": (TYPE_OF["ask"], 1, {}),
    "Make the changes": (TYPE_OF["write"], 1, {}),
}


def stopped_at(n8n: FakeN8n, execution: str, status: str, head: str, waited: bool = False) -> None:
    """n8n's record of an execution that ran each block before `head` and stopped there, with the
    progress n8n saved: `head` first among the blocks still to run, as n8n 2.42.6 keeps it for a
    run it cancelled or that crashed (spike, 4 Dec 2026). `waited`: `head` was waiting."""
    n8n.execution(execution, status, last_node=head)
    record = n8n.executions[execution]
    chain = list(STOPPED_BEFORE_THE_WRITE)
    record["workflowData"] = {
        "nodes": [
            {"name": name, "type": kind, "typeVersion": version, "parameters": parameters}
            for name, (kind, version, parameters) in STOPPED_BEFORE_THE_WRITE.items()
        ],
        "connections": {
            source: {"main": [[{"node": target, "type": "main", "index": 0}]]}
            for source, target in zip(chain, chain[1:], strict=False)
        },
    }
    ran = {name: [{"executionStatus": "success"}] for name in chain[: chain.index(head)]}
    if waited:
        ran[head] = [{"executionStatus": "waiting"}]
    record["data"]["resultData"]["runData"] = ran
    record["data"]["executionData"] = {
        "nodeExecutionStack": [{"node": {"name": head, "type": STOPPED_BEFORE_THE_WRITE[head][0]}}]
    }


@pytest.mark.parametrize("status", ["canceled", "crashed"])
async def test_a_cancelled_or_crashed_execution_is_a_failure_with_what_it_ran(status: str):
    """Walk 5 review, M1 and minor 1: n8n's own retry carries on such an execution too, from the
    block at the head of the progress it saved, and the blocks it ran are read the same way as a
    failure's."""
    n8n = FakeN8n()
    stopped_at(n8n, "45", status, "Make the changes")

    failed = await failures_for(n8n).failure(N8nExecutionId("45"))

    assert isinstance(failed, FailedExecution)
    assert failed.changed == ("Slack post",)
    assert failed.block is not None and failed.block["name"] == "Make the changes"
    assert failed.block["type"] == TYPE_OF["write"]
    assert not failed.waited
    assert failed.end == status


async def test_a_run_cancelled_while_n8n_s_own_block_ran_counts_that_block_as_run() -> None:
    """W7c review, M1: n8n saves no run data for the block it was running when it cancelled the
    execution (spike q2-slow-stopped.trim.json), so a cancelled post read as never having run."""
    n8n = FakeN8n()
    stopped_at(n8n, "45", "canceled", "Slack post")

    failed = await failures_for(n8n).failure(N8nExecutionId("45"))

    assert isinstance(failed, FailedExecution)
    assert failed.changed == ("Slack post",)
    assert failed.end == "canceled"


async def test_a_run_cancelled_while_it_waited_says_n8n_s_retry_would_pass_the_wait() -> None:
    """Spike, 4 Dec 2026, n8n 2.42.6: n8n's retry of an execution stopped while a block waited
    runs that block as if its wait had ended, with no answer, and goes on past it."""
    n8n = FakeN8n()
    stopped_at(n8n, "45", "canceled", "Ask an Approver", waited=True)

    failed = await failures_for(n8n).failure(N8nExecutionId("45"))

    assert isinstance(failed, FailedExecution) and failed.waited
    assert failed.block is not None and failed.block["name"] == "Ask an Approver"


async def test_a_failure_n8n_holds_no_workflow_for_can_t_say_what_it_ran() -> None:
    """Walk 5 review, minor 2: with no workflowData nobody can tell which of n8n's own blocks
    ran, so it is never read as none of them having run."""
    n8n = FakeN8n()
    n8n.execution("45", "error", failed=("Top stories", "Hacker News answered 503."))
    n8n.executions["45"]["data"]["resultData"]["runData"] = {
        "Slack post": [{"executionStatus": "success"}]
    }

    failed = await failures_for(n8n).failure(N8nExecutionId("45"))

    assert isinstance(failed, FailedExecution) and failed.changed is None


async def test_what_n8n_says_of_an_ended_execution_is_read_from_n8n_once():
    """Every read of a stopped run asks the retry check, which asks how its execution ended. An
    ended execution's record no longer changes, so n8n is asked once. One still going, or one
    n8n can't be read for, is asked again each time."""
    n8n = FakeN8n()
    n8n.execution("45", "error", failed=("Read release", "GitHub had a problem."))
    n8n.execution("46", "success")
    n8n.execution("47", "running")
    failures = failures_for(n8n)

    for _ in range(3):
        answers = [await failures.failure(N8nExecutionId(e)) for e in ("45", "46", "47")]
        assert isinstance(answers[0], FailedExecution) and answers[1:] == [None, StillRunning()]

    asked = {e: n8n.calls.count(f"GET /api/v1/executions/{e}") for e in ("45", "46", "47")}
    assert asked == {"45": 1, "46": 1, "47": 3}


@dataclass
class UnreadN8n(FakeN8n):
    """n8n while it restarts: it refuses the connection, or answers 503, for an execution."""

    refused: bool = True

    def handle(self, request: httpx.Request) -> httpx.Response:
        if "/executions/" not in request.url.path:
            return super().handle(request)
        if self.refused:
            raise httpx.ConnectError("n8n is restarting")
        return httpx.Response(503, json={"message": "n8n is starting"})


@pytest.mark.parametrize("refused", [True, False], ids=["connection-refused", "answered-503"])
async def test_a_failure_n8n_cannot_be_read_for_is_asked_again_not_refused(refused: bool) -> None:
    """A report whose failure n8n cannot be read for is answered with a retry, never with "n8n
    does not say this execution failed", which the block would not send again."""
    n8n = UnreadN8n(refused=refused)
    n8n.execution("45", "error", failed=("Read release", "GitHub had a problem."))
    assert isinstance(await failures_for(n8n).failure(N8nExecutionId("45")), TryLater)


async def test_a_draft_runs_by_hand_from_start_from_the_portal_with_our_item() -> None:
    """P7 Q3, body B: n8n ignores a bare item, so it goes as the trigger's task data."""
    n8n = FakeN8n()
    api = api_for(n8n)
    created = await api.create(DOCUMENT)
    item = {"nonce": "start_1", "kind": "test", "workflow_id": created.id}
    execution = await api.run_draft(created.id, item)
    [(workflow, body)] = n8n.draft_runs
    assert (workflow, execution) == (created.id, "301")
    assert body == {
        "triggerToStartFrom": {
            "name": "Start from the Portal",
            "data": {
                "startTime": 0,
                "executionTime": 0,
                "source": [],
                "data": {"main": [[{"json": item}]]},
            },
        }
    }


async def test_n8n_s_retry_is_taken_when_it_stops_or_is_still_running_and_refused_in_its_words():
    n8n = FakeN8n()
    api = api_for(n8n)
    assert await api.retry("45") is None
    n8n.retry_answer = "slow"
    assert await api.retry("46") == StillRetrying(), "the wait ran out, so it says nothing yet"
    n8n.retry_answer = "succeeded"
    refused = await api.retry("47")
    assert isinstance(refused, RetryRefused) and "succeeded" in refused.detail
    assert n8n.retries == ["45", "46", "47"]


async def test_the_key_stops_a_run_and_leaves_one_that_ended_or_is_gone() -> None:
    """n8n 2.42.6's public stop (POST /executions/{id}/stop) needs execution:stop. The platform
    stops an execution it refused (the Fable review of W9b, finding 1), and the simulation gateway
    a run still going before its copy is deleted."""
    n8n = FakeN8n()
    api = api_for(n8n)
    n8n.execution("45", "running")
    n8n.execution("46", "success")
    stopped = [await api.stop(execution) for execution in ("45", "46", "47")]
    assert stopped == [True, False, False]
    assert n8n.stops == ["45", "46", "47"]
    assert [n8n.executions[e]["status"] for e in ("45", "46")] == ["canceled", "success"]
    [asked] = n8n.key_requests
    assert "execution:stop" in asked["scopes"]
    assert set(asked["scopes"]) == set(PLATFORM_API_SCOPES)


async def test_the_key_deletes_an_ended_execution_and_leaves_a_running_one() -> None:
    """Test 20 (ADR 0061, amended 6 Dec 2026, B1). n8n 2.42.6's public delete
    (DELETE /executions/{id}) needs execution:delete. It answers 200 with the execution it
    deleted, 404 for one it no longer holds, and 400 for one still running, which stays."""
    n8n = FakeN8n()
    api = api_for(n8n)
    n8n.execution("45", "error")
    n8n.execution("46", "running")

    assert await api.delete_execution("45") is True
    assert await api.delete_execution("45") is False, "n8n no longer holds it"
    with pytest.raises(N8nError):
        await api.delete_execution("46")

    assert "45" not in n8n.executions and n8n.executions["46"]["status"] == "running"
    assert n8n.deletes == ["45", "45", "46"]
    [asked] = n8n.key_requests
    assert "execution:delete" in asked["scopes"]
    assert set(asked["scopes"]) == set(PLATFORM_API_SCOPES)


def test_only_the_ended_test_run_sweep_deletes_an_execution() -> None:
    """Test 20: the platform's key holds execution:delete for one use, the sweep that deletes an
    ended test run's execution once its record is kept."""
    src = Path(__file__).parents[1] / "src" / "platform_api"
    callers = sorted(
        path.relative_to(src).as_posix()
        for path in src.rglob("*.py")
        if "delete_execution(" in path.read_text(encoding="utf-8")
    )
    assert callers == ["orchestration/ended_tests.py", "orchestration/n8n.py"]


async def test_unpublish_takes_the_workflow_off_and_is_nothing_when_it_is_off() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    created = await api.create(DOCUMENT)
    await api.unpublish(created.id)
    assert not any(call.endswith("/unpublish") for call in n8n.calls), "nothing was published"
    await api.publish(created.id, created.version_id)
    await api.unpublish(created.id)
    held = await api.workflow(created.id)
    assert held is not None and held.active_version_id is None


async def test_write_can_leave_the_change_a_draft_for_a_workflow_that_is_off() -> None:
    n8n = FakeN8n()
    api = api_for(n8n)
    created = await api.create(DOCUMENT)
    written = await api.write(created.id, created.version_id, renamed, publish=False)
    assert isinstance(written, Written)
    held = await api.workflow(created.id)
    assert held is not None and (held.version_id, held.active_version_id) == (
        written.version_id,
        None,
    )


async def test_the_sweep_reads_an_execution_s_data_only_once_it_ended() -> None:
    """Every few seconds for each open run: the status alone, and the data, which n8n sends in
    full, only once it ended, for a failure's block and words and for what any end ran. The
    sweep then settles the run, so an ended execution is read whole once."""
    n8n = FakeN8n()
    n8n.execution("45", "running")
    n8n.execution("46", "success")
    n8n.execution("47", "error", failed=("Read release", "GitHub had a problem."))
    failures = failures_for(n8n)
    await failures.ended(N8nExecutionId("45"))
    assert await N8nExecutions(api_for(n8n)).landed(N8nExecutionId("46"))
    assert n8n.data_reads == []
    assert await failures.ended(N8nExecutionId("46")) == Finished(N8nExecutionId("46"), None)
    assert await failures.ended(N8nExecutionId("47")) == FailedExecution(
        N8nExecutionId("47"),
        RAN,
        "Read release",
        "GitHub had a problem.",
        READ_BLOCK,
        None,
        may_have_read=True,
    )
    assert n8n.data_reads == ["46", "47"]


async def test_the_platform_keeps_its_n8n_session_and_signs_in_again_only_when_it_ends() -> None:
    """n8n limits sign-ins to a few a minute, and the sweep and Turn it on read /rest often."""
    n8n = FakeN8n()
    api = api_for(n8n)
    created = await api.create(DOCUMENT)
    for _ in range(5):
        await api.publication_status(created.id)
    assert n8n.logins == 1
    n8n.session_ends = True
    status = await api.publication_status(created.id)
    assert (status.status, n8n.logins) == ("published", 2)


@pytest.mark.parametrize(
    ("recorded_in", "ready", "held_in", "answer"),
    [
        ("P-owner", True, "P-owner", True),
        ("P-owner", True, "P-alice", False),
        (None, True, "P-owner", False),
        ("P-owner", False, "P-owner", None),
        ("P-owner", True, None, False),
        ("P-owner", True, "unreadable", "try later"),
    ],
    ids=[
        "in-place",
        "moved-to-a-member",
        "recorded-before-projects",
        "bootstrap-failed",
        "gone",
        "n8n-unreadable",
    ],
)
async def test_a_platform_workflow_is_trusted_only_by_its_recorded_id_in_its_recorded_project(
    db: Database,
    postgres: PostgresUrls,
    recorded_in: str | None,
    ready: bool,
    held_in: str | None,
    answer: bool | str | None,
) -> None:
    """A report counts only from the error workflow bootstrap recorded, while n8n still holds it
    in the platform's project: never one a member made or was handed. While n8n cannot say, the
    report is asked again rather than taken as a report of nothing."""
    loaded = LoadedWorkflow(ERROR_WORKFLOW, "wf_errors", True, "abc", recorded_in)
    record_status(postgres.owner, ready=ready, detail="d", workflows=[loaded])
    n8n = FakeN8n()
    if held_in is not None:
        shared = [{"role": "workflow:owner", "projectId": held_in}]
        n8n.workflows["wf_errors"] = {"id": "wf_errors", "name": ERROR_WORKFLOW, "shared": shared}

    def answers(request: httpx.Request) -> httpx.Response:
        if held_in == "unreadable" and request.url.path == "/api/v1/workflows/wf_errors":
            raise httpx.ConnectError("n8n is restarting", request=request)
        return n8n.handle(request)

    owner = N8nOwner(OWNER_EMAIL, OWNER_PASSWORD)
    client = httpx.AsyncClient(transport=httpx.MockTransport(answers), base_url="http://n8n")
    workflows = N8nWorkflows(N8nApi("http://n8n", owner, client), db)
    recorded = (await workflows.platform_workflows()).get(ERROR_WORKFLOW)
    if answer is None:
        assert recorded is None, "a bootstrap that was not ready vouches for nothing"
        return
    assert recorded == PlatformWorkflow("wf_errors", recorded_in)
    assert recorded is not None
    placed = await workflows.in_place(recorded)
    if answer == "try later":
        assert isinstance(placed, TryLater)
    else:
        assert placed is answer
