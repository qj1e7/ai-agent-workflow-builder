"""Roll back, Undo and Put back write a version to the platform's n8n with no new yes, so each
writes only a version an Approver approved, or one ADR 0058's point 4 lets the platform write
(a Planner layout from our own blocks, and a schedule edit, roll back or yes put back of one).
A version kept from n8n's editor before the drift check, and a workflow made in n8n, never are:
each is changed through a sandbox copy and an Approver's yes."""

from collections.abc import Sequence
from typing import Any

import pytest

from platform_api.builder.deploys import NOT_DEPLOYED_IN_USE
from platform_api.builder.lifecycle_http import NOT_APPROVED
from platform_api.builder.models import VersionMade
from platform_api.builder.sweep import Drifted
from platform_api.builder.versions import Made, ScheduleChange, Version, approved, run_digest
from platform_api.shared import UserId
from tests.support import NOW
from tests.test_n8n_lifecycle import made, version_row
from tests.test_n8n_versions import (
    DAVE_IN_N8N,
    Versions,
    adding,
    at_seven_thirty,
    lab,
    on_and_changed,
    v,
)
from tests.test_put_back import put_back, running_digest, writes

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]

CAROL = UserId("carol")


def made_as(number: int, kind: VersionMade, back_to: int | None = None) -> Version:
    return Version(number, NOW, None, Made(kind, CAROL, "page", back_to))


def schedule_saved(number: int, undid: int | None = None) -> Version:
    return Version(number, NOW, ScheduleChange(CAROL, "page", None, None, undid))


FIRST = Version(1, NOW, None)


@pytest.mark.parametrize(
    ("versions", "asked", "set_up_approved", "expected"),
    [
        pytest.param([FIRST], 1, True, True, id="set up after a yes, or laid out by the Planner"),
        pytest.param([FIRST], 1, False, False, id="made in n8n's editor"),
        pytest.param([made_as(2, "published_in_n8n"), FIRST], 2, True, False, id="published"),
        pytest.param(
            [made_as(2, "settings_changed_in_n8n"), FIRST], 2, True, False, id="settings in n8n"
        ),
        pytest.param([made_as(2, "fixed"), FIRST], 2, False, True, id="a fix after a yes"),
        pytest.param([made_as(2, "changed"), FIRST], 2, False, True, id="a change after a yes"),
        pytest.param([made_as(2, "moved_to_n8n"), FIRST], 2, False, True, id="moved by layout"),
        pytest.param([schedule_saved(2), FIRST], 2, True, True, id="schedule of an approved one"),
        pytest.param(
            [schedule_saved(3), made_as(2, "published_in_n8n"), FIRST],
            3,
            True,
            False,
            id="schedule of one published in n8n",
        ),
        pytest.param(
            [schedule_saved(4, undid=3), schedule_saved(3), made_as(2, "changed"), FIRST],
            4,
            False,
            True,
            id="undo back to a change after a yes",
        ),
        pytest.param(
            [made_as(3, "rolled_back", 1), made_as(2, "published_in_n8n"), FIRST],
            3,
            True,
            True,
            id="rolled back to the approved one",
        ),
        pytest.param(
            [made_as(3, "rolled_back", 2), made_as(2, "published_in_n8n"), FIRST],
            3,
            True,
            False,
            id="rolled back to one published in n8n",
        ),
        pytest.param(
            [made_as(3, "yes_put_back"), made_as(2, "published_in_n8n"), FIRST],
            3,
            True,
            False,
            id="the yes put back on one published in n8n",
        ),
        pytest.param([made_as(2, "fixed"), FIRST], 5, True, False, id="no such version"),
    ],
)
def test_which_versions_count_as_approved(
    versions: Sequence[Version], asked: int, set_up_approved: bool, expected: bool
):
    assert approved(versions, asked, set_up_approved) is expected


def refused(answer: Any) -> tuple[int, str]:
    return answer.status_code, answer.json()["detail"]


async def test_safety_roll_back_to_a_version_kept_from_n8n_s_editor_is_refused(v: Versions):
    use_case_id, workflow_id = await on_and_changed(v, at_seven_thirty)
    assert (await v.rollback("carol", use_case_id, 1, in_use=2)).status_code == 200
    before = writes(v, workflow_id)

    answer = await v.rollback("carol", use_case_id, 2, in_use=3)

    assert refused(answer) == (409, NOT_APPROVED)
    assert writes(v, workflow_id) == before, "nothing written to n8n"
    assert (await v.view(use_case_id))["version"] == 3


async def test_safety_roll_back_to_the_yes_put_back_on_a_version_kept_from_n8n_is_refused(
    v: Versions,
):
    """From DG7 the yes is never put back on a version kept from n8n's editor at all: it was
    never deployed, so nothing can be carried from it, and so nothing to roll back to."""
    use_case_id, workflow_id = await on_and_changed(v)
    before = writes(v, workflow_id)

    answer = await v.add_yes("carol", use_case_id, in_use=2)

    assert refused(answer) == (409, NOT_DEPLOYED_IN_USE)
    assert writes(v, workflow_id) == before


async def test_safety_undo_back_to_a_version_kept_from_n8n_s_editor_is_refused(v: Versions):
    """From DG7 a schedule is never saved on a version kept from n8n's editor at all: it was
    never deployed, so nothing can be carried from it, and so there is nothing to undo."""
    use_case_id, workflow_id = await on_and_changed(v, at_seven_thirty)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {"day": "monday", "at": "09:00", "expected_version": 2}
    before = writes(v, workflow_id)

    answer = await v.call("carol", "PUT", path, body)

    assert refused(answer) == (409, NOT_DEPLOYED_IN_USE)
    assert writes(v, workflow_id) == before
    assert (await v.view(use_case_id))["version"] == 2


async def test_safety_put_back_of_a_version_in_use_kept_from_n8n_s_editor_is_refused(
    v: Versions,
):
    use_case_id, workflow_id = await on_and_changed(v, at_seven_thirty)
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, adding("n8n-nodes-base.noOp"))
    assert v.builder.sweep is not None
    [seen] = await v.builder.sweep.sweep()
    assert isinstance(seen, Drifted)

    answer = await put_back(v, use_case_id)

    assert refused(answer) == (409, NOT_APPROVED)
    assert (await v.view(use_case_id))["state"] == "changed_outside"
    assert await running_digest(v, workflow_id) is None, "it stays off"


async def test_safety_put_back_of_a_workflow_made_in_n8n_is_refused(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET made_in_n8n_by = 'dave' WHERE use_case_id = %s",
            (use_case_id,),
        )
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, at_seven_thirty)
    assert v.builder.sweep is not None
    [seen] = await v.builder.sweep.sweep()
    assert isinstance(seen, Drifted)

    answer = await put_back(v, use_case_id)

    assert refused(answer) == (409, NOT_APPROVED)
    assert await running_digest(v, workflow_id) is None


async def test_put_back_of_a_schedule_saved_on_the_approved_version_works(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {"day": "monday", "at": "09:00", "expected_version": 1}
    assert (await v.call("carol", "PUT", path, body)).status_code == 200
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, at_seven_thirty)
    assert v.builder.sweep is not None
    [seen] = await v.builder.sweep.sweep()
    assert isinstance(seen, Drifted)

    answer = await put_back(v, use_case_id)

    assert (answer.status_code, answer.json()["state"]) == (200, "on")
    second = await version_row(v.own, use_case_id, 2)
    assert await running_digest(v, workflow_id) == run_digest(second["document"])
