"""What changed since a workflow last worked, as the page of a stopped run reads it (#516, step 3),
over the platform's own records: two runs, the versions between them, the keys saved and n8n's
records of what each step passed on."""

from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

import pytest

from platform_api.builder.what_changed_reads import WhatChangedSince
from platform_api.db import json
from platform_api.orchestration import RunSpec, SinceItWorked
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n_credentials import PlatformKeys
from platform_api.orchestration.runs import (
    Failed,
    Failure,
    FailureReason,
    Outcome,
    ResumeWork,
    Stage,
    Succeeded,
)
from platform_api.orchestration.store import dump_state
from platform_api.settings import TEAM_TIME_ZONE
from platform_api.shared import RunId, UseCaseId
from tests.declared import declared_status
from tests.fake_n8n import FakeN8n
from tests.support import ALICE
from tests.test_builder_lifecycle import start_run
from tests.test_deploy_approvals import Channel
from tests.test_key_renewals import jira_key
from tests.test_n8n_access import PLATFORM_PROJECT
from tests.test_n8n_api import api_for
from tests.test_n8n_lifecycle import made, version_row
from tests.test_n8n_versions import Versions, lab, v
from tests.test_since_it_worked import Executions

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]

PATH = "/api/v1/runs/{run_id}/what-changed"
STOP = Failure(FailureReason.AGENT_ERROR, "GitHub didn’t answer.", True, block="Read release")


@dataclass
class Story:
    v: Versions
    use_case_id: str
    workflow_id: str
    executions: Executions = field(default_factory=Executions)
    runs: int = 0

    async def ran(self, ended: str, records: int = 1, **spec: Any) -> RunId:
        """One run of the workflow's version now, as n8n ran it, that worked or stopped."""
        h = self.v.own.lab.h
        h.advance(timedelta(hours=1))
        self.runs += 1
        now = await self.v.builder.run_spec_for(UseCaseId(self.use_case_id))
        assert isinstance(now, RunSpec)
        started = await h.orchestrator.start_run(replace(now, **spec), ALICE, f"key-{self.runs}")
        version = await version_row(self.v.own, self.use_case_id, now.use_case_version)
        record = await self.v.own.row(
            "SELECT deploy_id FROM builder.deploys WHERE use_case_id = %s AND version = %s"
            " AND state IN ('on', 'carried')",
            self.use_case_id,
            now.use_case_version,
        )
        execution = f"{40 + self.runs}"
        h.advance(timedelta(minutes=5))
        state, data = dump_state(
            Succeeded(started.run_id, Outcome.NOTHING_TO_WRITE, ())
            if ended == "worked"
            else Failed(started.run_id, Stage.WORKING, STOP, ResumeWork(1))
        )
        async with h.db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.executions (execution_id, run_id, n8n_workflow_id,"
                " mode, version_id, deploy_record, linked_at) VALUES (%s, %s, %s, 'trigger', %s,"
                " %s, %s)",
                (
                    execution,
                    started.run_id,
                    self.workflow_id,
                    version["n8n_version_id"],
                    None if record is None else record["deploy_id"],
                    uow.now,
                ),
            )
            await uow.conn.execute(
                "UPDATE orchestration.runs SET state = %s, state_data = %s, updated_at = %s"
                " WHERE run_id = %s",
                (state, json(data), uow.now, started.run_id),
            )
        read = next(n for n in version["document"]["nodes"] if n["type"] == "CUSTOM.wabRead")
        items = [{"json": {"name": "1.2.16"}}] * records
        ran = {read["name"]: [{"data": {"main": [items]}}]}
        self.executions.records[execution] = {
            "workflowData": version["document"],
            "data": {"resultData": {"runData": ran}},
        }
        return started.run_id

    async def changed(self, run_id: str, user: str | None = "bob", status: int = 200) -> Any:
        answer = await self.v.call(user, "GET", PATH.format(run_id=run_id))  # type: ignore[arg-type]
        declared_status(self.v.own.lab.app, "GET", PATH, answer)
        assert answer.status_code == status, answer.text
        return answer.json()


@pytest.fixture
async def story(v: Versions) -> Story:
    use_case_id, workflow_id = await made(v.own, on=True)
    found = Story(v, use_case_id, workflow_id)
    h, app = v.own.lab.h, v.own.lab.app
    names = DeployApprovals(
        h.db, Channel(), app.state.people, "https://portal.example", TEAM_TIME_ZONE
    )
    app.state.what_changed = WhatChangedSince(h.db, SinceItWorked(h.db, found.executions), names)
    return found


async def test_nothing_changed_between_the_two_runs(story: Story):
    worked = (
        await story.v.call("alice", "GET", f"/api/v1/runs/{await story.ran('worked')}")
    ).json()
    assert worked["started_at"] == "2026-11-03T03:14:00Z"
    stopped = await story.ran("stopped")
    for user in ("alice", "bob", "carol"):
        view = await story.changed(stopped, user)
        assert (view["state"], view["changes"], view["not_checked"]) == ("nothing_recorded", [], [])
        assert "since it last worked on 3 Nov, 11:14." in view["words"]


async def test_a_schedule_saved_in_between_is_a_new_version(story: Story):
    await story.ran("worked")
    path = f"/api/v1/use-cases/{story.use_case_id}/schedule"
    body = {"day": "monday", "at": "09:00", "expected_version": 1}
    saved = await story.v.call("carol", "PUT", path, body)
    assert saved.status_code == 200, saved.text
    [change] = (await story.changed(await story.ran("stopped")))["changes"]
    assert change == {
        "kind": "new_version",
        "words": "Version 2 went live on 3 Nov, 11:19. Carol saved its schedule.",
        "details": ["Now runs every Monday at 9:00.", "Renamed “Daily 8:00” to “Mon 9:00”."],
    }


async def test_a_pressed_version_went_live_when_it_turned_on_not_when_it_was_pressed(story: Story):
    await story.ran("worked")
    path = f"/api/v1/use-cases/{story.use_case_id}/schedule"
    body = {"day": "monday", "at": "09:00", "expected_version": 1}
    assert (await story.v.call("carol", "PUT", path, body)).status_code == 200
    h = story.v.own.lab.h
    h.advance(timedelta(minutes=30))
    async with h.db.transaction("builder") as uow:
        pressed = await (
            await uow.conn.execute(
                "UPDATE builder.deploys SET state = 'on', carried_path = NULL, carried_from = NULL"
                " WHERE use_case_id = %s AND version = 2 RETURNING deploy_id",
                (story.use_case_id,),
            )
        ).fetchone()
        assert pressed is not None
        await uow.conn.execute(
            "INSERT INTO builder.deploy_steps (deploy_id, state, by, at)"
            " VALUES (%s, 'on', 'carol', %s)",
            (pressed["deploy_id"], uow.now),
        )
    [change] = (await story.changed(await story.ran("stopped")))["changes"]
    assert change["words"] == "Version 2 went live on 3 Nov, 11:49. Carol deployed it."


async def test_a_key_renewed_in_between_names_who_renewed_it(story: Story):
    async def home() -> str:
        return PLATFORM_PROJECT

    h = story.v.own.lab.h
    keys = PlatformKeys(h.db, api_for(FakeN8n()), {}, KeyBox("a-test-sealing-secret"), home)
    await keys.put(jira_key("alice"))
    await story.ran("worked")
    await keys.put(jira_key("carol"))
    stopped = await story.ran("stopped")
    h.advance(timedelta(hours=1))
    await keys.put(jira_key("bob"))
    view = await story.changed(stopped)
    assert [(c["kind"], c["words"]) for c in view["changes"]] == [
        ("connection", "Jira’s key was renewed on 3 Nov, 11:19, by Carol.")
    ], "Alice's came before it worked, and Bob's after it stopped"


async def test_a_read_that_came_back_empty(story: Story):
    await story.ran("worked", records=3)
    view = await story.changed(await story.ran("stopped", records=0))
    assert [(c["kind"], c["words"]) for c in view["changes"]] == [
        ("input", "“Read release” passed on no records. Last time it passed on 3.")
    ]


async def test_a_first_run_that_stopped_has_never_worked(story: Story):
    view = await story.changed(await story.ran("stopped"))
    assert (view["state"], view["changes"], view["not_checked"]) == ("never_worked", [], [])


async def test_a_test_run_is_no_run_that_worked(story: Story):
    await story.ran("worked", test=True)
    assert (await story.changed(await story.ran("stopped")))["state"] == "never_worked"


async def test_what_n8n_no_longer_holds_is_unknown(story: Story):
    await story.ran("worked")
    stopped = await story.ran("stopped")
    story.executions.records.clear()
    view = await story.changed(stopped)
    assert (view["state"], len(view["not_checked"])) == ("unknown", 1)


async def test_a_run_of_a_deleted_workflow_still_says_what_changed(story: Story):
    await story.ran("worked")
    stopped = await story.ran("stopped")
    deleted = await story.v.call("alice", "DELETE", f"/api/v1/use-cases/{story.use_case_id}")
    assert deleted.status_code == 200, deleted.text
    assert (await story.changed(stopped))["state"] == "nothing_recorded"


async def test_only_a_live_run_that_stopped_is_compared(story: Story):
    worked = await story.ran("worked")
    tested = await story.ran("stopped", test=True)
    going = await start_run(story.v.own.lab, story.use_case_id)
    for run_id in (worked, tested, going):
        await story.changed(run_id, status=409)
    await story.changed("run_nobody_has", status=404)
    await story.changed(worked, user=None, status=401)
