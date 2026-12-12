"""Saving a schedule on a live workflow's page always becomes a new version and keeps it on (I9).
Whether the schedule changed is judged against the one the live version runs on, never a schedule
left from its draft, so the platform's own write to n8n is never taken for an outside change."""

import pytest

from platform_api.orchestration.schedule import Schedule
from platform_api.orchestration.schedule_store import ScheduleBook
from platform_api.shared import TEAM_TIME_ZONE, Principal, Role, UseCaseId, UserId
from tests.test_n8n_lifecycle import made, version_row
from tests.test_n8n_versions import Versions, lab, v

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]

CAROL = Principal(UserId("carol"), frozenset({Role.OPERATOR}), "Carol")


async def test_safety_a_schedule_saved_on_a_live_workflow_is_a_version_and_it_stays_on(
    v: Versions,
):
    use_case_id, workflow_id = await made(v.own, on=True, schedule=None)
    # A schedule left from the draft that version 1 never carried (the I8 set-up).
    stale = Schedule("every_day", "08:00", TEAM_TIME_ZONE.key)
    await ScheduleBook(v.own.lab.h.db).save(UseCaseId(use_case_id), stale, CAROL)

    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {"day": "every_day", "at": "08:00", "expected_version": 1}
    saved = await v.call("carol", "PUT", path, body)

    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == 2, "the save is a new version"
    second = await version_row(v.own, use_case_id, 2)
    held = v.n8n.workflows[workflow_id]
    assert held["activeVersionId"] == second["n8n_version_id"] == held["versionId"]
    versions = (await v.call("carol", "GET", f"{path.removesuffix('/schedule')}/versions")).json()
    newest = versions["versions"][0]
    assert newest["version"] == 2
    assert newest["change"]["schedule"]["before"] is None
    assert newest["change"]["schedule"]["after"] is not None
    assert await v.sweep() == 0, "the platform's own write is not an outside change"
    assert (await v.view(use_case_id))["state"] == "on"
