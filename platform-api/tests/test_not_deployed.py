"""A workflow whose every run is refused never reads On (principle 7, the final review of the deploy
gate, minor 4). A version in use that no deploy record counts for, as builder 0037 leaves one saved
while paused or kept from n8n's editor, is refused at each run's first call, and so is one the
safety checker grades cant_run. The workflow's view says so in plain words with the next step, and
it reads Needs you while it is on, as Home's row says."""

from typing import Any

import pytest

from tests.test_n8n_lifecycle import made, move
from tests.test_n8n_versions import Versions, lab, v

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]

NOT_DEPLOYED = (
    "Its version in use was never deployed to live, so every run is refused. An Operator can "
    "change it through the sandbox and deploy the change to live."
)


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
    home = (await v.call("alice", "GET", "/api/v1/home")).json()
    assert [(f["use_case_id"], f["why"]) for f in home["fixes"]] == [(use_case_id, "not_deployed")]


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
