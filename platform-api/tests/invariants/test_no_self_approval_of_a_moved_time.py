"""Invariant: nobody whose time a workflow runs on approves a scheduled run of it, however
often the time moved, on a draft or by a change to the live workflow (review, 12 Dec 2026), and
only whose work is in the version in use is refused (ADR 0061, amended for I28).

Alice saves the time, and Carol moves it in the sandbox, which makes her the schedule's owner
(the walk's fix). Once Carol's version is live, a scheduled run is Carol's work: she pressed
Deploy to live and owns the schedule. So the approval gate refuses her a write of that run, and
Bob, who took no part, may decide it. Once a live version replaced Alice's time, she and
whoever took it over may decide it too. A draft's authors only grow until it goes live, so on a
draft they stay parties to its first live version. Whoever took over a time that still runs
stays a party.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from platform_api.builder.deploys import Passed
from platform_api.orchestration import SavedSchedule, ScheduleBook
from platform_api.orchestration.approvals import (
    AnyApprover,
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalStep,
    Refusal,
    why_not,
)
from platform_api.orchestration.people import Person
from platform_api.orchestration.people_store import PeopleStore
from platform_api.orchestration.store import Store
from platform_api.shared import ApprovalId, Digest, Principal, ProposalId, Role, UserId
from tests.conftest import PostgresUrls
from tests.invariants.test_only_deployed_runs import first_call
from tests.support import BOB, NOW
from tests.test_changes import ChangeLab, marking_live_fails
from tests.test_draft_sandbox_edit import c, edit, now_an_approver, saves_the_time, sent
from tests.test_n8n_builder import BODY
from tests.test_n8n_versions import at_seven_thirty, lab, v

__all__ = ["c", "lab", "v"]

pytestmark = pytest.mark.anyio

APPROVER = frozenset({Role.OPERATOR, Role.APPROVER})


async def test_neither_who_set_the_time_nor_who_moved_it_approves_a_scheduled_run(c: ChangeLab):
    """On a draft: a draft's authors only grow until it goes live, so Alice, whose time Carol
    moved, stays a party to the scheduled runs of its first live version."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    await c.control.always_ask(BOB)
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    await edit(c, use_case_id, "carol")
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Carol"
    approval_id = await sent(c, use_case_id, "carol")
    assert (await c.v.own.planner.approve(approval_id, user="bob")).status_code == 201
    await c.v.own.planner.work()
    assert (await c.v.view(use_case_id))["state"] == "on"

    await none_approves_a_scheduled_run(c, use_case_id, ("alice", "carol"))


async def test_neither_who_set_the_time_nor_whose_change_moved_it_approves_a_scheduled_run(
    c: ChangeLab,
):
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    planner = c.v.own.planner
    await planner.approval_off()
    assert (await planner.press(use_case_id, "carol")).status_code == 200
    await planner.work()
    await c.control.always_ask(BOB)
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Alice"
    change = await c.open(use_case_id, "carol")
    c.edit(change, at_seven_thirty)
    await c.done(change, "carol")
    await c.simulations.settle()
    deployed = await c.deploy(change, "carol")
    assert (await c.decide(deployed["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    await c.work()
    view = await c.v.view(use_case_id)
    assert (view["state"], view["version"], view["schedule"]["owner_name"]) == ("on", 3, "Carol")

    await none_approves_a_scheduled_run(c, use_case_id, ("carol",), freed=("alice",))


async def test_who_took_the_schedule_over_approves_no_scheduled_run_after_a_change_moved_it(
    c: ChangeLab,
):
    """Review of #462, 12 Dec 2026: Dave took the schedule over, and Carol's change then moves
    the time and goes live, so Carol owns the schedule. Carol is a party to its scheduled runs.
    Dave's time no longer runs, so he may decide them, as Bob, who took no part, may (I28)."""
    use_case_id, _ = await carol_s_change_moves_the_time_dave_took_over(c)
    await c.work()
    view = await c.v.view(use_case_id)
    assert (view["state"], view["version"], view["schedule"]["owner_name"]) == ("on", 3, "Carol")

    await none_approves_a_scheduled_run(c, use_case_id, ("carol",), freed=("dave",))


async def test_whose_change_moved_the_time_is_a_party_when_it_went_live_on_a_retry(
    c: ChangeLab, postgres: PostgresUrls
):
    """Marking Carol's change live fails once, after her time was saved. The deploys' worker
    tries again and finds Carol owning the schedule, and she is a party all the same."""
    use_case_id, change_id = await carol_s_change_moves_the_time_dave_took_over(c)
    with marking_live_fails(postgres):
        await c.work()
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Carol"
    await c.work()
    assert (await c.change(change_id))["state"] == "live"

    await none_approves_a_scheduled_run(c, use_case_id, ("carol",), freed=("dave",))


async def test_whose_change_moved_the_time_is_a_party_when_the_step_that_saved_it_is_lost(
    c: ChangeLab,
):
    """Review of the fix, 13 Dec 2026: the connection is lost right after Carol's time is saved,
    before the step that saved it commits. The deploys' worker tries again and finds Carol
    owning the schedule, and she is a party all the same."""
    use_case_id, change_id = await carol_s_change_moves_the_time_dave_took_over(c)
    with lost_after_the_save():
        await c.work()
    assert (await c.change(change_id))["state"] != "live"
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Carol", "the save went"
    await c.work()
    assert (await c.change(change_id))["state"] == "live"

    await none_approves_a_scheduled_run(c, use_case_id, ("carol",), freed=("dave",))


@contextmanager
def lost_after_the_save() -> Iterator[None]:
    """Each schedule is saved, in its own transaction, and then the connection of the step that
    saved it is lost before that step's own transaction commits."""
    save = ScheduleBook.save

    async def then_lost(book: ScheduleBook, *args: Any) -> SavedSchedule:
        await save(book, *args)
        raise RuntimeError("the connection was lost after the schedule was saved")

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(ScheduleBook, "save", then_lost)
        yield


async def carol_s_change_moves_the_time_dave_took_over(c: ChangeLab) -> tuple[str, str]:
    """Carol's live workflow, whose time Alice set and Dave took over, and Carol's change that
    moves the time, approved by Bob and tried. Their ids."""
    use_case_id = await live_with_the_time_dave_took_over(c)
    change = await c.open(use_case_id, "carol")
    c.edit(change, at_seven_thirty)
    await c.done(change, "carol")
    # Done starts the change's practice trial, and Deploy to live waits for it (#489).
    await c.simulations.settle()
    deployed = await c.deploy(change, "carol")
    assert (await c.decide(deployed["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    return use_case_id, deployed["change_id"]


async def test_who_took_a_draft_s_time_over_or_moved_it_approves_no_scheduled_run(
    c: ChangeLab,
):
    """The same on a draft: Carol moves the time Dave took over in the sandbox, and presses
    Done, so she owns the schedule. A draft's authors only grow until it goes live, so both are
    parties to the scheduled runs of its first live version."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    await c.control.always_ask(BOB)
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    await dave_takes_it_over(c, use_case_id, 1)
    await edit(c, use_case_id, "carol")
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Carol"
    approval_id = await sent(c, use_case_id, "carol")
    assert (await c.v.own.planner.approve(approval_id, user="bob")).status_code == 201
    await c.v.own.planner.work()
    assert (await c.v.view(use_case_id))["state"] == "on"

    await none_approves_a_scheduled_run(c, use_case_id, ("dave", "carol"))


async def test_who_took_a_draft_s_time_over_stays_a_party_when_done_is_lost_after_the_save(
    c: ChangeLab,
):
    """Review of the fix, 13 Dec 2026: Done's connection is lost right after Carol's time is
    saved, so the draft keeps no new version. Carol presses Done again, which finds her owning
    the schedule, and Dave stays a party to its scheduled runs all the same."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    await c.control.always_ask(BOB)
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    await dave_takes_it_over(c, use_case_id, 1)
    change = await c.open(use_case_id, "carol")
    c.edit(change, at_seven_thirty)
    with lost_after_the_save(), pytest.raises(RuntimeError):
        await c.done(change, "carol")
    view = await c.v.view(use_case_id)
    assert (view["version"], view["schedule"]["owner_name"]) == (1, "Carol"), "the save went"
    await c.done(change, "carol")
    approval_id = await sent(c, use_case_id, "carol")
    assert (await c.v.own.planner.approve(approval_id, user="bob")).status_code == 201
    await c.v.own.planner.work()
    assert (await c.v.view(use_case_id))["state"] == "on"

    await none_approves_a_scheduled_run(c, use_case_id, ("dave", "carol"))


async def test_who_saved_a_new_time_on_the_page_approves_no_scheduled_run(
    c: ChangeLab,
):
    """Review of the fix, 13 Dec 2026: Carol saves a new time on the workflow's page over the
    schedule Dave took over, so she owns it and puts its new version live. She is a party to its
    scheduled runs, and Dave, whose time no longer runs, may decide them, as Bob may (I28)."""
    use_case_id = await live_with_the_time_dave_took_over(c)
    assert (await saves_a_new_time(c, use_case_id, "carol", 2)).status_code == 200
    view = await c.v.view(use_case_id)
    assert (view["version"], view["schedule"]["owner_name"]) == (3, "Carol")

    await none_approves_a_scheduled_run(c, use_case_id, ("carol",), freed=("dave",))


async def test_who_took_the_schedule_over_approves_no_scheduled_run_after_another_takes_it_over(
    c: ChangeLab,
):
    """Security review of the fix, 13 Dec 2026: Erin takes the schedule over from Dave as he took
    it from Alice, by saving the same time, which publishes no version. Dave, who owned it
    before, stays a party to its scheduled runs, and Bob may decide them."""
    use_case_id = await live_with_the_time_dave_took_over(c)
    await erin_is_an_operator(c)
    assert (await saves_the_time(c, use_case_id, "erin", 2)).status_code == 200
    view = await c.v.view(use_case_id)
    assert (view["version"], view["schedule"]["owner_name"]) == (2, "Erin")

    await none_approves_a_scheduled_run(c, use_case_id, ("dave", "erin"))


async def test_who_took_the_schedule_over_approves_no_scheduled_run_after_another_turns_it_off(
    c: ChangeLab,
):
    """Review of the fix, 13 Dec 2026: the workflow had no time until Alice saved one, which Dave
    took over. Erin turns it off, by undoing the version that set it, and then saves the same
    time, so she owns it. Dave, who owned it before she turned it off, stays a party to its
    scheduled runs, and Bob may decide them."""
    use_case_id = await live_with_the_time_dave_took_over(c, {**BODY, "schedule": None})
    await erin_is_an_operator(c)
    undo = f"/api/v1/use-cases/{use_case_id}/versions/2/undo"
    undone = await c.call("erin", "POST", undo, {"via": "page"})
    assert undone.status_code == 200, undone.text
    assert (await c.v.view(use_case_id))["schedule"] is None
    assert (await saves_the_time(c, use_case_id, "erin", 3)).status_code == 200
    view = await c.v.view(use_case_id)
    assert (view["version"], view["schedule"]["owner_name"]) == (4, "Erin")

    await none_approves_a_scheduled_run(c, use_case_id, ("dave", "erin"))


async def erin_is_an_operator(c: ChangeLab) -> None:
    async with c.v.own.lab.h.db.transaction("orchestration") as uow:
        erin = Person(UserId("erin"), "erin@example.test", "Erin", True, False, BOB.user_id, NOW)
        await PeopleStore().insert(uow, erin)


async def live_with_the_time_dave_took_over(c: ChangeLab, body: dict[str, Any] = BODY) -> str:
    """Carol's live workflow, made from `body`, whose time Alice set and Dave took over. Its
    id."""
    created = await c.call("carol", "POST", "/api/v1/agent-use-cases", body)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    planner = c.v.own.planner
    await planner.approval_off()
    assert (await planner.press(use_case_id, "carol")).status_code == 200
    await planner.work()
    await c.control.always_ask(BOB)
    assert (await saves_the_time(c, use_case_id, "alice", 1)).status_code == 200
    await dave_takes_it_over(c, use_case_id, 2)
    return str(use_case_id)


async def saves_a_new_time(c: ChangeLab, use_case_id: str, user: str, version: int) -> Any:
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {"day": "monday", "at": "08:00", "expected_version": version}
    return await c.call(user, "PUT", path, body)


async def dave_takes_it_over(c: ChangeLab, use_case_id: str, version: int) -> None:
    """Alice, who set the time, can no longer run workflows, so her schedule is held, and Dave,
    an Operator and Approver, takes it over by saving the same schedule, which publishes no
    version."""
    async with c.v.own.lab.h.db.transaction("orchestration") as uow:
        dave = Person(UserId("dave"), "dave@example.test", "Dave", True, True, BOB.user_id, NOW)
        await PeopleStore().insert(uow, dave)
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_operator = false WHERE id = 'alice'"
        )
    assert (await c.v.view(use_case_id))["schedule"]["held"] is not None
    assert (await saves_the_time(c, use_case_id, "dave", version)).status_code == 200
    view = await c.v.view(use_case_id)
    assert (view["version"], view["schedule"]["owner_name"]) == (version, "Dave")


async def none_approves_a_scheduled_run(
    c: ChangeLab, use_case_id: str, parties: tuple[str, ...], freed: tuple[str, ...] = ()
) -> None:
    """A scheduled run of the version in use is the work of each of `parties`, so the gate
    refuses each of them, as Approvers, a write of it, and lets Bob decide it, and each of
    `freed`, whose work it no longer is."""
    row = await c.v.own.row(
        "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert row is not None
    workflow_id = str(row["n8n_workflow_id"])
    db = c.v.own.lab.h.db
    async with db.transaction("orchestration") as uow:
        before = {run.run_id for run in await Store().list_runs(uow)}

    live = c.v.n8n.workflows[workflow_id]["activeVersionId"]
    answer, _ = await first_call(c.v, workflow_id, "trigger", live)
    assert (answer.status_code, answer.json()) == (200, {"goes_on": True}), answer.text
    async with db.transaction("orchestration") as uow:
        [scheduled] = [run for run in await Store().list_runs(uow) if run.run_id not in before]
    assert {UserId(person) for person in parties} <= scheduled.parties
    for person in (*parties, *freed):
        await now_an_approver(c, person)
    asked = ApprovalRequest(
        ApprovalId("apr_scheduled"),
        scheduled.run_id,
        ProposalId("prop_scheduled"),
        Digest("a" * 64),
        ApprovalPolicy((ApprovalStep("Ask an Approver", AnyApprover()),)),
        scheduled.parties,
    )
    for person in parties:
        principal = Principal(UserId(person), APPROVER, person.title())
        assert why_not(asked, [], principal) == Refusal.OWN_WORK, person
    assert why_not(asked, [], BOB) is None
    for person in freed:
        principal = Principal(UserId(person), APPROVER, person.title())
        assert why_not(asked, [], principal) is None, person
