"""I21: a change whose practice run got no answer, or didn't finish, can be tried again (ADR 0054,
"an Operator can try again"). Try again shows for an Operator, and Done on the same candidate
tries it again. Neither counts as a result graded on facts that changed since, so neither
releases a paid Fix it for me attempt (`regraded_at`). From Deploy to live on, the result stays
as it is (ADR 0061)."""

import asyncio
from dataclasses import dataclass
from typing import Any

import pytest

from platform_api.builder.simulations import NOTHING_TO_TRY, regraded_at
from platform_api.orchestration import DIDNT_ANSWER, NotSimulated
from tests.test_changes import ChangeLab, lab_of
from tests.test_drafted_simulations import Driver, case, simulated
from tests.test_drafted_workflows import Sandbox
from tests.test_n8n_versions import Versions, at_seven_thirty, lab, v

__all__ = ["lab", "v"]

pytestmark = pytest.mark.anyio

NOT_FINISHED = "It didn’t finish on practice systems in time, so there is no result."
PASSED = simulated(case("happy_path", "passed"))


async def checked(c: ChangeLab) -> tuple[str, dict[str, Any]]:
    """Alice's change, read back and tried once on practice systems."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    await c.done(change)
    await c.simulations.settle()
    return use_case_id, change


async def ran_past_its_limit(c: ChangeLab, change_id: str) -> None:
    """Its try started a day ago and never ended, as when the platform restarted mid-try."""
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.simulations SET state = 'running', finished_at = NULL,"
            " result = NULL, said = NULL, started_at = started_at - interval '1 day'"
            " WHERE digest = (SELECT digest FROM builder.changes WHERE change_id = %s)",
            (change_id,),
        )


async def regraded(c: ChangeLab, change_id: str) -> Any:
    async with c.v.own.lab.h.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT digest FROM builder.changes WHERE change_id = %s", (change_id,)
            )
        ).fetchone()
        assert row is not None
        return await regraded_at(conn, row["digest"])


NO_RESULT = {
    "didn_t_answer": ([NotSimulated(DIDNT_ANSWER, again=True), PASSED], "not_run", DIDNT_ANSWER),
    "didn_t_finish": ([PASSED, PASSED], "not_finished", NOT_FINISHED),
}
"""How the first try ended with no result: what the practice systems answer, then the state and
the words the change leads with."""


@dataclass
class NoResult:
    """A checked change whose first try ended with no result, and its next try held until let go."""

    c: ChangeLab
    driver: Driver
    use_case_id: str
    change_id: str
    let_go: asyncio.Event


async def without_a_result(v: Versions, how: str) -> NoResult:
    answers, _, _ = NO_RESULT[how]
    driver = Driver(answers=list(answers))
    c = lab_of(v, Sandbox(), driver)
    use_case_id, change = await checked(c)
    if how == "didn_t_finish":
        await ran_past_its_limit(c, change["change_id"])
    driver.hold = asyncio.Event()
    return NoResult(c, driver, use_case_id, change["change_id"], driver.hold)


@pytest.mark.parametrize("how", list(NO_RESULT))
async def test_try_again_shows_for_a_practice_run_with_no_result_and_tries_it(
    v: Versions, how: str
):
    found = await without_a_result(v, how)
    c, change_id = found.c, found.change_id
    _, state, said = NO_RESULT[how]

    shown = await c.change(change_id)
    assert (shown["state"], shown["simulation"]["state"]) == ("checked", state)
    assert shown["said"] == said, "it never says it was checked on practice systems"
    assert shown["simulation"]["can_try_again"] is True
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (True, None), "practice blocks nothing"
    bob = await c.change(change_id, user="bob")
    assert bob["simulation"]["can_try_again"] is False, "Bob is no Operator"

    tried = await c.call("alice", "POST", f"/api/v1/changes/{change_id}/simulation")

    assert tried.status_code == 200, tried.text
    assert (tried.json()["state"], tried.json()["simulation"]["state"]) == ("read_back", "running")
    assert tried.json()["can_deploy"] is False, "Deploy to live waits while practice runs"
    found.let_go.set()
    await c.simulations.settle()
    after = await c.change(change_id)
    assert (after["state"], after["simulation"]["state"]) == ("checked", "done")
    assert after["simulation"]["passed"] == 1
    assert await regraded(c, change_id) is None, "Try again releases no paid fix"


@pytest.mark.parametrize("how", list(NO_RESULT))
async def test_done_again_on_the_same_candidate_tries_practice_again(v: Versions, how: str):
    found = await without_a_result(v, how)
    c, change_id = found.c, found.change_id

    reopened = await c.open(found.use_case_id)
    again = await c.done(reopened)

    assert (again["state"], again["simulation"]["state"]) == ("read_back", "running")
    found.let_go.set()
    await c.simulations.settle()
    tried = found.driver.versions
    assert len(tried) == 2 and tried[1] == tried[0], "the same candidate was tried again"
    after = await c.change(change_id)
    assert (after["state"], after["simulation"]["state"]) == ("checked", "done")
    assert await regraded(c, change_id) is None, "Done again releases no paid fix"


async def test_once_deploy_to_live_is_pressed_its_practice_result_stays(v: Versions):
    found = await without_a_result(v, "didn_t_answer")
    c, change_id = found.c, found.change_id
    await c.deploy({"change_id": change_id})

    shown = await c.change(change_id)
    assert (shown["state"], shown["simulation"]["can_try_again"]) == ("sent", False)
    refused = await c.call("alice", "POST", f"/api/v1/changes/{change_id}/simulation")

    assert (refused.status_code, refused.json()["detail"]) == (409, NOTHING_TO_TRY)
    assert len(found.driver.versions) == 1
    assert (await c.change(change_id))["simulation"]["state"] == "not_run"


async def test_an_answered_practice_run_of_a_change_has_no_try_again(v: Versions):
    c = lab_of(v, Sandbox(), Driver(answers=[PASSED]))
    _, change = await checked(c)
    change_id = change["change_id"]

    assert (await c.change(change_id))["simulation"]["can_try_again"] is False
    refused = await c.call("alice", "POST", f"/api/v1/changes/{change_id}/simulation")
    assert (refused.status_code, refused.json()["detail"]) == (409, NOTHING_TO_TRY)
