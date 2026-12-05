"""A workflow whose every run is refused never reads On (principle 7, the final review of the deploy
gate, minor 4). A version in use that no deploy record counts for, as builder 0037 leaves one saved
while paused or kept from n8n's editor, is refused at each run's first call, and so is one the
safety checker grades cant_run. The workflow's view says so in plain words with the next step, and
it reads Needs you while it is on, as Home's row says."""

from typing import Any

import pytest

from platform_api.builder.home import fix_items
from platform_api.builder.http import UseCaseView
from platform_api.builder.service import NOT_DEPLOYED
from platform_api.monitoring.events import RunFailedData
from platform_api.monitoring.troubleshooter import answers, what_happened
from platform_api.orchestration.n8n_calls import (
    VERSION_FAILED,
    ExecutionFacts,
    Refused,
    decide_link,
)
from platform_api.shared import VERSION_NOT_DEPLOYED
from tests.support import NOW
from tests.test_n8n_builder import as_linked
from tests.test_n8n_lifecycle import made, move, version_row
from tests.test_n8n_versions import Versions, lab, v

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]


async def no_record(v: Versions, use_case_id: str) -> None:
    """As builder 0037 leaves a version in use saved while paused, or kept from n8n's editor."""
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET state = 'failed' WHERE use_case_id = %s", (use_case_id,)
        )


async def listed(v: Versions, use_case_id: str) -> dict[str, Any]:
    found = (await v.call("alice", "GET", "/api/v1/use-cases")).json()["use_cases"]
    [row] = [u for u in found if u["use_case_id"] == use_case_id]
    return row


async def test_a_live_version_no_deploy_record_counts_for_reads_needs_you_with_the_way_back(
    v: Versions,
):
    use_case_id, _ = await made(v.own, on=True)
    deployed = await v.view(use_case_id)
    assert (deployed["state"], deployed["needs_you"]) == ("on", None)

    await no_record(v, use_case_id)

    for view in (await v.view(use_case_id), await listed(v, use_case_id)):
        assert view["needs_you"] == "fix", "it never reads On"
        assert view["not_deployed"] == NOT_DEPLOYED
    assert deployed["not_deployed"] is None
    [row] = fix_items([UseCaseView.model_validate(await v.view(use_case_id))], operator=False)
    assert (row.use_case_id, row.why) == (use_case_id, "not_deployed"), "Home's row says the same"


async def test_a_paused_one_says_why_resume_won_t_make_it_run(v: Versions):
    use_case_id, _ = await made(v.own, on=True)
    assert (await move(v.own, "pause", use_case_id)).status_code == 200
    await no_record(v, use_case_id)

    view = await v.view(use_case_id)

    assert (view["state"], view["needs_you"]) == ("paused", None)
    assert view["not_deployed"] == NOT_DEPLOYED


async def test_a_live_version_the_checker_grades_cant_run_reads_needs_you_too(v: Versions):
    """The other half of minor 4, which `fix_of` already keeps: the pill reads Needs you and the
    page leads with what to fix."""
    use_case_id, _ = await made(v.own, on=True)
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET grade = 'cant_run' WHERE use_case_id = %s",
            (use_case_id,),
        )

    view = await v.view(use_case_id)

    assert (view["state"], view["grade"], view["needs_you"]) == ("on", "cant_run", "fix")


async def first_call(v: Versions, use_case_id: str, workflow_id: str) -> object:
    version_id = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    ran = await as_linked(v.own.lab.h.db, v.builder.facts, workflow_id, version_id)
    return decide_link(
        ExecutionFacts(workflow_id, "trigger", None, None, version_id), None, None, ran, NOW
    )


async def test_a_run_of_a_version_no_record_counts_for_stops_saying_it_isn_t_deployed(
    v: Versions,
):
    """W16c, 5 Dec: such a run said the version "hasn’t passed the safety check", which it had."""
    use_case_id, workflow_id = await made(v.own, on=True)
    await no_record(v, use_case_id)

    refused = await first_call(v, use_case_id, workflow_id)

    assert refused == Refused(403, VERSION_NOT_DEPLOYED)
    stop = RunFailedData(
        stage="pending", reason="SafetyDenied", retryable=False, message=VERSION_NOT_DEPLOYED
    )
    assert what_happened(stop) == (
        "The run stopped because this version of the workflow isn’t deployed to live."
    )
    assert "safety check" not in answers(stop).safe_to_retry


async def test_a_run_of_a_version_the_checker_grades_cant_run_still_says_it_failed_the_check(
    v: Versions,
):
    use_case_id, workflow_id = await made(v.own, on=True)
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET grade = 'cant_run' WHERE use_case_id = %s",
            (use_case_id,),
        )

    assert await first_call(v, use_case_id, workflow_id) == VERSION_FAILED
