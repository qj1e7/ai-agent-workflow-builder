"""Turn it on, pause, resume, delete and a new schedule for a use case n8n carries in a workflow of
its own (ENGINE-PLAN 2.4 and 2.5): the Portal says On only once n8n has every trigger live, the
person who turned it on is its publisher, and n8n runs exactly the version the records hold."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from platform_api.builder import Builder
from platform_api.builder.cards import VERSION_CHECKER_ID
from platform_api.builder.deploys import HeldNow
from platform_api.builder.http import UseCaseView
from platform_api.builder.n8n_draft import N8nNotReady, NotSafe
from platform_api.builder.service import DeployedVersion
from platform_api.db import Database, hold_workflow
from platform_api.orchestration import (
    AgentToRun,
    N8nTarget,
    Publisher,
    RunSpec,
    next_run,
)
from platform_api.orchestration.n8n import N8nWorkflows
from platform_api.orchestration.n8n_calls import ExecutionFacts, NewRun, decide_link
from platform_api.shared import Principal, Role, UseCaseId, UserId
from tests.conftest import PostgresUrls
from tests.fake_n8n import FakeN8n
from tests.support import ALICE, NOW, SPEC
from tests.test_builder_lifecycle import Lab, ModelConnected
from tests.test_checks_before_deploy import FakePlaces
from tests.test_drafted_workflows import HELD
from tests.test_n8n_api import Sleeps, api_for
from tests.test_n8n_builder import (
    BODY,
    ERROR_WORKFLOW,
    WRITES,
    N8nLab,
    as_linked,
    lab,
    with_n8n,
)

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

SINGAPORE = ZoneInfo("Asia/Singapore")
NEVER_LIVE = ["in_progress"] * 200
MONDAY_NINE = {"day": "monday", "at": "09:00"}


class Workflows(N8nWorkflows):
    """The real store on a fake n8n, whose waits take no time."""

    def __init__(self, n8n: FakeN8n, db: Database) -> None:
        super().__init__(api_for(n8n, Sleeps()), db)

    async def error_workflow_id(self) -> str | None:
        return ERROR_WORKFLOW


@pytest.fixture
async def own(lab: Lab) -> AsyncIterator[N8nLab]:
    n8n = FakeN8n()
    with_n8n(lab, Workflows(n8n, lab.h.db))
    yield N8nLab(lab, n8n)


@pytest.fixture
async def ran(lab: Lab) -> AsyncIterator[N8nLab]:
    """As `own`, with each view reading the workflow's runs."""
    n8n = FakeN8n()
    with_n8n(lab, Workflows(n8n, lab.h.db), runs=True)
    yield N8nLab(lab, n8n)


async def made(own: N8nLab, on: bool = False, **changes: Any) -> tuple[str, str]:
    """Set up, then moved into the platform's n8n by Deploy to live with approval off: on when
    `on`, else a draft there while its test run runs."""
    body = {**BODY, **changes}
    use_case_id = await (own.deployed(body) if on else own.moved(body))
    row = await own.row(
        "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert row is not None
    return use_case_id, row["n8n_workflow_id"]


async def deploy_turns_on(own: N8nLab, use_case_id: str, user: str = "alice") -> Any:
    """Deploy to live's last step, once its test passed: the version it moved goes on in the
    name of `user`, who pressed (ADR 0061). The Turn on route refuses a draft."""
    row = await version_row(own, use_case_id, 1)
    person = Principal(UserId(user), frozenset({Role.OPERATOR}), user.capitalize())
    return await own.lab.builder.turn_on_deployed(
        use_case_id, person, DeployedVersion(1, row["n8n_version_id"])
    )


async def version_row(own: N8nLab, use_case_id: str, version: int) -> dict[str, Any]:
    row = await own.row(
        "SELECT n8n_version_id, published_by, published_in, document"
        " FROM builder.use_case_versions WHERE use_case_id = %s AND version = %s",
        use_case_id,
        version,
    )
    assert row is not None
    return row


async def move(own: N8nLab, action: str, use_case_id: str, user: str = "alice") -> Any:
    return await own.lab.move(user, action, use_case_id)


async def test_safety_turn_it_on_says_on_only_once_n8n_has_every_trigger_live(own: N8nLab):
    use_case_id, workflow_id = await made(own)
    assert (await move(own, "turn-on", use_case_id)).status_code == 409, "only Deploy to live"
    own.n8n.publishing = ["in_progress", "in_progress"]
    turned_on = await deploy_turns_on(own, use_case_id, "carol")
    assert isinstance(turned_on, UseCaseView), turned_on
    assert own.n8n.publishing == [], "it waited until n8n read published"
    view = turned_on.model_dump(mode="json")
    assert (view["state"], view["version"]) == ("on", 1)
    first = await version_row(own, use_case_id, 1)
    assert own.n8n.workflows[workflow_id]["activeVersionId"] == first["n8n_version_id"]
    assert (first["published_by"], first["published_in"]) == ("carol", "portal")
    shown = datetime.fromisoformat(view["next_run_at"])
    assert shown == next_run(
        first["document"], workflow_id, shown - timedelta(days=1), SINGAPORE.key
    )
    assert (shown.astimezone(SINGAPORE).hour, shown.astimezone(SINGAPORE).minute) == (8, 0)

    again = await move(own, "turn-on", use_case_id)
    assert again.json()["state"] == "on", "turning it on again changes nothing"


async def test_a_live_workflow_says_what_it_does_in_its_card_s_words(own: N8nLab):
    use_case_id, _ = await made(own, on=True)
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    said = "".join(f"“{s['text']}”" if s["quoted"] else s["text"] for s in view["in_short"])
    assert said == IN_SHORT


IN_SHORT = (
    "Every day at 8:00, it reads GitHub “langchain-ai/langgraph” and Jira “MOCK”. It can create"
    " Jira tickets in “MOCK”, each after approval. It changes nothing else."
)


async def missed_of(own: N8nLab, use_case_id: str) -> tuple[int, int, int] | None:
    """How many runs it missed, and the days of the first and last, in Singapore."""
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    missed = view["missed_runs"]
    if missed is None:
        return None
    first, last = (
        datetime.fromisoformat(missed[at]).astimezone(SINGAPORE) for at in ("first_at", "last_at")
    )
    assert (first.hour, last.hour) == (8, 8), "its schedule's time, every day at 8:00"
    return (missed["count"], first.day, last.day)


async def test_a_time_its_schedule_started_no_run_is_a_missed_run(ran: N8nLab):
    """Made on 3 Nov at 10:14 in Singapore, after that day's 8:00."""
    own = ran
    use_case_id, _ = await made(own, on=True)
    assert await missed_of(own, use_case_id) is None
    own.lab.h.advance(timedelta(days=2, hours=1))
    assert await missed_of(own, use_case_id) == (2, 4, 5), "4 and 5 Nov at 8:00"

    now = own.lab.h.clock["now"]
    spec = replace(SPEC, use_case_id=UseCaseId(use_case_id))
    own.lab.h.clock["now"] = datetime(2026, 11, 4, 8, 1, tzinfo=SINGAPORE)
    await own.lab.h.orchestrator.start_run(spec, ALICE, "Run now, 4 Nov")
    own.lab.h.clock["now"] = datetime(2026, 11, 5, 8, 3, tzinfo=SINGAPORE)
    await own.lab.h.orchestrator.start_run(replace(spec, trigger="schedule"), ALICE, "5 Nov")
    own.lab.h.clock["now"] = now
    assert await missed_of(own, use_case_id) == (1, 4, 4), "only a run its schedule started"

    await move(own, "pause", use_case_id)
    assert await missed_of(own, use_case_id) is None, "a paused workflow misses nothing"
    own.lab.h.advance(timedelta(days=1))
    await move(own, "resume", use_case_id)
    assert await missed_of(own, use_case_id) is None, "nothing from before it was resumed"
    own.lab.h.advance(timedelta(days=1))
    assert await missed_of(own, use_case_id) == (1, 7, 7)


async def test_safety_turn_it_on_stays_a_draft_when_n8n_never_has_its_triggers_live(own: N8nLab):
    use_case_id, workflow_id = await made(own)
    own.n8n.publishing = list(NEVER_LIVE)
    refused = await deploy_turns_on(own, use_case_id)
    assert isinstance(refused, N8nNotReady), refused
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (view["state"], view["next_run_at"]) == ("draft", None)
    assert own.n8n.workflows[workflow_id]["activeVersionId"] is None, "taken off again"
    assert (await version_row(own, use_case_id, 1))["published_in"] is None


async def test_safety_a_trigger_still_moving_is_not_live(own: N8nLab):
    """Ask for a yes counts as a trigger in n8n's publication status (P7 Q19)."""
    use_case_id, _ = await made(own)
    own.n8n.publishing = ["published with a trigger pending"] * 200
    refused = await deploy_turns_on(own, use_case_id)
    assert isinstance(refused, N8nNotReady), refused


async def test_set_up_on_is_published_once_n8n_has_it_live(own: N8nLab):
    use_case_id, workflow_id = await made(own, on=True)
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert view["state"] == "on"
    first = await version_row(own, use_case_id, 1)
    assert own.n8n.workflows[workflow_id]["activeVersionId"] == first["n8n_version_id"]
    assert first["published_by"] == "alice"


async def test_pause_takes_it_off_in_n8n_and_resume_puts_the_same_version_back(own: N8nLab):
    use_case_id, workflow_id = await made(own, on=True)
    live = own.n8n.workflows[workflow_id]["activeVersionId"]
    paused = await move(own, "pause", use_case_id)
    assert (paused.status_code, paused.json()["state"]) == (200, "paused")
    assert own.n8n.workflows[workflow_id]["activeVersionId"] is None
    resumed = await move(own, "resume", use_case_id)
    assert (resumed.status_code, resumed.json()["state"]) == (200, "on")
    assert own.n8n.workflows[workflow_id]["activeVersionId"] == live


async def test_delete_removes_it_from_n8n_and_restore_saves_it_there_again(own: N8nLab):
    """D7: archived, which unpublishes, then deleted with its executions. Restoring saves the
    version in use as a new n8n workflow from the one the platform kept, and puts it live."""
    use_case_id, workflow_id = await made(own, on=True)
    kept = (await version_row(own, use_case_id, 1))["document"]
    assert (await move(own, "delete", use_case_id)).status_code == 200
    assert workflow_id not in own.n8n.workflows
    removed = [c for c in own.n8n.calls if c.endswith((f"{workflow_id}/archive", workflow_id))]
    assert removed[-2:] == [
        f"POST /api/v1/workflows/{workflow_id}/archive",
        f"DELETE /api/v1/workflows/{workflow_id}",
    ]
    restored = await move(own, "restore", use_case_id)
    assert (restored.status_code, restored.json()["state"]) == (200, "on"), restored.text
    [again] = own.n8n.workflows
    first = await version_row(own, use_case_id, 1)
    assert own.n8n.workflows[again]["activeVersionId"] == first["n8n_version_id"]
    assert [n["name"] for n in first["document"]["nodes"]] == [n["name"] for n in kept["nodes"]]


async def test_a_new_schedule_of_a_workflow_that_is_on_is_published_in_n8n_and_undone(
    own: N8nLab,
):
    use_case_id, workflow_id = await made(own, on=True)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call("carol", "PUT", path, {**MONDAY_NINE, "expected_version": 1})
    assert saved.status_code == 200, saved.text
    view = saved.json()
    assert view["version"] == 2
    second = await version_row(own, use_case_id, 2)
    held = own.n8n.workflows[workflow_id]
    assert held["activeVersionId"] == second["n8n_version_id"] == held["versionId"]
    assert (second["published_by"], second["published_in"]) == ("carol", "portal")
    [rule] = [n["parameters"]["rule"] for n in held["nodes"] if n["name"] == "Mon 9:00"]
    assert rule == {"interval": [{"field": "weeks", "triggerAtDay": [1], "triggerAtHour": 9,
                                  "triggerAtMinute": 0}]}  # fmt: skip
    shown = datetime.fromisoformat(view["next_run_at"]).astimezone(SINGAPORE)
    assert (shown.weekday(), shown.hour, shown.minute) == (0, 9, 0)

    undone = await own.lab.call(
        "alice", "POST", f"/api/v1/use-cases/{use_case_id}/versions/2/undo", {"via": "page"}
    )
    assert undone.status_code == 200, undone.text
    third = await version_row(own, use_case_id, 3)
    assert own.n8n.workflows[workflow_id]["activeVersionId"] == third["n8n_version_id"]
    names = {n["name"] for n in own.n8n.workflows[workflow_id]["nodes"]}
    assert "Daily 8:00" in names and "Mon 9:00" not in names


async def test_a_new_schedule_of_a_draft_stays_a_draft_in_n8n(own: N8nLab):
    use_case_id, workflow_id = await made(own)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call(
        "alice", "PUT", path, {"day": "friday", "at": "17:30", "expected_version": 1}
    )
    assert saved.status_code == 200, saved.text
    held = own.n8n.workflows[workflow_id]
    assert held["activeVersionId"] is None
    first = await version_row(own, use_case_id, 1)
    assert first["n8n_version_id"] == held["versionId"]
    assert "Fri 17:30" in {n["name"] for n in first["document"]["nodes"]}
    versions = await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")
    listed = versions.json()["versions"]
    assert [(v["version"], v["running"]) for v in listed] == [(1, False)], "a draft runs nothing"


async def test_a_change_made_in_n8n_since_is_never_saved_over(own: N8nLab):
    use_case_id, workflow_id = await made(own, on=True)
    own.n8n.edit(workflow_id)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call("alice", "PUT", path, {**MONDAY_NINE, "expected_version": 1})
    assert saved.status_code == 409
    assert saved.json()["detail"] == "Changed again since, in n8n. Nothing was saved."
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert view["version"] == 1


CHANGED_SINCE_OPENED = {"detail": "Changed since you opened it. Nothing was saved."}


async def test_a_schedule_saved_from_an_old_read_is_refused_and_publishes_nothing(own: N8nLab):
    """Carol saved Mondays after Alice's page read version 1. Alice's save from that read
    changes nothing anywhere, so Carol's change stands. Saved from the version in use, it goes."""
    use_case_id, workflow_id = await made(own, on=True)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    carols = {"day": "monday", "at": "09:00", "expected_version": 1}
    assert (await own.lab.call("carol", "PUT", path, carols)).status_code == 200
    in_n8n = deepcopy(own.n8n.workflows[workflow_id])

    alices = {"day": "friday", "at": "17:30", "expected_version": 1}
    stale = await own.lab.call("alice", "PUT", path, alices)

    assert (stale.status_code, stale.json()) == (409, CHANGED_SINCE_OPENED)
    assert own.n8n.workflows[workflow_id] == in_n8n, "nothing was written to n8n"
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (view["version"], view["schedule"]["day"], view["schedule"]["owner_name"]) == (
        2,
        "monday",
        "Carol",
    )
    versions = await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")
    assert [v["version"] for v in versions.json()["versions"]] == [2, 1]

    fresh = await own.lab.call("alice", "PUT", path, {**alices, "expected_version": 2})
    assert fresh.status_code == 200, fresh.text
    assert (fresh.json()["version"], fresh.json()["schedule"]["owner_name"]) == (3, "Alice")


async def test_a_held_schedule_names_no_next_run_until_another_operator_takes_it_over(
    own: N8nLab,
):
    use_case_id, _ = await made(own, on=True)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    monday = {"day": "monday", "at": "09:00", "expected_version": 1}
    assert (await own.lab.call("carol", "PUT", path, monday)).status_code == 200
    assert (await own.lab.call("alice", "DELETE", "/api/v1/people/carol")).status_code == 204

    held = (await own.lab.call("bob", "GET", f"/api/v1/use-cases/{use_case_id}")).json()

    assert (held["state"], held["next_run_at"], held["schedule"]["held"]) == (
        "on",
        None,
        "owner_removed",
    )
    taken = await own.lab.call("alice", "PUT", path, {**monday, "expected_version": 2})
    assert taken.status_code == 200, taken.text
    view = taken.json()
    assert (view["schedule"]["held"], view["schedule"]["owner_name"]) == (None, "Alice")
    shown = datetime.fromisoformat(view["next_run_at"]).astimezone(SINGAPORE)
    assert (shown.weekday(), shown.hour, shown.minute) == (0, 9, 0)


async def test_a_held_schedule_misses_no_run_once_taken_over_with_the_same_times(ran: N8nLab):
    """Held, a schedule starts no run, so Alice's save of the same times, which makes no new
    version, starts its count of missed runs again (review of #624)."""
    own = ran
    use_case_id, _ = await made(own, on=True)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    monday = {"day": "monday", "at": "09:00", "expected_version": 1}
    assert (await own.lab.call("carol", "PUT", path, monday)).status_code == 200
    assert (await own.lab.call("alice", "DELETE", "/api/v1/people/carol")).status_code == 204
    own.lab.h.advance(timedelta(days=7))

    taken = await own.lab.call("alice", "PUT", path, {**monday, "expected_version": 2})

    assert taken.status_code == 200, taken.text
    assert (taken.json()["version"], taken.json()["schedule"]["held"]) == (2, None)
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert view["missed_runs"] is None, "Mon 9 Nov fell while it was held"
    own.lab.h.advance(timedelta(days=7))
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert view["missed_runs"]["count"] == 1, "Mon 16 Nov, after Alice took it over"


CAROL_BACK = {
    "email": "carol@example.test",
    "display": "Carol",
    "operator": True,
    "approver": False,
}
HOLDS: dict[str, tuple[str, str, tuple[Any, ...], tuple[Any, ...]]] = {
    "the Operator role": (
        "Alice",
        "bob",
        ("PUT", "/api/v1/people/alice/operator", {"operator": False}),
        ("PUT", "/api/v1/people/alice/operator", {"operator": True}),
    ),
    "the People list": (
        "Carol",
        "alice",
        ("DELETE", "/api/v1/people/carol"),
        ("POST", "/api/v1/people", CAROL_BACK),
    ),
}


@pytest.mark.parametrize("left", list(HOLDS))
async def test_a_hold_its_owner_ends_misses_no_run_that_fell_while_it_was_held(
    ran: N8nLab, left: str
):
    """The owner's schedule is held while they have left `left`, and starts no run. Once they are
    back, the runs it held aren't missed runs, so n8n isn't blamed for them (review of #624)."""
    own = ran
    owner, admin, leaves, comes_back = HOLDS[left]
    use_case_id, _ = await made(own, on=True)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    monday = {"day": "monday", "at": "09:00", "expected_version": 1}
    assert (await own.lab.call(owner.lower(), "PUT", path, monday)).status_code == 200
    gone = await own.lab.call(admin, *leaves)
    assert gone.status_code in (200, 204), gone.text
    own.lab.h.advance(timedelta(days=7))

    back = await own.lab.call(admin, *comes_back)

    assert back.status_code in (200, 201), back.text
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (view["schedule"]["held"], view["schedule"]["owner_name"]) == (None, owner)
    assert view["missed_runs"] is None, "Mon 9 Nov fell while it was held"
    own.lab.h.advance(timedelta(days=7))
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert view["missed_runs"]["count"] == 1, "Mon 16 Nov, after its owner came back"


async def test_a_run_carries_its_workflow_and_where_its_trigger_listens(own: N8nLab):
    use_case_id, workflow_id = await made(own, on=True)
    spec = await own.lab.builder.run_spec_for(UseCaseId(use_case_id))
    assert isinstance(spec, RunSpec)
    document = (await version_row(own, use_case_id, 1))["document"]
    [hook] = [n["webhookId"] for n in document["nodes"] if n["name"] == "Start from the Portal"]
    assert spec.n8n == N8nTarget(workflow_id, hook)


async def test_the_card_a_use_case_pinned_runs_not_the_newest(own: N8nLab):
    facts = own.facts()
    values = {"GitHub repository": "acme/planted", "Jira project": "MOCK"}
    newest = await facts.agent_run(VERSION_CHECKER_ID, values)
    assert isinstance(newest, AgentToRun)
    pinned_card = newest.card_run.card.model_copy(update={"version": 7})
    pinned = await facts.agent_run(VERSION_CHECKER_ID, values, pinned_card)
    assert isinstance(pinned, AgentToRun) and pinned.card_run.card.version == 7


async def test_safety_the_person_who_turned_it_on_owns_its_scheduled_runs(own: N8nLab):
    """D5: a Portal publish is the Portal person who acted, never n8n's owner account. Alice set
    it up and Carol turned it on, so its scheduled runs are Carol's work, which they can never
    approve."""
    created = await own.create()
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    await own.planner.approval_off()
    assert (await own.planner.press(use_case_id, user="carol")).status_code == 200
    await own.planner.work()
    workflow_id = (
        await own.row(
            "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s", use_case_id
        )
        or {}
    )["n8n_workflow_id"]
    version_id = (await version_row(own, use_case_id, 1))["n8n_version_id"]
    ran = await as_linked(own.lab.h.db, own.facts(), workflow_id, version_id)
    assert ran is not None and ran.deployed is not None
    assert (ran.publisher, ran.deployed.by) == (Publisher(UserId("carol")), "carol")
    fired = ExecutionFacts(workflow_id, "trigger", None, None, version_id)
    assert decide_link(fired, None, None, ran, NOW) == NewRun(UserId("carol"), "schedule")


async def regrade(own: N8nLab, use_case_id: str, grade: str) -> None:
    """What a later sweep would store, having graded the version again (E6)."""
    async with own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET grade = %s WHERE use_case_id = %s",
            (grade, use_case_id),
        )


async def test_safety_only_a_version_that_can_run_ever_goes_live(own: N8nLab):
    use_case_id, workflow_id = await made(own, on=True)
    assert (await move(own, "pause", use_case_id)).status_code == 200
    await regrade(own, use_case_id, "cant_run")
    refused = await move(own, "resume", use_case_id)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "This version did not pass the safety check, so it cannot be turned on.",
    )
    assert own.n8n.workflows[workflow_id]["activeVersionId"] is None
    view = (await own.lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert view["state"] == "paused"

    draft_id, draft_workflow = await made(own)
    await regrade(own, draft_id, "cant_run")
    assert isinstance(await deploy_turns_on(own, draft_id), NotSafe)
    assert own.n8n.workflows[draft_workflow]["activeVersionId"] is None


@asynccontextmanager
async def pool_of_two(
    own: N8nLab, postgres: PostgresUrls
) -> AsyncIterator[tuple[Database, Builder]]:
    """The builder as the platform wires it, with every check before going live, on a database
    whose pools hold two connections each."""
    small = Database(postgres.contexts, pool_size=2)
    await small.open()
    try:
        yield (
            small,
            Builder(
                small,
                own.lab.h.orchestrator,
                own.lab.app.state.watchlist,
                "https://portal.example",
                ModelConnected(),
                n8n=Workflows(own.n8n, small),
                writes=WRITES,
                systems=HeldNow(HELD),
                places=FakePlaces(),
            ),
        )
    finally:
        await small.close()


@asynccontextmanager
async def lock_held(own: N8nLab, use_case_id: str) -> AsyncIterator[asyncio.Event]:
    """The workflow's lock, held on a connection of another pool, as a press waiting on a slow
    n8n holds it, until the test sets the event."""
    taken, release = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        async with own.lab.h.db.transaction("builder") as uow:
            await hold_workflow(uow.conn, use_case_id, alone=True)
            taken.set()
            await release.wait()

    holder = asyncio.create_task(hold())
    await asyncio.wait_for(taken.wait(), 5)
    try:
        yield release
    finally:
        release.set()
        await holder


async def waiting_for_locks(own: N8nLab, count: int) -> None:
    """Until `count` connections wait in PostgreSQL for a workflow's lock."""
    async with asyncio.timeout(5):
        while True:
            row = await own.row(
                "SELECT count(*) AS n FROM pg_locks WHERE locktype = %s AND NOT granted",
                "advisory",
            )
            if row is not None and row["n"] == count:
                return
            await asyncio.sleep(0.02)


async def test_a_press_that_holds_the_lock_needs_no_second_connection(
    own: N8nLab, postgres: PostgresUrls
):
    """#495: under the DAST scan, the press that held a workflow's lock, a resume, waited for a
    second connection to read the agent library before it went live, while the requests waiting
    for that lock held every other connection. Nothing moved for 30 seconds at a time, and every
    route and worker that needed the database failed for 4 minutes. The press now reads on the
    connection it holds."""
    use_case_id, workflow_id = await made(own, on=True)
    async with pool_of_two(own, postgres) as (small, builder):
        assert isinstance(await builder.pause_use_case(use_case_id, ALICE), UseCaseView)

        async def starts_a_run() -> None:
            # Holds a connection while it waits for the lock, as a run's start does.
            async with small.transaction("builder") as uow:
                await hold_workflow(uow.conn, use_case_id, alone=False)

        async with lock_held(own, use_case_id) as release:
            resuming = asyncio.create_task(builder.resume_use_case(use_case_id, ALICE))
            await waiting_for_locks(own, 1)
            starting = asyncio.create_task(starts_a_run())
            await waiting_for_locks(own, 2)
            release.set()
            resumed = await asyncio.wait_for(resuming, 10)
            await asyncio.wait_for(starting, 10)

    assert isinstance(resumed, UseCaseView), resumed
    assert resumed.state == "on"
    assert own.n8n.workflows[workflow_id]["activeVersionId"] is not None


async def test_presses_waiting_their_turn_leave_the_pool_to_everyone_else(
    own: N8nLab, postgres: PostgresUrls
):
    """#495: each press of pause, resume, Turn on and Restore took a connection, then waited for
    the workflow's lock with it, so a few presses on one workflow used up the pool. They now wait
    their turn first, as Deploy to live's presses do (I20), and other requests still get one."""
    use_case_id, _ = await made(own, on=True)
    async with (
        pool_of_two(own, postgres) as (_, builder),
        lock_held(own, use_case_id) as release,
    ):
        presses = [
            asyncio.create_task(
                (builder.resume_use_case if turn % 2 else builder.pause_use_case)(
                    use_case_id, ALICE
                )
            )
            for turn in range(6)
        ]
        await waiting_for_locks(own, 1)
        await asyncio.sleep(0.2)
        listed = await asyncio.wait_for(builder.list_cards(), 5)
        release.set()
        moved = await asyncio.wait_for(asyncio.gather(*presses), 10)

    assert listed.cards, "another request got a connection while the presses waited"
    assert all(isinstance(each, UseCaseView) for each in moved), moved
