"""Deploy to live (ADR 0061, DEPLOY-GATE-PLAN DG4): one press takes a drafted workflow from the
sandbox to on. With the approval switch on, an Approver who is not a party approves first; off,
it goes at once. Each step resumes after a restart, a failed test leaves it off with the reason,
and each deploy record keeps what a run is checked against."""

import importlib
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, LiteralString, cast

import psycopg
import pytest

from platform_api.builder.asked_steps import ask_steps
from platform_api.builder.deploys import (
    APPROVED_JIRA,
    LEASE,
    NO_LONGER_AN_OPERATOR,
    TELL_NONE,
    TEST_FAILED,
    AskedWrite,
    Carrying,
    CarryRefused,
    Deploys,
    Described,
    HeldNow,
    HowLive,
    NotCarried,
    Passed,
    Renewal,
    Stop,
    SystemPlace,
    carry,
    carry_from,
    counted,
    how_live,
    may_carry,
    never_live,
    still_in_place,
)
from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS
from platform_api.builder.drafted_workflows import CONNECTED_IT
from platform_api.builder.drafted_workflows import Refused as DraftRefused
from platform_api.builder.layout import CREATE_TICKET, NEWER, lay_out
from platform_api.builder.n8n_facts import BuilderWorkflowFacts
from platform_api.builder.versions import SCHEDULE_TYPE, run_digest, with_schedule
from platform_api.db import Database, json
from platform_api.migrations import downgrade, upgrade, upgrade_all
from platform_api.orchestration import (
    ApprovalPolicy,
    Ended,
    Linked,
    RanWith,
    Schedule,
    SettingsCheck,
    TryAgain,
    WorkflowPlan,
)
from platform_api.orchestration.approval_control import ApprovalControl
from platform_api.orchestration.deploy_approvals import STEPS as ASK_STEPS
from platform_api.orchestration.people_store import People
from platform_api.settings import GITHUB_API, settings_from_env
from platform_api.shared import ApprovalId, UserId
from platform_api.wiring import TELL_SYSTEMS, deploy_systems
from tests.conftest import PostgresUrls
from tests.support import ALICE, BOB, LOCAL_ENV, NOW, TEAM_ZONE, approval_off, said_on, stands
from tests.test_access_review import access_review
from tests.test_drafted_layout import block, release_check
from tests.test_drafted_workflows import HELD, WORDS, Lab, Rules, drafted, lab, without_an_ask
from tests.test_layout import AGENT_CARDS, ERROR_WORKFLOW, RELEASE_CHECK

pytestmark = pytest.mark.anyio

__all__ = ["lab"]


async def turned_off(lab: Lab) -> None:
    assert lab.control is not None
    await approval_off(lab.control)


async def record(lab: Lab, drafted_id: str) -> Any:
    assert lab.deploys is not None
    view = await lab.read(drafted_id)
    deploy = await lab.deploys.get(view["deploy"]["deploy_id"])
    assert deploy is not None
    return deploy


async def test_with_approval_on_a_press_waits_for_an_approver_who_is_not_a_party(lab: Lab):
    view = await lab.start(user="alice")

    pressed = await lab.deploy(view["drafted_id"], view["revision"], user="carol")

    assert pressed.status_code == 200, pressed.text
    after = pressed.json()
    assert (after["state"], after["deploy"]["state"], after["deploy"]["approval"]) == (
        "waiting",
        "waiting",
        "asked",
    )
    assert after["approval"]["link"].startswith("/deploy-approvals/")
    assert (after["can_deploy"], after["why_not_deploy"]) == (
        False,
        "Waiting for an Approver. You sent it, and only an Approver can decide it.",
    )
    await lab.approvals.work_once()
    [notice] = lab.channel.posted
    own_work = "Alice can’t decide, because it is their own work."
    assert own_work in said_on(notice, "asked_by")
    assert lab.n8n.saved == [], "nothing is in the platform's n8n before the yes"
    again = await lab.deploy(view["drafted_id"], view["revision"], user="carol")
    assert again.status_code == 409, "a second press while it waits, with approval on"


async def test_a_draft_deployed_with_a_risk_note_keeps_it_in_its_version_s_findings(lab: Lab):
    """A workflow's findings are what the checker found in the version in use, one per stop or
    risk note. A draft whose write has no Ask an Approver step deploys with that note."""
    lab.drafter.answers = [drafted(without_an_ask())]
    view = await lab.mine((await lab.start(user="alice"))["drafted_id"])

    after = await lab.deployed(view, user="carol")

    assert (after["state"], after["deploy"]["state"]) == ("deployed", "on")
    async with lab.db.connection("builder") as conn:
        rows = await (
            await conn.execute("SELECT grade, findings FROM builder.use_case_versions")
        ).fetchall()
    assert [(row["grade"], row["findings"]) for row in rows] == [
        ("can_run", ["“Make the ticket” makes its changes with no approval on each run."])
    ]


async def test_the_workflow_a_draft_sets_up_keeps_the_planner_s_crosses_as_left_out(lab: Lab):
    """What the Planner crossed on the words it sent to the drafter is what the workflow was set up
    without, under Left out on its page, as Set it up keeps it for a card from our blocks."""
    started = await lab.drafted.start(ALICE, WORDS, left_out=["Colour them by team"])
    assert not isinstance(started, DraftRefused)
    view = await lab.mine(started.drafted_id, "alice")
    if view["question"] == APPROVERS:
        view = await lab.answer(view, APPROVERS, "alice", choice=ANY_APPROVER)

    after = await lab.deployed(view, user="carol")

    assert (after["state"], after["deploy"]["state"]) == ("deployed", "on")
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT left_out FROM builder.use_cases WHERE use_case_id = %s",
                (after["deploy"]["use_case_id"],),
            )
        ).fetchone()
    assert row is not None and row["left_out"] == ["Colour them by team"]


async def test_bob_s_approve_and_deploy_moves_tests_and_turns_it_on_as_the_presser(lab: Lab):
    view = await lab.start(user="alice")

    after = await lab.deployed(view, user="carol")

    assert (after["state"], after["deploy"]["state"]) == ("deployed", "on")
    assert (after["deploy"]["pressed_by"], after["deploy"]["approved_by"]) == ("Carol", "Bob")
    [saved] = lab.n8n.saved
    [use_case] = await lab.use_cases()
    assert lab.trials.on == [(use_case["use_case_id"], "carol", 1, "v1")], (
        "on in the presser's name, at the version it moved"
    )
    assert {a["by"] for a in use_case["also"]} == {"alice", "carol"}
    deploy = await record(lab, view["drafted_id"])
    assert (deploy.approval, deploy.approved_by, deploy.approval_off_by) == ("asked", "bob", None)
    assert (deploy.n8n_workflow_id, deploy.n8n_version_id) == ("wf1", "v1")
    assert deploy.settings == saved["settings"]
    assert deploy.run_digest is not None and deploy.version == 1
    assert lab.deploys is not None
    assert await lab.deploys.record_of("wf1", "v1") == deploy, "the record counts once on"
    assert await lab.deploys.steps(deploy.deploy_id) == [
        ("pressed", "carol"),
        ("waiting", None),
        ("approved", "bob"),
        ("moved", None),
        ("tested", None),
        ("on", "carol"),
    ]


def on_a_jira_change() -> WorkflowPlan:
    """The release check started by a Jira Trigger, which registers a webhook in Jira as the
    workflow goes on."""
    plan = release_check().model_dump()
    plan["blocks"][0] = block(
        plan["blocks"][0]["name"], "n8n-nodes-base.jiraTrigger", 1.1, events=["jira:issue_created"]
    )
    plan["settings"] = [s for s in plan["settings"] if s["id"] != "run_time"]
    return WorkflowPlan.model_validate(plan)


async def test_a_trigger_that_registers_itself_reads_so_on_the_record_and_its_page(lab: Lab):
    """The team lead's call after the DG10 fix: a trigger not on LISTENS stays on the record's
    changes, never ours, but the page says what it does, not that it skips the Ask an Approver
    step, since nothing asks before a run starts."""
    lab.drafter.answers = [drafted(on_a_jira_change())]
    view = await lab.mine((await lab.start(user="alice"))["drafted_id"])
    pressed = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()

    page = await lab.call(
        "bob", "GET", f"/api/v1/deploy-approvals/{pressed['approval']['approval_id']}"
    )

    assert page.json()["writes"] == [
        {
            "block": "Every Monday",
            "asked": False,
            "words": "starts runs from Jira and registers itself there",
        },
        {"block": "Make the ticket", "asked": True, "words": "waits for an Approver on each run"},
    ]
    deploy = await record(lab, view["drafted_id"])
    assert deploy.described is not None
    assert AskedWrite("Every Monday", False, (), False, "Jira") in deploy.described.writes


async def test_each_record_names_its_systems_address_and_account_and_its_asked_writes(lab: Lab):
    view = await lab.start(user="alice")
    pressed = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()

    deploy = await record(lab, view["drafted_id"])

    assert deploy.described is not None
    assert HELD[APPROVED_JIRA] in deploy.described.systems
    assert "Jira" not in {p.system for p in deploy.described.systems}, "it reads no Jira"
    assert deploy.described.writes == (AskedWrite("Make the ticket", True, ("Propose a ticket",)),)
    page = await lab.call(
        "bob", "GET", f"/api/v1/deploy-approvals/{pressed['approval']['approval_id']}"
    )
    jira = {
        "system": APPROVED_JIRA,
        "address": "https://jira.example.test",
        "account": "bot@example.test",
        "renewed_by": None,
        "renewed_at": None,
        "practice": False,
        "said": None,
    }
    assert jira in page.json()["systems"]
    assert page.json()["writes"] == [
        {"block": "Make the ticket", "asked": True, "words": "waits for an Approver on each run"}
    ]


@dataclass(frozen=True)
class Renewed:
    """The systems as HELD, with each key renewal given."""

    renewed: Mapping[str, Renewal]

    async def held(self) -> Mapping[str, SystemPlace]:
        return HELD

    async def renewals(self) -> Mapping[str, Renewal]:
        return self.renewed

    async def key_savers(self) -> Mapping[str, UserId]:
        return {}

    async def connectors(self) -> Mapping[str, frozenset[UserId]]:
        return {}

    async def settings_only(self) -> frozenset[str]:
        return frozenset()

    async def without_key(self) -> frozenset[str]:
        return frozenset()


async def test_the_deploy_card_says_who_renewed_a_system_s_key_last_and_when(lab: Lab):
    """ADR 0061, section 4, as the lead kept it on 4 Dec: a renewal pauses nothing, so the
    Approver reads under each system who renewed its key last, and when."""
    assert lab.control is not None
    renewed_at = NOW - timedelta(hours=3)
    deploys = Deploys(
        lab.db,
        lab.approvals,
        lab.control,
        People(lab.db),
        lab.trials,
        Rules(),
        Renewed({"GitHub": Renewal("Carol", renewed_at)}),
    )
    lab.drafted.serve_deploys(deploys)
    lab.deploys = deploys
    view = await lab.start(user="alice")
    pressed = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()

    page = await lab.call(
        "bob", "GET", f"/api/v1/deploy-approvals/{pressed['approval']['approval_id']}"
    )

    systems = {s["system"]: s for s in page.json()["systems"]}
    github = systems["GitHub"]
    assert (github["renewed_by"], datetime.fromisoformat(github["renewed_at"])) == (
        "Carol",
        renewed_at,
    )
    writes = systems[APPROVED_JIRA]
    assert (writes["renewed_by"], writes["renewed_at"]) == (None, None)


async def test_with_approval_off_one_press_takes_it_to_on_and_the_log_says_so(lab: Lab):
    await turned_off(lab)
    view = await lab.start(user="alice")
    before = await lab.read(view["drafted_id"])
    assert (before["approval_off"], before["can_deploy"]) == (True, True)

    pressed = await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    await lab.work()

    assert pressed.json()["approval"] is None
    after = await lab.read(view["drafted_id"])
    assert (after["state"], after["deploy"]["approval"], after["deploy"]["approval_off_by"]) == (
        "deployed",
        "off",
        "Bob",
    )
    assert lab.channel.posted == [], "no request goes out"
    deploy = await record(lab, view["drafted_id"])
    assert (deploy.approved_by, deploy.approval_off_by) == (None, "bob")
    assert lab.deploys is not None
    assert await lab.deploys.steps(deploy.deploy_id) == [
        ("pressed", "alice"),
        ("approval_off", "alice"),
        ("moved", None),
        ("tested", None),
        ("on", "alice"),
    ]


async def went(lab: Lab, view: dict[str, Any]) -> HowLive | None:
    use_case_id = view["deploy"]["use_case_id"]
    async with lab.db.connection("builder") as conn:
        return (await how_live(conn, [use_case_id])).get(use_case_id)


async def test_a_workflow_says_from_its_record_who_approved_its_version(lab: Lab):
    """Walk 4, minor 12: the workflow's page said nothing of how its version went live."""
    deployed = await lab.deployed(await lab.start(user="alice"), user="carol")

    assert await went(lab, deployed) == HowLive("approved", UserId("bob"), None, (UserId("bob"),))


async def test_a_workflow_says_from_its_record_that_approval_was_off_and_who_turned_it_off(
    lab: Lab,
):
    """Walk 4, minor 12: the page never said approval was off at the deploy, or who turned it
    off."""
    await turned_off(lab)
    assert lab.control is not None
    flipped = (await lab.control.state()).last
    assert flipped is not None

    deployed = await lab.deployed(await lab.start(user="alice"), user="alice")

    assert await went(lab, deployed) == HowLive("off", UserId("bob"), flipped.at)


async def test_a_second_press_with_approval_off_withdraws_the_waiting_request_and_goes(lab: Lab):
    view = await lab.start(user="alice")
    first = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()
    await turned_off(lab)
    waiting = await lab.read(view["drafted_id"])
    assert (waiting["state"], waiting["can_deploy"]) == ("waiting", True)

    second = await lab.deploy(view["drafted_id"], view["revision"], user="carol")
    await lab.work()

    assert second.status_code == 200, second.text
    approval_id = first["approval"]["approval_id"]
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    assert (page["approval"]["status"], page["you_can_decide"]) == ("withdrawn", False)
    assert page["deploy"]["state"] == "withdrawn"
    after = await lab.read(view["drafted_id"])
    assert (after["state"], after["deploy"]["approval"]) == ("deployed", "off")
    assert len(lab.n8n.saved) == 1


async def test_a_party_is_refused_on_the_deploy_page_and_its_decision(lab: Lab):
    view = await lab.start(user="alice")
    pressed = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()
    approval_id = pressed["approval"]["approval_id"]

    for party in ("alice", "carol"):
        page = (await lab.call(party, "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
        assert page["you_can_decide"] is False
        assert (await lab.approve(approval_id, user=party)).status_code == 403

    assert (await lab.read(view["drafted_id"]))["deploy"]["state"] == "waiting"


async def test_whoever_connected_the_first_tell_flow_after_the_press_can_t_decide_it(
    lab: Lab, postgres: PostgresUrls
):
    """Fable m2: Carol presses while Teams isn't connected, so the record names no flow. Bob
    connects one before anyone decides. He is a party: the one who saw the flow come in never
    approves it alone."""
    view = await lab.start(user="alice")
    pressed = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()
    approval_id = pressed["approval"]["approval_id"]
    first = {"mark": "flow:aaaaaaaaaaaaaaaa", "end": "a1b2", "by": "bob", "by_name": "Bob"}
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "UPDATE builder.deploys SET systems = %s, writes = coalesce(writes, '[]')"
            " WHERE deploy_id = %s",
            (
                json(
                    [
                        {
                            "system": "Teams",
                            "address": TELL_NONE,
                            "account": None,
                            "first": first | {"at": (NOW + timedelta(hours=1)).isoformat()},
                        }
                    ]
                ),
                pressed["deploy"]["deploy_id"],
            ),
        )

    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    assert (page["you_can_decide"], page["why_not"]) == (False, CONNECTED_IT)
    refused = await lab.approve(approval_id)
    assert (refused.status_code, refused.json()["detail"]) == (403, CONNECTED_IT)
    assert (await lab.read(view["drafted_id"]))["deploy"]["state"] == "waiting"


async def test_a_request_its_deploy_left_waiting_never_answers_a_press_by_someone_else(
    lab: Lab, postgres: PostgresUrls
):
    """DG4 safety review, minor 1. Carol's press is cut off between sending its request and
    keeping it, and Carol stops being an Operator, so her deploy ends with its request still
    waiting. Bob, now an Operator and an Approver, presses. He is a party of his own press, as
    Alice is, so Carol, now an Approver, is who it asks (ADR 0076)."""
    view = await lab.start(user="alice")
    first = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "UPDATE builder.deploys SET state = 'pressed', approval_id = NULL WHERE deploy_id = %s",
            (first["deploy"]["deploy_id"],),
        )
        conn.execute(
            "UPDATE orchestration.people SET is_operator = false, is_approver = true"
            " WHERE id = 'carol'"
        )
        conn.execute("UPDATE orchestration.people SET is_operator = true WHERE id = 'bob'")
    await lab.work()
    assert (await lab.read(view["drafted_id"]))["deploy"]["state"] == "failed"

    pressed = await lab.deploy(view["drafted_id"], view["revision"], user="bob")

    assert pressed.status_code == 200, pressed.text
    approval_id = pressed.json()["approval"]["approval_id"]
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    assert page["you_can_decide"] is False
    assert (await lab.approve(approval_id, user="bob")).status_code == 403


async def test_a_failed_test_leaves_it_off_with_the_reason(lab: Lab):
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")

    after = await lab.deployed(view, user="carol")

    assert (after["state"], after["deploy"]["state"], after["deploy"]["words"]) == (
        "draft",
        "test_failed",
        never_live(TEST_FAILED),
    )
    assert lab.trials.on == [], "never turned on"
    assert lab.deploys is not None
    [use_case] = await lab.use_cases()
    assert use_case["draft"] is True
    assert await lab.deploys.record_of("wf1", "v1") is None, "no record counts"


async def test_the_log_says_why_a_deploy_failed(lab: Lab, caplog: pytest.LogCaptureFixture):
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")

    with caplog.at_level("WARNING", "platform_api.builder.deploys"):
        await lab.deployed(view, user="carol")

    assert [r.getMessage() for r in caplog.records if TEST_FAILED in r.getMessage()]


async def test_a_failed_test_after_a_yes_says_on_the_teams_card_that_nothing_went_live(lab: Lab):
    """Walk 4, minor 16: the card kept saying "Approved by Bob" after the test run failed."""
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")

    await lab.deployed(view, user="carol")

    last = lab.channel.updated[-1]
    assert stands(last).startswith("Approved by Bob ")
    assert stands(last).endswith(never_live(TEST_FAILED))


async def test_a_card_a_restart_left_untold_says_after_it_that_nothing_went_live(
    lab: Lab, db: Database, monkeypatch: pytest.MonkeyPatch
):
    """The Fable review of walk 4's fixes, minor 4: the process stopped after the builder kept
    the failed test and before it asked for the card again, so the card kept saying only that
    Bob approved."""
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")

    async def stopped(approval_id: ApprovalId) -> None:
        raise ConnectionError("the process stopped")

    monkeypatch.setattr(lab.approvals, "deploy_ended", stopped)
    await lab.deployed(view, user="carol")
    assert "never went live" not in stands(lab.channel.updated[-1])
    monkeypatch.undo()

    restarted(lab, db)
    await lab.work()

    last = lab.channel.updated[-1]
    assert stands(last).startswith("Approved by Bob ")
    assert stands(last).endswith(never_live(TEST_FAILED))


async def test_pressing_again_after_a_failed_test_takes_the_same_workflow_and_tries_again(lab: Lab):
    lab.trials.answer = Stop(TEST_FAILED)
    view = await lab.start(user="alice")
    await lab.deployed(view, user="carol")
    lab.trials.answer = Passed()

    after = await lab.deployed(view, user="carol")

    assert after["state"] == "deployed"
    assert len(lab.n8n.saved) == 1, "n8n holds one workflow for it"


async def test_n8n_not_answering_is_tried_again_and_a_press_tries_one_that_gave_up(
    lab: Lab, db: Database
):
    lab.n8n.down = True
    await turned_off(lab)
    view = await lab.start(user="alice")
    await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    assert lab.deploys is not None
    for later in range(10):
        await lab.deploys.work_once(db.clock() + timedelta(minutes=10 * later))
    stuck = await lab.read(view["drafted_id"])
    assert (stuck["state"], stuck["deploy"]["stuck"]) == ("deploying", True)

    lab.n8n.down = False
    again = await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    await lab.work()

    assert again.status_code == 200, again.text
    assert (await lab.read(view["drafted_id"]))["state"] == "deployed"


async def given_up(lab: Lab, db: Database) -> None:
    assert lab.deploys is not None
    for later in range(10):
        await lab.deploys.work_once(db.clock() + timedelta(minutes=10 * later))


async def test_a_press_that_tries_a_stuck_deploy_again_is_logged_with_who_pressed(
    lab: Lab, db: Database
):
    """DG4 safety review, minor 6: Carol's press tries Alice's stuck deploy again, and the log
    named only Alice."""
    await turned_off(lab)
    lab.n8n.down = True
    view = await lab.start(user="alice")
    await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    await given_up(lab, db)
    lab.n8n.down = False

    again = await lab.deploy(view["drafted_id"], view["revision"], user="carol")
    await lab.work()

    assert again.status_code == 200, again.text
    deploy = await record(lab, view["drafted_id"])
    assert lab.deploys is not None
    assert await lab.deploys.steps(deploy.deploy_id) == [
        ("pressed", "alice"),
        ("approval_off", "alice"),
        ("pressed", "carol"),
        ("moved", None),
        ("tested", None),
        ("on", "alice"),
    ]


@pytest.mark.parametrize("stuck_at", ["approval_off", "tested"])
async def test_a_press_after_approval_is_turned_back_on_asks_for_a_deploy_that_gave_up(
    lab: Lab, db: Database, stuck_at: str
):
    """DG4 safety review, M1. Alice pressed with approval off, the deploy gave up, and Bob turned
    approval back on. Her next press must not take the old deploy live with no Approver: it ends
    that deploy and asks."""
    await turned_off(lab)
    view = await lab.start(user="alice")
    if stuck_at == "approval_off":
        lab.n8n.down = True
    else:
        lab.trials.turned = TryAgain("n8n did not turn it on in time")
    await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    await given_up(lab, db)
    stuck = await record(lab, view["drafted_id"])
    assert (stuck.state, stuck.gave_up) == (stuck_at, True)
    assert lab.control is not None
    await lab.control.always_ask(BOB)
    lab.n8n.down, lab.trials.turned = False, None

    again = await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    await lab.work()

    assert again.status_code == 200, again.text
    assert lab.deploys is not None
    old = await lab.deploys.get(stuck.deploy_id)
    assert old is not None and old.state == "withdrawn"
    assert ("withdrawn", UserId("alice")) in await lab.deploys.steps(stuck.deploy_id)
    asking = await record(lab, view["drafted_id"])
    assert (asking.state, asking.approval, asking.approval_off_by) == ("waiting", "asked", None)
    assert lab.trials.on == [], "nothing goes live before an Approver says yes"

    assert asking.approval_id is not None
    assert (await lab.approve(asking.approval_id)).status_code == 201
    await lab.work()
    done = await record(lab, view["drafted_id"])
    assert (done.state, done.approved_by) == ("on", "bob")
    assert len(lab.n8n.held) == 1, "n8n holds one workflow for it"


async def test_a_deploy_the_worker_can_t_take_holds_up_no_other_and_never_moves(
    lab: Lab, postgres: PostgresUrls
):
    """DG4 safety review, minor 10: an error on one row, here a press no target owns, ended the
    worker's round before any step ran, every round."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval) VALUES ('dep_nobody', 'uc_nobody', 'pressed', 'alice', %s, 'asked')",
            (NOW,),
        )
    await turned_off(lab)
    view = await lab.start(user="alice")
    await lab.deploy(view["drafted_id"], view["revision"], user="alice")

    await lab.work()

    assert (await record(lab, view["drafted_id"])).state == "on"
    assert lab.deploys is not None
    nobody = await lab.deploys.get("dep_nobody")
    assert nobody is not None and nobody.state == "pressed", "it stays where it was"


STEPS = {"approval_off": 0, "moved": 1, "tested": 2}
"""How many of the worker's rounds take a press with approval off to each step."""


@pytest.mark.parametrize("stopped_at", [*STEPS, "pressed"])
async def test_a_worker_restart_picks_the_deploy_up_where_it_stopped(
    lab: Lab, db: Database, postgres: PostgresUrls, stopped_at: str
):
    """A new process, with a new Deploys and no memory, finishes each deploy from its row."""
    assert lab.deploys is not None
    if stopped_at != "pressed":
        await turned_off(lab)
    view = await lab.start(user="alice")
    await lab.deploy(view["drafted_id"], view["revision"], user="carol")
    deploy = await record(lab, view["drafted_id"])
    for _ in range(STEPS.get(stopped_at, 0)):
        await lab.deploys.work_once()
    if stopped_at == "pressed":
        # As a process killed after it kept the press and before it kept the request it sent.
        with psycopg.connect(postgres.owner, autocommit=True) as conn:
            conn.execute(
                "UPDATE builder.deploys SET state = 'pressed', approval_id = NULL"
                " WHERE deploy_id = %s",
                (deploy.deploy_id,),
            )
    assert (await record(lab, view["drafted_id"])).state == stopped_at

    fresh = restarted(lab, db)
    await lab.work()
    if stopped_at == "pressed":
        waiting = await record(lab, view["drafted_id"])
        assert (waiting.state, waiting.approval_id) == ("waiting", deploy.approval_id), (
            "the request sent before the restart answers again"
        )
        assert waiting.approval_id is not None
        assert (await lab.approve(waiting.approval_id)).status_code == 201
        await lab.work()

    assert fresh is lab.deploys
    assert (await record(lab, view["drafted_id"])).state == "on"
    assert len(lab.n8n.saved) == 1, "n8n holds one workflow for it"


async def test_a_move_cut_off_after_n8n_made_the_workflow_takes_it_after_the_lease(
    lab: Lab, db: Database, postgres: PostgresUrls
):
    await turned_off(lab)
    view = await lab.start(user="alice")
    await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    deploy = await record(lab, view["drafted_id"])
    document = await lab.drafted.document(deploy)
    assert document is not None
    # As a process killed after n8n made the workflow and before the move was kept.
    await lab.drafted._tried(view["drafted_id"], deploy.deploy_id, None)  # pyright: ignore[reportPrivateUsage]
    await lab.n8n.save_draft(document)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "UPDATE builder.deploys SET next_at = %s, attempt = 1 WHERE deploy_id = %s",
            (db.clock() + LEASE, deploy.deploy_id),
        )

    fresh = restarted(lab, db)
    for _ in range(4):
        await fresh.work_once(db.clock() + LEASE)

    assert (await record(lab, view["drafted_id"])).state == "on"
    assert list(lab.n8n.held) == ["wf1"], "the one n8n made is kept, and no second"


async def test_a_turn_on_n8n_didn_t_finish_is_tried_again(lab: Lab):
    lab.trials.turned = TryAgain("n8n did not turn it on in time")
    await turned_off(lab)
    view = await lab.start(user="alice")
    await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "tested"

    lab.trials.turned = None
    assert lab.deploys is not None
    await lab.deploys.work_once(lab.db.clock() + timedelta(minutes=1))

    assert (await record(lab, view["drafted_id"])).state == "on"


def restarted(lab: Lab, db: Database) -> Deploys:
    people = People(db)
    fresh = Deploys(
        db, lab.approvals, ApprovalControl(db, people), people, lab.trials, Rules(), HeldNow(HELD)
    )
    lab.drafted.serve_deploys(fresh)
    lab.deploys = fresh
    return fresh


async def test_a_declined_deploy_shows_the_reason_and_nothing_is_in_n8n(lab: Lab):
    view = await lab.start(user="alice")
    pressed = (await lab.deploy(view["drafted_id"], view["revision"], user="alice")).json()
    approval_id = pressed["approval"]["approval_id"]
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()

    declined = await lab.call(
        "bob",
        "POST",
        f"/api/v1/deploy-approvals/{approval_id}/decisions",
        {"verdict": "decline", "digest": page["digest"], "reason": "Too risky as it is"},
    )
    await lab.work()

    assert declined.status_code == 201, declined.text
    after = await lab.read(view["drafted_id"])
    assert (after["state"], after["deploy"]["state"], after["deploy"]["words"]) == (
        "draft",
        "declined",
        "Too risky as it is",
    ), "a declined draft stays a draft (W16h A2)"
    assert lab.n8n.saved == []
    deploy = await record(lab, view["drafted_id"])
    assert lab.deploys is not None
    assert ("declined", UserId("bob")) in await lab.deploys.steps(deploy.deploy_id)


async def test_a_change_while_it_waits_withdraws_the_deploy(lab: Lab):
    view = await lab.start(user="alice")
    pressed = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()
    deploy_id = pressed["deploy"]["deploy_id"]

    changed = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{view['drafted_id']}/changes",
        {
            "words": "post at 10:00 instead",
            "revision": view["revision"],
            "replace_approval_id": pressed["approval"]["approval_id"],
        },
    )
    await lab.drafted.settle()
    await lab.work()

    assert changed.status_code == 202, changed.text
    assert lab.deploys is not None
    withdrawn = await lab.deploys.get(deploy_id)
    assert withdrawn is not None and withdrawn.state == "withdrawn"
    assert (await lab.read(view["drafted_id"]))["replaced_waiting"] is True


# The migration


def _use_case(
    conn: psycopg.Connection[Any], use_case_id: str, *, draft: bool, grade: str = "can_run"
) -> None:
    conn.execute(
        "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version,"
        " left_out, draft, engine, n8n_workflow_id) VALUES (%s, 'alice', %s, 1, '{}', %s,"
        " 'own', %s)",
        (use_case_id, NOW, draft, f"wf_{use_case_id}"),
    )
    _version(conn, use_case_id, 1, published=not draft, grade=grade)


def _version(
    conn: psycopg.Connection[Any],
    use_case_id: str,
    number: int,
    *,
    published: bool,
    grade: str = "can_run",
):
    """A version n8n holds, published from the Portal by Carol, or only saved in n8n. Before
    builder 0042 a version that runs was graded safe."""
    document = '{"nodes": [], "connections": {}, "settings": {"timezone": "Asia/Singapore"}}'
    conn.execute(
        "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
        " instruction, params, created_at, n8n_version_id, grade, document, digest,"
        " published_by, published_in) VALUES (%s, %s, 'agent_cards', 'n', 'i', '{}', %s,"
        " %s, %s, %s, 'dg', %s, %s)",
        (
            use_case_id,
            number,
            NOW,
            f"v{number}",
            grade,
            document,
            "carol" if published else None,
            "portal" if published else None,
        ),
    )


BACKFILL = cast(
    LiteralString,
    importlib.import_module("platform_api.migrations.builder.versions.0037_deploys").BACKFILL,
)


def test_the_backfill_records_each_live_version_and_never_a_draft(postgres: PostgresUrls):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("builder", postgres.owner, "0036")
            _use_case(conn, "uc_live", draft=False, grade="safe")
            _use_case(conn, "uc_draft", draft=True, grade="safe")

            upgrade("builder", postgres.owner)
            upgrade("builder", postgres.owner)

            rows = conn.execute(
                "SELECT use_case_id, state, pressed_by, approval, approved_by, n8n_workflow_id,"
                " n8n_version_id, settings, run_digest, systems FROM builder.deploys"
                " WHERE use_case_id IN ('uc_live', 'uc_draft')"
            ).fetchall()
            assert rows == [
                (
                    "uc_live",
                    "on",
                    "carol",
                    "before_adr_0061",
                    None,
                    "wf_uc_live",
                    "v1",
                    {"timezone": "Asia/Singapore"},
                    "dg",
                    None,
                )
            ], "one record, though the migration ran twice, and none for the Draft"
            steps = conn.execute(
                "SELECT s.state, s.by, s.migration FROM builder.deploy_steps s"
                " JOIN builder.deploys d USING (deploy_id) WHERE d.use_case_id = 'uc_live'"
            ).fetchall()
            assert steps == [("on", "carol", "builder 0037")], "its log names who and the migration"
        finally:
            conn.execute("DELETE FROM builder.deploy_steps WHERE deploy_id LIKE 'dep\\_uc\\_%'")
            conn.execute("DELETE FROM builder.deploys WHERE use_case_id LIKE 'uc\\_%'")
            for table in ("use_case_versions", "use_cases"):
                conn.execute(
                    f"DELETE FROM builder.{table} WHERE use_case_id IN ('uc_live', 'uc_draft')"
                )


def test_safety_the_move_to_can_run_trusts_no_grade_made_under_the_old_rules(
    postgres: PostgresUrls,
):
    """The Fable review of DG10, minor 4. A version graded safe under the old rules could pass the
    first call until the versions sweep graded it again, since builder 0042 made it can_run. Now
    it is ungraded: cant_run with no mark, which the first call refuses and the sweep grades."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("builder", postgres.owner, "0041")
            _use_case(conn, "uc_safe", draft=False, grade="safe")
            _use_case(conn, "uc_fix", draft=False, grade="needs_a_fix")
            conn.execute(
                "UPDATE builder.use_case_versions SET graded_by = 'the old rules'"
                " WHERE use_case_id IN ('uc_safe', 'uc_fix')"
            )

            upgrade("builder", postgres.owner)
            upgrade("builder", postgres.owner)

            rows = conn.execute(
                "SELECT use_case_id, grade, graded_by FROM builder.use_case_versions"
                " WHERE use_case_id IN ('uc_safe', 'uc_fix') ORDER BY use_case_id"
            ).fetchall()
            assert rows == [("uc_fix", "cant_run", None), ("uc_safe", "cant_run", None)]
        finally:
            conn.execute("DELETE FROM builder.deploy_steps WHERE deploy_id LIKE 'dep\\_uc\\_%'")
            conn.execute("DELETE FROM builder.deploys WHERE use_case_id LIKE 'uc\\_%'")
            for table in ("use_case_versions", "use_cases"):
                conn.execute(
                    f"DELETE FROM builder.{table} WHERE use_case_id IN ('uc_safe', 'uc_fix')"
                )


def test_the_backfill_records_only_versions_published_and_one_record_per_version(
    postgres: PostgresUrls,
):
    """DG4 safety review, minors 7 and 8. A version only saved in n8n, never published, gets no
    record, and a version with a record that counts gets no second one, however often the
    backfill's rule runs (DEPLOY-GATE-PLAN, Appendix E: keyed on the use case and version)."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            _use_case(conn, "uc_saved", draft=False)
            _version(conn, "uc_saved", 2, published=False)
            conn.execute(
                "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by,"
                " pressed_at, approval, approved_by, version, n8n_workflow_id, n8n_version_id,"
                " settings) VALUES ('dep_pressed', 'uc_saved', 'on', 'carol', %s, 'asked',"
                " 'bob', 1, 'wf_uc_saved', 'v1', '{}')",
                (NOW,),
            )

            conn.execute(BACKFILL)

            rows = conn.execute(
                "SELECT deploy_id, version, approval FROM builder.deploys"
                " WHERE use_case_id = 'uc_saved'"
            ).fetchall()
            assert rows == [("dep_pressed", 1, "asked")]
        finally:
            conn.execute("DELETE FROM builder.deploy_steps WHERE deploy_id LIKE 'dep\\_uc\\_%'")
            conn.execute("DELETE FROM builder.deploys WHERE use_case_id = 'uc_saved'")
            conn.execute("DELETE FROM builder.use_case_versions WHERE use_case_id = 'uc_saved'")
            conn.execute("DELETE FROM builder.use_cases WHERE use_case_id = 'uc_saved'")


async def test_a_backfilled_record_counts_and_the_worker_works_out_what_it_uses(
    lab: Lab, postgres: PostgresUrls
):
    view = await lab.start(user="alice")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _use_case(conn, "uc_back", draft=False)
        conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, version, n8n_workflow_id, n8n_version_id, settings)"
            " VALUES ('dep_back', 'uc_back', 'on', 'carol', %s, 'before_adr_0061', 1,"
            " 'wf_uc_back', 'v1', '{}')",
            (NOW,),
        )
    assert lab.deploys is not None
    assert view is not None

    await lab.deploys.work_once()

    back = await lab.deploys.record_of("wf_uc_back", "v1")
    assert back is not None and back.approval == "before_adr_0061"
    assert back.described is not None and back.described.writes == ()
    assert back.run_digest is not None


async def test_the_worker_works_out_a_record_s_steps_and_leaves_its_systems_as_pressed(
    lab: Lab, postgres: PostgresUrls
):
    """DG-ASK. A record from before names no Ask an Approver step, so its runs ask nobody until
    the worker reads the steps from the version. The systems stay as the press recorded them:
    working them out again would take today's addresses as the ones the Approver saw."""
    pressed = SystemPlace("Jira", "https://old.example.test", "old-bot")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _use_case(conn, "uc_steps", draft=False)
        conn.execute(
            "UPDATE builder.use_case_versions SET document = %s WHERE use_case_id = 'uc_steps'",
            (json(access_review()),),
        )
        conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, version, n8n_workflow_id, n8n_version_id, settings, run_digest, systems,"
            " writes) VALUES ('dep_steps', 'uc_steps', 'on', 'carol', %s, 'before_adr_0061', 1,"
            " 'wf_uc_steps', 'v1', '{}', 'dg', %s, '[]')",
            (NOW, json([{"system": "Jira", "address": pressed.address, "account": "old-bot"}])),
        )
    assert lab.deploys is not None
    before = await lab.deploys.record_of("wf_uc_steps", "v1")
    assert before is not None and before.asks is None

    await lab.deploys.work_once()

    after = await lab.deploys.record_of("wf_uc_steps", "v1")
    assert after is not None and after.asks == ask_steps(access_review())
    assert after.described is not None and after.described.systems == (pressed,)


WORK_OUT_AGAIN: LiteralString = importlib.import_module(
    "platform_api.migrations.builder.versions.0050_asks_after_a_proposal"
).WORK_OUT_AGAIN


async def test_steps_recorded_before_they_said_what_comes_before_them_are_worked_out_again(
    lab: Lab, postgres: PostgresUrls
):
    """Walk 9, major M1. Steps recorded before say nothing of a proposal before them, and such a
    step asks. Builder 0050 forgets them and the worker works them out again from the version, so
    the access review's step, after no proposal, asks, and the release check's, after its Version
    checker, still leaves a run that proposed nothing by Nothing to change."""
    documents = {"uc_access": access_review(), "uc_release": lay_out(RELEASE_CHECK)}
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        for use_case, document in documents.items():
            _use_case(conn, use_case, draft=False)
            conn.execute(
                "UPDATE builder.use_case_versions SET document = %s WHERE use_case_id = %s",
                (json(document), use_case),
            )
            before = {
                name: {"approvers": step.approvers, "guards": [vars(g) for g in step.guards]}
                for name, step in ask_steps(document).items()
            }
            conn.execute(
                "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by,"
                " pressed_at, approval, version, n8n_workflow_id, n8n_version_id, settings,"
                " run_digest, systems, writes, asks) VALUES (%s, %s, 'on', 'carol', %s,"
                " 'before_adr_0061', 1, %s, 'v1', '{}', 'dg', '[]', '[]', %s)",
                (f"dep_{use_case}", use_case, NOW, f"wf_{use_case}", json(before)),
            )
        conn.execute(WORK_OUT_AGAIN)
    assert lab.deploys is not None
    forgotten = await lab.deploys.record_of("wf_uc_access", "v1")
    assert forgotten is not None and forgotten.asks is None

    await lab.deploys.work_once()

    access = await lab.deploys.record_of("wf_uc_access", "v1")
    release = await lab.deploys.record_of("wf_uc_release", "v1")
    assert access is not None and access.asks is not None
    assert release is not None and release.asks is not None
    assert access.asks == ask_steps(access_review())
    assert release.asks == ask_steps(lay_out(RELEASE_CHECK))
    assert access.asks["Ask 2 Approvers"].asks_with_nothing_proposed
    assert not release.asks["Ask an Approver"].asks_with_nothing_proposed


async def test_steps_an_older_worker_filled_in_the_old_shape_are_worked_out_again(
    lab: Lab, postgres: PostgresUrls
):
    """The Fable review of W11b, minor 2. During a rolling restart the worker of the revision
    before fills a record builder 0050 cleared in the shape it knows, which says nothing of a
    proposal before each step. Nothing cleared it again, so the release check's step asked an
    Approver on every run with nothing proposed. The worker clears such steps on each pass, as it
    does a record that names one Jira, and works them out again."""
    document = lay_out(RELEASE_CHECK)
    old_shape = {
        name: {"approvers": step.approvers, "guards": [vars(g) for g in step.guards]}
        for name, step in ask_steps(document).items()
    }
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _use_case(conn, "uc_old", draft=False)
        conn.execute(
            "UPDATE builder.use_case_versions SET document = %s WHERE use_case_id = 'uc_old'",
            (json(document),),
        )
        conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, version, n8n_workflow_id, n8n_version_id, settings, run_digest, systems,"
            " writes, asks) VALUES ('dep_old', 'uc_old', 'on', 'carol', %s, 'before_adr_0061',"
            " 1, 'wf_uc_old', 'v1', '{}', 'dg', '[]', '[]', %s)",
            (NOW, json(old_shape)),
        )
    assert lab.deploys is not None

    await lab.deploys.work_once()

    again = await lab.deploys.record_of("wf_uc_old", "v1")
    assert again is not None and again.asks is not None
    assert again.asks == ask_steps(document)
    assert not again.asks["Ask an Approver"].asks_with_nothing_proposed


def test_a_system_recorded_with_no_address_is_never_in_place():
    """DG4 safety review, minor 11. A system the platform held no address for is recorded with
    none, and two nulls must never read as the same address."""
    jira, nowhere = HELD["Jira"], SystemPlace("Hacker News", None, None)
    elsewhere = SystemPlace("Jira", "https://elsewhere.example.test", jira.account)

    assert still_in_place(Described((jira,), ()), HELD) is True
    assert (
        still_in_place(Described((jira, nowhere), ()), {**HELD, nowhere.system: nowhere}) is False
    )
    assert still_in_place(Described((jira,), ()), {**HELD, "Jira": elsewhere}) is False
    assert still_in_place(Described((jira,), ()), {}) is False
    assert still_in_place(None, HELD) is False, "a record not yet described"


@pytest.mark.parametrize("steps", [1, 2], ids=["one-step", "two-step"])
async def test_a_set_up_request_waiting_before_the_migration_is_sent_again_as_a_deploy_approval(
    lab: Lab, postgres: PostgresUrls, steps: int
):
    """orchestration 0035 ends it as replaced, since a yes now turns the workflow on, and builder
    0037 presses Deploy to live again in its sender's name, so a deploy approval for the same
    revision and digest goes out (DEPLOY-GATE-PLAN, Appendix E)."""
    view = await lab.start(user="alice")
    old = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()
    old_id = old["approval"]["approval_id"]
    policy = [{"label": "Any Approver"}] if steps == 1 else [{"label": "1"}, {"label": "2"}]
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "UPDATE orchestration.setup_requests SET policy = %s WHERE approval_id = %s",
            (json(policy), old_id),
        )
        try:
            downgrade("builder", postgres.owner, "0036")
            downgrade("orchestration", postgres.owner, "0034")
        finally:
            upgrade_all(postgres.owner)
            upgrade_all(postgres.owner)

    await lab.work()

    ended = await lab.approvals.get(ApprovalId(old_id))
    assert ended is not None and ended.request.ended is Ended.CANCELLED
    after = await lab.read(view["drafted_id"])
    assert (after["state"], after["deploy"]["state"], after["deploy"]["pressed_by"]) == (
        "waiting",
        "waiting",
        "Carol",
    )
    new = await lab.approvals.get(ApprovalId(after["approval"]["approval_id"]))
    assert new is not None and new.request.id != old_id
    assert (new.request.revision, new.request.digest) == (
        ended.request.revision,
        ended.request.digest,
    )
    assert new.request.policy == ApprovalPolicy(ASK_STEPS[1])
    assert any(
        stands(o) == "Changed before an answer. Nothing went live." for o in lab.channel.updated
    ), "its Teams card says so"
    with psycopg.connect(postgres.owner) as conn:
        first = conn.execute(
            "SELECT state, by, migration FROM builder.deploy_steps WHERE deploy_id = %s"
            " ORDER BY at LIMIT 1",
            (after["deploy"]["deploy_id"],),
        ).fetchone()
    assert first == ("pressed", "carol", "builder 0037"), "its log names who and the migration"


ROUNDS = {"the move": 0, "the test": 1, "the turn on": 2}
"""How many of the worker's rounds take a press with approval off to just before each step."""
TAKEN_AWAY: dict[str, LiteralString] = {
    "no longer an Operator": (
        "UPDATE orchestration.people SET is_operator = false WHERE id = 'alice'"
    ),
    "off the People list": "UPDATE orchestration.people SET removed_at = now() WHERE id = 'alice'",
}


@pytest.mark.parametrize("step", list(ROUNDS))
@pytest.mark.parametrize("taken", list(TAKEN_AWAY))
async def test_a_presser_who_is_no_longer_an_operator_ends_the_deploy_and_nothing_goes_live(
    lab: Lab, postgres: PostgresUrls, step: str, taken: str
):
    """Each step runs as the person who pressed, with the roles they hold now, never the ones
    they held at the press (security review of DG4)."""
    await turned_off(lab)
    view = await lab.start(user="alice")
    await lab.deploy(view["drafted_id"], view["revision"], user="alice")
    assert lab.deploys is not None
    for _ in range(ROUNDS[step]):
        await lab.deploys.work_once()
    saved = len(lab.n8n.saved)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(TAKEN_AWAY[taken])

    await lab.work()

    deploy = await record(lab, view["drafted_id"])
    assert (deploy.state, deploy.words) == ("failed", NO_LONGER_AN_OPERATOR)
    assert lab.trials.on == [], "never turned on"
    assert len(lab.n8n.saved) == saved, "nothing more moves into n8n"
    if step != "the turn on":
        assert lab.trials.runs == {}, "no test run starts for it"
    assert lab.deploys is not None
    assert await lab.deploys.record_of("wf1", "v1") is None


def _schedule_trigger(document: dict[str, Any]) -> dict[str, Any]:
    return next(n for n in document["nodes"] if n["type"] == SCHEDULE_TYPE)


def test_save_schedule_may_carry_a_new_time_and_nothing_else():
    """DG7. Save schedule changes when a run starts: the Schedule Trigger's rule and name, and the
    time zone and error workflow it runs on. A block changed, or a trigger wired to start a run
    anywhere Run now doesn't, is more than that."""
    laid = lay_out(RELEASE_CHECK)
    later = with_schedule(laid, Schedule("monday", "09:30", TEAM_ZONE), "uc", ERROR_WORKFLOW)
    assert later is not None and later != laid
    assert may_carry("save_schedule", "uc", laid, later, ERROR_WORKFLOW) is True

    edited = deepcopy(later)
    edited["nodes"][-1]["parameters"] = {"changed": True}
    assert may_carry("save_schedule", "uc", laid, edited, ERROR_WORKFLOW) is False

    rewired = deepcopy(later)
    trigger = _schedule_trigger(rewired)["name"]
    rewired["connections"][trigger] = {"main": [[{"node": CREATE_TICKET, "type": "main"}]]}
    assert may_carry("save_schedule", "uc", laid, rewired, ERROR_WORKFLOW) is False


def test_a_carried_version_reports_its_failures_only_to_the_platform_s_error_workflow():
    """DG7 safety review, minor 6. Save schedule writes the platform's error workflow, and only
    the grade before the write held it there. may_carry now names the one it expects and refuses
    any other, whatever the path."""
    laid = lay_out(RELEASE_CHECK)
    monday = Schedule("monday", "09:30", TEAM_ZONE)
    later = with_schedule(laid, monday, "uc", ERROR_WORKFLOW)
    elsewhere = with_schedule(laid, monday, "uc", "wfSomewhereElse")
    assert later is not None and elsewhere is not None
    assert may_carry("save_schedule", "uc", laid, later, ERROR_WORKFLOW) is True
    assert may_carry("save_schedule", "uc", laid, elsewhere, ERROR_WORKFLOW) is False

    old = deepcopy(laid)
    old["settings"]["errorWorkflow"] = "wfSomewhereElse"
    assert may_carry("engine_move", "uc", old, deepcopy(old), ERROR_WORKFLOW) is False


def test_a_move_off_the_shared_run_workflow_may_carry_only_code_s_own_layout():
    laid = lay_out(RELEASE_CHECK)
    assert may_carry("engine_move", "uc", laid, deepcopy(laid), ERROR_WORKFLOW) is True
    assert may_carry("engine_move", "uc", laid, lay_out(AGENT_CARDS), ERROR_WORKFLOW) is False


async def test_a_move_off_the_shared_run_workflow_never_carries_a_write_with_no_ask(
    lab: Lab, postgres: PostgresUrls
):
    """DG7 safety review, minor 2. A move, a new watchlist's included, makes its version
    deployed with no Deploy to live and no Approver, so it may never carry a write some path
    reaches with no Ask an Approver step, even one code laid out itself."""
    skipped = lay_out(RELEASE_CHECK)
    skipped["connections"][NEWER]["main"][0] = [{"node": CREATE_TICKET, "type": "main", "index": 0}]
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _use_case(conn, "uc_m", draft=False)

    with pytest.raises(CarryRefused):
        async with lab.db.transaction("builder") as uow:
            moved = Carrying(
                "engine_move", "uc_m", 2, "wf_uc_m", "v2", skipped, UserId("alice"), ERROR_WORKFLOW
            )
            await carry(uow, moved, None, skipped)

    assert may_carry("engine_move", "uc", skipped, deepcopy(skipped), ERROR_WORKFLOW) is False


def _deployed(conn: psycopg.Connection[Any], use_case_id: str, document: dict[str, Any]) -> str:
    """A workflow whose version 1, n8n's v1, Bob approved and Carol deployed, as Deploy to live
    records it, with Jira where the platform holds it."""
    _use_case(conn, use_case_id, draft=False)
    digest = run_digest(document)
    conn.execute(
        "UPDATE builder.use_case_versions SET document = %s, digest = %s"
        " WHERE use_case_id = %s AND version = 1",
        (json(document), digest, use_case_id),
    )
    deploy_id = f"dep_{use_case_id}"
    conn.execute(
        "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
        " approval, approved_by, version, n8n_workflow_id, n8n_version_id, settings, run_digest,"
        " systems, writes) VALUES (%s, %s, 'on', 'carol', %s, 'asked', 'bob', 1, %s, 'v1',"
        " %s, %s, %s, '[]')",
        (
            deploy_id,
            use_case_id,
            NOW,
            f"wf_{use_case_id}",
            json(document["settings"]),
            digest,
            json(
                [
                    {
                        "system": "Jira",
                        "address": HELD["Jira"].address,
                        "account": HELD["Jira"].account,
                    }
                ]
            ),
        ),
    )
    return deploy_id


def _stored(conn: psycopg.Connection[Any], use_case_id: str, number: int, n8n: str, doc: Any):
    conn.execute(
        "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
        " instruction, params, created_at, n8n_version_id, grade, document, digest)"
        " VALUES (%s, %s, 'agent_cards', 'n', 'i', '{}', %s, %s, 'can_run', %s, %s)",
        (use_case_id, number, NOW, n8n, json(doc), run_digest(doc)),
    )


async def test_a_carried_record_counts_keeps_its_source_s_approval_and_systems(
    lab: Lab, postgres: PostgresUrls
):
    laid = lay_out(RELEASE_CHECK)
    later = with_schedule(laid, Schedule("monday", "09:30", TEAM_ZONE), "uc_c", ERROR_WORKFLOW)
    assert later is not None
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        source_id = _deployed(conn, "uc_c", laid)
        _stored(conn, "uc_c", 2, "v2", later)
    assert lab.deploys is not None
    assert await lab.deploys.record_of("wf_uc_c", "v2") is None, "a stored version isn't deployed"

    async with lab.db.transaction("builder") as uow:
        source = await carry_from(uow.conn, "save_schedule", "uc_c", laid, later, ERROR_WORKFLOW)
        assert not isinstance(source, NotCarried)
        carrying = Carrying(
            "save_schedule", "uc_c", 2, "wf_uc_c", "v2", later, UserId("alice"), ERROR_WORKFLOW
        )
        await carry(uow, carrying, source, laid)

    carried = await lab.deploys.record_of("wf_uc_c", "v2")
    assert carried is not None
    assert (carried.state, carried.carried_path, carried.carried_from) == (
        "carried",
        "save_schedule",
        source_id,
    )
    assert (carried.pressed_by, carried.approval, carried.approved_by) == ("alice", "asked", "bob")
    assert carried.described is not None and [s.system for s in carried.described.systems] == [
        "Jira"
    ]
    assert await lab.deploys.steps(carried.deploy_id) == [("carried", "alice")]


async def test_a_carry_that_changes_more_than_its_path_may_records_nothing(
    lab: Lab, postgres: PostgresUrls
):
    laid = lay_out(RELEASE_CHECK)
    edited = deepcopy(laid)
    edited["nodes"][-1]["parameters"] = {"changed": True}
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _deployed(conn, "uc_e", laid)
        _stored(conn, "uc_e", 2, "v2", edited)

    async with lab.db.transaction("builder") as uow:
        refused = await carry_from(uow.conn, "save_schedule", "uc_e", laid, edited, ERROR_WORKFLOW)
        source = await counted(uow.conn, "uc_e", run_digest(laid))
    assert isinstance(refused, NotCarried)
    with pytest.raises(CarryRefused):
        async with lab.db.transaction("builder") as uow:
            carrying = Carrying(
                "save_schedule", "uc_e", 2, "wf_uc_e", "v2", edited, UserId("alice"), ERROR_WORKFLOW
            )
            await carry(uow, carrying, source, laid)

    assert lab.deploys is not None
    assert await lab.deploys.record_of("wf_uc_e", "v2") is None


async def test_a_version_stored_again_from_a_deployed_one_is_deployed_by_its_record(
    lab: Lab, postgres: PostgresUrls
):
    """Roll back and Put back store the deployed version again, maybe as a new n8n version: its
    run digest is the record's, so the record makes it deployed, with no record of its own."""
    laid = lay_out(RELEASE_CHECK)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        source_id = _deployed(conn, "uc_r", laid)
        _stored(conn, "uc_r", 2, "v2", laid)
    assert lab.deploys is not None

    found = await lab.deploys.record_of("wf_uc_r", "v2")

    assert found is not None and found.deploy_id == source_id


async def test_a_version_has_one_record_that_counts(lab: Lab, postgres: PostgresUrls):
    laid = lay_out(RELEASE_CHECK)
    later = with_schedule(laid, Schedule("monday", "09:30", TEAM_ZONE), "uc_o", ERROR_WORKFLOW)
    assert later is not None
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _deployed(conn, "uc_o", laid)
        _stored(conn, "uc_o", 2, "v2", later)
    async with lab.db.transaction("builder") as uow:
        source = await counted(uow.conn, "uc_o", run_digest(laid))
        carrying = Carrying(
            "save_schedule", "uc_o", 2, "wf_uc_o", "v2", later, UserId("alice"), ERROR_WORKFLOW
        )
        await carry(uow, carrying, source, laid)

    with pytest.raises(psycopg.errors.UniqueViolation):
        async with lab.db.transaction("builder") as uow:
            await carry(uow, carrying, source, laid)


def test_each_record_that_named_one_jira_is_described_again_with_both_identities(
    postgres: PostgresUrls,
):
    """DG13: a record named one Jira for reads and approved changes alike, and on the practice
    Jira with no address, so every run stopped at its first call. builder 0044 clears what each
    record that names Jira says it uses, so the deploys' worker describes it again with Jira and
    "Jira, for approved changes". A record that names no Jira keeps what it names."""
    laid = lay_out(RELEASE_CHECK)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("builder", postgres.owner, "0043")
            _deployed(conn, "uc_practice", laid)
            _deployed(conn, "uc_real", laid)
            _deployed(conn, "uc_github", laid)
            no_address = [{"system": "Jira", "address": None, "account": None}]
            github = [{"system": "GitHub", "address": GITHUB_API, "account": None}]
            for use_case_id, systems in (("uc_practice", no_address), ("uc_github", github)):
                conn.execute(
                    "UPDATE builder.deploys SET systems = %s WHERE use_case_id = %s",
                    (json(systems), use_case_id),
                )

            upgrade("builder", postgres.owner)
            upgrade("builder", postgres.owner)

            rows = conn.execute(
                "SELECT use_case_id, systems FROM builder.deploys"
                " WHERE use_case_id IN ('uc_practice', 'uc_real', 'uc_github')"
                " ORDER BY use_case_id"
            ).fetchall()
            assert rows == [("uc_github", github), ("uc_practice", None), ("uc_real", None)]
        finally:
            ids = ["uc_practice", "uc_real", "uc_github"]
            conn.execute(
                "DELETE FROM builder.deploy_steps WHERE deploy_id = ANY(%s)",
                ([f"dep_{u}" for u in ids],),
            )
            conn.execute("DELETE FROM builder.deploys WHERE use_case_id = ANY(%s)", (ids,))
            for table in ("use_case_versions", "use_cases"):
                conn.execute(f"DELETE FROM builder.{table} WHERE use_case_id = ANY(%s)", (ids,))


PRACTICE_JIRA = f"{LOCAL_ENV['PLATFORM_INTERNAL_URL']}/practice-jira"


def test_the_record_names_the_account_approved_changes_are_made_with():
    """Walk 4, minor 9: the record named no account for "Jira, for approved changes", though the
    write connector signs in to the practice Jira as the practice account. A real Jira's is
    JIRA_EMAIL, and a Data Center token with none names no account."""
    practice = deploy_systems(settings_from_env(LOCAL_ENV), {})[APPROVED_JIRA]
    real = {
        **LOCAL_ENV,
        "JIRA_BASE_URL": "https://acme.atlassian.net",
        "JIRA_API_FLAVOR": "cloud",
        "JIRA_API_TOKEN": "jira-token-" + "1234",
        "JIRA_EMAIL": "ops@acme.test",
    }
    cloud = deploy_systems(settings_from_env(real), {})[APPROVED_JIRA]
    token_only = {k: v for k, v in real.items() if k not in ("JIRA_EMAIL", "JIRA_API_FLAVOR")}
    datacenter = deploy_systems(settings_from_env(token_only), {})[APPROVED_JIRA]

    assert (practice.address, practice.account) == (PRACTICE_JIRA, "practice@platform.invalid")
    assert (cloud.address, cloud.account) == ("https://acme.atlassian.net", "ops@acme.test")
    assert datacenter.account is None


def test_builder_0048_names_the_practice_account_on_each_record_of_approved_changes(
    postgres: PostgresUrls,
):
    """A record from before names "Jira, for approved changes" on the practice Jira with no
    account. builder 0048 names the practice account there, so the sweep finds nothing moved,
    and leaves every other system, and a real Jira, as the record named them."""
    laid = lay_out(RELEASE_CHECK)
    before = [
        {"system": "GitHub", "address": GITHUB_API, "account": None},
        {"system": "Jira", "address": PRACTICE_JIRA, "account": None},
        {"system": APPROVED_JIRA, "address": PRACTICE_JIRA, "account": None},
    ]
    real = [{"system": APPROVED_JIRA, "address": "https://acme.atlassian.net", "account": None}]
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("builder", postgres.owner, "0047")
            _deployed(conn, "uc_practice", laid)
            _deployed(conn, "uc_real", laid)
            for use_case_id, systems in (("uc_practice", before), ("uc_real", real)):
                conn.execute(
                    "UPDATE builder.deploys SET systems = %s, systems_before = %s"
                    " WHERE use_case_id = %s",
                    (json(systems), json(systems), use_case_id),
                )

            upgrade("builder", postgres.owner)

            rows = conn.execute(
                "SELECT use_case_id, systems, systems_before FROM builder.deploys"
                " WHERE use_case_id IN ('uc_practice', 'uc_real') ORDER BY use_case_id"
            ).fetchall()
            named = [*before[:2], {**before[2], "account": "practice@platform.invalid"}]
            assert rows == [("uc_practice", named, named), ("uc_real", real, real)]

            downgrade("builder", postgres.owner, "0047")
            back = conn.execute(
                "SELECT systems FROM builder.deploys WHERE use_case_id = 'uc_practice'"
            ).fetchone()
            assert back == (before,)
        finally:
            upgrade("builder", postgres.owner)
            ids = ["uc_practice", "uc_real"]
            conn.execute(
                "DELETE FROM builder.deploy_steps WHERE deploy_id = ANY(%s)",
                ([f"dep_{u}" for u in ids],),
            )
            conn.execute("DELETE FROM builder.deploys WHERE use_case_id = ANY(%s)", (ids,))
            for table in ("use_case_versions", "use_cases"):
                conn.execute(f"DELETE FROM builder.{table} WHERE use_case_id = ANY(%s)", (ids,))


def test_the_platform_holds_an_address_for_each_system_it_reaches_through_its_own_services():
    """DG7: a record that names a system with no address never runs, so the systems our own
    blocks reach through the platform, GitHub's releases and the Tell flow, have one. A Tell's
    places come from Settings, Teams posts, read when asked (ADR 0063, `WithTell`), never from
    the deploy's settings, so its flow's address is never in a record."""
    held = deploy_systems(settings_from_env(LOCAL_ENV), {})
    assert held["GitHub"] == SystemPlace("GitHub", GITHUB_API, None)
    flow = "https://prod-01.example.logic.azure.com/workflows/abc?sig=secret"
    env = {**LOCAL_ENV, "TEAMS_TELL_WEBHOOK_URL": flow, "TELL_EMAIL_TO": "team@example.test"}
    told = deploy_systems(settings_from_env(env), {})
    assert not set(TELL_SYSTEMS) & set(told)
    assert "secret" not in repr(told) and "logic.azure.com" not in repr(told)


async def test_a_write_with_no_ask_may_make_only_what_feeds_no_asked_write(
    lab: Lab, postgres: PostgresUrls
):
    """The lead's security review of DG7: Compare feeds the asked Create ticket and Write 2, and
    Propose B feeds only Write 2. A run of the version may make only Propose B's proposal at
    Write 2 with no request."""
    laid = lay_out(RELEASE_CHECK)
    writes = [
        {"block": "Create ticket", "asked": True, "from": ["Compare"]},
        {"block": "Write 2", "asked": False, "from": ["Compare", "Propose B"]},
    ]
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _deployed(conn, "uc_w", laid)
        conn.execute(
            "UPDATE builder.deploys SET writes = %s WHERE use_case_id = 'uc_w'", (json(writes),)
        )
    facts = BuilderWorkflowFacts(lab.db, cast(Any, None), None, (), systems=HeldNow(HELD))

    ran = await facts.version("wf_uc_w", "v1", Linked("dep_uc_w"))

    assert ran is not None and ran.deployed is not None
    assert ran.deployed.unasked == {"Write 2": frozenset({"Propose B"})}


@pytest.mark.parametrize(
    "check",
    [RanWith({}), Linked("dep_uc_n")],
    ids=["first call", "ask and write checks"],
)
async def test_a_record_that_keeps_no_settings_never_matches(
    lab: Lab, postgres: PostgresUrls, check: SettingsCheck
):
    """DG7 safety review, minor 5. A record with no settings says nothing about what its
    version runs with, so it matches no execution, not even one with n8n's defaults."""
    laid = lay_out(RELEASE_CHECK)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _deployed(conn, "uc_n", laid)
        conn.execute("UPDATE builder.deploys SET settings = '{}' WHERE use_case_id = 'uc_n'")
    facts = BuilderWorkflowFacts(lab.db, cast(Any, None), None, (), systems=HeldNow(HELD))
    assert await facts.version("wf_uc_n", "v1", check) is not None, "n8n's defaults match {}"
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("UPDATE builder.deploys SET settings = NULL WHERE use_case_id = 'uc_n'")

    assert await facts.version("wf_uc_n", "v1", check) is None


async def test_a_run_finds_the_record_whose_settings_it_runs_with(lab: Lab, postgres: PostgresUrls):
    """DG7 safety review, minor 4. n8n keeps a version's id when only its settings change. A
    time zone saved, then undone, leaves two records naming the same n8n version: the newer one
    for the other time zone, and the older one for what runs again."""
    laid = lay_out(RELEASE_CHECK)
    elsewhere = deepcopy(laid)
    elsewhere["settings"]["timezone"] = "Europe/London"
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        source_id = _deployed(conn, "uc_t", laid)
        _stored(conn, "uc_t", 2, "v1", elsewhere)
    async with lab.db.transaction("builder") as uow:
        source = await counted(uow.conn, "uc_t", run_digest(laid))
        saved = Carrying(
            "save_schedule", "uc_t", 2, "wf_uc_t", "v1", elsewhere, UserId("alice"), ERROR_WORKFLOW
        )
        await carry(uow, saved, source, laid)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "UPDATE builder.deploys SET pressed_at = %s WHERE carried_from = %s",
            (NOW + timedelta(hours=1), source_id),
        )
        _stored(conn, "uc_t", 3, "v1", laid)
    facts = BuilderWorkflowFacts(lab.db, cast(Any, None), None, (), systems=HeldNow(HELD))

    ran = await facts.version("wf_uc_t", "v1", RanWith(laid["settings"]))

    assert ran is not None and ran.deployed is not None
    assert ran.deployed.record == source_id


async def test_a_deploy_approval_finds_its_press_never_a_record_carried_from_it(
    lab: Lab, postgres: PostgresUrls
):
    """DG7 safety review, minor 7. A carried record keeps its source's approval, so the
    approval's page and its decision must find the press it was asked for, never a version
    carried from it since, whose writes the Approver never saw."""
    laid = lay_out(RELEASE_CHECK)
    later = with_schedule(laid, Schedule("monday", "09:30", TEAM_ZONE), "uc_a", ERROR_WORKFLOW)
    assert later is not None
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        source_id = _deployed(conn, "uc_a", laid)
        conn.execute(
            "UPDATE builder.deploys SET approval_id = 'apr_a' WHERE deploy_id = %s", (source_id,)
        )
        _stored(conn, "uc_a", 2, "v2", later)
    async with lab.db.transaction("builder") as uow:
        source = await counted(uow.conn, "uc_a", run_digest(laid))
        saved = Carrying(
            "save_schedule", "uc_a", 2, "wf_uc_a", "v2", later, UserId("alice"), ERROR_WORKFLOW
        )
        await carry(uow, saved, source, laid)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        # As the deploys' worker writes a record again, which puts its row after the carried one.
        conn.execute(
            "UPDATE builder.deploys SET systems = systems WHERE deploy_id = %s", (source_id,)
        )
    assert lab.deploys is not None

    found = await lab.deploys.of_approval(ApprovalId("apr_a"))

    assert found is not None and found.deploy_id == source_id


def test_only_the_configured_practice_address_is_the_practice_copy() -> None:
    from platform_api.builder.drafted_workflows import _systems_view  # pyright: ignore[reportPrivateUsage]

    practice = "http://platform-api:8000/practice-jira"
    described = Described(
        (
            SystemPlace("Jira", practice, "ops3@example.test"),
            SystemPlace("Confluence", "https://jira.company.com/practice-jira", None),
        ),
        (),
    )

    assert [(s.system, s.practice, s.address) for s in _systems_view(described, {}, practice)] == [
        ("Jira", True, practice),
        ("Confluence", False, "https://jira.company.com/practice-jira"),
    ]
    assert not any(s.practice for s in _systems_view(described, {}, None)), "a real Jira"


def _said(segments: list[dict[str, Any]]) -> str:
    return "".join(f"“{s['text']}”" if s["quoted"] else s["text"] for s in segments)


async def test_i2_the_approver_reads_when_does_and_changes_from_the_version_itself(lab: Lab):
    """I2 (team lead, 7 Dec): the Approver's page leads with three rows, When, Does and Changes,
    built by code from the version being approved, never from the AI's words (principle 6).
    Changes lists every write, then "Nothing else."."""
    view = await lab.start(user="alice")
    pressed = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()

    page = await lab.call(
        "bob", "GET", f"/api/v1/deploy-approvals/{pressed['approval']['approval_id']}"
    )

    rows = [(row["label"], _said(row["said"])) for row in page.json()["report"]["glance"]]
    assert rows == [
        ("When", "Every Monday at 9:00"),
        ("Does", "Reads releases of GitHub repo “langchain-ai/langgraph”."),
        ("Changes", "Can create Jira tickets in “MOCK”, each after approval. Nothing else."),
    ]
