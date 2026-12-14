"""A Planner layout is set up as a draft. Where the platform carries workflows in n8n, only Deploy
to live takes it there and turns it on (ADR 0061, DEPLOY-GATE-PLAN DG5). On the shared run
workflow, where the platform has no n8n, a draft is tried with a test run that stops at the yes,
then turned on (ADR 0044)."""

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import httpx
import pytest

from platform_api.builder.cards import VERSION_CHECKER_ID
from platform_api.builder.deploys import TEST_FAILED, Stop
from platform_api.builder.lifecycle import (
    AlreadyDeleted,
    Deleted,
    Draft,
    Lifecycle,
    On,
    Paused,
    delete,
    from_columns,
    is_on,
    pause,
    restore,
    resume,
    to_columns,
    turn_on,
)
from platform_api.builder.n8n_draft import READY
from platform_api.builder.place_links import Named
from platform_api.builder.service import NOT_DEPLOYED_YET
from platform_api.builder.versions import run_digest
from platform_api.monitoring.events import RunSucceeded, StepFinished, WriteActionProposed
from platform_api.orchestration.runs import AwaitingApproval, Leg, Outcome, StepName, Succeeded
from platform_api.shared import N8nExecutionId, RunId
from tests import test_builder_lifecycle
from tests.fake_n8n import FakeN8n
from tests.held_connections import tracked
from tests.support import BOB, NOW
from tests.test_builder_lifecycle import (
    ALICE_ID,
    VALUES,
    WORK,
    Lab,
    changes,
    versions,
)
from tests.test_card_runs import output, ticket
from tests.test_checks_before_deploy import REPO, UNFIT, FakePlaces, fitting, unfit
from tests.test_n8n_builder import Drafts, LabLike, Planner, planner_for, with_n8n

pytestmark = pytest.mark.anyio

lab = test_builder_lifecycle.lab

TURN_ON_PATH = "/api/v1/use-cases/{use_case_id}/turn-on"
RUNS_PATH = "/api/v1/use-cases/{use_case_id}/runs"
EVERY_MONDAY = {"day": "monday", "at": "09:00"}
TEST_PASSED = "Test run passed up to the approval step. Changed nothing."
NOT_ON_YET = {"detail": "This workflow isn’t on yet. Do a test run, or turn it on to run it."}


def test_a_draft_is_not_on_and_turning_it_on_puts_it_on():
    assert is_on(Draft()) is False
    assert turn_on(Draft()) == On()


def test_turning_on_changes_nothing_once_it_was_turned_on():
    paused = Paused(NOW, ALICE_ID)
    assert turn_on(On()) == On()
    assert turn_on(paused) == paused
    assert turn_on(Deleted(NOW, ALICE_ID, Draft())) == AlreadyDeleted()


def test_pausing_or_resuming_a_draft_leaves_it_a_draft():
    assert pause(Draft(), NOW, ALICE_ID) == Draft()
    assert resume(Draft()) == Draft()


def test_a_deleted_draft_is_restored_as_a_draft():
    assert restore(delete(Draft(), NOW, ALICE_ID), NOW + timedelta(hours=1)) == Draft()


@pytest.mark.parametrize("state", [Draft(), Deleted(NOW, ALICE_ID, Draft())])
def test_a_draft_round_trips_through_its_columns(state: Lifecycle):
    assert from_columns(to_columns(state)) == state


async def set_up(lab: Lab, body: dict[str, Any]) -> str:
    full = {
        "name": "LangGraph release check",
        "instruction": "Check LangGraph for new releases.",
        "agents": [{"card_id": VERSION_CHECKER_ID, "values": VALUES}],
        **body,
    }
    r = await lab.call("alice", "POST", "/api/v1/agent-use-cases", full)
    assert r.status_code == 201, r.text
    return r.json()["use_case_id"]


async def draft(lab: Lab) -> str:
    return await set_up(lab, {"schedule": EVERY_MONDAY})


async def use_case(lab: LabLike, use_case_id: str) -> dict[str, Any]:
    r = await lab.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")
    assert r.status_code == 200, r.text
    return r.json()


async def turn_on_as(lab: Lab, user: str | None, use_case_id: str) -> httpx.Response:
    path = f"/api/v1/use-cases/{use_case_id}/turn-on"
    return await lab.call(user, "POST", path, template=TURN_ON_PATH)


async def try_it(lab: Lab, use_case_id: str) -> RunId:
    path = f"/api/v1/use-cases/{use_case_id}/runs"
    r = await lab.call("alice", "POST", path, {"test": True}, template=RUNS_PATH)
    assert r.status_code == 201, r.text
    return RunId(r.json()["run_id"])


async def work_leg(lab: Lab, run_id: RunId) -> None:
    """The work leg as n8n runs it: the agents propose a ticket, then the approval step."""
    h = lab.h
    h.agent.output = output(ticket(VERSION_CHECKER_ID))
    await h.orchestrator.tick()
    await h.orchestrator.on_step(run_id, StepName.RUN_AGENTS, WORK)
    reply = await h.orchestrator.on_step(run_id, StepName.ASK_APPROVAL, WORK)
    assert reply.outcome in {"test_passed", "approval_opened"}
    await h.orchestrator.tick()


async def test_a_workflow_set_up_off_is_a_draft_with_its_schedule_and_no_next_run(lab: Lab):
    use_case_id = await draft(lab)

    view = await use_case(lab, use_case_id)

    assert (view["state"], view["version"], view["next_run_at"]) == ("draft", 1, None)
    assert (view["schedule"]["day"], view["schedule"]["at"]) == ("monday", "09:00")
    assert [u["state"] for u in await lab.listed()] == ["draft"]
    assert changes(await versions(lab, use_case_id)) == [(1, None, None, None, None, False)], (
        "its one version is listed, and none runs: nothing is published yet"
    )


async def test_on_is_no_longer_a_way_to_set_a_workflow_up(lab: Lab):
    body = {
        "name": "LangGraph release check",
        "instruction": "Check LangGraph for new releases.",
        "agents": [{"card_id": VERSION_CHECKER_ID, "values": VALUES}],
        "on": True,
    }
    r = await lab.call("alice", "POST", "/api/v1/agent-use-cases", body)
    assert r.status_code == 422, "only Deploy to live puts a workflow on"
    assert await lab.listed() == []


async def test_run_now_on_a_draft_is_refused_and_starts_nothing(lab: Lab):
    use_case_id = await draft(lab)
    path = f"/api/v1/use-cases/{use_case_id}/runs"

    refused = await lab.call("alice", "POST", path, template=RUNS_PATH)

    assert (refused.status_code, refused.json()) == (409, NOT_ON_YET)
    assert await lab.runs() == []


async def test_a_test_run_of_a_draft_stops_at_the_yes_and_writes_nothing(lab: Lab):
    use_case_id = await draft(lab)
    run_id = await try_it(lab, use_case_id)

    await work_leg(lab, run_id)

    state = await lab.h.state(run_id)
    assert isinstance(state, Succeeded) and state.outcome is Outcome.TEST_PASSED
    assert await lab.h.jira.tickets() == []
    assert await lab.h.teams.messages() == [], "nobody was asked for a yes in Teams"
    assert [leg for _, leg, rid in lab.h.engine.legs if rid == run_id] == [Leg.WORK]
    run = (await lab.call("bob", "GET", f"/api/v1/runs/{run_id}")).json()
    assert (run["state"], run["outcome"], run["written"], run["test"]) == (
        "succeeded",
        "test_passed",
        [],
        True,
    )
    assert "approval" not in run
    events = await lab.h.log.read_after(run_id, 0)
    kinds = [e.kind for e in events]
    assert "approval_requested" not in kinds
    [proposed] = [e for e in events if isinstance(e, WriteActionProposed)]
    assert [a.line for a in proposed.data.actions] == ["Create Jira ticket in MOCK: New release"]
    assert kinds[-3:] == ["step_started", "step_finished", "run_succeeded"]
    gate = [e for e in events if isinstance(e, StepFinished) and e.data.step == "ask_approval"]
    assert [e.data.outcome for e in gate] == ["test_passed"]
    [succeeded] = [e for e in events if isinstance(e, RunSucceeded)]
    assert (succeeded.summary, succeeded.data.outcome) == (TEST_PASSED, "test_passed")


async def test_the_safety_checker_refuses_a_write_for_a_test_run_of_a_draft(lab: Lab):
    use_case_id = await draft(lab)
    run_id = await try_it(lab, use_case_id)
    await work_leg(lab, run_id)

    stray = await lab.h.orchestrator.on_step(run_id, StepName.WRITE_ACTION, N8nExecutionId("77"))

    assert (stray.proceed, stray.outcome) == (False, "refused")
    assert await lab.h.jira.tickets() == []
    assert (await lab.h.kinds(run_id))[-2:] == ["write_action_denied", "step_finished"]
    again = await lab.h.orchestrator.on_step(run_id, StepName.ASK_APPROVAL, WORK)
    assert (again.proceed, again.outcome) == (False, "replayed")
    assert await lab.h.teams.messages() == []
    state = await lab.h.state(run_id)
    assert isinstance(state, Succeeded) and state.outcome is Outcome.TEST_PASSED


async def test_a_test_run_started_on_a_draft_stops_at_the_yes_after_it_is_turned_on(lab: Lab):
    use_case_id = await draft(lab)
    run_id = await try_it(lab, use_case_id)
    assert (await turn_on_as(lab, "alice", use_case_id)).json()["state"] == "on"

    await work_leg(lab, run_id)

    state = await lab.h.state(run_id)
    assert isinstance(state, Succeeded) and state.outcome is Outcome.TEST_PASSED
    assert await lab.h.teams.messages() == []


async def test_a_test_run_of_a_workflow_that_is_on_still_asks_for_a_yes(lab: Lab):
    use_case_id = await set_up(lab, {})
    assert (await turn_on_as(lab, "alice", use_case_id)).status_code == 200
    run_id = await try_it(lab, use_case_id)

    await work_leg(lab, run_id)

    assert isinstance(await lab.h.state(run_id), AwaitingApproval)
    assert len(await lab.h.teams.messages()) == 1


async def test_turning_on_publishes_version_1(lab: Lab):
    use_case_id = await draft(lab)
    lab.h.advance(timedelta(minutes=5))

    on = await turn_on_as(lab, "carol", use_case_id)

    assert on.status_code == 200, on.text
    assert (on.json()["state"], on.json()["version"]) == ("on", 1)
    assert changes(await versions(lab, use_case_id)) == [(1, None, None, None, None, True)]


async def test_turning_on_twice_answers_the_same_and_publishes_nothing_more(lab: Lab):
    use_case_id = await draft(lab)
    first = await turn_on_as(lab, "alice", use_case_id)
    lab.h.advance(timedelta(minutes=5))

    second = await turn_on_as(lab, "alice", use_case_id)

    assert (second.status_code, second.json()) == (200, first.json())
    assert changes(await versions(lab, use_case_id)) == [(1, None, None, None, None, True)]


async def test_turning_on_a_paused_workflow_leaves_it_paused(lab: Lab):
    use_case_id = await draft(lab)
    await turn_on_as(lab, "alice", use_case_id)
    await lab.move("alice", "pause", use_case_id)

    again = await turn_on_as(lab, "alice", use_case_id)

    assert (again.json()["state"], again.json()["next_run_at"]) == ("paused", None)


async def test_pause_and_resume_leave_a_draft_a_draft(lab: Lab):
    use_case_id = await draft(lab)
    assert (await lab.move("alice", "pause", use_case_id)).json()["state"] == "draft"
    assert (await lab.move("alice", "resume", use_case_id)).json()["state"] == "draft"
    assert await lab.paused_columns(use_case_id) == (None, None, None, None)


async def test_a_deleted_draft_comes_back_a_draft(lab: Lab):
    use_case_id = await draft(lab)
    assert (await lab.move("alice", "delete", use_case_id)).status_code == 200
    assert (await turn_on_as(lab, "alice", use_case_id)).status_code == 404
    assert (await lab.move("alice", "restore", use_case_id)).json()["state"] == "draft"


async def test_saving_a_draft_s_schedule_publishes_no_version_and_turn_on_uses_it(lab: Lab):
    use_case_id = await draft(lab)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"

    saved = await lab.call(
        "alice", "PUT", path, {"day": "friday", "at": "17:30", "expected_version": 1}
    )

    assert saved.status_code == 200, saved.text
    assert (saved.json()["state"], saved.json()["version"]) == ("draft", 1)
    assert (saved.json()["schedule"]["day"], saved.json()["schedule"]["at"]) == ("friday", "17:30")
    assert changes(await versions(lab, use_case_id)) == [(1, None, None, None, None, False)], (
        "saving its schedule makes no new version"
    )
    undo = await lab.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/versions/1/undo")
    assert (undo.status_code, undo.json()) == (404, {"detail": "No such version"})
    on = await turn_on_as(lab, "alice", use_case_id)
    assert (on.json()["version"], on.json()["schedule"]["day"]) == (1, "friday")


async def test_only_an_operator_turns_a_workflow_on(lab: Lab):
    use_case_id = await draft(lab)
    refused = await turn_on_as(lab, "bob", use_case_id)
    assert (refused.status_code, refused.json()) == (
        403,
        {"detail": "Only an Operator can change workflows."},
    )
    assert (await use_case(lab, use_case_id))["state"] == "draft"
    assert (await turn_on_as(lab, None, use_case_id)).status_code == 401


async def test_turning_on_an_unknown_workflow_is_404(lab: Lab):
    r = await turn_on_as(lab, "alice", "uc_nope")
    assert (r.status_code, r.json()) == (404, {"detail": "No such workflow"})


N8N_BODY: dict[str, Any] = {
    "name": "LangGraph release check",
    "instruction": "Create a Jira ticket when LangGraph has a new release.",
    "agents": [{"card_id": VERSION_CHECKER_ID, "values": VALUES}],
    "schedule": {"day": "every_day", "at": "08:00"},
}


@pytest.fixture
async def planner(lab: Lab) -> AsyncIterator[Planner]:
    n8n = FakeN8n()
    with_n8n(lab, Drafts(n8n, lab.h.db))
    planner = planner_for(lab, n8n)
    yield planner
    await planner.drafted.settle()


async def set_up_in(planner: Planner) -> str:
    made = await planner.lab.call("alice", "POST", "/api/v1/agent-use-cases", N8N_BODY)
    assert made.status_code == 201, made.text
    return made.json()["use_case_id"]


async def test_set_up_keeps_the_layout_and_puts_nothing_in_the_platform_s_n8n(planner: Planner):
    made = await planner.lab.call("alice", "POST", "/api/v1/agent-use-cases", N8N_BODY)

    assert made.status_code == 201, made.text
    body = made.json()
    assert planner.n8n.workflows == {}, "only Deploy to live moves it there"
    assert "n8n_workflow_id" not in body
    assert body["approval_steps"] == [
        {
            "write": "Create ticket",
            "kept": True,
            "words": "It waits for an Approver on each run, before each ticket is made.",
            "from_words": False,
        }
    ]
    assert body["build_log"][-1]["text"] == READY
    assert "Ask an Approver" in [b["name"] for b in body["blocks"]]
    kept = await planner.row(
        "SELECT u.draft, u.engine, u.n8n_workflow_id, v.n8n_version_id, v.digest, v.document"
        " FROM builder.use_cases u JOIN builder.use_case_versions v USING (use_case_id)"
        " WHERE u.use_case_id = %s",
        body["use_case_id"],
    )
    assert (kept["draft"], kept["engine"], kept["n8n_workflow_id"], kept["n8n_version_id"]) == (
        True,
        "own",
        None,
        None,
    )
    assert kept["digest"] == run_digest(kept["document"])
    view = await planner.read(body["use_case_id"])
    assert (view["can_deploy"], view["why_not_deploy"], view["deploy"]) == (True, None, None)
    assert view["approval_steps"] == body["approval_steps"]


async def test_turn_on_refuses_a_layout_that_never_went_through_deploy_to_live(planner: Planner):
    use_case_id = await set_up_in(planner)

    refused = await planner.move("turn-on", use_case_id, "alice")

    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": "Only Deploy to live turns a draft on."},
    )
    assert (await use_case(planner.lab, use_case_id))["state"] == "draft"
    assert planner.n8n.workflows == {}


async def test_with_approval_on_bob_approves_and_it_moves_tests_and_goes_on(planner: Planner):
    use_case_id = await set_up_in(planner)

    pressed = await planner.press(use_case_id, user="carol")

    assert pressed.status_code == 200, pressed.text
    after = pressed.json()
    assert (after["deploy"]["state"], after["can_deploy"], after["why_not_deploy"]) == (
        "waiting",
        False,
        "Waiting for an Approver. You sent it, and only an Approver can decide it.",
    )
    assert planner.n8n.workflows == {}, "nothing is in the platform's n8n before the yes"
    approval_id = after["approval_link"].rsplit("/", 1)[1]
    for party in ("alice", "carol"):
        assert (await planner.approve(approval_id, user=party)).status_code == 403
    page = await planner.lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")
    assert page.json()["writes"] == [
        {"block": "Create ticket", "asked": True, "words": "waits for an Approver on each run"}
    ]
    assert {"system": "Jira", "address": "https://jira.example.test"}.items() <= next(
        s for s in page.json()["systems"] if s["system"] == "Jira"
    ).items()
    assert (await planner.approve(approval_id)).status_code == 201
    await planner.work()

    view = await use_case(planner.lab, use_case_id)
    assert view["state"] == "on"
    [(workflow_id, held)] = planner.n8n.workflows.items()
    assert held["activeVersionId"] is not None, "published in n8n"
    deploy = await planner.deploys.latest(use_case_id)
    assert deploy is not None and deploy.state == "on"
    assert (deploy.approval, deploy.approved_by, deploy.pressed_by) == ("asked", "bob", "carol")
    assert (deploy.n8n_workflow_id, deploy.version) == (workflow_id, 1)
    assert deploy.n8n_version_id is not None
    assert await planner.deploys.record_of(workflow_id, deploy.n8n_version_id) == deploy
    assert await planner.deploys.steps(deploy.deploy_id) == [
        ("pressed", "carol"),
        ("waiting", None),
        ("approved", "bob"),
        ("moved", None),
        ("tested", None),
        ("on", "carol"),
    ]
    done = await planner.read(use_case_id)
    assert (done["can_deploy"], done["why_not_deploy"], done["deploy"]["approved_by"]) == (
        False,
        None,
        "Bob",
    )


async def test_with_approval_off_one_press_takes_it_to_on(planner: Planner):
    await planner.switch.turn_off(BOB, confirmed=True)
    use_case_id = await set_up_in(planner)
    assert (await planner.read(use_case_id))["approval_off"] is True

    pressed = await planner.press(use_case_id)
    await planner.work()

    assert pressed.json()["approval_link"] is None
    assert (await use_case(planner.lab, use_case_id))["state"] == "on"
    deploy = await planner.deploys.latest(use_case_id)
    assert deploy is not None
    assert (deploy.state, deploy.approval, deploy.approval_off_by) == ("on", "off", "bob")
    assert await planner.deploys.steps(deploy.deploy_id) == [
        ("pressed", "alice"),
        ("approval_off", "alice"),
        ("moved", None),
        ("tested", None),
        ("on", "alice"),
    ]


async def test_pause_and_resume_of_a_deployed_layout_need_no_new_deploy(planner: Planner):
    await planner.switch.turn_off(BOB, confirmed=True)
    use_case_id = await set_up_in(planner)
    await planner.press(use_case_id)
    await planner.work()

    assert (await planner.move("pause", use_case_id)).json()["state"] == "paused"
    assert (await planner.move("resume", use_case_id)).json()["state"] == "on"
    assert (await planner.move("turn-on", use_case_id, "alice")).json()["state"] == "on"
    async with planner.lab.h.db.connection("builder") as conn:
        count = await (
            await conn.execute(
                "SELECT count(*) AS n FROM builder.deploys WHERE use_case_id = %s", (use_case_id,)
            )
        ).fetchone()
    assert count is not None and count["n"] == 1


async def test_a_layout_laid_out_in_n8n_before_dg5_is_adopted_and_goes_on(planner: Planner):
    """A Planner draft saved in the platform's n8n before Deploy to live keeps its workflow there:
    the move takes it as it is, by its digest (Appendix E)."""
    use_case_id = await set_up_in(planner)
    kept = await planner.row(
        "SELECT document FROM builder.use_case_versions WHERE use_case_id = %s", use_case_id
    )
    saved = await Drafts(planner.n8n, planner.lab.h.db).save_draft(kept["document"])
    async with planner.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET n8n_workflow_id = %s WHERE use_case_id = %s",
            (saved.workflow_id, use_case_id),
        )
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET n8n_version_id = %s WHERE use_case_id = %s",
            (saved.version_id, use_case_id),
        )
    await planner.switch.turn_off(BOB, confirmed=True)

    await planner.press(use_case_id)
    await planner.work()

    assert list(planner.n8n.workflows) == [saved.workflow_id], "no second workflow"
    assert (await use_case(planner.lab, use_case_id))["state"] == "on"
    deploy = await planner.deploys.latest(use_case_id)
    assert deploy is not None
    assert (deploy.n8n_workflow_id, deploy.n8n_version_id) == (saved.workflow_id, saved.version_id)


async def test_a_try_cut_off_after_n8n_made_the_workflow_takes_it_on_the_next_try(planner: Planner):
    await planner.switch.turn_off(BOB, confirmed=True)
    use_case_id = await set_up_in(planner)
    await planner.press(use_case_id)
    deploy = await planner.deploys.latest(use_case_id)
    assert deploy is not None
    kept = await planner.row(
        "SELECT document FROM builder.use_case_versions WHERE use_case_id = %s", use_case_id
    )
    left = await Drafts(planner.n8n, planner.lab.h.db).save_draft(kept["document"])
    async with planner.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET n8n_workflow_id = %s WHERE use_case_id = %s",
            (left.workflow_id, use_case_id),
        )

    await planner.work()

    assert list(planner.n8n.workflows) == [left.workflow_id]
    assert (await use_case(planner.lab, use_case_id))["state"] == "on"


async def test_the_approval_names_whose_draft_it_is_and_who_sent_it(planner: Planner):
    """Walk, 12 Dec 2026: Carol pressed Deploy to live on Alice's draft, and Bob's page said
    "from Carol's draft". The page names the draft's maker beside its sender (principle 7)."""
    use_case_id = await set_up_in(planner)
    pressed = (await planner.press(use_case_id, user="carol")).json()
    approval_id = pressed["approval_link"].rsplit("/", 1)[1]

    page = (await planner.lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()

    assert (page["made_by"], page["approval"]["sent_by"]) == ("Alice", "Carol")


async def test_a_waiting_deploy_tells_each_person_the_true_reason_they_can_t_decide(
    planner: Planner,
):
    """Walk, 12 Dec 2026: Carol, who isn't an Approver, pressed Deploy to live on Alice's draft,
    and her page said "You can't approve your own draft." The draft isn't hers. Each person reads
    why the gate itself would refuse them, and that they sent it when they did (principles 6
    and 7)."""
    use_case_id = await set_up_in(planner)
    assert (await planner.press(use_case_id, user="carol")).status_code == 200

    said = {p: (await planner.read(use_case_id, p))["why_not_deploy"] for p in ("alice", "carol")}
    bob = (await planner.lab.call("bob", "GET", f"/api/v1/use-cases/{use_case_id}/deploy")).json()

    assert said == {
        "alice": "Waiting for an Approver. You can’t approve your own draft.",
        "carol": "Waiting for an Approver. You sent it, and only an Approver can decide it.",
    }
    assert bob["why_not_deploy"] == "It waits for your approval."


async def test_the_approval_page_tells_each_person_what_the_draft_s_card_tells_them(
    planner: Planner,
):
    """Walk, 12 Dec 2026: Carol's card said "You sent it, and only an Approver can decide it."
    while the approval page said "Only an Approver can decide a deploy." One fact, one line."""
    use_case_id = await set_up_in(planner)
    pressed = (await planner.press(use_case_id, user="carol")).json()
    approval_id = pressed["approval_link"].rsplit("/", 1)[1]

    for person in ("alice", "carol"):
        card = (await planner.read(use_case_id, person))["why_not_deploy"]
        path = f"/api/v1/deploy-approvals/{approval_id}"
        page = (await planner.lab.call(person, "GET", path)).json()
        assert (page["you_can_decide"], page["why_not"]) == (False, card), person


async def test_a_sender_who_is_an_approver_reads_that_they_sent_it(planner: Planner):
    use_case_id = await set_up_in(planner)
    async with planner.lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_approver = true WHERE id = 'carol'"
        )
    assert (await planner.press(use_case_id, user="carol")).status_code == 200

    said = (await planner.read(use_case_id, "carol"))["why_not_deploy"]

    assert said == "Waiting for an Approver. You sent it, so you can’t approve it."


async def test_a_draft_whose_deploy_waits_for_an_approver_says_so_wherever_it_is_listed(
    planner: Planner,
):
    """Walk, 12 Dec 2026: while its Deploy to live waited, a Planner draft read Draft on its page,
    on Workflows, in the rail and on Home, where a drafted workflow reads Waiting for approval."""
    use_case_id = await set_up_in(planner)
    assert (await use_case(planner.lab, use_case_id))["deploy_waiting"] is False

    assert (await planner.press(use_case_id, user="carol")).status_code == 200

    listed = (await planner.lab.call("alice", "GET", "/api/v1/use-cases")).json()["use_cases"]
    assert [u["deploy_waiting"] for u in listed if u["use_case_id"] == use_case_id] == [True]
    assert (await use_case(planner.lab, use_case_id))["deploy_waiting"] is True
    approval_id = (await planner.read(use_case_id))["approval_link"].rsplit("/", 1)[1]
    assert (await planner.approve(approval_id)).status_code == 201
    await planner.work()
    after = await use_case(planner.lab, use_case_id)
    assert (after["state"], after["deploy_waiting"]) == ("on", False)


async def test_deleting_a_layout_while_its_deploy_waits_withdraws_its_request(planner: Planner):
    use_case_id = await set_up_in(planner)
    pressed = (await planner.press(use_case_id, user="carol")).json()
    assert (await planner.move("delete", use_case_id)).status_code == 200

    approval_id = pressed["approval_link"].rsplit("/", 1)[1]
    page = (await planner.lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    refused = await planner.approve(approval_id)
    await planner.work()

    assert (page["you_can_decide"], page["approval"]["status"]) == (False, "withdrawn")
    assert refused.status_code == 403
    deploy = await planner.deploys.latest(use_case_id)
    assert deploy is not None and deploy.state == "withdrawn"
    assert planner.n8n.workflows == {}


NOT_AS_DRAWN = "It changed after you looked at it. Look again before you deploy it."


async def test_a_layout_s_page_deploys_only_the_version_it_drew(
    planner: Planner, monkeypatch: pytest.MonkeyPatch
):
    """Walk 5 review, m7: a layout whose deploy's test failed stays a draft in n8n, where a saved
    schedule changes its version 1 in place. Its page pressed Deploy to live with nothing to say
    what it drew, so a schedule saved after the page read it went in its place."""

    async def failed(run_id: str) -> Stop:
        return Stop(TEST_FAILED)

    monkeypatch.setattr(planner.runs, "outcome", failed)
    use_case_id = await set_up_in(planner)
    await planner.deployed(use_case_id)
    drawn = await use_case(planner.lab, use_case_id)
    saved = await planner.lab.call(
        "alice",
        "PUT",
        f"/api/v1/use-cases/{use_case_id}/schedule",
        {"day": "friday", "at": "17:30", "expected_version": 1},
    )
    assert saved.status_code == 200, saved.text
    tried = await planner.deploys.latest(use_case_id)
    path = f"/api/v1/use-cases/{use_case_id}/deploy"

    refused = await planner.lab.call("carol", "POST", path, {"digest": drawn["digest"]})

    assert (refused.status_code, refused.json()["detail"]) == (409, NOT_AS_DRAWN)
    assert await planner.deploys.latest(use_case_id) == tried
    pressed = await planner.lab.call("carol", "POST", path, {"digest": saved.json()["digest"]})
    assert pressed.status_code == 200, pressed.text
    held = await planner.row(
        "SELECT digest FROM builder.use_case_versions WHERE use_case_id = %s", use_case_id
    )
    deploy = await planner.deploys.latest(use_case_id)
    assert deploy is not None and deploy != tried and deploy.digest == held["digest"]


async def test_only_an_operator_presses_deploy_to_live(planner: Planner):
    use_case_id = await set_up_in(planner)
    assert (await planner.press(use_case_id, user="bob")).status_code == 403
    assert (await planner.press("uc_nope")).status_code == 404


async def test_a_test_run_of_a_layout_not_yet_deployed_says_deploy_to_live_runs_it(
    planner: Planner,
):
    use_case_id = await set_up_in(planner)

    refused = await planner.lab.call(
        "alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs", {"test": True}
    )

    assert (refused.status_code, refused.json().get("detail")) == (409, NOT_DEPLOYED_YET), (
        refused.text
    )
    assert planner.n8n.workflows == {}


async def test_deploy_to_live_on_a_layout_waits_until_every_check_passes(lab: Lab):
    """Checks before deploy, with the draft card's rules and words (DG15): the place its agent
    reads is looked up through GitHub's key, and the press reads them again."""
    n8n, places = FakeN8n(), FakePlaces()
    places.places[("repository", REPO)] = None
    with_n8n(lab, Drafts(n8n, lab.h.db))
    planner = planner_for(lab, n8n, places=places)
    use_case_id = await set_up_in(planner)

    view = await planner.read(use_case_id)

    assert [(c["state"], c["words"], c["setting"]) for c in view["checks"]] == [
        ("not_found", f"GitHub repository {REPO} not found.", None),
        ("passed", "Jira project MOCK found", None),
    ], "its agent reads both, the project to look for a ticket already there"
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, "Fix 1 check first")
    refused = await planner.press(use_case_id)
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")

    places.places[("repository", REPO)] = Named(REPO, REPO)
    view = await planner.read(use_case_id)
    assert view["can_deploy"] is True
    assert [c["state"] for c in view["checks"]] == ["passed", "passed"]
    pressed = await planner.press(use_case_id)
    assert pressed.status_code == 200, pressed.text
    assert pressed.json()["checks"] == [], "nothing to check once its deploy is on its way"
    await planner.drafted.settle()


async def test_deploy_to_live_on_a_layout_waits_while_a_write_doesn_t_fit(lab: Lab):
    """ADR 0067, section 7: its write gets a line, asked before the press takes the workflow's
    lock or a connection (#495)."""
    n8n, places = FakeN8n(), FakePlaces()
    with_n8n(lab, Drafts(n8n, lab.h.db))
    planner = planner_for(lab, n8n, places=places)
    use_case_id = await set_up_in(planner)
    asked = unfit(places)

    with tracked():
        view = await planner.read(use_case_id)
        refused = await planner.press(use_case_id)

    assert (view["checks"][-1]["state"], view["checks"][-1]["words"]) == ("doesnt_fit", UNFIT.words)
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, "Fix 1 check first")
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")
    assert len(asked.asked) == 2


async def test_a_press_with_approval_off_while_a_layout_waits_runs_its_write_lines(lab: Lab):
    """A press that replaces the Approver's yes runs the checks a first press runs, so a field
    that became required while the request waited keeps it waiting."""
    n8n, places = FakeN8n(), FakePlaces()
    with_n8n(lab, Drafts(n8n, lab.h.db))
    planner = planner_for(lab, n8n, places=places)
    use_case_id = await set_up_in(planner)
    fitting(places)
    pressed = await planner.press(use_case_id)
    assert pressed.status_code == 200, pressed.text
    asked = unfit(places)
    await planner.switch.turn_off(BOB, confirmed=True)

    with tracked():
        view = await planner.read(use_case_id)
        refused = await planner.press(use_case_id)

    assert (view["checks"][-1]["state"], view["checks"][-1]["words"]) == ("doesnt_fit", UNFIT.words)
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, "Fix 1 check first")
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")
    going = await planner.deploys.going(use_case_id)
    assert going is not None and going.state == "waiting", "the request stays"
    assert asked.asked
