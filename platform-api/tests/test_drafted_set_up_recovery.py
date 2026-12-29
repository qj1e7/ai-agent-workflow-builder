"""What happens after a yes to deploy a drafted workflow, when anything goes wrong (the step 6
safety review, S1 to S3 and N2 to N4). The move into n8n is idempotent on the deploy's own id, a
move that can't finish never strands the drafted workflow, and the approval page and its route
never take a yes the platform wouldn't deploy."""

from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import timedelta
from typing import Any

import httpx
import pytest

from platform_api.builder.drafted_workflows import CHANGED, FLAGGED_NOW
from platform_api.builder.n8n_facts import BuilderWorkflowFacts
from platform_api.db import Database, json
from platform_api.orchestration import (
    GITHUB_RELEASES,
    KnownOptions,
    N8nError,
    N8nWorkflow,
    NotKeptAsSent,
    SavedDraft,
)
from platform_api.orchestration.n8n import N8nWorkflows
from tests.test_drafted_workflows import Facts, Lab, N8n, lab

pytestmark = pytest.mark.anyio

__all__ = ["lab"]


async def page(lab: Lab, approval_id: str, user: str = "bob") -> dict[str, Any]:
    r = await lab.call(user, "GET", f"/api/v1/deploy-approvals/{approval_id}")
    assert r.status_code == 200, r.text
    return r.json()


async def decide(
    lab: Lab, approval_id: str, user: str = "bob", verdict: str = "approve"
) -> httpx.Response:
    digest = (await page(lab, approval_id, user))["digest"]
    body: dict[str, Any] = {"verdict": verdict, "digest": digest}
    if verdict == "decline":
        body["reason"] = "Not needed"
    return await lab.call(user, "POST", f"/api/v1/deploy-approvals/{approval_id}/decisions", body)


async def sent(lab: Lab) -> tuple[str, str]:
    drafted_id = (await lab.start())["drafted_id"]
    approval = (await lab.deploy(drafted_id, 2)).json()["approval"]
    return drafted_id, approval["approval_id"]


async def change(
    lab: Lab, drafted_id: str, revision: int, replace_approval_id: str | None = None
) -> httpx.Response:
    body = {
        "words": "post at 10:00 instead",
        "revision": revision,
        "replace_approval_id": replace_approval_id,
    }
    return await lab.call("alice", "POST", f"/api/v1/drafted-workflows/{drafted_id}/changes", body)


async def laid_out(lab: Lab, drafted_id: str) -> dict[str, Any]:
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT document FROM builder.drafted_revisions WHERE drafted_id = %s",
                (drafted_id,),
            )
        ).fetchone()
    assert row is not None
    return dict(row["document"])


async def retried(lab: Lab, db: Database, times: int = 8) -> None:
    assert lab.deploys is not None
    for later in range(times):
        await lab.approvals.work_once(db.clock() + timedelta(minutes=10 * later))
        await lab.deploys.work_once(db.clock() + timedelta(minutes=10 * later))


async def test_after_a_refused_move_the_draft_can_be_changed_or_deployed_again(lab: Lab):
    lab.n8n.changes_it = True
    drafted_id, approval_id = await sent(lab)
    assert (await decide(lab, approval_id)).status_code == 201
    await lab.work()
    refused = await lab.read(drafted_id)

    assert refused["state"] == "draft"
    assert (refused["deploy"]["state"], refused["deploy"]["words"]) == ("failed", CHANGED)
    assert refused["can_deploy"] is True
    again = await lab.deploy(drafted_id, 2)
    assert (again.status_code, again.json()["state"]) == (200, "waiting")
    assert (await change(lab, drafted_id, 2, approval_id)).status_code == 409
    fresh = again.json()["approval"]["approval_id"]
    assert (await lab.read(drafted_id))["approval"]["approval_id"] == fresh
    assert (await change(lab, drafted_id, 2, fresh)).status_code == 202


async def test_a_yes_that_lands_before_a_new_revision_replaces_it_blocks_nothing(lab: Lab):
    drafted_id, approval_id = await sent(lab)

    @asynccontextmanager
    async def too_late(approval_id: str, drafted_id: str, revision: int) -> AsyncGenerator[bool]:
        yield True

    lab.approvals.replacing_request = too_late  # type: ignore[method-assign]
    assert (await change(lab, drafted_id, 2, approval_id)).status_code == 202
    await lab.drafted.settle()
    assert (await decide(lab, approval_id)).status_code == 201
    await lab.work()

    assert lab.n8n.saved == [], "nothing is deployed for a revision that is not the newest"
    assert (await change(lab, drafted_id, 3)).status_code == 202
    await lab.drafted.settle()
    assert (await lab.deploy(drafted_id, 4)).json()["state"] == "waiting"


class NoProjects(Facts):
    """The team's allowed Jira projects, emptied after the draft was sent."""

    async def known(self) -> KnownOptions:
        return KnownOptions(frozenset(), {}, {}, {})


async def test_a_stop_under_today_s_rules_takes_approve_away_and_refuses_a_direct_yes(lab: Lab):
    drafted_id, approval_id = await sent(lab)
    lab.drafted._facts = NoProjects()  # type: ignore[attr-defined]

    seen = await page(lab, approval_id)
    yes = await decide(lab, approval_id)

    assert seen["report"]["flags"]
    assert seen["you_can_decide"] is False
    assert seen["why_not"] == FLAGGED_NOW
    assert (yes.status_code, yes.json()["detail"]) == (403, seen["why_not"])
    await lab.approvals.work_once()
    assert lab.n8n.saved == []
    assert (await lab.read(drafted_id))["state"] == "waiting"


async def test_the_same_yes_again_answers_200_with_the_decision_recorded_before(lab: Lab):
    _, approval_id = await sent(lab)

    first = await decide(lab, approval_id)
    again = await decide(lab, approval_id)

    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["approval"]["status"] == "approved"


class DiesAfterCreate(N8n):
    """n8n created the workflow, and then the platform's process died: before it could record
    n8n's id, or after."""

    def __init__(self, recorded: bool) -> None:
        super().__init__()
        self.dies = True
        self.recorded = recorded

    async def save_draft(
        self,
        document: Mapping[str, Any],
        created: Callable[[str], Awaitable[None]] | None = None,
    ) -> SavedDraft:
        if not self.dies:
            return await super().save_draft(document, created)
        self.dies = False
        await super().save_draft(document, created if self.recorded else None)
        raise RuntimeError("the process died")


class ReadBackFails(N8n):
    """n8n created the workflow, then answered the read-back with a 502. save_draft removes
    what it created and raises."""

    def __init__(self) -> None:
        super().__init__()
        self.fails = True

    async def save_draft(
        self,
        document: Mapping[str, Any],
        created: Callable[[str], Awaitable[None]] | None = None,
    ) -> SavedDraft:
        saved = await super().save_draft(document, created)
        if self.fails:
            self.fails = False
            await self.remove(saved.workflow_id)
            raise N8nError("GET /workflows/wf1 failed", 502)
        return saved


def with_n8n(lab: Lab, n8n: N8n) -> None:
    lab.n8n = n8n
    lab.drafted._n8n = n8n  # type: ignore[attr-defined]


@pytest.mark.parametrize("recorded", [True, False], ids=["id recorded", "before the record"])
async def test_after_a_crash_the_retry_adopts_the_copy_n8n_made_and_creates_no_second(
    lab: Lab, db: Database, recorded: bool
):
    with_n8n(lab, DiesAfterCreate(recorded))
    drafted_id, approval_id = await sent(lab)
    assert (await decide(lab, approval_id)).status_code == 201

    await retried(lab, db)

    after = await lab.read(drafted_id)
    assert after["deploy"]["state"] == "on"
    assert (len(lab.n8n.saved), lab.n8n.removed) == (1, [])
    [use_case] = await lab.use_cases()
    assert use_case["n8n_workflow_id"] == "wf1"


async def test_a_read_back_error_is_tried_again_and_never_refused_as_changed(
    lab: Lab, db: Database
):
    with_n8n(lab, ReadBackFails())
    drafted_id, approval_id = await sent(lab)
    assert (await decide(lab, approval_id)).status_code == 201

    await retried(lab, db)

    after = await lab.read(drafted_id)
    assert after["deploy"]["state"] == "on"
    assert lab.n8n.removed == ["wf1"]
    assert list(lab.n8n.held) == ["wf2"]


async def test_a_copy_left_by_an_earlier_try_that_differs_from_the_approved_one_is_removed(
    lab: Lab, db: Database
):
    with_n8n(lab, DiesAfterCreate(recorded=False))
    drafted_id, approval_id = await sent(lab)
    assert (await decide(lab, approval_id)).status_code == 201
    await lab.work()
    left = lab.n8n.held["wf1"]
    other = deepcopy(left.document)
    other["settings"]["timezone"] = "UTC"
    lab.n8n.held["wf1"] = N8nWorkflow("wf1", "v1", None, other, None)

    await retried(lab, db)

    assert lab.n8n.removed == ["wf1"]
    assert (await lab.read(drafted_id))["deploy"]["state"] == "on"
    [use_case] = await lab.use_cases()
    assert use_case["n8n_workflow_id"] == "wf2"


async def test_a_copy_left_under_a_move_that_gave_up_is_taken_when_it_is_pressed_again(
    lab: Lab, db: Database
):
    n8n = DiesAfterCreate(recorded=True)
    with_n8n(lab, n8n)
    drafted_id, first = await sent(lab)
    assert (await decide(lab, first)).status_code == 201
    await lab.work()
    n8n.down = True
    await retried(lab, db, 9)
    assert (await lab.read(drafted_id))["deploy"]["stuck"] is True
    n8n.down = False
    pressed = await lab.deploy(drafted_id, 2)
    assert pressed.json()["approval"]["approval_id"] == first, "the same deploy, no new yes"

    await retried(lab, db)

    assert (await lab.read(drafted_id))["deploy"]["state"] == "on"
    assert (len(n8n.saved), n8n.removed, list(n8n.held)) == (1, [], ["wf1"])
    [use_case] = await lab.use_cases()
    assert use_case["n8n_workflow_id"] == "wf1"


async def test_a_look_alike_in_a_member_s_space_is_neither_adopted_nor_removed(
    lab: Lab, db: Database
):
    with_n8n(lab, DiesAfterCreate(recorded=False))
    drafted_id, approval_id = await sent(lab)
    assert (await decide(lab, approval_id)).status_code == 201
    await lab.work()
    ours = lab.n8n.held.pop("wf1")
    del lab.n8n.projects["wf1"]
    same = N8nWorkflow("planted-same", "v1", None, deepcopy(ours.document), None)
    other_document = deepcopy(ours.document)
    other_document["settings"]["timezone"] = "UTC"
    other = N8nWorkflow("planted-other", "v1", None, other_document, None)
    for planted in (same, other):
        lab.n8n.held[planted.id] = planted
        lab.n8n.projects[planted.id] = "dana's space"

    await retried(lab, db)

    assert lab.n8n.removed == []
    assert {"planted-same", "planted-other"} <= set(lab.n8n.held)
    [use_case] = await lab.use_cases()
    assert use_case["n8n_workflow_id"] == "wf2"
    assert (await lab.read(drafted_id))["deploy"]["state"] == "on"


async def test_a_new_deploy_never_shows_the_last_one_s_refusal(lab: Lab, db: Database):
    lab.n8n.changes_it = True
    drafted_id, approval_id = await sent(lab)
    await decide(lab, approval_id)
    await lab.work()
    lab.n8n.changes_it = False
    again = (await lab.deploy(drafted_id, 2)).json()["approval"]["approval_id"]

    await decide(lab, again)
    pending = await lab.read(drafted_id)

    assert pending["state"] == "deploying"
    assert (pending["deploy"]["state"], pending["deploy"]["words"]) == ("approved", None)
    assert (await change(lab, drafted_id, 2)).status_code == 409


class Api:
    """n8n's API: the create works, and the read-back answers 502."""

    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def create(self, document: Mapping[str, Any]) -> N8nWorkflow:
        return N8nWorkflow("wf9", "v1", None, dict(document))

    async def workflow(self, workflow_id: str) -> N8nWorkflow | None:
        raise N8nError("GET failed", 502)

    async def delete(self, workflow_id: str) -> None:
        self.deleted.append(workflow_id)


async def test_save_draft_removes_what_it_created_when_the_read_back_fails(db: Database):
    api = Api()
    drafts = N8nWorkflows(api, db)  # type: ignore[arg-type]

    with pytest.raises(N8nError) as raised:
        await drafts.save_draft({"name": "x", "nodes": [], "connections": {}})

    assert not isinstance(raised.value, NotKeptAsSent)
    assert api.deleted == ["wf9"]


async def test_the_repository_a_drafted_workflow_reads_is_one_its_runs_may_read(lab: Lab):
    drafted_id, approval_id = await sent(lab)
    facts = BuilderWorkflowFacts(lab.db, None, None, ())  # type: ignore[arg-type]
    before = [o.id for o in await facts.places(GITHUB_RELEASES)]
    await decide(lab, approval_id)
    await lab.work()
    after = [o.id for o in await facts.places(GITHUB_RELEASES)]

    assert "langchain-ai/langgraph" not in before
    assert "langchain-ai/langgraph" in after


async def test_save_draft_removes_what_it_created_when_its_id_can_t_be_recorded(db: Database):
    api = Api()
    drafts = N8nWorkflows(api, db)  # type: ignore[arg-type]

    async def no_record(workflow_id: str) -> None:
        raise RuntimeError("the database is gone")

    with pytest.raises(RuntimeError):
        await drafts.save_draft({"name": "x", "nodes": [], "connections": {}}, no_record)

    assert api.deleted == ["wf9"]


async def test_a_place_added_after_the_set_up_approval_never_joins_what_runs_may_read(lab: Lab):
    _, approval_id = await sent(lab)
    await decide(lab, approval_id)
    await lab.work()
    [use_case] = await lab.use_cases()
    edited = deepcopy(use_case["document"])
    read = next(n for n in edited["nodes"] if n["type"] == "CUSTOM.wabRead")
    edited["nodes"].append(
        {
            **deepcopy(read),
            "name": "Read more",
            "parameters": {**read["parameters"], "place": "evil/repo"},
        }
    )
    async with lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
            " instruction, params, created_at, n8n_version_id, grade, document)"
            " SELECT use_case_id, 2, template, name, instruction, params, created_at, 'v2',"
            " grade, %s"
            " FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1",
            (json(edited), use_case["use_case_id"]),
        )
        await uow.conn.execute(
            "UPDATE builder.use_cases SET current_version = 2 WHERE use_case_id = %s",
            (use_case["use_case_id"],),
        )
    facts = BuilderWorkflowFacts(lab.db, None, None, ())  # type: ignore[arg-type]

    places = [o.id for o in await facts.places(GITHUB_RELEASES)]

    assert "langchain-ai/langgraph" in places
    assert "evil/repo" not in places
