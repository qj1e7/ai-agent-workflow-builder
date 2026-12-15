"""Discard for a fix (principle 9, the team lead's call on 4 Dec 2026), as a drafted workflow and
a change have. An Operator drops a fix nobody has decided on yet: a waiting request is withdrawn,
so no Approver can approve it, and the fix and its deploy keep who discarded it. A fix being
drafted, decided or under way is refused with words, and one that is over answers as it is."""

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest

from platform_api.builder.checks_before_deploy import Check
from platform_api.builder.fixes import (
    DISCARD_WHILE_DRAFTING,
    DISCARDED,
    YES_FIRST,
    FixRow,
    FixView,
)
from platform_api.orchestration import Ended
from platform_api.shared import Principal, Role, UserId
from tests.test_fix_approval import FixLab, approved, fix_lab

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab"]


async def discard(fix_lab: FixLab, fix_id: str, user: str = "carol") -> Any:
    return await fix_lab.call(user, "POST", f"/api/v1/fixes/{fix_id}/discard", {})


async def dropped_by(fix_lab: FixLab, fix_id: str) -> tuple[str | None, str | None]:
    async with fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT dropped_why, dropped_by FROM builder.fixes WHERE fix_id = %s", (fix_id,)
            )
        ).fetchone()
    assert row is not None
    return row["dropped_why"], row["dropped_by"]


def test_the_words_after_discard_say_nothing_about_the_workflow_being_off():
    """Walk 8, S1d-02: they showed on a workflow that was On, with "so it stays off"."""
    assert " off" not in DISCARDED
    assert DISCARDED == "This fix was discarded and never went live. The workflow stays as it was."


async def test_a_ready_fix_is_discarded_with_who_and_another_fix_can_start(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    ready = await fix_lab.handed_in()
    assert ready["can_discard"] is True

    answer = await discard(fix_lab, ready["fix_id"])

    assert answer.status_code == 200, answer.text
    view = answer.json()
    assert (view["state"], view["said"], view["can_discard"]) == ("dropped", DISCARDED, False)
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, None)
    assert await dropped_by(fix_lab, ready["fix_id"]) == ("discarded", "carol")
    assert (await fix_lab.deploy(ready["fix_id"])).status_code == 409
    again = await discard(fix_lab, ready["fix_id"], user="alice")
    assert again.json() == view, "discarding it again answers it as it is"
    assert await dropped_by(fix_lab, ready["fix_id"]) == ("discarded", "carol")
    await fix_lab.ask("alice")


async def test_a_waiting_fix_is_discarded_its_request_withdrawn_and_no_approver_can_approve(
    fix_lab: FixLab,
):
    await fix_lab.set_up_and_stop()
    waiting = await fix_lab.pressed()
    page = await fix_lab.page(waiting["approval_id"])

    answer = await discard(fix_lab, waiting["fix_id"])

    assert answer.status_code == 200, answer.text
    assert (answer.json()["state"], answer.json()["said"]) == ("dropped", DISCARDED)
    state = await fix_lab.lab.approvals.latest(waiting["fix_id"])
    assert state is not None and state.request.ended == Ended.WITHDRAWN
    decided = await fix_lab.decide(waiting["approval_id"], "bob", digest=page["digest"])
    assert decided.status_code in (403, 409), decided.text
    deploy = await fix_lab.deploys.of_subject(waiting["fix_id"])
    assert deploy is not None and deploy.state == "withdrawn"
    async with fix_lab.db.connection("builder") as conn:
        step = await (
            await conn.execute(
                "SELECT by FROM builder.deploy_steps WHERE deploy_id = %s AND state = 'withdrawn'",
                (deploy.deploy_id,),
            )
        ).fetchone()
    assert step is not None and step["by"] == "carol", "the deploy's log names who discarded it"
    await fix_lab.work()
    after = await fix_lab.view(waiting["fix_id"])
    assert (after["state"], after["said"]) == ("dropped", DISCARDED), "the worker keeps it so"
    assert await dropped_by(fix_lab, waiting["fix_id"]) == ("discarded", "carol")


async def test_a_fix_an_approver_said_yes_to_can_t_be_discarded(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    view = await approved(fix_lab)
    assert (await fix_lab.view(view["fix_id"]))["can_discard"] is False

    answer = await discard(fix_lab, view["fix_id"])

    assert answer.status_code == 409, answer.text
    assert await dropped_by(fix_lab, view["fix_id"]) == (None, None)


async def test_a_fix_still_drafting_can_t_be_discarded_yet(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    drafting = await fix_lab.ask()
    assert (drafting["state"], drafting["can_discard"]) == ("drafting", False)

    answer = await discard(fix_lab, drafting["fix_id"])

    assert (answer.status_code, answer.json()["detail"]) == (409, DISCARD_WHILE_DRAFTING)


async def test_only_an_operator_discards_a_fix(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    ready = await fix_lab.handed_in()

    answer = await discard(fix_lab, ready["fix_id"], user="bob")

    assert answer.status_code == 403, answer.text
    assert (await fix_lab.view(ready["fix_id"]))["state"] == "ready"
    assert ready["why_not_deploy"] != YES_FIRST


CAROL = Principal(UserId("carol"), frozenset({Role.OPERATOR}), "Carol")


async def nothing_waits_for(fix_lab: FixLab, fix_id: str) -> None:
    """No request for the fix waits for an Approver, and no deploy of it is on its way."""
    state = await fix_lab.lab.approvals.latest(fix_id)
    assert state is None or state.request.ended is not None, "a request still waits"
    deploy = await fix_lab.deploys.of_subject(fix_id)
    assert deploy is None or deploy.state == "withdrawn", deploy


async def test_a_press_that_lands_while_a_discard_runs_waits_and_is_refused(fix_lab: FixLab):
    """The final review of the deploy gate, minor 7: the discard and the press share the fix's
    lock, so a press made while a discard runs waits for it and then finds the fix dropped."""
    await fix_lab.set_up_and_stop()
    ready = await fix_lab.handed_in()
    approvals = fix_lab.lab.approvals
    withdraw = approvals.withdraw_waiting
    pressing: list[asyncio.Task[Any]] = []

    async def withdraw_while_pressed(drafted_id: str) -> None:
        pressing.append(asyncio.create_task(fix_lab.deploy(ready["fix_id"])))
        await asyncio.sleep(0.5)
        await withdraw(drafted_id)

    approvals.withdraw_waiting = withdraw_while_pressed  # type: ignore[method-assign]
    discarded = await fix_lab.fixes.discard(ready["fix_id"], CAROL)
    pressed = await pressing[0]

    assert isinstance(discarded, FixView) and discarded.state == "dropped", discarded
    assert pressed.status_code == 409, pressed.text
    await nothing_waits_for(fix_lab, ready["fix_id"])


async def test_a_discard_that_lands_while_a_press_runs_keeps_the_press_from_going_on(
    fix_lab: FixLab,
):
    """The other way round: the press read the fix ready, then a discard dropped it before the
    press took the lock. The press reads the fix again under the lock and goes no further."""
    await fix_lab.set_up_and_stop()
    ready = await fix_lab.handed_in()
    fixes = fix_lab.fixes
    checks = fixes._checks  # pyright: ignore[reportPrivateUsage]
    discarded: list[object] = []

    async def checks_then_discard(row: FixRow, at_once: bool) -> Sequence[Check]:
        found = await checks(row, at_once)
        if fixes._checks is checks_then_discard:  # pyright: ignore[reportPrivateUsage]
            fixes._checks = checks  # type: ignore[method-assign]
            discarded.append(await fixes.discard(ready["fix_id"], CAROL))
        return found

    fixes._checks = checks_then_discard  # type: ignore[method-assign]
    pressed = await fix_lab.deploy(ready["fix_id"])

    [dropped] = discarded
    assert isinstance(dropped, FixView) and dropped.state == "dropped", dropped
    assert pressed.status_code == 409, pressed.text
    await nothing_waits_for(fix_lab, ready["fix_id"])
